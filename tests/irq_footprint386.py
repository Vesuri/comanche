#!/usr/bin/env python3
"""The IRQ0 handler's measured footprint (P5, irq-plan I3 on the 386 contract).

Written for this project after X-Wing's tests/irq_monitor.py (pinned in
manifest/references.tsv), on tests/host386.py's lockstep.

Runs a milestone's host lockstep (it must still pass) and records:
- every guest memory access the IRQ0 handler makes, from its entry ((root, 3098h), the
  reflection to real mode, or (root, 3530h), the game's) by rt_poll to its return to
  rt_poll_back, by guest instruction;
- in a second run over the bytes the handler touched, every access by other code
  (main code, the other handlers, the runtime), by guest instruction or as the runtime.

Output tmp/irq/<milestone>.csv: who (irq or main), kind (r or w), first, last (linear,
hex), size, where ((root, offset) of the guest instruction, or `runtime`), count.
The static proof (translator/irq386.py) must cover every irq row, and every main row
meeting a handler-written byte (or writing a handler-read one) must be a sync access.
"""

from __future__ import annotations

import argparse
import bisect
import collections
import csv
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import host386 as H  # noqa: E402
import uc as U  # noqa: E402
from translator.decode import Reg  # noqa: E402

GATES = (0x3098, 0x3530)      # IRQ0's protected-mode handlers (docs/static-map.md, Surface)
OUT = H.REPO / "tmp/irq"
LABEL = re.compile(r"^R_([0-9A-F]{5})(?:_b)?_(\d+)$")


GAME = 0x3530                 # the game's handler: interpreted from its entry state
MAX_STEPS = 200_000
R32 = ("eax", "ecx", "edx", "ebx", "esp", "ebp", "esi", "edi")


class GuestView:
    """The interpreter's memory: guest RAM read from the 68k engine, writes kept aside
    (the 68k runs the handler itself), every data access recorded with its instruction."""

    def __init__(self, e, rec):
        self.e, self.over, self.rec, self.where, self.fetch = e, {}, rec, "", False

    def _byte(self, a):
        v = self.over.get(a)
        return self.e.read(H.GUEST + a, 1)[0] if v is None else v

    def __getitem__(self, k):
        if isinstance(k, slice):
            a, n = k.start & 0xFFFFFFFF, k.stop - k.start
            if not self.fetch:
                self.rec("r", a, n, self.where)
            if not any(a + j in self.over for j in range(n)) and a + n <= H.GUEST_BYTES:
                return self.e.read(H.GUEST + a, n)
            return bytes(self._byte(a + j) for j in range(n))
        self.rec("r", k, 1, self.where)
        return self._byte(k & 0xFFFFFFFF)

    def __setitem__(self, k, v):
        if isinstance(k, slice):
            a = k.start & 0xFFFFFFFF
            self.rec("w", a, len(v), self.where)
            for j, b in enumerate(v):
                self.over[a + j] = b
        else:
            self.rec("w", k, 1, self.where)
            self.over[k & 0xFFFFFFFF] = v


