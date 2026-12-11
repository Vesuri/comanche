/* Copied from X-Wing src/platform/amiga/XWing.cpp at 7d52e3c and adapted (docs/upstream.md). */
#include <proto/exec.h>
#include <proto/graphics.h>
#include <exec/execbase.h>
#include <exec/interrupts.h>
#include <exec/memory.h>
#include <graphics/gfx.h>
#include <graphics/gfxbase.h>
#include <hardware/cia.h>
#include <hardware/dmabits.h>
#include <hardware/intbits.h>
extern "C" {
#include "platform.h"
#include "amiga_platform.h"
}
#include "Comanche.h"
#include "DisplayQueue.h"
#include "Input.h"
#include "Audio.h"
#include "AmigaHardware.h"
#include "Bitmap.h"
#include "CopperList.h"
#include "Palette24Bit.h"

extern struct ExecBase* SysBase;
extern struct GfxBase* GfxBase;

#define SCREEN_WIDTH 320
#define SCREEN_HEIGHT AMIGA_SCREEN_ROWS
#ifdef PLANT_WINDOW_200
#define WINDOW_HEIGHT 200   // tests/amiga_smoke386_sabotage.py: the 200-line window
#else
#define WINDOW_HEIGHT SCREEN_HEIGHT
#endif
#define SCREEN_PLANES 8
#define PLANE_BYTES (SCREEN_WIDTH / 8 * SCREEN_HEIGHT)
#define SCREEN_BYTES (PLANE_BYTES * SCREEN_PLANES)
#define COPPER_LONGS 600
#define NULL_SPRITE_BYTES 16    // the control words of a 64-bit fetch, all zero

#define DMA_ALL (DMAF_ALL | DMAF_MASTER | DMAF_BLITHOG)

// The interrupts the takeover runs on: our VERTB and SOFTINT vectors (the field
// task; the keyboard is read at the vertical blank, Secret Weapons of the Luftwaffe's docs/irq-plan.md I7), Exec's
// PORTS chain (ciaa.resource for the OS's CIA-A sources, L13) and EXTER (the PIT
// on a CIA-B timer).
#define TAKEOVER_INTERRUPTS (INTF_INTEN | INTF_VERTB | INTF_COPER | INTF_SOFTINT | INTF_PORTS | INTF_EXTER)

// The frame as shown (tests/amiga_smoke386.py reads them back through its GDB
// fixture): the bitplanes, and the colour
// table in LoadRGB32 layout from which the copper palette is built.
extern "C" {
struct BitMap amiga_bitmap;
uint32_t amiga_colours[1 + 256 * 3 + 1];
// Restore bits: inactive, ActiView, VERTB and SOFTINT triples, DMA, INTENA, LED
// filter off at the hand-back, LED filter restored; all set = 127.
volatile uint16_t amiga_restore_status = 0;
uint32_t amiga_chip_free = 0, amiga_chip_largest = 0;
volatile uint32_t amiga_frames = 0;    // vertical blanks since the takeover (debug fixtures)
volatile uint32_t amiga_io_frames = 0; // of those, inside I/O windows (host-timed disk I/O)
volatile uint32_t amiga_io_windows = 0; // I/O windows opened (tests/amiga_smoke386.py)
volatile uint32_t amiga_audio_io_fields = 0;   // the sound's field work in them
// The blank sprite every SPRxPT of both lists loads (Chip RAM, cleared): the OS turns
// sprite DMA on in the I/O windows (DMACONR 038F before one, 03FF after, MEASURED), and
// pointers left where the OS had them fetched garbage that moved with the DMA.
uint32_t* amiga_null_sprite = 0;
}


// Heap storage: a default Shell stack is only 4 KiB. All allocations precede
// takeover; DMA reads only the two Chip bitmaps and their complete lists.
struct DisplayState {
    uint8_t* screen[2];
    uint32_t* copper[2];
    Bitmap* bitmap[2];
    CopperList* list[2];
    struct BitMap bm[2];
    DisplayQueue queue;
    uint32_t paletteIndex;
    uint32_t colours[2][1 + 256 * 3 + 1];
    uint32_t rgb[256], currentRGB[256];
    uint8_t dac[768];
    const uint8_t* frame;
    uint32_t serial;
    volatile uint32_t queuedSerial;
    // Main-thread validity belongs to each physical copper list/colour table.
    bool paletteValid[2];
};

