#!/usr/bin/env python3
"""D17: each native twin (annotations/hle.csv's root rows, src/hle386) against the
original's state at its routine's boundary.

Written for this project (docs/translator-design.md D17, open work 16h).

Capture: the host lockstep (tests/host386.py) of a milestone, the twin in it, with a hook
at the label of each entry the plan names (the row's first by default): at the chosen
visits of each the guest state is saved there (the registers, the state block, all 4 MiB) with the image's own memory
(the runtime's data, the leader tables), and the run stops after the last.

Each capture then runs twice more, from that state:
- the original: translator/interp.py (the 386 machine, itself checked against Unicorn and
  the reference, tests/x86_386.py) runs the original's instructions from the entry to its
  return (EIP the address the entry's ESP held, ESP 4 above it), no interrupt; a port
  access fails;
- the twin: a fresh Unicorn 68020 of the same image from the same state, entered at the
  entry's label with a sentinel host return address, run to it: once with G_IRQ clear
  (no poll exit) and once with G_IRQ set and rt_poll a bare rts (the twin leaves at every
  poll point it passes and is entered again from its poll check). A call into the
  platform fails.
A twin that keeps a table across its entries (STALE: the terrain's decoded stubs, 16r) starts
from a stale one, as guest code between entries would leave it, which it must not use.
Compared: all 4 MiB, the eight registers, the return EIP (d7, the generated ret's popped
EIP) and the status flags the routine's ret keeps: all six, or a narrowed ret's (step 16f,
translator/prog386.py narrow_rets: its return sites' live flags, the flags its generated
code carries back).
A row whose routine leaves through services the run cannot make (the RLE decoder's
refill, a DOS read) is a stop-at-exit plan: the original runs to the first of the row's
exits that is no entry, the twin to the same exit, and the exit reached stands for the
return EIP.
Each run also counts the twin's exits taken, and every exit of the row must be taken in
some run (a path no capture reaches is not tested: choose other visits).

--plant NAME assembles the program with -DPLANT_NAME (tests/hle386_sabotage.py).

A row whose routine reads and writes the VGA's window (VGA: the highlight's plane passes,
16l) runs the original against a model of the VGA (VgaState) from the capture's VGA model
state (the image's vga_planes, vga_latch and vga386.c's graphics controller and
sequencer registers): a byte read in read mode 0 unchained loads the four latches and
returns the read map's byte, a byte written in write mode 0's plain form (no set/reset,
rotate, ALU or bit mask) goes to each plane the map mask enables, a word or long being
its bytes in ascending order (DOSBox-X's readw/writew); any other access fails. The
twin's planes and latches are compared with the model's.

--live checks the rows with live paths (LIVE: the mixer, open work 16o) as the live builds
assemble them (-DRT_LIVE), captured from the same lockstep: the live mixer skips the
samples no channel ends in, as nothing hears its mix (the channels play on Paula), so its
output half (the 4 KiB from [506Ch]), its ring's bytes ([422Ch] + 1 from 4230h) and the
mix's registers (EAX, EDX, EBX; the IRQ 7 handler (root, 03967h) restores them after the
call) are not compared; everything else is, the channels' positions and the ring count
included.
"""

from __future__ import annotations

import argparse
import csv
import struct
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import host386 as H  # noqa: E402
import uc as U  # noqa: E402
from translator import interp as I  # noqa: E402
from translator import prog386 as P  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
HLE = REPO / "annotations/hle.csv"
PM_BASE = 0x1800
STATE_SIZE = 80
SENTINEL = 0x00e00000           # the host return address the twin's run stops at
MAX_STEPS = 20_000_000
FLAGS = ("CF", "OF", "ZF", "SF", "PF", "AF")
REGS = ("eax", "ecx", "edx", "ebx", "esp", "ebp", "esi", "edi")
DREGS = ("d0", "d1", "d2", "d3", "d4", "d5", "a4", "a5")
# The rows' capture plans: milestone, the visits (1-based) of the first entry, the visits
# of other entries, and whether the runs stop at the first exit (above). Chosen so that
# every exit is taken in some run.
PLANS = {"mixer": ("m04-attract-external", [1, 2, 3, 10, 40, 80], {}, False),
         "terrain": ("m04-attract-external", [1, 2, 3, 6, 10], {}, False),
         "columns": ("m04-attract-external", [1, 2, 3, 6, 10], {}, False),
         # MEASURED to m04: 1,518,976 visits of 17CF4h, 168 of 17CFCh, 64 of 17D33h
         "rle": ("m04-attract-external", [1, 300000, 900000, 1500000],
                 {"17CFC": [1, 84, 168], "17D33": [1, 32, 64]}, True),
         # MEASURED to m04: 6,144 searches
         "nearest": ("m04-attract-external", [1, 2, 3, 1000, 3000, 6144], {}, False),
         "remap": ("m04-attract-external", [1, 2, 3, 16000, 32000], {}, True),
         "sky": ("m04-attract-external", [1, 2, 3, 6, 10], {}, False),
         "sort": ("m04-attract-external", [1, 2, 3, 6, 10], {}, False)}
