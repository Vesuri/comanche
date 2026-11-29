// Adapted from X-Wing src/platform/amiga/Audio.cpp at eecf1ba (itself Secret Weapons of the
// Luftwaffe's): without its prerendered effects and their cache, and with the Sound
// Blaster stream (sb_stream.c) in place of its speech player (docs/upstream.md).
#include <proto/exec.h>
#include <exec/memory.h>
#include <hardware/dmabits.h>
extern "C" {
#include "fm_paula.h"
#include "sb_stream.h"
#include "amiga_platform.h"
}
#include "Audio.h"
#include "AmigaHardware.h"

// The runtime's (src/runtime386/rt386.h): the OPL's registers and key-on edges, the DSP's
// speaker, guest RAM.
extern "C" {
extern uint8_t rt_opl[256];
extern volatile uint8_t rt_opl_keyon[9];
extern uint8_t rt_sb_speaker;
extern uint8_t* rt_guest;
void rt_stop(const char* why, uint32_t a, uint32_t b) __attribute__((noreturn));
}

// Voice v plays on Paula channel v: 0 and 3 left, 1 and 2 right. The FM re-hoster has
// voices 0-2; the stream has voice 3 for the whole takeover (FM_RESERVE), as the game's
// blocks come back to back while it plays (sb_stream.c).
#define POOL_BYTES (FM_POOL_BYTES)
#define SILENCE_BYTES 4
#define AUDIO_DMA (DMAF_AUD0 | DMAF_AUD1 | DMAF_AUD2 | DMAF_AUD3)
#define PERIOD_FLOOR 124
#define GUEST_LIMIT 0x400000u       // rt386.h GUEST_BYTES
// A restart's DMA-off window: Paula goes idle only at the end of a period in
// its second-byte state, up to two outgoing periods (AUDxPER does not cut a
// countdown short; Revs, Rescue on Fractalus, Vette), capped; a loop
// restarted late still plays valid samples (fm_paula.c keeps the last
// field's loops).
#define RESTART_LINES_MAX 16

// AUDxLC, LEN, PER, VOL, DAT, 16 bytes a channel
struct Channel {
    const int8_t* volatile lc;
    volatile uint16_t len, per, vol, dat;
    uint16_t pad[2];
};
#define PAULA ((volatile Channel*)aud0ptrPointer)

static int8_t* pool = 0;
static const int8_t* silence = 0;
static int8_t* sbChip = 0;
#define SB_CHIP_BYTES (SB_SLOTS * SB_SLOT_BYTES)
static struct fm_voice pending[FM_VOICES];
static volatile bool fresh = false;
static volatile bool muted = false;
static bool running = false;
static uint32_t lastField = 0;
static const int8_t* shownLoop[FM_VOICES];
static uint16_t shownBytes[FM_VOICES], shownPeriod[FM_VOICES];

extern "C" {
volatile uint32_t amiga_audio_restarts = 0;   // FM channel restarts (diagnostics)
volatile uint32_t amiga_audio_fields = 0;     // fields the re-hoster ran (diagnostics)
}

bool Audio::begin()
{
    pool = (int8_t*)AllocMem(POOL_BYTES + SILENCE_BYTES, MEMF_CHIP | MEMF_CLEAR);
    if (!pool) return false;
    silence = pool + POOL_BYTES;
    sbChip = (int8_t*)AllocMem(SB_CHIP_BYTES, MEMF_CHIP | MEMF_CLEAR);
    if (!sbChip) return false;
    fm_ntsc = amiga_ntsc;
    fm_init(pool, POOL_BYTES);
    int8_t* slot[SB_SLOTS];
    for (uint16_t k = 0; k < SB_SLOTS; ++k) slot[k] = sbChip + k * SB_SLOT_BYTES;
    sb_stream_init(silence, slot, amiga_ntsc);
    return true;
}

void Audio::end()
{
    if (sbChip) FreeMem(sbChip, SB_CHIP_BYTES);
    sbChip = 0;
    if (pool) FreeMem(pool, POOL_BYTES + SILENCE_BYTES);
    pool = 0;
}

void Audio::takeOver()
{
    if (!pool || !sbChip) return;
    for (uint16_t c = 0; c < FM_VOICES; ++c) {
        PAULA[c].vol = 0;
        PAULA[c].lc = silence;
        PAULA[c].len = SILENCE_BYTES / 2;
        PAULA[c].per = PERIOD_FLOOR;
        shownLoop[c] = silence;
        shownBytes[c] = SILENCE_BYTES;
        shownPeriod[c] = PERIOD_FLOOR;
    }
    AmigaHardware::setDMAChannels(AUDIO_DMA, true);
    lastField = amiga_frames;
    running = true;
}

void Audio::handBack()
{
    running = false;
    for (uint16_t c = 0; c < FM_VOICES; ++c) {
        PAULA[c].vol = 0;
    }
    AmigaHardware::setDMAChannels(AUDIO_DMA, false);
}

