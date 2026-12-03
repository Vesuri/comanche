/* The VGA as the game drives it (P5): BIOS mode 12h reprogrammed to 256 colours on four
 * unchained planes (MEASURED: BDA 40:49 = 12h, the GC and CRTC reads of the host
 * references). Four 64 KiB planes with latches, write modes 0-3, read modes 0-1, the
 * map mask, chain 4 (as DOSBox-X lays it out: plane = offset & 3 at offset >> 2), the
 * attribute controller, the DAC and the CRTC, with the index decoding of the reference's
 * card, DOSBox-X's default S3 Trio64 (its extension registers stop when used). Written for this project; the register
 * sets are the IBM VGA BIOS parameter tables for modes 03h, 12h and 13h. */
#include "rt386.h"

uint8_t vga_planes[4][0x10000];
uint8_t vga_dac[768];
/* entry386.s's rt_out16 writes the map mask itself (16t): the sequencer's registers and
 * index, w_mask, w_fast and text_mode are named for it. */
uint8_t vga_seq[8], vga_seq_i;
#define seq vga_seq
#define seq_i vga_seq_i
static uint8_t gc[9], crtc[0x19], attr[0x15], misc = 0x63;
static uint8_t gc_i, crtc_i, attr_i, attr_ff, dac_w, dac_r, dac_sub, dac_state, pel = 0xff;
uint8_t vga_latch[4];                  /* entry386.s's rt_vga_ld8 loads them too */
#define latch vga_latch
static uint8_t s3_lock;                 /* the S3 PLL unlock register, sequencer 08h */

/* The direct paths (step 12's profile, docs/feasibility.md): the window's bounds, and
 * the write and read forms the game uses with their result per byte, recomputed on every
 * sequencer and graphics controller write. FAST_PLAIN: write mode 0 with no set/reset,
 * rotate, ALU or bit mask: each enabled plane gets the byte. FAST_LATCH: write mode 1:
 * each enabled plane gets its latch. Read mode 0 unchained: the latches, then the read
 * map's plane. Any other setting takes the general path. */
enum { FAST_NONE, FAST_PLAIN, FAST_LATCH };   /* FAST_PLAIN is entry386.s's VGA_FAST_PLAIN */
_Static_assert(FAST_PLAIN == 1, "entry386.s VGA_FAST_PLAIN");
uint8_t vga_w_fast, vga_w_mask;
#define w_fast vga_w_fast
#define w_mask vga_w_mask
static uint8_t r_fast;
/* Step 16c: entry386.s's own direct path for a byte store (rt_vga_st8) reads the window's
 * bounds and vga_st_plain, the map mask while the form is FAST_PLAIN (0 otherwise: every
 * store takes the C path), and marks a shown change as mark() does. */
uint32_t vga_win_base = 0xa0000, vga_win_size = 0x20000;
uint8_t vga_st_plain;
/* 16l: rt_vga_ld8's own direct path reads vga_ld_plain, the read map's plane + 1 while
 * the read form is r_fast's (read mode 0 unchained; 0 otherwise: every load takes the C
 * path), loads the four latches and returns that plane's byte, as vga_rd does. */
uint8_t vga_ld_plain;
/* 16x: a VGA site's byte store inline (translator/lower386.py vga_st8) takes the window
 * offset below vga_st_size to vga_st_one, the one enabled plane's bytes: vga_st_size is
 * the window's size up to one plane's 64K (vga_st_lim) while the form is FAST_PLAIN with
 * a single plane enabled, 0 otherwise (every store calls rt_vga_st8). vga_st_tab gives
 * each map mask's one plane (0: none or several); entry386.s's rt_out16 reads it too. */
uint8_t *const vga_st_tab[16] = {
#ifdef PLANT_ST_ONE
    /* tests/host386_sabotage.py: several planes enabled taken as the lowest one */
    0, vga_planes[0], vga_planes[1], vga_planes[0], vga_planes[2], vga_planes[0],
    vga_planes[1], vga_planes[0], vga_planes[3], vga_planes[0], vga_planes[1],
    vga_planes[0], vga_planes[2], vga_planes[0], vga_planes[1], vga_planes[0]
#else
    0, vga_planes[0], vga_planes[1], 0, vga_planes[2], 0, 0, 0, vga_planes[3]
#endif
};
uint8_t *vga_st_one;
uint32_t vga_st_size, vga_st_lim;
#define win_base vga_win_base
#define win_size vga_win_size
/* Text mode 3: the game sets it only on its way out to DOS, then prints through DOS and
 * exits (m19-exit, MEASURED), touching no VGA port or memory. The model has no text mode:
 * it maps no window, so any access stops, as any port access does. */
