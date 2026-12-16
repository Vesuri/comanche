/* Comanche's machine (P5): segments, the FLAGS image, interrupt delivery through the
 * real-mode IVT and the protected-mode IDT, the dispatcher over the program's leaders,
 * the poll points and the loud stops. Written for this project after X-Wing's
 * src/runtime/machine.c (pinned in manifest/references.tsv). */
#include "rt386.h"
#include "platform.h"

struct rt_regs rt_r;
uint8_t *rt_guest;
extern uint32_t rt_return_eip;
extern char rt_return_stub[];
extern const uint32_t __leaders[], __leaders_end[], __polls[];
extern const uint16_t __leader_live[];
extern const uint16_t __poll_dead[];

#ifndef RT_LIVE
/* The FLAGS images holding stale status bits (translator/prog386.py: a poll point keeps
 * only its own live flags, X-Wing's rule): each delivered frame's image, its linear
 * address and the poll point's dead bits, and the push of the instruction a handler
 * starts with when it is an int (it pushes the same flags: (root, 3098h)'s int 40h,
 * docs/open-work.md). The comparisons mask those bits there (tests/host386.py
 * compare_snapshot, tests/amiga_replay386.py). The latest per address; sync builds. */
#define FLAG_MASKS 64
uint32_t __attribute__((used)) rt_flag_masks[FLAG_MASKS][2];
static uint32_t flag_mask_next, frame_flags, handler_eip, entry_eip = 0xFFFFFFFFu;
static uint16_t entry_cs, entry_dead;

static void flag_mask(uint32_t lin, uint16_t dead)
{
#ifdef PLANT_NO_FLAG_MASK
    dead = 0;                           /* tests/host386_sabotage.py */
#endif
    uint32_t k;
    for (k = 0; k < FLAG_MASKS && rt_flag_masks[k][1] && rt_flag_masks[k][0] != lin; ++k) {
    }
    if (k == FLAG_MASKS) {
        k = flag_mask_next++ % FLAG_MASKS;
    }
    rt_flag_masks[k][0] = lin;
    rt_flag_masks[k][1] = dead;
}
#define FRAME_FLAGS(k) (frame_flags = stack_lin(k))
#define HANDLER(eip) (handler_eip = (eip))
#else
#define FRAME_FLAGS(k) ((void)0)
#define HANDLER(eip) ((void)0)
#endif
void rt_enter(void *code, uint8_t *guest) __attribute__((noreturn));

#define MAX_POLLS 1024
static uint32_t poll_hits[MAX_POLLS];
static uint32_t ivt0[256];             /* the IVT at the start: the BIOS and DOS entries */
uint32_t rt_services;

/* -- the FLAGS image (translator/support386.py __flags_word, __set_flags_word) ------- */
uint16_t flags_word(void)
{
    uint8_t c = ST8(G_FL + 1), p = ST8(G_PF);
    uint16_t f = 2;
    p ^= p >> 4; p ^= p >> 2; p ^= p >> 1;
    if (!(p & 1)) f |= 4;
    if (c & 1) f |= 1;
    if (c & 2) f |= 0x800;
    if (c & 4) f |= 0x40;
    if (c & 8) f |= 0x80;
    f |= ST8(G_AF) & 0x10;
    if (ST8(G_TF)) f |= 0x100;
    if (ST8(G_IF)) f |= 0x200;
    if (ST8(G_DF)) f |= 0x400;
    return f | ST16(G_FX);
}

void set_flags_word(uint16_t f)
{
    if (f & 0x400) {                  /* translator/prog386.py: the DF-0 contract */
        rt_stop("a FLAGS image with DF set (the program's DF-0 contract)", f, 0);
    }
    ST16(G_FL) = (f & 1) | (f >> 10 & 2) | (f >> 4 & 4) | (f >> 4 & 8);
    ST8(G_PF) = !(f & 4);
    ST8(G_AF) = f & 0x10;
    ST8(G_TF) = (f >> 8) & 1;
    uint8_t was = ST8(G_IF);
    ST8(G_IF) = (f >> 9) & 1;
#ifdef PLANT_REARM_SET
    was = 0;                            /* tests/host386_live_sabotage.py: IF set re-arms */
#endif
#ifndef PLANT_NO_REARM
    if ((f & 0x200) && !was) {
        ST8(G_IRQ) = 1;                 /* IF set from clear: a held request may be due */
    }                                   /* (rt_poll_c); tests/host386_live_sabotage.py: never.
                                         * IF already set held nothing: a popf in a loop
                                         * re-arming made every poll point ask (16p) */
#else
    (void)was;
#endif
    ST8(G_DF) = (f >> 10) & 1;
    ST16(G_FX) = f & 0x7000;
}

