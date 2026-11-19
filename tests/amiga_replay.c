/* Copied from X-Wing tests/amiga_replay.c at 7d52e3c. */
/* Diagnostic only: replay original DOSBox events, never linked in a release.
 * Copied from Secret Weapons of the Luftwaffe's (manifest/references.tsv) and
 * adapted: no joystick; the reference's VGA status reads (trace/retrace.csv)
 * are answered in their service intervals, as by the host (tests/host_run.py). */
#include "runtime.h"
#include "platform.h"
#include "replay_data.h"
/* A milestone may record none of a kind (m00-entry: no service event,
 * interrupt or REP slice): zero counts and empty tables are valid. */
#pragma GCC diagnostic ignored "-Wtype-limits"
#pragma GCC diagnostic ignored "-Warray-bounds"
#ifndef REPLAY_REPS
#define REPLAY_REPS 0u
#endif
static uint32_t replay_rep_index, replay_rep_active;
#if REPLAY_REPS
static uint32_t replay_rep_offset;
/* The current record of the REP stream (replay_data.h: varints, zigzag
 * 16-bit differences, in record order). */
static struct replay_rep rep_record;
static const uint8_t *rep_cursor = replay_rep_stream;
static uint16_t rep_end_cx, rep_end_si, rep_end_di;
static int rep_cursor_started;

static uint32_t rep_varint(void)
{
    uint32_t value = 0;
    for (unsigned shift = 0;; shift += 7) {
        uint8_t byte = *rep_cursor++;
        value |= (uint32_t)(byte & 127) << shift;
        if (!(byte & 128)) return value;
    }
}

static uint16_t rep_delta(uint16_t base)
{
    uint32_t z = rep_varint();
    return (uint16_t)(base + ((z & 1) ? ~(z >> 1) : (z >> 1)));
}

static void rep_next(void)
{
    struct replay_rep *c = &rep_record;
    c->service += rep_varint();
    c->hits = rep_varint();
    c->point = (uint16_t)rep_varint();
    c->cx = rep_delta(rep_end_cx);
    c->si = rep_delta(rep_end_si);
    c->di = rep_delta(rep_end_di);
    c->end_cx = rep_delta(c->cx);
    c->end_si = rep_delta(c->si);
    c->end_di = rep_delta(c->di);
    uint32_t tail = rep_varint();
    c->restart = (uint16_t)(tail & 1);
    c->repeat = (uint16_t)(tail >> 1);
    rep_end_cx = c->end_cx; rep_end_si = c->end_si; rep_end_di = c->end_di;
}
#endif

volatile uint32_t replay_services, replay_interrupts, replay_steps;
volatile uint32_t replay_cs, replay_ip;
volatile uint32_t replay_vga_reads;
static uint32_t retrace_index, retrace_used;
static uint32_t service_hash = 2166136261u, step_hits;
static uint32_t exempt_index;
/* A key's release (tests/host_run.py KeyRelease): at its service event, after
 * skip visits of the next step's point in that interval (skip < 0: at the
 * event); visits count from key-down and restart at each service event. */
static uint32_t release_pending, release_service, release_interval, release_visits;
static int32_t release_skip;
static uint32_t visits[REPLAY_POINTS], epochs[REPLAY_POINTS];
static uint32_t pending[64], vectors[64], depth, makes;
static int32_t mouse_x, mouse_y;
static uint32_t mouse_buttons;

static void fail(const char *what, uint32_t a, uint32_t b)
{
    rt_stop(what, a, b);
}

static void hash_word(uint16_t word)
{
    service_hash = (service_hash ^ (word >> 8)) * 16777619u;
    service_hash = (service_hash ^ (word & 255)) * 16777619u;
}

static void service(const uint32_t *r, uint32_t vector, unsigned returning)
{
    uint16_t keep[8] = {0xffff, 0xffff, 0xffff, 0xffff, 0xffff, 0xffff, 0xffff, 0xffff};
    /* Register bytes the host's service log exempts as loaded from dead stack
     * (tests/host_run.py --exempt-out; owner decision 2026-11-09): left out of
     * the hash here as in the reference's (amiga_replay.py prepare). */
    while (exempt_index < REPLAY_EXEMPTS && replay_exempts[exempt_index].service == replay_services) {
        keep[replay_exempts[exempt_index].reg] = replay_exempts[exempt_index].mask;
        ++exempt_index;
    }
    for (unsigned i = 0; i < 8; ++i) {
        unsigned k = i < 6 ? i : i + 6; /* d0-d5/a4-a5 */
        hash_word(((uint16_t)r[k] ^ (i == 4 || i == 5 ? 0x7fff : 0)) & keep[i]);
    }
    hash_word(G_ES); hash_word(G_SS); hash_word(G_DS);
    hash_word(vector);
    hash_word((G_DF ? 0x400 : 0) | (G_IF ? 0x200 : 0));
    hash_word(returning);
    if (replay_services >= REPLAY_SERVICES)
        fail("replay service count", replay_services, service_hash);
    ++replay_services;
    /* The hash runs over every event, so a checkpoint every REPLAY_HASH_STEP
     * events and the last catch any difference; only its index is coarser. */
    if ((replay_services % REPLAY_HASH_STEP == 0 &&
            service_hash != replay_service_hashes[replay_services / REPLAY_HASH_STEP - 1]) ||
            (replay_services == REPLAY_SERVICES && service_hash != REPLAY_FINAL_HASH))
        fail("replay service state", replay_services, service_hash);
}

