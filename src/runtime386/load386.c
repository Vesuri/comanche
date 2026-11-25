/* The DOS loader (step 12): the reference machine at COMANCHE.EXE's unpacked entry,
 * (root, 09BCh), built from the game's own file. Written for this project after X-Wing's
 * src/runtime/machine.c rt_start, psp and exec_root (pinned in manifest/references.tsv).
 *
 * DOSBox-X's EXEC from its shell: the environment, the MCB chain from the environment
 * up, the PSP, the module at PSP + 10h. Then the LZEXE 0.91 stub's work, natively
 * (annotations/hle.csv, owner 2026-11-25): it copies itself up by its `inc` paragraphs,
 * moves the packed data up as far, unpacks it down from the load segment, adds the load
 * segment to each relocation and jumps to the entry, leaving its registers, its three
 * stack words and the bytes above the image as the reference has them. Checked byte for
 * byte against m01-boot-0 outside DOSBox-X's own areas, which the game never reads
 * (tests/host386.py --boot). Values marked MEASURED are the reference's at m01-boot-0. */
#include "rt386.h"
#include "platform.h"

#define PSP_SEG 0x0814          /* MEASURED (dos386.c PSP_SEG) */
#define ENV_SEG 0x07ca          /* MEASURED: the environment, its MCB below it */
#define ENV_PARAS 0x49
#define TOP_SEG 0x9fff          /* MEASURED: the first segment past DOS memory */
#define PARENT_PSP 0x0701       /* MEASURED: the shell (COMMAND.COM) */
#define EXEC_FLAGS 0x7202       /* DOSBox-X's FLAGS at an EXEC entry (X-Wing, MEASURED) */
#define CR0_386 0x7ffffff0u     /* MEASURED: DOSBox-X's 386 reads CR0 with bits 4-30 set */
#define LZ91_STUB_FNV 0x6eff0172u   /* the stub's code, (stub, 0Eh-157h), FNV-1a */
#define LZ91_STUB_CODE 0x0e
#define LZ91_STUB_TABLE 0x158   /* the packed relocation table follows the code */

/* The reference launch (tools/pc_run.py: `comanche` in C:\COMANCHE, no arguments): the
 * shell's environment, then the program's path. MEASURED. */
static const char environment[] =
    "PATH=Z:\\;Z:\\SYSTEM;Z:\\BIN;Z:\\DOS;Z:\\4DOS;Z:\\DEBUG;Z:\\TEXTUTIL;Z:\\PATCHING\0"
    "COMSPEC=Z:\\COMMAND.COM\0"
    "PROMPT=$P$G\0"
    "BLASTER=A220 I7 D1 P330 T5\0"
    "\0\1\0C:\\COMANCHE\\COMANCHE.EXE";

/* The interrupt vectors at entry, MEASURED: the BIOS's and DOS's entries (DOSBox-X's
 * callbacks in F000h, the VGA BIOS in C000h, the XMS and EMS stubs, the shell's INT 23h
 * and 24h). The runtime keeps them to tell a vector the game moved (machine386.c). */
