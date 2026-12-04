"""Program mode for the 386 lowering (P4): the root as one 68020 program.

Written for this project after X-Wing's translator/cfg.py and emit.py (blocks, labels,
D1 calls and returns, the dispatcher fallback, the audit), on Comanche's map (P2).

Input: the P2 map (tmp/map: the root's decoded starts and their modes, indirect sites with
their traced targets, far references, code writes, the frozen poll points) and the root
image relocated at load segment `load` (the reference's 0824h by default; relocated words
become constants, as X-Wing's LOADSEG).

Blocks: a leader is an entry (the unpacked entry, each IDT gate of the map's snapshot,
each annotations/entries.csv row, an executed start that nothing in the program reaches:
build), a poll point, a
direct, far or traced indirect target, each entry of an annotations/computed-jumps.csv
table (the renderer's unrolled run: its entry follows a span's height, which the traces
reach only up to their tallest), the resume point past the name of each call to an
annotations/inline-args.csv callee, a code pointer stored as an immediate where an
indirect transfer reads its target (the object handlers), a constant loaded into the
register of an indirect call or jump (a damaged cockpit screen's routine), or the instruction after a transfer, a mode switch
(mov cr0), an SS load, an interrupt or a self-modified instruction. A block runs from its
leader to its first transfer or the next leader. Labels: R_<offset> (the image offset, 5
hex digits); 16-bit code has two versions, R_<offset>_w on a 16-bit stack and _b on a
32-bit one, entered through R_<offset>, which tests SS's size bit.

Control (D1): a near or far call pushes the guest return address and is `jsr`; ret, retf
and iret pop it into d7 and `rts`; the return site compares d7 (and CS for a far call)
with its own address and leaves through rt_ret_mismatch when they differ; a call whose
return address is not code (inline data the callee skips) dispatches the popped EIP;
`push imm32; jmp` (direct or indirect) with a code address pushed is a call returning
there (push call). An indirect
transfer indexes the annotations/computed-jumps.csv table that holds TABLE_MIN or more of
its traced targets, compares its target with the others, then leaves through the
dispatcher (rt_dispatch_near, _call, _far, _farcall). int is `jsr rt_int` with d7 the next
EIP and d6 the vector; faults, halts and a fall-through or target outside the map leave
through rt_fault, rt_halt and rt_unmapped. A self-modified instruction (code-writes.csv)
reads its written field from guest code memory when it runs (D16 live operands:
lower386.live_operands; the map shows only immediates and displacements written). A poll point tests G_IRQ first (rt_poll). 32-bit
code entered from outside (an entry, a far target, after an SS load) stops when SS is a
16-bit segment. At a VGA memory site (vga-sites.csv) memory goes through the runtime's
VGA model: loads and stores through rt_vga_ld<w> and rt_vga_st<w>, a string op through
rt_vga_string.

DF is 0 (the DF-0 contract, MEASURED: the program holds no std): string ops run forward
with no DF test, a std fails the build, and a POPF or IRET whose image sets DF is a trap
site (lower386 df0); the runtime stops on any other FLAGS image with DF set.

Blocks are laid out in offset order; a block whose last line branches to the next
block's entry falls through instead (the audit's `fall-through`).

Flags: liveness over the program's blocks (lower386.transfer per instruction); every flag
is live where a successor is unknown (an indirect or far transfer, a return, the runtime).
An int's successor is its next instruction (rt_int returns there; the flags it leaves
dead are stale in its frame and its service records, which the comparisons mask: d6's
upper word, int-dead.csv). A near ret whose routine is entered only by direct calls and
push calls keeps only its return sites' live flags (narrow_rets, step 16f), with two
runtime checks for what that assumes: the dispatcher stops entering such code, and the
unwinding past such a ret stops where the site needs a flag it did not keep.
A poll point needs only its own live flags (X-Wing's rule): an interrupt taken there
pushes stale values in the dead ones (__poll_dead), and its handler's iret restores them
dead; the runtime records each such FLAGS image for the comparisons (machine386.c
rt_flag_masks).
"""

from __future__ import annotations

import csv
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import lower386 as L
from .decode import Far, Imm, Insn, Mem, Reg, Rel, decode
from .ir import EXITS

REPO = Path(__file__).resolve().parent.parent
MAP = REPO / "tmp/map"
ROOT = "COMANCHE.EXE"
LOAD = 0x0824                       # MEASURED: the reference's load segment (feasibility)
NR_TAG = 0x4E52                     # d6's upper word from a narrowed ret (narrow_rets, 16f)
PM_BASE = 0x1800                    # 32-bit code: selector 20h at image offset 1800h
MODES = {1: "real", 2: "pm16", 4: "pm32"}
START = (1, 3)                      # sweep classes of a decoded start (tools/sweep.py)
XSTART = 3                          # ... that the traces executed
ALL = L.ALL
FLAG_BITS = {"CF": 0x1, "PF": 0x4, "AF": 0x10, "ZF": 0x40, "SF": 0x80, "OF": 0x800}
TRANSFERS = ("jmp", "jmpf", "jcc", "call", "callf", "ret", "retf", "iret", "int", "loop",
             "loope", "loopne", "hlt")
CODE_SEL = {"real": None, "pm16": 0x10, "pm32": 0x20}
# block ends that never fall through (call and int continue through their return check)
NO_FALL = ("jmp", "jmpf", "call", "callf", "ret", "retf", "iret", "int", "hlt")


def label(off: int, ver: str = "") -> str:
    return f"R_{off:05X}{'_' + ver if ver else ''}"


# A computed transfer with this many traced targets in one annotations/computed-jumps.csv
# table dispatches through it (Program.dispatch_table; open work 16b).
TABLE_MIN = 8


def table_label(base: int) -> str:
    return f"CJ_{base:05X}"


def ends_block(i: Insn) -> bool:
    o = i.operands[0] if i.operands else None
    return (i.op in TRANSFERS or
            (i.op == "mov" and isinstance(o, Reg) and o.name == "cr0") or
            (i.op in ("mov", "pop") and isinstance(o, Reg) and o.name == "ss"))


def loads_ss(i: Insn) -> bool:
    o = i.operands[0] if i.operands else None
    return i.op in ("mov", "pop") and isinstance(o, Reg) and o.name == "ss"


STACK_REGS = {"esp", "sp", "ebp", "bp"}


def touches_stack(i: Insn) -> bool:
    """Whether the instruction's IR depends on the stack segment's size: ESP or EBP read or
    written, an SS-based access, a transfer that pushes or pops (conservative)."""
    for op in L.lift(i, 32):
        if op.op in ("sload", "setflag", "label", "goto", "br"):
            continue
        if op.op in ("get", "put") and op.args[0] in STACK_REGS:
            return True
        if op.op not in ("get", "put"):
            if any(a == "ss" for a in op.args if isinstance(a, str)) or op.op in EXITS:
                return True
    return False


@dataclass
class Block:
    off: int
    mode: str
    offs: list[int]
    insns: list[Insn]
    succ: list[int] = field(default_factory=list)   # leader offsets
    unknown: bool = False                           # a successor outside the program's view
    live_in: set = field(default_factory=set)
    live_out: set = field(default_factory=set)