# MEASURED to m08: 16,432 visits of each plane pass's head (27BDBh, 27C7Ch: its rows' words
# and their polls)
for _k in range(4):
    PLANS[f"highlight{_k}"] = ("m08-main-menu", [1, 2, 3, 4000, 12000, 16432], {}, True)
VGA = {f"highlight{k}" for k in range(4)}   # the rows whose originals use the VGA's window
LIVE = {"mixer"}                # the rows with live paths (RT_LIVE)


def stale_terrain(e, elf: "H.Elf", cap: dict) -> None:
    """The terrain twin's stub table (src/hle386/terrain.s tr_tab, open work 16r) as an
    earlier entry would have left it before the setup rewrote the stubs: every entry marked
    decoded in the capture's generation (tr_gen), with the stub's fields and its roll one
    more. The lockstep never fills the table (an interrupt is pending at each stub's poll
    point there, so the generated stubs draw), so without this no capture holds one; a twin
    that starts a generation at its entry decodes every stub it draws again."""
    gen = e.read(elf.sym("tr_gen"), 2)
    stubs = e.read(cap["regs"]["a3"] + 0xafe0, 192 * 48)
    tab = bytearray()
    for k in reversed(range(192)):
        o, long_ = k * 48, 3 if k >= 112 else 0
        b = stubs[o:o + 48]
        roll = b[18 + long_] + 1
        row = ((roll - 1) & 0xff) ^ 0x80
        tab += bytes(reversed(b[4:8])) + b[33 + 2 * long_:37 + 2 * long_] + \
            bytes([row, b[1]]) + gen + b"\0" * 4
    e.write(elf.sym("tr_tab"), bytes(tab))


STALE = {"terrain": stale_terrain}  # the rows whose twins keep a table across entries
LIVE_REGS = ("eax", "edx", "ebx")


def rows() -> list[dict]:
    with HLE.open() as f:
        return [r for r in csv.DictReader(f) if r["module"] == "root"]


class Capture(H.Host):
    """The lockstep with a hook at the twin's routine entry."""

    def __init__(self, ref, elf: Path, want: dict[int, list[int]]):
        super().__init__(ref, False, elf)
        self.labs = {self.leaders[x]: x for x in want}
        self.want = {x: set(v) for x, v in want.items()}
        self.total = sum(len(v) for v in self.want.values())
        self.seen: Counter = Counter()
        self.caps: list[dict] = []
        e = self.e

        @U.CODE_CB
        def at_entry(h, addr, size, user):
            try:
                x = self.labs[addr]
                self.seen[x] += 1
                if self.seen[x] in self.want[x]:
                    self.caps.append({**self.capture(), "visit": self.seen[x], "entry": x,
                                      "label": addr})
                    if len(self.caps) == self.total:
                        e.stop()
            except Exception as x:          # a harness error is a failure, never a pass
                self.fail(f"harness error: {x!r}")
                e.stop()
        self.at_entry = at_entry
        for lab in self.labs:
            e.hook_range(U.HOOK_CODE, at_entry, lab, lab)

    def capture(self) -> dict:
        e = self.e
        regs = {r: e.reg_read(U.M68K[r]) for r in U.M68K if r != "pc"}
        mem = [(v, e.read(v, n)) for v, _, n in self.elf.segments]
        guest = e.read(H.GUEST - STATE_SIZE, STATE_SIZE + H.GUEST_BYTES)
        return {"regs": regs, "image": mem, "guest": guest}