static const struct { uint8_t vector; uint16_t seg, off; } vectors[] = {
    {0x00, 0xf000, 0xca60}, {0x01, 0x0070, 0x000e}, {0x02, 0x0070, 0x000e}, {0x03, 0x0070, 0x000e},
    {0x04, 0x0070, 0x000e}, {0x05, 0xf000, 0xff54}, {0x06, 0xf000, 0xca60}, {0x07, 0xf000, 0xca60},
    {0x08, 0xf000, 0xfea5}, {0x09, 0xf000, 0xe987}, {0x0a, 0xf000, 0xff55}, {0x0b, 0xf000, 0xce60},
    {0x0c, 0xf000, 0xce60}, {0x0d, 0xf000, 0xce60}, {0x0e, 0xf000, 0xccc0}, {0x0f, 0x0070, 0x000e},
    {0x10, 0xc000, 0x00ee}, {0x11, 0xf000, 0xcb00}, {0x12, 0xf000, 0xcb20}, {0x13, 0xf000, 0xcf40},
    {0x14, 0xf000, 0xcb60}, {0x15, 0xf000, 0xcb80}, {0x16, 0xf000, 0xcfa0}, {0x17, 0xf000, 0xcba0},
    {0x18, 0xf000, 0xcce0}, {0x19, 0xf000, 0xcc40}, {0x1a, 0xf000, 0xcbc0}, {0x1b, 0xf000, 0xd1a0},
    {0x1c, 0xf000, 0xcbe0}, {0x1d, 0xf000, 0xc958}, {0x1e, 0xfc94, 0x0002}, {0x1f, 0xc000, 0x05e9},
    {0x20, 0xf000, 0xd0c0}, {0x21, 0xf000, 0xd0e0}, {0x22, 0xf000, 0xdac8}, {0x23, 0x0701, 0x0128},
    {0x24, 0x0701, 0x0110}, {0x25, 0xf000, 0xd100}, {0x26, 0xf000, 0xd120}, {0x27, 0xf000, 0xd140},
    {0x28, 0xf000, 0xd160}, {0x29, 0xf000, 0xd180}, {0x2a, 0xf000, 0xd220}, {0x2b, 0xf000, 0xca60},
    {0x2c, 0xf000, 0xca60}, {0x2d, 0xf000, 0xca60}, {0x2e, 0x0701, 0x0118}, {0x2f, 0xf000, 0xd200},
    {0x30, 0x00d1, 0xc0ea}, {0x31, 0xf000, 0xcaf0}, {0x32, 0xf000, 0xca60}, {0x33, 0xc400, 0x0010},
    {0x34, 0xf000, 0xca60}, {0x35, 0xf000, 0xca60}, {0x36, 0xf000, 0xca60}, {0x37, 0xf000, 0xca60},
    {0x38, 0xf000, 0xca60}, {0x39, 0xf000, 0xca60}, {0x3a, 0xf000, 0xca60}, {0x3b, 0xf000, 0xca60},
    {0x3c, 0xf000, 0xca60}, {0x3d, 0xf000, 0xca60}, {0x3e, 0xf000, 0xca60}, {0x3f, 0xf000, 0xca60},
    {0x40, 0xf000, 0xca60}, {0x41, 0xf000, 0xcf60}, {0x42, 0xf000, 0xca60}, {0x43, 0xc000, 0x01e9},
    {0x44, 0xf000, 0xca60}, {0x45, 0xf000, 0xca60}, {0x46, 0xf000, 0xcf80}, {0x47, 0xf000, 0xca60},
    {0x48, 0xf000, 0xca60}, {0x49, 0xf000, 0xca60}, {0x4a, 0xf000, 0xca60}, {0x4b, 0xf000, 0xd260},
    {0x4c, 0xf000, 0xca60}, {0x4d, 0xf000, 0xca60}, {0x4e, 0xf000, 0xca60}, {0x4f, 0xf000, 0xca60},
    {0x50, 0xf000, 0xca60}, {0x51, 0xf000, 0xca60}, {0x52, 0xf000, 0xca60}, {0x53, 0xf000, 0xca60},
    {0x54, 0xf000, 0xca60}, {0x55, 0xf000, 0xca60}, {0x56, 0xf000, 0xca60}, {0x57, 0xf000, 0xca60},
    {0x58, 0xf000, 0xca60}, {0x59, 0xf000, 0xca60}, {0x5a, 0xf000, 0xca60}, {0x5b, 0xf000, 0xca60},
    {0x5c, 0xf000, 0xca60}, {0x5d, 0xf000, 0xca60}, {0x5e, 0xf000, 0xca60}, {0x5f, 0xf000, 0xca60},
    {0x66, 0xf000, 0xca60}, {0x68, 0xf000, 0xca60}, {0x69, 0xf000, 0xca60}, {0x6a, 0xf000, 0xca60},
    {0x6b, 0xf000, 0xca60}, {0x6c, 0xf000, 0xca60}, {0x6d, 0xf000, 0xca60}, {0x6e, 0xf000, 0xca60},
    {0x6f, 0xf000, 0xca60}, {0x70, 0xf000, 0xcc00}, {0x71, 0xf000, 0xcc20}, {0x72, 0xf000, 0xce60},
    {0x73, 0xf000, 0xce60}, {0x74, 0xf000, 0xd000}, {0x76, 0xf000, 0xcc80}, {0x77, 0xf000, 0xcca0},
};

