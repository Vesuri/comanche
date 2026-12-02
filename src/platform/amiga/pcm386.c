/* The guest side of the digital channels on Paula (open work 16o, pcm_paula.h): at each
 * DSP block the driver's three channels read from guest RAM, and the samples they play
 * copied to Chip RAM, a bank at a time, for Paula's DMA to play with no CPU. Written for
 * this project.
 *
 * The driver's samples live in banks (MEASURED in the reference snapshots; the code at
 * (root, 066BEh), (root, 0672Fh)): the dwords at DS:19F28h, 19F2Ch and 19F30h point to
 * them, each a header dword (the sample count in its high word, 314Bh in its low), then
 * each sample's offset from the bank; a sample is its length word (the end of its bytes,
 * counted from the sample), its step word, its unsigned 8-bit bytes from offset 4. SND1
 * (7 samples, 74,610 bytes), SPEAK1 (15, 192,451) and SPEAK0 (2, 20,052) in flight. A
 * bank is copied whole at the first play from it, each sample from an even Chip address,
 * signed; a copy is kept until a file opens (the game loads banks by file), after which
 * the bank is copied again at its next play, in place when its layout is unchanged. A
 * sample in none of the three banks is a loud stop. */
#include <stdint.h>
#include "rt386.h"
#include "state386.h"
#include "pcm_paula.h"

#define TABLES 0x19f28u             /* DS:19F28h, 19F2Ch, 19F30h: the banks */
#define BANK_TAG 0x314bu
#define BANKS 6
#define BANK_SAMPLES 32
/* (root, 041E6h ...): the mixer's channel variables, and its patched shift counts */
#define V_BASE 0x41e6u
#define V_LIM 0x41f2u
#define V_POS 0x41feu
#define V_STEP 0x41dau
#define V_NEXT 0x420au
#define V_NSTEP 0x4216u
#define V_NSHIFT 0x4225u
static const uint16_t v_shift[PCM_CHANNELS] = {0x5309, 0x5333, 0x535f};

struct bank {
    uint32_t table, head, gen;
    uint16_t count;
    uint32_t off[BANK_SAMPLES], lim[BANK_SAMPLES];
    int8_t *chip[BANK_SAMPLES];
    int8_t *at;                     /* its Chip bytes */
    uint32_t size;
};

static int8_t *pool;
static uint32_t pool_bytes, pool_used, pool_gen, open_gen;
static struct bank banks[BANKS];
static uint16_t nbanks;
static uint32_t ds;                 /* the DS base, linear, at the block */

volatile uint32_t pcm386_copies, pcm386_copied;   /* diagnostics: banks copied, their bytes */

void pcm386_pool(int8_t *chip, uint32_t bytes)
{
    pool = chip;
    pool_bytes = bytes;
    pool_used = 0;
    nbanks = 0;
}

/* plat_open: the banks may be loaded again. */
void pcm386_opened(void)
{
    ++open_gen;
}

static uint32_t at32(uint32_t off)
{
    uint32_t a = ds + off;
    if (a > GUEST_BYTES - 4) rt_stop("a sound driver read outside guest RAM (DS offset, DS)", off, ds);
    return rd32(a);
}

static uint16_t at16(uint32_t off)
{
    uint32_t a = ds + off;
    if (a > GUEST_BYTES - 2) rt_stop("a sound driver read outside guest RAM (DS offset, DS)", off, ds);
    return rd16(a);
}

static uint32_t even_bytes(uint32_t lim)
{
    return lim > PCM_HEADER + 1 ? (lim - PCM_HEADER) & ~1u : 0;
}

/* Copies the bank's samples to its Chip bytes, signed. */
static void copy(struct bank *b)
{
    for (uint16_t i = 0; i < b->count; ++i) {
        uint32_t n = even_bytes(b->lim[i]);
        const uint8_t *src = rt_guest + ds + b->table + b->off[i] + PCM_HEADER;
        int8_t *dst = b->chip[i];
        if (ds + b->table + b->off[i] + PCM_HEADER + n > GUEST_BYTES)
            rt_stop("a sound bank's sample past guest RAM (bank, sample)", b->table, i);
        for (uint32_t k = 0; k < n; ++k) dst[k] = (int8_t)(src[k] ^ 0x80);
        pcm386_copied += n;
    }
    b->gen = open_gen;
    ++pcm386_copies;
}