extern "C" {
volatile uint32_t amiga_display_count = 0;
volatile uint32_t amiga_display_late = 0;
volatile uint32_t amiga_display_deferred = 0;
volatile uint16_t amiga_display_line = 0;
// Audit seams: queue snapshot before re-enabling interrupts, and actual
// handoff after updating the shown-frame metadata. Neither runs guest code.
void __attribute__((noinline)) amiga_display_queued(uint32_t serial) {
    __asm__ volatile("" : : "r"(serial) : "memory");
}
void __attribute__((noinline)) amiga_display_shown(uint32_t serial) {
    __asm__ volatile("" : : "r"(serial) : "memory");
}
}

static uint16_t beamLine() {
    return (uint16_t)((*(volatile uint32_t*)vposrPointer >> 8) & 511);
}

uint8_t amiga_ntsc = 0;

Comanche* Comanche::application = 0;
Comanche* Comanche::active = 0;

static struct Interrupt vbiInterrupt, copperInterrupt, fieldInterrupt, ioKeyboardInterrupt, ioAudioInterrupt;

// The copper's interrupts at the field's quarters (the lists' tail, Comanche()): the sound's
// restarts due between the vertical blanks and the game's 65 Hz ticks (Audio::step), so a
// note starts within a quarter field of its time. Owns the level-3 COPER vector, so it
// acknowledges INTREQ itself (L11).
static uint32_t copperHandler()
{
    AmigaHardware::clearInterruptRequests(INTF_COPER);
    if (Comanche::active) {
        Audio::step();
    }
    return 0;
}

// Owns the level-3 VERTB vector, so it acknowledges INTREQ itself (L11).
static uint32_t vbiHandler()
{
    AmigaHardware::clearInterruptRequests(INTF_VERTB);
    if (Comanche::active) {
        Comanche::active->verticalBlank();
    }
    return 0;
}

// The field task (Secret Weapons of the Luftwaffe's docs/irq-plan.md I5): our level-1 SOFTINT vector, requested by
// each vertical blank. The platform's per-field work and the due present run
// here, off the guest's poll path, below every hardware interrupt. Owns the
// vector, so it acknowledges INTREQ itself (L11).
static uint32_t fieldHandler()
{
    AmigaHardware::clearInterruptRequests(INTF_SOFTINT);
    if (Comanche::active) {
        Comanche::active->field();
    }
    return 0;
}

// The sound's field work in I/O windows, at the field task's level: a software
// interrupt Exec dispatches, caused by the window's vertical blank server.
static uint32_t ioAudioHandler()
{
    ++amiga_audio_io_fields;
    Audio::service();
    return 0;
}

// The keyboard and the sound in I/O windows, where Exec owns the VERTB vector: a
// server on its chain (Z set: the rest of the chain runs). The fields are counted as
// they pass, and Paula keeps playing what the field task gives it, as outside a
// window (X-Wing's 00183a9): a window without it would mute the sound, or repeat each
// latched loop (a digital channel's sample, a note's attack) until it ends.
static uint32_t ioKeyboardServer()
{
    ++amiga_frames;
    ++amiga_io_frames;
    Input::keyboard();
#ifndef PLANT_IO_SOUND
    Audio::verticalBlank();             // tests/amiga_smoke386_sabotage.py: none
    Cause(&ioAudioInterrupt);
#endif
    return 0;
}

extern "C" void amiga386_field(void);   // platform386.c: the VGA model's shown page

void Comanche::field()
{
    amiga386_field();
    Audio::service();
}

static bool sameVector(const struct IntVector& a, const struct IntVector& b)
{
    return a.iv_Data == b.iv_Data && a.iv_Code == b.iv_Code && a.iv_Node == b.iv_Node;
}