void replay_enter(const uint32_t *r)
{
    if (depth == 64) fail("replay service depth", depth, 0);
    pending[depth] = *(const uint32_t *)((const uint8_t *)r + 66);
    vectors[depth++] = r[6] & 255;
    service(r, r[6] & 255, 0);
}

void replay_return(const uint32_t *r)
{
    uint32_t address = *(const uint32_t *)((const uint8_t *)r + 66);
    if (depth && pending[depth - 1] == address)
        service(r, vectors[--depth], 1);
}

uint32_t replay_mouse(int32_t *dx, int32_t *dy)
{
    *dx = mouse_x; *dy = mouse_y;
    mouse_x = mouse_y = 0;
    return mouse_buttons;
}

static void post(void)
{
    const struct replay_irq *irq = &replay_irqs[replay_interrupts++];
    uint8_t vector = irq->vector;
    if (!G_IF) fail("replay interrupt with IF clear", replay_interrupts, vector);
    if (vector == 9) vector = (++makes & 1) ? 9 : 0x89;
    replay_cs = replay_points[irq->point].cs;
    replay_ip = replay_points[irq->point].ip;
    rt_irq_ring[rt_irq_tail++ % RT_IRQ_RING] = vector;
    RT_RAISE_IRQ();
}

/* Count execution only after any interrupt handler has returned. A handler
 * can itself execute this point or advance the service epoch. */
static void executed(uint32_t point)
{
    if (epochs[point] != replay_services + 1) {
        epochs[point] = replay_services + 1;
        visits[point] = 0;
    }
    ++visits[point];
}

/* Return group index+1, zero for no delivery, or -1 for the final snapshot. */
int32_t replay_point(uint32_t point)
{
    if (point >= REPLAY_POINTS) fail("replay point", point, 0);
    /* The effect capture (sfx.c) runs the music driver out of the game's
     * time, as tests/host_run.py: no visit, step or interrupt. */
    if (rt_sfx_capturing) return 0;
    if (release_pending) {
        int target = replay_steps < REPLAY_STEPS && point == replay_script[replay_steps].point;
        if (replay_services != release_interval) {
            release_interval = replay_services;
            release_visits = 0;
        }
        if (target) ++release_visits;
        if (replay_services != release_service ? replay_services > release_service :
                release_skip < 0 || (target && release_visits > (uint32_t)release_skip))
            release_pending = 0;
    }
    if (replay_steps < REPLAY_STEPS && !release_pending) {
        const struct replay_step *step = &replay_script[replay_steps];
        if (point == step->point && ++step_hits == step->hits) {
            ++replay_steps; step_hits = 0;
            switch (step->kind) {
            case 1: {
                static const uint8_t modifiers[] = {0x2a, 0x1d, 0x38};
                for (unsigned i = 0; i < 3; ++i)
                    if (step->value & (1u << (9 + i)))
                        rt_key_ring[rt_key_tail++ % RT_KEY_RING] = modifiers[i];
                /* One ring event per recorded IRQ9, including E0 prefixes. */
                if (step->value & RT_KEY_E0)
                    rt_key_ring[rt_key_tail++ % RT_KEY_RING] = 0xe0;
                rt_key_ring[rt_key_tail++ % RT_KEY_RING] = step->value & 0xff;
                if (step->value & RT_KEY_E0)
                    rt_key_ring[rt_key_tail++ % RT_KEY_RING] = 0xe0;
                rt_key_ring[rt_key_tail++ % RT_KEY_RING] = (step->value & 0xff) | 0x80;
                for (int i = 2; i >= 0; --i)
                    if (step->value & (1u << (9 + i)))
                        rt_key_ring[rt_key_tail++ % RT_KEY_RING] = modifiers[i] | 0x80;
                release_pending = 1;
                release_service = step->release;
                release_skip = step->skip;
                release_interval = 0xffffffffu;
                release_visits = 0;
                break;
            }
            case 2: mouse_x += step->value; break;
            case 3: mouse_y += step->value; break;
            case 4: mouse_buttons = step->value; break;
            case 0:
                if (replay_steps == REPLAY_STEPS) {
                    if (replay_services != REPLAY_SERVICES || replay_interrupts != REPLAY_IRQS || depth ||
                            replay_rep_index != REPLAY_REPS || replay_rep_active ||
                            replay_vga_reads != REPLAY_VGA_READS || exempt_index != REPLAY_EXEMPTS)
                        fail("replay incomplete", replay_interrupts, replay_steps);
                    return -1;
                }
                break;
            default: fail("replay step kind", step->kind, point);
            }
        }
    }
    if (epochs[point] != replay_services + 1) {
        epochs[point] = replay_services + 1;
        visits[point] = 0;
    }
    if (replay_interrupts < REPLAY_IRQS) {
        const struct replay_irq *irq = &replay_irqs[replay_interrupts];
        if (replay_services > irq->service) fail("replay missed interrupt", replay_interrupts, point);
        if (replay_services == irq->service && point == irq->point && visits[point] == irq->hits) {
            uint32_t group = replay_interrupts + 1;
            post();
            return group;
        }
    }
    executed(point);
    return 0;
}

