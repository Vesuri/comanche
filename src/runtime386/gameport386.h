/* The PC gameport at 201h (step 14): two joysticks, four axes on one-shot timers and
 * four buttons, as the reference machine's DOSBox-X presents them (gameport386.c).
 * Standalone: tests/test_gameport386.py compiles it natively. */
#ifndef GAMEPORT386_H
#define GAMEPORT386_H
#include <stdint.h>

/* The platform's joystick: axes in thousandths, -1000 to 1000 (joystick A's X and Y,
 * joystick B's X and Y: the pedals and the throttle), buttons a mask (bit 0 joystick A's
 * button 1, bit 1 its button 2, bits 2 and 3 joystick B's). The first call connects the
 * gameport; until then it answers as an empty one. */
void rt_joystick(const int16_t axes[4], uint8_t buttons);

void gameport_fire(void);                   /* a write to 201h: the one-shots start */
uint8_t gameport_read(void);                /* a read of 201h */
uint32_t gameport_reads(int16_t axis);      /* the reads an axis's one-shot lasts */
int16_t gameport_digital(int axis, int low, int high); /* a digital stick's axis position */
#endif