/* The BIOS data area at entry, MEASURED (non-zero runs of 0040:0000-00FF): the ports,
 * equipment, keyboard buffer, the text mode and cursor, the CRTC base and EGA/VGA fields. */
static const struct { uint16_t at; uint8_t n; uint8_t bytes[24]; } bda[] = {
    {0x400, 4, {0xf8, 0x03, 0xf8, 0x02}},
    {0x408, 2, {0x78, 0x03}},
    {0x410, 5, {0x67, 0x44, 0x00, 0x80, 0x02}},
    {0x41a, 3, {0x1e, 0x00, 0x1e}},
    {0x449, 5, {0x03, 0x50, 0x00, 0x00, 0x10}},
    {0x451, 1, {0x05}},
    {0x460, 7, {0x07, 0x06, 0x00, 0xd4, 0x03, 0x29, 0x30}},
    {0x475, 22, {0x02, 0x00, 0x00, 0x0a, 0x0a, 0x0a, 0x00, 0x0a, 0x0a, 0x01, 0x01, 0x1e, 0x00, 0x3e, 0x00, 0x18, 0x10, 0x00, 0x60, 0xf9, 0x51, 0x0b}},
    {0x496, 2, {0x10, 0x10}},
    {0x4a8, 4, {0xe8, 0x31, 0x00, 0xc0}},
};

static uint32_t lin16(uint16_t seg, uint16_t off)
{
    return ((uint32_t)seg << 4) + off;
}

static void put_bytes(uint32_t a, const void *src, uint32_t n)
{
    const uint8_t *s = src;
    while (n--) {
        wr8(a++, *s++);
    }
}

static void mcb(uint16_t seg, char type, uint16_t owner, uint16_t paras, const char *name)
{
    uint32_t a = lin16(seg, 0);
    wr8(a, (uint8_t)type);
    wr16(a + 1, owner);
    wr16(a + 3, paras);
    put_bytes(a + 8, name, 8);
}

/* DOS 5's PSP as DOSBox-X builds it for an EXEC from its shell (X-Wing's psp). */
static void psp(uint16_t seg)
{
    static const uint8_t jft[20] = {1, 1, 1, 0, 2, 0xff, 0xff, 0xff, 0xff, 0xff,
                                    0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff};
    uint32_t p = lin16(seg, 0);
    wr16(p + 0x00, 0x20cd);                          /* INT 20h */
    wr16(p + 0x02, TOP_SEG);
    put_bytes(p + 0x05, "\x9a\xf0\xfe\x1d\xf0", 5);  /* the CP/M far call */
    wr16(p + 0x0a, 0xdac8); wr16(p + 0x0c, 0xf000);  /* INT 22h */
    wr16(p + 0x0e, 0x0128); wr16(p + 0x10, PARENT_PSP);  /* INT 23h */
    wr16(p + 0x12, 0x0110); wr16(p + 0x14, PARENT_PSP);  /* INT 24h */
    wr16(p + 0x16, PARENT_PSP);
    put_bytes(p + 0x18, jft, sizeof jft);
    wr16(p + 0x2c, ENV_SEG);
    wr16(p + 0x2e, 0x05e6); wr16(p + 0x30, 0x071b);  /* the shell's SS:SP */
    wr16(p + 0x32, 20);
    wr16(p + 0x34, 0x18); wr16(p + 0x36, seg);
    wr16(p + 0x38, 0xffff); wr16(p + 0x3a, 0xffff);
    wr16(p + 0x40, 0x0005);                          /* DOS 5.0 */
    put_bytes(p + 0x50, "\xcd\x21\xcb", 3);
    for (int f = 0; f < 2; ++f) {                    /* FCBs 1 and 2: no arguments */
        for (int k = 1; k < 12; ++k) {
            wr8(p + 0x5c + 0x10 * f + k, ' ');
        }
    }
    wr8(p + 0x80, 0);                                /* an empty command tail */
    wr8(p + 0x81, '\r');
}

