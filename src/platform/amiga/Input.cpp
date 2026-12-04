/* Copied from X-Wing src/platform/amiga/Input.cpp at 7d52e3c and adapted (docs/upstream.md). */
#include <proto/exec.h>
#include <proto/cia.h>
#include <exec/interrupts.h>
#include <hardware/cia.h>
#include <resources/cia.h>
extern "C" {
#include "platform.h"
#include "amiga_platform.h"
}
#include "Input.h"
#include "AmigaHardware.h"

// Raw keys to PC set 1 scan codes (US positions; E0, 100h, for the grey keys:
// platform386.c sends their E0 prefix). The Amiga has no F11, F12 or Insert: Del is
// F11 and Help F12 (the right display's modes 4 and 5, (root, 1AEC5h)). The PC's
// Delete is only the right rudder, which the game also reads from keypad '.' (scan
// 53h either way: its IRQ1 handler drops the E0 prefix, (root, 033A3h)), as it reads
// the left rudder from keypad 0, the Amiga's only Insert (owner, 2026-11-30). Caps Lock reports its lock state, so both of
// its edges are a PC make and break (one toggle each).
#define E0 0x100
static const uint16_t rawToScan[0x68] = {
    /* 00 */ 0x29, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0a, 0x0b, 0x0c, 0x0d, 0x2b, 0, 0x52,
    /* 10 */ 0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17, 0x18, 0x19, 0x1a, 0x1b, 0, 0x4f, 0x50, 0x51,
    /* 20 */ 0x1e, 0x1f, 0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0, 0, 0x4b, 0x4c, 0x4d,
    /* 30 */ 0, 0x2c, 0x2d, 0x2e, 0x2f, 0x30, 0x31, 0x32, 0x33, 0x34, 0x35, 0, 0x53, 0x47, 0x48, 0x49,
    /* 40 */ 0x39, 0x0e, 0x0f, E0 | 0x1c, 0x1c, 0x01, 0x57, 0, 0, 0, 0x4a, 0,
             E0 | 0x48, E0 | 0x50, E0 | 0x4d, E0 | 0x4b,
    /* 50 */ 0x3b, 0x3c, 0x3d, 0x3e, 0x3f, 0x40, 0x41, 0x42, 0x43, 0x44, 0x45, 0x46, E0 | 0x35, 0x37, 0x4e, 0x58,
    /* 60 */ 0x2a, 0x36, 0x3a, 0x1d, 0x38, E0 | 0x38, 0, 0,
};
#define CAPS_LOCK 0x62

// PC typematic defaults: the held key repeats after 500 ms at 10.9 per
// second; fields are 1/50 s (PAL) or 1/60 s (NTSC).
#define REPEAT_DELAY_FIELDS (amiga_ntsc ? 30 : 25)
#define REPEAT_RATE_TENTHS 109
#define FIELD_TENTHS (amiga_ntsc ? 600 : 500)

extern "C" {
volatile uint32_t amiga_unmapped_keys = 0;  // raw keys with no PC scan code
}

static struct Library* ciaaBase = 0;
static bool spEnabled = false;
static uint8_t repeatKey = 0xff;
static uint16_t repeatDelay = 0;
static uint16_t repeatPhase = 0;
static bool analog = false;
static uint8_t scriptButtons = 0;

// The keyboard controller's model (platform386.c, src/runtime386/keyboard386.c) and the
// gameport's (gameport386.c).
extern "C" void amiga386_scan(uint16_t scan);
extern "C" void amiga386_joystick(const int16_t axes[4], uint8_t buttons);
extern "C" int16_t gameport_digital(int axis, int low, int high);

static void post(uint16_t scan)
{
    amiga386_scan(scan);
}

void Input::key(uint8_t raw, bool up)
{
    uint16_t scan = raw < sizeof rawToScan / sizeof rawToScan[0] ? rawToScan[raw] : 0;
    if (!scan) {
        ++amiga_unmapped_keys;
        return;
    }
    Disable();
    if (raw == CAPS_LOCK) {
        post(scan);
        post(scan | 0x80);
    } else if (up) {
        post(scan | 0x80);
        if (raw == repeatKey) {
            repeatKey = 0xff;
        }
    } else {
        post(scan);
        repeatKey = raw;
        repeatDelay = REPEAT_DELAY_FIELDS;
        repeatPhase = 0;
    }
    Enable();
}

