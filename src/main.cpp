/* Copied from X-Wing src/main.cpp at 7d52e3c and adapted (docs/upstream.md). */
#include "Comanche.h"

int main(int argc, char** argv)
{
    Comanche comanche;
    if (!comanche.isRunnable()) {
        return 20; // AmigaDOS FAIL
    }
    comanche.run();
    return 0;
}
