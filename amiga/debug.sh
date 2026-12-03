#!/usr/bin/env bash
# Copied from X-Wing amiga/debug.sh at 7d52e3c and adapted (docs/upstream.md).
# Source-level debug the Amiga build via FS-UAE's GDB stub.
#   ./debug.sh [path-to-kickstart] [fixture.gdb] [executable]
# The machine is AmigaXDev's shared preset (X-Wing 74cdaae, Wing Commander 2 ee235d4):
# a1200-030 (the minimum target model: 50 MHz 68030, both caches, cycle-exact) for
# AMIGA_CPU unset or 68030, a1200-040 / a1200-060 for 68040 / 68060; AMIGA_SETUP names
# another, and another AMIGA_CPU or AMIGA_SETUP=none boots the bare A1200 with that CPU.
# EXTRA_ARGS beat the preset. COM_ARGS: the Shell arguments; COM_DROP: a game file
# left out. Without a fixture: interactive gdb; `continue` runs the program.
# COM_WORKBENCH=DRAWER: an installed Comanche drawer (tools/test_release_installer.py
# --keep) started by Workbench from its Comanche.info (SYS:WBStartup), instead of the
# Shell, as X-Wing's XWING_WORKBENCH (eecf1ba): the drawer's data/ is the game directory
# and its data/Comanche the program.
# The stub serves memory reads but silently drops writes: inject inputs from C.
# Copied from Secret Weapons of the Luftwaffe's (manifest/references.tsv) and
# adapted: Shell start only.
set -uo pipefail
cd "$(dirname "$0")"
. ./env.sh
. "$FSUAE_COMMON"

GDB="${GDB:-m68k-amiga-elf-gdb}"
ROM="${1:-$KICKSTART}"
[ -f "$ROM" ] || { echo "Kickstart ROM not found: $ROM"; exit 1; }
ELF="${COM_ELF:-out/Comanche.elf}"
[ -f "$ELF" ] || { echo "build first: make"; exit 1; }
# The game directory as installed and configured (tools/dos_reference.py): the
# guest's C:\COMANCHE, the current directory of the run (local only, never committed).
SOURCE=../tmp/dos/configured/COMANCHE
[ -n "${COM_WORKBENCH:-}" ] && SOURCE="$COM_WORKBENCH/data"
[ -f "$SOURCE/COMANCHE.EXE" ] || { echo "game directory not found: $SOURCE  (make dos-configure)"; exit 1; }

# KS 3.1 sets the AGA bits in GfxBase only after SetPatch (Secret Weapons of the
# Luftwaffe's docs/amiga-lessons.md L8).
[ -f "$SETPATCH" ] || { echo "SetPatch not found: $SETPATCH"; exit 1; }
RUN="$FSUAE_RUN"; DH0="$RUN/dh0"; DH1="$RUN/dh1"; GDBHOME="$RUN/gdbhome"
mkdir -p "$DH0/c" "$DH0/s" "$DH1" "$RUN/state" "$GDBHOME"
TRIGGER=Comanche
if [ -n "${COM_WORKBENCH:-}" ]; then
  # Workbench 2.04's C: and Libs: (LoadWB); ENV: as a startup-sequence makes it. The
  # drawer's icon and data/ go to WBStartup as installed: the icon's default tool is
  # data/Comanche.
  [ -f "$WORKBENCH_ADF" ] || { echo "Workbench floppy not found: $WORKBENCH_ADF"; exit 1; }
  [ -f "$COM_WORKBENCH/Comanche.info" ] || { echo "not an installed drawer: $COM_WORKBENCH"; exit 1; }
  WB="$DH0/WBStartup"; rm -rf "$WB" "$DH1"; mkdir -p "$WB" "$DH1"
  BOOT=(--floppy_drive_0="$WORKBENCH_ADF" --hard_drive_0_priority=10)
  printf '%s\n' 'DH0:c/SetPatch QUIET' 'DF0:C/Assign C: DF0:C' 'Assign LIBS: DF0:Libs' \
    'MakeDir RAM:ENV' 'Assign ENV: RAM:ENV' 'LoadWB' 'EndCLI >NIL:' > "$DH0/s/startup-sequence"
  cp -f "$SETPATCH" "$DH0/c/SetPatch"
  cp -f "$COM_WORKBENCH/Comanche.info" "$WB/"
  rsync -a "$SOURCE/" "$WB/data/"
  # Workbench names the process after the default tool as the icon writes it (X-Wing,
  # MEASURED there).
  TRIGGER=data/Comanche
