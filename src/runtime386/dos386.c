/* DOS, BIOS and XMS services the game calls (P5), as the reference (DOSBox-X) presents
 * them: the registers each returns are the reference's service log's (tests/host386.py
 * compares every one). Written for this project after X-Wing's src/runtime/dos.c
 * (pinned in manifest/references.tsv); the game's files come from platform.h.
 *
 * Up to the attract flight the game calls INT 21h 09h, 25h, 35h, 3Dh, 3Eh, 3Fh, 48h and
 * 4Ah, INT 2Fh 4300h and 4310h, INT 10h 00h and INT 08h (docs/feasibility.md, "The host
 * references"), and the XMS driver by far call; aborting a mission creates and writes
 * the pilot roster, COMANCHE.NAM (3Ch, 40h; m18-abort); the exit to DOS sets INT 10h
 * mode 3, prints and ends with 4Ch (m19-exit). Anything else stops loudly. */
#include "rt386.h"
#include "platform.h"

#define PSP_SEG 0x0814              /* MEASURED: the reference's PSP */
#define MAX_FILES 20
#define XMS_ENTRY 0xc4000u          /* C3FF:0010, the reference's XMS entry (INT 2Fh 4310h) */
#define XMS_BASE 0x110000u          /* MEASURED: the locked block's linear address */
#define XMS_KB 3008u                /* MEASURED: the largest block (4 MiB machine) */
#define BIOS_INT08 0xffea5u         /* F000:FEA5, the BIOS's INT 08h entry (the IVT at entry) */
#define BIOS_INT1C 0xfcbe0u         /* F000:CBE0, the BIOS's INT 1Ch (an iret) */
#define BIOS_INT09 0xfe987u         /* F000:E987, the BIOS's INT 09h entry (keyboard386.c) */

static int32_t files[MAX_FILES];    /* guest handle -> platform handle + 1 */

static uint32_t ds_lin(uint16_t off) { return base_of(S_DS) + off; }

static void ok(void) { set_cf(0); }
static void fail(uint16_t err) { set16(&rt_r.eax, err); set_cf(1); }

/* -- memory control blocks (first fit, as DOSBox-X's dos_memory.cpp) ---------------- */
/* MEASURED: DOSBox-X's first MCB, the start of its chain to the PSP (0450h, the shell's
 * 0700h and 079Bh, the environment's 07C9h, the program's 0813h; load386.c) */
#define FIRST_MCB 0x0450

static uint8_t mcb_type(uint16_t m) { return rd8((uint32_t)m << 4); }
static uint16_t mcb_psp(uint16_t m) { return rd16(((uint32_t)m << 4) + 1); }
static uint16_t mcb_size(uint16_t m) { return rd16(((uint32_t)m << 4) + 3); }
static void mcb_set(uint16_t m, uint8_t type, uint16_t psp, uint16_t size)
{
    wr8((uint32_t)m << 4, type);
    wr16(((uint32_t)m << 4) + 1, psp);
    wr16(((uint32_t)m << 4) + 3, size);
}

static void compress(void)
{
    uint16_t m = FIRST_MCB;
    while (mcb_type(m) != 'Z') {
        uint16_t n = (uint16_t)(m + mcb_size(m) + 1);
        if (mcb_type(n) != 'M' && mcb_type(n) != 'Z') {
            rt_stop("a broken MCB chain", n, mcb_type(n));
        }
        if (mcb_psp(m) == 0 && mcb_psp(n) == 0) {
            mcb_set(m, mcb_type(n), 0, (uint16_t)(mcb_size(m) + mcb_size(n) + 1));
        } else {
            m = n;
        }
    }
}

