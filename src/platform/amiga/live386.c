/* CIA timers adapted from X-Wing's src/platform/amiga/amiga_platform.c at 7d52e3c and Wing Commander 2's at cbcc6b6 (docs/upstream.md). */
/* The 68030 live image's platform for Comanche's runtime (step 12; tests/amiga_live386.py):
 * a Shell program that keeps the OS running and needs no display, as replay386.c, but
 * nothing is replayed. The runtime's DOS loader (src/runtime386/load386.c) builds the
 * state at the unpacked entry from COMANCHE.EXE, read with the game's other files from
 * the current directory, the guest's C:\COMANCHE.
 *
 * The clock (machine386.c, RT_LIVE): PIT channel 0 on a continuous CIA-B timer at the
 * divisor the game programs, each period posted with rt_irq_tick from the CIA interrupt
 * (X-Wing's cia_tick and cia_load); the Sound Blaster block's end on CIA-B's other timer
 * as a one-shot, posted with rt_irq_alarm (Wing Commander 2's sb_load and sb_arm). The
 * next poll point takes them (D8). plat_now is PIT time from the periods counted and the
 * CIA counter. Input status 1 (3DAh) is the CRTC's timing at that time (vga386.c
 * vga_status_at): the image has no display whose beam could stand in for it.
 *
 * A gdb fixture stops at the milestone's snapshot and dumps what the harness reports; a
 * runtime stop ends in plat_exit, where the fixture fails. */
#include <proto/exec.h>
#include <proto/dos.h>
#include <proto/cia.h>
#include <exec/memory.h>
#include <exec/execbase.h>
#include <dos/dos.h>
#include <hardware/cia.h>
#include <resources/cia.h>
#include <stddef.h>
#include "rt386.h"
#include "platform.h"

struct DosLibrary *DOSBase = 0;
extern struct ExecBase *SysBase;

#define MAX_FILES 16
static BPTR files[MAX_FILES];

/* The image's guest block: the state block, guest RAM, and slack after it. The fixture
 * reads live386_guest for the dumps. */
uint8_t *live386_guest = 0;
#define GUEST_SLACK 0x10000u
#define STATE_BYTES ((STATE_SIZE + 15u) & ~15u)

/* Seam for the fixture: the image's result (0: the run came back, never expected). */
void __attribute__((noinline)) live386_done(int code)
{
    __asm__ volatile("" : : "r"(code) : "memory");
}

/* -- the clock ----------------------------------------------------------------------- */
/* PIT ticks (1,193,182 Hz) to E-clocks, PAL 709,379 Hz (35469/59659 within 1e-5) or NTSC
 * 715,909 Hz (3/5), as X-Wing's cia_load; split so that no product passes 32 bits. Up:
 * an alarm never ends before its time. */
#define CIAB ((volatile struct CIA *)0xbfd000)
static uint8_t ntsc;
static struct Library *cia_base;
static struct Interrupt pit_interrupt, sb_interrupt;
static WORD pit_bit = -1, sb_bit = -1;

static uint32_t to_eclock(uint32_t ticks)
{
    if (ntsc) {
        return ticks / 5u * 3u + (ticks % 5u * 3u + 4u) / 5u;
    }
    return ticks / 59659u * 35469u + (ticks % 59659u * 35469u + 59658u) / 59659u;
}

/* PIT channel 0: periods counted since the divisor was set at PIT time pit_base, and in
 * all (the fixture reads live386_posted). */
static volatile uint32_t pit_divisor = 0x10000u, pit_latch, pit_base, pit_last;
volatile uint32_t live386_periods, live386_posted;

static ULONG pit_tick(void)
{
    ++live386_periods;
    ++live386_posted;
    rt_irq_tick(1);
    return 0;
}

static void cia_regs(WORD bit, volatile UBYTE **cr, volatile UBYTE **lo, volatile UBYTE **hi)
{
    *cr = bit == CIAICRB_TA ? &CIAB->ciacra : &CIAB->ciacrb;
    *lo = bit == CIAICRB_TA ? &CIAB->ciatalo : &CIAB->ciatblo;
    *hi = bit == CIAICRB_TA ? &CIAB->ciatahi : &CIAB->ciatbhi;
}