// Our VERTB, COPER and SOFTINT vectors (call under Disable).
void Comanche::takeVectors()
{
    struct IntVector* vector = &SysBase->IntVects[INTB_VERTB];
    vector->iv_Data = 0;
    vector->iv_Code = (void (*)())vbiHandler;
    vector->iv_Node = &vbiInterrupt.is_Node;
    vector = &SysBase->IntVects[INTB_COPER];
    vector->iv_Data = 0;
    vector->iv_Code = (void (*)())copperHandler;
    vector->iv_Node = &copperInterrupt.is_Node;
    vector = &SysBase->IntVects[INTB_SOFTINT];
    vector->iv_Data = 0;
    vector->iv_Code = (void (*)())fieldHandler;
    vector->iv_Node = &fieldInterrupt.is_Node;
}

// Exec's (call under Disable). The callers then request SOFTINT once: a cause
// queued while the vector was ours still reaches Exec's dispatch.
void Comanche::restoreVectors()
{
    SysBase->IntVects[INTB_VERTB] = oldVerticalBlankVector;
    SysBase->IntVects[INTB_COPER] = oldCopperVector;
    SysBase->IntVects[INTB_SOFTINT] = oldSoftwareVector;
}

Comanche::Comanche() :
    display(0),
    oldActiView(0),
    handBackView(0),
    handBackDMAChannels(0),
    oldCopperList(0),
    oldEnabledDMAChannels(0),
    oldEnabledInterrupts(0),
    oldLedFilter(0),
    filterWasOff(false),
    ioDepth(0),
    guestOpen(false),
    vectorTaken(false),
    runnable(false)
{
    GfxBase = (struct GfxBase*)OpenLibrary("graphics.library", 39);
    if (!GfxBase || !(GfxBase->ChipRevBits0 & GFXF_AA_LISA)) {
        return;
    }
    AmigaHardware::hasAGAChipSet = true;
    amiga_ntsc = (GfxBase->DisplayFlags & NTSC) != 0;

    display = new DisplayState{};
    if (!display) return;
    display->queue.pending = -1;
    // Largest DMA allocations first; Exec AllocMem provides 8-byte alignment.
    for (uint16_t b = 0; b < 2; ++b) {
        display->screen[b] = (uint8_t*)AllocMem(SCREEN_BYTES, MEMF_CHIP | MEMF_CLEAR);
        if (!display->screen[b]) return;
    }
    amiga_null_sprite = (uint32_t*)AllocMem(NULL_SPRITE_BYTES, MEMF_CHIP | MEMF_CLEAR);
    if (!amiga_null_sprite) return;
    for (uint16_t b = 0; b < 2; ++b) {
        display->copper[b] = (uint32_t*)AllocMem(COPPER_LONGS * 4, MEMF_CHIP | MEMF_CLEAR);
        if (!display->copper[b]) return;
        display->bitmap[b] = new Bitmap(display->screen[b], SCREEN_WIDTH, SCREEN_HEIGHT, SCREEN_PLANES, false);
        display->list[b] = new CopperList(display->copper[b], COPPER_LONGS);
        if (!display->bitmap[b] || !display->list[b]) return;
        display->copper[b][0] = copperWait(AMIGA_COPPER_LINE, 0);
        InitBitMap(&display->bm[b], SCREEN_PLANES, SCREEN_WIDTH, SCREEN_HEIGHT);
        for (uint16_t plane = 0; plane < SCREEN_PLANES; ++plane) {
            display->bm[b].Planes[plane] = display->screen[b] + plane * PLANE_BYTES;
        }
        uint32_t at = display->list[b]->setPlayfield(1, SCREEN_WIDTH, WINDOW_HEIGHT,
            SCREEN_PLANES, false, false, false, false, false, true, AMIGA_TOP_LINE + WINDOW_HEIGHT / 2);
        // The framework's AGA fetch ($20-$98) takes the DMA slots of sprites
        // 3-7; FMODE 3 fetches the same 320 pixels at the same place from $38.
        display->copper[b][at++] = copperMove(ddfstrt, 0x38);
        display->copper[b][at++] = copperMove(ddfstop, 0xb0);
        // No sprites (the game draws its own pointer): sprite DMA stays off, and all
        // eight pointers load the blank sprite each field, ahead of the palette, for the
        // I/O windows, where the OS turns it on (amiga_null_sprite).
#ifndef PLANT_SPRITE_PTR
        for (uint16_t n = 0; n < 8; ++n) {
            display->copper[b][at++] = copperMove(spr1pth + (n << 2), (uint16_t)((uint32_t)amiga_null_sprite >> 16));
            display->copper[b][at++] = copperMove(spr1ptl + (n << 2), (uint16_t)(uint32_t)amiga_null_sprite);
        }
#endif
        display->list[b]->showBitmap(at, *display->bitmap[b]);
        display->paletteIndex = at + SCREEN_PLANES * 2;
        at = buildPalette(b);
        // The sound's restarts between the ticks (Audio::step): a copper interrupt at each
        // quarter of the field after the vertical blank's, after the palette, whose rebuilds
        // keep its length.
        if (at + 7 > COPPER_LONGS) return;
#ifndef PLANT_STEP_IRQ
        for (uint16_t q = 1; q < 4; ++q) {      // tests/amiga_smoke386_sabotage.py: none
            uint16_t line = (uint16_t)((amiga_ntsc ? 263 : 313) * q / 4);
            display->copper[b][at++] = copperWait(line, 0);
            display->copper[b][at++] = copperMove(intreq, INTF_SETCLR | INTF_COPER);
        }
#endif
        display->copper[b][at] = 0xfffffffe;
    }
    if (!Audio::begin()) {
        plat_log("Comanche: no Chip RAM for the sound");
    }
    amiga_bitmap = display->bm[0];
    for (unsigned k = 0; k < 1 + 256 * 3 + 1; ++k) {
        amiga_colours[k] = display->colours[0][k];
    }

    application = this;
    // close() also unwinds a partially failed guest open.
    guestOpen = true;
    runnable = amiga_guest_open();
    amiga_chip_free = AvailMem(MEMF_CHIP);
    amiga_chip_largest = AvailMem(MEMF_CHIP | MEMF_LARGEST);
}

