#!/bin/bash
# The direct start (make test-release-workbench): real Installer 43 installs the package
# (tools/test_release_installer.py fresh --keep), then Workbench starts the installed
# Comanche.info (default tool data/Comanche) on the 68030 model with 8 MiB Fast, and the
# release image must run the game 600 fields from its data/ drawer (amiga/workbench.gdb).
# After X-Wing's make test-release-workbench at eecf1ba. The emulator runs in its own
# run directory (.run-workbench), stopped by its own PID (amiga/debug.sh).
# --sabotage: the release image built with PLANT_WB_DIR (the icon's drawer taken for the
# game's, as before the fix: the default tool is data/Comanche) must fail.
set -uo pipefail
cd "$(dirname "$0")/.."
. amiga/env.sh >/dev/null
INSTALLED=tmp/release-installed
EXE=amiga/out/Comanche-release.exe
ELF=build/amiga-release/out/Comanche.elf
if [ "${1:-}" = --sabotage ]; then
    PLANT=build/amiga-plant/wb_dir
    mkdir -p "$PLANT"
    [ -e "$PLANT/Makefile" ] || ln -s "$PWD/amiga/Makefile" "$PLANT/Makefile"
    make -s -C "$PLANT" REPO=../../.. RELEASE=1 EXTRA_CCFLAGS=-DPLANT_WB_DIR >/dev/null || exit 1
    elf2hunk "$PLANT/out/Comanche.elf" "$PLANT/out/Comanche-release.exe" -s >/dev/null || exit 1
    python3 tools/hunk_relocs.py "$PLANT/out/Comanche-release.exe" >/dev/null || exit 1
    EXE="$PLANT/out/Comanche-release.exe"; ELF="$PLANT/out/Comanche.elf"; INSTALLED=tmp/release-installed-plant
fi
mkdir -p "$INSTALLED"
COM_RELEASE_EXE="$EXE" python3 tools/test_release_installer.py fresh --keep "$INSTALLED/Comanche" || exit 1
( cd amiga && FSUAE_RUN=.run-workbench AMIGA_CPU=68030 FAST_KB=8192 \
    COM_WORKBENCH="../$INSTALLED/Comanche" COM_ELF="../$ELF" \
    ./debug.sh "" workbench.gdb ) > "$INSTALLED/gdb.log" 2>&1
grep '^COM_WORKBENCH_FIELDS' "$INSTALLED/gdb.log"
if grep -q '^COM_WORKBENCH_OK$' "$INSTALLED/gdb.log"; then
    if [ "${1:-}" = --sabotage ]; then
        echo "SABOTAGE FAIL workbench: PLANT_WB_DIR MISSED"; exit 1
    fi
    echo "WORKBENCH PASS"
else
    tail -n 5 "$INSTALLED/gdb.log"
    if [ "${1:-}" = --sabotage ]; then
        echo "SABOTAGE PASS workbench: PLANT_WB_DIR caught"; exit 0
    fi
    echo "WORKBENCH FAIL: $INSTALLED/gdb.log"
    exit 1
fi
