// Adapted from X-Wing src/platform/amiga/Audio.h at eecf1ba (docs/upstream.md).
#ifndef _AUDIO_H
#define _AUDIO_H

#include <stdint.h>

// The sound on Paula: the game's AdLib music through the FM re-hoster (fm_paula.c, Secret
// Weapons of the Luftwaffe's docs/sound-plan.md), its Sound Blaster mixer's three channels
// (pcm_paula.c) each on a voice it borrows from the music while it plays. The field task
// computes the voices' commands; the vertical blank puts them on Paula. DMA stays on,
// silence is volume 0.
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
};

#endif