class Footprint(H.Host):
    def __init__(self, ref, elf, watch_main: list[tuple[int, int]] | None):
        super().__init__(ref, False, elf)
        self.rows = collections.Counter()
        self.depth = None             # a7 inside the handler's gate, else None
        self.handlers = collections.Counter()
        self.main_ranges = watch_main
        progs = {}
        for name, addr in self.elf.symbols.items():
            m = LABEL.match(name)
            if m:
                progs[addr] = (int(m.group(1), 16), int(m.group(2)))
        self.pcs = sorted(progs)
        self.pc_at = [progs[a] for a in self.pcs]
        self.code_lo, self.code_hi = self.elf.sym("__code"), self.elf.sym("__code_end")
        from translator.prog386 import Program
        self.prog = Program()

    def where(self, pc: int) -> str:
        if not self.code_lo <= pc < self.code_hi:
            return "runtime"
        k = bisect.bisect_right(self.pcs, pc) - 1
        block, n = self.pc_at[k]
        off = self.prog.blocks[block].offs[n]
        return f"{off:05X}"

    def guest_state(self):
        """The guest's 386 state at a leader's entry: registers in d0-d5, a4, a5, the rest
        in the state block below a6 (translator/lower386.py STATE_EQU)."""
        from translator import interp as I
        e, st = self.e, self.st
        a6 = e.reg_read(U.M68K["a6"])
        rd = lambda name, n: int.from_bytes(e.read(a6 + st[name], n), "big")  # noqa: E731
        regs = {n: e.reg_read(U.M68K[m]) for n, m in
                zip(("eax", "ecx", "edx", "ebx", "esp", "ebp", "esi", "edi"),
                    ("d0", "d1", "d2", "d3", "d4", "d5", "a4", "a5"))}
        cache = {}
        for s in ("es", "cs", "ss", "ds", "fs", "gs"):
            S = s.upper()
            regs[s] = rd(f"G_{S}", 2)
            cache[s] = ((rd(f"G_{S}H", 4) - a6) & 0xFFFFFFFF, bool(rd(f"G_{S}Z", 1)))
        regs.update(cr0=rd("G_CR0", 4), gdtb=rd("G_GDTB", 4), gdtl=rd("G_GDTL", 2),
                    idtb=rd("G_IDTB", 4), idtl=rd("G_IDTL", 2), flagsx=rd("G_FX", 2))
        ccr = rd("G_FL", 2)
        flags = {"CF": ccr & 1, "OF": ccr >> 1 & 1, "ZF": ccr >> 2 & 1, "SF": ccr >> 3 & 1,
                 "PF": 1 - bin(rd("G_PF", 1)).count("1") % 2, "AF": rd("G_AF", 1) >> 4 & 1,
                 "DF": rd("G_DF", 1) & 1, "IF": rd("G_IF", 1) & 1, "TF": rd("G_TF", 1) & 1}
        return I, regs, flags, cache

    def interpret_handler(self, ip: int) -> None:
        """Run the game's handler in the interpreter from the entry state to its iret."""
        I, regs, flags, cache = self.guest_state()

        def rec(kind, a, n, where):
            self.rows[("irq", kind, a, n, where)] += 1
        mem = GuestView(self.e, rec)
        s = I.State32(regs, flags, mem, cache, ip, strict=False)
        s.port_in = lambda port, w: 0xFF
        for _ in range(MAX_STEPS):
            base = s.cache["cs"][0]
            mem.where = f"{s.ip + 0x1800:05X}"     # image offset: EIP + PM_BASE (pm32 code)
            mem.fetch = True
            i = I.decode(bytes(mem[base + s.ip:base + s.ip + 16]), s.ip, 0, 32)
            if i.op == "dec" and isinstance(i.operands[0], Reg) and i.operands[0].name in R32:
                j = I.decode(bytes(mem[base + i.next_ip:base + i.next_ip + 16]), i.next_ip, 0, 32)
                if j.op == "jcc" and j.cc == "ne" and j.operands[0].target == i.ip:
                    # a delay loop (`dec r32; jne` to itself; no memory access): its
                    # last turn only, the same state at its exit
                    r = i.operands[0].name
                    s.regs[r] = 1 if s.regs[r] else 0
            mem.fetch = False
            I.execute(I.lift(i, 32 if s.cache["ss"][1] else 16), s, i.ip, i.next_ip)
            if i.op == "iret":
                return
        self.fail(f"the interpreted IRQ0 handler did not reach its iret (at {mem.where})")

    def install(self) -> None:
        e = self.e
        gates = {self.leaders[g]: g for g in GATES}
        back = self.elf.sym("rt_poll_back")
        self.mem_hook = None

        @U.MEM_CB
        def access(h, kind, addr, size, value, user):
            lin = addr - H.GUEST
            who = "irq" if self.depth is not None else "main"
            k = "w" if kind == 17 else "r"           # UC_MEM_WRITE 17, UC_MEM_READ 16
            self.rows[(who, k, lin, size, self.where(e.reg_read(U.M68K["pc"])))] += 1
            return True
        self.access = access

        @U.CODE_CB
        def edge(h, addr, size, user):
            a7 = e.reg_read(U.M68K["a7"])
            if addr in gates and self.depth is None:
                self.depth = a7
                self.handlers[gates[addr]] += 1
                if self.main_ranges is None and gates[addr] == GAME:
                    self.interpret_handler(GAME - 0x1800)
                elif self.main_ranges is None:
                    self.mem_hook = e.hook_range(U.HOOK_MEM_READ | U.HOOK_MEM_WRITE, access,
                                                 H.GUEST, H.GUEST + H.GUEST_BYTES - 1)
            elif addr == back and self.depth is not None and a7 == self.depth + 4:
                self.depth = None
                if self.mem_hook is not None:
                    e.unhook(self.mem_hook)
                    self.mem_hook = None
        self.edge = edge
        for g in gates:
            e.hook_range(U.HOOK_CODE, edge, g, g)
        e.hook_range(U.HOOK_CODE, edge, back, back)
        for lo, hi in self.main_ranges or []:
            e.hook_range(U.HOOK_MEM_READ | U.HOOK_MEM_WRITE, access, H.GUEST + lo, H.GUEST + hi)


def ranges(rows) -> list[tuple[int, int]]:
    out = []
    for a in sorted({a + k for (_, _, a, n, _) in rows for k in range(n)}):
        if out and a <= out[-1][1] + 1:
            out[-1][1] = a
        else:
            out.append([a, a])
    return [tuple(r) for r in out]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("milestone", nargs="?", default="m04-attract-external")
    ap.add_argument("--limit", type=float, default=3600)
    args = ap.parse_args()
    ms = args.milestone
    h = Footprint(H.Reference(ms), H.ELF, None)
    h.install()
    if h.run(ms, args.limit):
        print(f"IRQ FOOTPRINT FAIL {ms}: the lockstep failed")
        return 1
    irq = {r: n for r, n in h.rows.items() if r[0] == "irq"}
    rr = ranges(irq)
    print(f"IRQ0 handler runs {dict((f'{k:X}', v) for k, v in h.handlers.items())}, {len(irq)} access rows, {len(rr)} ranges")
    m = Footprint(H.Reference(ms), H.ELF, rr)
    m.install()
    if m.run(ms, args.limit):
        print(f"IRQ FOOTPRINT FAIL {ms}: the second lockstep failed")
        return 1
    rows = dict(irq)
    rows.update({r: n for r, n in m.rows.items() if r[0] == "main"})
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{ms}.csv"
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["who", "kind", "first", "last", "size", "where", "count"])
        for (who, k, a, n, where), c in sorted(rows.items(), key=lambda x: (x[0][0], x[0][2], x[0][1])):
            w.writerow([who, k, f"{a:06X}", f"{a + n - 1:06X}", n, where, c])
    print(f"IRQ FOOTPRINT {ms}: {len(rows)} rows ({path.relative_to(H.REPO)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