Comanche::~Comanche()
{
    if (guestOpen) {
        amiga_guest_close();
    }
    application = 0;
    if (display) {
        for (uint16_t b = 0; b < 2; ++b) {
            delete display->list[b];
            delete display->bitmap[b];
            if (display->copper[b]) FreeMem(display->copper[b], COPPER_LONGS * 4);
            if (display->screen[b]) FreeMem(display->screen[b], SCREEN_BYTES);
        }
        delete display;
    }
    if (amiga_null_sprite) {
        FreeMem(amiga_null_sprite, NULL_SPRITE_BYTES);
        amiga_null_sprite = 0;
    }
    Audio::end();
    AmigaHardware::releaseBlitterQueue();
    if (GfxBase) {
        CloseLibrary((struct Library*)GfxBase);
        GfxBase = 0;
    }
}

bool Comanche::run()
{
    takeOver();
    long code = amiga_guest_run();
    handBack();
    // The game's own exit (int 21h AH=4Ch) is RT_GUEST_EXIT with its code; anything else is
    // a runtime stop (rt_stop's plat_exit(2)).
#ifdef PLANT_STOP_RESULT
    bool stopped = !code && false;     // tests/amiga_stop386.py --sabotage: a stop as an exit
#else
    bool stopped = !(code & RT_GUEST_EXIT);
#endif
    if (stopped) {
        amiga_report_stop();
    }
    return stopped;
}

