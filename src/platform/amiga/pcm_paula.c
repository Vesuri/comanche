/* The game's digital channels on Paula (pcm_paula.h). Written for this project.
 *
 * At a DSP block the mixer has not yet run for it (the IRQ 7 handler (root, 03967h) starts
 * the block, then calls the mixer), so a channel's state is the one the mixer's last call
 * left, changed only by the driver's plays and queues since: a play (root, 0673Ah) sets
 * the sample, its length and step, the position 4.0 and the shift; a queue (root, 06806h)
 * sets the sample to follow, which the mixer takes at the playing one's end ((root,
 * 06A50h ...): the next's length, step and shift, the position 4.0, the sample at offset
 * 4 read without the end check). The state the last call left is predicted here, by the
 * mixer's arithmetic over PCM_BLOCK samples, so a block whose channel differs from it
 * shows the driver's change.
 *
 * Paula plays a sample's bytes after its header from their Chip copy at the step's rate:
 * the voice restarts on a play, the queued sample is latched (AUDxLC/LEN, taken at the
 * end of the loop playing: the sample itself when it repeats, the silent loop when the
 * next is the driver's silence), and the voice goes back to the music once the driver
 * shows the channel silent. At most two distinct samples sound, ranked by the cached
 * power with the channel's shift applied; a newer instance restarts its existing voice.
 * Displaced channels keep their timeline and can return. A queued sample's period and volume are
 * set at the field its latch is taken, as the voice's durations give it. The voice's
 * playback starts with the state the mixer starts from, so the voice runs level with the
 * mixer's calls, PCM_BLOCK samples ahead of the PC's output (whose DMA plays the half the
 * mixer filled after the one playing): its plays are heard a block earlier than on the
 * PC (DERIVED from the handler). */
#include "pcm_paula.h"

#define PERIOD_FLOOR 124
#define PAL_CLOCK 3546895u
#define NTSC_CLOCK 3579545u
#define PAL_FIELD 71051u            /* colour clocks a field: 313 lines of 227 */
#define NTSC_FIELD 59833u           /* 263 of 227.5 */

volatile uint32_t pcm_blocks, pcm_starts, pcm_latches, pcm_releases;
volatile uint8_t pcm_action[PCM_CHANNELS];

enum { NONE = PCM_NONE, START = PCM_START, LATCH = PCM_LATCH, RELEASE = PCM_RELEASE };

/* What a block decided for a channel, for the field task. */
struct staged {
    uint8_t action;
    struct pcm_sample cur, loop;
    uint32_t base, nbase;
    uint16_t per, nper;
    uint8_t vol, nvol;
};

struct chan {
    struct pcm_chan exp;            /* the state the next block shows if the driver does nothing */
    uint8_t have, on;
    /* the field task's */
    int8_t voice;
    uint8_t restart, active;
    uint32_t began, order, suppressed;
    struct pcm_sample cur, loop;
    uint32_t base, nbase;
    uint16_t per, nper;
    uint8_t vol, nvol;
    uint32_t anchor;                /* the field the playing segment ends (latches are taken) */
    uint32_t loop_fields;           /* the latched loop's length in fields */
};

static struct chan chans[PCM_CHANNELS];
static struct staged stage[PCM_CHANNELS];
static volatile uint8_t writing;
static volatile uint32_t staged_seq;
static uint32_t taken_seq;
static const int8_t *silent;
static uint32_t clock_hz, field_clocks;
static uint32_t generation, order;

/* Mean square ranks RMS loudness without a square root. The sample length is a word,
 * so even 65530 bytes of -128 fit the 32-bit sum. Never scanned by the field task. */
uint32_t pcm_power(const int8_t *pcm, uint32_t bytes)
{
    uint32_t sum = 0;
    for (uint32_t i = 0; i < bytes; ++i) {
        int32_t v = pcm[i];
        sum += (uint32_t)(v * v);
    }
#ifdef PLANT_PCM_POWER
    (void)sum;
    return bytes ? 1 : 0;           /* tests/test_pcm_paula.py: every sample equally loud */
#else
    return bytes ? sum / bytes : 0;
#endif
}

void pcm_init(const int8_t *silence, uint8_t ntsc)
{
    silent = silence;
    clock_hz = ntsc ? NTSC_CLOCK : PAL_CLOCK;
    field_clocks = ntsc ? NTSC_FIELD : PAL_FIELD;
    for (uint16_t c = 0; c < PCM_CHANNELS; ++c) {
        chans[c].voice = -1;
        chans[c].restart = 0;
    }
    pcm_clear();
}

void pcm_clear(void)
{
    writing = 1;
    for (uint16_t c = 0; c < PCM_CHANNELS; ++c) {
        chans[c].have = 0;
        chans[c].on = 0;
        stage[c].action = RELEASE;
    }
    writing = 0;
    ++staged_seq;
}