class Program:
    def __init__(self, load: int = LOAD, map_dir: Path = MAP):
        import sys
        sys.path.insert(0, str(REPO / "tools"))
        import comanche_model as CM
        import root_model as RM
        self.load = load
        root = RM.root()
        self.image = bytes(CM.relocated(root, load))
        cls = (map_dir / f"{ROOT}.cls").read_bytes()
        modes = (map_dir / "modes.bin").read_bytes()
        self.mode: dict[int, str] = {}
        self.insn: dict[int, Insn] = {}
        self.executed = {off for off, c in enumerate(cls) if c == XSTART}
        with HLE.open() as f:                   # the hand-optimised routines (D17)
            self.hle = [r for r in csv.DictReader(f)]
        # the root's rows: native twins (twin_rows), entered at their entries' leaders
        self.twins = [r for r in self.hle if r["module"] == "root"]
        self.twin_entry: dict[int, tuple[str, int]] = {
            int(x, 16): (r["service"], k) for r in self.twins for k, x in enumerate(r["entries"].split())}
        for off, c in enumerate(cls):
            if c in START:
                mode = MODES[modes[off]]
                bits = 32 if mode == "pm32" else 16
                ip = off - PM_BASE if mode == "pm32" else off
                if mode != "pm32" and off > 0xFFFF:
                    raise ValueError(f"16-bit code at image offset {off:x} is past 64 KiB")
                raw = self.image[off:off + 16]
                self.insn[off] = decode(raw + bytes(16), ip, 0, bits)
                self.mode[off] = mode
        rows = lambda name: list(csv.DictReader((map_dir / name).open()))  # noqa: E731
        self.indirect: dict[int, list[int]] = {}
        for r in rows("indirect.csv"):
            if r["module"] == ROOT:
                self.indirect[int(r["offset"], 16)] = [
                    int(t, 16) for t in r["traced_targets"].split() if not t.startswith("-")]
        self.far: dict[int, tuple[str, int]] = {}
        for r in rows("far-refs.csv"):
            if r["unit"] == ROOT and r["resolved"]:
                mode, t = r["resolved"].split()
                self.far[int(r["offset"], 16)] = (mode, int(t, 16))
        self.smc = {int(r["offset"], 16) for r in rows("code-writes.csv") if r["module"] == ROOT}
        # each one's written field (D16): (imm or disp, its offset in the instruction, bytes)
        self.fields: dict[int, tuple[str, int, int]] = {}
        for r in rows("code-writes.csv"):
            if r["module"] != ROOT:
                continue
            off = int(r["offset"], 16)
            w = sorted(int(x, 16) - off for x in r["written"].split())
            if r["fields"] not in ("imm", "disp") or w != list(range(w[0], w[-1] + 1)):
                raise ValueError(f"{off:05X}: written bytes {r['written']} are not one {r['fields']} field")
            self.fields[off] = (r["fields"], w[0], len(w))
        self.polls = {int(r["offset"], 16) for r in rows("poll-points.csv") if r["module"] == ROOT}
        # the VGA memory sites (tools/surface.py): their accesses go through the VGA model
        self.vga = {int(r["offset"], 16) for r in rows("vga-sites.csv") if r["module"] == ROOT}
        self.gates = {int(r["offset"], 16) for r in rows("poll-points.csv")
                      if r["module"] == ROOT and r["kind"] == "gate"}
        self.entries = {RM.ENTRY[1], RM.PM_ENTRY} | self.gates
        # annotations/entries.csv: code no trace and no gate of the map's snapshot reaches
        with (REPO / "annotations/entries.csv").open() as f:
            for r in csv.DictReader(f):
                off = int(r["offset"], 16)
                if r["module"] == ROOT:
                    if self.mode.get(off) != r["mode"]:
                        raise ValueError(f"annotations/entries.csv {off:05X}: no decoded {r['mode']} start")
                    self.entries.add(off)
        # annotations/computed-jumps.csv: every entry of a `lea reg,[reg*stride+EIP]; jmp reg`
        # table is a leader, traced or not
        self.table_entries: set[int] = set()
        self.tables: list[tuple[int, int, int]] = []      # (base offset, stride, entries)
        self.tables_used: set[int] = set()
        with (REPO / "annotations/computed-jumps.csv").open() as f:
            for r in csv.DictReader(f):
                if r["module"] != ROOT:
                    continue
                base, stride = int(r["base"], 16), int(r["stride"])
                if stride & (stride - 1) or not 1 <= stride <= 256:
                    raise ValueError(f"annotations/computed-jumps.csv {base:05X}: stride {stride} "
                                     "is no power of two up to 256")
                self.tables.append((base, stride, int(r["entries"])))
                for k in range(int(r["entries"])):
                    off = base + k * stride
                    if self.mode.get(off) != "pm32":
                        raise ValueError(f"annotations/computed-jumps.csv {base:05X}: entry {k} "
                                         f"({off:05X}) is no decoded pm32 start")
                    self.table_entries.add(off)
        self.resumes = self.inline_resumes()
        self.stored = self.stored_pointers()
        self.consts = self.register_constants()
        self.build()

    def inline_resumes(self) -> set[int]:
        """annotations/inline-args.csv: the callee returns past the name after the call, so
        the resume point of each direct call to it is a leader, executed or not (a mission's
        load, losing one, the consoles: no milestone passes them)."""
        with (REPO / "annotations/inline-args.csv").open() as f:
            callees = {int(r["callee"], 16): r["kind"] for r in csv.DictReader(f) if r["module"] == ROOT}
        if set(callees.values()) - {"asciiz"}:
            raise ValueError("annotations/inline-args.csv: a kind other than asciiz")
        out: set[int] = set()
        for off, i in self.insn.items():
            o = i.operands[0] if i.operands else None
            if i.op != "call" or not isinstance(o, Rel) or self.off_of(i, o.target) not in callees:
                continue
            ret = self.image.index(b"\0", off + i.size) + 1
            if self.mode.get(ret) != self.mode[off]:
                raise ValueError(f"{off:05X}: the call's resume point past its name ({ret:05X}) is "
                                 f"no decoded {self.mode[off]} start")
            out.add(ret)
        return out

    def stored_pointers(self) -> set[int]:
        """Code pointers stored as immediates (`mov dword [slot], imm`, `mov dword
        [idx*4+table], imm`) into a slot or table that an indirect call or jump reads its
        target from, directly or by `mov reg,[...]` within three instructions before it:
        the object handlers the game assigns by type (root, 24B27h-24D1Bh). Each is a
        leader, executed or not; tools/sweep.py's pointer_stores decodes the same ones."""
        slots, tables = set(), set()

        def note(m) -> None:
            if isinstance(m, Mem) and m.base is None:
                if m.index is None:
                    slots.add(m.disp)
                elif m.scale == 4:
                    tables.add(m.disp)
        before = {off + i.size: off for off, i in self.insn.items()}
        for site in self.indirect:
            i = self.insn.get(site)
            if i is None or self.mode[site] != "pm32" or i.op not in ("call", "jmp"):
                continue
            o = i.operands[0]
            if isinstance(o, Mem):
                note(o)
                continue
            at = site
            for _ in range(3):
                p = before.get(at)
                if p is None:
                    break
                q = self.insn[p]
                if q.op == "mov" and q.operands[0] == o and isinstance(q.operands[1], Mem):
                    note(q.operands[1])
                    break
                at = p
        out = set()
        for off, i in self.insn.items():
            if self.mode[off] != "pm32" or i.op != "mov" or len(i.operands) != 2:
                continue
            d, s = i.operands
            if not (isinstance(d, Mem) and d.width == 32 and d.base is None and isinstance(s, Imm)):
                continue
            if (d.index is None and d.disp in slots) or (d.index and d.scale == 4 and d.disp in tables):
                t = (s.value & 0xFFFFFFFF) + PM_BASE
                if self.mode.get(t) == "pm32":
                    out.add(t)
        return out

    def register_constants(self) -> set[int]:
        """The constants an indirect `call reg` or `jmp reg` can reach (the cockpit screens'
        calls: `mov eax, 7700h; call eax` at (root, 0EF48h) and 0EF85h, a screen's routine
        while its byte at 19ECEh/19ECFh is negative, its damage (INFERRED): a crash into a hill
        or enemy fire takes it): every `mov reg, imm` in the straight run of up to six instructions before
        the site, stopping at any other write of reg or a transfer that does not fall
        through, past a constant only when a conditional jump between it and the site can
        skip what follows. Each is a leader, executed or not; tools/sweep.py's constants
        decodes the same ones."""
        before = {off + i.size: off for off, i in self.insn.items()}
        stops = ("jmp", "jmpf", "call", "callf", "ret", "retf", "iret")
        out = set()
        for site in self.indirect:
            i = self.insn.get(site)
            if i is None or i.op not in ("call", "jmp") or not isinstance(i.operands[0], Reg):
                continue
            reg, at = i.operands[0], site
            for _ in range(6):
                p = before.get(at)
                if p is None or self.insn[p].op in stops:
                    break
                q = self.insn[p]
                if q.operands and q.operands[0] == reg and q.op not in ("cmp", "test", "push"):
                    if q.op != "mov" or not isinstance(q.operands[1], Imm):
                        break
                    t = self.off_of(q, q.operands[1].value & L.MASK[q.osize])
                    if self.mode.get(t) == self.mode[site]:
                        out.add(t)
                    if not any(self.insn[k].op in ("jcc", "jcxz", "loop", "loope", "loopne")
                               for k in range(p + q.size, site) if k in self.insn):
                        break
                at = p
        return out

    # -- addresses ---------------------------------------------------------------------
    @staticmethod
    def off_of(i: Insn, ip: int) -> int:
        return ip + PM_BASE if i.bits == 32 else ip

    def site(self, i: Insn) -> int:
        return self.off_of(i, i.ip)

    def mapped(self, off: int) -> bool:
        return off in self.insn

    def far_target(self, off: int) -> int | None:
        r = self.far.get(off)
        return r[1] if r else None

    # -- blocks ------------------------------------------------------------------------
    def build(self) -> None:
        """Leaders and blocks; then every executed start no block reaches (an interrupt
        handler the game installs at run time, the target of a self-modified branch)
        becomes an entry from outside, the head of each such run first."""
        self.trace_entries: set[int] = set()
        for _ in range(8):
            self.build_blocks()
            covered = {o for b in self.blocks.values() for o in b.offs}
            run = self.executed - covered
            heads = {o for o in run if not any(o - k in run and o - k in self.insn and
                                               self.insn[o - k].size == k for k in range(1, 16))}
            if not heads:
                break
            self.trace_entries |= heads
            self.entries |= heads
        self.liveness()

    def find_push_calls(self) -> dict[int, int]:
        """`push imm32` then `jmp` (direct, or indirect: the renderer's computed entries into
        its unrolled runs), the pushed value a decoded start of the same mode: a call whose
        return address is pushed by hand (the callee's ret comes back there). jmp offset ->
        the return's offset."""
        out = {}
        for off, i in self.insn.items():
            j = self.insn.get(off + i.size)
            if (i.op == "push" and i.operands and isinstance(i.operands[0], Imm) and j is not None
                    and j.op == "jmp" and i.bits == j.bits):
                ret = self.off_of(i, i.operands[0].value & L.MASK[i.osize])
                if ret in self.insn and self.mode.get(ret) == self.mode.get(off):
                    out[off + i.size] = ret
        return out

    def build_blocks(self) -> None:
        if not hasattr(self, "push_calls"):
            self.push_calls = self.find_push_calls()
        lead = set(self.entries) | self.polls | set(self.push_calls.values()) | self.table_entries
        lead |= self.resumes | self.stored | self.consts
        lead |= {t for ts in self.indirect.values() for t in ts}
        lead |= {t for _, t in self.far.values()}
        for off, i in self.insn.items():
            o = i.operands[0] if i.operands else None
            if isinstance(o, Rel):
                lead.add(self.off_of(i, o.target))
            if ends_block(i) or off in self.smc:
                lead.add(off + i.size)
        self.leaders = {x for x in lead if self.mapped(x)}
        # 32-bit code entered from outside: the stack size guard
        outside = set(self.entries) | {t for _, t in self.far.values()}
        outside |= {t for s, ts in self.indirect.items() if self.mode.get(s) != "pm32" for t in ts}
        self.guarded = {x for x in self.leaders if self.mode[x] == "pm32" and x in outside}
        for off, i in self.insn.items():
            if loads_ss(i) and self.mode.get(off + i.size) == "pm32":
                self.guarded.add(off + i.size)
        # an entry that loads SS before anything touches the stack needs no guard (the
        # extender's switch to protected mode: cli, the data selectors, then SS); the
        # leader after the load is guarded above
        for x in sorted(self.guarded):
            k = x
            while k in self.insn and self.mode.get(k) == "pm32":
                i = self.insn[k]
                if loads_ss(i) and i.op == "mov":
                    self.guarded.discard(x)
                    break
                if touches_stack(i) or ends_block(i) or (k != x and k in self.leaders):
                    break
                k += i.size
        self.blocks: dict[int, Block] = {}
        for x in sorted(self.leaders):
            offs, k = [], x
            while True:
                i = self.insn[k]
                offs.append(k)
                if ends_block(i) or k in self.smc:
                    break
                n = k + i.size
                if n in self.leaders or not self.mapped(n) or self.mode[n] != self.mode[x]:
                    break
                k = n
            b = Block(x, self.mode[x], offs, [self.insn[k] for k in offs])
            self.successors(b)
            self.blocks[x] = b

    def successors(self, b: Block) -> None:
        last, off = b.insns[-1], b.offs[-1]
        o = last.operands[0] if last.operands else None
        nxt = off + last.size
        succ: list[int] = []
        unknown = False
        if off in self.smc and last.op == "jmpf":
            unknown = True                      # a live far target
        elif off in self.smc:
            succ = [nxt]                        # a live operand, then the next instruction
        elif last.op == "jcc" or last.op.startswith("loop"):
            succ = [self.off_of(last, o.target), nxt]
        elif last.op in ("jmp", "call"):
            if isinstance(o, Rel):
                succ = [self.off_of(last, o.target)]   # (a push call returns through its ret)
            else:
                succ, unknown = list(self.indirect.get(off, [])), True
        elif last.op in ("jmpf", "callf"):
            t = self.far_target(off) if isinstance(o, Far) else None
            if t is None:
                unknown = True
            else:
                succ = [t]
        elif last.op == "int":
            succ = [nxt]                        # rt_int returns past it (16f)
        elif last.op in ("ret", "retf", "iret", "hlt"):
            unknown = True
        else:
            succ = [nxt]
        b.unknown = unknown or any(not self.mapped(s) for s in succ)
        b.succ = [s for s in succ if self.mapped(s)]

    def stacks(self, b: Block) -> tuple[int, ...]:
        return (32,) if b.mode == "pm32" else (16, 32)

    def block_live_in(self, b: Block, live_out: set) -> set:
        out = set()
        for st in self.stacks(b):
            live = set(live_out)
            for i in reversed(b.insns):
                live = L.transfer(i, st, live)
            out |= live
        return out

    def narrow_rets(self) -> None:
        """The near rets whose live flags are their return sites' (step 16f). A ret's region
        is every block it is reached from by the flow inside a routine: a call (direct,
        indirect, far or a push call) steps to its return site, a ret, retf or iret ends.
        A ret is narrowed when its region holds no block entered from outside (an entry, a
        computed-jump or traced indirect target, a far target, a resume point, a stored
        pointer, an indirect push call, a self-modified site, 16-bit or real-mode code),
        every block of it without a predecessor is a call target and no call to a call
        target in it returns past inline data: then it returns only to those calls' return
        sites, whose live flags are its own. What could break that stops loudly instead:
        the dispatcher entering a block of a narrowed region (the leader table's bit 3,
        machine386.c code_at), and a ret of one returning past its call to an enclosing
        one whose return site needs a flag it did not keep (the ret passes its kept flags
        in d6 to rt_ret_mismatch's unwinding, which checks __leader_live: machine386.c
        rt_unwind_check_c).
        Sets ret_sites (ret -> return sites) and narrow_blocks."""
        B = self.blocks
        callers: dict[int, list[int | None]] = {}
        intra: dict[int, list[int]] = {}
        for x, b in B.items():
            i, off = b.insns[-1], b.offs[-1]
            o = i.operands[0] if i.operands else None
            nxt = off + i.size
            if i.op in ("call", "callf"):
                if i.op == "call" and isinstance(o, Rel) and off not in self.smc:
                    callers.setdefault(self.off_of(i, o.target), []).append(nxt if nxt in B else None)
                intra[x] = [nxt] if nxt in B else []
            elif off in self.push_calls and isinstance(o, Rel):
                rs = self.push_calls[off]
                callers.setdefault(self.off_of(i, o.target), []).append(rs if rs in B else None)
                intra[x] = [rs] if rs in B else []
            elif i.op in ("ret", "retf", "iret"):
                intra[x] = []
            else:
                intra[x] = list(b.succ)
        preds: dict[int, set[int]] = {x: set() for x in B}
        for x, ss in intra.items():
            for s in ss:
                preds[s].add(x)
        outside = set(self.entries) | self.table_entries | self.resumes | self.stored | self.consts
        outside |= {t for ts in self.indirect.values() for t in ts} | {t for _, t in self.far.values()}
        outside |= {x for x, b in B.items() if b.mode != "pm32" or any(o in self.smc for o in b.offs)
                    or (b.offs[-1] in self.push_calls and not isinstance(b.insns[-1].operands[0], Rel))}
        self.intra = intra                      # for the audit (audit: narrowed rets)
        self.ret_sites: dict[int, list[int]] = {}
        self.narrow_blocks: set[int] = set()
        for r, b in B.items():
            if b.insns[-1].op != "ret":
                continue
            region, work = set(), [r]
            while work:
                x = work.pop()
                if x not in region:
                    region.add(x)
                    work += preds[x]
            if any(x in outside or (not preds[x] and x not in callers) for x in region):
                continue
            targets = [t for t in region if t in callers]
            sites = [rs for t in targets for rs in callers[t]]
            if None in sites:
                continue
            self.ret_sites[r] = sorted(set(sites))
            self.narrow_blocks |= region

    def liveness(self) -> None:
        if not hasattr(self, "push_calls"):
            self.push_calls = self.find_push_calls()
        self.narrow_rets()
        for b in self.blocks.values():
            b.live_in = set()
        preds: dict[int, list[int]] = {x: [] for x in self.blocks}
        for b in self.blocks.values():
            for s in b.succ + self.ret_sites.get(b.off, []):
                preds[s].append(b.off)
        work = list(self.blocks)
        while work:
            x = work.pop()
            b = self.blocks[x]
            sites = self.ret_sites.get(x)
            out = set() if sites is not None else set(ALL) if b.unknown else set()
            for s in b.succ + (sites or []):
                out |= self.blocks[s].live_in
            b.live_out = out
            new = self.block_live_in(b, out)   # a poll point: its own live flags (X-Wing)
            if new != b.live_in:
                b.live_in = new
                work += preds[x]

    # -- lowering ----------------------------------------------------------------------
    def lower_block(self, b: Block, ver: str, stats: Counter) -> tuple[list[str], list[str]]:
        stack = 32 if b.mode == "pm32" or ver == "b" else 16
        tag = label(b.off, ver)
        ex = ProgramExits(self, b)
        insns = b.insns
        vga = frozenset(i.ip for o, i in zip(b.offs, insns) if o in self.vga)
        live = {i.ip: (self.fields[o][0], i.ip + self.fields[o][1], self.fields[o][2])
                for o, i in zip(b.offs, insns) if o in self.fields}
        lines, cold = L.lower_run(insns, tag, stack, b.live_out, ex, stats, vga, live, df0=True)
        if b.insns[-1].op not in NO_FALL:
            lines += ex.goto(b.offs[-1] + b.insns[-1].size)
        return lines, cold

    def entry(self, b: Block, stats: Counter) -> list[str]:
        """The leader's entry: the poll check, then the stack size test or guard."""
        x = b.off
        lab = label(x)
        ip = self.insn[x].ip
        out = [f"{lab}:"]
        if x in self.polls:
            out += ["\ttst.b G_IRQ(a6)", f"\tbeq.s {lab}_np", f"\tmove.l #{L.hx(ip)},d7",
                    "\tjsr rt_poll", f"{lab}_np:"]
            stats["poll check"] += 1
        if b.mode != "pm32":
            out += ["\ttst.b G_SSZ(a6)", f"\tbne {label(x, 'b')}"]
            stats["stack size test"] += 1
        elif x in self.guarded:
            out += ["\ttst.b G_SSZ(a6)", f"\tbeq {lab}_s16"]
            stats["stack size guard"] += 1
        if x in self.twin_entry:
            # a native twin's entry (annotations/hle.csv): the twin from the guest state
            # here, d7 = this leader's index in the row's entries; the generated block
            # stays as the twin's tests' baseline (tests/m68k_prog386.py clears twin_entry)
            svc, k = self.twin_entry[x]
            out += [f"\tmove.l #{k},d7", f"\tjmp hle_{svc}"]
            stats["twin entry"] += 1
        return out

    def block_text(self, x: int, stats: Counter) -> list[str]:
        """The leader's entry and its block (both versions for 16-bit code), each version's
        cold exits after it; branches sized (size_branches)."""
        b = self.blocks[x]
        out = self.entry(b, stats)
        if b.mode == "pm32":
            lines, cold = self.lower_block(b, "", stats)
            out += lines + cold
            if x in self.guarded:
                out += [f"{label(x)}_s16:", f"\tmove.l #{L.hx(b.insns[0].ip)},G_EIP(a6)",
                        "\tjmp rt_trap"]
        else:
            for ver in ("w", "b"):
                lines, cold = self.lower_block(b, ver, stats)
                out += [f"{label(x, ver)}:"] + lines + cold
        size_branches(out)
        return out

    def generate(self) -> tuple[list[str], Counter]:
        """The program text (blocks in image order) and its audit counters."""
        stats: Counter = Counter()
        text: list[str] = []
        self.dispatch_sites: list[int] = []
        for x in sorted(self.blocks):
            b = self.blocks[x]
            t = self.block_text(x, stats)
            audit_lines(t, b, stats)
            if any("rt_dispatch" in y for y in t):
                self.dispatch_sites.append(b.offs[-1])
            # the previous block's last line a branch to this one's entry: it falls through
            if text and text[-1] == f"\tbra.l {label(x)}":
                text.pop()
                stats["fall-through"] += 1
            text += t
            stats["guest instructions"] += len(b.insns)
            stats["blocks"] += 1
        stats["trace entry"] = len(self.trace_entries)
        return text, stats

    def dispatch_table(self, targets: list[int]) -> tuple[int, int, int] | None:
        """The computed-jump table (annotations/computed-jumps.csv) a computed transfer's
        traced targets fall in, when TABLE_MIN or more of them are its entries."""
        for t in self.tables:
            base, stride, n = t
            if sum(1 for x in targets if base <= x < base + stride * n and (x - base) % stride == 0) >= TABLE_MIN:
                return t
        return None

    def table_text(self) -> list[str]:
        """Each dispatch table a transfer uses: its entries' labels in order (every entry a
        pm32 leader: the audit's computed-jump entries)."""
        out = []
        for base, _, _ in self.tables:
            if base in self.tables_used:
                out += self.table_lines(base)
        return out

    def table_lines(self, base: int) -> list[str]:
        _, stride, n = next(t for t in self.tables if t[0] == base)
        return [f"{table_label(base)}:"] + [f"\tdc.l\t{label(base + k * stride)}" for k in range(n)]

    def leader_table(self) -> list[str]:
        """Every leader for the runtime's dispatcher, in offset order: its offset with its
        code mode in the top byte (1 real, 2 16-bit, 4 32-bit protected; 8 a narrowed ret's
        region, Program.narrow_rets), its label."""
        bit = {"real": 1, "pm16": 2, "pm32": 4}
        out = ["__leaders:"]
        for x in sorted(self.blocks):
            m = bit[self.blocks[x].mode] | (8 if x in self.narrow_blocks else 0)
            out.append(f"\tdc.l\t${m << 24 | x:x},{label(x)}")
        out += ["\tdc.l\t-1,0", "__leaders_end:"]
        # each leader's live status flags as FLAGS bits, in the same order (16f: the
        # unwinding past a narrowed ret checks them against what it kept)
        out += ["__leader_live:"] + [f"\tdc.w\t${sum(FLAG_BITS[f] for f in self.blocks[x].live_in):x}"
                                     for x in sorted(self.blocks)]
        return out


    def poll_table(self) -> list[str]:
        """The poll points' offsets in order, for the runtime's visit counts (sync builds),
        and each one's dead status flags as FLAGS bits (__poll_dead): an interrupt taken
        there pushes stale values in those bits, which the comparisons mask."""
        out = ["__polls:", f"\tdc.l\t{len(self.polls)}"]
        out += [f"\tdc.l\t${x:x}" for x in sorted(self.polls)]
        out += ["__poll_dead:"]
        out += [f"\tdc.w\t${sum(FLAG_BITS[f] for f in ALL - self.blocks[x].live_in):x}"
                for x in sorted(self.polls)]
        return out + ["\teven"]


