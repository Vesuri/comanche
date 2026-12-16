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
 * bank is copied whole at the first play from it, each sample from a long-aligned Chip
 * address, signed, a longword at a time. Its mean square power and audible length are
 * cached once per copy for the voice allocator. A copy is kept until a file opens, after which
 * the bank is copied again at its next play, in place when its layout is unchanged. The
 * game reads a bank's file (SND1.RLE, SPEAK1.RLE) through its own buffer and decodes it
 * into the bank with its own code (MEASURED, open work 16s: no DOS read lands in a bank),
 * so an open, not a read, is what may change a bank. A bank goes into the first gap of
 * the Chip pool that holds it; when none does, the copies of banks the tables no longer
 * point to are dropped first (the title's SND1 when the demo loads its own, MEASURED),
 * and every copy only when that is not enough; either restarts the channels from the
 * copies left. A sample in none of the three banks is a loud stop.
 *
 * PCM386_CHECK (tests/amiga_pcm386.py): at each play the sample's Chip bytes are compared
 * with its guest bytes, each byte's top bit flipped; a difference is a loud stop. At the
 * open of CONSOL5S (the demo's view switch) the first byte of every sample of every bank
 * copied is flipped in guest RAM, as a load into the bank would change it. */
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
    struct pcm_levels levels[BANK_SAMPLES];
    int8_t *chip[BANK_SAMPLES];
    int8_t *at;                     /* its Chip bytes */
    uint32_t size;
};

static int8_t *pool;
static uint32_t pool_bytes, pool_gen, open_gen;
static struct bank banks[BANKS];
static uint16_t nbanks;
static uint32_t ds;                 /* the DS base, linear, at the block */

/* diagnostics: banks copied, their bytes, stale banks dropped, the pool dropped whole */
volatile uint32_t pcm386_copies, pcm386_copied, pcm386_evicted, pcm386_drops;
#ifdef PCM386_CHECK
volatile uint32_t pcm386_checked;   /* plays checked */
#endif

void pcm386_pool(int8_t *chip, uint32_t bytes)
{
    pool = chip;
    pool_bytes = bytes;
    nbanks = 0;
}

#ifdef PCM386_CHECK
volatile uint32_t pcm386_flipped;   /* the banks' samples flipped at the CONSOL5S open */
#endif

/* plat_open: the banks may be loaded again. */
void pcm386_opened(const char *path)
{
#ifndef PLANT_PCM_OPEN
    ++open_gen;
#endif
#ifdef PCM386_CHECK
    /* as a load into each bank would: the first byte of every sample changed in guest RAM */
    static const char at[] = "CONSOL5S";
    uint16_t n = 0;
    while (n < 8 && path[n] == at[n]) ++n;
    if (n == 8 && !pcm386_flipped) {
        for (uint16_t k = 0; k < nbanks; ++k)
            for (uint16_t i = 0; i < banks[k].count; ++i) {
                rt_guest[ds + banks[k].table + banks[k].off[i] + PCM_HEADER] ^= 0xff;
                ++pcm386_flipped;
            }
    }
#else
    (void)path;
#endif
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

/* A sample's Chip bytes: its even bytes, to a long boundary. */
static uint32_t chip_bytes(uint32_t lim)
{
    return (even_bytes(lim) + 3) & ~3u;
}

/* N bytes (even) from guest RAM to long-aligned Chip RAM, each byte's top bit flipped:
 * unsigned to signed. The guest bytes may be at any address (the 68020's longword reads). */
static void convert(int8_t *chip, const uint8_t *src, uint32_t n)
{
    uint32_t *d = (uint32_t *)(void *)chip;
#ifndef PLANT_PCM_CONVERT
    const uint32_t flip = 0x80808080u;
#else
    const uint32_t flip = 0x80808000u;  /* tests/amiga_pcm386.py: a byte left unconverted */
#endif
    for (uint32_t k = n >> 2; k; --k) {
        uint32_t v;
        __asm__ ("move.l (%1)+,%0" : "=d"(v), "+a"(src) : "m"(*(const uint8_t (*)[4])src));
        *d++ = v ^ flip;
    }
    if (n & 2) {
        int8_t *t = (int8_t *)d;
        t[0] = (int8_t)(src[0] ^ 0x80);
        t[1] = (int8_t)(src[1] ^ 0x80);
    }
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
        convert(dst, src, n);
        pcm_measure(src, n, &b->levels[i]);
#ifdef PLANT_PCM_BANK_POWER
        b->levels[i].power ^= 1;    /* tests/amiga_pcm386.py: wrong cached power */
#endif
#ifdef PLANT_PCM_BANK_END
        b->levels[i].audible_bytes ^= 2; /* wrong cached cutoff */
#endif
        pcm386_copied += n;
    }
    b->gen = open_gen;
    ++pcm386_copies;
}

/* The start of the first gap of the pool that holds SIZE bytes, past every copy: -1 if none. */
static int32_t gap(uint32_t size)
{
#ifdef PLANT_PCM_GAP
    return size <= pool_bytes ? 0 : -1; /* tests/amiga_pcm386.py: over the copies there */
#endif
    uint32_t at = 0;
    for (;;) {
        uint32_t moved = at;
        for (uint16_t k = 0; k < nbanks; ++k) {
            uint32_t s = (uint32_t)(banks[k].at - pool), e = s + banks[k].size;
            if (at < e && s < at + size) moved = e;
        }
        if (moved == at) return at + size <= pool_bytes ? (int32_t)at : -1;
        at = moved;
    }
}

/* Drops the copies of the banks the tables no longer point to (or whose header changed):
 * how many. */
static uint16_t evict(void)
{
    uint32_t tables[3];
    for (uint16_t t = 0; t < 3; ++t) tables[t] = at32(TABLES + 4u * t);
    uint16_t kept = 0;
    for (uint16_t k = 0; k < nbanks; ++k) {
        struct bank *b = &banks[k];
        int live = 0;
#ifndef PLANT_PCM_EVICT
        for (uint16_t t = 0; t < 3; ++t)
            live |= b->table && b->table == tables[t] && ds + b->table <= GUEST_BYTES - 4 && at32(b->table) == b->head;
#else
        live = 1;                       /* tests/amiga_pcm386.py: every copy taken as live */
        (void)tables;
#endif
        if (live) banks[kept++] = *b;
    }
    uint16_t gone = (uint16_t)(nbanks - kept);
    nbanks = kept;
    pcm386_evicted += gone;
    return gone;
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
            size += chip_bytes(lims[k]);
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
            int32_t at = nbanks < BANKS ? gap(size) : -1;
            if (at < 0 && evict()) {
                /* stale copies dropped: the channels restarted from the copies left */
                ++pool_gen;
                *gen = pool_gen;
                at = nbanks < BANKS ? gap(size) : -1;
            }
            if (at < 0) {
                /* still full: every copy dropped, the channels restarted from new ones */
                nbanks = 0;
                ++pcm386_drops;
                ++pool_gen;
                *gen = pool_gen;
                at = 0;
            }
            b = &banks[nbanks++];
            b->table = table;
            b->head = head;
            b->count = count;
            b->at = pool + at;
            b->size = size;
            int8_t *p = b->at;
            for (uint16_t k = 0; k < count; ++k) {
                b->off[k] = off[k];
                b->lim[k] = lims[k];
                b->chip[k] = p;
                p += chip_bytes(lims[k]);
            }
            copy(b);
            if (*gen != pool_gen) return 0;
        }
        if (b->lim[i] != lim) rt_stop("a sample's length not its bank's (sample, length)", base, lim);
        out->pcm = b->chip[i];
        out->bytes = even_bytes(lim);
        out->levels = b->levels[i];
#ifdef PCM386_CHECK
        const uint8_t *g = rt_guest + ds + table + b->off[i] + PCM_HEADER;
        for (uint32_t k = 0; k < out->bytes; ++k)
            if ((uint8_t)out->pcm[k] != (uint8_t)(g[k] ^ 0x80))
                rt_stop("a sample's Chip bytes not its guest bytes (DS offset, byte)", base, k);
        uint32_t sum = 0;
        for (uint32_t k = 0; k < out->bytes; ++k) {
            int32_t v = (int32_t)g[k] - 128;
            sum += (uint32_t)(v * v);
        }
        if (out->levels.power != (out->bytes ? sum / out->bytes : 0))
            rt_stop("a sample's power not its guest bytes (DS offset, power)", base, out->levels.power);
        /* Re-measure the guest bytes to check that the cached cutoff follows bank reloads. */
        struct pcm_levels expected;
        pcm_measure(g, out->bytes, &expected);
        if (out->levels.audible_bytes != expected.audible_bytes)
            rt_stop("a sample's cutoff not its guest bytes (DS offset, bytes)", base, out->levels.audible_bytes);
        ++pcm386_checked;
#endif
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