void set_cf(int on) { ST8(G_FL + 1) = on ? (ST8(G_FL + 1) | 1) : (ST8(G_FL + 1) & ~1); }
void set_zf(int on) { ST8(G_FL + 1) = on ? (ST8(G_FL + 1) | 4) : (ST8(G_FL + 1) & ~4); }

/* -- segments (support386 __sload, the 386 at CPL 0) --------------------------------- */
int seg_load(int s, uint16_t sel)
{
    uint32_t base;
    uint8_t big = ST8(G_ESZ - s);
    if (!pmode()) {
        base = (uint32_t)sel << 4;
    } else {
        if ((sel & ~3) == 0 && s != S_CS && s != S_SS) {
            return -1;                  /* a null data selector: the port stops (P4) */
        }
        if ((sel & 7) || (uint32_t)(sel | 7) > ST16(G_GDTL)) {
            return -1;
        }
        uint32_t d = ST32(G_GDTB) + sel;
        uint8_t acc = rd8(d + 5);
        if (!(acc & 0x80) || !(acc & 0x10)) {
            return -1;
        }
        if (s == S_CS && (!(acc & 8) || (acc & 0x60))) {
            return -1;
        }
        if (s == S_SS && ((acc & 0x0a) != 2 || (acc & 0x60))) {
            return -1;
        }
        if (s != S_CS && s != S_SS && (acc & 8) && !(acc & 2)) {
            return -1;
        }
        /* the accessed bit stays: DOSBox-X never sets it (support386 __sload) */
        base = rd16(d + 2) | (uint32_t)rd8(d + 4) << 16 | (uint32_t)rd8(d + 7) << 24;
        big = (rd8(d + 6) >> 6) & 1;
    }
    ST16(G_ES - 2 * s) = sel;
    ST32(G_ESH - 4 * s) = (uint32_t)rt_guest + base;
    ST8(G_ESZ - s) = big;
    return 0;
}

/* -- the guest stack (SS:ESP, or SP on a 16-bit stack) ------------------------------- */
static uint32_t sp_lin(void)
{
    return base_of(S_SS) + (big_of(S_SS) ? rt_r.esp : (rt_r.esp & 0xFFFF));
}
/* The linear address of SS:SP + k (the 16-bit stack wraps). */
uint32_t stack_lin(int32_t k)
{
    if (big_of(S_SS)) {
        return base_of(S_SS) + rt_r.esp + (uint32_t)k;
    }
    return base_of(S_SS) + ((rt_r.esp + (uint32_t)k) & 0xFFFF);
}

static void sp_add(int32_t k)
{
    if (big_of(S_SS)) {
        rt_r.esp += (uint32_t)k;
    } else {
        set16(&rt_r.esp, (uint16_t)(rt_r.esp + (uint32_t)k));
    }
}
void push16(uint16_t v) { sp_add(-2); wr16(sp_lin(), v); }
void push32(uint32_t v) { sp_add(-4); wr32(sp_lin(), v); }
uint16_t pop16(void) { uint16_t v = rd16(sp_lin()); sp_add(2); return v; }
uint32_t pop32(void) { uint32_t v = rd32(sp_lin()); sp_add(4); return v; }

/* -- the program's leaders ----------------------------------------------------------- */
static int mode_bit(void)
{
    return !pmode() ? 1 : big_of(S_CS) ? 4 : 2;
}

/* The index of the leader at image offset off, or -1. */
static int32_t leader_index(uint32_t off)
{
    const uint32_t *lo = __leaders;     /* pairs, the last (-1, 0) not counted */
    uint32_t n = (uint32_t)((uintptr_t)__leaders_end - (uintptr_t)__leaders) / 8 - 1;
    uint32_t a = 0, b = n;
    while (a < b) {
        uint32_t m = (a + b) / 2;
        uint32_t o = lo[2 * m] & 0xFFFFFF;
        if (o < off) {
            a = m + 1;
        } else {
            b = m;
        }
    }
    return a < n && (lo[2 * a] & 0xFFFFFF) == off ? (int32_t)a : -1;
}