BRANCH = re.compile(r"^\t(b(?:ra|sr|eq|ne|cs|cc|vs|vc|mi|pl|lt|ge|le|gt|hi|ls))\s+(\S+)$")


def size_branches(lines: list[str]) -> None:
    """An unsized branch to a label of the same block's text is .w, to another block .l:
    vasm does not converge relaxing a program this size (X-Wing's emit.size_branches)."""
    local = {x[:-1] for x in lines if x.endswith(":") and not x.startswith("\t")}
    for k, x in enumerate(lines):
        m = BRANCH.match(x)
        if m:
            lines[k] = f"\t{m.group(1)}.{'w' if m.group(2) in local else 'l'} {m.group(2)}"


SPILL = re.compile(r"^\t(move|movem)\S*\s+\S*(-\(a7\)|\(a7\)\+)")


INSN_LABEL = re.compile(r"^R_[0-9A-F]{5}(?:_[wb])?_(\d+)(?:_\d+)?:$")


def audit_lines(text: list[str], b: Block, stats: Counter) -> None:
    """Counters over a block's generated text; a native-stack temporary counts as a spill
    of the guest instruction whose lowering holds it (its labels, lower386.lower_run)."""
    k = None
    for x in text:
        if not x.startswith("\t"):
            m = INSN_LABEL.match(x)
            k = int(m.group(1)) if m else None
            continue
        if "jsr __flags_word" in x:
            stats["full-flag materialization"] += 1
        if SPILL.match(x):
            op = b.insns[k].op if k is not None and k < len(b.insns) else "entry"
            stats[f"spill: {op}"] += 1
        stats["68k lines"] += 1


