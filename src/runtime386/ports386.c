/* Ports. In sync builds every port read is the reference's (replay386.c), and the model
 * that answers it in a live build is checked against it: the VGA registers (vga386.c),
 * the PIC's mask here, and the devices (devices386.c) outside the bits that depend on
 * the time. Writes go to the same models; the PIT's channel 0 rate is kept for IRQ0.
 * Live builds (RT_LIVE) answer from the models at the platform's clock (plat_now, PIT
 * ticks), 3DAh from the platform (plat_vga_status_at), and drive the PIC (machine386.c),
 * the platform's PIT channel 0 rate and the alarm for a Sound Blaster block's end.
 * Written for this project after X-Wing's src/runtime/ports.c (pinned in
 * manifest/references.tsv). */
#include "rt386.h"
#include "platform.h"

#ifdef RT_LIVE
#define NOW() plat_now()
#else
#define NOW() 0u
#endif

uint8_t pic_mask = 0xf8;             /* MEASURED: the first 21h read (m02, service 110), no write before it */
uint16_t pit0_divisor;
static uint8_t pit0_byte, pit0_lo;

static int vga_port(uint16_t p)
{
    return p >= 0x3c0 && p <= 0x3df;
}

/* The model's answer to a read and the bits of it that depend on the time. */
static uint8_t model_in(uint16_t p, uint32_t now, uint8_t *timing)
{
    *timing = 0;
    if (vga_port(p)) {
        return vga_port_in(p);
    }
    if (p == 0x21) {
        return pic_mask;
    }
    if (dev_port(p)) {
        return dev_in(p, now, timing);
    }
    rt_stop("a read of a port no model answers", p, 0);
}

uint32_t port_in(uint16_t p, int width)
{
    if (width != 8) {
        rt_stop("a port read wider than a byte", p, (uint32_t)width);
    }
#ifdef RT_LIVE
    uint32_t now = plat_now();
    if (p == 0x3da) {
        (void)vga_port_in(p);           /* resets the attribute flip-flop */
        return plat_vga_status_at(now);
    }
    uint8_t live_timing;
    return model_in(p, now, &live_timing);
#else
    if (p == 0x3da) {
        (void)vga_port_in(p);           /* resets the attribute flip-flop */
        return replay_retrace();
    }
    uint32_t v = replay_port(p, width);
#ifdef PLANT_KBD_BREAK
    if (p == 0x60) {
        v |= 0x80;                      /* tests/host386_sabotage.py: every key read as released */
    }
#endif
#ifdef PLANT_GAMEPORT_AXIS
    if (p == 0x201) {
        v &= ~1u;                       /* tests/host386_sabotage.py: joystick A's X one-shot ended at once */
    }
#endif
    uint8_t timing, m = model_in(p, 0, &timing);
    if ((m ^ (uint8_t)v) & ~timing) {
        rt_stop("a port read differs from the model outside its timed bits "
                "(port, reference's << 16 | model's << 8 | timed)", p, v << 16 | (uint32_t)m << 8 | timing);
    }
    if (p == 0x42) {
        dev_pit2_reference((uint8_t)v);
    }
    return v;
#endif
}

void port_out(uint16_t p, int width, uint32_t v)
{
    if (width == 16 && vga_port(p) && vga_port((uint16_t)(p + 1))) {
        vga_port_out(p, (uint8_t)v);    /* an index and its data (step 16c) */
        vga_port_out((uint16_t)(p + 1), (uint8_t)(v >> 8));
        return;
    }
    if (width == 16) {
        port_out(p, 8, v & 0xff);
        port_out((uint16_t)(p + 1), 8, (v >> 8) & 0xff);
        return;
    }
    if (width != 8) {
        rt_stop("a port write wider than a word", p, (uint32_t)width);
    }
    uint8_t b = (uint8_t)v;
    if (vga_port(p)) {
        vga_port_out(p, b);
        return;
    }
    switch (p) {
    case 0x20:                          /* PIC command: EOI and OCW3 */
#ifdef RT_LIVE
        pic_command(b);
#endif
        return;
    case 0x21:
        pic_mask = b;
#ifdef RT_LIVE
        pic_mask_changed();
#endif
        return;
    case 0x43:
        if ((b & 0xc0) == 0x80) {
            dev_out(p, b, NOW());       /* channel 2 */
            return;
        }
        if ((b & 0xc0) != 0 || (b & 0x30) != 0x30) {
            rt_stop("a PIT control word for channel 1 or a read-back, or no lo/hi access", p, b);
        }
        pit0_byte = 0;
        return;
    case 0x40:
        if (pit0_byte++ == 0) {
            pit0_lo = b;
        } else {
            pit0_divisor = (uint16_t)(pit0_lo | b << 8);
            pit0_byte = 0;
#if defined RT_LIVE && !defined PLANT_PIT0_RATE    /* tests/host386_live_sabotage.py: never */
            plat_timer_rate(pit0_divisor ? pit0_divisor : 0x10000u);
#endif
        }
        return;
    default:
        if (!dev_port(p)) {
            rt_stop("a write to a port the runtime does not know", p, b);
        }
#ifdef RT_LIVE
        {
            uint32_t now = plat_now(), end;
            dev_out(p, b, now);
            if (dev_sb_alarm(&end)) {
                plat_alarm(end);        /* the block's end: IRQ 7 */
            }
        }
#else
        dev_out(p, b, 0);
#endif
    }
}