uint32_t replay_next(uint32_t group)
{
    if (replay_interrupts < REPLAY_IRQS) {
        const struct replay_irq *a = &replay_irqs[group - 1];
        const struct replay_irq *b = &replay_irqs[replay_interrupts];
        if (epochs[a->point] != replay_services + 1) {
            epochs[a->point] = replay_services + 1;
            visits[a->point] = 0;
        }
        /* IRET resumes before the instruction: recheck using handler work,
         * not the service/count saved before the first interrupt. */
        if (replay_services == b->service &&
                a->point == b->point && visits[a->point] == b->hits) {
            post();
            return 1;
        }
    }
    executed(replay_irqs[group - 1].point);
    return 0;
}

/* Observation-driven slice boundaries only; guest elements remain translator
 * output. A restart re-enters the existing diagnostic poll at the same IP. */
uint32_t replay_rep(uint32_t point, uint32_t done, const uint32_t *r)
{
    if (rt_sfx_capturing) return 0;     /* the effect capture: no slice */
#if REPLAY_REPS
    if (replay_rep_index >= REPLAY_REPS) fail("replay REP exhausted", point, done);
    if (!rep_cursor_started) {
        rep_cursor_started = 1;
        rep_next();
    }
    const struct replay_rep *c = &rep_record;
    uint32_t start_cx = (c->cx + replay_rep_offset * (c->end_cx - c->cx)) & 65535u;
    uint32_t start_si = (c->si + replay_rep_offset * (c->end_si - c->si)) & 65535u;
    uint32_t start_di = (c->di + replay_rep_offset * (c->end_di - c->di)) & 65535u;
    uint32_t end_cx = (c->end_cx + replay_rep_offset * (c->end_cx - c->cx)) & 65535u;
    uint32_t end_si = (c->end_si + replay_rep_offset * (c->end_si - c->si)) & 65535u;
    uint32_t end_di = (c->end_di + replay_rep_offset * (c->end_di - c->di)) & 65535u;
    uint32_t cx = r[1] & 65535u, si = r[12] & 65535u, di = r[13] & 65535u;
    if (point != c->point || replay_services != c->service ||
            epochs[point] != replay_services + 1 || visits[point] != c->hits + replay_rep_offset + 1)
        fail("replay REP epoch", point, replay_rep_index);
    if (!replay_rep_active) {
        if (cx != start_cx || si != start_si || di != start_di)
            fail("replay REP entry", point, replay_rep_index);
        replay_rep_active = 1;
    }
    if (done || (c->restart && cx == end_cx)) {
        if (cx != end_cx || si != end_si || di != end_di || !!done == !!c->restart)
            fail("replay REP end", point, replay_rep_index);
        uint32_t restart = c->restart;   /* c is the record rep_next replaces */
        ++replay_rep_index;
        if (++replay_rep_offset == c->repeat) {
            replay_rep_offset = 0;
            if (replay_rep_index < REPLAY_REPS) rep_next();
        }
        replay_rep_active = 0;
        return restart;
    }
    if (cx < end_cx) fail("replay REP progress", point, replay_rep_index);
    return 0;
#else
    (void)r;
    fail("unexpected replay REP", point, done);
    return 0;
#endif
}

/* The reference's next 3DAh value, read in the same service-event interval. */
uint8_t replay_vga_status(void)
{
    while (retrace_index < REPLAY_RETRACE && retrace_used == replay_retrace[retrace_index].repeat) {
        ++retrace_index;
        retrace_used = 0;
    }
    if (retrace_index == REPLAY_RETRACE) fail("replay VGA status after the last", replay_vga_reads, replay_services);
    const struct replay_retrace *r = &replay_retrace[retrace_index];
    if (r->service != replay_services) fail("replay VGA status interval", replay_vga_reads, replay_services);
    ++retrace_used;
    ++replay_vga_reads;
    return (uint8_t)r->value;
}
