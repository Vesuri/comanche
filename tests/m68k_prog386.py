#!/usr/bin/env python3
"""Gate 4: the generated program's blocks against the x86 oracle on the host 68k core.

Written for this project after X-Wing's tests/m68k_blocks.py (the generated program's
blocks from traced leaders), on tests/m68k_386.py's harness.

Every block of the root's program (translator/prog386.py, generated here at the test's
load segment, so its relocated constants match the image the oracle runs) runs from
random states in its mode: its entry and its own text exactly as generated; each leader
it reaches (its own too, a loop back) a stop that reports that leader (T_LEADER); the
runtime's names stops (rt_int, rt_fault, rt_halt and the dispatchers as the test's T_INT,
T_FAULT, T_HALT and T_JUMP; rt_trap as itself; rt_ret_mismatch, rt_ret_stop, rt_poll and
rt_unmapped would be mismatches). The oracle (tests/x86_386.py) runs the block's
instructions from the same state. Registers, EIP, memory, port writes and interrupts
must match; flags must match where the leader reached reads them, by the test's own
liveness (Liveness), and all of them at any other exit. DF is 0 at entry (the program's
DF-0 contract, translator/prog386.py): a block whose POPF or IRET sets DF must stop at
that instruction (rt_trap), and one the oracle leaves with DF set must not run on.
32-bit code runs on a 32-bit stack, except at the leaders the stack size guard covers,
which also run on a 16-bit stack and must stop there. 16-bit code runs on both, through
its entry's stack size test. A self-modified instruction's written field (code-writes.csv)
holds random bytes in each case: the program reads it live from guest memory, the oracle
decodes it there.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import m68k_386 as M  # noqa: E402
import x86_386 as X  # noqa: E402
from translator import decode as D, interp as I, lower386 as L, prog386 as P  # noqa: E402

RUNTIME = {"rt_int": "T_INT", "rt_fault": "T_FAULT", "rt_halt": "T_HALT",
           "rt_dispatch_near": "T_JUMP", "rt_dispatch_call": "T_JUMP",
           "rt_dispatch_far": "T_JUMP", "rt_dispatch_farcall": "T_JUMP"}
LOUD = ("rt_ret_mismatch", "rt_ret_stop", "rt_poll", "rt_unmapped")
# The VGA sites' routines (src/runtime386/entry386.s) over plain memory: the oracle's
# window is RAM, so these check the lowering's addresses, widths, byte order and string
# registers; the VGA model behind them is tests/host386.py's. Same interface: a0 the
# host address, d7 the loaded value, the stored one above the return address; the string
# op whole from d6's descriptor (translator/lower386.py vga_string), as rt_vga_string_c.
VGA_STUBS = r"""
rt_vga_ld8:	move.b	(a0),d7
	rts
rt_vga_ld16:	move.b	1(a0),d7
	lsl.w	#8,d7
	move.b	(a0),d7
	rts
rt_vga_ld32:	move.b	3(a0),d7
	lsl.l	#8,d7
	move.b	2(a0),d7
	lsl.l	#8,d7
	move.b	1(a0),d7
	lsl.l	#8,d7
	move.b	(a0),d7
	rts
rt_vga_st8:	move.b	7(a7),(a0)
	rts
rt_vga_st16:	move.b	7(a7),(a0)
	move.b	6(a7),1(a0)
	rts
rt_vga_st32:	move.b	7(a7),(a0)
	move.b	6(a7),1(a0)
	move.b	5(a7),2(a0)
	move.b	4(a7),3(a0)
	rts
; 16x's inline byte store (translator/lower386.py vga_st8) over the same plain memory: the
; window from linear 0 at the guest's own bytes, its size half of the 4G, so a store below
; linear 80000000h takes the inline path and any other calls rt_vga_st8; no shown page.
	cnop	0,4
