// Adapted from X-Wing src/platform/amiga/Audio.cpp at eecf1ba (itself Secret Weapons of the
// Luftwaffe's): without its prerendered effects and their cache, with the game's digital
// channels (pcm_paula.c, pcm386.c) in place of its speech player, and the shared DOS audio's
// re-hoster and Paula backend (src/audio, AmigaXDev) in place of its own (docs/upstream.md).
#include <proto/exec.h>
#include <exec/memory.h>
#include <hardware/dmabits.h>
extern "C" {
#include "fm_paula.h"
#include "paula_out.h"
#include "pcm_paula.h"
#include "amiga_platform.h"
void pcm386_pool(int8_t* chip, uint32_t bytes);
}
#include "Audio.h"
#include "AmigaHardware.h"

// The runtime's (src/runtime386/rt386.h): the OPL's registers, key-on edges and their
// periods, the DSP's speaker.
extern "C" {
extern uint8_t rt_opl[256];
extern volatile uint8_t rt_opl_keyon[9];
extern uint32_t rt_opl_keyon_at[9];
extern uint8_t rt_sb_speaker;
}

// Voice v plays on Paula channel v: 0 and 3 left, 1 and 2 right. The FM re-hoster has the
// voices no digital sample holds; at most two distinct samples take voices, the loudest
// after the driver's shift, preferring 3 and 2 while they play
// (pcm_paula.c, FM_RESERVE), lent to it in the backend's terms (its commands at the next
// vertical blank). The channels' samples are copied to PCM_POOL_BYTES of Chip, a bank at a
// time (pcm386.c): the three banks of flight hold 287,113 bytes (MEASURED).
#define POOL_BYTES (FM_POOL_BYTES)
#define PCM_POOL_BYTES (320u * 1024u)
#define AUDIO_DMA (DMAF_AUD0 | DMAF_AUD1 | DMAF_AUD2 | DMAF_AUD3)
// The backend (src/audio/paula_out.h): every command plays AUDIO_DELAY fields after the
// field that made it, a key-on's restart at its tick's time plus AUDIO_DELAY + 1.5 fields
// (the music driver keys notes on in the game's IRQ0, 65.0 Hz, not locked to the field).
// The delay covers the lag from a key-on to the field task that sees it (MEASURED on the
// 68030 model, make smoke: delay 0 left a restart late, 1 none). No quarter-field steps
// (owner, 2026-12-11): on the 68030 they cost about 4% of flight and 13% of the title
// against about 2.5% and none without them (tools/perf_meter.py, four runs an arm). A
// key-on's restart still starts from the first interrupt at or after its time: the CIA tick,
// the vertical blank or the copper's quarter-field interrupts (Comanche.cpp, Audio::step),
// without which a start came up to 180 lines after it (MEASURED, make smoke).
#define AUDIO_DELAY 1
#define AUDIO_STEPS 0

static int8_t* pool = 0;
static const int8_t* silence = 0;
static int8_t* pcmChip = 0;
static bool running = false;

extern "C" {
volatile uint32_t amiga_audio_fields = 0;     // fields the re-hoster ran (diagnostics)
volatile uint32_t amiga_audio_step_irqs = 0;  // the copper's quarter-field interrupts taken

// The backend's platform calls.
void plat_paula_dma(uint16_t bits)
{
    *dmaconPointer = bits;
}

void plat_paula_wait(uint16_t lines)
{
    uint16_t line = *vhposrPointer >> 8;
    while (lines) {
        uint16_t now = *vhposrPointer >> 8;
        if (now != line) {
            line = now;
            --lines;
        }
    }
}
}

// The beam's line: VPOSR's V8 with VHPOSR's V7-V0.
static uint16_t beamLine()
{
    uint16_t hi, lo;
    do {
        hi = *vposrPointer;
        lo = *vhposrPointer;
    } while (hi != *vposrPointer);
    return (uint16_t)(((hi & 1) << 8) | (lo >> 8));
}

