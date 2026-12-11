/* The shared DOS audio's options (AmigaXDev share/dos-runtime/PORT.md, "Audio (audio/)"), for
 * src/audio/, vendored unedited by `python3 -m amigaxdev.dosaudio sync`. Comanche's runtime is
 * its own (src/runtime386), so this holds the audio's options only. Written for this project. */
#ifndef COM_PORT_CONFIG_H
#define COM_PORT_CONFIG_H

/* The music driver's tick is the game's IRQ0: PIT divisor 47B4h, 1193182 / 18356 = 65.002 Hz
 * (MEASURED, docs/translator-design.md). Output samples per tick: 16572 * 18356 / 1193182,
 * reduced. The game plays no prerendered FM effect: the effect constants only complete the set. */
#define FM_EFFECT_TICK_NUM 152097816u
#define FM_EFFECT_TICK_DEN 596591u
#define FM_EFFECT_TICK_HZ (1193182.0 / 18356.0)
#define FM_EFFECT_TAIL_TICKS 130u   /* 2 s */
#define FM_EFFECT_FIXES 1
#define FM_EFFECT_ATTACK_END 1
#define FM_EFFECT_SHORT_FADE 1
#define FM_STATICS_ALIGNED 1
/* The loops 6 dB lower: the Sound Blaster stream was too quiet against them (owner,
 * 2026-12-02). */
#define FM_LEVEL_SHIFT 6
/* A digital channel takes a voice by FM_RESERVE(v) (pcm_paula.c), not by OPL channel slots. */
#define FM_RESERVE_SLOTS 0
#define FM_LOOP_INDEX 1
/* The game sets BDh C0h, deep tremolo and vibrato, throughout (MEASURED, the sound references). */
#define FM_FIELD_LFO 1

#endif