// Takeover order and its mirror in handBack: Secret Weapons of the Luftwaffe's docs/amiga-lessons.md L2, L4;
// the template's ProductionRunner sequence, with Exec's VERTB vector in place
// of the level-3 autovector (L10, L13: PORTS and EXTER stay on Exec).
void Comanche::takeOver()
{
    oldActiView = GfxBase->ActiView;
    oldCopperList = (uint32_t*)GfxBase->copinit;
    oldEnabledDMAChannels = AmigaHardware::enabledDMAChannels();
    oldEnabledInterrupts = AmigaHardware::enabledInterrupts();
    LoadView(0);
    WaitTOF();
    WaitTOF();

    AmigaHardware::setInterrupts(INTF_ALL, false);
    AmigaHardware::clearInterruptRequests(INTF_ALL);
    AmigaHardware::setDMAChannels(DMA_ALL, false);

    // The LED filter (CIA-A PRA bit 1, set = off) as found: AdLib output has no
    // ~5 kHz low-pass (L69). No interrupt runs here to race the read-modify-write.
    oldLedFilter = *ciaapraPointer & CIAF_LED;
    *ciaapraPointer |= CIAF_LED;

    // Disarm the sprites: a write to SPRxCTL disarms one, a write to its data arms it.
    for (uint16_t n = 0; n < 8; n++) {
        spr1ctlPointer[n * 4] = 0;
    }

    // Own the VERTB and SOFTINT vectors rather than joining exec's server chain
    // or soft-interrupt queue (L10).
    vbiInterrupt.is_Node.ln_Type = NT_INTERRUPT;
    vbiInterrupt.is_Node.ln_Pri = 127;
    vbiInterrupt.is_Node.ln_Name = (char*)"Comanche VBI";
    vbiInterrupt.is_Data = 0;
    vbiInterrupt.is_Code = (void (*)())vbiHandler;
    copperInterrupt.is_Node.ln_Type = NT_INTERRUPT;
    copperInterrupt.is_Node.ln_Pri = 0;
    copperInterrupt.is_Node.ln_Name = (char*)"Comanche notes";
    copperInterrupt.is_Data = 0;
    copperInterrupt.is_Code = (void (*)())copperHandler;
    fieldInterrupt.is_Node.ln_Type = NT_INTERRUPT;
    fieldInterrupt.is_Node.ln_Pri = 0;
    fieldInterrupt.is_Node.ln_Name = (char*)"Comanche field";
    fieldInterrupt.is_Data = 0;
    fieldInterrupt.is_Code = (void (*)())fieldHandler;
    Disable();
    oldVerticalBlankVector = SysBase->IntVects[INTB_VERTB];
    oldCopperVector = SysBase->IntVects[INTB_COPER];
    oldSoftwareVector = SysBase->IntVects[INTB_SOFTINT];
    takeVectors();
    Enable();
    vectorTaken = true;
    active = this;

    AmigaHardware::setCopperList(*display->list[display->queue.shown], true);
    AmigaHardware::setDMAChannels(DMAF_MASTER | DMAF_COPPER | DMAF_RASTER, true);
    Audio::takeOver();
    AmigaHardware::setInterrupts(TAKEOVER_INTERRUPTS, true);
    if (!Input::begin()) {
        plat_log("Comanche no ciaa.resource");
    }
    // Nothing inside Wait()s except DOS calls, which run in I/O windows (L6, L7).
    Forbid();
}

