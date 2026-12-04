/* The PC gameport at 201h (step 14; docs/translator-design.md, the devices).
 *
 * A read returns the four one-shots in bits 0-3 (joystick A's X and Y, joystick B's X and
 * Y), set while each runs, and the four buttons in bits 4-7, clear while pressed. A write
 * starts all four one-shots. With no joystick connected every bit reads set (FFh: the
 * reference machine without one, MEASURED in every milestone to m12-flight-f2).
 *
 * The reference's DOSBox-X times the one-shots in emulated time (its timed mode, the
 * default: 24.2 us plus up to 1.32 ms by position). The game counts its reads of 201h
 * in a loop with interrupts off, (root, 1A296h), so a position comes to the game as a
 * count of reads. This model counts reads instead of time: an axis at position p
 * (thousandths) stays set for 17 + (p + 1000) * 942 / 2000 reads, the reference's counts
 * (MEASURED in m13-joystick and m14-flightstick: 17 reads at -1000, 488 at 0, 770 at +600,
 * 299 at -400, 959 at +1000; tests/test_gameport386.py checks every one-shot the
 * reference recorded). The count is the platform's, not the CPU's: the game sees the
 * reference machine's resolution at any Amiga speed.
 *
 * Written for this project after DOSBox-X's src/hardware/joystick.cpp (its read and
 * write handlers, as the reference runs them). */
#include "gameport386.h"

static int16_t joy_axes[4];
static uint8_t joy_buttons;
static uint8_t joy_connected;
static uint32_t joy_left[4];                /* reads until each one-shot ends */

void rt_joystick(const int16_t axes[4], uint8_t buttons)
{
    for (int k = 0; k < 4; ++k) {
        int16_t a = axes[k];
        joy_axes[k] = a < -1000 ? -1000 : a > 1000 ? 1000 : a;
    }
    joy_buttons = buttons & 0x0f;
    joy_connected = 1;
}

uint32_t gameport_reads(int16_t axis)
{
#ifdef PLANT_GAMEPORT_SCALE
    return 17 + (uint32_t)(axis + 1000) * 942 / 2048;  /* tests/test_gameport386.py: the scale off */
#else
    return 17 + (uint32_t)(axis + 1000) * 942 / 2000;
#endif
}

/* A digital stick's axis (the Amiga's joystick in port 2, the game's Normal Joystick).
 * The game reads COMANCHE.MNU's first 35 bytes over its calibration at start ((root,
 * 06F10h); Save Menu Settings writes them back, (root, 2861Eh)): the shipped file's X
 * range 195-495 centred at 455, Y 242-663 centred at 430 (DERIVED, the code; MEASURED,
 * the installed file). Each frame the game zeroes the cyclic ((root, 1A5BCh)), reads the
 * stick ((root, 1A296h)), clamps each reading into its range and sets the cyclic from the
 * reading's offset from the centre over that side's span, a reading at the centre leaving
 * it 0 ((root, 1A3F4h) on). So at rest an axis reads the shipped centre (the loop counts
 * from 1: 454 and 429 reads), and each direction the axis's end (17 or 959 reads), which
 * the clamp makes full deflection whatever the range: the stick flies without the game's
 * calibration (owner, 2026-12-04), and after it (J centres the range on the reading,
 * (root, 1B198h)) as well. A calibration saved with another centre moves the rest off it;
 * J recentres it. tests/test_gameport386.py runs the game's routine on the installed
 * file. */
int16_t gameport_digital(int axis, int low, int high)
{
#ifdef PLANT_GAMEPORT_DIGITAL_REST
    int16_t rest = 0;                       /* tests/test_gameport386.py: the reference's centre */
    (void)axis;
#else
    int16_t rest = axis ? -125 : -72;
#endif
#ifdef PLANT_GAMEPORT_DIGITAL_HIGH
    return high ? -225 : low ? -1000 : rest; /* tests/test_gameport386.py: short of the range */
#else
    return high ? 1000 : low ? -1000 : rest;
#endif
}

void gameport_fire(void)
{
    for (int k = 0; k < 4; ++k) {
        joy_left[k] = gameport_reads(joy_axes[k]);
    }
#ifdef PLANT_GAMEPORT_STICK_B
    joy_left[2] = joy_left[3] = 0;          /* tests/test_gameport386.py: joystick B's one-shots never start */
#endif
}

uint8_t gameport_read(void)
{
    if (!joy_connected) {
        return 0xff;
    }
    uint8_t v = (uint8_t)(~joy_buttons << 4);
    for (int k = 0; k < 4; ++k) {
        if (joy_left[k]) {
            --joy_left[k];
            v |= (uint8_t)(1 << k);
        }
    }
#ifdef PLANT_GAMEPORT_BUTTONS
    v |= 0x30;                              /* tests/test_gameport386.py: joystick A's buttons lost */
#endif
    return v;
}