uint8_t vga_text_mode;
#define text_mode vga_text_mode

#ifdef RT_LIVE
static void shown_update(void);
/* The start address the display uses: a VGA latches the CRTC's at the vertical retrace,
 * so the page the game flips to appears in the retrace it waits for, the DAC it then
 * writes with it (the flip, (root, 17408h): the start written, then 3DAh polled for bit 3
 * at 17482h; the palette's load, 2C4B6h, after it; MEASURED: the reference's start writes
 * are only that routine's, 17465h and 17471h, ports.csv of every milestone). The model
 * has no beam of its own: it latches at the guest's read of the retrace (vga_status_at)
 * and at a mode set. */
static uint32_t start_latched;
#endif
/* The displayed page's plane bytes (live builds: shown_update; none in the sync builds,
 * which never mark) and its changes (vga_view). entry386.s reads all three. */
volatile uint32_t vga_shown_changes;
uint32_t vga_shown_start, vga_shown_bytes;
#define shown_start vga_shown_start
#define shown_bytes vga_shown_bytes

static uint8_t map_mask(void)
{
#ifdef PLANT_MAP_MASK
    return 0x0f;                        /* tests/host386_sabotage.py */
#else
    return seq[2] & 0x0f;
#endif
}

static void st_update(void)
{
    vga_st_plain = w_fast == FAST_PLAIN ? w_mask : 0;
    vga_st_lim = win_size < 0x10000 ? win_size : 0x10000;
    vga_st_one = vga_st_tab[vga_st_plain & 0x0f];
    vga_st_size = vga_st_one ? vga_st_lim : 0;
    vga_ld_plain = r_fast ? (uint8_t)((gc[4] & 3) + 1) : 0;
}

static void fast_update(void)
{
    static const uint32_t base[4] = {0xa0000, 0xa0000, 0xb0000, 0xb8000};
    static const uint32_t size[4] = {0x20000, 0x10000, 0x8000, 0x8000};
    win_base = base[(gc[6] >> 2) & 3];
    win_size = size[(gc[6] >> 2) & 3];
    w_mask = map_mask();
    w_fast = FAST_NONE;
    if (!(seq[4] & 8)) {
        if ((gc[5] & 3) == 1) {
            w_fast = FAST_LATCH;
        } else if ((gc[5] & 3) == 0 && !(gc[1] & 0x0f) && !(gc[3] & 0x1f) && gc[8] == 0xff) {
            w_fast = FAST_PLAIN;
        }
    }
    r_fast = !(seq[4] & 8) && !(gc[5] & 8);
    st_update();
}

static const uint8_t SEQ12[5] = {0x03, 0x01, 0x0f, 0x00, 0x06};
static const uint8_t GC12[9] = {0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x05, 0x0f, 0xff};
static const uint8_t CRTC12[0x19] = {0x5f, 0x4f, 0x50, 0x82, 0x54, 0x80, 0x0b, 0x3e, 0x00, 0x40,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xea, 0x8c, 0xdf, 0x28, 0x00, 0xe7, 0x04, 0xe3, 0xff};
static const uint8_t ATTR12[0x15] = {0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x14, 0x07, 0x38, 0x39,
    0x3a, 0x3b, 0x3c, 0x3d, 0x3e, 0x3f, 0x01, 0x00, 0x0f, 0x00, 0x00};
static const uint8_t SEQ13[5] = {0x03, 0x01, 0x0f, 0x00, 0x0e};
static const uint8_t GC13[9] = {0x00, 0x00, 0x00, 0x00, 0x00, 0x40, 0x05, 0x0f, 0xff};
static const uint8_t CRTC13[0x19] = {0x5f, 0x4f, 0x50, 0x82, 0x54, 0x80, 0xbf, 0x1f, 0x00, 0x41,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x9c, 0x8e, 0x8f, 0x28, 0x40, 0x96, 0xb9, 0xa3, 0xff};
static const uint8_t ATTR13[0x15] = {0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09,
    0x0a, 0x0b, 0x0c, 0x0d, 0x0e, 0x0f, 0x41, 0x00, 0x0f, 0x00, 0x00};

static void copy(uint8_t *d, const uint8_t *s, int n)
{
    while (n--) {
        *d++ = *s++;
    }
}