static void need(int32_t got, int32_t want)
{
    if (got != want) {
        rt_stop("COMANCHE.EXE: a short read", (uint32_t)got, (uint32_t)want);
    }
}

/* A copy to a higher address, from the top down, as the stub's `std; rep movs`. */
static void move_up(uint32_t to, uint32_t from, uint32_t n)
{
    while (n--) {
        wr8(to + n, rd8(from + n));
    }
}

/* The stub's registers at its jump to the entry. */
struct stub_exit {
    uint16_t ax, bx, cx, dx, si, di, bp, sp, ss, ds, cs, ip;
};

/* LZEXE 0.91's unpack, as the stub runs it: bits from a word buffer (bp, its count in
 * dl, a new word read after the 16th bit is taken), a literal for a 1 bit, else a copy
 * of 2-5 bytes from up to 256 back, or of 3-9 or 2-256 bytes from up to 8 KiB back; the
 * end at a long copy of count 0. The source stays ahead of the destination. */
static void unpack(uint32_t s, uint32_t d, struct stub_exit *x)
{
    uint16_t bp, cx = 0;
    uint8_t dl;
#define WORD() (s += 2, rd16(s - 2))
#define BIT() (b = bp & 1, bp >>= 1, (--dl == 0) ? (bp = WORD(), dl = 16) : 0, b)
    int b;
    bp = WORD();
    dl = 16;
    for (;;) {
        if (BIT()) {
            wr8(d++, rd8(s++));
            continue;
        }
        int16_t back;
        cx = 0;
        if (!BIT()) {
            cx = (uint16_t)(BIT() << 1);
            cx |= (uint16_t)BIT();
            cx += 2;
            back = (int16_t)(0xff00 | rd8(s++));
        } else {
            uint16_t w = WORD();
            uint8_t lo = (uint8_t)w, hi = (uint8_t)(w >> 8);
            back = (int16_t)((((hi >> 3) | 0xe0) << 8) | lo);
            cx = 3;                                  /* mov cl,3 (ch 0) */
            if (hi & 7) {
                cx = (uint16_t)((hi & 7) + 2);
            } else {
                uint8_t n = rd8(s++);
                if (n == 0) {
                    break;                           /* the end */
                }
                if (n == 1) {
                    continue;                        /* a segment step: no data */
                }
                cx = (uint16_t)(n + 1);
            }
        }
        while (cx--) {
            wr8(d, rd8(d + back));
            ++d;
        }
        cx = 0;                                      /* loop leaves cx 0 */
    }
#undef BIT
#undef WORD
    x->bp = bp;
#ifdef PLANT_LOAD_BP
    x->bp ^= 1;                                      /* tests/host386_sabotage.py */
#endif
    x->cx = 3;                                       /* the end's mov cl,3 */
    x->dx = dl;                                      /* dh stays 0 */
}

