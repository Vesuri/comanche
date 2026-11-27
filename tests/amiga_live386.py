#!/usr/bin/env python3
"""Step 12 on the target model: the generated root program and the live runtime
(amiga/Makefile live386: src/platform/amiga/live386.c, src/runtime386 with RT_LIVE,
build/gen/root386.s) on the 68030 model (FS-UAE, AmigaXDev's a1200-030 preset), without
the reference.

Nothing is replayed. The runtime's DOS loader starts the game from COMANCHE.EXE; the
CIA-B timers are the clock (PIT channel 0 at the divisor the game programs, the Sound
Blaster block's end as a one-shot), and the next poll point takes their interrupts
through the PIC model (machine386.c). A gdb fixture breaks at the milestone's snapshot
site on its first visit once the runtime has taken as many IRQ0 periods and IRQ 7 block
ends as the reference had at its last snapshot (m02-logo-1: 142 and 10): the sound
driver's progress fixes the stage. The site's Nth visit, the replay's stop, came at a
different moment of the game under a real-time clock (790 to 5,553 periods by it in two
runs), and the IRQ0 count alone comes before the first block's end (157 periods, no IRQ
7: the 68030 loads in more PIT time; MEASURED). Without the block ends it stops at 8
times the IRQ0 count, so that a run whose sound never ends a block fails on it. The fixture
dumps what tests/host386.py compares. The run passes when it reaches that visit with:
- no runtime stop (live386_done from plat_exit) and no fixture failure;
- every IRQ0 period the CIA posted counted by the runtime, and taken but those still
  held (at most 2);
- at least one IRQ 7 taken, and every block end requested taken but one still held;
- no other IRQ taken;
- the PIT channel 0 divisor the CIA runs equal to the one the game programs in the
  reference (its port 40h writes).
The state at the snapshot is compared with the reference's and the differences are
reported, not failed, as tests/host386_live.py: the live clock need not reproduce the
reference's interrupts at the same instructions. Written for this project after
tests/amiga_replay386.py.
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
import amiga_replay386 as R  # noqa: E402
import host386 as H  # noqa: E402
import host386_live as L  # noqa: E402

REPO = H.REPO
AMIGA = REPO / "amiga"
IMAGE = AMIGA / "out/Comanche386-live"
OUT = REPO / "tmp/amiga-live386"
# The stop without the reference's block ends, at this many times its IRQ0 count: a run
# whose sound never ends a block still reaches the site and fails on it, not on time.
FALLBACK = 8


def reference_irqs(ref: H.Reference, name: str) -> tuple[int, int]:
    """The IRQ0 and IRQ 7 deliveries (vectors 08h, 0Fh) the reference logged before its
    snapshot `name`."""
    import csv
    import gzip
    n = {"08": 0, "0f": 0}
    with gzip.open(ref.trace / "events.csv.gz", "rt") as f:
        for row in csv.DictReader(f):
            v = row["detail"].split()[:1]
            if row["kind"] == "irq" and v and v[0] in n:
                n[v[0]] += 1
            elif row["kind"] == "snapshot" and row["detail"].split()[0] == name:
                return n["08"], n["0f"]
    raise SystemExit(f"AMIGA-LIVE386 FAIL: no snapshot {name} in the reference")


def fixture(ms: str, h: H.Host, out: Path) -> Path:
    trig = H.triggers(ms)
    if len({t[1] for t in trig}) != 1:
        raise SystemExit(f"AMIGA-LIVE386 FAIL {ms}: snapshots at more than one site")
    site = trig[-1][1]
    ticks, blocks = reference_irqs(h.ref, trig[-1][0])
    sb = R.state_bytes(h.st)
    counters = "\n".join(
        f'  printf "COM_{name.upper()} ' + " ".join(["%u"] * 8) + '\\n", '
        + ", ".join(f"{name}[{i}]" for i in range(8))
        for name in ("rt_irq_taken", "rt_irq_requested"))
    text = f"""set $guest = 0
break live386_done
commands
  silent
  printf "COM_LIVE_STOP %d %s\\n", *(int *)($sp + 4), live386_log
  quit 1
