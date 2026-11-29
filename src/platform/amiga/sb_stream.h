/* The Sound Blaster stream on Paula (docs/translator-design.md, Sound): the DSP model's
 * 8-bit single-cycle blocks (devices386.c, plat_sb_block) on Paula voice SB_VOICE, which
 * the stream owns for the whole takeover (the FM re-hoster has the other three). The game
 * chains its blocks from its IRQ 7 handler, so they arrive back to back and play back to
 * back: each next block is latched in the voice's registers while the one before plays,
 * and Paula takes it at that one's end with no restart. Plain C, no Amiga headers:
 * tests/test_sb_stream.py runs it on the host against a model of Paula's latch.
 * Written for this project after X-Wing's src/platform/amiga/sb_play.c at eecf1ba. */
#ifndef COM_SB_STREAM_H
#define COM_SB_STREAM_H

#include <stdint.h>

#define SB_VOICE 3                  /* left */
#define SB_VOLUME 64
#define SB_SLOTS 4                  /* Chip blocks: playing, latched, two waiting */
#define SB_SLOT_BYTES 4096u         /* the largest block the stream takes */
#define SB_LEAD_FIELDS 3            /* a block that starts from silence waits so long */

/* What the vertical blank writes to the voice: AUDxLC and AUDxLEN when `write` (Paula
 * takes them at the end of the loop it plays), AUDxPER and AUDxVOL always. */
struct sb_paula {
    const int8_t *lc;
    uint16_t words, period;
    uint8_t volume, write;
};

/* Before the takeover: the 4-byte silent loop the voice plays between blocks and the
 * Chip slots; 1 for NTSC fields and Paula clock. */
void sb_stream_init(const int8_t *silence, int8_t *const slot[SB_SLOTS], uint8_t ntsc);
/* A slot no block holds, -1 when all four do (the block is then dropped). */
int sb_stream_free(void);
/* DSP 14h: the block converted into slot `s` (`bytes` even, at most SB_SLOT_BYTES and at
 * least three fields at `rate`), queued to play after those before it. Clears a halt. */
void sb_stream_block(int s, uint32_t bytes, uint32_t rate);
/* DSP D0h (1) on a playing block and D4h (0): the stream is silent while halted. */
void sb_stream_halt(uint8_t halted);
/* An I/O window begins: the voice goes silent (the vertical blank does not run in it) and
 * the blocks are dropped; the next start waits until Paula has played out what it
 * holds. */
void sb_stream_flush(void);
/* Each vertical blank, `fields` since the last call: the voice's registers. `speaker`
 * is the DSP's (D1h on, D3h off). */
void sb_stream_field(uint32_t fields, uint8_t speaker, struct sb_paula *out);
/* Diagnostics: blocks queued, started from silence, chained, dropped (no slot), and
 * underruns (a chained stream that ran dry). */
extern volatile uint32_t sb_queued, sb_started, sb_chained, sb_dropped, sb_underruns;

#endif
