/* The BIOS's INT 09h adapted from X-Wing src/runtime/input.c at 7d52e3c (docs/upstream.md). */
/* The keyboard as the reference machine presents it (step 12, live builds): the
 * keyboard controller's output buffer at port 60h with its IRQ1, its status at 64h, and
 * the BIOS's INT 09h for a byte that comes before the game takes the vector over. Sync
 * builds take 60h and 64h from the reference as input (devices386.c dev_in: every bit
 * timed), the keys of gate 6's milestones.
 *
 * The controller: the platform posts set 1 scan codes (rt_key, from its interrupt): a
 * make code, its break with bit 7, an E0-prefixed key as two bytes. It holds one byte;
 * the next comes into it once port 60h has been read, and each one requests IRQ1
 * (machine386.c pic_due), which the PIC holds while IRQ1 is in service. DOSBox-X moves
 * the next byte in 300 us after the read (KEYDELAY) and a read withdraws the request; the
 * game's handler reads 60h once and sends its EOI after, so neither shows. The game's
 * handler at (root, 3390h) reads 60h once, pulses port 61h bit 7 (ignored, as on an AT)
 * and sends a non-specific EOI; on Ctrl-Alt-Del it waits for 64h bit 1 clear and writes
 * FEh to 64h, the reset (MEASURED in the m07-m11 traces: no write to 60h or 64h, and no
 * other keyboard port, in the menus and the flight). A read with no new byte gives the
 * last one again. 64h reads 1Ch with bit 0 the buffer's (DOSBox-X read_p64, no mouse).
 *
 * The BIOS's INT 09h (F000:E987, the IVT at the entry): the game installs its own vectors
 * at (root, 30FDh), real mode's (root, 1590h) and the IDT's (root, 3390h), and clears its
 * key tables. A key before that reaches the BIOS: in real mode through the IVT, and in
 * protected mode through the early IDT's stub at (root, 309Ch), int 41h, whose gate
 * (root, 0E00h) reflects it to real mode's int 09h (machine386.c rt_int_c). The live
 * runtime's real-mode start passes one poll point, with IF clear, so a key posted while
 * the game starts is taken by the stub. DOSBox-X's handler: in al,60h; INT 15h
 * AH=4Fh, the BIOS's own sets CF (the game hooks no INT 15h: a stop otherwise); its
 * IRQ1_Handler on the byte, into the BDA's flags and buffer (X-Wing's adaptation: US
 * layout, the lock keys toggling on release; Pause, Ctrl-Break, Ctrl-Alt-Del and the LED
 * byte not modelled); cli; the EOI; iret. Nothing in the game reads the BDA's buffer;
 * its exit reads the shift flags (root, 3164h). */
#include "rt386.h"

/* -- the controller ------------------------------------------------------------------ */
#define KBD_RING 64u                    /* bytes; a power of two */
static volatile uint8_t kbd_ring[KBD_RING];
volatile uint32_t rt_kbd_head;          /* bytes posted (the platform's interrupt adds) */
static uint32_t kbd_tail;               /* bytes taken into the output buffer */
static uint8_t kbd_out, kbd_full;
uint32_t rt_kbd_dropped;                /* bytes lost to a full ring (whole keys) */

void rt_key(uint8_t code, int e0)
{
    uint32_t head = rt_kbd_head, n = e0 ? 2u : 1u;
    if (head - kbd_tail + n > KBD_RING) {
        rt_kbd_dropped += n;
        return;
    }
    if (e0) {
        kbd_ring[head++ % KBD_RING] = 0xe0;
    }
#ifdef PLANT_KBD_E0_CODE
    code ^= e0 ? 0x18 : 0;              /* tests/host386_live_sabotage.py: grey up as down */
#endif
    kbd_ring[head++ % KBD_RING] = code;
    rt_kbd_head = head;                 /* one store: the bytes are in place first */
    ST8(G_IRQ) = 1;
}