void vga_reset(int mode)
{
    text_mode = 0;
    if (mode == 0x03) {
        text_mode = 1;
        win_size = 0;
        w_fast = FAST_NONE;
        r_fast = 0;
        st_update();
        return;
    }
    if (mode == 0x12) {
        copy(seq, SEQ12, 5); copy(gc, GC12, 9); copy(crtc, CRTC12, 0x19); copy(attr, ATTR12, 0x15);
        misc = 0xe3;
    } else if (mode == 0x13) {
        copy(seq, SEQ13, 5); copy(gc, GC13, 9); copy(crtc, CRTC13, 0x19); copy(attr, ATTR13, 0x15);
        misc = 0x63;
    } else {
        rt_stop("a video mode the VGA model does not set", (uint32_t)mode, 0);
    }
    for (int p = 0; p < 4; ++p) {
        for (uint32_t k = 0; k < 0x10000; ++k) {
            vga_planes[p][k] = 0;
        }
    }
    attr_ff = 0;
    fast_update();
#ifdef RT_LIVE
    start_latched = (uint32_t)crtc[0x0c] << 8 | crtc[0x0d];
    shown_update();
#endif
}

/* The window offset of a linear address, or -1 outside the mapped window. */
static inline int32_t window(uint32_t lin)
{
    uint32_t off = lin - win_base;
    return off < win_size ? (int32_t)off : -1;
}

uint8_t vga_rd(uint32_t lin)
{
    int32_t w = window(lin);
    if (w < 0) {
        rt_stop(text_mode ? "a VGA read in text mode (the model has none)"
                          : "a VGA read outside the mapped window", lin, gc[6]);
    }
    uint32_t off = (uint32_t)w;
    if (r_fast) {
        off &= 0xffff;
        latch[0] = vga_planes[0][off];
        latch[1] = vga_planes[1][off];
        latch[2] = vga_planes[2][off];
        latch[3] = vga_planes[3][off];
        return latch[gc[4] & 3];
    }
    if (seq[4] & 8) {
        uint32_t o = (off >> 2) & 0xffff;
        for (int p = 0; p < 4; ++p) {
            latch[p] = vga_planes[p][o];
        }
        return vga_planes[off & 3][o];
    }
    off &= 0xffff;
    for (int p = 0; p < 4; ++p) {
        latch[p] = vga_planes[p][off];
    }
    if (!(gc[5] & 8)) {
        return latch[gc[4] & 3];
    }
    uint8_t r = 0xff;
    for (int p = 0; p < 4; ++p) {
        if (gc[7] & (1 << p)) {
            uint8_t want = (gc[2] & (1 << p)) ? 0xff : 0;
            r &= (uint8_t)~(latch[p] ^ want);
        }
    }
    return r;
}

static uint8_t alu(uint8_t d, uint8_t l)
{
    switch ((gc[3] >> 3) & 3) {
    case 1: return d & l;
    case 2: return d | l;
    case 3: return d ^ l;
    default: return d;
    }
}

#ifdef RT_LIVE
/* The displayed rows: the vertical display end over the scan lines a row takes (09h's
 * maximum scan line, doubled by its bit 7). The game's mode is mode 12h's 480 lines with
 * 09h = 41h: 240 rows (MEASURED: the CRTC indices its code writes, the reference's port
 * log; (root, 174DDh)). Mode 13h gives 200. */
static uint32_t shown_rows(void)
{
    uint32_t vdisp = (crtc[0x12] | (crtc[7] & 2u) << 7 | (crtc[7] & 0x40u) << 3) + 1u;
#ifdef PLANT_VGA_SCAN
    uint32_t scans = 1u << (crtc[9] >> 7);          /* tests/test_vga386.py: the maximum scan line ignored */
#else
    uint32_t scans = ((crtc[9] & 0x1fu) + 1u) << (crtc[9] >> 7);
#endif
    return vdisp / scans;
}

/* The displayed page's changes, for a platform that shows it (vga_view): a write inside
 * the page's rows, the latched start address, the line stride or the rows (the DAC it
 * compares, when vga_dac_settled).
 * Live builds only; the sync builds compare the planes at the snapshots. */

static void shown_update(void)
{
    shown_start = start_latched;
#ifdef PLANT_SHOWN_ROWS
    shown_bytes = (uint32_t)crtc[0x13] * 2u * 200u;   /* tests/amiga_smoke386_sabotage.py: changes below row 200 lost */
#else
    shown_bytes = (uint32_t)crtc[0x13] * 2u * shown_rows();
#endif
}

static inline void mark(uint32_t o)
{
    if (((o - shown_start) & 0xffff) < shown_bytes) {
        ++vga_shown_changes;
    }
}