bool Audio::begin()
{
    pool = (int8_t*)AllocMem(POOL_BYTES + PO_SILENCE_BYTES, MEMF_CHIP | MEMF_CLEAR);
    if (!pool) return false;
    silence = pool + POOL_BYTES;
    pcmChip = (int8_t*)AllocMem(PCM_POOL_BYTES, MEMF_CHIP);
    if (!pcmChip) return false;
    fm_ntsc = amiga_ntsc;
    po_init((volatile struct po_channel*)aud0ptrPointer, silence, AUDIO_DELAY, AUDIO_STEPS);
    fm_init(pool, POOL_BYTES);
    pcm_init(silence, amiga_ntsc);
    pcm386_pool(pcmChip, PCM_POOL_BYTES);
    return true;
}

void Audio::end()
{
    pcm386_pool(0, 0);
    if (pcmChip) FreeMem(pcmChip, PCM_POOL_BYTES);
    pcmChip = 0;
    if (pool) FreeMem(pool, POOL_BYTES + PO_SILENCE_BYTES);
    pool = 0;
}

void Audio::takeOver()
{
    if (!pool || !pcmChip) return;
    po_start();                 // the channels on silence, their DMA on
    running = true;
}

void Audio::handBack()
{
    running = false;
    Disable();
    po_stop();                  // volume 0, the channels' DMA off
    Enable();
    pcm_clear();
}

void Audio::service()
{
    if (!running) return;
    // The OPL state between two ticks' writes (Secret Weapons of the Luftwaffe's
    // docs/irq-plan.md I5): the field task runs at interrupt level, the tick masked for
    // the copy. The runtime keeps no rhythm drums' counts: the game never sets BDh's rhythm
    // bit (MEASURED, the sound references).
    typedef uint32_t __attribute__((may_alias)) Long;
    static uint8_t opl[256] __attribute__((aligned(4)));
    static uint8_t keyon[FM_KEYS];
    static uint32_t keyonAt[FM_SOURCES] __attribute__((aligned(4)));
    Disable();
    for (uint16_t k = 0; k < 256; k += 4) *(Long*)(opl + k) = *(const Long*)(rt_opl + k);
    for (uint16_t k = 0; k < 9; ++k) {
        keyon[k] = rt_opl_keyon[k];
        keyonAt[k] = rt_opl_keyon_at[k];
    }
    Enable();
    struct fm_voice v[FM_VOICES], pcm[FM_VOICES];
    uint16_t held = pcm_field(amiga_frames, pcm);
#ifndef PLANT_FM_FIELD
    fm_field(opl, keyon, held, v);  // tests/amiga_smoke386_sabotage.py: never
#else
    return;
#endif
    uint8_t lent = 0;
    for (uint16_t c = 0; c < FM_VOICES; ++c) {
        if (!(held & FM_RESERVE(c))) continue;
        lent |= (uint8_t)(1u << c);
        v[c] = pcm[c];
        if (!rt_sb_speaker) v[c].volume = 0;    // DSP D3h: the speaker off
    }
    ++amiga_audio_fields;
    Disable();
    po_field(v, lent, keyon, keyonAt);
    Enable();
}

void Audio::verticalBlank()
{
    if (!running) return;
    Disable();
    po_vblank();
    Enable();
}

// The copper's interrupts at the field's quarters (Comanche.cpp): the restarts due.
void Audio::step()
{
    if (!running) return;
    ++amiga_audio_step_irqs;
    uint16_t line = beamLine();
    Disable();
    po_step(line);
    Enable();
}

extern "C" void amiga_audio_service(void)
{
    Audio::service();
}

// The CIA interrupt that posts an IRQ0 period (clock386.c pit_tick), at its entry with the
// periods posted before it: a key-on stamped after it (rt_opl_keyon_at, a larger count)
// finds this tick's time.
extern "C" void amiga_audio_tick(uint32_t posted)
{
    if (!running) return;
#ifndef PLANT_KEYON_AT_FIELD
    po_tick(posted, beamLine());    // tests/amiga_smoke386_sabotage.py: no tick kept
#else
    (void)posted;
#endif
}
