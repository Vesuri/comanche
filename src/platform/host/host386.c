/* Host platform entry for Comanche's runtime (P5, tests/host386.py): the harness loads the
 * guest RAM, state block, registers (rt_r) and the replay blob at the addresses below, then
 * starts here. Written for this project after X-Wing's src/platform/host/host.c. */
#include <stddef.h>
#include <stdint.h>
#include "rt386.h"
#include "platform.h"

#define HOST_GUEST ((uint8_t *)0x01000000)    /* a6: guest linear 0 (tests/host386.py GUEST) */
#define HOST_REPLAY ((const uint8_t *)0x02000000)

/* tests/host386.py --boot sets host_boot: the runtime's DOS loader builds the entry
 * state, and the harness checks it at host_loaded against m01-boot-0. */
volatile uint32_t host_boot;

void __attribute__((noinline)) host_loaded(void)
{
    __asm__ volatile("" : : : "memory");
}

#ifdef RT_LIVE
/* The live host build (tests/host386_live.py): a deterministic clock in place of the
 * Amiga's CIA. It advances 2/3 of a PIT tick at each call, that is each poll visit (every
 * poll point asks, rt_poll_every) and each port read: the reference's rate over
 * m01-boot to m04-attract-external, 18,301 poll visits and 9,122 port reads per IRQ0
 * period of 18,356 ticks (MEASURED on the host lockstep). Each period ended posts IRQ0;
 * an alarm's time posts rt_irq_alarm. With IF clear a poll point does not call it. */
static uint32_t clock3, tick_at, alarm_at;
static uint8_t alarm_on;
uint32_t host_irq0_posted;
/* plat_timer_rate is host.s's stub: the harness writes the divisor here and sets
 * host_rate_set, and the next tick counts from the write. */
volatile uint32_t host_divisor = 0x10000u, host_rate_set;

/* Scripted keys (tests/host386_live.py): the harness writes set 1 scan codes (100h: the E0
 * prefix) and their count, and the next clock call posts them, as the Amiga's vertical
 * blank does (rt_key). */
volatile uint16_t host_keys[8];
volatile uint32_t host_key_n;

uint32_t plat_now(void)
{
    if (host_key_n) {
        for (uint32_t k = 0; k < host_key_n && k < 8; ++k) {
            rt_key((uint8_t)host_keys[k], (host_keys[k] & 0x100) != 0);
        }
        host_key_n = 0;
    }
    clock3 += 2;
    uint32_t now = clock3 / 3;
    uint32_t n = 0;
    if (host_rate_set) {
        host_rate_set = 0;
        tick_at = now;
    }
    while (now - tick_at >= host_divisor) {
        tick_at += host_divisor;
        ++n;
    }
    if (n) {
        host_irq0_posted += n;
        rt_irq_tick(n);
    }
    if (alarm_on && (int32_t)(now - alarm_at) >= 0) {
        alarm_on = 0;
        rt_irq_alarm();
    }
    return now;
}

void plat_alarm(uint32_t when)
{
    alarm_at = when;
    alarm_on = 1;
}

uint8_t plat_vga_status_at(uint32_t now)
{
    return vga_status_at(now);
}

/* The DSP's blocks, counted for the harness (tests/host386_live.py): blocks, their bytes,
 * the lowest and highest rate, and the halts (D0h or a reset on a playing block). Nothing
 * plays. */
uint32_t host_sb_blocks, host_sb_bytes, host_sb_rate_lo = 0xffffffffu, host_sb_rate_hi, host_sb_halts;

void plat_sb_block(uint32_t linear, uint32_t bytes, uint32_t rate)
{
    (void)linear;
    ++host_sb_blocks;
    host_sb_bytes += bytes;
    host_sb_rate_lo = rate < host_sb_rate_lo ? rate : host_sb_rate_lo;
    host_sb_rate_hi = rate > host_sb_rate_hi ? rate : host_sb_rate_hi;
}

void plat_sb_halt(uint8_t halted)
{
    host_sb_halts += halted;
}
#endif

void host_main(void)
{
#ifdef RT_LIVE
    rt_poll_every = 1;
#else
    replay_init(HOST_REPLAY);
#endif
    if (host_boot) {
        rt386_load(HOST_GUEST);
        host_loaded();
    }
    rt386_start(HOST_GUEST);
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