static void *leader(uint32_t off, int bit)
{
    const uint32_t *lo = __leaders;
    int32_t a = leader_index(off);
    if (a >= 0) {
        if (!((lo[2 * a] >> 24) & bit)) {
            rt_stop("a transfer into code of another mode", off, (uint32_t)bit);
        }
#ifndef PLANT_NARROW_ENTRY
        if ((lo[2 * a] >> 24) & 8) {    /* tests/host386_sabotage.py: not checked */
            /* translator/prog386.py narrow_rets: its rets keep only their callers' flags */
            rt_stop("a dynamic transfer into code whose rets keep only their callers' flags", off, 0);
        }
#endif
        return (void *)lo[2 * a + 1];
    }
    return 0;
}

static int in_image(uint32_t lin)
{
    return lin >= LOAD_LIN && lin < LOAD_LIN + IMAGE_BYTES;
}

/* The code of CS:eip, or 0 outside the image. A start in the image that is no leader is
 * unknown control flow. */
static void *code_at(uint32_t eip)
{
    uint32_t lin = base_of(S_CS) + eip;
    if (!in_image(lin)) {
        return 0;
    }
    void *c = leader(lin - LOAD_LIN, mode_bit());
    if (!c) {
        rt_stop("a transfer to an image offset that is no leader", lin - LOAD_LIN, eip);
    }
    return c;
}

/* rt_ret_mismatch's unwinding from a narrowed ret (translator/prog386.py narrow_rets,
 * step 16f) to the enclosing call returning at CS:eip: the status flags live there
 * (__leader_live) must be among those the ret kept. */
void rt_unwind_check_c(uint32_t eip, uint32_t kept)
{
    uint32_t lin = base_of(S_CS) + eip;
    int32_t k = in_image(lin) ? leader_index(lin - LOAD_LIN) : -1;
    if (k < 0) {
        rt_stop("an unwound return to no leader", lin, eip);
    }
    if (__leader_live[k] & ~kept & 0x8d5) {
        rt_stop("an unwound return past a narrowed ret needs a flag it did not keep", eip, kept);
    }
}

/* -- interrupts ---------------------------------------------------------------------- */
static uint16_t ret_ip_of(uint32_t eip) { return (uint16_t)eip; }

/* Push the frame and load the handler's CS: the handler's code, or 0 when it lies
 * outside the image (the BIOS's: served by bios_call, its iret done). */
static void *deliver(int vector, uint32_t ret_eip)
{
    uint16_t f = flags_word();
    if (!pmode()) {
        uint32_t v = rd32((uint32_t)vector * 4);
        push16(f);
        push16(sel_of(S_CS));
        push16(ret_ip_of(ret_eip));
        FRAME_FLAGS(4);
        HANDLER(v & 0xFFFF);
        ST8(G_IF) = 0;
        ST8(G_TF) = 0;
        seg_load(S_CS, (uint16_t)(v >> 16));
        void *c = code_at(v & 0xFFFF);
        if (c) {
            return c;
        }
        if (bios_call(base_of(S_CS) + (v & 0xFFFF)) < 0) {
            rt_stop("an interrupt into the BIOS area with no service", (uint32_t)vector, v);
        }
        return 0;
    }
    if ((uint32_t)vector * 8 + 7 > ST16(G_IDTL)) {
        rt_stop("an interrupt past the IDT limit", (uint32_t)vector, ST16(G_IDTL));
    }
    uint32_t g = ST32(G_IDTB) + (uint32_t)vector * 8;
    uint32_t off = rd16(g) | (uint32_t)rd16(g + 6) << 16;
    uint16_t sel = rd16(g + 2);
    uint8_t type = rd8(g + 5);
    if ((type & 0x96) != 0x86 || (type & 0x60)) {
        rt_stop("an IDT gate that is no present DPL 0 interrupt or trap gate", (uint32_t)vector, type);
    }
    if (type & 8) {
        push32(f);
        push32(sel_of(S_CS));
        push32(ret_eip);
        FRAME_FLAGS(8);
    } else {
        push16(f);
        push16(sel_of(S_CS));
        push16((uint16_t)ret_eip);
        FRAME_FLAGS(4);
        off &= 0xFFFF;
    }
    HANDLER(off);
    if (!(type & 1)) {
        ST8(G_IF) = 0;
    }
    ST8(G_TF) = 0;
    ST16(G_FX) &= ~0x4000;            /* NT */
    if (seg_load(S_CS, sel) < 0) {
        rt_stop("an IDT gate with an unusable selector", (uint32_t)vector, sel);
    }
    void *c = code_at(off);
    if (!c) {
        rt_stop("a protected-mode handler outside the image", (uint32_t)vector, off);
    }
    return c;
}