// CIA-A serial port, read at the vertical blank (Secret Weapons of the Luftwaffe's docs/irq-plan.md I7): SP stays
// disabled in the ICR mask, so no keyboard interrupt runs; ciaa.resource's copy
// of the ICR flags shows a byte. The keyboard waits for the handshake (143 ms)
// before its next byte, so one byte per field loses none. code = ROR(~SDR, 1);
// the handshake holds SPMODE output for about 85 us (L72).
void Input::keyboard()
{
    if (!ciaaBase || !(SetICR(ciaaBase, 0) & CIAICRF_SP)) {
        return;
    }
    SetICR(ciaaBase, CIAICRF_SP);
    uint8_t code = (uint8_t)~*ciaasdrPointer;
    *ciaacraPointer |= CIACRAF_SPMODE;
    for (volatile uint16_t delay = 0; delay < 200; ++delay) {
    }
    *ciaacraPointer &= (uint8_t)~CIACRAF_SPMODE;
    code = (uint8_t)((code >> 1) | (code << 7));
    Input::key((uint8_t)(code & 0x7f), (code & 0x80) != 0);
}

bool Input::begin()
{
    repeatKey = 0xff;
    scriptButtons = 0;
    // Pot pins as inputs: POTINP reports a digital joystick's second button (pin 9,
    // L79); for an analog one, the counters start.
    *potgoPointer = analog ? 0x0001 : 0;

    ciaaBase = (struct Library*)OpenResource((CONST_STRPTR)CIAANAME);
    if (!ciaaBase) {
        return false;
    }
    // keyboard.device's SP interrupt off; a byte it left is dropped.
    spEnabled = (AbleICR(ciaaBase, 0) & CIAICRF_SP) != 0;
    AbleICR(ciaaBase, CIAICRF_SP);
    SetICR(ciaaBase, CIAICRF_SP);
    return true;
}

void Input::end()
{
    if (!ciaaBase) {
        return;
    }
    SetICR(ciaaBase, CIAICRF_SP);
    if (spEnabled) {
        AbleICR(ciaaBase, CIAICRF_SETCLR | CIAICRF_SP);
    }
    ciaaBase = 0;
}

// The joystick (step 14; docs/design.md, Input): port 2 to the PC gameport's joystick A
// (src/runtime386/gameport386.c), axes in thousandths.
// - Digital (a joystick or a CD32 pad, which reads as one: red is fire, blue pin 9):
//   JOY1DAT's directions, up and left negative as on the PC; fire (CIA-A PRA bit 7) is
//   button 1, pin 9 (POTINP bit 14) button 2. The game's Normal Joystick. Each axis's
//   position is the gameport's (gameport386.c gameport_digital): at rest the centre of
//   the shipped COMANCHE.MNU's calibration, so the stick flies without calibrating.
// - Analog (the ANALOG option): port 2's pot counters (POT1DAT: X on pin 9, Y on pin 5)
//   are joystick A's axes and port 1's Y counter (POT0DAT, pin 5) joystick B's Y, the
//   throttle; fire is button 1 and port 1's fire (PRA bit 6) button 2. A counter's 0 to
//   255 spans the axis; the game's own calibration takes the stick's range. The game's
//   Flightstick w/Throttle. The counters restart at each vertical blank.
static int16_t potAxis(uint8_t count)
{
    return (int16_t)((int32_t)count * 2000 / 255 - 1000);
}

void Input::joystick()
{
    int16_t axes[4] = {0, 0, 0, 0};
    uint8_t buttons = 0;
    uint8_t pra = *ciaapraPointer;
    if (!(pra & 0x80)) {
        buttons |= 1;
    }
    if (!analog) {
        uint16_t j = *joy1datPointer;
        bool right = j & 2, left = j & 0x200;
        bool down = ((j >> 1) ^ j) & 1, up = ((j >> 9) ^ (j >> 8)) & 1;
        axes[0] = gameport_digital(0, left, right);
        axes[1] = gameport_digital(1, up, down);
        if (!(*potinpPointer & (1 << 14))) {
            buttons |= 2;
        }
    } else {
        uint16_t p1 = *pot1datPointer, p0 = *pot0datPointer;
        axes[0] = potAxis((uint8_t)p1);
        axes[1] = potAxis((uint8_t)(p1 >> 8));
        axes[3] = potAxis((uint8_t)(p0 >> 8));
        if (!(pra & 0x40)) {
            buttons |= 2;
        }
        *potgoPointer = 0x0001;
    }
    amiga386_joystick(axes, (uint8_t)(buttons | scriptButtons));
}

void Input::setAnalog(bool on)
{
    analog = on;
}

void Input::verticalBlank()
{
    keyboard();
    joystick();

    if (repeatKey != 0xff) {
        if (repeatDelay) {
            --repeatDelay;
        } else if ((repeatPhase += REPEAT_RATE_TENTHS) >= FIELD_TENTHS) {
            repeatPhase -= FIELD_TENTHS;
            post(rawToScan[repeatKey]);
        }
    }
}

void Input::setScriptButtons(uint8_t buttons)
{
    scriptButtons = buttons;
}

extern "C" void amiga_key(int raw, int up)
{
    Input::key((uint8_t)raw, up != 0);
}

extern "C" void amiga_joystick_script(uint32_t buttons)
{
    Input::setScriptButtons((uint8_t)buttons);
}

extern "C" void amiga_joystick_analog(int on)
{
    Input::setAnalog(on != 0);
}