static int dos_alloc(uint16_t *seg, uint16_t *blocks)
{
    compress();
    uint16_t big = 0, m = FIRST_MCB;
    for (;;) {
        uint16_t size = mcb_size(m);
        if (mcb_psp(m) == 0) {
            if (size < *blocks) {
                if (size > big) {
                    big = size;
                }
            } else if (size == *blocks) {
                mcb_set(m, mcb_type(m), PSP_SEG, size);
                *seg = (uint16_t)(m + 1);
                return 1;
            } else {
                uint16_t n = (uint16_t)(m + *blocks + 1);
                mcb_set(n, mcb_type(m), 0, (uint16_t)(size - *blocks - 1));
                mcb_set(m, 'M', PSP_SEG, *blocks);
                *seg = (uint16_t)(m + 1);
                return 1;
            }
        }
        if (mcb_type(m) == 'Z') {
            break;
        }
        m = (uint16_t)(m + size + 1);
    }
    *blocks = big;
    return 0;
}

static int dos_resize(uint16_t seg, uint16_t *blocks)
{
    uint16_t m = (uint16_t)(seg - 1);
    if (mcb_type(m) != 'M' && mcb_type(m) != 'Z') {
        return -7;
    }
    compress();
    uint16_t total = mcb_size(m);
    if (*blocks == total) {
        return 1;
    }
    if (*blocks < total) {
        uint16_t n = (uint16_t)(m + *blocks + 1);
        mcb_set(n, mcb_type(m), 0, (uint16_t)(total - *blocks - 1));
        mcb_set(m, 'M', mcb_psp(m), *blocks);
        compress();
        return 1;
    }
    rt_stop("a memory block grown (INT 21h 4Ah)", seg, *blocks);
}

/* -- files --------------------------------------------------------------------------- */
static int path_of(uint32_t lin, char *out, uint32_t room)
{
    uint32_t n = 0;
    uint8_t c = rd8(lin);
    if (c && rd8(lin + 1) == ':') {
        lin += 2;
    }
    for (;; ++lin) {
        c = rd8(lin);
        if (!c) {
            break;
        }
        if (c == ' ' || c == '"') {
            continue;                   /* DOSBox-X DOS_MakeName (no LFN): dropped anywhere */
        }
        if (c == '\\') {
            c = '/';
        } else if (c >= 'a' && c <= 'z') {
            c = (uint8_t)(c - 32);
        }
        if (n == 0 && c == '/') {
            continue;
        }
        if (n + 1 >= room) {
            return -1;
        }
        out[n++] = (char)c;
    }
    out[n] = 0;
    /* the game's directory is the platform's root */
    static const char prefix[] = "COMANCHE/";
    uint32_t k = 0;
    while (prefix[k] && out[k] == prefix[k]) {
        ++k;
    }
    if (!prefix[k]) {
        uint32_t j = 0;
        while ((out[j] = out[j + k]) != 0) {
            ++j;
        }
    }
    return 0;
}

static int is_device(const char *p)
{
    static const char *const names[] = {"EMMXXXX0", "CON", "NUL", "PRN", "AUX", 0};
    for (int k = 0; names[k]; ++k) {
        const char *a = names[k], *b = p;
        while (*a && *a == *b) {
            ++a;
            ++b;
        }
        if (!*a && (!*b || *b == '.')) {
            return k;
        }
    }
    return -1;
}

static int free_handle(void);
static int install(int h, int32_t f, uint16_t err);

static int dos_open(void)
{
    char path[80];
    if (path_of(ds_lin(DX), path, sizeof path) < 0) {
        fail(3);
        return 0;
    }
    int dev = is_device(path);
    if (dev == 0) {                    /* EMMXXXX0: no EMS on the reference */
        fail(2);
        return 0;
    }
    if (dev > 0) {
        rt_stop("a DOS device opened", (uint32_t)dev, AX);
    }
    int h = free_handle();
    return h < 0 ? 0 : install(h, plat_open(path, AL & 3), 2);
}

/* The lowest free JFT entry, or -1 with DOS error 4 (too many open files). */
static int free_handle(void)
{
    uint32_t jft = ((uint32_t)PSP_SEG << 4) + 0x18;
    int h;
    for (h = 0; h < MAX_FILES && rd8(jft + (uint32_t)h) != 0xff; ++h) {
    }
    if (h == MAX_FILES) {
        fail(4);
        return -1;
    }
    return h;
}

