/* Copied from X-Wing src/main.cpp at 7d52e3c and adapted (docs/upstream.md). */
#include "Comanche.h"

int main(int argc, char** argv)
{
    Comanche comanche;
    if (!comanche.isRunnable()) {
        return 20; // AmigaDOS FAIL
    }
    // A runtime stop fails (WHDLoad's slave then says the game stopped); the game's own
    // exit returns 0.
    return comanche.run() ? 20 : 0;
}