static int resolve(uint32_t base, uint32_t lim, struct pcm_sample *out, uint32_t *gen)
{
    for (uint16_t t = 0; t < 3; ++t) {
        uint32_t table = at32(TABLES + 4u * t);
        if (!table || ds + table > GUEST_BYTES - 8) continue;
        uint32_t head = at32(table);
        uint16_t count = (uint16_t)(head >> 16);
        if ((head & 0xffff) != BANK_TAG || !count || count > BANK_SAMPLES) continue;
        uint16_t i = 0;
        while (i < count && table + at32(table + 4u + 4u * i) != base) ++i;
        if (i == count) continue;
        /* the bank's copy */
        struct bank *b = 0;
        for (uint16_t k = 0; k < nbanks; ++k)
            if (banks[k].table == table && banks[k].head == head) b = &banks[k];
        uint32_t off[BANK_SAMPLES], lims[BANK_SAMPLES], size = 0;
        for (uint16_t k = 0; k < count; ++k) {
            off[k] = at32(table + 4u + 4u * k);
            lims[k] = at16(table + off[k]);
            size += even_bytes(lims[k]);
        }
        if (b && b->gen != open_gen) {
            int same = 1;
            for (uint16_t k = 0; k < count; ++k) same &= b->off[k] == off[k] && b->lim[k] == lims[k];
            if (same) copy(b);
            else b->table = 0;      /* stale: a new copy below */
            if (!same) b = 0;
        }
        if (!b) {
            if (size > pool_bytes) rt_stop("a sound bank larger than the Chip pool (bank, bytes)", table, size);
            if (pool_used + size > pool_bytes || nbanks == BANKS) {
                /* the pool full: every copy dropped, the channels restarted from new ones */
                nbanks = 0;
                pool_used = 0;
                ++pool_gen;
                *gen = pool_gen;
            }
            b = &banks[nbanks++];
            b->table = table;
            b->head = head;
            b->count = count;
            b->at = pool + pool_used;
            b->size = size;
            int8_t *p = b->at;
            for (uint16_t k = 0; k < count; ++k) {
                b->off[k] = off[k];
                b->lim[k] = lims[k];
                b->chip[k] = p;
                p += even_bytes(lims[k]);
            }
            pool_used += size;
            copy(b);
            if (*gen != pool_gen) return 0;
        }
        if (b->lim[i] != lim) rt_stop("a sample's length not its bank's (sample, length)", base, lim);
        out->pcm = b->chip[i];
        out->bytes = even_bytes(lim);
        return out->bytes >= 2;
    }
    rt_stop("a sample in none of the sound driver's banks (DS offset, length)", base, lim);
}

/* DSP 14h (devices386.c): a block of the IRQ 7 handler's (root, 03967h), before its call
 * of the mixer. The block's bytes are not played: the channels are. */
void plat_sb_block(uint32_t linear, uint32_t bytes, uint32_t rate)
{
    (void)linear;
    (void)bytes;
    if (!pool) return;
    ds = ST32(G_DSH) - (uint32_t)rt_guest;
    struct pcm_chan ch[PCM_CHANNELS];
    for (uint16_t c = 0; c < PCM_CHANNELS; ++c) {
        struct pcm_chan *h = &ch[c];
        h->base = at32(V_BASE + 4u * c);
        h->lim = at32(V_LIM + 4u * c);
        h->pos = at32(V_POS + 4u * c);
        h->step = at32(V_STEP + 4u * c);
        h->next = at32(V_NEXT + 4u * c);
        h->nstep = at32(V_NSTEP + 4u * c);
        h->shift = (uint8_t)(rt_guest[ds + v_shift[c]] & 31);
        h->nshift = (uint8_t)(rt_guest[ds + V_NSHIFT + c] & 31);
        h->nlim = h->next == PCM_SILENT || !h->nstep ? 0 : at16(h->next);
    }
#ifndef PLANT_PCM_BLOCK
    pcm_block(ch, rate, resolve);
#else
    (void)rate;                         /* tests/amiga_smoke386_sabotage.py: never read */
    (void)resolve;
#endif
}

/* DSP D0h on a playing block or a reset (1), D4h (0): the PC's output stops while halted;
 * the channels' voices go back, and the next block starts what plays then. */
void plat_sb_halt(uint8_t halted)
{
    if (halted) pcm_clear();
}