/* JFT entry h for platform file f (< 0: the platform call failed, DOS error err); AX
 * the handle. */
static int install(int h, int32_t f, uint16_t err)
{
    if (f < 0) {
        fail(err);
        return 0;
    }
    uint32_t jft = ((uint32_t)PSP_SEG << 4) + 0x18;
    files[h] = f + 1;
    wr8(jft + (uint32_t)h, (uint8_t)h);
    set16(&rt_r.eax, (uint16_t)h);
    ok();
    return 0;
}

/* AH=3Ch: a new file, an existing one truncated, with CX the attributes: the game passes
 * 0 (a plain file); any other stops. After X-Wing's create_file. */
static int dos_create(void)
{
    char path[80];
    if (path_of(ds_lin(DX), path, sizeof path) < 0) {
        fail(3);
        return 0;
    }
    if (is_device(path) >= 0) {
        rt_stop("a DOS device created", (uint32_t)is_device(path), AX);
    }
    if (CX != 0) {
        rt_stop("a file created with attributes", CX, AX);
    }
    int h = free_handle();
    return h < 0 ? 0 : install(h, plat_create(path), 5);
}

static int32_t file_of(uint16_t h)
{
    return h < MAX_FILES && files[h] ? files[h] - 1 : -1;
}

/* The handles the game inherits (the JFT at entry: 0-2 on SFT entry 1, the console; 3 on
 * 0, 4 on 2) and the SFT entries' reference counts. The game closes handle 2 once (an
 * open's error code taken as a handle); the reference closes it and returns the count
 * before, 6 (MEASURED: the host references up to m04). The other counts are not
 * measured: closing those stops. */
static uint8_t sft_refs[3] = {0, 6, 0};

static int close_inherited(uint16_t h)
{
    uint32_t jft = ((uint32_t)PSP_SEG << 4) + 0x18;
    uint8_t sft = h < MAX_FILES ? rd8(jft + h) : 0xff;
    if (sft == 0xff) {
        fail(6);
        return 0;
    }
    if (sft >= 3 || !sft_refs[sft]) {
        rt_stop("an inherited handle closed whose reference count is not measured", h, sft);
    }
#ifdef PLANT_CLOSE_COUNT
    set_lo8(&rt_r.eax, 1);              /* tests/host386_sabotage.py */
    sft_refs[sft]--;
#else
    set_lo8(&rt_r.eax, sft_refs[sft]--);
#endif
    wr8(jft + h, 0xff);
    ok();
    return 0;
}

static int dos_close(void)
{
    int32_t f = file_of(BX);
    if (f < 0) {
        return close_inherited(BX);
    }
    plat_close(f);
    files[BX] = 0;
    wr8(((uint32_t)PSP_SEG << 4) + 0x18 + BX, 0xff);
    /* AL: the file's reference count before the close (DOSBox-X src/dos/dos.cpp, DOS_CloseFile).
     * The game duplicates no handle (no 45h or 46h), so it is 1. */
    set_lo8(&rt_r.eax, 1);
    ok();
    return 0;
}

/* AH=40h to a file the game opened or created: CX bytes from DS:DX (CX=0 truncates at
 * the position); AX the bytes written. A write to an inherited handle (the console or
 * another device) stops. After X-Wing's write_file. */
static int dos_write(void)
{
    int32_t f = file_of(BX);
    if (f < 0) {
        rt_stop("a write to a handle the game did not open", BX, AX);
    }
    uint32_t lin = ds_lin(DX);
    if (lin + CX > GUEST_BYTES) {
        rt_stop("a write past guest memory", lin, CX);
    }
#ifdef PLANT_WRITE_SHORT
    /* tests/host386_sabotage.py: the last byte lost, CX still reported (the file check's) */
    int32_t n = plat_write(f, rt_guest + lin, CX ? CX - 1u : 0);
    n = n < 0 ? n : CX;
#else
    int32_t n = plat_write(f, rt_guest + lin, CX);
#endif
    if (n < 0) {
        fail(5);
        return 0;
    }
    set16(&rt_r.eax, (uint16_t)n);
    ok();
    return 0;
}