int vga_view(uint32_t *start, uint32_t *stride, uint32_t *rows, uint8_t *border)
{
    *start = shown_start;
    *stride = (uint32_t)crtc[0x13] * 2u;
    *rows = shown_rows();
    *border = attr[0x11];               /* the overscan colour */
    /* 256 colours, unchained, byte addressing: the game's display (docs/feasibility.md) */
    return !text_mode && !(seq[4] & 8) && (attr[0x10] & 0x40) && !(crtc[0x14] & 0x40) && (crtc[0x17] & 0x40);
}
/* The DAC's writes (3C9h) and the field task's question, asked each field: 1 when the
 * DAC may be shown, no write since the last call, so a palette is never shown half
 * loaded (the game loads all 768 bytes in one rep outsb, (root, 2C4CCh), which the field
 * task may interrupt); after two calls that saw writes, 1 anyway, so a palette that keeps
 * changing is still shown. */
static uint32_t dac_writes, dac_seen, dac_waits;

int vga_dac_settled(void)
{
    uint32_t n = dac_writes;
#ifndef PLANT_DAC_UNSETTLED
    if (n != dac_seen && dac_waits < 2) {   /* tests/test_vga386.py: always settled */
        dac_seen = n;
        ++dac_waits;
        return 0;
    }
#endif
    dac_seen = n;
    dac_waits = 0;
    return 1;
}
#define MARK(o) mark(o)
#else
#define MARK(o) ((void)0)
#endif

/* A byte at plane offset off (below 64 KiB) in w_fast's form. */
static inline void fast_wr(uint32_t off, uint8_t v)
{
    uint8_t m = w_mask;
    MARK(off);
    if (w_fast == FAST_PLAIN) {
#ifdef PLANT_FAST_PLAIN
        m &= 7;                         /* tests/host386_sabotage.py */
#endif
        if (m & 1) vga_planes[0][off] = v;
        if (m & 2) vga_planes[1][off] = v;
        if (m & 4) vga_planes[2][off] = v;
        if (m & 8) vga_planes[3][off] = v;
    } else {
        if (m & 1) vga_planes[0][off] = latch[0];
        if (m & 2) vga_planes[1][off] = latch[1];
        if (m & 4) vga_planes[2][off] = latch[2];
        if (m & 8) vga_planes[3][off] = latch[3];
    }
}

void vga_wr(uint32_t lin, uint8_t v)
{
    int32_t w = window(lin);
    if (w < 0) {
        rt_stop(text_mode ? "a VGA write in text mode (the model has none)"
                          : "a VGA write outside the mapped window", lin, gc[6]);
    }
    uint32_t off = (uint32_t)w;
    if (w_fast) {
        fast_wr(off & 0xffff, v);
        return;
    }
    uint8_t mask = map_mask();
    if (seq[4] & 8) {
        int p = (int)(off & 3);
        if (mask & (1 << p)) {
            vga_planes[p][(off >> 2) & 0xffff] = v;
        }
        return;
    }
    off &= 0xffff;
    MARK(off);
    int rot = gc[3] & 7;
    uint8_t r = (uint8_t)((v >> rot) | (v << (8 - rot)));
    uint8_t bm = gc[8];
    for (int p = 0; p < 4; ++p) {
        if (!(mask & (1 << p))) {
            continue;
        }
        uint8_t d, m = bm;
        switch (gc[5] & 3) {
        case 0:
            d = (gc[1] & (1 << p)) ? ((gc[0] & (1 << p)) ? 0xff : 0) : r;
            d = alu(d, latch[p]);
            break;
        case 1:
            vga_planes[p][off] = latch[p];
            continue;
        case 2:
            d = alu((v & (1 << p)) ? 0xff : 0, latch[p]);
            break;
        default:
            m = bm & r;
            d = alu((gc[0] & (1 << p)) ? 0xff : 0, latch[p]);
            break;
        }
        vga_planes[p][off] = (uint8_t)((d & m) | (latch[p] & ~m));
    }
}

uint8_t vga_port_in(uint16_t p)
{
    if (text_mode) {
        rt_stop("a VGA port read in text mode (the model has none)", p, 0);
    }
    switch (p) {
    case 0x3c1: return attr[attr_i & 0x1f];
    case 0x3c4: return seq_i;
    case 0x3c5:
        if (seq_i < 5) {
            return seq[seq_i];
        }
        if (seq_i == 8) {
            return s3_lock;
        }
        if (seq_i > 8 && s3_lock != 6) {
            return seq_i < 0x1b ? 0 : seq_i;        /* vga_s3.cpp SVGA_S3_ReadSEQ, locked */
        }
        if (seq_i < 8) {
            return 0;
        }
        rt_stop("an S3 extended sequencer register read", seq_i, s3_lock);
    case 0x3c6: return pel;
    case 0x3c7: return dac_state;
    case 0x3c8: return dac_w;
    case 0x3c9: {
        uint8_t v = vga_dac[dac_r * 3 + dac_sub];
        if (++dac_sub == 3) {
            dac_sub = 0;
            ++dac_r;
        }
        return v;
    }
    case 0x3cc: return misc;
    case 0x3ce: return gc_i;
    case 0x3cf: return gc_i < 9 ? gc[gc_i] : 0;
    case 0x3d4: return crtc_i;
    case 0x3d5:
        if (crtc_i >= 0x19) {
            rt_stop("an S3 extended CRTC register read", crtc_i, 0);
        }
        return crtc[crtc_i];
    case 0x3da: attr_ff = 0; return 0;
    default:
        rt_stop("a VGA port read the model does not have", p, 0);
    }
}