/* The iret of a handler served in the BIOS area: pop IP, CS, FLAGS (real mode). */
void bios_iret(void)
{
    uint16_t ip = pop16();
    uint16_t cs = pop16();
    uint16_t f = pop16();
    set_flags_word(f);
    seg_load(S_CS, cs);
    rt_return_eip = ip;
}

/* A far return from the BIOS area (XMS): pop IP, CS. */
void bios_retf(void)
{
    uint16_t ip = pop16();
    uint16_t cs = pop16();
    seg_load(S_CS, cs);
    rt_return_eip = ip;
}

static uint8_t svc_kind[64];
static uint16_t svc_dead[64];           /* each open service's dead status flags (16f) */
static uint16_t int_dead;               /* the current int's */
static int svc_depth;

void *rt_int_c(uint32_t d, uint32_t next)
{
    uint32_t vector = d & 0xff;
    /* d's upper word: the status flags dead after the int (translator/prog386.py, step 16f),
     * stale in the FLAGS image its frame holds and in its service records (svc_dead) */
    uint16_t dead = (uint16_t)(d >> 16);
#ifdef PLANT_INT_DEAD
    dead = 0;                           /* tests/host386_sabotage.py */
#endif
    int_dead = dead;
#ifndef RT_LIVE
#define INT_DEAD(lin) do { if (dead) flag_mask((lin), dead); } while (0)
#else
#define INT_DEAD(lin) ((void)0)
#endif
    if (svc_depth >= 64) {
        rt_stop("interrupts nested too deep", vector, next);
    }
#ifndef RT_LIVE
    /* int imm8 (2 bytes) as the delivered handler's first instruction */
    int first = next - 2 == entry_eip && sel_of(S_CS) == entry_cs;
    entry_eip = 0xFFFFFFFFu;
#define FIRST_INT() do { if (first && (entry_dead | dead)) flag_mask(frame_flags, entry_dead | dead); \
                         else INT_DEAD(frame_flags); } while (0)
#else
#define FIRST_INT() ((void)0)
#endif
    if (pmode()) {
        svc_kind[svc_depth++] = 0;
        void *c = deliver((int)vector, next);
        FIRST_INT();
        return c;
    }
    /* real mode: a service (the reference logs it) */
    rt_service(0, (int)vector);
    uint32_t v = rd32(vector * 4);
    uint32_t target = (v >> 16 << 4) + (v & 0xFFFF);
    if (in_image(target)) {
        svc_dead[svc_depth] = dead;
        svc_kind[svc_depth++] = (uint8_t)(0x80 | vector);
        void *c = deliver((int)vector, next);
        FIRST_INT();
        return c;
    }
    if (v != ivt0[vector]) {
        rt_stop("a real-mode vector moved outside the image", vector, v);
    }
    int r;
    switch (vector) {
    case 0x21: r = dos_int21(); break;
    case 0x2f: r = bios_int2f(); break;
    case 0x10: r = bios_int10(); break;
    case 0x08: bios_int08(); r = 0; break;
    case 0x09: bios_int09(); r = 0; break;  /* (root, 0E00h): INT 41h reflects IRQ1 */
    default: r = -1; break;
    }
    if (r < 0) {
        rt_stop("a real-mode service the runtime does not provide", vector, AX);
    }
    /* the INT's frame below SS:SP as the reference leaves it: its handler's iret popped
     * IP, CS and the FLAGS image the service updated (DOSBox-X's CALLBACK_SCF) */
    wr16(stack_lin(-6), (uint16_t)next);
    wr16(stack_lin(-4), sel_of(S_CS));
    wr16(stack_lin(-2), flags_word());
    INT_DEAD(stack_lin(-2));
    rt_service(1, (int)vector);
    return 0;
}