def guest_state(cap: dict, st: dict):
    """The 386 state of a capture (tests/irq_footprint386.py guest_state, from bytes)."""
    g, r = cap["guest"], cap["regs"]
    rd = lambda name, n: int.from_bytes(g[STATE_SIZE + st[name]:STATE_SIZE + st[name] + n], "big")  # noqa: E731
    regs = {n: r[m] for n, m in zip(REGS, DREGS)}
    cache = {}
    for s in ("es", "cs", "ss", "ds", "fs", "gs"):
        S = s.upper()
        regs[s] = rd(f"G_{S}", 2)
        cache[s] = ((rd(f"G_{S}H", 4) - H.GUEST) & 0xFFFFFFFF, bool(rd(f"G_{S}Z", 1)))
    regs.update(cr0=rd("G_CR0", 4), gdtb=rd("G_GDTB", 4), gdtl=rd("G_GDTL", 2),
                idtb=rd("G_IDTB", 4), idtl=rd("G_IDTL", 2), flagsx=rd("G_FX", 2))
    ccr = rd("G_FL", 2)
    flags = {"CF": ccr & 1, "OF": ccr >> 1 & 1, "ZF": ccr >> 2 & 1, "SF": ccr >> 3 & 1,
             "PF": 1 - bin(rd("G_PF", 1)).count("1") % 2, "AF": rd("G_AF", 1) >> 4 & 1,
             "DF": rd("G_DF", 1) & 1, "IF": rd("G_IF", 1) & 1, "TF": rd("G_TF", 1) & 1}
    return regs, flags, cache


def image_bytes(cap: dict, addr: int, n: int) -> bytes:
    """n bytes of the image's memory at addr, as the capture holds it."""
    for v, data in cap["image"]:
        if v <= addr and addr + n <= v + len(data):
            return data[addr - v:addr - v + n]
    raise AssertionError(f"{addr:08x} is in no captured segment")


class Vga:
    """The VGA model's state at a capture (vga386.c), and the window's byte accesses as
    VgaState makes them."""
    BASES = ((0xA0000, 0x20000), (0xA0000, 0x10000), (0xB0000, 0x8000), (0xB8000, 0x8000))

    def __init__(self, cap: dict, elf: H.Elf):
        self.planes = [bytearray(image_bytes(cap, elf.sym("vga_planes") + 0x10000 * p, 0x10000))
                       for p in range(4)]
        self.latch = bytearray(image_bytes(cap, elf.sym("vga_latch"), 4))
        self.gc = image_bytes(cap, elf.sym("gc"), 9)
        self.seq = image_bytes(cap, elf.sym("vga_seq"), 5)   # vga386.c (seq its alias since 16t)

    def offset(self, a: int) -> int:
        base, size = self.BASES[self.gc[6] >> 2 & 3]
        if not base <= a < base + size:
            raise I.InterpError(f"a VGA access {a:05x} outside the mapped window")
        if self.seq[4] & 8:
            raise I.InterpError("a VGA access chained (chain 4): not modelled")
        return (a - base) & 0xFFFF

    def read(self, a: int) -> int:
        o = self.offset(a)
        if self.gc[5] & 8:
            raise I.InterpError("a VGA read in read mode 1: not modelled")
        self.latch[:] = bytes(self.planes[p][o] for p in range(4))
        return self.latch[self.gc[4] & 3]

    def write(self, a: int, v: int) -> None:
        o = self.offset(a)
        if self.gc[5] & 3 or self.gc[1] & 0x0F or self.gc[3] & 0x1F or self.gc[8] != 0xFF:
            raise I.InterpError("a VGA write in a form other than write mode 0's plain one: not modelled")
        for p in range(4):
            if self.seq[2] >> p & 1:
                self.planes[p][o] = v