void vga_port_out(uint16_t p, uint8_t v)
{
    if (text_mode) {
        rt_stop("a VGA port write in text mode (the model has none)", p, v);
    }
    switch (p) {
    case 0x3c0:
        if (!attr_ff) {
            attr_i = v & 0x3f;
        } else if ((attr_i & 0x1f) < 0x15) {
            attr[attr_i & 0x1f] = v;
        }
        attr_ff ^= 1;
        return;
    case 0x3c2: misc = v; return;
    case 0x3c4: seq_i = v & 0x3f; return;   /* the S3 Trio decodes 6 bits (vga_seq.cpp) */
    case 0x3c5:
        if (seq_i == 2) {
            seq[2] = v;                     /* the map mask: only the mask changes */
            w_mask = map_mask();
            st_update();
        } else if (seq_i < 5) {
            seq[seq_i] = v;
            fast_update();
        } else if (seq_i == 8) {
            s3_lock = v;
        } else if (seq_i > 8 && s3_lock == 6) {
            rt_stop("an S3 extended sequencer register written", seq_i, v);
        }                                   /* 5-7, and S3's while locked: ignored */
        return;
    case 0x3c6: pel = v; return;
    case 0x3c7: dac_r = v; dac_sub = 0; dac_state = 3; return;
    case 0x3c8: dac_w = v; dac_sub = 0; dac_state = 0; return;
    case 0x3c9:
#ifdef PLANT_DAC
        vga_dac[dac_w * 3 + dac_sub] = v & 0x1f;    /* tests/host386_sabotage.py */
#else
        vga_dac[dac_w * 3 + dac_sub] = v & 0x3f;
#endif
#ifdef RT_LIVE
        ++dac_writes;
#endif
        if (++dac_sub == 3) {
            dac_sub = 0;
            ++dac_w;
        }
        return;
    case 0x3ce: gc_i = v & 0x0f; return;
    case 0x3cf:
        if (gc_i < 9 && gc[gc_i] != v) {
            gc[gc_i] = v;                   /* an unchanged value changes no form */
            fast_update();
        }
        return;
    case 0x3d4: crtc_i = v; return;         /* all 8 bits (vga_crtc.cpp) */
    case 0x3d5:
        if (crtc_i >= 0x19) {
            rt_stop("an S3 extended CRTC register written", crtc_i, v);
        }
        if (crtc_i < 0x19 && !(crtc_i <= 7 && (crtc[0x11] & 0x80) && crtc_i != 7)) {
            crtc[crtc_i] = v;
#ifdef RT_LIVE
#ifdef PLANT_START_UNLATCHED
            if (crtc_i == 0x0c || crtc_i == 0x0d) {     /* tests/test_vga386.py: shown at once */
                start_latched = (uint32_t)crtc[0x0c] << 8 | crtc[0x0d];
                ++vga_shown_changes;
                shown_update();
            }
#endif
            if (crtc_i == 0x13 || crtc_i == 0x07 || crtc_i == 0x09 || crtc_i == 0x12) {
                ++vga_shown_changes;
                shown_update();
            }
#endif
        } else if (crtc_i == 7 && (crtc[0x11] & 0x80)) {
            crtc[7] = (uint8_t)((crtc[7] & ~0x10) | (v & 0x10));
        }
        return;
    default:
        rt_stop("a VGA port write the model does not have", p, v);
    }
}

/* The CRTC start address: the displayed page (the host compares the shown frame). */
uint32_t vga_start(void)
{
    return (uint32_t)crtc[0x0c] << 8 | crtc[0x0d];
}

/* -- the VGA memory sites (translator/lower386.py: load, store, vga_string) ---------- */
static int in_window(uint32_t lin) { return lin >= 0xa0000 && lin < 0xc0000; }
/* Input status 1 (3DAh) at PIT time now, live builds without a beam (the host): the
 * position in the frame the CRTC's timing gives (the misc output's dot clock, 25.175 or
 * 28.322 MHz; 8 or 9 dots a character), DERIVED as DOSBox-X's vga.cpp times it. Bit 2
 * always reads set, bit 0 outside the active display, bit 3 in the vertical retrace (the
 * values 04h, 05h and 0Dh the reference reads, MEASURED). The phase is kept between calls
 * in 1/256 PIT ticks, so no product overflows. */