/* EXEC COMANCHE.EXE at PSP + 10h, then the stub's work. */
static void exec_root(struct stub_exit *x)
{
    uint8_t h[0x20];
    const uint16_t load = PSP_SEG + 0x10;
    int32_t f = plat_open("COMANCHE.EXE", 0);
    if (f < 0) {
        rt_stop("COMANCHE.EXE not found", 0, 0);
    }
    need(plat_read(f, h, sizeof h), sizeof h);
#define HW(o) ((uint16_t)(h[o] | h[(o) + 1] << 8))
    if (HW(0) != 0x5a4d || h[0x1c] != 'L' || h[0x1d] != 'Z' || h[0x1e] != '9' || h[0x1f] != '1') {
        rt_stop("COMANCHE.EXE is not LZEXE 0.91", HW(0), HW(0x1c));
    }
    if (HW(6) != 0) {
        rt_stop("COMANCHE.EXE: relocations in the packed header", HW(6), 0);
    }
    uint32_t size = HW(4) * 512u - (HW(2) ? 512u - HW(2) : 0) - HW(8) * 16u;
    if (lin16(load, 0) + size > lin16(TOP_SEG, 0)) {
        rt_stop("COMANCHE.EXE does not fit", size, 0);
    }
    plat_seek(f, HW(8) * 16, 0);
    need(plat_read(f, rt_guest + lin16(load, 0), (uint32_t)size), (int32_t)size);
    plat_close(f);
    uint16_t cs = (uint16_t)(load + HW(0x16)), ss = (uint16_t)(load + HW(0x0e)), sp = HW(0x10);
    if (HW(0x14) != LZ91_STUB_CODE) {
        rt_stop("COMANCHE.EXE: the stub's entry", HW(0x14), 0);
    }
#undef HW
    uint32_t stub = lin16(cs, 0), fnv = 2166136261u;
    for (uint32_t k = LZ91_STUB_CODE; k < LZ91_STUB_TABLE; ++k) {
        fnv = (fnv ^ rd8(stub + k)) * 16777619u;
    }
    if (fnv != LZ91_STUB_FNV) {
        rt_stop("COMANCHE.EXE: not the LZEXE 0.91 stub", fnv, LZ91_STUB_FNV);
    }
    /* the info block: IP CS SP SS, the packed paragraphs, inc, the stub's size */
    uint16_t i_ip = rd16(stub), i_cs = rd16(stub + 2), i_sp = rd16(stub + 4);
    uint16_t i_ss = rd16(stub + 6), cpar = rd16(stub + 8), inc = rd16(stub + 10);
    uint16_t dsize = rd16(stub + 12);
    if (cs != load + cpar) {
        rt_stop("COMANCHE.EXE: the stub is not above its data", cs, cpar);
    }
    /* push es; the copy of itself to cs + inc; push that segment and 2Bh; retf */
    uint16_t hi = (uint16_t)(cs + inc);
    sp = (uint16_t)(sp - 2);
    wr16(lin16(ss, sp), PSP_SEG);
    move_up(lin16(hi, 0), stub, dsize);
    wr16(lin16(ss, (uint16_t)(sp - 2)), hi);
#ifndef PLANT_LOAD_STACK
    wr16(lin16(ss, (uint16_t)(sp - 4)), 0x2b);
#endif
    /* the packed data up by inc paragraphs, then the unpack down from the load segment */
    move_up(lin16((uint16_t)(load + inc), 0), lin16(load, 0), (uint32_t)cpar << 4);
    unpack(lin16((uint16_t)(load + inc), 0), lin16(load, 0), x);
    /* the relocations (pop bx: the PSP; + 10h, the load segment) from the copy's table */
    uint32_t t = lin16(hi, LZ91_STUB_TABLE);
    uint16_t bx = load, dx = load, di = 0, cl = (uint16_t)(x->cx & 0xff);
    sp = (uint16_t)(sp + 2);
    for (;;) {
        uint16_t ax = rd8(t++);
        if (ax == 0) {
            ax = rd16(t);
            t += 2;
            if (ax == 0) {
                dx = (uint16_t)(dx + 0xfff);
                continue;
            }
            if (ax == 1) {
                break;
            }
        }
        di = (uint16_t)(di + ax);
        ax = (uint16_t)(di >> 4);
        di &= 0xf;
        cl = 4;
        dx = (uint16_t)(dx + ax);
        uint32_t a = lin16(dx, di);
#ifdef PLANT_LOAD_RELOC
        static int skipped;
        if (!skipped++) {
            continue;                                /* tests/host386_sabotage.py */
        }
#endif
        wr16(a, (uint16_t)(rd16(a) + bx));
    }
    wr16(lin16(hi, 2), (uint16_t)(i_cs + bx));       /* add [2],ax: the copy's CS */
    x->ax = (uint16_t)(bx - 0x10);
    x->bx = 0;
    x->cx = (uint16_t)((x->cx & 0xff00) | cl);
    x->dx = dx;
    x->si = (uint16_t)(i_ss + bx);
    x->di = i_sp;
    x->ss = x->si;
    x->sp = i_sp;
    x->ds = x->ax;
    x->cs = (uint16_t)(i_cs + bx);
    x->ip = i_ip;
}

