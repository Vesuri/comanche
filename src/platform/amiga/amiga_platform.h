/* Copied from X-Wing src/platform/amiga/amiga_platform.h at 7d52e3c and adapted (docs/upstream.md). */
#ifndef COM_AMIGA_PLATFORM_H
#define COM_AMIGA_PLATFORM_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* The Workbench start message (start.c), 0 from a Shell or the slave. */
struct WBStartup;
extern struct WBStartup *amiga_wb_startup;

/* The translated program's lifetime (platform386.c). open: dos.library,
 * the arguments (from Workbench the icon's tool types and drawer), guest
 * memory, the machine model and the PIT; 0 on failure; call it before the
 * takeover. run: from the program entry until it stops;
 * returns the plat_exit code. close: after the hand-back. */
int amiga_guest_open(void);
long amiga_guest_run(void);
void amiga_guest_close(void);

/* After a runtime stop's hand-back (Comanche.cpp): from Workbench, where no console shows
 * the stop's log line, a requester with that line (platform386.c). */
void amiga_report_stop(void);

/* An I/O window around DOS calls (Comanche.cpp); nests, no-op outside the
 * takeover. */
void amiga_io_begin(void);
void amiga_io_end(void);

/* Input (Input.cpp): an Amiga raw key edge (the keyboard or the smoke's key), the
 * smoke's held joystick buttons (the gameport's mask, added to port 2's), and the
 * joystick's mode (the ANALOG option: port 2's and port 1's pot counters). */
void amiga_key(int raw, int up);
void amiga_joystick_script(uint32_t buttons);
void amiga_joystick_analog(int on);


/* 1 for an NTSC display (60 Hz fields, NTSC clocks), from graphics'
 * DisplayFlags at Comanche's open: the mode LoadView(NULL) gives at the
 * takeover, whatever the Workbench screen's. Display, CIA timer, VGA status,
 * FM and key repeat follow it. */
extern uint8_t amiga_ntsc;
/* The screen: the game's 320x240 (the VGA model's rows, vga_view; tests/amiga_smoke386.py
 * compares all of them). */
#define AMIGA_SCREEN_ROWS 240
/* Beam line of the display's first row (Comanche.cpp's window): PAL $34, the 240 rows
 * centred in the standard 256-line window $2C-$12C; NTSC $15, the first line after the
 * vertical blank, to $104, the field's last (INFERRED from the hardware's timing: the
 * smoke runs PAL). */
#define AMIGA_TOP_LINE (amiga_ntsc ? 0x15 : 0x34)
/* The copper list's first wait: 16 lines above the window, so its moves (about 576 at 4
 * colour clocks, some 10 lines with no bitplane DMA, DERIVED) load the palette before the
 * first row. A flip at or after it restarts a list already running (amiga_display_late). */
#define AMIGA_COPPER_LINE (AMIGA_TOP_LINE - 16)

extern volatile uint32_t amiga_frames;
extern volatile uint32_t amiga_io_frames;

#ifdef __cplusplus
}
#endif

#endif
