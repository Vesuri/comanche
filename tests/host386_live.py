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
- every Sound Blaster block handed to the platform (plat_sb_block: the sound on Paula):
  each ends (IRQ 7 requested), is halted (D0h or a DSP reset) or still plays, each 2,048 bytes at 11,111 Hz (time
  constant A6h: every block of the reference's DSP writes, MEASURED);
- no other IRQ taken;
- the PIT channel 0 divisor the platform was given equal to the one the game programs in
  the reference (its port 40h writes, the reference's ports.csv);
- set_flags_word re-arming G_IRQ when it sets IF from clear, and not when IF was already
  set, checked on a fresh image first: with IF clear rt_poll_c asks nothing (rearm_problems).
- the OPL snapshot holding the previous update through partial writes, publishing the new
  chord with one completion timestamp, and reflecting a stop outside the timer callback.

At the milestone's snapshots the state is compared with the reference's and the
differences are reported, not failed: the live timing need not reproduce the reference's
interrupts at the same instructions.

A milestone with keys (m07-pilots to m09-briefing, reference/milestones.csv) presses them
as tools/reference.py does: each key's make code at its site visit count, counted from
the previous key's release, its break KEY_HOLD IRQ0 periods later, the snapshots counted
from the last release. The keys reach the game as the Amiga's do: the host platform posts
their set 1 scan codes (host386.c host_keys, rt_key), the keyboard controller's model
requests IRQ1 per byte, and the game's own handler reads port 60h. Its reference is the
map corpus's run of the milestone (`make map-corpus`, ref/dosbox/runs/map-<milestone>),
whose menu screens are static. Such a run also passes only with:
- every scan code byte posted requested and taken as IRQ1, none dropped;
- the last snapshot's VRAM and DAC equal to the reference's: the keys took the menus to
  the reference's screen (its RAM differs in the timers and is reported).
A milestone without keys takes no IRQ1. Written for this project after tests/host386.py.
"""

from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import host386 as H  # noqa: E402

ELF = H.REPO / "build/host386-live/comanche386.elf"
# The reference holds a key 600,000 instructions (DOSBox-X's COM_KEY_HOLD default); at
SB_BYTES, SB_RATE = 2048, 1000000 // (256 - 0xa6)   # the reference's DSP blocks (MEASURED)
# m07-pilots' 83,619 instructions per IRQ0 period (68,065,915 instructions, 814 IRQ0, its
# map run) that is 7 periods (DERIVED). The menus act on the make codes.
KEY_HOLD = 7
# The BIOS's INT 09h words for --boot-key (DOSBox-X scan_to_scanascii, no shift; the grey
# arrows E0h in the low byte)
BIOS_WORD = {"enter": 0x1C0D, "space": 0x3920, "esc": 0x011B, "e": 0x1265, "up": 0x48E0}
PAGES, PAGE_BYTES = (0x0000, 0x7D00), 82 * 240     # the game's two display pages
SCAN = {"enter": 0x1C, "space": 0x39, "esc": 0x01, "e": 0x12,
        "up": 0x148, "down": 0x150, "left": 0x14B, "right": 0x14D}    # 100h: E0-prefixed


class MapReference(H.Reference):
    """A map corpus run (tools/reference.py --name map --keep): its snapshots, its port
    log and its service count; nothing is replayed from it."""

    def __init__(self, milestone: str):
        self.name = milestone
        self.run = H.RUNS / f"map-{milestone}"
        self.trace = self.run / "trace"
        if not self.trace.exists():
            raise SystemExit(f"LIVE386 FAIL: no map run {self.run} (make map-corpus)")
        import gzip
        with gzip.open(self.trace / "events.csv.gz", "rt") as f:
            rows = (line.split(",", 3) for line in f)
            self.services = [0 for r in rows if r[1] in ("svc", "svc_ret") and r[2] != "-"]
        self.irqs, self.ports, self.retrace, self.snaps = [], [], [], []


def key_schedule(milestone: str) -> list[tuple]:
    """tools/reference.py's keys and snapshots for a milestone with keys: (name, site
    offset, visits, scan codes) per key (those of `after` first), then (name, site offset,
    visits) per snapshot; None for a milestone without keys."""
    import csv
    rows = {r["name"]: r for r in csv.DictReader(H.MILESTONES.open())}

    def site(tok: str) -> tuple[int, int]:
        s, _, n = tok.partition("#")
        return H.SITES[s], int(n or 1)

    def keys(name: str) -> list[tuple]:
        r = rows[name]
        out = keys(r["after"]) if r["after"] else []
        for tok in r["keys"].split():
            trigger, key = tok.rsplit("=", 1)
            key, _, hold = key.partition("/")
            if hold or key not in SCAN:
                raise SystemExit(f"LIVE386 FAIL: a key the live run does not press: {tok}")
            off, n = site(trigger)
            out.append((f"key {key}", off, n, SCAN[key]))
        return out
    sched = keys(milestone)
    if not sched:
        return None
    for k, tok in enumerate(rows[milestone]["snapshots"].split()):
        off, n = site(tok)
        sched.append((f"{milestone}-{k}", off, n))
    return sched


class LiveHost(H.Host):
    def __init__(self, ref, verbose, elf):
        super().__init__(ref, verbose, elf)
        self.boot = True
        # host386.c's clock and its Sound Blaster counters
        self.native = {"plat_now", "plat_alarm", "plat_vga_status_at", "plat_sb_block", "plat_sb_halt"}
        self.differences: dict[str, list[str]] = {}
        self.divisor = 0x10000
        self.keyed = key_schedule(ref.name)
        self.release = None                     # (IRQ0 periods posted at the release, scan code)
        self.posted_bytes = 0
        self.dump: Path | None = None
        self.boot_key: str | None = None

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

    def schedule(self, milestone: str) -> list[tuple]:
        if self.boot_key:                       # in real mode, before the game's vectors
            return [(f"key {self.boot_key}", H.SITES["entry"], 1, SCAN[self.boot_key])] + \
                H.triggers(milestone)
        return self.keyed or H.triggers(milestone)

    def bios_buffer(self) -> list[int]:
        """The words in the BDA's keyboard buffer, head to tail."""
        bda = self.e.read(H.GUEST + 0x400, 0x100)
        head, tail, start, end = (struct.unpack_from("<H", bda, o)[0] for o in (0x1A, 0x1C, 0x80, 0x82))
        out = []
        while head != tail and len(out) < 16:
            out.append(struct.unpack_from("<H", bda, head)[0])
            head = start if head + 2 == end else head + 2
        return out

    def post_key(self, scan: int) -> None:
        if self.u32(self.elf.sym("host_key_n")):
            raise RuntimeError("the previous key is not posted yet")
        self.e.write(self.elf.sym("host_keys"), struct.pack(">H", scan))
        self.e.write(self.elf.sym("host_key_n"), struct.pack(">I", 1))
        self.posted_bytes += 2 if scan & 0x100 else 1
        if self.verbose:
            print(f"key {scan:03x} at IRQ0 period {self.u32(self.elf.sym('host_irq0_posted'))}", flush=True)

    def tick(self) -> None:
        """An IRQ0 period posted (host386.c calls rt_irq_tick): a held key's release."""
        if not self.release:
            return
        at, scan = self.release
        if self.u32(self.elf.sym("host_irq0_posted")) + 1 >= at:
            taken = self.u32(self.elf.sym("rt_irq_taken") + 4)
            if taken != self.posted_bytes:      # fail fast: the game would wait for it
                self.fail(f"IRQ1: {self.posted_bytes} bytes posted, {taken} taken by the key's release")
                return
            self.post_key(scan | 0x80)          # the break; the next count starts here
            self.release = None
            self.visits = 0

    def run(self, milestone: str, limit_s: float) -> int:
        @H.U.CODE_CB
        def tick(h, addr, size, user):
            try:
                self.tick()
            except Exception as x:              # a harness error is a failure, never a pass
                self.fail(f"harness error: {x!r}")
        self._tick = tick                       # kept alive while the engine runs
        at = self.elf.sym("rt_irq_tick")
        self.e.hook_range(H.U.HOOK_CODE, tick, at, at)
        return super().run(milestone, limit_s)

    def at_site(self, off: int) -> None:
        if self.release:
            return
        if self.pending and self.pending[0][0].startswith("key ") and self.pending[0][1] == off:
            self.visits += 1
            name, _, n, scan = self.pending[0]
            if self.visits == n:
                self.visits = 0
                self.pending.pop(0)
                self.post_key(scan)
                self.release = (self.u32(self.elf.sym("host_irq0_posted")) + KEY_HOLD, scan)
            return
        super().at_site(off)

    def screen_problems(self, name: str) -> list[str]:
        """The two display pages (VGA bytes 0 and 7D00h, 240 lines of 82: tools/snap_png.py)
        in all four planes, and the DAC, against the reference's snapshot. The rest of the
        VRAM is off screen: at m07-pilots 94 bytes there keep the attract flight's
        divergence (MEASURED), reported with the snapshot."""
        snap = self.ref.snap(name)
        planes = self.e.read(self.elf.sym("vga_planes"), 0x40000)
        vram = (snap / "vram.bin").read_bytes()
        out = []
        for start in PAGES:
            n = sum(1 for p in range(4) for a in range(start, start + PAGE_BYTES)
                    if planes[p * 0x10000 + a] != vram[a * 4 + p])
            if n:
                out.append(f"page {start:04X}h: {n} bytes differ")
        if self.e.read(self.elf.sym("vga_dac"), 768) != (snap / "dac.bin").read_bytes():
            out.append("DAC differs")
        return out

    def compare_snapshot(self, name: str) -> list[str]:
        if self.dump:                           # --dump: the frame as tools/snap_png.py reads it
            d = self.dump / f"snap-{name}"
            d.mkdir(parents=True, exist_ok=True)
            planes = self.e.read(self.elf.sym("vga_planes"), 0x40000)
            vram = bytearray(0x40000)
            for k in range(4):
                vram[k::4] = planes[k * 0x10000:(k + 1) * 0x10000]
            (d / "vram.bin").write_bytes(bytes(vram))
            (d / "dac.bin").write_bytes(self.e.read(self.elf.sym("vga_dac"), 768))
        self.differences[name] = super().compare_snapshot(name)
        return []                               # reported below, never failed

    def keyboard(self) -> tuple[int, int]:
        """Scan code bytes the runtime took in (rt_kbd_head) and dropped."""
        return self.u32(self.elf.sym("rt_kbd_head")), self.u32(self.elf.sym("rt_kbd_dropped"))

    def counters(self) -> tuple[list[int], list[int], int]:
        taken = list(struct.unpack(">8I", self.e.read(self.elf.sym("rt_irq_taken"), 32)))
        asked = list(struct.unpack(">8I", self.e.read(self.elf.sym("rt_irq_requested"), 32)))
        return taken, asked, self.u32(self.elf.sym("host_irq0_posted"))


def rearm_problems(h: H.Host) -> list[str]:
    """machine386.c's poll contract on a C path no run is sure to reach: with IF clear
    rt_poll_c asks nothing, so set_flags_word setting IF from clear re-arms G_IRQ (X-Wing's
    tests/host_run.py rearm_problems); with IF already set nothing was held by it, and it
    does not (16p: a popf in a loop made every poll point ask). On a fresh image, before
    any run."""
    e, problems = h.e, []
    ret = h.elf.sym("plat_exit")                # the stop address, never executed
    e.write(h.elf.sym("rt_guest"), struct.pack(">I", H.GUEST))
    irq, gif = H.GUEST + h.st["G_IRQ"], H.GUEST + h.st["G_IF"]
    for was, flags, want in ((0, 0x0002, 0), (0, 0x0202, 1), (1, 0x0202, 0)):
        e.write(irq, b"\0")
        e.write(gif, bytes([was]))
        e.write(H.STACK_TOP - 8, struct.pack(">II", ret, flags))
        e.reg_write(H.U.M68K["sr"], 0x2700)    # first: it selects which a7
        e.reg_write(H.U.M68K["a7"], H.STACK_TOP - 8)
        e.start(h.elf.sym("set_flags_word"), ret, timeout_us=1_000_000)
        got = e.read(irq, 1)[0]
        pc = e.reg_read(H.U.M68K["pc"])
        if pc != ret or got != want:
            problems.append(f"set_flags_word({flags:04x}) from IF {was}: G_IRQ {got}, want {want} (pc {pc:x})")
    return problems


def opl_problems(h: H.Host) -> list[str]:
    """Drive the OPL ports and the two IRQ0 boundaries on a fresh live image."""
    e = h.e
    ret = h.elf.sym("plat_exit")
    regs, keys, stamps = H.GUEST, H.GUEST + 256, H.GUEST + 272
    posted = h.elf.sym("rt_irq_requested")
    problems = []

    def call(name, *args):
        stack = H.STACK_TOP - 4 * (len(args) + 1)
        e.write(stack, struct.pack(f">{len(args) + 1}I", ret, *args))
        e.reg_write(H.U.M68K["sr"], 0x2700)
        e.reg_write(H.U.M68K["a7"], stack)
        e.start(h.elf.sym(name), ret, timeout_us=1_000_000)
        if e.reg_read(H.U.M68K["pc"]) != ret:
            raise RuntimeError(f"{name} did not return during the OPL check")

    def write(reg, val):
        call("dev_out", 0x388, reg, 0)
        call("dev_out", 0x389, val, 0)

    def snapshot():
        call("dev_opl_snapshot", regs, keys, stamps)
        return (e.read(regs + 0xa0, 2), e.read(regs + 0xb0, 2), e.read(keys, 2),
                struct.unpack(">II", e.read(stamps, 8)))

    write(0xa0, 0x10)
    quiet = (b"\x10\0", b"\0\0", b"\0\0", (0, 0))
    if snapshot() != quiet:
        problems.append("OPL initialization outside IRQ0 was not published")
    e.write(posted, struct.pack(">I", 10))
    call("dev_opl_irq0_begin")
    write(0xb0, 0x3f)
    if snapshot() != quiet:
        problems.append("OPL partial IRQ0 update was published")
    e.write(posted, struct.pack(">I", 11))
    write(0xb1, 0x3f)
    write(0xa0, 0x0b)
    write(0xb0, 0x32)
    write(0xb1, 0x2e)
    e.write(posted, struct.pack(">I", 12))
    call("dev_opl_irq0_end")
    chord = snapshot()
    if chord[:3] != (b"\x0b\0", b"\x32\x2e", b"\x01\x01"):
        problems.append("OPL completed chord has incorrect pitches or key-ons")
    if chord[3] != (12, 12):
        problems.append(f"OPL chord completion timestamps {chord[3]} instead of (12, 12)")
    write(0xb0, 0x12)
    write(0xb1, 0x0e)
    if snapshot() != (chord[0], b"\x12\x0e", chord[2], chord[3]):
        problems.append("OPL stop outside IRQ0 changed the key-on events or left a note keyed")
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
    ap.add_argument("--dump", type=Path, help="write each snapshot's VRAM and DAC under DIR")
    ap.add_argument("--boot-key", choices=sorted(BIOS_WORD),
                    help="press a key at the entry, in real mode: the BIOS's INT 09h takes it")
    args = ap.parse_args()
    ref = (MapReference if key_schedule(args.milestone) else H.Reference)(args.milestone)
    checks = LiveHost(ref, False, args.elf)
    rearm = rearm_problems(checks)
    opl = opl_problems(checks)
    print(f"set_flags_word re-arms G_IRQ: {'; '.join(rearm) or 'yes'}")
    print(f"OPL completion: {'; '.join(opl) or 'whole chord published with one timestamp'}")
    h = LiveHost(ref, args.verbose, args.elf)
    h.dump = args.dump
    h.boot_key = args.boot_key
    if args.boot_key and h.keyed:
        raise SystemExit("LIVE386 FAIL: --boot-key is for a milestone without keys")
    rc = h.run(args.milestone, args.limit)
    taken, asked, posted = h.counters()
    print(f"IRQ0 posted {posted}, taken {taken[0]}; IRQ 7 requested {asked[7]}, taken {taken[7]}; "
          f"services {h.svc_at} (the reference's {len(h.ref.services)})")
    for name, diffs in h.differences.items():
        print(f"snapshot {name} against the reference: {'; '.join(diffs) or 'equal'}")
    problems = rearm + opl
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
    # an image whose runtime never calls plat_sb_block links no counters: no blocks
    blocks, total, lo, hi, halts = (h.u32(h.elf.symbols[f"host_sb_{n}"]) if f"host_sb_{n}" in h.elf.symbols
                                    else 0 for n in ("blocks", "bytes", "rate_lo", "rate_hi", "halts"))
    print(f"Sound Blaster: {blocks} blocks to the platform, {total} bytes, {lo}-{hi} Hz, {halts} halts")
    if not asked[7] <= blocks <= asked[7] + halts + 1 or total != SB_BYTES * blocks or \
            blocks and (lo, hi) != (SB_RATE, SB_RATE):
        problems.append(f"the Sound Blaster blocks: {blocks} to the platform for {asked[7]} ends and "
                        f"{halts} halts, {total} bytes, {lo}-{hi} Hz (each {SB_BYTES} bytes at {SB_RATE} Hz)")
    took, dropped = h.keyboard()
    print(f"keyboard: {h.posted_bytes} scan code bytes posted, {took} taken in, {dropped} dropped; "
          f"IRQ1 requested {asked[1]}, taken {taken[1]}")
    if took != h.posted_bytes or dropped or asked[1] != took or taken[1] != asked[1]:
        problems.append(f"IRQ1: {h.posted_bytes} bytes posted, {took} taken in, {dropped} dropped, "
                        f"{asked[1]} requested, {taken[1]} taken")
    if args.boot_key:
        words = h.bios_buffer()
        print(f"the BIOS's keyboard buffer: {' '.join(f'{w:04X}' for w in words) or 'empty'}")
        if words != [BIOS_WORD[args.boot_key]]:
            problems.append(f"the BIOS's buffer holds {words}, not the key's {BIOS_WORD[args.boot_key]:04X}")
    if h.keyed and not rc:
        screen = h.screen_problems(h.keyed[-1][0])
        print(f"the keys' screen {h.keyed[-1][0]} against the reference: {'; '.join(screen) or 'equal'}")
        if screen:
            problems.append(f"the keys' screen {h.keyed[-1][0]}: {'; '.join(screen)}")
    if any(taken[i] for i in range(2, 7)):
        problems.append(f"an IRQ the PIC model should never raise: {taken}")
    if problems:
        print(f"LIVE386 FAIL {args.milestone}: {'; '.join(problems)}")
        return 1
    print(f"LIVE386 PASS {args.milestone}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