static uint16_t period_of(uint32_t step, uint32_t rate)
{
    if (!step || !rate) return 65535;
    uint32_t p = (((clock_hz << 4) / rate) << 12) / step;
    if (p < PERIOD_FLOOR) p = PERIOD_FLOOR;
    return p > 65535 ? 65535 : (uint16_t)p;
}

static uint8_t volume_of(uint8_t shift)
{
    return shift < 6 ? (uint8_t)(PCM_VOLUME >> shift) : 0;
}

static int audible(uint32_t base, uint32_t step, uint32_t lim)
{
    return base != PCM_SILENT && step != 0 && lim > PCM_HEADER + 1;
}

/* The samples a channel at `pos` reads before its end check fails: the mixer's
 * (root, 06AEAh) loop; 0xffffffff when it never fails within `most`. */
static uint32_t to_end(uint32_t pos, uint32_t lim, uint32_t step, uint32_t most)
{
    if ((pos >> 16) >= lim) return 0;
    if (!step || lim > 0xffffu) return 0xffffffffu;
    uint32_t end = lim << 16;
    if (end + step < end) {         /* the position can wrap: count them one by one */
        uint32_t n = 0;
        while (n < most && (pos >> 16) < lim) {
            pos += step;
            ++n;
        }
        return n < most ? n : 0xffffffffu;
    }
    return (end + step - 1 - pos) / step;
}

/* A channel at its end ((pos >> 16) >= lim): the next sample is what the mixer reads
 * first, from its start. */
static void normalize(struct pcm_chan *c)
{
    if (c->base != PCM_SILENT && (c->pos >> 16) >= c->lim) {
        c->base = c->next;
        c->lim = c->nlim;
        c->step = c->nstep;
        c->shift = c->nshift;
        c->pos = PCM_HEADER << 16;
    }
}

/* The mixer's PCM_BLOCK samples over a channel: its state at the next block. */
static void advance(struct pcm_chan *c)
{
    uint32_t left = PCM_BLOCK;
#ifdef PLANT_PCM_PREDICT
    c->pos += left * c->step;       /* tests/test_pcm_paula.py: the end ignored */
    return;
#endif
    while (left) {
        uint32_t k = to_end(c->pos, c->lim, c->step, left);
        if (k >= left) {
            c->pos += left * c->step;
            return;
        }
        c->pos += k * c->step;
        left -= k;
        /* the end: the next sample, its byte at offset 4 read at once */
        c->base = c->next;
        c->lim = c->nlim;
        c->step = c->nstep;
        c->shift = c->nshift;
        c->pos = (PCM_HEADER << 16) + c->step;
        --left;
    }
}

static void stage_silence(struct staged *s, const struct pcm_chan *o, uint32_t rate)
{
    s->loop.pcm = silent;
    s->loop.bytes = 4;
    s->loop.power = 0;
    s->nbase = PCM_SILENT;
    s->nper = period_of(o->step, rate);
    s->nvol = volume_of(o->shift);
}

static int resolve_one(pcm_resolve_fn resolve, uint32_t base, uint32_t lim, struct pcm_sample *s)
{
    uint32_t g = generation;
    int ok = resolve(base, lim, s, &g);
    if (g != generation) {
        generation = g;
        return -1;                  /* every copy moved */
    }
    return ok;
}

