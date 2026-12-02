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

    // The field task after a vertical blank: the FM voices' next commands.
    static void service();
    // Vertical blank: the commands and the stream on Paula.
    static void verticalBlank();
    // Volume 0 while the OS runs (I/O windows); the stream flushed.
    static void mute(bool on);
};

#endif