static uint32_t status_last, status_phase;

uint8_t vga_status_at(uint32_t now)
{
    if (text_mode) {
        rt_stop("a VGA status read in text mode (the model has none)", now, 0);
    }
    uint32_t khz = (misc & 0x0c) == 0x04 ? 28322u : 25175u;
    uint32_t dots = (seq[1] & 1) ? 8u : 9u;
    uint32_t htotal = (crtc[0] + 5u) * dots;
    uint32_t hdisp = (crtc[1] + 1u) * dots;
    uint32_t vtotal = (crtc[6] | (crtc[7] & 1u) << 8 | (crtc[7] & 0x20u) << 4) + 2u;
    uint32_t vdisp = (crtc[0x12] | (crtc[7] & 2u) << 7 | (crtc[7] & 0x40u) << 3) + 1u;
    uint32_t vrs = crtc[0x10] | (crtc[7] & 4u) << 6 | (crtc[7] & 0x80u) << 2;
    uint32_t vre = (vrs & ~0x0fu) | (crtc[0x11] & 0x0fu);
    if (vre <= vrs) {
        vre += 0x10;
    }
    uint32_t line_q8 = htotal * 1193182u / 1000u * 256u / khz;    /* PIT ticks x 256 */
    uint32_t frame_q8 = line_q8 * vtotal;
    status_phase = (status_phase + (now - status_last) % (frame_q8 >> 8 | 1) * 256u) % frame_q8;
    status_last = now;
    uint32_t line = status_phase / line_q8, x = status_phase % line_q8 * htotal / line_q8;
    uint8_t v = 0x04;
    if (line >= vdisp || x >= hdisp) {
        v |= 0x01;
    }
#ifndef PLANT_RETRACE
    if (line >= vrs && line < vre) {    /* tests/host386_live_sabotage.py: never */
        v |= 0x08;
    }
#endif
#ifdef RT_LIVE
    uint32_t want = (uint32_t)crtc[0x0c] << 8 | crtc[0x0d];
    if ((v & 0x08) && start_latched != want) {
        start_latched = want;           /* the retrace the guest sees: the flip shows */
        ++vga_shown_changes;
        shown_update();
    }
#endif
    return v;
}

static uint8_t mem_rd(uint32_t lin) { return in_window(lin) ? vga_rd(lin) : rd8(lin); }
static void mem_wr(uint32_t lin, uint8_t v)
{
    if (in_window(lin)) {
        vga_wr(lin, v);
    } else {
        wr8(lin, v);
    }
}

/* A w-bit access is w / 8 byte accesses in ascending order, as DOSBox-X's VGA handlers
 * split them (readw/readd, writew/writed). */
uint32_t rt_vga_ld_c(uint32_t w, uint32_t lin)
{
    uint32_t v = 0;
    for (uint32_t k = 0; k < w / 8; ++k) {
        v |= (uint32_t)mem_rd(lin + k) << (8 * k);
    }
    return v;
}

void rt_vga_st_c(uint32_t w, uint32_t lin, uint32_t v)
{
    for (uint32_t k = 0; k < w / 8; ++k) {
        mem_wr(lin + k, (uint8_t)(v >> (8 * k)));
    }
}

static uint32_t index_step(uint32_t r, int32_t step, int a32)
{
    return a32 ? r + (uint32_t)step : (r & 0xffff0000u) | ((r + (uint32_t)step) & 0xffff);
}

/* Step 16c: a plane's run of n bytes from plane offset o (no wrap), by longs once the
 * destination is aligned. plane_copy takes them from guest memory at any alignment: the
 * 68020's longs need none, and an aligned(1) type would make gcc read them bytewise.
 * plane_fill repeats pat's bytes, the first at d[0]. */
typedef uint32_t __attribute__((may_alias)) u32_any;

static void plane_copy(uint8_t *d, const uint8_t *s, uint32_t n)
{
    while (n && ((uintptr_t)d & 3)) {
        *d++ = *s++;
        --n;
    }
    for (; n >= 4; n -= 4, d += 4, s += 4) {
        *(uint32_t *)(void *)d = *(const u32_any *)(const void *)s;
    }
    while (n--) {
        *d++ = *s++;
    }
}

static void plane_fill(uint8_t *d, uint32_t pat, uint32_t n)
{
    while (n && ((uintptr_t)d & 3)) {
        *d++ = (uint8_t)(pat >> 24);
        pat = pat << 8 | pat >> 24;
        --n;
    }
    for (; n >= 4; n -= 4, d += 4) {
        *(uint32_t *)(void *)d = pat;
    }
    for (; n; --n) {
        *d++ = (uint8_t)(pat >> 24);
        pat = pat << 8 | pat >> 24;
    }
}

