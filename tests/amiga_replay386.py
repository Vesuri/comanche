#!/usr/bin/env python3
"""Gate 5 on the target model: the generated root program and Comanche's runtime on the
68030 model (FS-UAE, AmigaXDev's a1200-030 preset), replaying a host reference, against that
reference at the milestone's last snapshot.

Written for this project after X-Wing's tests/amiga_replay.py (pinned in
manifest/references.tsv): the same image-and-fixture shape, on the 386 contract.

The image (amiga/Makefile replay386: src/platform/amiga/replay386.c, src/runtime386,
build/gen/root386.s) starts from the runtime's DOS loader (src/runtime386/load386.c), as
tests/host386.py --boot does, and replays the reference's interrupts and port reads
(src/runtime386/replay386.c). The replay blob is written here into the run's boot volume
(amiga/.run/dh0/replay/); it stays out of the repository. A gdb fixture breaks at the milestone's snapshot site on
its last visit and dumps guest RAM, the state block, the VGA planes and the DAC, with
the live guest registers and the service-history hash (rt_service_hash, FNV-1a over
every service event). Checked against the reference, as the host run checks:
- the service count and hash against the reference's service log;
- the registers and EIP, RAM (but the VGA window), the VGA planes and the DAC at the
  snapshot (tests/host386.py compare_snapshot over the dumps).
A runtime stop (replay386_done from plat_exit) or no snapshot fails.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import host386 as H  # noqa: E402
import uc as U  # noqa: E402

REPO = H.REPO
AMIGA = REPO / "amiga"
ELF = AMIGA / "out/Comanche386.elf"
DH0 = AMIGA / ".run/dh0"
OUT = REPO / "tmp/amiga-replay386"
# The replay blob (m04-attract-external's: 10.7 MB of interrupts and port reads) does not
# fit the target's 8 MB Fast RAM beside the 4 MiB guest: a Zorro III board holds it, on
# top of the preset (as X-Wing's replay). The game itself needs no more than the target.
EXTRA_MEMORY = "--zorro_iii_memory=65536"


def int_dead() -> dict[tuple[str, int], int]:
    """build/gen/int-dead.csv (translator/prog386.py, step 16f): each int site's status
    flags dead after it, by the service event's offset (svc at the int, svc_ret past it)."""
    import csv
    out = {}
    for r in csv.DictReader((H.REPO / "build/gen/int-dead.csv").open()):
        off, dead = int(r["offset"], 16), int(r["dead"], 16)
        out["svc", off], out["svc_ret", off + int(r["size"])] = dead, dead
    return out


def service_hash(ref: H.Reference, n: int) -> int:
    """src/runtime386/machine386.c rt_service: FNV-1a over the first n events, the FLAGS
    word without the int's dead status flags (stale in the port's, int_dead)."""
    names = ("ax", "bx", "cx", "dx", "si", "di", "bp", "sp", "ds", "es", "ss")
    dead = int_dead()
    h = 2166136261
    for (kind, vec, regs, _), site in list(zip(ref.services, ref.service_offsets))[:n]:
        h = ((h ^ (kind == "svc_ret")) * 16777619) & 0xFFFFFFFF
        flags = regs["flags"] & ~dead.get((kind, site), 0) & 0xFFFF
        for w in [regs[x] for x in names] + [flags, vec]:
            h = ((h ^ (w & 0xFF)) * 16777619) & 0xFFFFFFFF
            h = ((h ^ (w >> 8)) * 16777619) & 0xFFFFFFFF
    return h


def services_before(ref: H.Reference, name: str) -> int:
    """The reference's service events logged before its snapshot `name`."""
    import csv
    import gzip
    n = 0
    with gzip.open(ref.trace / "events.csv.gz", "rt") as f:
        for row in csv.DictReader(f):
            if row["kind"] in ("svc", "svc_ret") and row["module"] != "-":
                n += 1
            elif row["kind"] == "snapshot" and row["detail"].split()[0] == name:
                return n
    raise SystemExit(f"AMIGA386 FAIL: no snapshot {name} in the reference")