class VgaState(I.State32):
    """The 386 machine with the VGA's window on a Vga model."""
    vga: Vga = None

    def load_lin(self, a: int, w: int) -> int:
        if 0xA0000 <= a < 0xC0000 or 0xA0000 <= a + w // 8 - 1 < 0xC0000:
            return sum(self.vga.read(a + k) << 8 * k for k in range(w // 8))
        return super().load_lin(a, w)

    def store_lin(self, a: int, v: int, w: int) -> None:
        if 0xA0000 <= a < 0xC0000 or 0xA0000 <= a + w // 8 - 1 < 0xC0000:
            for k in range(w // 8):
                self.vga.write(a + k, v >> 8 * k & 0xFF)
            return
        super().store_lin(a, v, w)


def original(cap: dict, st: dict, stops: set[int] = frozenset(), vga: "Vga | None" = None) \
        -> tuple[dict, dict, bytes, int, int, int | None]:
    """The original's instructions from the capture's entry to the routine's return, or
    to the first of the EIPs in stops (a stop-at-exit plan), which it returns as the
    return EIP. The last value is the offset of the ret the run returned by (None at a
    stop)."""
    regs, flags, cache = guest_state(cap, st)
    mem = bytearray(cap["guest"][STATE_SIZE:])
    eip = int.from_bytes(cap["guest"][STATE_SIZE + st["G_EIP"]:][:4], "big")
    if vga is None:
        s = I.State32(regs, flags, mem, cache, 0, strict=False)
    else:
        s = VgaState(regs, flags, mem, cache, 0, strict=False)
        s.vga = vga

    def no_port(port, w):
        raise I.InterpError(f"a port read {port:04x} inside the routine")
    s.port_in = no_port
    ss = cache["ss"][0]
    esp0 = regs["esp"]
    ret = int.from_bytes(mem[ss + esp0:ss + esp0 + 4], "little")
    s.ip = cap["entry_ip"]
    steps = 0
    last, ret_off = None, None
    while not (s.ip == ret and s.regs["esp"] == (esp0 + 4) & 0xFFFFFFFF):
        if steps and s.ip in stops:
            ret = s.ip
            break
        last = s.ip
        I.step(s)
        steps += 1
        if s.outs:
            raise I.InterpError(f"a port write {s.outs[0]} inside the routine")
        if steps > MAX_STEPS:
            raise I.InterpError("the original did not return")
    else:
        ret_off = last + PM_BASE
    del eip
    return s.regs, s.flags, bytes(mem), ret, steps, ret_off


class Twin:
    """A fresh engine of the image from a capture, the twin entered at its label."""

    def __init__(self, elf: H.Elf, st: dict, cap: dict, irq: bool, exits: dict[int, int],
                 at_exits: set[int] = frozenset()):
        e = self.e = U.Engine(U.ARCH_M68K, U.MODE_BIG_ENDIAN, U.CPU_M68K_M68020)
        e.map(0, H.MAP_END)
        for v, data in cap["image"]:
            e.write(v, data)
        e.write(H.GUEST - STATE_SIZE, cap["guest"])
        e.write(H.GUEST + st["G_IRQ"], bytes([1 if irq else 0]))
        if irq:
            e.write(elf.sym("rt_poll"), b"\x4e\x75")        # rts: no interrupt is due
        for r, v in cap["regs"].items():
            e.reg_write(U.M68K[r], v)
        e.reg_write(U.M68K["sr"], cap["regs"]["sr"])
        a7 = SENTINEL - 0x1000
        e.write(a7, struct.pack(">I", SENTINEL))
        e.reg_write(U.M68K["a7"], a7)
        self.a7 = a7
        self.problem = None
        self.taken: Counter = Counter()
        self.stopped = None             # the stop-at-exit plan's exit reached
        self.snap = None                # and the registers and guest memory there
        plat = {elf.sym(n): n for n in elf.symbols if n.startswith("plat_")}
        stops = {elf.sym(n): n for n in ("rt_stop_c", "rt_twin_stop", "rt_trap", "rt_ret_stop",
                                         "rt_unmapped", "rt_fault", "rt_halt")}

        @U.CODE_CB
        def code(h, addr, size, user):
            if addr in exits:
                self.taken[exits[addr]] += 1
                if exits[addr] in at_exits and self.stopped is None:
                    # the stop-at-exit plan's end: the state saved here, since a stop
                    # from a hook may land past the exit
                    self.stopped = exits[addr]
                    self.snap = ({m: e.reg_read(U.M68K[m]) for m in DREGS + ("a7",)},
                                 e.read(H.GUEST - STATE_SIZE, STATE_SIZE + H.GUEST_BYTES))
                    e.stop()
            elif self.stopped is None and (addr in plat or addr in stops):
                self.problem = self.problem or f"reached {plat.get(addr) or stops[addr]}"
                e.stop()
        self.code = code
        for a in list(exits) + list(plat) + list(stops):
            e.hook_range(U.HOOK_CODE, code, a, a)

    def run(self, label: int) -> None:
        err = self.e.start(label, SENTINEL, timeout_us=600_000_000)
        pc = self.e.reg_read(U.M68K["pc"])
        if self.stopped is not None:
            if self.problem is None and self.snap[0]["a7"] != self.a7:
                self.problem = f"the host stack unbalanced at exit {self.stopped:05X}"
            return
        if self.problem is None and (err or pc != SENTINEL):
            self.problem = f"68k error {err} at pc {pc:08x}"
        if self.problem is None and self.e.reg_read(U.M68K["a7"]) != self.a7 + 4:
            self.problem = "the host stack is not balanced at the return"


def live_skips(cap: dict, st: dict) -> set[int]:
    """The live mixer's uncompared bytes (the module docstring), linear, from its entry state."""
    _, _, cache = guest_state(cap, st)
    ds = cache["ds"][0]
    g = cap["guest"][STATE_SIZE:]
    rd = lambda a: int.from_bytes(g[ds + a:ds + a + 4], "little")  # noqa: E731
    out = ds + rd(0x506C)
    return set(range(out, out + 0x1000)) | set(range(ds + 0x4230, ds + 0x4230 + rd(0x422C) + 1))


def compare(st: dict, x86, twin: Twin, kept: dict[int, set[str]],
            skips: set[int] = frozenset(), vga: "Vga | None" = None, elf: "H.Elf | None" = None) -> list[str]:
    regs, flags, mem, ret, _, ret_off = x86
    e = twin.e
    out = []
    if vga is not None:
        for p in range(4):
            got = e.read(elf.sym("vga_planes") + 0x10000 * p, 0x10000)
            if got != vga.planes[p]:
                k = next(k for k in range(0x10000) if got[k] != vga.planes[p][k])
                out.append(f"VGA plane {p} differs from {k:04X} (twin {got[k]:02x}, the original {vga.planes[p][k]:02x})")
        latch = e.read(elf.sym("vga_latch"), 4)
        if latch != vga.latch:
            out.append(f"the latches {latch.hex()}, the original's {vga.latch.hex()}")
    reg = (lambda m: twin.snap[0][m]) if twin.snap else (lambda m: e.reg_read(U.M68K[m]))  # noqa: E731
    for r, m in zip(REGS, DREGS):
        if skips and r in LIVE_REGS:
            continue
        got = reg(m) & 0xFFFFFFFF
        if got != regs[r]:
            out.append(f"{r} {got:08x}, the original {regs[r]:08x}")
    if twin.stopped is not None:
        if twin.stopped - PM_BASE != ret:
            out.append(f"the exit {twin.stopped:05X}, the original's {ret + PM_BASE:05X}")
    elif e.reg_read(U.M68K["d7"]) & 0xFFFFFFFF != ret:
        out.append(f"the return EIP {e.reg_read(U.M68K['d7']):08x}, the original {ret:08x}")
    g = twin.snap[1] if twin.snap else e.read(H.GUEST - STATE_SIZE, STATE_SIZE + H.GUEST_BYTES)
    rd = lambda name, n: int.from_bytes(g[STATE_SIZE + st[name]:STATE_SIZE + st[name] + n], "big")  # noqa: E731
    ccr = rd("G_FL", 2)
    tf = {"CF": ccr & 1, "OF": ccr >> 1 & 1, "ZF": ccr >> 2 & 1, "SF": ccr >> 3 & 1,
          "PF": 1 - bin(rd("G_PF", 1)).count("1") % 2, "AF": rd("G_AF", 1) >> 4 & 1}
    keep = kept.get(ret_off, set(FLAGS)) if ret_off is not None else set(FLAGS)
    bad = [f for f in FLAGS if f in keep and tf[f] != flags[f]]
    if bad:
        out.append(f"flags {' '.join(bad)} differ")
    diff = [k for k in range(H.GUEST_BYTES) if g[STATE_SIZE + k] != mem[k] and k not in skips] \
        if g[STATE_SIZE:] != mem else []
    if diff:
        out.append(f"RAM differs at {len(diff)} bytes from {diff[0]:05X} "
                   f"(twin {g[STATE_SIZE + diff[0]]:02x}, the original {mem[diff[0]]:02x})")
    return out


def check(row: dict, elf_path: Path, visits: list[int] | None, live: bool = False) -> int:
    svc = row["service"]
    entries = [int(x, 16) for x in row["entries"].split()]
    first = entries[0]
    ms, plan, others, at_exit = PLANS[svc]
    want = {first: visits or plan}
    if not visits:
        want.update({int(x, 16): v for x, v in others.items()})
    st = H.state_equates()
    ref = H.Reference(ms)
    cap = Capture(ref, elf_path, want)
    t0 = time.monotonic()
    cap.run(ms, 7200)
    caps = cap.caps
    at = lambda c: f"{c['entry']:05X} visit {c['visit']}"  # noqa: E731
    print(f"{svc}: {len(caps)} entry states captured in {ms} ("
          f"{', '.join(at(c) for c in caps)}), "
          f"{time.monotonic() - t0:.0f} s", flush=True)
    if len(caps) != cap.total:
        seen = ", ".join(f"{x:05X} {cap.seen[x]}" for x in want)
        print(f"HLE386 FAIL {svc}: {len(caps)} of {cap.total} captures "
              f"({cap.problem or 'too few visits'}; visits made: {seen})")
        return 1
    exits = {cap.leaders[int(x, 16)]: int(x, 16) for x in row["exits"].split()}
    prog = P.Program()
    kept = {b.offs[-1]: {str(f) for f in b.live_out} & set(FLAGS)
            for x, b in prog.blocks.items() if x in prog.ret_sites}
    stops = {x for x in exits.values() if x not in entries} if at_exit else set()
    elf = cap.elf
    taken: Counter = Counter()
    bad = 0
    for c in caps:
        c["entry_ip"] = c["entry"] - PM_BASE
        t0 = time.monotonic()
        vga = Vga(c, elf) if svc in VGA else None
        try:
            x86 = original(c, st, {x - PM_BASE for x in stops}, vga)
        except (I.InterpError, I.Trap) as x:
            print(f"capture {c['entry']:05X} {c['visit']}: the original: {x}")
            bad += 1
            continue
        line = f"capture {c['entry']:05X} {c['visit']}: the original {x86[4]} instructions ({time.monotonic() - t0:.0f} s)"
        for irq in (False, True):
            tw = Twin(elf, st, c, irq, exits, stops)
            if svc in STALE:
                STALE[svc](tw.e, elf, c)
            tw.run(c["label"])
            problems = [tw.problem] if tw.problem else compare(st, x86, tw, kept,
                                                               live_skips(c, st) if live else frozenset(),
                                                               vga, elf)
            taken.update(tw.taken)
            mode = "every poll exit" if irq else "no poll exit"
            line += f"; twin, {mode}: {'ok' if not problems else 'FAIL ' + '; '.join(problems)}"
            bad += bool(problems)
        print(line, flush=True)
    print(f"{svc}: exits taken " + ", ".join(f"{x:05X} {taken[x]}" for x in sorted(exits.values())))
    untested = [x for x in sorted(exits.values()) if not taken[x]]
    if untested:
        print(f"{svc}: exits no run takes: {' '.join(f'{x:05X}' for x in untested)}")
        bad += 1
    print(f"HLE386 {'FAIL' if bad else 'PASS'} {svc}{' (live)' if live else ''}")
    return 1 if bad else 0


def build_plant(name: str | None, live: bool = False) -> Path:
    """The host image with the program assembled under -DPLANT_<name> and, live, -DRT_LIVE
    (the runtime itself the sync build's: the captures are the lockstep's)."""
    out = REPO / ("build/hle386-live" if live and not name else "build/hle386-plant")
    out.mkdir(parents=True, exist_ok=True)
    defs = (f"-DPLANT_{name} " if name else "") + ("-DRT_LIVE" if live else "")
    env = ["sh", "-c", ". amiga/env.sh >/dev/null 2>&1; "
           f"$VASM -quiet -m68020 -Felf {defs} -o '{out}/root-hle.o' build/gen/root386.s && "
           f"make -s H386={out.relative_to(REPO)} {out.relative_to(REPO)}/comanche386.elf "
           f"'HOST386_OBJ=$(H386)/host_s.o $(H386)/host386.o $(H386)/entry386.o "
           f"$(patsubst src/runtime386/%.c,$(H386)/%.o,$(RT386_C)) {out.relative_to(REPO)}/root-hle.o'"]
    subprocess.run(env, cwd=REPO, check=True)
    return out / "comanche386.elf"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("service", nargs="*", help="the rows' services (all by default)")
    ap.add_argument("--visits", type=lambda s: [int(x) for x in s.split(",")])
    ap.add_argument("--plant")
    ap.add_argument("--live", action="store_true", help="the LIVE rows as the live builds assemble them")
    args = ap.parse_args()
    elf = build_plant(args.plant, args.live) if args.plant or args.live else H.ELF
    bad = 0
    for r in rows():
        if (not args.service or r["service"] in args.service) and (not args.live or r["service"] in LIVE):
            bad += check(r, elf, args.visits, args.live)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