int dev_kbd_due(void)
{
    if (kbd_full || kbd_tail == rt_kbd_head) {
        return 0;
    }
    kbd_out = kbd_ring[kbd_tail++ % KBD_RING];
    kbd_full = 1;
    return 1;
}

uint8_t kbd_in(uint16_t p)
{
    if (p == 0x64) {
        return (uint8_t)(0x1c | kbd_full);
    }
    kbd_full = 0;                       /* the next byte may come */
    return kbd_out;
}

void kbd_out_port(uint16_t p, uint8_t b)
{
    if (p == 0x64 && b == 0xfe) {
        rt_stop("the game resets the machine (Ctrl-Alt-Del: 64h FEh)", p, b);
    }
    rt_stop("a keyboard controller command the model does not know", p, b);
}

/* -- the BIOS's INT 09h -------------------------------------------------------------- */
#define BIOS_INT15 0xfcb80u             /* F000:CB80, the BIOS's INT 15h (the IVT at entry) */
#define BDA_SHIFT 0x417
#define BDA_FLAGS2 0x418
#define BDA_TOKEN 0x419                 /* Alt + keypad digits */
#define BDA_HEAD 0x41a
#define BDA_TAIL 0x41c
#define BDA_START 0x480
#define BDA_END 0x482
#define BDA_FLAGS3 0x496
#define RSHIFT 0x01
#define LSHIFT 0x02
#define CTRL 0x04
#define ALT 0x08
#define NUM 0x20
#define CAPS 0x40

/* The reference BIOS's INT 09h words per scan code 00h-58h: normal, shift,
 * ctrl, alt (DOSBox-X scan_to_scanascii; 0 none; low byte F0h marks an
 * enhanced combination that INT 16h AH=00h skips). */