def state_bytes(st: dict) -> int:
    return (st["STATE_SIZE"] + 15) & ~15


def prepare(ms: str) -> H.Host:
    """The image's one input file, the replay blob; the runtime's DOS loader builds the
    entry state from COMANCHE.EXE (checked against m01-boot-0 by tests/host386.py --boot)."""
    h = H.Host(H.Reference(ms), False)
    d = DH0 / "replay"
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    (d / "replay.bin").write_bytes(h.replay_blob())
    return h


def fixture(ms: str, h: H.Host, out: Path) -> Path:
    trig = H.triggers(ms)
    sites = {t[1] for t in trig}
    if len(sites) != 1:
        raise SystemExit(f"AMIGA386 FAIL {ms}: snapshots at more than one site")
    visits = sum(t[2] for t in trig)
    site = trig[-1][1]
    sb = state_bytes(h.st)
    text = f"""set $guest = 0
break replay386_done
commands
  silent
  printf "COM_REPLAY_STOP %d %s\\n", *(int *)($sp + 4), replay386_log
  quit 1
end
break *R_{site:05X}
ignore 2 {visits - 1}
commands
  silent
  set $guest = (unsigned int)replay386_guest
  printf "COM_GUEST %08x\\n", $guest
  printf "COM_REGS %08x %08x %08x %08x %08x %08x %08x %08x\\n", $d0, $d1, $d2, $d3, $d4, $d5, $a4, $a5
  printf "COM_SVC %u %08x\\n", rt_services, rt_service_hash
  set $planes = (unsigned int)&vga_planes
  set $dac = (unsigned int)&vga_dac
  printf "COM_AT %08x %08x\\n", $planes, $dac
  dump binary memory {out}/ram.bin $guest $guest+{H.GUEST_BYTES:#x}
  dump binary memory {out}/state.bin $guest-{sb:#x} $guest
  dump binary memory {out}/planes.bin $planes $planes+0x40000
  dump binary memory {out}/dac.bin $dac $dac+768
  dump binary memory {out}/flag-masks.bin &rt_flag_masks ((char *)&rt_flag_masks)+512
  printf "COM_REPLAY_SNAP\\n"
  quit 0
end
continue
"""
    path = out / "replay.gdb"
    path.write_text(text)
    return path