class ProgramExits(L.TestExits):
    """Program mode: transfers go to the leaders' labels (module docstring)."""

    def __init__(self, prog: Program, b: Block):
        self.p, self.b = prog, b

    def goto(self, off: int) -> list[str]:
        """A fall-through into the leader at off (its entry: poll, stack size)."""
        if off not in self.p.blocks:
            ip = off - PM_BASE if self.b.mode == "pm32" else off
            return [f"\tmove.l #{L.hx(ip)},d7", "\tjmp rt_unmapped"]
        return [f"\tbra {label(off)}"]

    def target(self, lw, ip: int) -> int:
        return self.p.off_of(lw.i, ip)

    def push_call(self, lw, off: int) -> list[str] | None:
        """The jmp of a push call (Program.find_push_calls): jsr, the return check against
        the pushed address, then its leader."""
        site = self.p.site(lw.i)
        ret = self.p.push_calls.get(site)
        if ret is None or off not in self.p.blocks:
            return None
        lw.stats["push call"] += 1
        ip = self.p.insn[ret].ip
        return [f"jsr {label(off)}"] + self.ret_check(lw, ip) + [x.strip() for x in self.goto(ret)]

    def branch(self, lw, target: int) -> str | None:
        off = self.target(lw, target)
        return label(off) if off in self.p.blocks else None

    def jump(self, lw, target: int) -> list[str]:
        off = self.target(lw, target)
        pc = self.push_call(lw, off)
        if pc is not None:
            return pc
        if off in self.p.blocks:
            return [f"bra {label(off)}"]
        lw.stats["unmapped exit"] += 1
        return [f"move.l #{L.hx(target)},d7", "jmp rt_unmapped"]

    def ret_check(self, lw, ret: int, cs: int | None = None) -> list[str]:
        lw.stats["return check"] += 1
        out = [f"cmp.l #{L.hx(ret)},d7", "bne rt_ret_mismatch"]
        if cs is not None:
            out += [f"cmp.w #{L.hx(cs)},G_CS(a6)", "bne rt_ret_stop"]
        return out

    def call(self, lw, target: int) -> list[str]:
        off = self.target(lw, target)
        ret = lw.i.next_ip & L.MASK[lw.i.osize]
        if off not in self.p.blocks:
            lw.stats["unmapped exit"] += 1
            return [f"move.l #{L.hx(target)},d7", "jmp rt_unmapped"]
        if self.p.site(lw.i) + lw.i.size not in self.p.blocks:
            # the return address is not code (inline data after the call: the callee pops
            # it, walks the data and returns past it): the popped EIP is a computed
            # target, dispatched (a non-leader stops there)
            lw.stats["return past inline data"] += 1
            return [f"jsr {label(off)}", "jmp rt_dispatch_near"]
        return [f"jsr {label(off)}"] + self.ret_check(lw, ret) + self.after(lw)

    def after(self, lw) -> list[str]:
        """Continue at the instruction after (a return site)."""
        return [x.strip() for x in self.goto(self.p.site(lw.i) + lw.i.size)]

    def chain(self, lw, op: str) -> list[str]:
        """The site's traced targets: those in a computed-jump table through the table
        (d7 - base, rotated right by log2 stride, so a target below the base or between
        entries is out of range: a bounded index), the rest compared one by one."""
        out = []
        targets = [t for t in self.p.indirect.get(self.p.site(lw.i), [])
                   if t in self.p.blocks and self.p.mode[t] == self.b.mode]
        tab = self.p.dispatch_table(targets) if self.b.mode == "pm32" else None
        if tab is not None:
            base, stride, n = tab
            self.p.tables_used.add(base)
            lw.stats["dispatch table"] += 1
            skip = lw.local()
            shift = stride.bit_length() - 1
            out += ["move.l d7,d6", f"sub.l #{L.hx(self.p.insn[base].ip)},d6"]
            out += [f"ror.l #{shift},d6"] if shift else []
            out += [f"cmp.l #{n - 1},d6", f"bhi {skip}", f"lea {table_label(base)},a0",
                    "movea.l (0,a0,d6.l*4),a0"]
            out += ["jsr (a0)", f"bra {lw.c.label}_back"] if op == "jsr" else ["jmp (a0)"]
            out += [f"{skip}:"]
            targets = [t for t in targets if not (base <= t < base + stride * n and (t - base) % stride == 0)]
        for t in targets:
            ip = self.p.insn[t].ip
            if op == "jsr":
                skip = lw.local()
                out += [f"cmp.l #{L.hx(ip)},d7", f"bne {skip}", f"jsr {label(t)}",
                        f"bra {lw.c.label}_back", f"{skip}:"]
            else:
                out += [f"cmp.l #{L.hx(ip)},d7", f"beq {label(t)}"]
        return out

    def jump_reg(self, lw, kind: str) -> list[str]:
        i = lw.i
        if kind == "ret" or i.op in ("retf", "iret"):
            # d6 for rt_ret_mismatch's unwinding (16f): a narrowed ret's kept status flags
            # tagged NR_TAG, any other's 0
            if i.op == "ret" and self.b.off in self.p.ret_sites:
                lw.stats["narrowed ret"] += 1
                kept = sum(FLAG_BITS[f] for f in self.b.live_out)
                return [f"move.l #${NR_TAG << 16 | kept:x},d6", "rts"]
            return ["moveq #0,d6", "rts"]
        ret = i.next_ip & L.MASK[i.osize]
        if kind == "jump" and self.p.site(i) in self.p.push_calls:
            # a push call through a computed target: jsr'd, checked against the pushed address
            r = self.p.push_calls[self.p.site(i)]
            lw.stats["dispatcher exit"] += 1
            lw.stats["push call"] += 1
            return self.chain(lw, "jsr") + ["jsr rt_dispatch_call", f"{lw.c.label}_back:"] + \
                self.ret_check(lw, self.p.insn[r].ip) + [x.strip() for x in self.goto(r)]
        if kind == "jump":
            lw.stats["dispatcher exit"] += 1
            return self.chain(lw, "bra") + ["jmp rt_dispatch_near"]
        if kind == "call":
            lw.stats["dispatcher exit"] += 1
            return self.chain(lw, "jsr") + ["jsr rt_dispatch_call", f"{lw.c.label}_back:"] + \
                self.ret_check(lw, ret) + self.after(lw)
        # far: CS is loaded, d7 = EIP; the caller's CS is its mode's code segment
        o = i.operands[0] if i.operands else None
        t = self.p.far_target(self.p.site(i)) if isinstance(o, Far) else None
        cs = CODE_SEL[self.b.mode] or self.p.load
        if t is not None and t in self.p.blocks:
            if i.op == "jmpf":
                return [f"bra {label(t)}"]
            return [f"jsr {label(t)}"] + self.ret_check(lw, ret, cs) + self.after(lw)
        lw.stats["dispatcher exit"] += 1
        if i.op == "jmpf":
            return ["jmp rt_dispatch_far"]
        return ["jsr rt_dispatch_farcall"] + self.ret_check(lw, ret, cs) + self.after(lw)

    def int(self, lw, vector: int, next_ip: int) -> list[str]:
        """d6's upper word: the status flags dead after it (16f), stale in its frame and its
        service records (int-dead.csv: the replay's service hash masks them too)."""
        dead = sum(FLAG_BITS[f] for f in ALL - set(lw.c.live))
        if hasattr(self.p, "int_dead"):
            self.p.int_dead[self.p.site(lw.i)] = (lw.i.size, dead)
        return [f"move.l #{L.hx(next_ip)},d7", f"move.l #{L.hx(dead << 16 | vector)},d6", "jsr rt_int"] + \
            self.ret_check(lw, next_ip) + self.after(lw)

    def fault(self, lw, vector: int) -> list[str]:
        return [f"move.l #{L.hx(lw.i.ip)},d7", f"move.l #{L.hx(vector)},d6", "jmp rt_fault"]

    def halt(self, lw) -> list[str]:
        return [f"move.l #{L.hx(lw.i.next_ip)},d7", "jmp rt_halt"]