void Comanche::handBack()
{
    // The view the OS shows now: the takeover loaded none, so a view here is one the OS
    // loaded since, in an I/O window (Intuition's, when the first console output opened
    // its screen: a game started by run.sh's startup-sequence has none before). Loading
    // the takeover's own (none then) would blank that screen to copinit's COLOR00.
#ifdef PLANT_HANDBACK_VIEW
    handBackView = oldActiView;         // tests/amiga_stop386.py --sabotage: the takeover's view
#else
    handBackView = GfxBase->ActiView ? GfxBase->ActiView : oldActiView;
#endif
    // The DMA channels as found, and the display's if the OS loaded a view since: with no
    // view at the takeover, graphics had bitplane and sprite DMA off (DMACONR 02D0h after
    // the hand-back, MEASURED), and the screen Intuition opened since needs both.
    handBackDMAChannels = oldEnabledDMAChannels & DMA_ALL;
#ifndef PLANT_HANDBACK_DMA                  // tests/amiga_stop386.py --sabotage: as found only
    if (handBackView && handBackView != oldActiView) {
        handBackDMAChannels |= DMAF_RASTER | DMAF_SPRITE;
    }
#endif
    Input::end();
    Audio::handBack();
    AmigaHardware::setInterrupts(INTF_ALL, false);
    AmigaHardware::clearInterruptRequests(INTF_ALL);
    filterWasOff = (*ciaapraPointer & CIAF_LED) != 0;
    *ciaapraPointer = (uint8_t)((*ciaapraPointer & ~CIAF_LED) | oldLedFilter);
    AmigaHardware::setDMAChannels(DMAF_COPPER | DMAF_RASTER | DMAF_SPRITE, false);
    // LoadView restores neither COP1LC nor the ECS border blanking (L4).
    AmigaHardware::setCopperList(CopperList(oldCopperList), true);
    *bplcon3Pointer = 0x0c00;
    AmigaHardware::setDMAChannels(DMAF_MASTER | DMAF_COPPER, true);
    if (vectorTaken) {
        Disable();
        restoreVectors();
        Enable();
        vectorTaken = false;
    }
    active = 0;
    AmigaHardware::setDMAChannels(DMA_ALL, false);
    AmigaHardware::setDMAChannels(handBackDMAChannels, true);
    AmigaHardware::clearInterruptRequests(INTF_ALL);
    *intreqPointer = INTF_SETCLR | INTF_SOFTINT;    // Exec's queue (restoreVectors)
    AmigaHardware::setInterrupts(INTF_ALL, false);
    AmigaHardware::setInterrupts(oldEnabledInterrupts & INTF_ALL, true);
    Permit();
    LoadView(handBackView);
    WaitTOF();
    WaitTOF();
    amiga_restore_status = restoreStatus();
}

// Only readable state: COP1LC and BPLCON3 are write-only. Check after the
// OS has processed the restored view, while our saved state still exists.
uint16_t Comanche::restoreStatus() const
{
    uint16_t status = 0;
    if (!active && !vectorTaken) {
        status |= 1;
    }
    if (GfxBase->ActiView == handBackView) {
        status |= 2;
    }
    if (sameVector(SysBase->IntVects[INTB_VERTB], oldVerticalBlankVector) &&
        sameVector(SysBase->IntVects[INTB_COPER], oldCopperVector) &&
        sameVector(SysBase->IntVects[INTB_SOFTINT], oldSoftwareVector)) {
        status |= 4;
    }
    if ((AmigaHardware::enabledDMAChannels() & DMA_ALL) == handBackDMAChannels) {
        status |= 8;
    }
    if ((AmigaHardware::enabledInterrupts() & INTF_ALL) ==
        (oldEnabledInterrupts & INTF_ALL)) {
        status |= 16;
    }
    if (filterWasOff) {
        status |= 32;
    }
    if ((*ciaapraPointer & CIAF_LED) == oldLedFilter) {
        status |= 64;
    }
    return status;
}

// Each vertical blank: the mouse and typematic repeat, then the field task
// (a published frame is due, D9).
void Comanche::verticalBlank()
{
    // Publish first. A delayed VBI must leave the completed buffer queued,
    // never restart the copper in the visible window. Exclude higher-level
    // IRQs across the beam check and the pointer/strobe pair only.
    Disable();
    int16_t next = display->queue.pending;
    bool shown = next >= 0 && beamLine() < 8;
    if (shown) {
        display->queue.flip();
        AmigaHardware::setCopperList(*display->list[next], true);
        amiga_display_line = beamLine();
        if (amiga_display_line >= AMIGA_COPPER_LINE) ++amiga_display_late;
        Enable();
        amiga_bitmap = display->bm[next];
        for (unsigned k = 0; k < 1 + 256 * 3 + 1; ++k) {
            amiga_colours[k] = display->colours[next][k];
        }
        ++amiga_display_count;
    } else {
        if (next >= 0) ++amiga_display_deferred;
        Enable();
    }
    ++amiga_frames;
    Input::verticalBlank();
    if (shown) {
        amiga_display_shown(display->queuedSerial);
    }
    Audio::verticalBlank();
    *intreqPointer = INTF_SETCLR | INTF_SOFTINT;
}

