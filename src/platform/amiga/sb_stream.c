/* The Sound Blaster stream on Paula (sb_stream.h). Written for this project after X-Wing's
 * src/platform/amiga/sb_play.c at eecf1ba: its field accounting (the samples a field at
 * the rate's Paula period, 24.8, PAL 313 lines of 227 colour clocks, NTSC 263 of 227.5),
 * its silent loop and its converted Chip blocks; the chunks and restarts replaced by the
 * latch, as Comanche's blocks come back to back (MEASURED: 2,048 bytes at time constant
 * A6h, about 11,111 Hz, from two buffers in turn, each started by the IRQ 7 handler at
 * (root, 38A0h) as the one before ends).
 *
 * Paula plays a loop from AUDxLC/AUDxLEN and takes the registers again at its end. The
 * voice plays the 4-byte silence between blocks, so a block written there starts within
 * four samples. Once a block plays (a field after its write), the registers take the next
 * block, or the silence when none is waiting: Paula moves to it at the block's end. The
 * end is counted from the samples a field; a block counts as ended a quarter field after
 * that (the write's lateness in the vertical blank and the silence's four samples fit
 * well inside), and from then the registers may change again. Every block is at least
 * three fields long (Audio.cpp checks it), so the registers never change before Paula
 * has taken them.
 *
 * A block that starts from silence waits SB_LEAD_FIELDS fields first, so that the next,
 * which the game sends when the DSP model's block ends (the CIA-B alarm) and the next poll
 * point takes the IRQ 7, arrives while this one still plays, with up to two fields of
 * lateness (with two fields' lead, one block of three came too late in a 68030 model run). The period then holds that lead: Paula cannot play the rate
 * exactly (11,111 Hz: 319.2 colour clocks PAL), so a block plays at the period below
 * (a little fast) while the next arrives with more than the lead and a field to spare,
 * and at the one above (a little slow, 0.3%, 5 cents) once it arrives with less than the
 * lead. */
#include "sb_stream.h"

#define CLOCK_PAL 3546895u
#define CLOCK_NTSC 3579545u
#define PERIOD_FLOOR 124
#define SILENCE_BYTES 4
#define SAME (-2)                   /* the registers still hold the playing block */
#define SILENT (-1)                 /* they hold the silence */

static const int8_t *silence;
static int8_t *slots[SB_SLOTS];
static uint8_t ntsc;
static struct {
    uint16_t bytes;
    uint32_t rate;
    uint8_t age;                    /* fields it has waited */
} blk[SB_SLOTS];
static int8_t queue[SB_SLOTS];      /* blocks waiting, in order, not yet in the registers */
static uint8_t queued_n;
static int8_t cur = -1;             /* the block Paula plays; -1 the silence */
static int8_t latched = SILENT;     /* what Paula takes at cur's end */
static uint32_t pos;                /* cur's samples played, 24.8 */
static uint16_t period = PERIOD_FLOOR, base = PERIOD_FLOOR;
static uint8_t halted;
static uint32_t holdoff;            /* fields before a start from silence */
volatile uint32_t sb_queued, sb_started, sb_chained, sb_dropped, sb_underruns;

static uint32_t field8(uint16_t p)
{
    return ntsc ? 128u * 119665u / p : 256u * 71051u / p;
}

void sb_stream_init(const int8_t *zero, int8_t *const slot[SB_SLOTS], uint8_t is_ntsc)
{
    silence = zero;
    for (int k = 0; k < SB_SLOTS; ++k) {
        slots[k] = slot[k];
    }
    ntsc = is_ntsc;
    cur = -1;
    latched = SILENT;
    queued_n = 0;
    halted = 0;
    holdoff = 0;
    period = base = PERIOD_FLOOR;
    sb_queued = sb_started = sb_chained = sb_dropped = sb_underruns = 0;
}

static int used(int s)
{
    if (s == cur || s == latched) {
        return 1;
    }
    for (uint8_t k = 0; k < queued_n; ++k) {
        if (queue[k] == s) {
            return 1;
        }
    }
    return 0;
}