void rt_int_done_c(uint32_t eip)
{
    (void)eip;
    if (svc_depth <= 0) {
        rt_stop("a handler returned with no interrupt open", eip, 0);
    }
    uint8_t k = svc_kind[--svc_depth];
    if (k & 0x80) {
        int_dead = svc_dead[svc_depth];
        rt_service(1, k & 0x7F);
    }
}

/* The poll point's index in __polls (ascending offsets). */
static uint32_t poll_index(uint32_t off)
{
    uint32_t n = __polls[0], a = 0, b = n;
    const uint32_t *p = __polls + 1;
    while (a < b) {
        uint32_t m = (a + b) / 2;
        if (p[m] < off) {
            a = m + 1;
        } else {
            b = m;
        }
    }
    if (a >= n || p[a] != off) {
        rt_stop("a poll check at an offset that is no poll point", off, 0);
    }
    return a;
}

#ifdef RT_LIVE
/* -- live interrupts (D8): the platform's clock posts them, the next poll point takes them.
 * The PIC: IRR, ISR and the mask (ports386.c), fixed priority IRQ 0 first, a non-specific
 * or specific EOI. IRQ0 periods that end while one is held are counted, one delivery
 * each (X-Wing 2029582), so the game's tick count keeps the PIT's time. */
static volatile uint32_t irq0_ticks;   /* periods ended and not taken (interrupt context adds) */
static uint8_t pic_irr, pic_isr;
uint8_t rt_poll_every;                  /* the host platform: every poll point asks (its clock) */
uint32_t rt_irq_taken[8];               /* deliveries per IRQ (the harnesses check them) */
uint32_t rt_irq_requested[8];           /* requests per IRQ: IRQ0 periods, IRQ1 bytes, IRQ 7 block ends */
void *rt_opl_irq0_handler;
extern void rt_opl_irq0(void);

void rt_irq_tick(uint32_t n)
{
#ifndef PLANT_TICK_LOST
    irq0_ticks += n;
#else
    irq0_ticks = n;                     /* tests/amiga_live386_sabotage.py: held periods lost */
#endif
    rt_irq_requested[0] += n;
    ST8(G_IRQ) = 1;
}

void rt_irq_alarm(void)
{
    ST8(G_IRQ) = 1;
}

void pic_command(uint8_t b)
{
    if (b == 0x20) {                    /* non-specific EOI: the highest priority in service */
#ifndef PLANT_EOI
        pic_isr &= (uint8_t)(pic_isr - 1);  /* tests/host386_live_sabotage.py: ignored */
#endif
    } else if ((b & 0xf8) == 0x60) {    /* specific EOI */
        pic_isr &= (uint8_t)~(1u << (b & 7));
    } else if (b != 0x0a && b != 0x0b) {    /* OCW3: the next 20h read's register */
        rt_stop("a PIC command the model does not know", 0x20, b);
    }
    ST8(G_IRQ) = 1;                     /* a held request may be due */
}

void pic_mask_changed(void)
{
    ST8(G_IRQ) = 1;
}