// Hand back interrupts and multitasking, not the display (L7): Exec's VERTB and SOFTINT
// vectors, the saved INTENA and DISK|BLITTER DMA; our copper list and
// LoadView(NULL) stay, and the keyboard and the sound run from a VERTB server (keys
// typed during the window still reach the game, the sound plays on), which counts the
// vertical blanks the OS serves.
void Comanche::beginIO()
{
    if (!vectorTaken || ioDepth++) {
        return;
    }
    ++amiga_io_windows;
    Disable();
    AmigaHardware::setInterrupts(INTF_ALL, false);
    restoreVectors();
    *intreqPointer = INTF_SETCLR | INTF_SOFTINT;    // Exec's queue; no field work in the window
    AmigaHardware::setDMAChannels(oldEnabledDMAChannels & (DMAF_DISK | DMAF_BLITTER), true);
    AmigaHardware::setInterrupts(oldEnabledInterrupts & INTF_ALL, true);
    ioKeyboardInterrupt.is_Node.ln_Type = NT_INTERRUPT;
    ioKeyboardInterrupt.is_Node.ln_Pri = 0;
    ioKeyboardInterrupt.is_Node.ln_Name = (char*)"Comanche keyboard";
    ioKeyboardInterrupt.is_Data = 0;
    ioKeyboardInterrupt.is_Code = (void (*)())ioKeyboardServer;
    ioAudioInterrupt.is_Node.ln_Type = NT_INTERRUPT;
    ioAudioInterrupt.is_Node.ln_Pri = 0;
    ioAudioInterrupt.is_Node.ln_Name = (char*)"Comanche sound";
    ioAudioInterrupt.is_Data = 0;
    ioAudioInterrupt.is_Code = (void (*)())ioAudioHandler;
    AddIntServer(INTB_VERTB, &ioKeyboardInterrupt);
    Enable();
    Permit();
}

void Comanche::endIO()
{
    if (!vectorTaken || --ioDepth) {
        return;
    }
    Forbid();
    RemIntServer(INTB_VERTB, &ioKeyboardInterrupt);
    Disable();
    // A sound interrupt still in Exec's queue (caused, not yet dispatched) leaves it
    // (X-Wing's fix of 2026-12-03): our SOFTINT vector would never dispatch it, and the
    // next window's beginIO, which resets the node's type, and Cause would link it
    // twice. The field task does that field's work.
    if (ioAudioInterrupt.is_Node.ln_Type == NT_SOFTINT) {
        Remove(&ioAudioInterrupt.is_Node);
        ioAudioInterrupt.is_Node.ln_Type = NT_INTERRUPT;
    }
    AmigaHardware::setInterrupts(INTF_ALL, false);
    takeVectors();
#ifdef PLANT_SPRITE_DMA
    AmigaHardware::setDMAChannels(DMAF_DISK | DMAF_BLITTER, false);   // tests/amiga_smoke386_sabotage.py
#else
    AmigaHardware::setDMAChannels(DMAF_DISK | DMAF_BLITTER | DMAF_SPRITE, false);   // the OS's too
#endif
    AmigaHardware::setInterrupts(TAKEOVER_INTERRUPTS, true);
    Enable();
}

// A complete palette is built only in the withdrawn back list. A present with no
// rectangles (a palette alone) also brings that bitmap up to date before queuing it.
uint32_t Comanche::buildPalette(uint16_t back)
{
    uint32_t* table = display->colours[back];
    table[0] = 256u << 16;
    for (uint16_t k = 0; k < 256 * 3; ++k) {
#ifdef PLANT_PALETTE
        table[1 + k] = (display->dac[k] & 0x1f) * 0x04104104u;   // tests/amiga_smoke386_sabotage.py
#else
        table[1 + k] = (display->dac[k] & 0x3f) * 0x04104104u;
#endif
    }
    table[1 + 256 * 3] = 0;
    for (uint16_t k = 0; k < 256; ++k) {
        display->rgb[k] = ((table[1 + k * 3] >> 24) << 16) |
                         ((table[2 + k * 3] >> 24) << 8) | (table[3 + k * 3] >> 24);
    }
    Palette24Bit palette(display->rgb, display->currentRGB, 256);
    uint32_t end = display->list[back]->setPalette24Bit(display->paletteIndex, palette, 0, 0, 255, true);
    display->paletteValid[back] = true;
    return end;
}