else
rm -rf "$DH0/WBStartup"; BOOT=()
# Do not simplify to `dh1:Comanche`: with the path form gdb resolves symbols
# against the wrong base and no breakpoint is ever hit (Rescue on Fractalus).
printf 'C:SetPatch QUIET\ncd dh1:\nComanche %s\n' "${COM_ARGS:-}" > "$DH0/s/startup-sequence"
cp -f "$SETPATCH" "$DH0/c/SetPatch"
rsync -a --delete "$SOURCE/" "$DH1/"
# COM_SEED_DIR: files a milestone finds beside the installation (tools/seeds.py),
# their modification times kept.
if [ -n "${COM_SEED_DIR:-}" ]; then
    for f in "$COM_SEED_DIR"/*; do [ -f "$f" ] && cp -p "$f" "$DH1/"; done
fi
# COM_DROP: a file of the game directory removed for the run (tests/amiga_stop386.py:
# no COMANCHE.EXE).
[ -n "${COM_DROP:-}" ] && rm -f "$DH1/$COM_DROP"
# The program goes on the boot volume's C:, run by name as before (run.sh): the game
# directory stays the guest's C:\COMANCHE entry for entry (its find-first scans
# count the entries).
cp -f "${3:-out/Comanche.exe}" "$DH0/c/Comanche" || exit 1
fi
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

fsuae_claim_port || exit 1
# Quiet debug run (no sound, window behind the others): fsuae_options in $FSUAE_COMMON.
KICKSTART="$ROM" AMIGA_MODEL=A1200 CPU="${CPU:-${AMIGA_CPU:-}}" DEBUG=1
CHIP_KB=2048 FAST_KB="${FAST_KB:-${FAST_MEMORY:-8192}}"
fsuae_options
FSUAE_LOG="$RUN/fsuae-dbg.log" fsuae_launch \
  --hard_drive_0="$DH0" --hard_drive_1="$DH1" ${BOOT[@]+"${BOOT[@]}"} \
  --window_width=720 --window_height=568 \
  --remote_debugger_trigger="$TRIGGER" --state_dir="$RUN/state"

for i in $(seq 1 60); do
  kill -0 "$FSUAE_PID" 2>/dev/null || { echo "FS-UAE exited early; see $RUN/fsuae-dbg.log"; exit 1; }
  lsof -nP -iTCP:"$DEBUG_PORT" -sTCP:LISTEN >/dev/null 2>&1 && break
  sleep 1
done

PREAMBLE="$RUN/connect.gdb"
printf 'set pagination off\nset confirm off\nset remotetimeout 90\ntarget remote 127.0.0.1:%s\n' \
  "$DEBUG_PORT" > "$PREAMBLE"

if [ -n "${2:-}" ]; then
  [ -f "$2" ] || { echo "fixture not found: $2"; fsuae_stop; exit 1; }
  env HOME="$GDBHOME" XDG_CACHE_HOME="$GDBHOME" \
    "$GDB" -q -l 10 -x "$PREAMBLE" -x "$2" "$ELF"
  STATUS=$?
  fsuae_stop
  exit $STATUS
fi
exec env HOME="$GDBHOME" XDG_CACHE_HOME="$GDBHOME" \
  "$GDB" -q -l 10 -x "$PREAMBLE" "$ELF"
