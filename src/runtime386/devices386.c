/* The devices behind the ports the game reads (step 12): PIT channel 2 and port 61h,
 * the gameport (gameport386.c), the Sound Blaster Pro 2 DSP at 220h with DMA channel 1, the OPL's
 * status at 388h, and the keyboard controller (keyboard386.c), as the reference machine
 * presents them (docs/design.md, the reference
 * machine). They are live models for an image that runs without the reference.
 *
 * Every answer carries the bits that depend on the time (dev_in's *timing). In sync
 * builds the reference's value stands, and ports386.c checks the model against it
 * outside those bits, read by read, through m04 in the host lockstep and the 68030
 * replay. The timed bits:
 * - PIT channel 2's count, mode 3 (all bits): checked as a latched pair instead, even
 *   and within the reload (dev_pit2_reference);
 * - port 61h bit 4 (the refresh toggle), and bit 5 (OUT2) while the gate is on;
 * - 22Ch bit 7: the reference's DSP is busy for a while after each write and during
 *   its DMA busy cycle (DOSBox-X's timing); this model is never busy;
 * - 22Eh bit 7 between the end of a reset and the first read of its AAh: the
 *   reference's DSP takes 20 us to reset; this model's AAh is there at once.
 * The time is PIT input ticks (1,193,182 Hz); a sync build passes 0.
 *
 * In live builds each DSP block goes to the platform (plat_sb_block), and the OPL's
 * registers are kept for it (rt_opl, rt_opl_keyon): the sound on Paula.
 *
 * Written for this project after Wing Commander 2's src/runtime/ports.c (its DSP and
 * DMA, the donor for the Sound Blaster model) and X-Wing's OPL timer status (both
 * pinned in manifest/references.tsv). */
#include "rt386.h"
#include <string.h>

/* Microseconds in PIT ticks, in 32 bits (up to 16.7 s). */
static uint32_t ticks_us(uint32_t us)
{
    return us + us / 1000 * 193182u / 1000 + us % 1000 * 193182u / 1000000;
}

/* -- PIT channel 2 and port 61h -------------------------------------------------- */
static uint32_t pit2_reload = 0x10000;  /* a written 0 counts 10000h */
static uint8_t pit2_lo, pit2_byte;      /* the lo/hi write order */
static uint16_t pit2_latch;
static uint8_t pit2_reads;              /* latched bytes left: 2, 1 or 0 */
static uint32_t pit2_start;             /* the gate's rising edge */
static uint8_t p61;                     /* bits 0-3 as written */
static uint8_t ref_lo, ref_left;        /* dev_pit2_reference's pair */

static uint32_t pit2_elapsed(uint32_t now) { return now - pit2_start; }

/* Mode 3 counts down by two from the reload and reloads twice per period (OUT2 high
 * for the first half). */
static uint16_t pit2_count(uint32_t now)
{
    uint32_t half = pit2_reload / 2;
    return (uint16_t)(pit2_reload - 2 * (pit2_elapsed(now) % half));
}

static int pit2_out(uint32_t now)
{
    if (!(p61 & 1)) {
        return 1;                       /* the gate low holds OUT2 high */
    }
    return pit2_elapsed(now) % pit2_reload < pit2_reload / 2;
}

static void pit_control(uint8_t b, uint32_t now)
{
    if (b == 0x86) {                    /* latch channel 2 */
        pit2_latch = pit2_count(now);
        pit2_reads = 2;
        ref_left = 2;
        return;
    }
    if (b == 0xb6) {                    /* channel 2, lo then hi, mode 3, binary */
        pit2_byte = 0;
        pit2_reads = 0;
        return;
    }
    rt_stop("a PIT channel 2 control word the model does not know", 0x43, b);
}

/* The reference's latched pair: mode 3 gives an even count within the reload. */
void dev_pit2_reference(uint8_t v)
{
    if (ref_left == 0) {
        rt_stop("a reference PIT channel 2 read with no latch", 0x42, v);
    }
    if (--ref_left == 1) {
        ref_lo = v;
        return;
    }
    uint32_t c = (uint32_t)(ref_lo | v << 8);
    if (c == 0) {
        c = 0x10000;
    }
#ifdef PLANT_PIT_BYTES
    c = (uint32_t)(v | ref_lo << 8);    /* tests/host386_sabotage.py */
    c = c ? c : 0x10000;
#endif
    if ((c & 1) || c > pit2_reload) {
        rt_stop("a reference PIT channel 2 count no mode-3 count of the reload (count, reload)", c,
                pit2_reload);
    }
}

