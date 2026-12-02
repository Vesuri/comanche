// Adapted from X-Wing src/platform/amiga/Audio.cpp at eecf1ba (itself Secret Weapons of the
// Luftwaffe's): without its prerendered effects and their cache, and with the game's
// digital channels (pcm_paula.c, pcm386.c) in place of its speech player (docs/upstream.md).
#include <proto/exec.h>
#include <exec/memory.h>
#include <hardware/dmabits.h>
extern "C" {
#include "fm_paula.h"
#include "pcm_paula.h"
#include "amiga_platform.h"
void pcm386_pool(int8_t* chip, uint32_t bytes);
}
#include "Audio.h"
#include "AmigaHardware.h"

// The runtime's (src/runtime386/rt386.h): the OPL's registers and key-on edges, the DSP's
// speaker.
extern "C" {
extern uint8_t rt_opl[256];
extern volatile uint8_t rt_opl_keyon[9];
extern uint8_t rt_sb_speaker;
}

// Voice v plays on Paula channel v: 0 and 3 left, 1 and 2 right. The FM re-hoster has the
// voices no digital channel holds; a channel takes voice 3, 2, 1 or 0 while it plays
// (pcm_paula.c, FM_RESERVE). The channels' samples are copied to PCM_POOL_BYTES of Chip,
// a bank at a time (pcm386.c): the three banks of flight hold 287,113 bytes (MEASURED).
#define POOL_BYTES (FM_POOL_BYTES)
#define PCM_POOL_BYTES (320u * 1024u)
#define SILENCE_BYTES 4
#define AUDIO_DMA (DMAF_AUD0 | DMAF_AUD1 | DMAF_AUD2 | DMAF_AUD3)
#define PERIOD_FLOOR 124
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
static int8_t* pcmChip = 0;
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
    pcmChip = (int8_t*)AllocMem(PCM_POOL_BYTES, MEMF_CHIP);
    if (!pcmChip) return false;
    fm_ntsc = amiga_ntsc;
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
    if (pool) FreeMem(pool, POOL_BYTES + SILENCE_BYTES);
    pool = 0;
}

void Audio::takeOver()
{
    if (!pool || !pcmChip) return;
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
    pcm_clear();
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
    struct fm_voice v[FM_VOICES], pcm[FM_VOICES];
    uint16_t held = pcm_field(amiga_frames, pcm);
#ifndef PLANT_FM_FIELD
    fm_field(opl, keyon, held, v);  // tests/amiga_smoke386_sabotage.py: never
#else
    (void)keyon;
    return;
#endif
    for (uint16_t c = 0; c < FM_VOICES; ++c) {
        if (!(held & FM_RESERVE(c))) continue;
        v[c] = pcm[c];
        if (!rt_sb_speaker) v[c].volume = 0;    // DSP D3h: the speaker off
    }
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

void Audio::verticalBlank()
{
    if (!running) return;
    if (!fresh) return;
    fresh = false;
    uint16_t restart = 0, outgoing = 0;
    for (uint16_t c = 0; c < FM_VOICES; ++c) {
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
    } else {
        fresh = true;   // the next vertical blank restores the volumes
    }
}

extern "C" void amiga_audio_service(void)
{
    Audio::service();
}
