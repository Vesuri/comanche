#!/bin/bash
# Source in the same shell as builds and runs; AmigaXDev's make setup installs the shared tools.
# Project values that differ from the shared defaults go before the source line.
. "${AMIGA_ENV:-$HOME/.local/share/amiga/env.sh}"