/* One mark for a run of plane bytes [off, off + bytes) (bytes below 64 KiB): a change
 * when any of them is in the shown page, as mark() per byte would count one or more. */
static inline void mark_run(uint32_t off, uint32_t bytes)
{
    uint32_t a = (off - shown_start) & 0xffff;
    if (shown_bytes && (a < shown_bytes || a + bytes > 0x10000u)) {
        ++vga_shown_changes;
    }
}

/* The direct path of a whole string op forward (DF 0), n elements of k bytes: the
 * destination inside the window and, for movs, the source outside the VGA's addresses,
 * neither index wrapping at 64 KiB in 16-bit addressing. Its reads leave the latches as
 * they were, so element order is byte order and each enabled plane is written whole in
 * its turn (the latches in write mode 1, the bytes in mode 0); the registers end as n
 * steps leave them. Returns 0, nothing done, when the op is not of that form. */
static int string_fast(int stos, int rep, int a32, int src, uint32_t k, uint32_t n)
{
    uint32_t bytes = n * k;
    uint32_t di = a32 ? rt_r.edi : (rt_r.edi & 0xffff);
    uint32_t si = a32 ? rt_r.esi : (rt_r.esi & 0xffff);
    if (!a32 && (di + bytes > 0x10000u || (!stos && si + bytes > 0x10000u))) {
        return 0;
    }
    uint32_t off = base_of(S_ES) + di - win_base;
    if (off >= win_size || bytes > win_size - off || bytes > 0x10000u) {
        return 0;
    }
    uint32_t from = base_of(src) + si;
    if (!stos && ((from + bytes > 0xa0000u && from < 0xc0000u) || from + bytes < from)) {
        return 0;
    }
    uint32_t e = rt_r.eax, pat;         /* stos: byte j of the run is eax's byte j % k */
    if (k == 1) {
        pat = (e & 0xff) * 0x01010101u;
    } else if (k == 2) {
        pat = ((e & 0xff) << 8 | (e >> 8 & 0xff)) * 0x00010001u;
    } else {
        pat = (e & 0xff) << 24 | (e & 0xff00) << 8 | (e >> 8 & 0xff00) | e >> 24;
    }
    uint8_t m = w_mask;
#ifdef PLANT_FAST_PLAIN
    if (w_fast == FAST_PLAIN) {
        m &= 7;                         /* tests/host386_sabotage.py */
    }
#endif
    off &= 0xffff;
    mark_run(off, bytes);
    for (int p = 0; p < 4; ++p) {
        if (!(m & (1 << p))) {
            continue;
        }
        uint8_t l = latch[p];
        for (uint32_t o = off, j = 0; j < bytes; o = 0) {
            uint32_t run = bytes - j < 0x10000u - o ? bytes - j : 0x10000u - o;
            if (w_fast == FAST_LATCH) {
                plane_fill(&vga_planes[p][o], (uint32_t)l * 0x01010101u, run);
            } else if (stos) {
                uint32_t r = (j & 3) * 8;
                plane_fill(&vga_planes[p][o], r ? pat << r | pat >> (32 - r) : pat, run);
            } else {
                plane_copy(&vga_planes[p][o], rt_guest + from + j, run);
            }
            j += run;
        }
    }
    if (!stos) {
        rt_r.esi = index_step(rt_r.esi, (int32_t)bytes, a32);
    }
#ifdef PLANT_FAST_STRING
    bytes -= k;                         /* tests/host386_sabotage.py */
#endif
    rt_r.edi = index_step(rt_r.edi, (int32_t)bytes, a32);
    if (rep) {
        rt_r.ecx = a32 ? rt_r.ecx - n : (rt_r.ecx & 0xffff0000u) | ((rt_r.ecx - n) & 0xffff);
    }
    return 1;
}

/* 16n: the direct path of a whole movs forward (DF 0), n elements of k bytes, whose source
 * is inside the window, unchained (no chain 4), neither its source nor its destination
 * wrapping at 64 KiB (the planes' or 16-bit addressing's). Each byte read loads the four
 * latches, so they end as the last byte's. To memory outside the VGA's addresses in read
 * mode 0: the read map's bytes (the load's and the view switch's copies of the console's
 * planes, movsd). To the window in write mode 1, bytes (k = 1: a wider element writes
 * every byte from its last byte's latches) and the runs apart: each enabled plane's bytes
 * copied, the VGA's latched copy (the console between pages). Returns 0, nothing done,
 * when the op is not of that form. */