void pcm_block(const struct pcm_chan ch[PCM_CHANNELS], uint32_t rate, pcm_resolve_fn resolve)
{
    struct staged next[PCM_CHANNELS];
    struct pcm_chan obs[PCM_CHANNELS];
    ++pcm_blocks;
    int moved = 0;
    for (int pass = 0; pass < 2; ++pass) {
        moved = 0;
        for (uint16_t c = 0; c < PCM_CHANNELS; ++c) {
            next[c].action = NONE;
            obs[c] = ch[c];
            normalize(&obs[c]);
        }
        for (uint16_t c = 0; c < PCM_CHANNELS && !moved; ++c) {
            struct chan *h = &chans[c];
            const struct pcm_chan *o = &obs[c];
            struct staged *s = &next[c];
            if (!audible(o->base, o->step, o->lim)) {
#ifndef PLANT_PCM_RELEASE
                if (h->on) s->action = RELEASE;     /* tests/test_pcm_paula.py: kept */
#endif
                continue;
            }
            int changed = pass || !h->have || !h->on || o->base != h->exp.base || o->pos != h->exp.pos ||
                          o->step != h->exp.step || o->lim != h->exp.lim || o->shift != h->exp.shift;
            int queued = o->next != h->exp.next || o->nstep != h->exp.nstep ||
                         o->nshift != h->exp.nshift || o->nlim != h->exp.nlim;
#ifdef PLANT_PCM_LATCH
            queued = 0;             /* tests/test_pcm_paula.py: never latched */
#endif
            if (changed) {
                int r = resolve_one(resolve, o->base, o->lim, &s->cur);
                if (r < 0) {
                    moved = 1;
                    break;
                }
                if (!r) {
                    if (h->on) s->action = RELEASE;
                    continue;
                }
                s->action = START;
                s->base = o->base;
                uint32_t skip = ((o->pos >> 16) - PCM_HEADER) & ~1u;
                if (skip >= s->cur.bytes) skip = s->cur.bytes - 2;
                s->cur.pcm += skip;
                s->cur.bytes -= skip;
                s->per = period_of(o->step, rate);
                s->vol = volume_of(o->shift);
            } else if (queued) {
                s->action = LATCH;
            } else {
                continue;
            }
            /* what follows the playing sample: the next, itself when it repeats, or silence */
            if (audible(o->next, o->nstep, o->nlim)) {
                int r = resolve_one(resolve, o->next, o->nlim, &s->loop);
                if (r < 0) {
                    moved = 1;
                    break;
                }
                if (r) {
                    s->nbase = o->next;
                    s->nper = period_of(o->nstep, rate);
                    s->nvol = volume_of(o->nshift);
                    continue;
                }
            }
            stage_silence(s, o, rate);
        }
        if (!moved) break;
    }
    writing = 1;
    for (uint16_t c = 0; c < PCM_CHANNELS; ++c) {
        struct chan *h = &chans[c];
        if (moved) {                /* the copies moved twice in one block: nothing plays */
            next[c].action = h->on ? RELEASE : NONE;
            obs[c].base = PCM_SILENT;
        }
        if (next[c].action != NONE) {
            /* a start the field task has not taken yet still happens, with the latest latch */
            if (stage[c].action == START && next[c].action == LATCH && staged_seq != taken_seq) {
                stage[c].loop = next[c].loop;
                stage[c].nbase = next[c].nbase;
                stage[c].nper = next[c].nper;
                stage[c].nvol = next[c].nvol;
            } else {
                stage[c] = next[c];
            }
        }
        pcm_action[c] = next[c].action;
        if (next[c].action == START) h->on = 1;
        if (next[c].action == RELEASE) h->on = 0;
        h->exp = obs[c];
        advance(&h->exp);
        normalize(&h->exp);
        h->have = 1;
    }
    writing = 0;
    ++staged_seq;
}

static uint32_t fields_of(uint32_t bytes, uint16_t per)
{
    uint32_t n = bytes * per / field_clocks;
    return n ? n : 1;
}

/* Current segment, independently of whether it has a physical voice. A displaced
 * rotor can return at its current position; a one-shot never waits to play later. */
static int in_loop(const struct chan *h, uint32_t field)
{
    return field >= h->anchor;
}

static uint32_t base_at(const struct chan *h, uint32_t field)
{
    return in_loop(h, field) && h->nbase != PCM_SILENT ? h->nbase : h->base;
}

static uint32_t score(const struct chan *h, uint32_t field)
{
    if (!h->active || h->suppressed == base_at(h, field)) return 0;
    int loop = in_loop(h, field);
    /* A field estimates the end only to a field: leave the one-shot's tail on its
     * voice until the driver releases it. Never bring back an expired displaced one. */
    uint32_t power = loop ? (h->nbase == PCM_SILENT ?
                            (h->voice >= 0 ? h->cur.power : 0) : h->loop.power) : h->cur.power;
    uint32_t vol = loop ? h->nvol : h->vol;
#ifdef PLANT_PCM_SHIFT
    vol = PCM_VOLUME;              /* tests/test_pcm_paula.py: the driver's shift ignored */
#endif
    return power * vol * vol;
}

