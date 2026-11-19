#!/bin/bash
# Adapted from Secret Weapons of the Luftwaffe amiga/cost_probe.sh at b6fbf17: the memory-
# contract probe (tools/contract_probe.py) on named machines, read back through gdb.
# Usage: amiga/contract_probe.sh [AMIGA_SETUP...]   (default: a1200-030 a1200-060)
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
. amiga/env.sh
machines=("$@")
[ ${#machines[@]} -gt 0 ] || machines=(a1200-030 a1200-060)
RUN=$(mktemp -d "$ROOT/tmp/contract-probe.XXXXXX")
python3 tools/contract_probe.py "$RUN"
vasmm68k_mot -m68020 -Felf -quiet -x -no-opt -o "$RUN/probe.o" "$RUN/probe.s"
m68k-amiga-elf-gcc -m68020 -nostdlib -Wl,--emit-relocs,-Ttext=0 -o "$RUN/probe.elf" "$RUN/probe.o"
elf2hunk "$RUN/probe.elf" "$RUN/ContractProbe" >/dev/null
echo "Probe artifacts: $RUN"
for machine in "${machines[@]}"; do
    M="$RUN/$machine"
    mkdir -p "$M/dh0/c" "$M/dh0/s" "$M/dh1" "$M/gdbhome" "$M/state"
    cp "$RUN/ContractProbe" "$M/dh1/"
    cp "$SETPATCH" "$M/dh0/c/SetPatch"
    printf 'C:SetPatch QUIET\ncd dh1:\nContractProbe\n' > "$M/dh0/s/startup-sequence"
    (
        export FSUAE_RUN="${M#"$ROOT/"}/emulator" FSUAE_CLAIM_STRICT=1
        AMIGA_SETUP=$machine DEBUG=1 WARP=0 NTSC=0   # warp decouples the TOD counter from CPU time
        . "$FSUAE_COMMON"
        trap fsuae_stop EXIT
        fsuae_claim_port >/dev/null
        fsuae_options
        fsuae_launch --hard_drive_0="$M/dh0" --hard_drive_1="$M/dh1" \
            --remote_debugger_trigger=ContractProbe --state_dir="$M/state" >/dev/null
        for i in $(seq 1 60); do
            kill -0 "$FSUAE_PID"
            if lsof -nP -iTCP:"$DEBUG_PORT" -sTCP:LISTEN >/dev/null 2>&1; then break; fi
            sleep 1
        done
        cat > "$M/probe.gdb" <<GDB
set pagination off
set confirm off
set remotetimeout 600
target remote 127.0.0.1:$DEBUG_PORT
break probe_done
continue
echo CONTRACT_PROBE_DONE\n
x/24wx &results
detach
quit
GDB
        env HOME="$M/gdbhome" XDG_CACHE_HOME="$M/gdbhome" \
            m68k-amiga-elf-gdb -q -batch -x "$M/probe.gdb" "$RUN/probe.elf" > "$M/gdb.log" 2>&1
        grep -q CONTRACT_PROBE_DONE "$M/gdb.log"
    )
    grep -A99 CONTRACT_PROBE_DONE "$M/gdb.log" | grep '^0x' > "$M/results.txt"
    python3 tools/contract_probe.py "$RUN" --report "$M/results.txt" --machine "$machine"
done