void Audio::service()
{
    if (!running) return;
    // The OPL state between two ticks' writes (Secret Weapons of the Luftwaffe's
    // docs/irq-plan.md I5): the field task runs at interrupt level, the tick masked for
    // the copy.
    typedef uint32_t __attribute__((may_alias)) Long;
    static uint8_t opl[256] __attribute__((aligned(4)));
    static uint8_t keyon[9];
    Disable();
    for (uint16_t k = 0; k < 256; k += 4) *(Long*)(opl + k) = *(const Long*)(rt_opl + k);
    for (uint16_t k = 0; k < 9; ++k) keyon[k] = rt_opl_keyon[k];
    Enable();
    struct fm_voice v[FM_VOICES];
#ifndef PLANT_FM_FIELD
    fm_field(opl, keyon, FM_RESERVE(SB_VOICE), v);  // tests/amiga_smoke386_sabotage.py: never
#else
    (void)keyon;
    return;
#endif
    ++amiga_audio_fields;
    Disable();
    for (uint16_t c = 0; c < FM_VOICES; ++c) {
        // a restart the vertical blank has not staged yet still happens
        if (fresh && pending[c].restart) v[c].restart = 1;
        pending[c] = v[c];
    }
    fresh = true;
    Enable();
}

static void waitLines(uint16_t lines)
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

// The stream first, at the top of the vertical blank: its writes land early in the
// field, as sb_stream.c counts on.
static void stream()
{
    uint32_t now = amiga_frames, fields = now - lastField;
    lastField = now;
    if (!fields) return;
    struct sb_paula p;
    sb_stream_field(fields, rt_sb_speaker, &p);
    if (p.write) {
        PAULA[SB_VOICE].lc = p.lc;  // taken at the end of the loop playing
        PAULA[SB_VOICE].len = p.words;
    }
    PAULA[SB_VOICE].per = p.period;
    PAULA[SB_VOICE].vol = muted ? 0 : p.volume;
}

void Audio::verticalBlank()
{
    if (!running) return;
    stream();
    if (!fresh) return;
    fresh = false;
    uint16_t restart = 0, outgoing = 0;
    for (uint16_t c = 0; c < FM_VOICES; ++c) {
        if (c == SB_VOICE) continue;
        const struct fm_voice& v = pending[c];
        if (muted || !v.loop) {
            PAULA[c].vol = 0;   // silence: the loop plays on, unheard
            continue;
        }
        // A silent attack still starts its PCM and latches its repeat segment.
        if (v.restart) {
            restart |= DMAF_AUD0 << c;
            if (shownPeriod[c] > outgoing) outgoing = shownPeriod[c];
            PAULA[c].vol = 0;
            continue;
        }
        if (v.loop != shownLoop[c] || v.bytes != shownBytes[c]) {
            PAULA[c].lc = v.loop;   // latched at the running loop's end
            PAULA[c].len = v.bytes / 2;
        }
        PAULA[c].per = v.period;
        PAULA[c].vol = v.volume;
        shownLoop[c] = v.loop;
        shownBytes[c] = v.bytes;
        shownPeriod[c] = v.period;
    }
    if (!restart) return;
    *dmaconPointer = restart;
    uint16_t lines = (2u * outgoing + 226) / 227 + 2;
    waitLines(lines < RESTART_LINES_MAX ? lines : RESTART_LINES_MAX);
    for (uint16_t c = 0; c < FM_VOICES; ++c) {
        if (!(restart & (DMAF_AUD0 << c))) continue;
        const struct fm_voice& v = pending[c];
        PAULA[c].lc = v.loop;
        PAULA[c].len = v.bytes / 2;
        PAULA[c].per = v.period;
        PAULA[c].vol = v.volume;
        shownLoop[c] = v.loop;
        shownBytes[c] = v.bytes;
        shownPeriod[c] = v.period;
        ++amiga_audio_restarts;
    }
    *dmaconPointer = DMAF_SETCLR | restart;
}

void Audio::mute(bool on)
{
    muted = on;
    if (on) {
        for (uint16_t c = 0; c < FM_VOICES; ++c) {
            PAULA[c].vol = 0;
        }
        if (running) {
            Disable();
            sb_stream_flush();
            PAULA[SB_VOICE].lc = silence;   // what the voice holds plays out unheard
            PAULA[SB_VOICE].len = SILENCE_BYTES / 2;
            Enable();
        }
    } else {
        fresh = true;   // the next vertical blank restores the volumes
    }
}

extern "C" void amiga_audio_service(void)
{
    Audio::service();
}

// DSP 14h (devices386.c, plat_sb_block): the block's guest bytes (unsigned) converted to
// signed in a free Chip slot, padded with a zero to an even length, queued on the stream.
// A block the stream cannot follow (over a slot, under three fields) is a loud stop; with
// every slot held the block is dropped and counted (sb_dropped).
extern "C" void plat_sb_block(uint32_t linear, uint32_t bytes, uint32_t rate)
{
    if (!sbChip) return;
    uint32_t even = (bytes + 1) & ~1u;
    uint32_t field = amiga_ntsc ? rate * 119665u / 7159090u : rate * 71051u / 3546895u;  // samples a field
    if (even > SB_SLOT_BYTES || bytes < 3 * field + 3 || linear + bytes > GUEST_LIMIT) {
        rt_stop("a Sound Blaster block the stream cannot play (linear, bytes)", linear, bytes);
    }
    Disable();
    int s = sb_stream_free();
    Enable();
    if (s < 0) return;
    int8_t* chip = sbChip + s * SB_SLOT_BYTES;
    const uint8_t* src = rt_guest + linear;
    for (uint32_t k = 0; k < bytes; ++k) chip[k] = (int8_t)(src[k] ^ 0x80);
    if (bytes & 1) chip[bytes] = 0;
#ifndef PLANT_SB_QUEUE
    Disable();
    sb_stream_block(s, even, rate);     // tests/amiga_smoke386_sabotage.py: never queued
    Enable();
#endif
}

// DSP D0h on a playing block or a reset (1), D4h (0).
extern "C" void plat_sb_halt(uint8_t halted)
{
    Disable();
    sb_stream_halt(halted);
    Enable();
}