/* -- the Sound Blaster DSP and DMA channel 1 ---------------------------------------- */
static uint8_t dsp_resetting, dsp_reset_wait;
static uint8_t dsp_out[16], dsp_out_n, dsp_last;
static uint8_t dsp_cmd, dsp_need, dsp_got, dsp_arg[2];
static uint8_t dsp_tc;
uint8_t rt_sb_speaker;               /* D1h on, D3h off (the platform's volume) */
static uint8_t sb_block, sb_halted, sb_pending;   /* a block in flight; IRQ 7 pending */
static uint32_t sb_block_end, sb_halt_at;
static uint8_t dma_flip, dma_mask = 1, dma_mode, dma_page;
static uint16_t dma_addr, dma_count;

static void dsp_queue(uint8_t v)
{
    if (dsp_out_n == sizeof dsp_out) {
        rt_stop("the DSP's output queue overflows", 0x22a, v);
    }
    dsp_out[dsp_out_n++] = v;
}

static void dsp_reset(void)
{
#ifdef RT_LIVE
    if (sb_block && !sb_halted) {
        plat_sb_halt(1);                /* the reset ends the block */
    }
#endif
    dsp_out_n = 0;
    dsp_cmd = 0;
    dsp_need = 0;
    sb_block = sb_halted = sb_pending = 0;
}

/* A block of the 8-bit single-cycle DMA DAC (14h): its length plus one bytes at the
 * time constant's rate, 256 - tc microseconds a byte. */
static void dsp_play(uint32_t now)
{
    uint32_t n = (uint32_t)(dsp_arg[0] | dsp_arg[1] << 8) + 1;
    if (dma_mask || (dma_mode & 0x0c) != 0x08) {
        rt_stop("a DSP block with DMA channel 1 masked or not reading memory (mask, mode)", dma_mask,
                dma_mode);
    }
    if ((uint32_t)dma_count + 1 != n) {
        rt_stop("a DSP block whose length is not DMA channel 1's count (length, count + 1)", n,
                (uint32_t)dma_count + 1);
    }
#ifdef RT_LIVE
    /* the block's bytes at the time constant's rate to the platform (Paula) */
#ifndef PLANT_SB_PLATFORM
    plat_sb_block((uint32_t)dma_page << 16 | dma_addr, n, 1000000u / (256u - dsp_tc));
#endif                                  /* tests/host386_live_sabotage.py: never */
#endif
#ifndef PLANT_SB_BLOCK
    sb_block = 1;                       /* tests/host386_sabotage.py: never started */
#endif
    sb_halted = 0;
    sb_block_end = now + ticks_us(n * (256u - dsp_tc));
}

static void dsp_command(uint8_t b, uint32_t now)
{
    if (dsp_need) {
        dsp_arg[dsp_got++] = b;
        if (dsp_got < dsp_need) {
            return;
        }
        dsp_need = 0;
        if (dsp_cmd == 0x40) {
            dsp_tc = dsp_arg[0];
        } else {
            dsp_play(now);
        }
        return;
    }
    dsp_cmd = b;
    dsp_got = 0;
    switch (b) {
    case 0x40:                          /* time constant */
        dsp_need = 1;
        return;
    case 0x14:                          /* 8-bit single-cycle DMA DAC, length - 1 */
        dsp_need = 2;
        return;
    case 0xd0:                          /* halt DMA */
        if (sb_block && !sb_halted) {
            sb_halt_at = now;
#ifdef RT_LIVE
            plat_sb_halt(1);
#endif
        }
        sb_halted = sb_block;
        return;
    case 0xd4:                          /* continue DMA: the block's end moves by the halt */
        if (sb_halted) {
            sb_block_end += now - sb_halt_at;
#ifdef RT_LIVE
            plat_sb_halt(0);
#endif
        }
        sb_halted = 0;
        return;
    case 0xd1:
        rt_sb_speaker = 1;
        return;
    case 0xd3:
        rt_sb_speaker = 0;
        return;
    default:
        rt_stop("a DSP command the model does not know", 0x22c, b);
    }
}

static void dma_out(uint16_t p, uint8_t b)
{
    switch (p) {
    case 0x02:
        dma_addr = dma_flip ? (uint16_t)((dma_addr & 0xff) | b << 8) : (uint16_t)((dma_addr & 0xff00) | b);
        dma_flip ^= 1;
        return;
    case 0x03:
        dma_count = dma_flip ? (uint16_t)((dma_count & 0xff) | b << 8) : (uint16_t)((dma_count & 0xff00) | b);
        dma_flip ^= 1;
        return;
    case 0x0a:
        if ((b & 3) != 1) {
            rt_stop("a DMA mask write for a channel other than 1", 0x0a, b);
        }
        dma_mask = (b >> 2) & 1;
        return;
    case 0x0b:
        if ((b & 3) != 1) {
            rt_stop("a DMA mode write for a channel other than 1", 0x0b, b);
        }
        dma_mode = b;
        return;
    case 0x0c:
        dma_flip = 0;
        return;
    case 0x83:
        dma_page = b;
        return;
    }
}

