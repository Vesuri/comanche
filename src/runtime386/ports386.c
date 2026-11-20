/* Ports (P5). In sync builds every port read is the reference's (replay386.c); the VGA
 * registers the game reads are checked against the VGA model too. Writes go to the
 * models the slice needs: the VGA registers and DAC (vga386.c), the PIC's mask and the
 * PIT's channel 0 rate. The Sound Blaster, OPL, DMA, gameport and speaker writes are P7's
 * (D10): they are accepted and not modelled. Written for this project after X-Wing's
 * src/runtime/ports.c (pinned in manifest/references.tsv). */
#include "rt386.h"

uint8_t pic_mask = 0xb8;
uint16_t pit0_divisor;
static uint8_t pit0_byte, pit0_lo;

static int vga_port(uint16_t p)
{
    return p >= 0x3c0 && p <= 0x3df;
}

uint32_t port_in(uint16_t p, int width)
{
    if (width != 8) {
        rt_stop("a port read wider than a byte", p, (uint32_t)width);
    }
    if (p == 0x3da) {
        (void)vga_port_in(p);           /* resets the attribute flip-flop */
        return replay_retrace();
    }
    uint32_t v = replay_port(p, width);
    if (vga_port(p)) {
        uint8_t m = vga_port_in(p);
        if (m != (uint8_t)v) {
            rt_stop("a VGA register read differs from the model (port, reference's << 8 | model's)", p,
                    v << 8 | m);
        }
    }
    return v;
}

void port_out(uint16_t p, int width, uint32_t v)
{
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
    case 0x20:                          /* PIC command: EOI and OCW3, nothing kept */
        return;
    case 0x21:
        pic_mask = b;
        return;
    case 0x43:
        if ((b & 0xc0) == 0) {
            pit0_byte = 0;
        }
        return;
    case 0x40:
        if (pit0_byte++ == 0) {
            pit0_lo = b;
        } else {
            pit0_divisor = (uint16_t)(pit0_lo | b << 8);
            pit0_byte = 0;
        }
        return;
    case 0x42: case 0x61:               /* PIT channel 2, the speaker gate: timing */
    case 0x226: case 0x22c:             /* Sound Blaster DSP (P7) */
    case 0x388: case 0x389:             /* OPL (P7) */
    case 0x02: case 0x03: case 0x0a: case 0x0b: case 0x0c: case 0x83:   /* DMA channel 1 */
    case 0x201:
        return;
    default:
        rt_stop("a write to a port the runtime does not know", p, b);
    }
}