# -- make gen386: the program, its audit and coverage ----------------------------------

OUT = REPO / "build/gen"
AUDIT = REPO / "tests/audit386.csv"
HLE = REPO / "annotations/hle.csv"
TWINS = REPO / "src/hle386"             # a root row's twin: <service>.s, label hle_<service>


def twin_text(row: dict, prog: "Program | None" = None) -> list[str]:
    """A native twin's source (D17), assembled with the program: it reads the state block
    by the program's equates and leaves through its exits' labels, directly or through
    hle_<service>_exits, the labels in the row's order; with an `end`, the near ret that
    ends the region inside a block, also through hle_<service>_end, that ret alone as the
    program lowers it in its block (its narrowed kept flags, Program.narrow_rets)."""
    svc = row["service"]
    path = TWINS / f"{svc}.s"
    out = [f"; {path.relative_to(REPO)}"] + path.read_text().splitlines() + \
        ["\teven", f"hle_{svc}_exits:"] + [f"\tdc.l\t{label(int(x, 16))}" for x in row["exits"].split()]
    if row["end"] and prog is not None:
        end = int(row["end"], 16)
        b = next((b for b in prog.blocks.values() if end in b.offs), None)
        if b is not None and prog.insn[end].op == "ret":
            stack = 32 if b.mode == "pm32" else 16
            lines, cold = L.lower_run([prog.insn[end]], f"hle_{svc}_end", stack, b.live_out,
                                      ProgramExits(prog, b), Counter(), df0=True)
            out += [f"hle_{svc}_end:"] + lines + cold
    return out