static const uint16_t words[0x59][4] = {
    {0x0000, 0x0000, 0x0000, 0x0000}, /* 00 */
    {0x011b, 0x011b, 0x011b, 0x01f0}, /* 01 */
    {0x0231, 0x0221, 0x0000, 0x7800}, /* 02 */
    {0x0332, 0x0340, 0x0300, 0x7900}, /* 03 */
    {0x0433, 0x0423, 0x0000, 0x7a00}, /* 04 */
    {0x0534, 0x0524, 0x0000, 0x7b00}, /* 05 */
    {0x0635, 0x0625, 0x0000, 0x7c00}, /* 06 */
    {0x0736, 0x075e, 0x071e, 0x7d00}, /* 07 */
    {0x0837, 0x0826, 0x0000, 0x7e00}, /* 08 */
    {0x0938, 0x092a, 0x0000, 0x7f00}, /* 09 */
    {0x0a39, 0x0a28, 0x0000, 0x8000}, /* 0a */
    {0x0b30, 0x0b29, 0x0000, 0x8100}, /* 0b */
    {0x0c2d, 0x0c5f, 0x0c1f, 0x8200}, /* 0c */
    {0x0d3d, 0x0d2b, 0x0000, 0x8300}, /* 0d */
    {0x0e08, 0x0e08, 0x0e7f, 0x0ef0}, /* 0e */
    {0x0f09, 0x0f00, 0x9400, 0x0000}, /* 0f */
    {0x1071, 0x1051, 0x1011, 0x1000}, /* 10 */
    {0x1177, 0x1157, 0x1117, 0x1100}, /* 11 */
    {0x1265, 0x1245, 0x1205, 0x1200}, /* 12 */
    {0x1372, 0x1352, 0x1312, 0x1300}, /* 13 */
    {0x1474, 0x1454, 0x1414, 0x1400}, /* 14 */
    {0x1579, 0x1559, 0x1519, 0x1500}, /* 15 */
    {0x1675, 0x1655, 0x1615, 0x1600}, /* 16 */
    {0x1769, 0x1749, 0x1709, 0x1700}, /* 17 */
    {0x186f, 0x184f, 0x180f, 0x1800}, /* 18 */
    {0x1970, 0x1950, 0x1910, 0x1900}, /* 19 */
    {0x1a5b, 0x1a7b, 0x1a1b, 0x1af0}, /* 1a */
    {0x1b5d, 0x1b7d, 0x1b1d, 0x1bf0}, /* 1b */
    {0x1c0d, 0x1c0d, 0x1c0a, 0x0000}, /* 1c */
    {0x0000, 0x0000, 0x0000, 0x0000}, /* 1d */
    {0x1e61, 0x1e41, 0x1e01, 0x1e00}, /* 1e */
    {0x1f73, 0x1f53, 0x1f13, 0x1f00}, /* 1f */
    {0x2064, 0x2044, 0x2004, 0x2000}, /* 20 */
    {0x2166, 0x2146, 0x2106, 0x2100}, /* 21 */
    {0x2267, 0x2247, 0x2207, 0x2200}, /* 22 */
    {0x2368, 0x2348, 0x2308, 0x2300}, /* 23 */
    {0x246a, 0x244a, 0x240a, 0x2400}, /* 24 */
    {0x256b, 0x254b, 0x250b, 0x2500}, /* 25 */
    {0x266c, 0x264c, 0x260c, 0x2600}, /* 26 */
    {0x273b, 0x273a, 0x0000, 0x27f0}, /* 27 */
    {0x2827, 0x2822, 0x0000, 0x28f0}, /* 28 */
    {0x2960, 0x297e, 0x0000, 0x29f0}, /* 29 */
    {0x0000, 0x0000, 0x0000, 0x0000}, /* 2a */
    {0x2b5c, 0x2b7c, 0x2b1c, 0x2bf0}, /* 2b */
    {0x2c7a, 0x2c5a, 0x2c1a, 0x2c00}, /* 2c */
    {0x2d78, 0x2d58, 0x2d18, 0x2d00}, /* 2d */
    {0x2e63, 0x2e43, 0x2e03, 0x2e00}, /* 2e */
    {0x2f76, 0x2f56, 0x2f16, 0x2f00}, /* 2f */
    {0x3062, 0x3042, 0x3002, 0x3000}, /* 30 */
    {0x316e, 0x314e, 0x310e, 0x3100}, /* 31 */
    {0x326d, 0x324d, 0x320d, 0x3200}, /* 32 */
    {0x332c, 0x333c, 0x0000, 0x33f0}, /* 33 */
    {0x342e, 0x343e, 0x0000, 0x34f0}, /* 34 */
    {0x352f, 0x353f, 0x0000, 0x35f0}, /* 35 */
    {0x0000, 0x0000, 0x0000, 0x0000}, /* 36 */
    {0x372a, 0x372a, 0x9600, 0x37f0}, /* 37 */
    {0x0000, 0x0000, 0x0000, 0x0000}, /* 38 */
    {0x3920, 0x3920, 0x3920, 0x3920}, /* 39 */
    {0x0000, 0x0000, 0x0000, 0x0000}, /* 3a */
    {0x3b00, 0x5400, 0x5e00, 0x6800}, /* 3b */
    {0x3c00, 0x5500, 0x5f00, 0x6900}, /* 3c */
    {0x3d00, 0x5600, 0x6000, 0x6a00}, /* 3d */
    {0x3e00, 0x5700, 0x6100, 0x6b00}, /* 3e */
    {0x3f00, 0x5800, 0x6200, 0x6c00}, /* 3f */
    {0x4000, 0x5900, 0x6300, 0x6d00}, /* 40 */
    {0x4100, 0x5a00, 0x6400, 0x6e00}, /* 41 */
    {0x4200, 0x5b00, 0x6500, 0x6f00}, /* 42 */
    {0x4300, 0x5c00, 0x6600, 0x7000}, /* 43 */
    {0x4400, 0x5d00, 0x6700, 0x7100}, /* 44 */
    {0x0000, 0x0000, 0x0000, 0x0000}, /* 45 */
    {0x0000, 0x0000, 0x0000, 0x0000}, /* 46 */
    {0x4700, 0x4737, 0x7700, 0x0007}, /* 47 */
    {0x4800, 0x4838, 0x8d00, 0x0008}, /* 48 */
    {0x4900, 0x4939, 0x8400, 0x0009}, /* 49 */
    {0x4a2d, 0x4a2d, 0x8e00, 0x4af0}, /* 4a */
    {0x4b00, 0x4b34, 0x7300, 0x0004}, /* 4b */
    {0x4cf0, 0x4c35, 0x8f00, 0x0005}, /* 4c */
    {0x4d00, 0x4d36, 0x7400, 0x0006}, /* 4d */
    {0x4e2b, 0x4e2b, 0x9000, 0x4ef0}, /* 4e */
    {0x4f00, 0x4f31, 0x7500, 0x0001}, /* 4f */
    {0x5000, 0x5032, 0x9100, 0x0002}, /* 50 */
    {0x5100, 0x5133, 0x7600, 0x0003}, /* 51 */
    {0x5200, 0x5230, 0x9200, 0x0000}, /* 52 */
    {0x5300, 0x532e, 0x9300, 0x0000}, /* 53 */
    {0x0000, 0x0000, 0x0000, 0x0000}, /* 54 */
    {0x0000, 0x0000, 0x0000, 0x0000}, /* 55 */
    {0x565c, 0x567c, 0x0000, 0x0000}, /* 56 */
    {0x8500, 0x8700, 0x8900, 0x8b00}, /* 57 */
    {0x8600, 0x8800, 0x8a00, 0x8c00}, /* 58 */
};