/* The reference posted IRQ 7 (sync builds): the model must have a block playing. */
void dev_sb_irq(void)
{
    if (!sb_block || sb_halted) {
        rt_stop("a Sound Blaster IRQ 7 with no block playing in the model (block, halted)", sb_block,
                sb_halted);
    }
    sb_block = 0;
    sb_pending = 1;
}

/* Live builds: a playing block has ended (IRQ 7 is due); *end its end. */
int dev_sb_due(uint32_t now, uint32_t *end)
{
    *end = sb_block_end;
    return sb_block && !sb_halted && (int32_t)(now - sb_block_end) >= 0;
}

/* Live builds: a block is playing (*end when it ends, for the platform's alarm). */
int dev_sb_alarm(uint32_t *end)
{
    *end = sb_block_end;
    return sb_block && !sb_halted;
}

/* -- the OPL: its register file and timers (388h status) ---------------------------- */
static uint8_t opl_index, opl_status;
/* The registers as written and each channel's key-on edges (B0h-B8h bit 5 rising,
 * counted, wrapping): the FM re-hoster's input (src/audio/fm_paula.h). */
uint8_t rt_opl[256];
volatile uint8_t rt_opl_keyon[9];

#ifdef RT_LIVE
static struct opl_snapshot {
    uint8_t regs[256];
    uint8_t keyon[9];
    uint32_t keyon_at[9];
} opl_snapshot[2];
static volatile uint8_t opl_published;
static uint32_t opl_update_depth;
static uint16_t opl_new_keys;
static uint8_t opl_dirty;

static void opl_publish(void)
{
    if (!opl_dirty) {
        return;
    }
    uint8_t slot = opl_published ^ 1;
    struct opl_snapshot *next = &opl_snapshot[slot];
    const struct opl_snapshot *prev = &opl_snapshot[slot ^ 1];
    /* The whole update starts together. Stamp completion, since a long guest
     * callback can finish after its entry tick's scheduled playback time. */
    uint32_t stamp = rt_irq_requested[0];
#ifdef PLANT_OPL_STALE_STAMP
    --stamp;                     /* tests/host386_live_sabotage.py: one PIT period early */
#endif
    memcpy(next->regs, rt_opl, sizeof next->regs);
    for (unsigned c = 0; c < sizeof next->keyon; ++c) {
        next->keyon[c] = rt_opl_keyon[c];
        next->keyon_at[c] = opl_new_keys & (1u << c) ? stamp : prev->keyon_at[c];
    }
    /* Paula's field task can interrupt the guest while the new slot is copied. */
    __asm__ volatile("" ::: "memory");
    opl_published = slot;
    opl_dirty = 0;
    opl_new_keys = 0;
}

void dev_opl_irq0_begin(void)
{
    ++opl_update_depth;
}

void dev_opl_irq0_end(void)
{
    if (!--opl_update_depth) {
        opl_publish();
    }
}

void dev_opl_snapshot(uint8_t *regs, uint8_t *keyon, uint32_t *keyon_at)
{
    const struct opl_snapshot *s = &opl_snapshot[opl_published];
    memcpy(regs, s->regs, sizeof s->regs);
    memcpy(keyon, s->keyon, sizeof s->keyon);
    memcpy(keyon_at, s->keyon_at, sizeof s->keyon_at);
}
#endif

static void opl_data(uint8_t b)
{
    uint8_t old = rt_opl[opl_index];
#ifndef PLANT_OPL_KEYON
    if (opl_index >= 0xb0 && opl_index <= 0xb8 && (b & 0x20) && !(old & 0x20)) {
        unsigned c = opl_index - 0xb0;
        ++rt_opl_keyon[c];   /* tests/amiga_smoke386_sabotage.py: never */
#ifdef RT_LIVE
        opl_new_keys |= (uint16_t)(1u << c);
#endif
    }
#endif
    rt_opl[opl_index] = b;
#ifdef RT_LIVE
    if (old != b) {
        opl_dirty = 1;
#ifdef PLANT_OPL_PUBLISH_WRITE
        opl_publish();          /* tests/host386_live_sabotage.py: publish partial updates */
#else
        if (!opl_update_depth) {
            opl_publish();      /* initialization and stops also write outside IRQ0 */
        }
#endif
    }
#elif defined(PLANT_OPL_KEYON)
    (void)old;
#endif
    if (opl_index != 4) {
        return;
    }
    if (b & 0x80) {
        opl_status = 0;                 /* IRQ reset: the flags clear */
        return;
    }
    /* A started timer has run out by the next status read: the game waits longer than
     * timer 1's 80 us before it reads (DERIVED: (root, 2DD07h) waits 13h delay
     * loops of its calibrated constant, about 1 ms). */
#ifndef PLANT_OPL_TIMER
    if ((b & 0x01) && !(b & 0x40)) {
        opl_status |= 0xc0;             /* tests/host386_sabotage.py: timer 1 never runs out */
    }
#endif
    if ((b & 0x02) && !(b & 0x20)) {
        opl_status |= 0xa0;
    }
}