vga_win_base:	dc.l	0
vga_st_size:	dc.l	$80000000
vga_st_one:	dc.l	$80000000	; tests/m68k_386.py GUEST
vga_shown_start:	dc.l	0
vga_shown_bytes:	dc.l	0
vga_shown_changes:	dc.l	0
rt_vga_string:
	movem.l	d2-d4/a1-a3,-(a7)
	move.l	d6,d2
	move.l	d2,d3
	lsr.l	#4,d3
	andi.l	#$f,d3
	moveq	#1,d4
	btst	#8,d2
	beq.s	.n
	move.l	d1,d4
	btst	#9,d2
	bne.s	.n
	andi.l	#$ffff,d4
.n:	tst.l	d4
	beq	.done
	move.l	d2,d7
	lsr.l	#8,d7
	lsr.l	#4,d7
	andi.l	#7,d7
	lsl.l	#2,d7
	neg.l	d7
	movea.l	G_ESH(a6,d7.l),a2
	movea.l	G_ESH(a6),a1
.loop:	move.l	a5,d7
	btst	#9,d2
	bne.s	.d32
	andi.l	#$ffff,d7
.d32:	lea	(a1,d7.l),a3
	move.l	d3,d6
	subq.l	#1,d6
	btst	#0,d2
	beq.s	.movs
	move.l	d0,d7
.sb:	move.b	d7,(a3)+
	lsr.l	#8,d7
	dbra	d6,.sb
	bra.s	.step
.movs:	move.l	a4,d7
	btst	#9,d2
	bne.s	.s32
	andi.l	#$ffff,d7
.s32:	lea	(a2,d7.l),a0
.mb:	move.b	(a0)+,(a3)+
	dbra	d6,.mb
.step:	move.l	d3,d7
	tst.b	G_DF(a6)
	beq.s	.fw
	neg.l	d7
.fw:	move.l	a5,d6
	btst	#9,d2
	bne.s	.e32
	add.w	d7,d6
	bra.s	.e
.e32:	add.l	d7,d6
.e:	movea.l	d6,a5
	btst	#0,d2
	bne.s	.cnt
	move.l	a4,d6
	btst	#9,d2
	bne.s	.f32
	add.w	d7,d6
	bra.s	.f
.f32:	add.l	d7,d6
.f:	movea.l	d6,a4
.cnt:	btst	#8,d2
	beq.s	.nr
	btst	#9,d2
	bne.s	.c32
	subq.w	#1,d1
	bra.s	.nr
.c32:	subq.l	#1,d1
.nr:	subq.l	#1,d4
	bne	.loop
.done:	movem.l	(a7)+,d2-d4/a1-a3
	rts
"""
assert M.GUEST == 0x80000000, "VGA_STUBS vga_st_one"
M.HELPERS = M.HELPERS + VGA_STUBS       # the harness assembles HELPERS after every batch
REF = re.compile(r"\bR_[0-9A-F]{5}\b")
TABLE = re.compile(r"\bCJ_([0-9A-F]{5})\b")      # a computed-jump table (prog386.table_label)
CC = {"o": "OF", "no": "OF", "b": "CF", "ae": "CF", "e": "ZF", "ne": "ZF", "be": "CF ZF",
      "a": "CF ZF", "s": "SF", "ns": "SF", "p": "PF", "np": "PF", "l": "SF OF", "ge": "SF OF",
      "le": "SF OF ZF", "g": "SF OF ZF"}
ALL = frozenset(("CF", "PF", "AF", "ZF", "SF", "OF"))
ENDS = ("jmp", "jmpf", "call", "callf", "ret", "retf", "iret", "int", "hlt")


class Liveness:
    """The test's own flag liveness at each decoded start of the map, written apart from
    translator/prog386.py (only its decoded instructions and map tables are shared):
    every flag is live at a successor outside the instructions' own direct transfers (an
    indirect, a return, a self-modified far jump, a start outside the map; another
    self-modified instruction falls through, its written field an operand); a poll