def twin_reach(prog: Program, first: int, last: int, entries: list[int], exits: list[int]) -> set[int]:
    """The leaders the original's control flow reaches from the entries inside [first,
    last] before an exit: a call also continues past itself (its ret returns there), a
    block of unknown successors (a ret, an indirect jump) ends its path."""
    seen, todo = set(), list(entries)
    while todo:
        x = todo.pop()
        if x in seen or not first <= x <= last or x not in prog.blocks:
            continue
        seen.add(x)
        b = prog.blocks[x]
        nxt = [s for s in b.succ]
        if b.insns[-1].op == "call":
            nxt.append(b.offs[-1] + b.insns[-1].size)
        todo += [s for s in nxt if s not in exits]
    return seen


def twin_checks(prog: Program, texts: dict[str, list[str]]) -> list[tuple[bool, str]]:
    """Each root row against the program: a twin row, its source defining hle_<service>,
    each entry a 32-bit leader in [first, last], each exit a leader, the twin's text
    leaving only through its exits' labels, every poll point the original reaches from an
    entry inside [first, last] before an exit an exit (twin_reach: the twin hands each
    pending interrupt to the poll check there, so the sync builds' visit counts stay the
    generated code's), and every exit that is also an entry a poll point (an exit the twin
    re-enters at once makes progress only through that poll check)."""
    out = []
    for r in prog.twins:
        svc = r["service"]
        first, last = int(r["first"], 16), int(r["last"], 16)
        entries = [int(x, 16) for x in r["entries"].split()]
        exits = [int(x, 16) for x in r["exits"].split()]
        problems = []
        if r["kind"] != "twin":
            problems.append(f"kind {r['kind']!r}")
        text = texts.get(svc, [])
        if not any(x.split(";")[0].strip() == f"hle_{svc}:" for x in text):
            problems.append(f"no hle_{svc} in src/hle386/{svc}.s")
        if r["end"]:
            end = int(r["end"], 16)
            if not (first <= end <= last and prog.insn.get(end) and prog.insn[end].op == "ret"
                    and end not in prog.blocks and f"hle_{svc}_end:" in text):
                problems.append(f"end {end:05X} is no near ret inside a block of the region")
        problems += [f"entry {x:05X} is no 32-bit leader in the region" for x in entries
                     if not (first <= x <= last and x in prog.blocks and prog.blocks[x].mode == "pm32")]
        problems += [f"exit {x:05X} is no leader" for x in exits if x not in prog.blocks]
        own = text[:text.index(f"hle_{svc}_exits:")] if f"hle_{svc}_exits:" in text else text
        used = {int(m, 16) for x in own for m in re.findall(r"\bR_([0-9A-F]{5})\b", x.split(";")[0])}
        problems += [f"the twin leaves through R_{x:05X}, not an exit" for x in sorted(used - set(exits))]
        problems += [f"poll point {x:05X} the region reaches is no exit"
                     for x in sorted(twin_reach(prog, first, last, entries, exits) & prog.polls)
                     if x not in exits]
        problems += [f"exit {x:05X} is an entry but no poll point" for x in exits
                     if x in entries and x not in prog.polls]
        out.append((not problems, f"twin {svc} ({first:05X}-{last:05X}): {len(entries)} entries, "
                                  f"{len(exits)} exits{': ' + '; '.join(problems) if problems else ''}"))
    return out