/* The IRQ the PIC would raise now, or -1. */
static int pic_due(uint32_t now)
{
    uint32_t end;
#ifndef PLANT_SB_END
    if (dev_sb_due(now, &end)) {        /* tests/host386_live_sabotage.py: never */
#else
    (void)now;
    (void)end;
    if (0) {
#endif
        dev_sb_irq();                   /* the block ends: IRQ 7 requested */
        pic_irr |= 0x80;
        ++rt_irq_requested[7];
    }
    if (irq0_ticks) {
        pic_irr |= 1;
    }
#ifndef PLANT_KBD_IRQ
    if (dev_kbd_due()) {                /* tests/host386_live_sabotage.py: never */
        pic_irr |= 2;                   /* a byte in port 60h: IRQ1 requested */
        ++rt_irq_requested[1];
    }
#endif
    for (int i = 0; i < 8; ++i) {
        uint8_t bit = (uint8_t)(1u << i);
        if (pic_isr & bit) {
            return -1;                  /* in service: it and every lower priority wait */
        }
        if (pic_irr & bit & ~pic_mask) {
            return i;
        }
    }
    return -1;
}

void *rt_poll_c(uint32_t eip)
{
    uint32_t off = base_of(S_CS) + eip - LOAD_LIN;
    (void)poll_index(off);
    ST8(G_IRQ) = rt_poll_every;
    if (!ST8(G_IF)) {
        /* Nothing is taken with IF clear: STI, POPF and IRET ask again when they set it
         * (lower386.py op_sti, __set_flags_word, set_flags_word), as the PIC raises a held
         * request then. Re-asking at every poll point in a CLI stretch cost a CIA read
         * each, and a backlog of IRQ0 periods made the handlers slower than the PIT and
         * starved IRQ 7 (the attract flight froze on the 68030, MEASURED). */
        return 0;
    }
    uint32_t now = plat_now();
    for (;;) {
        int i = pic_due(now);
        if (i < 0 || !ST8(G_IF)) {
            if ((pic_irr & ~pic_mask) || irq0_ticks) {
                ST8(G_IRQ) = 1;         /* held: ask again at the next poll point */
            }
            return 0;
        }
        uint8_t bit = (uint8_t)(1u << i);
        pic_isr |= bit;
        if (i == 0) {
            /* one instruction: the Amiga's CIA interrupt adds between a load and a store */
            __asm__ volatile("subq.l #1,%0" : "+m"(irq0_ticks) : : "cc", "memory");
            if (irq0_ticks == 0) {
                pic_irr &= (uint8_t)~1u;
            }
        } else {
            pic_irr &= (uint8_t)~bit;
        }
        ++rt_irq_taken[i];
        void *c = deliver(8 + i, eip);
        if (c) {
            if (!i) {
                dev_opl_irq0_begin();
                rt_opl_irq0_handler = c;
                return (void *)rt_opl_irq0;
            }
            return c;
        }
        if (rt_return_eip != (eip & 0xFFFF)) {
            rt_stop("a BIOS handler returned elsewhere", off, rt_return_eip);
        }
    }
}
#else
void *rt_poll_c(uint32_t eip)
{
    uint32_t off = base_of(S_CS) + eip - LOAD_LIN;
    uint32_t k = poll_index(off);
    for (;;) {
        int v = replay_irq(k, poll_hits[k]);
        if (v < 0) {
            ++poll_hits[k];
            return 0;
        }
        if (!ST8(G_IF)) {
            rt_stop("an interrupt due at a poll point with IF clear", off, (uint32_t)v);
        }
        if (v == 0x0f) {
            dev_sb_irq();               /* the Sound Blaster's IRQ 7: the model's block */
        }
        void *c = deliver(v, eip);
        uint16_t dead = __poll_dead[k];
#ifdef PLANT_LIVE_FLAG_PUSHED
        {                               /* tests/host386_sabotage.py: a live status flag inverted */
            uint16_t live = (uint16_t)(0x8d5u & ~dead);
            if (live) {
                wr16(frame_flags, rd16(frame_flags) ^ (live & -live));
            }
        }
#endif
        if (dead) {
            flag_mask(frame_flags, dead);
        }
        entry_eip = handler_eip;
        entry_cs = sel_of(S_CS);
        entry_dead = dead;
        if (c) {
            return c;
        }
        /* served in the BIOS area: its iret is done; ask again */
        if (rt_return_eip != (eip & 0xFFFF)) {
            rt_stop("a BIOS handler returned elsewhere", off, rt_return_eip);
        }
    }
}
#endif

/* -- the service log (the reference's svc and svc_ret events) ------------------------ */
/* The host harness breakpoints rt_service_hook to compare the registers with the
 * reference's event. rt_service_hash is FNV-1a over each event's kind and its words
 * (tests/amiga_replay386.py checks it on the 68030 model, where nothing breaks per
 * event). */
uint16_t rt_service_regs[14];           /* [13]: the int's dead status flags, stale in [11] */
uint32_t rt_service_hash = 2166136261u;
void __attribute__((noinline)) rt_service_hook(int ret, int vector)
{
    __asm__ volatile("" : : "r"(ret), "r"(vector) : "memory");
}

void rt_service(int ret, int vector)
{
    uint16_t *r = rt_service_regs;
    r[0] = AX; r[1] = BX; r[2] = CX; r[3] = DX; r[4] = SI; r[5] = DI;
    r[6] = (uint16_t)rt_r.ebp; r[7] = (uint16_t)rt_r.esp;
    r[8] = sel_of(S_DS); r[9] = sel_of(S_ES); r[10] = sel_of(S_SS);
    r[13] = int_dead;                   /* stale in the FLAGS word: not hashed (16f; rt_int_c
                                         * and rt_int_done_c, its only callers, set it) */
    r[11] = flags_word() & (uint16_t)~r[13];
    r[12] = (uint16_t)vector;
    uint32_t h = (rt_service_hash ^ (uint32_t)ret) * 16777619u;
    for (int k = 0; k < 13; ++k) {
        h = ((h ^ (r[k] & 0xff)) * 16777619u ^ (uint32_t)(r[k] >> 8)) * 16777619u;
    }
    rt_service_hash = h;
    ++rt_services;
    for (uint32_t k = 0; k < __polls[0] && k < MAX_POLLS; ++k) {
        poll_hits[k] = 0;
    }
    rt_service_hook(ret, vector);
}

/* -- the dispatcher ------------------------------------------------------------------ */
void *rt_dispatch_c(uint32_t eip)
{
    void *c = code_at(eip);
    if (c) {
        return c;
    }
    uint32_t lin = base_of(S_CS) + eip;
    if (bios_call(lin) < 0) {
        rt_stop("control flow outside the image", lin, eip);
    }
    return rt_return_stub;
}

/* -- ports --------------------------------------------------------------------------- */
uint32_t rt_in_c(uint32_t width, uint32_t port)
{
    return port_in((uint16_t)port, (int)width);
}

void rt_out_c(uint32_t width, uint32_t port, uint32_t value)
{
    port_out((uint16_t)port, (int)width, value);
}

/* -- stops --------------------------------------------------------------------------- */
static void hex(char *p, uint32_t v)
{
    for (int k = 7; k >= 0; --k) {
        p[k] = "0123456789abcdef"[v & 15];
        v >>= 4;
    }
}

void rt_stop(const char *why, uint32_t a, uint32_t b)
{
    char line[160];
    uint32_t n = 0;
    while (why[n] && n < 120) {
        line[n] = why[n];
        ++n;
    }
    line[n++] = ' ';
    hex(line + n, a);
    n += 8;
    line[n++] = ' ';
    hex(line + n, b);
    n += 8;
    line[n] = 0;
    plat_log(line);
    plat_exit(2);
}

static const char *const STOPS[] = {
    "?", "rt_trap: a state the game never enters", "?",
    "rt_unmapped: a target outside the map", "rt_ret_mismatch: a return to another site",
    "rt_fault: a CPU exception", "rt_halt: hlt",
    "rt_lost_return: a guest return no translated call matches",
    "rt_twin_stop: a native twin's assumption fails (src/hle386)",
};

void rt_stop_c(uint32_t reason, uint32_t d7, uint32_t d6)
{
    if (reason == 1) {
        d7 = ST32(G_EIP);
    }
    rt_stop(reason < sizeof STOPS / sizeof STOPS[0] ? STOPS[reason] : "?", d7, d6);
}

/* -- the start ----------------------------------------------------------------------- */
void rt386_start(uint8_t *guest)
{
    rt_guest = guest;
    for (int v = 0; v < 256; ++v) {
        ivt0[v] = rd32((uint32_t)v * 4);
    }
    if (__polls[0] > MAX_POLLS) {
        rt_stop("more poll points than the runtime counts", __polls[0], MAX_POLLS);
    }
#ifdef RT_LIVE
    ST8(G_IRQ) = rt_poll_every;       /* live: the clock's interrupts raise it */
#else
    ST8(G_IRQ) = 1;                   /* sync: every poll point asks rt_poll */
#endif
    void *c = code_at(ST32(G_EIP));
    if (!c) {
        rt_stop("the entry is outside the image", ST32(G_EIP), 0);
    }
    rt_enter(c, guest);
}
