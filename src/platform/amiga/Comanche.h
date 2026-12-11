/* Copied from X-Wing src/platform/amiga/XWing.h at 7d52e3c and adapted (docs/upstream.md). */
#ifndef _COM_H
#define _COM_H

#include <exec/interrupts.h>
#include "Util.h"

class Bitmap;
class CopperList;
struct View;
struct DisplayState;
struct plat_rect;

// The Amiga application (Secret Weapons of the Luftwaffe's docs/amiga-arch.md Lifecycle): everything that can
// fail is opened before the takeover; then the machine is taken from the OS
// (AGA copper display, the VERTB vector, the keyboard), the translated program
// runs to its exit, and the machine is handed back. Disk access inside the
// takeover goes through I/O windows (L7).
class Comanche {
public:
    Comanche();
    ~Comanche();

    bool isRunnable() const { return runnable; }
    // The program until it ends; true after a runtime stop (not the game's own exit).
    bool run();

    // Called from the VERTB vector (interrupt context, 50 Hz PAL).
    void verticalBlank();
    // Called from the SOFTINT vector after each vertical blank (the field task).
    void field();

    // DOS calls between these get the OS's interrupts and multitasking back;
    // the display stays. Nest; no-ops outside the takeover.
    void beginIO();
    void endIO();

    void setPalette(const uint8_t* dac);
    void present(const uint8_t* frame, const struct plat_rect* rects, int32_t n);

    // The display and I/O windows (set by the constructor); the VERTB
    // handler's owner (set at the takeover).
    static Comanche* application;
    static Comanche* active;

private:
    void takeOver();
    void handBack();
    void takeVectors();
    void restoreVectors();
    uint16_t restoreStatus() const;

    uint16_t beginDisplayUpdate();
    void finishDisplayUpdate(uint16_t back);
    uint32_t buildPalette(uint16_t back);
    DisplayState* display;
    struct View* oldActiView;
    struct View* handBackView;
    uint16_t handBackDMAChannels;
    uint32_t* oldCopperList;
    struct IntVector oldVerticalBlankVector;
    struct IntVector oldCopperVector;
    struct IntVector oldSoftwareVector;
    uint16_t oldEnabledDMAChannels;
    uint16_t oldEnabledInterrupts;
    uint8_t oldLedFilter;
    bool filterWasOff;
    uint16_t ioDepth;
    bool guestOpen;
    bool vectorTaken;
    bool runnable;
};

#endif