static void cia_start(WORD bit, uint32_t latch, UBYTE mode)
{
    volatile UBYTE *cr, *lo, *hi;
    cia_regs(bit, &cr, &lo, &hi);
    *cr &= bit == CIAICRB_TA ? 0xc0 : 0x80;    /* stop; keep TOD/serial bits */
    *lo = (UBYTE)latch;
    *hi = (UBYTE)(latch >> 8);
    *cr |= CIACRAF_LOAD | CIACRAF_START | mode;
}

/* PIT time now: the periods counted and the part of this one the CIA counter has run.
 * Read again while a period ends during the read; never before the last time returned
 * (an underflow the interrupt has not counted yet reloads the counter early). */
uint32_t plat_now(void)
{
    volatile UBYTE *cr, *lo, *hi;
    cia_regs(pit_bit, &cr, &lo, &hi);
    uint32_t n, left, divisor, latch, base;
    UBYTE h, l;
    do {
        n = live386_periods;
        divisor = pit_divisor;
        latch = pit_latch;
        base = pit_base;
        do {
            h = *hi;
            l = *lo;
        } while (h != *hi);
        left = (uint32_t)(h << 8 | l);
    } while (n != live386_periods || base != pit_base);
    uint32_t run = latch > left ? latch - left : 0;
    uint32_t now = base + n * divisor + run * divisor / latch;     /* latch < 39,000 */
    if ((int32_t)(now - pit_last) < 0) {
        now = pit_last;
    }
    pit_last = now;
    return now;
}

/* The divisor the game programs (ports386.c): the next period counts from now. */
void plat_timer_rate(uint32_t divisor)
{
    uint32_t now = plat_now();
    Disable();
    pit_divisor = divisor ? divisor : 0x10000u;
    pit_latch = to_eclock(pit_divisor);
    pit_base = now;
    live386_periods = 0;
    cia_start(pit_bit, pit_latch, 0);           /* continuous */
    Enable();
}

/* The Sound Blaster block's end: rt_irq_alarm when the one-shot has run the E-clocks to
 * it, in parts of at most 65535 (Wing Commander 2's sb_arm). The fixture reads
 * live386_alarms. */
static volatile uint32_t sb_left;
volatile uint32_t live386_alarms;

static void sb_arm(void)
{
    uint32_t run = sb_left > 0xffffu ? 0xffffu : sb_left;
    sb_left -= run;
    cia_start(sb_bit, run ? run : 1u, CIACRAF_RUNMODE);     /* one-shot */
}

static ULONG sb_timer(void)
{
    if (sb_left) {
        sb_arm();
        return 0;
    }
    ++live386_alarms;
    rt_irq_alarm();
    return 0;
}

void plat_alarm(uint32_t when)
{
    int32_t ahead = (int32_t)(when - plat_now());
    Disable();
    sb_left = to_eclock(ahead > 0 ? (uint32_t)ahead : 0u) + 1u;
    sb_arm();
    Enable();
}

uint8_t plat_vga_status_at(uint32_t now)
{
    return vga_status_at(now);
}

static int timer_open(void)
{
    cia_base = (struct Library *)OpenResource((CONST_STRPTR)CIABNAME);
    if (!cia_base) {
        return 0;
    }
    pit_interrupt.is_Node.ln_Type = NT_INTERRUPT;
    pit_interrupt.is_Node.ln_Name = (char *)"Comanche PIT";
    pit_interrupt.is_Code = (void (*)(void))pit_tick;
    sb_interrupt.is_Node.ln_Type = NT_INTERRUPT;
    sb_interrupt.is_Node.ln_Name = (char *)"Comanche DSP block";
    sb_interrupt.is_Code = (void (*)(void))sb_timer;
    if (AddICRVector(cia_base, CIAICRB_TA, &pit_interrupt)) {
        return 0;
    }
    pit_bit = CIAICRB_TA;
    if (AddICRVector(cia_base, CIAICRB_TB, &sb_interrupt)) {
        RemICRVector(cia_base, CIAICRB_TA, &pit_interrupt);
        pit_bit = -1;
        return 0;
    }
    sb_bit = CIAICRB_TB;
    pit_latch = to_eclock(pit_divisor);
    cia_start(pit_bit, pit_latch, 0);
    return 1;
}