static int dos_read(void)
{
    int32_t f = file_of(BX);
    if (f < 0) {
        fail(6);
        return 0;
    }
    uint32_t lin = ds_lin(DX);
    int32_t n = plat_read(f, rt_guest + lin, CX);
    if (n < 0) {
        fail(5);
        return 0;
    }
    set16(&rt_r.eax, (uint16_t)n);
    ok();
    return 0;
}

/* -- INT 21h ------------------------------------------------------------------------- */
/* The BIOS teletype's cursor (DOS's console output goes through it): the BDA's
 * position for the active page. The text itself lands in B8000h, which the host compare
 * leaves out with the rest of the VGA window. */
static void teletype(uint8_t c)
{
    uint32_t at = 0x450 + 2u * rd8(0x462);
    uint8_t col = rd8(at), row = rd8(at + 1), cols = rd8(0x44a), last = rd8(0x484);
    switch (c) {
    case 7: return;
    case 8: if (col) --col; break;
    case 10: ++row; break;
    case 13: col = 0; break;
    default:
        if (c == 9 || c == 27) {
            rt_stop("a console tab or escape (the teletype model has neither)", c, 0);
        }
        if (++col >= cols) {
            col = 0;
            ++row;
        }
        break;
    }
    if (row > last) {
        row = last;                     /* the scroll moves the text, not the cursor */
    }
    wr8(at, col);
    wr8(at + 1, row);
}

/* DOSBox-X's INT 21h entry (src/dos/dos.cpp): the caller's registers saved below its
 * frame and the PSP's stack pointer at them, for every function below 6Ch but 50h, 51h,
 * 62h and 64h. */
static void save_registers(void)
{
#ifdef PLANT_INT21_SAVE
    return;                             /* tests/host386_sabotage.py */
#endif
    if (AH >= 0x6c || AH == 0x50 || AH == 0x51 || AH == 0x62 || AH == 0x64) {
        return;
    }
    uint32_t psp = (uint32_t)PSP_SEG << 4;
    wr16(psp + 0x2e, (uint16_t)(rt_r.esp - 24));
    wr16(psp + 0x30, sel_of(S_SS));
    const uint16_t v[9] = {AX, BX, CX, DX, SI, DI, BP, sel_of(S_DS), sel_of(S_ES)};
    for (int k = 0; k < 9; ++k) {
        wr16(stack_lin(-24 + 2 * k), v[k]);
    }
}

