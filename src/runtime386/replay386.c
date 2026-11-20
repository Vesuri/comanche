/* The reference's interrupts and port reads in sync builds (P5): the host run and the
 * 68030 replay post each recorded interrupt at its poll point and visit count and answer
 * each port read with the recorded value, and stop at the first difference. Written for
 * this project after X-Wing's replay hooks (tests/amiga_replay.c, src/runtime/rt_entry.s;
 * pinned in manifest/references.tsv).
 *
 * The blob (tests/host386.py build_replay), big-endian longs: "C5RP", the counts of
 * interrupts, port-read runs and retrace runs, then the three tables:
 *   interrupt: service events before it, poll point index (__polls), visits, vector;
 *   port read: service events, port << 16 | width, value, repeat;
 *   retrace:   service events, value, repeat. */
#include "rt386.h"

struct irq_row { uint32_t svc, poll, hits, vector; };
struct port_row { uint32_t svc, port_width, value, repeat; };
struct retrace_row { uint32_t svc, value, repeat; };

static const struct irq_row *irq, *irq_end;
static const struct port_row *port;
static const struct port_row *port_end;
static const struct retrace_row *retrace, *retrace_end;
static uint32_t port_used, retrace_used;
uint32_t replay_ready;

void replay_init(const uint8_t *blob)
{
    const uint32_t *h = (const uint32_t *)blob;
    if (h[0] != 0x43355250u) {
        rt_stop("the replay blob has no C5RP header", h[0], 0);
    }
    irq = (const struct irq_row *)(h + 4);
    irq_end = irq + h[1];
    port = (const struct port_row *)irq_end;
    port_end = port + h[2];
    retrace = (const struct retrace_row *)port_end;
    retrace_end = retrace + h[3];
    replay_ready = 1;
}

int replay_irq(uint32_t poll_index, uint32_t hits)
{
    if (irq == irq_end) {
        return -1;
    }
    if (irq->svc < rt_services) {
        rt_stop("a reference interrupt was not reached before a service event", irq->svc, rt_services);
    }
#ifdef PLANT_IRQ_LATE
    hits -= 1;                          /* tests/host386_sabotage.py */
#endif
    if (irq->svc == rt_services && irq->poll == poll_index && irq->hits == hits) {
        return (int)(irq++)->vector;
    }
    return -1;
}

uint32_t replay_port(uint16_t p, int width)
{
    if (port == port_end) {
        rt_stop("a port read past the reference's", p, (uint32_t)width);
    }
    if (port->svc != rt_services || port->port_width != ((uint32_t)p << 16 | (uint32_t)width)) {
        rt_stop("a port read differs from the reference's (port << 16 | width, reference's)",
                (uint32_t)p << 16 | (uint32_t)width, port->port_width);
    }
    uint32_t v = port->value;
    if (++port_used == port->repeat) {
        ++port;
        port_used = 0;
    }
    return v;
}

uint8_t replay_retrace(void)
{
    if (retrace == retrace_end) {
        rt_stop("a 3DAh read past the reference's", rt_services, 0);
    }
    if (retrace->svc != rt_services) {
        rt_stop("a 3DAh read in another service interval (ours, the reference's)", rt_services,
                retrace->svc);
    }
    uint8_t v = (uint8_t)retrace->value;
    if (++retrace_used == retrace->repeat) {
        ++retrace;
        retrace_used = 0;
    }
    return v;
}