end
break *R_{site:05X} if rt_irq_taken[0] >= {ticks} && (rt_irq_taken[7] >= {blocks} || rt_irq_taken[0] >= {ticks * FALLBACK})
commands
  silent
  set $guest = (unsigned int)live386_guest
  printf "COM_GUEST %08x\\n", $guest
  printf "COM_REGS %08x %08x %08x %08x %08x %08x %08x %08x\\n", $d0, $d1, $d2, $d3, $d4, $d5, $a4, $a5
  printf "COM_SVC %u %08x\\n", rt_services, rt_service_hash
{counters}
  printf "COM_CLOCK %u %u %u\\n", pit_divisor, live386_posted, live386_alarms
  set $planes = (unsigned int)&vga_planes
  set $dac = (unsigned int)&vga_dac
  dump binary memory {out}/ram.bin $guest $guest+{H.GUEST_BYTES:#x}
  dump binary memory {out}/state.bin $guest-{sb:#x} $guest
  dump binary memory {out}/planes.bin $planes $planes+0x40000
  dump binary memory {out}/dac.bin $dac $dac+768
  printf "COM_REPLAY_SNAP\\n"
  quit 0
end
continue
"""
    path = out / "live.gdb"
    path.write_text(text)
    return path


def numbers(log: str, tag: str) -> list[int] | None:
    m = re.search(rf"^COM_{tag} ([\d ]+)$", log, re.M)
    return [int(x) for x in m.group(1).split()] if m else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("milestone", nargs="?", default="m04-attract-external")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--limit", type=float, default=3600, help="seconds for the model run")
    ap.add_argument("--image", type=Path, default=IMAGE,
                    help="the image's path without .elf/.exe (a planted one: no build)")
    args = ap.parse_args()
    ms = args.milestone
    elf, exe = args.image.with_suffix(".elf"), args.image.with_suffix(".exe")
    if not args.no_build and args.image == IMAGE:
        for cmd in ("make -s gen386", "make -s -C amiga live386"):
            r = subprocess.run(["bash", "-c", f". amiga/env.sh >/dev/null && {cmd}"], cwd=REPO,
                               capture_output=True, text=True)
            if r.returncode:
                print(r.stdout[-2000:] + r.stderr[-2000:])
                print(f"AMIGA-LIVE386 FAIL {ms}: the build failed")
                return 1
    h = H.Host(H.Reference(ms), False)
    out = OUT / ms
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    gdb = fixture(ms, h, out)
    # AmigaXDev's a1200-030 preset (amiga/debug.sh): 2 MB Chip, 8 MB Fast; nothing extra
    env = dict(os.environ)
    env.update(AMIGA_CPU="68030", COM_ELF=str(elf))
    for k in ("AMIGA_SETUP", "FAST_KB", "FAST_MEMORY", "EXTRA_ARGS"):
        env.pop(k, None)
    t0 = time.monotonic()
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
        print(f"AMIGA-LIVE386 FAIL {ms}: no result in {args.limit:.0f} s; {out / 'run.log'}")
        return 1
    stop = re.search(r"^COM_LIVE_STOP (-?\d+) ?(.*)$", log, re.M)
    if stop:
        print(f"AMIGA-LIVE386 FAIL {ms}: the runtime stopped (exit {stop.group(1)}): "
              f"{stop.group(2)}; {out / 'run.log'}")
        return 1
    taken, asked, clock = (numbers(log, t) for t in ("RT_IRQ_TAKEN", "RT_IRQ_REQUESTED", "CLOCK"))
    if not (taken and asked and clock and "COM_REPLAY_SNAP" in log):
        print(f"AMIGA-LIVE386 FAIL {ms}: no snapshot dump; {out / 'run.log'}")
        return 1
    divisor, posted, alarms = clock
    print(f"68030 model run: {dt:.0f} s; IRQ0 posted {posted}, requested {asked[0]}, taken {taken[0]}; "
          f"IRQ 7 requested {asked[7]}, taken {taken[7]}; one-shot alarms {alarms}")
    diffs = [d for d in R.compare(ms, h, out, log) if "service" not in d]
    print(f"snapshot {H.triggers(ms)[-1][0]} against the reference: {'; '.join(diffs[:8]) or 'equal'}")
    want = L.reference_divisor(h.ref)
    print(f"PIT channel 0 divisor {divisor} (the reference's {want})")
    problems = []
    if divisor != want:
        problems.append(f"PIT channel 0: divisor {divisor}, the reference's {want}")
    if posted != asked[0]:
        problems.append(f"IRQ0: the CIA posted {posted} periods, the runtime counted {asked[0]}")
    if not 0 <= asked[0] - taken[0] <= 2:
        problems.append(f"IRQ0: {asked[0] - taken[0]} posted periods not taken")
    if taken[7] == 0:
        problems.append("no IRQ 7 taken")
    if not 0 <= asked[7] - taken[7] <= 1:
        problems.append(f"IRQ 7: {asked[7] - taken[7]} block ends requested and not taken")
    if any(taken[i] for i in range(1, 7)):
        problems.append(f"an IRQ the PIC model should never raise: {taken}")
    if problems:
        print(f"AMIGA-LIVE386 FAIL {ms}: {'; '.join(problems)}")
        return 1
    print(f"AMIGA-LIVE386 PASS {ms}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