VERSION = "comanche-gen386 1"
RUNTIME_NAMES = ("rt_trap", "rt_poll", "rt_int", "rt_fault", "rt_halt", "rt_unmapped",
                 "rt_ret_mismatch", "rt_ret_stop", "rt_dispatch_near", "rt_dispatch_call", "rt_dispatch_far",
                 "rt_dispatch_farcall", "rt_in8", "rt_in16", "rt_in32", "rt_out8", "rt_out16",
                 "rt_out32", "rt_vga_ld8", "rt_vga_ld16", "rt_vga_ld32", "rt_vga_st8", "rt_vga_st16",
                 "rt_vga_st32", "rt_vga_string", "vga_win_base", "vga_st_size", "vga_st_one",
                 "vga_shown_start", "vga_shown_bytes", "vga_shown_changes")


def audit(prog: Program, stats: Counter, text: list[str], twins: dict[str, list[str]] | None = None) -> int:
    """tests/audit386.csv: a counter above its expectation fails (X-Wing's gen.audit), and
    the exact checks: a poll check at each frozen poll point (tmp/map/poll-points.csv, read
    again here) and nowhere else, the dispatcher sites, the coverage and its HLE share
    (annotations/hle.csv: the root's rows, each a native twin, twin_checks)."""
    if twins is None:
        twins = {r["service"]: twin_text(r, prog) for r in prog.twins}
    with AUDIT.open() as f:
        expected = {r["counter"]: (int(r["expected"]), r["reason"]) for r in csv.DictReader(f)}
    bad = 0
    names = {c for c in stats if c.startswith("spill: ")} | {"full-flag materialization",
                                                              "dispatcher exit", "unmapped exit",
                                                              "return past inline data",
                                                              "trace entry", "live operand"}
    for c in sorted(names | set(expected)):
        want, why = expected.get(c, (0, "not in tests/audit386.csv"))
        got = stats[c]
        mark = "FAIL" if got > want else "ok" if got == want else "below (update tests/audit386.csv)"
        bad += got > want
        print(f"audit {c:28} {got:7} expected {want:7} {mark}: {why}")
    checks = []
    frozen = {int(r["offset"], 16) for r in csv.DictReader((MAP / "poll-points.csv").open())
              if r["module"] == ROOT}
    polled = {int(x[2:7], 16) for x in text if re.match(r"^R_[0-9A-F]{5}_np:$", x)}
    checks.append((polled == frozen, f"poll checks {len(polled)}, frozen poll points {len(frozen)},"
                                     f" differing {len(polled ^ frozen)}"))
    far_dyn = {o for o, i in prog.insn.items() if i.op in ("jmpf", "callf") and not
               (i.operands and isinstance(i.operands[0], Far) and prog.far_target(o) in prog.blocks)}
    # calls whose return address is not code (inline data): the popped EIP is dispatched
    inline = {o for o, i in prog.insn.items() if i.op == "call" and o + i.size not in prog.blocks}
    stray = [o for o in prog.dispatch_sites
             if o not in prog.indirect and o not in far_dyn and o not in inline]
    checks.append((not stray, f"dispatcher exits outside the map's indirect and far sites: "
                              f"{' '.join(f'{o:05X}' for o in stray) or 'none'}"))
    # annotations/computed-jumps.csv, read again here: each entry a leader, traced or not
    tabled = set()
    with (REPO / "annotations/computed-jumps.csv").open() as f:
        for r in csv.DictReader(f):
            if r["module"] == ROOT:
                tabled |= {int(r["base"], 16) + k * int(r["stride"]) for k in range(int(r["entries"]))}
    unled = sorted(tabled - set(prog.blocks))
    checks.append((not unled, f"computed-jump entries without a block: {len(unled)} of {len(tabled)}"
                              f" {' '.join(f'{o:05X}' for o in unled[:12])}"))
    # the resume points past inline names and the stored code pointers: each a leader
    # recomputed here, not the sets the leaders came from
    for name, want in (("resume points past an inline name", prog.inline_resumes()),
                       ("code pointers stored as immediates", prog.stored_pointers()),
                       ("constants of an indirect call or jump", prog.register_constants())):
        unled = sorted(want - set(prog.blocks))
        checks.append((not unled, f"{name} without a block: {len(unled)} of {len(want)}"
                                  f" {' '.join(f'{o:05X}' for o in unled[:12])}"))
    # the narrowed rets (16f), the other way round: every direct call and push call, read
    # again from the instructions, whose target reaches a narrowed ret by the routine's
    # flow (forward from the target) returns to one of that ret's sites
    calls_in, missed = 0, []
    for x, b in prog.blocks.items():
        i, off = b.insns[-1], b.offs[-1]
        o = i.operands[0] if i.operands else None
        if not isinstance(o, Rel) or off in prog.smc:
            continue
        if i.op == "call":
            rs = off + i.size
        elif i.op == "jmp" and off in prog.push_calls:
            rs = prog.push_calls[off]
        else:
            continue
        t = prog.off_of(i, o.target)
        seen, work = set(), [t] if t in prog.blocks else []
        while work:
            y = work.pop()
            if y not in seen:
                seen.add(y)
                work += prog.intra.get(y, [])
        for r in seen & set(prog.ret_sites):
            calls_in += 1
            if rs not in prog.ret_sites[r]:
                missed.append((x, r))
    checks.append((not missed, f"narrowed rets: {len(prog.ret_sites)}, {calls_in} calls reaching them, "
                               f"returning past their sites {len(missed)}"
                               f" {' '.join(f'{x:05X}->{r:05X}' for x, r in missed[:6])}"))
    covered = {o for b in prog.blocks.values() for o in b.offs}
    missing = sorted(prog.executed - covered)
    checks.append((not missing, f"executed starts outside the program: {len(missing)}"
                                f" {' '.join(f'{o:05X}' for o in missing[:12])}"))
    smc_run = len(prog.executed & prog.smc)
    print(f"coverage: {len(prog.executed)} executed starts, {len(prog.executed & covered)} in blocks"
          f" ({smc_run} of them self-modified: live operands)")
    root_hle = [r for r in prog.hle if r["module"] != "stub"]
    in_hle = {o for o in prog.executed for r in root_hle
              if int(r["first"], 16) <= o <= int(r["last"], 16)}
    print(f"coverage: HLE share {len(in_hle)} of {len(prog.executed)} executed starts "
          f"({len(prog.hle)} annotations/hle.csv rows, {len(root_hle)} in the root)")
    strays = [r for r in root_hle if r["module"] != "root"]
    checks.append((not strays, f"annotations/hle.csv rows in neither the stub nor the root: {len(strays)}"))
    checks += twin_checks(prog, twins)
    for ok, what in checks:
        print(f"check {'ok  ' if ok else 'FAIL'} {what}")
        bad += not ok
    return bad