int dos_int21(void)
{
    save_registers();
    switch (AH) {
    case 0x09: {                       /* print to '$' */
        uint32_t a = ds_lin(DX), n = 0;
        while (rd8(a + n) != '$' && n < 4096) {
            teletype(rd8(a + n));
            ++n;
        }
        if (n) {
            /* DOSBox-X's console calls the BIOS's INT 10h for each character from its
             * stub at F000:DA62, on the caller's stack: the last call's frame stays over
             * the saved registers, IP, CS and the FLAGS (the caller's: MEASURED in
             * m19-exit, 3202h at 9A40h + 0BF0h) */
#ifndef PLANT_PRINT_FRAME
            wr16(stack_lin(-12), 0xda62);
            wr16(stack_lin(-10), 0xf000);
            wr16(stack_lin(-8), flags_word());
#endif
        }
        plat_console(rt_guest + a, n);
        set_lo8(&rt_r.eax, '$');
        return 0;
    }
    case 0x25:                         /* set vector AL to DS:DX */
        wr16((uint32_t)AL * 4, DX);
        wr16((uint32_t)AL * 4 + 2, sel_of(S_DS));
        return 0;
    case 0x35: {                       /* get vector AL into ES:BX */
        uint32_t v = rd32((uint32_t)AL * 4);
        set16(&rt_r.ebx, (uint16_t)v);
        seg_load(S_ES, (uint16_t)(v >> 16));
        return 0;
    }
    case 0x3c: return dos_create();
    case 0x4c:                         /* terminate: the game's own exit, its code */
#ifdef PLANT_EXIT_CODE
        plat_exit(2);                   /* tests/host386_sabotage.py: the exit taken for a stop */
#endif
        plat_exit(RT_GUEST_EXIT | AL);
    case 0x3d: return dos_open();
    case 0x3e: return dos_close();
    case 0x3f: return dos_read();
    case 0x40: return dos_write();
    case 0x48: {
        uint16_t seg = 0, blocks = BX;
        if (dos_alloc(&seg, &blocks)) {
            set16(&rt_r.eax, seg);
            ok();
        } else {
            set16(&rt_r.ebx, blocks);
            fail(8);
        }
        return 0;
    }
    case 0x4a: {
        uint16_t blocks = BX;
        int r = dos_resize(sel_of(S_ES), &blocks);
        if (r > 0) {
            set16(&rt_r.eax, sel_of(S_ES));
            ok();
        } else {
            fail((uint16_t)-r);
        }
        return 0;
    }
    default:
        return -1;
    }
}

/* -- INT 2Fh: the XMS driver's presence and entry ------------------------------------ */
int bios_int2f(void)
{
    switch (AX) {
    case 0x4300:
        set_lo8(&rt_r.eax, 0x80);
        return 0;
    case 0x4310:
        seg_load(S_ES, (uint16_t)((XMS_ENTRY - 0x10) >> 4));
        set16(&rt_r.ebx, 0x0010);
        return 0;
    default:
        return -1;
    }
}

/* -- the XMS driver (a far call to its entry) ---------------------------------------- */
/* Results as DOSBox-X's src/ints/xms.cpp gives them (DERIVED): AX 1 and BL 0 on success,
 * AX 0 and BL the error otherwise. The exit to DOS unlocks and frees the block and
 * disables A20 locally (m19-exit, (root, 0CC0h)); the guest RAM stays flat, as nothing
 * after that reaches above 1 MB before the exit. */
static uint8_t xms_allocated, xms_locked, xms_local;

static void xms_result(uint8_t err)
{
    set16(&rt_r.eax, err ? 0 : 1);
    set_lo8(&rt_r.ebx, err);
}

int xms_call(void)
{
    switch (AH) {
    case 0x03:                          /* global enable A20: the guest RAM is flat */
        xms_result(0);
        return 0;
    case 0x05:                          /* local enable A20 */
        ++xms_local;
        xms_result(0);
        return 0;
    case 0x06:                          /* local disable A20 */
#ifdef PLANT_XMS_A20
        xms_local = 0;                  /* tests/host386_sabotage.py: the local enable lost */
#endif
        if (!xms_local) {
            xms_result(0x82);
            return 0;
        }
        --xms_local;
        xms_result(0);
        return 0;
    case 0x0a:                          /* free handle DX */
        if (!xms_allocated || DX != 1 || xms_locked) {
            xms_result(!xms_allocated || DX != 1 ? 0xa2 : 0xab);
            return 0;
        }
        xms_allocated = 0;
        xms_result(0);
        return 0;
    case 0x0d:                          /* unlock handle DX */
        if (!xms_allocated || DX != 1 || !xms_locked) {
            xms_result(!xms_allocated || DX != 1 ? 0xa2 : 0xaa);
            return 0;
        }
        --xms_locked;
        xms_result(0);
        return 0;
    case 0x08:                          /* query free extended memory */
        set16(&rt_r.eax, xms_allocated ? 0 : XMS_KB);
        set16(&rt_r.edx, xms_allocated ? 0 : XMS_KB);
        set_lo8(&rt_r.ebx, 0);
        return 0;
    case 0x09:                          /* allocate DX KB */
        if (xms_allocated || DX > XMS_KB) {
            set16(&rt_r.eax, 0);
            set_lo8(&rt_r.ebx, 0xa0);
            return 0;
        }
        xms_allocated = 1;
        set16(&rt_r.eax, 1);
        set16(&rt_r.edx, 1);
        return 0;
    case 0x0c:                          /* lock handle DX: DX:BX = its linear address */
        if (!xms_allocated || DX != 1) {
            set16(&rt_r.eax, 0);
            set_lo8(&rt_r.ebx, 0xa2);
            return 0;
        }
        ++xms_locked;
        set16(&rt_r.eax, 1);
        set16(&rt_r.edx, (uint16_t)(XMS_BASE >> 16));
        set16(&rt_r.ebx, (uint16_t)XMS_BASE);
        return 0;
    default:
        return -1;
    }
}