static void timer_close(void)
{
    if (sb_bit >= 0) {
        CIAB->ciacrb &= ~CIACRBF_START;
        RemICRVector(cia_base, sb_bit, &sb_interrupt);
        sb_bit = -1;
    }
    if (pit_bit >= 0) {
        CIAB->ciacra &= ~CIACRAF_START;
        RemICRVector(cia_base, pit_bit, &pit_interrupt);
        pit_bit = -1;
    }
}

int main(int argc, char **argv)
{
    (void)argc;
    (void)argv;
    DOSBase = (struct DosLibrary *)OpenLibrary((STRPTR)"dos.library", 37);
    if (!DOSBase) {
        return 20;
    }
    ntsc = SysBase->ex_EClockFrequency > 712644u;   /* between PAL's and NTSC's */
    uint32_t total = STATE_BYTES + GUEST_BYTES + GUEST_SLACK;
    uint8_t *block = AllocMem(total, MEMF_ANY | MEMF_CLEAR);
    if (!block) {
        plat_log("live386: not enough memory for the guest");
        plat_exit(3);
    }
    if (!timer_open()) {
        plat_log("live386: CIA-B's timers are in use");
        plat_exit(3);
    }
    uint8_t *guest = block + STATE_BYTES;
    live386_guest = guest;
    rt386_load(guest);
    rt386_start(guest);
    live386_done(0);
    timer_close();
    return 0;
}

/* -- the runtime's platform (src/runtime/platform.h), as replay386.c ------------------- */
int32_t plat_open(const char *path, int32_t mode)
{
    if (mode != 0) {
        return -1;
    }
    for (int32_t h = 1; h < MAX_FILES; ++h) {
        if (!files[h]) {
            files[h] = Open((STRPTR)path, MODE_OLDFILE);
            return files[h] ? h : -1;
        }
    }
    return -1;
}

int32_t plat_read(int32_t handle, void *buffer, uint32_t length)
{
    if (handle <= 0 || handle >= MAX_FILES || !files[handle]) {
        return -1;
    }
    return Read(files[handle], buffer, (LONG)length);
}

int32_t plat_seek(int32_t handle, int32_t offset, int32_t whence)
{
    static const LONG mode[3] = {OFFSET_BEGINNING, OFFSET_CURRENT, OFFSET_END};
    if (handle <= 0 || handle >= MAX_FILES || !files[handle] || whence < 0 || whence > 2) {
        return -1;
    }
    if (Seek(files[handle], offset, mode[whence]) < 0) {
        return -1;
    }
    return Seek(files[handle], 0, OFFSET_CURRENT);
}

void plat_close(int32_t handle)
{
    if (handle > 0 && handle < MAX_FILES && files[handle]) {
        Close(files[handle]);
        files[handle] = 0;
    }
}

void plat_console(const void *buffer, uint32_t length)
{
    BPTR out = Output();
    if (out && length) {
        Write(out, (APTR)buffer, (LONG)length);
    }
}

/* The last line logged (a runtime stop's reason), for the fixture. */
char live386_log[160];

void plat_log(const char *line)
{
    LONG n = 0;
    while (line[n]) {
        if (n < (LONG)sizeof live386_log - 1) {
            live386_log[n] = line[n];
        }
        ++n;
    }
    live386_log[n < (LONG)sizeof live386_log ? n : (LONG)sizeof live386_log - 1] = 0;
    BPTR out = Output();
    if (out) {
        Write(out, (APTR)line, n);
        Write(out, (APTR)"\n", 1);
    }
}

void __attribute__((noinline, noreturn)) plat_exit(int32_t code)
{
    timer_close();
    live386_done(code);
    for (;;) {
        Wait(0);
    }
}

void *memcpy(void *d, const void *s, size_t n)
{
    uint8_t *p = d;
    const uint8_t *q = s;
    while (n--) {
        *p++ = *q++;
    }
    return d;
}

void *memset(void *d, int c, size_t n)
{
    uint8_t *p = d;
    while (n--) {
        *p++ = (uint8_t)c;
    }
    return d;
}