static void set_seg(int s, uint16_t sel)
{
    ST16(G_ES - 2 * s) = sel;
    ST32(G_ESH - 4 * s) = (uint32_t)(rt_guest + ((uint32_t)sel << 4));
    ST8(G_ESZ - s) = 0;
}

void rt386_load(uint8_t *guest)
{
    rt_guest = guest;
    for (int32_t k = -(int32_t)STATE_SIZE; k < (int32_t)GUEST_BYTES; ++k) {
        guest[k] = 0;
    }
    for (uint32_t k = 0; k < sizeof vectors / sizeof vectors[0]; ++k) {
        wr16(vectors[k].vector * 4u, vectors[k].off);
        wr16(vectors[k].vector * 4u + 2, vectors[k].seg);
    }
    for (uint32_t k = 0; k < sizeof bda / sizeof bda[0]; ++k) {
        put_bytes(bda[k].at, bda[k].bytes, bda[k].n);
    }
    /* MEASURED: DOSBox-X's chain from its first MCB (dos386.c FIRST_MCB): its own block
     * and the shell's two, which the DOS memory services walk */
    mcb(0x0450, 'M', 0x0008, 0x02af, "\2\0\0\0\0\0\0\0");
    mcb(0x0700, 'M', PARENT_PSP, 0x009a, "COMMAND\0");
#ifndef PLANT_LOAD_MCB
    mcb(0x079b, 'M', PARENT_PSP, 0x002d, "COMMAND\0");
#endif
    mcb(ENV_SEG - 1, 'M', PSP_SEG, ENV_PARAS, "COMANCHE");
    put_bytes(lin16(ENV_SEG, 0), environment, sizeof environment);
    mcb(PSP_SEG - 1, 'Z', PSP_SEG, TOP_SEG - PSP_SEG, "COMANCHE");
    mcb(TOP_SEG, 'M', 0x0008, 0x2c00, "SC      ");  /* MEASURED: the link to upper memory */
    psp(PSP_SEG);
    struct stub_exit x;
    exec_root(&x);
    rt_r.eax = x.ax; rt_r.ebx = x.bx; rt_r.ecx = x.cx; rt_r.edx = x.dx;
    rt_r.esi = x.si; rt_r.edi = x.di; rt_r.ebp = x.bp; rt_r.esp = x.sp;
    set_seg(S_ES, x.ds);
    set_seg(S_CS, x.cs);
    set_seg(S_SS, x.ss);
    set_seg(S_DS, x.ds);
    set_seg(S_FS, 0);
    set_seg(S_GS, 0);
    /* FLAGS: the EXEC's, then the stub's last `sub ax,10h; xor bx,bx` (ZF, PF set; CF,
     * OF, SF, AF clear), its sti and cld */
    set_flags_word(EXEC_FLAGS | 0x44);
    ST32(G_EIP) = x.ip;
    ST32(G_CR0) = CR0_386;
    ST32(G_GDTB) = 0;
    ST16(G_GDTL) = 0xffff;
    ST32(G_IDTB) = 0;
    ST16(G_IDTL) = 0x3ff;
}