/* -- the ports ----------------------------------------------------------------- */
int dev_port(uint16_t p)
{
    switch (p) {
    case 0x02: case 0x03: case 0x0a: case 0x0b: case 0x0c: case 0x83:
    case 0x42: case 0x60: case 0x61: case 0x64: case 0x201:
    case 0x226: case 0x22a: case 0x22c: case 0x22e:
    case 0x388: case 0x389:
        return 1;
    }
    return 0;
}

uint8_t dev_in(uint16_t p, uint32_t now, uint8_t *timing)
{
    *timing = 0;
    switch (p) {
    case 0x42:
        if (pit2_reads == 0) {
            rt_stop("a PIT channel 2 read with no latch", p, 0);
        }
        *timing = 0xff;
        return (uint8_t)(--pit2_reads ? pit2_latch : pit2_latch >> 8);
    case 0x60: case 0x64:
#ifndef RT_LIVE
        *timing = 0xff;                 /* sync builds: the reference's keys are input (gate 6) */
#endif
        return kbd_in(p);
    case 0x61:
        *timing = (uint8_t)(0x10 | (p61 & 1 ? 0x20 : 0));
        return (uint8_t)(p61 | (now / 18 & 1) << 4 | pit2_out(now) << 5);
    case 0x201:
#ifndef RT_LIVE
        *timing = 0xff;                 /* sync builds: the reference's joystick is input (gate 6) */
#endif
        return gameport_read();
    case 0x226:
        return 0xff;
    case 0x22a:
        if (dsp_out_n) {
            dsp_last = dsp_out[0];
            for (uint8_t k = 1; k < dsp_out_n; ++k) {
                dsp_out[k - 1] = dsp_out[k];
            }
            --dsp_out_n;
            dsp_reset_wait = 0;
        }
        return dsp_last;
    case 0x22c:
        if (dsp_resetting) {
            return 0xff;
        }
        *timing = 0x80;
        return 0x2a;
    case 0x22e:
        sb_pending = 0;                 /* the read acknowledges IRQ 7 */
        if (dsp_reset_wait) {
            *timing = 0x80;
        }
        return dsp_out_n ? 0xaa : 0x2a;
    case 0x388:
        return opl_status;
    }
    rt_stop("a read of a port no device model answers", p, 0);
}

void dev_out(uint16_t p, uint8_t b, uint32_t now)
{
    switch (p) {
    case 0x42:
        if (pit2_byte++ == 0) {
            pit2_lo = b;
        } else {
            pit2_reload = (uint32_t)(pit2_lo | b << 8);
            pit2_reload = pit2_reload ? pit2_reload : 0x10000;
            if (pit2_reload & 1) {
                rt_stop("an odd PIT channel 2 reload for mode 3", p, pit2_reload);
            }
            pit2_byte = 0;
        }
        return;
    case 0x43:
        pit_control(b, now);
        return;
    case 0x61:
        if ((b & 1) && !(p61 & 1)) {
            pit2_start = now;           /* the gate's rising edge reloads the count */
        }
#ifdef PLANT_P61_GATE
        b &= 0x0e;                      /* tests/host386_sabotage.py: the gate bit lost */
#endif
        p61 = b & 0x0f;
        return;
    case 0x201:
        gameport_fire();
        return;
    case 0x60: case 0x64:
        kbd_out_port(p, b);
        return;
    case 0x226:
        if (b & 1) {
            dsp_resetting = 1;
            dsp_reset();
        } else if (dsp_resetting) {
            dsp_resetting = 0;
#ifndef PLANT_DSP_RESET
            dsp_queue(0xaa);
#else
            dsp_queue(0x00);            /* tests/host386_sabotage.py: 00h for the AAh */
#endif
            dsp_reset_wait = 1;
        }
        return;
    case 0x22c:
        if (dsp_resetting) {
            rt_stop("a DSP write during its reset", p, b);
        }
        dsp_command(b, now);
        return;
    case 0x388:
        opl_index = b;
        return;
    case 0x389:
        opl_data(b);
        return;
    case 0x02: case 0x03: case 0x0a: case 0x0b: case 0x0c: case 0x83:
        dma_out(p, b);
        return;
    }
    rt_stop("a write to a port no device model takes", p, b);
}