def compare(ms: str, h: H.Host, out: Path, log: str) -> list[str]:
    """The dumps through tests/host386.py's own snapshot comparison."""
    m = re.search(r"^COM_GUEST ([0-9a-f]{8})", log, re.M)
    regs = re.search(r"^COM_REGS ((?:[0-9a-f]{8} ?){8})", log, re.M)
    svc = re.search(r"^COM_SVC (\d+) ([0-9a-f]{8})", log, re.M)
    if not (m and regs and svc and "COM_REPLAY_SNAP" in log):
        return ["no snapshot dump"]
    guest = int(m.group(1), 16)
    problems = []
    n, got = int(svc.group(1)), int(svc.group(2), 16)
    name = H.triggers(ms)[-1][0]
    expected = services_before(h.ref, name)
    if n != expected:
        problems.append(f"{n} service events at the snapshot (reference {expected})")
    want = service_hash(h.ref, n)
    if got != want:
        problems.append(f"service hash {got:08x} after {n} events (reference {want:08x})")
    e, st = h.e, h.st
    sb = state_bytes(st)
    state = bytearray((out / "state.bin").read_bytes())
    for s in ("ES", "CS", "SS", "DS", "FS", "GS"):
        at = sb + st[f"G_{s}H"]
        lin = (int.from_bytes(state[at:at + 4], "big") - guest) & 0xFFFFFFFF
        state[at:at + 4] = ((lin + H.GUEST) & 0xFFFFFFFF).to_bytes(4, "big")
    e.write(H.GUEST - sb, bytes(state))
    ram = (out / "ram.bin").read_bytes()
    e.write(H.GUEST, ram)
    # DOSBox-X's own areas, which the loader leaves zero: compared where the run wrote them
    # (no write tracking here; tests/host386.py --boot's read watch covers the reads)
    h.boot = True
    h.own_written = {a for lo, hi, _ in h.own for a in range(lo, hi + 1) if ram[a]}
    e.write(h.elf.sym("vga_planes"), (out / "planes.bin").read_bytes())
    e.write(h.elf.sym("vga_dac"), (out / "dac.bin").read_bytes())
    if (out / "flag-masks.bin").exists():   # sync images; a live one keeps none
        e.write(h.elf.sym("rt_flag_masks"), (out / "flag-masks.bin").read_bytes())
    for reg, v in zip(("d0", "d1", "d2", "d3", "d4", "d5", "a4", "a5"), regs.group(1).split()):
        e.reg_write(U.M68K[reg], int(v, 16))
    return problems + h.compare_snapshot(name)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("milestone", nargs="?", default="m04-attract-external")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--limit", type=float, default=3600, help="seconds for the model run")
    ap.add_argument("--image", type=Path, default=ELF.with_suffix(""),
                    help="the image's path without .elf/.exe (a planted one: no build)")
    args = ap.parse_args()
    ms = args.milestone
    env = dict(os.environ)
    elf, exe = args.image.with_suffix(".elf"), args.image.with_suffix(".exe")
    if not args.no_build and args.image == ELF.with_suffix(""):
        for cmd in ("make -s gen386", "make -s -C amiga replay386"):
            r = subprocess.run(["bash", "-c", f". amiga/env.sh >/dev/null && {cmd}"], cwd=REPO,
                               capture_output=True, text=True)
            if r.returncode:
                print(r.stdout[-2000:] + r.stderr[-2000:])
                print(f"AMIGA386 FAIL {ms}: the build failed")
                return 1
    h = prepare(ms)
    out = OUT / ms
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    gdb = fixture(ms, h, out)
    # AmigaXDev's a1200-030 preset (amiga/debug.sh): 2 MB Chip, 8 MB Fast, and the replay's
    # Zorro III board
    env.update(AMIGA_CPU="68030", COM_ELF=str(elf), EXTRA_ARGS=EXTRA_MEMORY)
    for k in ("AMIGA_SETUP", "FAST_KB", "FAST_MEMORY"):
        env.pop(k, None)
    t0 = time.monotonic()
    # gdb reads no terminal: a failing fixture command ends its script and gdb then
    # quits at end of input instead of waiting at a prompt.
    p = subprocess.Popen(["bash", str(AMIGA / "debug.sh"), "", str(gdb), str(exe)], cwd=AMIGA,
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, env=env)
    try:
        log, _ = p.communicate(timeout=args.limit)
        timed_out = False
    except subprocess.TimeoutExpired:
        # stop this project's recorded emulator (FSUAE_COMMON); gdb then loses its target
        subprocess.run(["bash", "-c", '. ./env.sh >/dev/null && . "$FSUAE_COMMON" && '
                        'fsuae_stop_previous'], cwd=AMIGA)
        log, _ = p.communicate()
        timed_out = True
    dt = time.monotonic() - t0
    (out / "run.log").write_text(log)
    if timed_out:
        print(f"AMIGA386 FAIL {ms}: no result in {args.limit:.0f} s; {out / 'run.log'}")
        return 1
    stop = re.search(r"^COM_REPLAY_STOP (-?\d+) ?(.*)$", log, re.M)
    if stop:
        print(f"AMIGA386 FAIL {ms}: the runtime stopped (exit {stop.group(1)}): {stop.group(2)}; "
              f"{out / 'run.log'}")
        return 1
    problems = compare(ms, h, out, log)
    print(f"68030 model run: {dt:.0f} s")
    if problems:
        print(f"AMIGA386 FAIL {ms}: " + "; ".join(problems[:8]))
        return 1
    print(f"AMIGA386 PASS {ms}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
