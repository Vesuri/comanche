#!/usr/bin/env python3
"""Step 12, the live host run: the generated root program and the live runtime
(build/host386-live/comanche386.elf, `make host386-live`, RT_LIVE) on Unicorn's 68020,
without the reference.

Nothing is replayed. The runtime's DOS loader starts the game from COMANCHE.EXE (its
state checked against m01-boot-0, as `tests/host386.py --boot`). Every port read is
answered by the models at the host's deterministic clock (src/platform/host/host386.c:
2/3 of a PIT tick per poll visit and per port read, the reference's measured rate), 3DAh
by the CRTC's timing (vga386.c vga_status_at). The clock posts IRQ0 at the rate the game
programs and IRQ 7 at a Sound Blaster block's end, and the next poll point takes them
through the PIC model (machine386.c). The run passes when it reaches the milestone's last
snapshot site visit with:
- no runtime stop, no harness failure, no access to the VGA window;
- every IRQ0 period the clock posted taken but those still held at the end (at most 2);
- at least one IRQ 7 taken (the game's sound blocks play and end), and every block's end
  requested taken but one still held (the IRQ 7 handler's EOI is non-specific, 20h; the
  IRQ0 handler's specific, 60h, MEASURED);
- no other IRQ taken;
- the PIT channel 0 divisor the platform was given equal to the one the game programs in
  the reference (its port 40h writes, the reference's ports.csv);
- set_flags_word re-arming G_IRQ when it sets IF, checked on a fresh image first: with IF
  clear rt_poll_c asks nothing (rearm_problems).

At the milestone's snapshots the state is compared with the reference's and the
differences are reported, not failed: the live timing need not reproduce the reference's
interrupts at the same instructions. Written for this project after tests/host386.py.
"""

from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import host386 as H  # noqa: E402

ELF = H.REPO / "build/host386-live/comanche386.elf"


class LiveHost(H.Host):
    def __init__(self, ref, verbose, elf):
        super().__init__(ref, verbose, elf)
        self.boot = True
        self.native = {"plat_now", "plat_alarm", "plat_vga_status_at"}     # host386.c's clock
        self.differences: dict[str, list[str]] = {}
        self.divisor = 0x10000

    def platform(self, name: str) -> None:
        if name == "plat_timer_rate":
            self.divisor = self.arg(0)
            self.e.write(self.elf.sym("host_divisor"), struct.pack(">I", self.arg(0)))
            self.e.write(self.elf.sym("host_rate_set"), struct.pack(">I", 1))
            if self.verbose:
                print(f"PIT channel 0 divisor {self.arg(0)}", flush=True)
            return
        super().platform(name)

    def service(self) -> None:
        self.svc_at += 1                        # counted, not compared: nothing is replayed

    def compare_snapshot(self, name: str) -> list[str]:
        self.differences[name] = super().compare_snapshot(name)
        return []                               # reported below, never failed

    def counters(self) -> tuple[list[int], list[int], int]:
        taken = list(struct.unpack(">8I", self.e.read(self.elf.sym("rt_irq_taken"), 32)))
        asked = list(struct.unpack(">8I", self.e.read(self.elf.sym("rt_irq_requested"), 32)))
        return taken, asked, self.u32(self.elf.sym("host_irq0_posted"))


def rearm_problems(h: H.Host) -> list[str]:
    """machine386.c's poll contract on a C path no run is sure to reach: with IF clear
    rt_poll_c asks nothing, so set_flags_word with IF set re-arms G_IRQ (X-Wing's
    tests/host_run.py rearm_problems). On a fresh image, before any run."""
    e, problems = h.e, []
    ret = h.elf.sym("plat_exit")                # the stop address, never executed
    e.write(h.elf.sym("rt_guest"), struct.pack(">I", H.GUEST))
    irq = H.GUEST + h.st["G_IRQ"]
    for flags in (0x0002, 0x0202):
        e.write(irq, b"\0")
        e.write(H.STACK_TOP - 8, struct.pack(">II", ret, flags))
        e.reg_write(H.U.M68K["sr"], 0x2700)    # first: it selects which a7
        e.reg_write(H.U.M68K["a7"], H.STACK_TOP - 8)
        e.start(h.elf.sym("set_flags_word"), ret, timeout_us=1_000_000)
        got, want = e.read(irq, 1)[0], int(bool(flags & 0x200))
        pc = e.reg_read(H.U.M68K["pc"])
        if pc != ret or got != want:
            problems.append(f"set_flags_word({flags:04x}): G_IRQ {got}, want {want} (pc {pc:x})")
    return problems


def reference_divisor(ref) -> int:
    """PIT channel 0's divisor from the reference's port 40h writes (low byte, high byte)."""
    import csv
    outs = [r for r in csv.DictReader((ref.trace / "ports.csv").open())
            if r["direction"] == "out" and int(r["port"], 16) == 0x40]
    by_site = sorted(outs, key=lambda r: int(r["source_offset"], 16))
    if len(by_site) != 2:
        raise SystemExit(f"LIVE386 FAIL: the reference's port 40h writes are not one pair: {len(by_site)}")
    lo, hi = (int(r["value"], 16) for r in by_site)
    return lo | hi << 8 or 0x10000


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("milestone", nargs="?", default="m04-attract-external")
    ap.add_argument("--limit", type=float, default=3600, help="host seconds")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--elf", type=Path, default=ELF, help="the image (a planted build)")
    args = ap.parse_args()
    rearm = rearm_problems(LiveHost(H.Reference(args.milestone), False, args.elf))
    print(f"set_flags_word re-arms G_IRQ: {'; '.join(rearm) or 'yes'}")
    h = LiveHost(H.Reference(args.milestone), args.verbose, args.elf)
    rc = h.run(args.milestone, args.limit)
    taken, asked, posted = h.counters()
    print(f"IRQ0 posted {posted}, taken {taken[0]}; IRQ 7 requested {asked[7]}, taken {taken[7]}; "
          f"services {h.svc_at} (the reference's {len(h.ref.services)})")
    for name, diffs in h.differences.items():
        print(f"snapshot {name} against the reference: {'; '.join(diffs) or 'equal'}")
    problems = list(rearm)
    if rc:
        problems.append("the run did not reach its last snapshot site visit")
    if not 0 <= posted - taken[0] <= 2:
        problems.append(f"IRQ0: {posted - taken[0]} posted periods not taken")
    want = reference_divisor(h.ref)
    print(f"PIT channel 0 divisor {h.divisor} (the reference's {want})")
    if h.divisor != want:
        problems.append(f"PIT channel 0: divisor {h.divisor}, the reference's {want}")
    if posted != asked[0]:
        problems.append(f"IRQ0: the clock posted {posted} periods, the runtime counted {asked[0]}")
    if taken[7] == 0:
        problems.append("no IRQ 7 taken")
    if not 0 <= asked[7] - taken[7] <= 1:
        problems.append(f"IRQ 7: {asked[7] - taken[7]} block ends requested and not taken")
    if any(taken[i] for i in range(1, 7)):
        problems.append(f"an IRQ the PIC model should never raise: {taken}")
    if problems:
        print(f"LIVE386 FAIL {args.milestone}: {'; '.join(problems)}")
        return 1
    print(f"LIVE386 PASS {args.milestone}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
