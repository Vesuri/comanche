/* The game's digital channels on Paula (open work 16o; docs/translator-design.md, Sound):
 * the three channels the Sound Blaster mixer (root, 06AB0h) mixes, the two loudest
 * distinct samples played from their Chip copies, with no mixing. The channels'
 * state is read at each DSP block (the IRQ 7 handler starts the next block, then calls
 * the mixer), where the driver's plays and queues show against the state the mixer's
 * last call left (pcm_block); once a field the voices they hold are given as fm_voice
 * commands (pcm_field), borrowed from the FM re-hoster only while a channel plays
 * (FM_RESERVE, as X-Wing's effects; owner, 2026-12-01). Plain C, no Amiga headers:
 * tests/test_pcm_paula.py runs it on the host. Written for this project. */
#ifndef COM_PCM_PAULA_H
#define COM_PCM_PAULA_H

#include <stdint.h>
#include "fm_paula.h"

#define PCM_CHANNELS 3
#define PCM_VOICES 2                /* leave at least two Paula voices for music */
#define PCM_SILENT 0x417au          /* the driver's silent sample (root, 417Ah): step 0 */
#define PCM_BLOCK 2048u             /* samples a mixer call: half the DMA buffer */
#define PCM_HEADER 4u               /* a sample's length and step words; its bytes follow */
#define PCM_VOLUME 32u              /* shift 0: the mix's half scale (its output table, DERIVED) */

/* A channel as the driver holds it (DS offsets; the mixer's variables), at a DSP block. */
struct pcm_chan {
    uint32_t base, lim, pos, step;  /* [41E6h], [41F2h], [41FEh], [41DAh] + 4c */
    uint32_t next, nlim, nstep;     /* [420Ah], next's length word, [4216h] + 4c */
    uint8_t shift, nshift;          /* the patched shr count & 31 (root, 06B07h ...), [4225h] + c */
};

/* A sample's Chip copy: its bytes after the header, signed, from an even address; `bytes`
 * even (an odd last byte dropped), at least 2. */
struct pcm_levels {
    uint32_t power;                 /* mean square of the signed bytes, before the shift */
    uint32_t audible_bytes;         /* through the last window within 30 dB of the peak */
};

struct pcm_sample {
    const int8_t *pcm;
    uint32_t bytes;
    struct pcm_levels levels;
};

/* Measure the unsigned guest bytes once per bank copy. At most 65530 bytes (the length
 * word's even payload). */
void pcm_measure(const uint8_t *pcm, uint32_t bytes, struct pcm_levels *levels);

/* The platform's copies (Audio.cpp, the banks in Chip): the sample at DS offset `base`
 * with length word `lim`; 0 when there is none to play (no bytes after the header). It
 * may move every copy (a full pool): it then returns a new generation in *gen. */
typedef int (*pcm_resolve_fn)(uint32_t base, uint32_t lim, struct pcm_sample *out, uint32_t *gen);

/* Before the takeover: the 4-byte silent loop; 1 for NTSC fields and Paula clock. */
void pcm_init(const int8_t *silence, uint8_t ntsc);
/* Guest context, at each DSP block of `rate` Hz: the channels now. A channel that plays
 * other than the mixer's last call left it (a play: a new sample, a position or step
 * changed) restarts its voice; a changed queued sample is latched behind the one
 * playing; a channel the driver has silenced gives its voice back. */
void pcm_block(const struct pcm_chan ch[PCM_CHANNELS], uint32_t rate, pcm_resolve_fn resolve);
/* Every channel silent and its voice given back (an I/O window, the hand-back). */
void pcm_clear(void);
/* The field task, `field` the field count: fills voice[v] for each Paula voice a channel
 * holds (voices 3, 2 preferred) and returns their FM_RESERVE mask for fm_field. At most
 * PCM_VOICES distinct samples, by power with the channel's shift applied. A repeated
 * sample restarts its existing voice; a displaced channel remains eligible to return. */
uint16_t pcm_field(uint32_t field, struct fm_voice *voice);
/* Diagnostics: blocks seen, voice starts, latches, voices given back and early
 * releases on a measured quiet tail; each channel's decision at the last block. */
enum { PCM_NONE, PCM_START, PCM_LATCH, PCM_RELEASE };
extern volatile uint32_t pcm_blocks, pcm_starts, pcm_latches, pcm_releases;
extern volatile uint32_t pcm_tail_releases;
extern volatile uint8_t pcm_action[PCM_CHANNELS];

#endif
