// Adapted from X-Wing src/platform/amiga/Audio.h at eecf1ba (docs/upstream.md).
#ifndef _AUDIO_H
#define _AUDIO_H

#include <stdint.h>

// The sound on Paula: the game's AdLib music through the shared FM re-hoster and its Paula
// backend (src/audio fm_paula.c, paula_out.c), its Sound Blaster mixer's three channels
// (pcm_paula.c) each on a voice it borrows from the music while it plays. The field task
// computes the voices' commands; the backend plays them at the vertical blanks and the CIA
// ticks. DMA stays on, silence is volume 0.
class Audio {
public:
    // The Chip loop pool, the channels' bank pool and the re-hoster (before the takeover);
    // false without the Chip RAM.
    static bool begin();
    static void end();

    // DMA on for the four channels on a silent loop; off again, volume 0.
    static void takeOver();
    static void handBack();

    // The field task after a vertical blank (in I/O windows a software interrupt,
    // Comanche.cpp): the voices' next commands.
    static void service();
    // Vertical blank (in I/O windows Exec's VERTB chain): the commands on Paula.
    static void verticalBlank();
    // The copper's interrupt at a quarter of the field: the restarts due.
    static void step();
};

#endif
