/* Copied from X-Wing src/platform/amiga/Input.h at 7d52e3c. */
#ifndef _INPUT_H
#define _INPUT_H

#include "Util.h"

// Keyboard and joystick with the machine taken over (Secret Weapons of the Luftwaffe's
// docs/amiga-lessons.md L72-L80): the keyboard from CIA-A's serial port and port 2's
// joystick sampled at each vertical blank. Keys reach the runtime as PC set 1 make and
// break codes (vector 09h), the joystick as the gameport's axes and buttons (rt_joystick).
class Input {
public:
    // Disables the keyboard interrupt (CIA-A SP) for reading at the vertical
    // blank; false if ciaa.resource is missing.
    static bool begin();
    static void end();

    // From the vertical blank: keyboard, joystick, typematic repeat.
    static void verticalBlank();
    // From the vertical blank: a byte from the keyboard, if one arrived. Also
    // from the I/O windows' VERTB server.
    static void __attribute__((noinline)) keyboard();
    // From the vertical blank: port 2's joystick (and port 1's throttle when analog)
    // to the gameport.
    static void joystick();
    // Before begin: the ANALOG option.
    static void setAnalog(bool on);

    // An Amiga raw key edge, from the keyboard or a diagnostic
    // script.
    static void key(uint8_t raw, bool up);
    // The smoke's joystick buttons, added to the hardware's.
    static void setScriptButtons(uint8_t buttons);
};

#endif
