#!/usr/bin/env bash
# Copied from X-Wing amiga/run.sh at 7d52e3c and adapted (docs/upstream.md).
# Boot the Amiga build on the A1200 chipset. Left mouse button quits.
#   ./run.sh [path-to-kickstart-rom]
# Run a different binary with $COM_EXE, arguments with $COM_ARGS; extra fs-uae args via $EXTRA_ARGS (they win);
# The machine is AmigaXDev's shared preset, as in debug.sh: a1200-030 (the minimum target
# model) for AMIGA_CPU unset or 68030, a1200-040 / a1200-060 for 68040 / 68060; AMIGA_SETUP
# names another, AMIGA_SETUP=none or another AMIGA_CPU the bare A1200. DEBUG=1 adds the gdb stub.
set -euo pipefail
cd "$(dirname "$0")"
. ./env.sh
# INSTANCE=name (default: default) runs another emulator beside the first (Downwell's
# amiga/run.sh at dbce8104). Each instance has its own pidfile, disks, state and gdb
# port, so a run.sh stops only its own instance's previous emulator, never the
# harnesses' (debug.sh and the tests use .run itself).
INSTANCE="${INSTANCE:-default}"
case "$INSTANCE" in ""|*[!a-zA-Z0-9_-]*) echo "INSTANCE must be a plain name"; exit 1 ;; esac
export FSUAE_RUN=".run/instances/$INSTANCE"
# Default gdb port: per instance, outside the range the harnesses derive from this
# directory. An explicit $DEBUG_PORT still wins.
[ -n "${DEBUG_PORT:-}" ] || { export DEBUG_PORT=$(( 2745 + $(printf '%s' "$PWD/$INSTANCE" | cksum | cut -d' ' -f1) % 400 )); export FSUAE_PORT_PINNED=0; }
. "$FSUAE_COMMON"

ROM="${1:-$KICKSTART}"
EXE="${COM_EXE:-out/Comanche.exe}"
# The game directory as installed and configured (tools/dos_reference.py): the
# guest's C:\COMANCHE, the current directory of the run.
GAME=../tmp/dos/configured/COMANCHE
[ -f "$ROM" ] || { echo "Kickstart ROM not found: $ROM"; exit 1; }
[ -f "$EXE" ] || { echo "not found: $EXE  (build first: make)"; exit 1; }
[ -f "$GAME/COMANCHE.EXE" ] || { echo "game directory not found: $GAME  (make dos-configure)"; exit 1; }

# KS 3.1 sets the AGA bits in GfxBase only after SetPatch (Secret Weapons of the Luftwaffe's docs/amiga-lessons.md L8).
[ -f "$SETPATCH" ] || { echo "SetPatch not found: $SETPATCH"; exit 1; }
RUN="$FSUAE_RUN"; DH0="$RUN/dh0"; DH1="$RUN/dh1"
mkdir -p "$DH0/c" "$DH0/s" "$DH1" "$RUN/state"
# The `cd` form is load-bearing for the GDB harnesses; keep both scripts alike.
printf 'C:SetPatch QUIET\ncd dh1:\nComanche %s\n' "${COM_ARGS:-}" > "$DH0/s/startup-sequence"
cp -f "$SETPATCH" "$DH0/c/SetPatch"
rsync -a --delete "$GAME/" "$DH1/"
# The program goes on the boot volume's C:, run by name as before: the game
# directory stays the guest's C:\COMANCHE entry for entry (its find-first scans
# count the entries).
cp -f "$EXE" "$DH0/c/Comanche"
# A resumed .uss saved by a halted GDB session makes any build look frozen.
rm -f "$RUN"/state/*.uss

case "${AMIGA_SETUP:-}" in
  none) unset AMIGA_SETUP ;;
  "") case "${AMIGA_CPU:-68030}" in
        68040) AMIGA_SETUP=a1200-040 ;;
        68060) AMIGA_SETUP=a1200-060 ;;
        68030) AMIGA_SETUP=a1200-030 ;;
      esac
      [ -n "${AMIGA_SETUP:-}" ] && export AMIGA_SETUP ;;
esac

fsuae_prepare
# Model, memory, sound and window: fsuae_options in $FSUAE_COMMON.
KICKSTART="$ROM" AMIGA_MODEL=A1200 CPU="${CPU:-${AMIGA_CPU:-}}"
CHIP_KB=2048 FAST_KB="${FAST_KB:-${FAST_MEMORY:-8192}}"
fsuae_options
fsuae_exec \
  --hard_drive_0="$DH0" --hard_drive_1="$DH1" \
  --joystick_port_0=mouse --joystick_port_1=nothing \
  --window_width=720 --window_height=568 --state_dir="$RUN/state"