point needs only its own (X-Wing's rule); a call's live-out is its callee's live-in, a static far
    transfer's its far reference's; an int n's its next instruction's (step 16f). A near
    ret keeps only its return sites' (step 16f) when, by the routine's flow (a call or a
    push call steps to its return address), no instruction reaching it is entered from
    outside (an entry, a computed-jump entry, a traced indirect or far target, a resume
    point, a stored pointer, a self-modified site, 16-bit or real-mode code, an indirect
    push call), each one without a predecessor is a call target and no call to one
    returns past inline data (annotations/inline-args.csv): its sites are those calls'
    return addresses (narrow)."""

    def __init__(self, prog: P.Program):
        self.p = prog
        self.reads, self.kills, self.succ = {}, {}, {}
        for off, i in prog.insn.items():
            self.scan(off, i)
        self.live = {off: set() for off in prog.insn}
        self.narrow = self.narrowed()
        preds = {off: [] for off in prog.insn}
        for off, ss in self.succ.items():
            for t in (ss or []) + self.narrow.get(off, []):
                if t in preds:
                    preds[t].append(off)
        work = list(prog.insn)
        while work:
            off = work.pop()
            ss = self.succ[off]
            if off in self.narrow:
                out = set().union(*(self.live[t] for t in self.narrow[off]))
            elif ss is None or any(t not in self.live for t in ss):
                out = set(ALL)
            else:
                out = set().union(*(self.live[t] for t in ss))
            new = self.reads[off] | (out - self.kills[off])
            if new != self.live[off]:
                self.live[off] = new
                work += preds[off]

    def out(self, off: int) -> set:
        """The flags live after the instruction at off (an int n's or a narrowed ret's exit)."""
        if off in self.narrow:
            return set().union(*(self.live[t] for t in self.narrow[off]))
        ss = self.succ[off]
        if ss is None or any(t not in self.live for t in ss):
            return set(ALL)
        return set().union(*(self.live[t] for t in ss))

    def narrowed(self) -> dict[int, list[int]]:
        """Each narrowed near ret's return sites (the class docstring), by instruction."""
        import csv
        p = self.p
        inline = set()
        with (P.REPO / "annotations/inline-args.csv").open() as f:
            for r in csv.DictReader(f):
                if r["module"] == P.ROOT:
                    inline.add(int(r["callee"], 16))
        to = {}                                 # push imm; jmp: the jmp -> the pushed return
        for off, i in p.insn.items():
            o, nxt = (i.operands[0] if i.operands else None), p.insn.get(off + i.size)
            if (i.op == "push" and isinstance(o, D.Imm) and nxt is not None and nxt.op == "jmp"
                    and nxt.bits == i.bits):
                conv = (lambda ip: ip + P.PM_BASE) if i.bits == 32 else (lambda ip: ip)
                ret = conv(o.value & (0xFFFFFFFF if i.osize == 32 else 0xFFFF))
                if ret in p.insn and p.mode.get(ret) == p.mode.get(off):
                    to[off + i.size] = ret
        intra, callers, outside = {}, {}, set()
        for off, i in p.insn.items():
            o = i.operands[0] if i.operands else None
            conv = (lambda ip: ip + P.PM_BASE) if i.bits == 32 else (lambda ip: ip)
            fall = off + i.size
            if p.mode.get(off) != "pm32" or off in p.smc:
                outside.add(off)
            if i.op == "call":
                if isinstance(o, D.Rel) and off not in p.smc:
                    t = conv(o.target)
                    callers.setdefault(t, []).append(None if t in inline or fall not in p.insn else fall)
                intra[off] = [fall]
            elif i.op == "callf":
                intra[off] = [fall]
            elif i.op == "jmp" and isinstance(o, D.Rel):
                intra[off] = [conv(o.target)]
                prev = to.get(off)
                if prev is not None:            # push imm; jmp: a call returning to imm
                    callers.setdefault(conv(o.target), []).append(prev)
                    intra[off] = [prev]
            elif i.op in ("ret", "retf", "iret", "hlt") or i.op == "jmpf" and off in p.smc:
                intra[off] = []
            elif i.op == "jcc" or i.op.startswith("loop"):
                intra[off] = [conv(o.target), fall]
            elif i.op == "jmp":                 # indirect: its traced targets are outside
                intra[off] = list(p.indirect.get(off, []))
                outside.add(off) if off in to else None
            elif i.op == "jmpf":
                intra[off] = [p.far[off][1]] if off in p.far else []
            else:
                intra[off] = [fall]
        outside |= set(p.entries) | p.table_entries | p.resumes | p.stored
        outside |= {t for ts in p.indirect.values() for t in ts} | {t for _, t in p.far.values()}
        preds = {off: set() for off in p.insn}
        for off, ss in intra.items():
            for t in ss:
                if t in preds:
                    preds[t].add(off)
        out = {}
        for r, i in p.insn.items():
            if i.op != "ret" or r in p.smc:
                continue
            region, work = set(), [r]
            while work:
                x = work.pop()
                if x not in region:
                    region.add(x)
                    work += preds[x]
            if any(x in outside or (not preds[x] and x not in callers) for x in region):
                continue
            sites = [rs for t in region if t in callers for rs in callers[t]]
            if None not in sites:
                out[r] = sorted(set(sites))
        return out

    def scan(self, off: int, i) -> None:
        reads, kills = set(), set()
        branched = False
        for op in L.lift(i, 32 if i.bits == 32 else 16):
            if op.op == "br":
                branched = True
            elif op.op == "flag" and op.args[0] in ALL:
                reads.add(op.args[0])
            elif op.op == "cond":
                reads |= set(CC[op.args[0]].split()) - kills
            elif op.op == "bcd":
                reads |= {"CF", "AF"} - kills
            elif op.op in ("fault", "trap", "int", "halt") and not (op.op == "int" and i.op == "int"):
                reads |= set(ALL) - kills           # (int n: its next instruction's, 16f)
            if op.op == "flags" and not branched:
                kills |= L.ref_written(op.args[0])
            elif op.op == "setflag" and op.args[0] in ALL and not branched:
                kills.add(op.args[0])
        self.reads[off], self.kills[off] = reads, kills
        o = i.operands[0] if i.operands else None
        to = lambda ip: ip + P.PM_BASE if i.bits == 32 else ip  # noqa: E731
        fall = off + i.size
        if off in self.p.smc and i.op == "jmpf":
            self.succ[off] = None           # its written offset: an unknown target
        elif off in self.p.smc:
            self.succ[off] = [fall]         # only a field is written (code-writes.csv)
        elif i.op == "jcc" or i.op.startswith("loop"):
            self.succ[off] = [to(o.target), fall]
        elif i.op in ("jmp", "call") and isinstance(o, D.Rel):
            self.succ[off] = [to(o.target)]
        elif i.op in ("jmpf", "callf") and isinstance(o, D.Far) and off in self.p.far:
            self.succ[off] = [self.p.far[off][1]]
        elif i.op == "int":
            self.succ[off] = [fall]             # rt_int returns past it (step 16f)
        elif i.op in ENDS:
            self.succ[off] = None
        else:
            self.succ[off] = [fall]


class Harness(M.Harness):
    def __init__(self, seed: int, prog: P.Program):
        super().__init__(seed)
        self.p = prog
        self.live = Liveness(prog)
        self.extra = [f"{k}\tequ\t{v}" for k, v in RUNTIME.items()]
        self.at: tuple | None = None          # the block of the current case
        self.counts = Counter()

    def block_case(self, off: int, ss: int | None, guard: bool = False) -> None:
        b = self.p.blocks[off]
        end = b.offs[-1] + b.insns[-1].size
        code = bytearray(self.p.image[off:end])
        for o in b.offs:
            if o in self.p.fields:      # a self-modified field: random bytes, read live
                _, at, n = self.p.fields[o]
                for k in range(n):
                    code[o - off + at + k] = self.rng.randrange(256)
        code = bytes(code)
        # the DF-0 contract's precondition (translator/prog386.py): DF is 0 at every leader
        over = {"ip": b.insns[0].ip, "flags": {"DF": 0}}
        if ss is not None:
            over["regs"] = {"ss": ss}
        self.at = (b, guard)
        self.case(code, "pblocks", b.mode, n=len(b.insns), overrides=over, block=True)
        self.at = None

    def side(self, label, code, mode, n, st, s, mem, first, exit_vec, trap, uc) -> None:
        b, guard = self.at
        err, out, fl, umem, ints, outs, uwrites = uc
        touched = self.ir_mem.reads | s.writes | set(uwrites)
        touched |= {(a + k) & 0xFFFFFFFF for a, d in st["patches"] for k in range(len(d))}
        if any(M.in_harness(a) for a in touched):
            self.skipped["touches the 68k harness's memory"] += 1
            return
        tag = f"c{len(self.pending)}"
        text = self.p.block_text(b.off, Counter())
        # the block's own leader is a stop too (a loop back to it ends the block)
        own = P.label(b.off)
        text = [f"{own}_here:" if x == f"{own}:" else x for x in text]
        # the dispatch tables it indexes, each case its own copy: their entries stops too
        for base in sorted({int(t, 16) for x in text for t in TABLE.findall(x)}):
            text += self.p.table_lines(base)
        defined = {x[:-1] for x in text if x.endswith(":") and not x.startswith("\t")}
        refs = sorted({r for x in text for r in REF.findall(x)} - defined)
        stubs = []
        for r in refs:
            t = int(r[2:], 16)
            stubs += [f"{r}:", f"\tmove.l #{L.hx(self.p.insn[t].ip)},d7", f"\tmovea.l #{L.hx(t)},a0",
                      "\tjmp T_LEADER"]
        body = [f"{tag}:"] + text + stubs
        # each case's labels its own
        body = [re.sub(r"\b(R|CJ)_", f"{tag}\\1_", x) for x in body]
        expect = {"regs": {k: out[k] for k in X.R32 + X.SREGS + ("cr0", "gdtb", "gdtl", "idtb", "idtl")},
                  "eip": out["eip"], "fl": fl, "undef": set(s.undef), "umem": dict(umem),
                  "ref": {x: s.flags[x] for x in s.undef - s.noref},
                  "acc": {a: s.load_lin(a, 8) for a in s.accessed},
                  "uwrites": set(uwrites), "ints": list(ints[:1]), "outs": list(outs),
                  "err": err, "trap": trap,
                  "peek": {a: self.oracle.peek(a) for a in s.writes - set(uwrites)},
                  "uc_trap": out.get("trap", out["eip"] if ints and ints[0] in X.EXCEPTIONS else None),
                  "single_step": "trap" in out,
                  "null_load": any(s.cache[x][0] is I.NULL for x in X.SREGS),
                  "data_loads": {i.ip for i in b.insns if any(
                      op.op == "sload" and op.args[0] in ("ds", "es", "fs", "gs")
                      for op in L.lift(i, 32 if self.cache(st)["ss"][1] else 16))},
                  "guard": guard, "ip": b.insns[0].ip, "end": b.offs[-1],
                  "end_op": b.insns[-1].op, "end_next": b.insns[-1].next_ip,
                  "df_sets": {i.ip for i in b.insns if i.op in ("popf", "iret")}}
        self.pending.append((label, code, mode, st, self.cache(st), body, expect))
        if len(self.pending) >= M.BATCH:
            self.flush()

    def compare(self, st, ex, got, f, info) -> list[str]:
        stop = info["stop"]
        if ex["guard"]:
            if stop == "rt_trap" and info["eip_trap"] == ex["ip"]:
                self.counts["the stack size guard stops 32-bit code on a 16-bit stack"] += 1
                return []
            return [f"the stack size guard did not stop ({stop})"]
        if stop in LOUD:
            return [f"68k reached {stop}"]
        # the DF-0 contract: a POPF or IRET whose image sets DF stops there (a trap site)
        df = ex["fl"] >> 10 & 1 and ex["trap"] is None and not ex["err"]
        if stop == "rt_trap" and info["eip_trap"] in ex["df_sets"] and df:
            self.counts["a POPF or IRET that sets DF stops (the DF-0 contract)"] += 1
            return []
        if df:
            return [f"uc sets DF, the 68k does not stop ({stop})"]
        dead = None
        if stop == "T_LEADER":
            # flags the reached leader does not read before writing (Liveness)
            dead = ALL - self.live.live[info["a0"]]
        elif stop == "T_INT" and ex["end_op"] == "int" and info["d7"] == ex["end_next"]:
            dead = ALL - self.live.out(ex["end"])     # its next instruction's (16f)
        elif stop == "T_RET" and ex["end"] in self.live.narrow:
            dead = ALL - self.live.out(ex["end"])     # its return sites' (16f)
        if dead is not None:
            ex = dict(ex, undef=ex["undef"] | dead,
                      ref={x: v for x, v in ex["ref"].items() if x not in dead})
        return super().compare(st, ex, got, f, info)


def run_shard(seed: int, states: int, shard: int, shards: int, setup=None) -> tuple:
    """One shard of the blocks: (cases, mismatches, skipped, checked, blocks, self-modified ends).
    setup, if given, runs first in the worker (tests/m68k_prog386_sabotage.py's plants)."""
    if setup:
        setup()
    prog = P.Program(load=X.LOAD >> 4)
    prog.twin_entry = {}        # the generated blocks, the native twins' baseline (tests/hle386.py)
    h = Harness(seed + shard, prog)
    smc = 0
    for k, off in enumerate(sorted(prog.blocks)):
        b = prog.blocks[off]
        if b.offs[-1] in prog.smc:
            smc += 1
        if k % shards != shard or any(i.op == "hlt" for i in b.insns[:-1]):
            continue
        ss = 0x08 if b.mode == "pm32" else None
        for _ in range(states):
            h.block_case(off, ss)
        if off in prog.guarded:
            h.block_case(off, 0x18, guard=True)
    h.flush()
    return sum(h.count.values()), h.bad, h.skipped, h.counts, len(prog.blocks), smc


def run(seed: int, states: int, setup=None) -> tuple:
    import os
    from concurrent.futures import ProcessPoolExecutor
    workers = int(os.environ.get("COM_WORKERS") or max(1, (os.cpu_count() or 2) // 2))
    total, bad, skipped, counts = 0, [], Counter(), Counter()
    with ProcessPoolExecutor(workers) as ex:
        futs = [ex.submit(run_shard, seed, states, k, workers, setup) for k in range(workers)]
        for f in futs:
            n, b, sk, c, nblocks, smc = f.result()
            total += n
            bad += b
            skipped.update(sk)
            counts.update(c)
    return total, bad, skipped, counts, nblocks, smc


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--states", type=int, default=3, help="random states per block")
    args = ap.parse_args()
    total, bad, skipped, counts, nblocks, smc = run(args.seed, args.states)
    print(f"program: {nblocks} blocks, {smc} end in a self-modified instruction (run, its field random)")
    print("cases", total)
    if skipped:
        print("not compared:", dict(skipped))
    if counts:
        print("checked:", dict(counts))
    for x in bad[:30]:
        print(x)
    print(f"{len(bad)} mismatches")
    return 1 if bad or not total else 0


if __name__ == "__main__":
    sys.exit(main())