int sb_stream_free(void)
{
    for (int s = 0; s < SB_SLOTS; ++s) {
        if (!used(s)) {
            return s;
        }
    }
    ++sb_dropped;
    return -1;
}

void sb_stream_block(int s, uint32_t bytes, uint32_t rate)
{
    blk[s].bytes = (uint16_t)bytes;
    blk[s].rate = rate;
    blk[s].age = 0;
    queue[queued_n++] = (int8_t)s;
    halted = 0;
    ++sb_queued;
}

void sb_stream_halt(uint8_t h)
{
    halted = h;
}

static int8_t pop(void)
{
    int8_t s = queue[0];
    for (uint8_t k = 1; k < queued_n; ++k) {
        queue[k - 1] = queue[k];
    }
    --queued_n;
    return s;
}

void sb_stream_flush(void)
{
    uint32_t held = 0, f = field8(period);
    if (cur >= 0) {
        uint32_t end = (uint32_t)blk[cur].bytes << 8;
        held = pos < end ? end - pos : 0;
        if (latched >= 0) {
            held += (uint32_t)blk[latched].bytes << 8;
        }
    }
    holdoff = held / f + 2;
    cur = -1;
    latched = SILENT;
}

/* The periods about the rate: base the one below it (Paula a little fast). */
static void set_rate(uint32_t rate)
{
    uint32_t p = (ntsc ? CLOCK_NTSC : CLOCK_PAL) / (rate ? rate : 1);
    base = (uint16_t)(p < PERIOD_FLOOR ? PERIOD_FLOOR : p > 0xfffe ? 0xfffe : p);
}

static void latch(struct sb_paula *out, int8_t s)
{
    out->write = 1;
    out->lc = s >= 0 ? slots[s] : silence;
    out->words = (uint16_t)((s >= 0 ? blk[s].bytes : SILENCE_BYTES) / 2);
}

void sb_stream_field(uint32_t fields, uint8_t speaker, struct sb_paula *out)
{
    uint32_t f = field8(period);
    out->write = 0;
    for (uint32_t n = 0; n < fields; ++n) {
        if (cur >= 0) {
            uint32_t end = (uint32_t)blk[cur].bytes << 8;
            pos += f;
            if (pos >= end + f / 4) {   /* Paula has taken what the registers held */
                pos -= end;
                if (latched >= 0) {
                    cur = latched;
                    latched = SAME;
                    ++sb_chained;
                } else {
                    if (queued_n) {
                        ++sb_underruns; /* the next came too late to be latched */
                    }
                    cur = -1;
                    latched = SILENT;
                }
            }
        }
        for (uint8_t k = 0; k < queued_n; ++k) {
            if (blk[queue[k]].age < 255) {
                ++blk[queue[k]].age;
            }
        }
        if (holdoff) {
            --holdoff;
        }
    }
    if (cur < 0) {
        if (queued_n && blk[queue[0]].age >= SB_LEAD_FIELDS && !holdoff) {
            cur = pop();
            pos = 0;
            latched = SAME;
            set_rate(blk[cur].rate);
            period = base;
            latch(out, cur);
            ++sb_started;
        }
    } else if (latched == SAME || (latched == SILENT && queued_n)) {
        if (queued_n) {
            /* the lead the next block found: the rest of cur in fields */
            uint32_t end = (uint32_t)blk[cur].bytes << 8, left = end > pos ? end - pos : 0;
            latched = pop();
            set_rate(blk[latched].rate);
            if (left < SB_LEAD_FIELDS * f) {
                period = (uint16_t)(base + 1);
            } else if (left > (SB_LEAD_FIELDS + 1) * f) {
                period = base;
            }
            latch(out, latched);
        } else {
            latched = SILENT;
            latch(out, SILENT);
        }
    }
    out->period = period;
    out->volume = speaker && !halted && cur >= 0 ? SB_VOLUME : 0;
}