uint16_t Comanche::beginDisplayUpdate()
{
    Disable();
    uint16_t back = display->queue.begin();
    Enable();
    return back;
}

// The next present's palette (plat_palette): the field task's present queues it with the
// pixels it goes with, one update, so no vertical blank shows one without the other.
void Comanche::setPalette(const uint8_t* dac)
{
    for (unsigned k = 0; k < 768; ++k) display->dac[k] = dac[k];
    display->paletteValid[0] = false;
    display->paletteValid[1] = false;
}

// Kalms c2p (c2p1x1_8_c5_bm.s): d0/d1 chunky width (a multiple of 32) and
// height, d2/d3 screen offset (x a multiple of 8), a0 contiguous chunky
// pixels, a1 BitMap; saves d2-d7/a2-a6.
static void c2p(const void* chunky, int32_t w, int32_t h, int32_t x, int32_t y, struct BitMap* bitmap)
{
    register int32_t d0 __asm("d0") = w;
    register int32_t d1 __asm("d1") = h;
    register int32_t d2 __asm("d2") = x;
    register int32_t d3 __asm("d3") = y;
    register const void* a0 __asm("a0") = chunky;
    register struct BitMap* a1 __asm("a1") = bitmap;
    __asm volatile("jsr c2p1x1_8_c5_bm" : "+r"(d0), "+r"(d1), "+r"(a0), "+r"(a1)
                   : "r"(d2), "r"(d3) : "cc", "memory");
}

void Comanche::finishDisplayUpdate(uint16_t back)
{
    // Each bitmap remembers changes since its own last conversion, including
    // updates that were replaced before a VBI. Bounds originate in guest
    // painter stores; no framebuffer comparison discovers dirty pixels.
    for (uint16_t y = 0; y < SCREEN_HEIGHT;) {
        DisplayQueue::Row r = display->queue.rows[back][y];
        if (!r.hi) { ++y; continue; }
        uint16_t end = y + 1;
        if (r.lo == 0 && r.hi == SCREEN_WIDTH) {
            while (end < SCREEN_HEIGHT && display->queue.rows[back][end].lo == 0 &&
                   display->queue.rows[back][end].hi == SCREEN_WIDTH) ++end;
        }
        c2p(display->frame + y * SCREEN_WIDTH + r.lo, r.hi - r.lo,
            end - y, r.lo, y, &display->bm[back]);
        for (; y < end; ++y) display->queue.clear(back, y);
    }
    if (!display->paletteValid[back]) {
        buildPalette(back);
    }
    Disable();
    display->queuedSerial = ++display->serial;
    display->queue.queue(back);
    amiga_display_queued(display->queuedSerial);
    Enable();
}

void Comanche::present(const uint8_t* frame, const struct plat_rect* rects, int32_t n)
{
    uint16_t back = beginDisplayUpdate();
    display->frame = frame;
    for (int32_t k = 0; k < n; ++k) {
        const struct plat_rect* r = &rects[k];
        display->queue.mark(r->x0, r->y0, r->x1, r->y1);
    }
    finishDisplayUpdate(back);
}

extern "C" void plat_present(const uint8_t* frame, const struct plat_rect* rects, int32_t n)
{
    if (Comanche::application) Comanche::application->present(frame, rects, n);
}

extern "C" void plat_palette(const uint8_t* dac)
{
    if (Comanche::application) {
        Comanche::application->setPalette(dac);
    }
}

extern "C" void amiga_io_begin(void)
{
    if (Comanche::application) {
        Comanche::application->beginIO();
    }
}

extern "C" void amiga_io_end(void)
{
    if (Comanche::application) {
        Comanche::application->endIO();
    }
}