static int string_from_vga(int rep, int a32, int src, uint32_t k, uint32_t n)
{
    uint32_t di = a32 ? rt_r.edi : (rt_r.edi & 0xffff);
    uint32_t si = a32 ? rt_r.esi : (rt_r.esi & 0xffff);
    if ((seq[4] & 8) || n > 0x10000u) {
        return 0;
    }
    uint32_t bytes = n * k;
    if (!a32 && (di + bytes > 0x10000u || si + bytes > 0x10000u)) {
        return 0;
    }
    uint32_t from = base_of(src) + si - win_base;
    if (from >= win_size || bytes > win_size - from || (from & 0xffff) + bytes > 0x10000u) {
        return 0;
    }
    from &= 0xffff;
    uint32_t to = base_of(S_ES) + di;
    if (to + bytes > 0xa0000u && to < 0xc0000u) {
        uint32_t off = to - win_base;
        if (w_fast != FAST_LATCH || k != 1 || off >= win_size || bytes > win_size - off ||
            (off & 0xffff) + bytes > 0x10000u) {
            return 0;
        }
        off &= 0xffff;
        if (off < from + bytes && from < off + bytes) {
            return 0;                   /* overlapping runs: the bytes' own order */
        }
        mark_run(off, bytes);
        for (int p = 0; p < 4; ++p) {
            if (w_mask & (1 << p)) {
#ifndef PLANT_FROM_VGA_LATCH
                plane_copy(&vga_planes[p][off], &vga_planes[p][from], bytes);
#else
                plane_copy(&vga_planes[p][off], &vga_planes[p][from + 1], bytes);  /* tests/host386_sabotage.py */
#endif
            }
        }
    } else {
        if (!r_fast || to + bytes > GUEST_BYTES || to + bytes < to) {
            return 0;
        }
#ifndef PLANT_FROM_VGA
        plane_copy(rt_guest + to, &vga_planes[gc[4] & 3][from], bytes);
#else
        plane_copy(rt_guest + to, &vga_planes[(gc[4] + 1) & 3][from], bytes);  /* tests/host386_sabotage.py */
#endif
    }
    for (int p = 0; p < 4; ++p) {
        latch[p] = vga_planes[p][from + bytes - 1];
    }
    rt_r.esi = index_step(rt_r.esi, (int32_t)bytes, a32);
    rt_r.edi = index_step(rt_r.edi, (int32_t)bytes, a32);
    if (rep) {
        rt_r.ecx = a32 ? rt_r.ecx - n : (rt_r.ecx & 0xffff0000u) | ((rt_r.ecx - n) & 0xffff);
    }
    return 1;
}

/* movs or stos at a VGA site, whole: d = op (0 movs, 1 stos) | bytes << 4 | rep << 8 |
 * 32-bit addresses << 9 | the source segment << 12. A movs element is read whole, then
 * written (DOSBox-X's readd before writed: the latches hold the last byte read). */
void rt_vga_string_c(uint32_t d)
{
    int stos = d & 1, rep = (d >> 8) & 1, a32 = (d >> 9) & 1, src = (d >> 12) & 7;
    uint32_t k = (d >> 4) & 0xf;
    int32_t step = ST8(G_DF) ? -(int32_t)k : (int32_t)k;
    uint32_t n = !rep ? 1 : a32 ? rt_r.ecx : (rt_r.ecx & 0xffff);
    if (!stos && step > 0 && n && string_from_vga(rep, a32, src, k, n)) {
        return;
    }
    if (w_fast && step > 0 && n && n <= 0x20000u >> (k >> 1) && string_fast(stos, rep, a32, src, k, n)) {
        return;
    }
    while (n--) {
        uint32_t to = base_of(S_ES) + (a32 ? rt_r.edi : (rt_r.edi & 0xffff));
        uint8_t b[4];
        if (stos) {
            for (uint32_t j = 0; j < k; ++j) {
                b[j] = (uint8_t)(rt_r.eax >> (8 * j));
            }
        } else {
            uint32_t from = base_of(src) + (a32 ? rt_r.esi : (rt_r.esi & 0xffff));
            for (uint32_t j = 0; j < k; ++j) {
                b[j] = mem_rd(from + j);
            }
            rt_r.esi = index_step(rt_r.esi, step, a32);
        }
        for (uint32_t j = 0; j < k; ++j) {
            mem_wr(to + j, b[j]);
        }
        rt_r.edi = index_step(rt_r.edi, step, a32);
        if (rep) {
            rt_r.ecx = a32 ? rt_r.ecx - 1 : (rt_r.ecx & 0xffff0000u) | ((rt_r.ecx - 1) & 0xffff);
        }
    }
}