def main() -> int:
    import hashlib
    import os
    import subprocess
    from . import support386
    prog = Program()
    prog.int_dead = {}
    text, stats = prog.generate()
    h = hashlib.sha256()
    for f in sorted((REPO / "translator").glob("*386.py")) + [REPO / "translator/decode.py",
                                                               REPO / "translator/sem.py", REPO / "translator/ir.py"]:
        h.update(f.read_bytes())
    for f in ("COMANCHE.EXE.cls", "modes.bin", "indirect.csv", "far-refs.csv", "code-writes.csv",
              "poll-points.csv", "vga-sites.csv"):
        h.update((MAP / f).read_bytes())
    h.update(HLE.read_bytes())
    twins = {r["service"]: twin_text(r, prog) for r in prog.twins}
    for svc in sorted(twins):
        h.update("\n".join(twins[svc]).encode())
    h.update((REPO / "annotations/computed-jumps.csv").read_bytes())
    h.update((REPO / "annotations/inline-args.csv").read_bytes())
    h.update(prog.image)
    body = "\n".join([support386.equates(), *[f"\txref\t{n}" for n in RUNTIME_NAMES],
                      "\txdef\t__leaders", "\txdef\t__leaders_end", "\txdef\t__leader_live", "\txdef\t__polls", "\txdef\t__poll_dead",
                      "\txdef\t__code", "\txdef\t__code_end",
                      f"LOADSEG\tequ\t${prog.load:x}", "\tsection\t.text,code",
                      "__code:", *text, "__code_end:", *[x for svc in sorted(twins) for x in twins[svc]],
                      *prog.table_text(), *prog.leader_table(), *prog.poll_table(), support386.HELPERS]) + "\n"
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "state386.h").write_text(
        f"/* {VERSION}: the state block below a6 (translator/lower386.py STATE_EQU); never edit */\n"
        + "".join(f"#define {n} ({v})\n" for n, v in L.STATE_EQU)
        + f"#define STATE_SIZE {L.STATE_SIZE}\n#define LOADSEG 0x{prog.load:x}\n"
        + f"#define IMAGE_BYTES 0x{len(prog.image):x}\n#define PM_BASE 0x{PM_BASE:x}\n")
    (OUT / "state386.inc").write_text(f"; {VERSION}: the state block below a6; never edit\n"
                                      + support386.equates())
    (OUT / "int-dead.csv").write_text(
        "offset,size,dead\n" + "".join(f"{o:05x},{n},{d:04x}\n" for o, (n, d) in sorted(prog.int_dead.items())))
    out = OUT / "root386.s"
    out.write_text(f"; {VERSION}: generated from the P2 map and the root image; never edit\n"
                   f"; inputs {h.hexdigest()}\n" + body)
    vasm = os.environ.get("VASM") or str(Path.home() / ".local/vasmm68k_mot")
    r = subprocess.run([vasm, "-quiet", "-m68020", "-Felf", "-o", str(OUT / "root386.o"), str(out)],
                       capture_output=True, text=True)
    if r.returncode:
        print(r.stderr[-2000:])
        print("GEN386 FAIL: the program does not assemble")
        return 1
    size = (OUT / "root386.o").stat().st_size
    print(f"program: {stats['blocks']} blocks, {stats['guest instructions']} guest instructions, "
          f"{stats['68k lines']} 68k lines, object {size} bytes ({out.relative_to(REPO)})")
    print("lowering:", ", ".join(f"{k} {v}" for k, v in sorted(stats.items()) if not k.startswith("spill")))
    bad = audit(prog, stats, text, twins)
    print(f"GEN386 {'FAIL' if bad else 'PASS'}")
    return 1 if bad else 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