/* -- INT 10h ------------------------------------------------------------------------- */
int bios_int10(void)
{
    switch (AH) {
    case 0x00:
        /* the BIOS data of each mode as the reference leaves it: the page size, the eight
         * cursor positions cleared, the rows and INT 43h at the mode's font in the VGA
         * BIOS. Mode 12h: 30 rows of 8x16 at C000:1916 (MEASURED: the m02-logo host
         * reference). Mode 3, the exit to DOS: 25 rows, C000:01E9 (MEASURED: m19-exit's
         * RAM against the call's) */
        if ((AL & 0x7f) != 0x12 && (AL & 0x7f) != 0x03) {
            rt_stop("a video mode other than 12h and 3 set (its BIOS data is not measured)", AL, 0);
        }
        {
            const int text = (AL & 0x7f) == 0x03;
            vga_reset(text ? 0x03 : 0x12);
            wr8(0x449, text ? 0x03 : 0x12);
            wr16(0x44c, text ? 0x1000 : 0xa000);
            for (uint32_t a = 0x450; a < 0x460; ++a) {
                wr8(a, 0);
            }
#ifdef PLANT_TEXT_ROWS
            wr8(0x484, 29);             /* tests/host386_sabotage.py: mode 3 keeps 12h's rows */
#else
            wr8(0x484, text ? 24 : 29);
#endif
            wr16(0x43 * 4, text ? 0x01e9 : 0x1916);
            wr16(0x43 * 4 + 2, 0xc000);
        }
        return 0;
    default:
        return -1;
    }
}

/* -- the BIOS timer handler (INT 08h): the tick count, INT 1Ch, the EOI -------------- */
void bios_int08(void)
{
    uint32_t t = rd32(0x46c) + 1;
    if (t >= 0x1800b0u) {
        t = 0;
        wr8(0x470, 1);
    }
    wr32(0x46c, t);
    uint8_t motor = rd8(0x440);
    if (motor) {
        wr8(0x440, (uint8_t)(motor - 1));
        if (motor == 1) {
            wr8(0x43f, rd8(0x43f) & 0xf0);
        }
    }
    uint32_t v = rd32(0x1c * 4);
    if ((v >> 16 << 4) + (v & 0xffff) != BIOS_INT1C) {
        rt_stop("INT 1Ch hooked (the BIOS timer would call it)", v, 0);
    }
    port_out(0x20, 8, 0x20);            /* the BIOS's EOI (only the live PIC keeps it) */
}

/* A transfer into the BIOS area: the XMS entry (a far call: its retf) or a BIOS
 * interrupt handler reached by the game's chaining (its iret). */
int bios_call(uint32_t lin)
{
    if (lin == XMS_ENTRY) {
        int r = xms_call();
        if (r < 0) {
            rt_stop("an XMS function the runtime does not provide", AX, 0);
        }
        bios_retf();
        return 0;
    }
    if (lin == BIOS_INT08) {
        bios_int08();
        bios_iret();
        return 0;
    }
    if (lin == BIOS_INT09) {
        bios_int09();
        bios_iret();
        return 0;
    }
    return -1;
}