uint16_t pcm_field(uint32_t field, struct fm_voice *voice)
{
    if (!writing && staged_seq != taken_seq) {
        taken_seq = staged_seq;
        for (uint16_t c = 0; c < PCM_CHANNELS; ++c) {
            struct chan *h = &chans[c];
            struct staged *s = &stage[c];
            switch (s->action) {
            case START:
                h->restart = 1;
                h->active = 1;
                h->suppressed = 0;
                h->order = ++order;
                h->cur = s->cur;
                h->base = s->base;
                h->per = s->per;
                h->vol = s->vol;
                h->began = field;
                h->anchor = field + fields_of(h->cur.bytes, h->per);
                ++pcm_starts;
                break;
            case LATCH:
                /* What is playing now stays until its next end, even without a voice. */
                if (in_loop(h, field)) {
                    h->cur = h->loop;
                    h->base = h->nbase;
                    h->per = h->nper;
                    h->vol = h->nvol;
                    h->began = h->anchor + ((field - h->anchor) / h->loop_fields) * h->loop_fields;
                    h->anchor = h->began + h->loop_fields;
                }
                ++pcm_latches;
                break;
            case RELEASE:
                h->active = 0;
                h->restart = 0;
                break;
            }
            if (s->action == START || s->action == LATCH) {
                h->loop = s->loop;
                h->nbase = s->nbase;
                h->nper = s->nper;
                h->nvol = s->nvol;
                h->loop_fields = fields_of(h->loop.bytes, h->nper);
            }
            s->action = NONE;
        }
    }
    /* One instance per sample. A newer play takes the old voice and restarts it;
     * the older driver's instance must not reappear when that newer play ends. */
    for (uint16_t c = 0; c < PCM_CHANNELS; ++c)
        if (chans[c].suppressed != base_at(&chans[c], field)) chans[c].suppressed = 0;
#ifndef PLANT_PCM_DUPLICATE
    for (uint16_t c = 0; c < PCM_CHANNELS; ++c) {
        struct chan *h = &chans[c];
        if (!score(h, field)) continue;
        for (uint16_t k = 0; k < PCM_CHANNELS; ++k) {
            struct chan *old = &chans[k];
            if (old->active && old->order < h->order && base_at(old, field) == base_at(h, field)) {
                old->suppressed = base_at(old, field);
                if (h->voice < 0 && old->voice >= 0) {
                    h->voice = old->voice;
                    h->restart = 1;
                }
                old->voice = -1;
            }
        }
    }
#endif
    uint8_t selected[PCM_CHANNELS] = {0};
    for (uint16_t n = 0; n < PCM_VOICES; ++n) {
        int best = -1;
        uint32_t loudest = 0;
        for (uint16_t c = 0; c < PCM_CHANNELS; ++c) {
            uint32_t level = score(&chans[c], field);
#ifdef PLANT_PCM_LOUDEST
            level = level ? PCM_CHANNELS - c : 0; /* channel order instead of loudness */
#endif
            if (!selected[c] && (level > loudest || (level && level == loudest &&
                best >= 0 && chans[c].voice >= 0 && chans[best].voice < 0))) {
                best = c;
                loudest = level;
            }
        }
        if (best < 0) break;
        selected[best] = 1;
    }
#ifdef PLANT_PCM_LIMIT
    for (uint16_t c = 0; c < PCM_CHANNELS; ++c) selected[c] = score(&chans[c], field) != 0;
#endif
    uint16_t held = 0;
    for (uint16_t c = 0; c < PCM_CHANNELS; ++c) {
        struct chan *h = &chans[c];
        if (!selected[c] && h->voice >= 0) {
            ++pcm_releases;
            h->voice = -1;
        }
        if (h->voice >= 0) held |= (uint16_t)(1u << h->voice);
    }
    uint16_t mask = 0;
    for (uint16_t c = 0; c < PCM_CHANNELS; ++c) {
        struct chan *h = &chans[c];
        if (!selected[c]) {
            h->restart = 0;
            continue;
        }
        if (h->voice < 0) {
#ifdef PLANT_PCM_RETURN
            if (!h->restart) continue; /* a displaced rotor never returns */
#endif
            static const int8_t prefer[FM_VOICES] = {3, 2, 1, 0};
            for (uint16_t k = 0; k < FM_VOICES; ++k) {
#ifdef PLANT_PCM_VOICE
                held = 0;           /* tests/test_pcm_paula.py: every channel on voice 3 */
#endif
                if (!(held >> prefer[k] & 1)) {
                    h->voice = prefer[k];
                    held |= (uint16_t)(1u << prefer[k]);
                    h->restart = 1;
                    break;
                }
            }
        }
        int loop = in_loop(h, field);
        const struct pcm_sample *s = loop ? &h->loop : &h->cur;
        uint16_t per = loop ? h->nper : h->per;
        struct fm_voice *v = &voice[(uint8_t)h->voice];
        v->channel = -1;
        v->steps = 0;
        if (h->restart) {
            uint32_t elapsed = field - (loop ? h->anchor : h->began);
            uint32_t skip = elapsed * field_clocks / per;
            if (loop) skip %= s->bytes;
            if (skip >= s->bytes) skip = s->bytes - 2;
            skip &= ~1u;
            v->loop = s->pcm + skip;
            v->bytes = (uint16_t)(s->bytes - skip);
            v->restart = 1;
            h->restart = 0;
        } else {
            v->loop = h->loop.pcm;
            v->bytes = (uint16_t)h->loop.bytes;
            v->restart = 0;
        }
        v->period = per;
        v->volume = loop ? h->nvol : h->vol;
        mask |= FM_RESERVE(h->voice);
    }
    return mask;
}
