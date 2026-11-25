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

void host_main(void)
{
    replay_init(HOST_REPLAY);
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