static void add_key(uint16_t key)
{
#ifndef PLANT_BIOS_KEY
    if (!key) {                         /* tests/host386_live_sabotage.py: every key */
        return;
    }
#else
    return;
#endif
    uint16_t tail = rd16(BDA_TAIL), next = tail + 2;
    if (next == rd16(BDA_END)) {
        next = rd16(BDA_START);
    }
    if (next != rd16(BDA_HEAD)) {       /* dropped when full */
        wr16(0x400 + tail, key);
        wr16(BDA_TAIL, next);
    }
}

/* DOSBox-X's IRQ1_Handler on one byte (the E0 prefix is its own byte: flags 3 bit 1). */
static void irq1_handler(uint8_t scan)
{
    uint8_t f1 = rd8(BDA_SHIFT), f2 = rd8(BDA_FLAGS2), f3 = rd8(BDA_FLAGS3);
    uint8_t e0 = (f3 & 0x02) != 0;
    uint16_t key;
    switch (scan) {
    case 0xe0: f3 |= 0x02; break;   /* prefix has its own IRQ, but no key */
    case 0x1d:                      /* Ctrl: left in flags 2, right in flags 3 */
        f1 |= CTRL;
        if (e0) f3 |= 0x04; else f2 |= 0x01;
        break;
    case 0x9d:
        if (e0) f3 &= ~0x04; else f2 &= ~0x01;
        if (!(f3 & 0x04) && !(f2 & 0x01)) f1 &= ~CTRL;
        break;
    case 0x2a: f1 |= LSHIFT; break;
    case 0xaa: f1 &= ~LSHIFT; break;
    case 0x36: f1 |= RSHIFT; break;
    case 0xb6: f1 &= ~RSHIFT; break;
    case 0x38:                      /* Alt */
        f1 |= ALT;
        if (e0) f3 |= 0x08; else f2 |= 0x02;
        break;
    case 0xb8:
        if (e0) f3 &= ~0x08; else f2 &= ~0x02;
        if (!(f3 & 0x08) && !(f2 & 0x02)) {
            f1 &= ~ALT;
            add_key(rd8(BDA_TOKEN));
            wr8(BDA_TOKEN, 0);
        }
        break;
    case 0x3a: f2 |= 0x40; break;   /* Caps Lock */
    case 0xba: f1 ^= CAPS; f2 &= ~0x40; break;
    case 0x45: f2 |= 0x20; break;   /* Num Lock */
    case 0xc5: f1 ^= NUM; f2 &= ~0x20; break;
    case 0x46: f2 |= 0x10; break;   /* Scroll Lock */
    case 0xc6: f1 ^= 0x10; f2 &= ~0x10; break;
    case 0xd2:                      /* Insert released */
        if (e0 || !(f1 & NUM)) {
            f1 ^= 0x80;
            f2 &= ~0x80;
        }
        break;
    case 0x47: case 0x48: case 0x49: case 0x4b: case 0x4c: case 0x4d:
    case 0x4f: case 0x50: case 0x51: case 0x52: case 0x53:
        if (e0) {                   /* grey cursor block */
            if (scan == 0x52) f2 |= 0x80;
            if (f1 & ALT) key = words[scan][0] + 0x5000;
            else if (f1 & CTRL) key = (words[scan][2] & 0xff00) | 0xe0;
            else if (f1 & (LSHIFT | RSHIFT | NUM)) key = (words[scan][1] & 0xff00) | 0xe0;
            else key = (words[scan][0] & 0xff00) | 0xe0;
            add_key(key);
        } else if (f1 & ALT) {
            wr8(BDA_TOKEN, (uint8_t)(rd8(BDA_TOKEN) * 10 + (uint8_t)words[scan][3]));
        } else if (f1 & CTRL) {
            add_key(words[scan][2]);
        } else if (((f1 & (LSHIFT | RSHIFT)) != 0) != ((f1 & NUM) != 0)) {
            add_key(words[scan][1]);
        } else {
            add_key(words[scan][0]);
        }
        break;
    case 0x37:
        if (e0) {
            rt_stop("keyboard: Print Screen (the BIOS's INT 05h)", scan, 0);
        }
        /* keypad *: a normal key */
        __attribute__((fallthrough));
    default:
        if (scan & 0x80 || scan > 0x58) {
            break;
        }
        key = words[scan][f1 & ALT ? 3 : f1 & CTRL ? 2 : f1 & (LSHIFT | RSHIFT) ? 1 : 0];
        if (f1 & CAPS) {            /* Caps Lock inverts Shift on letters */
            uint8_t c = (uint8_t)key;
            if (f1 & (LSHIFT | RSHIFT) ? c > 0x40 && c < 0x5b : c > 0x60 && c < 0x7b) {
                key = words[scan][f1 & (LSHIFT | RSHIFT) ? 0 : 1];
            }
        }
        if (e0 && scan == 0x1c) {   /* keypad Enter */
            key = f1 & ALT ? 0xa600 : (key & 0xff) | 0xe000;
        } else if (e0 && scan == 0x35) {    /* keypad / */
            key = f1 & ALT ? 0xa400 : f1 & CTRL ? 0x9500 : 0xe02f;
        }
        add_key(key);
        break;
    }
    if (scan != 0xe0) {
        f3 &= ~0x02;
    }
    if ((scan & 0x80) == 0) {
        f2 &= 0xf7;
    }
    wr8(BDA_SHIFT, f1);
    wr8(BDA_FLAGS2, f2);
    wr8(BDA_FLAGS3, f3);
}

void bios_int09(void)
{
    uint8_t scan = (uint8_t)port_in(0x60, 8);
    uint32_t v = rd32(0x15 * 4);
    if ((v >> 16 << 4) + (v & 0xffff) != BIOS_INT15) {
        rt_stop("INT 15h hooked (the BIOS's INT 09h would call it with AH=4Fh)", v, scan);
    }
    irq1_handler(scan);
    port_out(0x20, 8, 0x20);            /* the BIOS's EOI */
}
