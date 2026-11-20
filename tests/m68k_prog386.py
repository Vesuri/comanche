#!/usr/bin/env python3
"""Gate 4: the generated program's blocks against the x86 oracle on the host 68k core.

Written for this project after X-Wing's tests/m68k_blocks.py (the generated program's
blocks from traced leaders), on tests/m68k_386.py's harness.

Every block of the root's program (translator/prog386.py, generated here at the test's
load segment, so its relocated constants match the image the oracle runs) runs from
random states in its mode: its entry and its own text exactly as generated; each leader
it reaches (its own too, a loop back) a stop that reports that leader (T_LEADER); the
runtime's names stops (rt_int, rt_fault, rt_halt and the dispatchers as the test's T_INT,
T_FAULT, T_HALT and T_JUMP; rt_trap as itself; rt_ret_mismatch, rt_poll, rt_smc and
rt_unmapped would be mismatches). The oracle (tests/x86_386.py) runs the block's
instructions from the same state. Registers, EIP, memory, port writes and interrupts
must match; flags must match where the leader reached reads them, by the test's own
liveness (Liveness), and all of them at any other exit.
32-bit code runs on a 32-bit stack, except at the leaders the stack size guard covers,
which also run on a 16-bit stack and must stop there. 16-bit code runs on both, through
its entry's stack size test. A block ending in a self-modified instruction stops at it
(rt_smc, P5) and is counted, not run.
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
LOUD = ("rt_ret_mismatch", "rt_poll", "rt_smc", "rt_unmapped")
REF = re.compile(r"\bR_[0-9A-F]{5}\b")
CC = {"o": "OF", "no": "OF", "b": "CF", "ae": "CF", "e": "ZF", "ne": "ZF", "be": "CF ZF",
      "a": "CF ZF", "s": "SF", "ns": "SF", "p": "PF", "np": "PF", "l": "SF OF", "ge": "SF OF",
      "le": "SF OF ZF", "g": "SF OF ZF"}
ALL = frozenset(("CF", "PF", "AF", "ZF", "SF", "OF"))
ENDS = ("jmp", "jmpf", "call", "callf", "ret", "retf", "iret", "int", "hlt")


class Liveness:
    """The test's own flag liveness at each decoded start of the map, written apart from
    translator/prog386.py (only its decoded instructions and map tables are shared):
    every flag is live at a successor outside the instructions' own direct transfers (an
    indirect, a return, an interrupt, a self-modified instruction, a start outside the
    map) and at a poll point; a call's live-out is its callee's live-in, a static far
    transfer's its far reference's."""

    def __init__(self, prog: P.Program):
        self.p = prog
        self.reads, self.kills, self.succ = {}, {}, {}
        for off, i in prog.insn.items():
            self.scan(off, i)
        self.live = {off: set() for off in prog.insn}
        preds = {off: [] for off in prog.insn}
        for off, ss in self.succ.items():
            for t in ss or ():
                if t in preds:
                    preds[t].append(off)
        work = list(prog.insn)
        while work:
            off = work.pop()
            ss = self.succ[off]
            if ss is None or any(t not in self.live for t in ss):
                out = set(ALL)
            else:
                out = set().union(*(self.live[t] for t in ss))
            new = set(ALL) if off in prog.polls else self.reads[off] | (out - self.kills[off])
            if new != self.live[off]:
                self.live[off] = new
                work += preds[off]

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
            elif op.op in ("fault", "trap", "int", "halt"):
                reads |= set(ALL) - kills
            if op.op == "flags" and not branched:
                kills |= set().union(*L.FLAG_KINDS[op.args[0]])
            elif op.op == "setflag" and op.args[0] in ALL and not branched:
                kills.add(op.args[0])
        self.reads[off], self.kills[off] = reads, kills
        o = i.operands[0] if i.operands else None
        to = lambda ip: ip + P.PM_BASE if i.bits == 32 else ip  # noqa: E731
        fall = off + i.size
        if off in self.p.smc:
            self.succ[off] = None
        elif i.op == "jcc" or i.op.startswith("loop"):
            self.succ[off] = [to(o.target), fall]
        elif i.op in ("jmp", "call") and isinstance(o, D.Rel):
            self.succ[off] = [to(o.target)]
        elif i.op in ("jmpf", "callf") and isinstance(o, D.Far) and off in self.p.far:
            self.succ[off] = [self.p.far[off][1]]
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
        code = self.p.image[off:end]
        over = {"ip": b.insns[0].ip}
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
        defined = {x[:-1] for x in text if x.endswith(":") and not x.startswith("\t")}
        refs = sorted({r for x in text for r in REF.findall(x)} - defined)
        stubs = []
        for r in refs:
            t = int(r[2:], 16)
            stubs += [f"{r}:", f"\tmove.l #{L.hx(self.p.insn[t].ip)},d7", f"\tmovea.l #{L.hx(t)},a0",
                      "\tjmp T_LEADER"]
        body = [f"{tag}:"] + text + stubs
        # each case's labels its own
        body = [re.sub(r"\bR_", f"{tag}R_", x) for x in body]
        expect = {"regs": {k: out[k] for k in X.R32 + X.SREGS + ("cr0", "gdtb", "gdtl", "idtb", "idtl")},
                  "eip": out["eip"], "fl": fl, "undef": set(s.undef), "umem": dict(umem),
                  "uwrites": set(uwrites), "ints": list(ints[:1]), "outs": list(outs),
                  "err": err, "trap": trap,
                  "peek": {a: self.oracle.peek(a) for a in s.writes - set(uwrites)},
                  "uc_trap": out.get("trap", out["eip"] if ints and ints[0] in X.EXCEPTIONS else None),
                  "single_step": "trap" in out,
                  "null_load": any(s.cache[x][0] is I.NULL for x in X.SREGS),
                  "data_loads": {i.ip for i in b.insns if any(
                      op.op == "sload" and op.args[0] in ("ds", "es", "fs", "gs")
                      for op in L.lift(i, 32 if self.cache(st)["ss"][1] else 16))},
                  "guard": guard, "ip": b.insns[0].ip}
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
        if stop == "T_LEADER":
            # flags the reached leader does not read before writing (Liveness)
            ex = dict(ex, undef=ex["undef"] | (ALL - self.live.live[info["a0"]]))
        return super().compare(st, ex, got, f, info)


def run_shard(seed: int, states: int, shard: int, shards: int, setup=None) -> tuple:
    """One shard of the blocks: (cases, mismatches, skipped, checked, blocks, smc ends).
    setup, if given, runs first in the worker (tests/m68k_prog386_sabotage.py's plants)."""
    if setup:
        setup()
    prog = P.Program(load=X.LOAD >> 4)
    h = Harness(seed + shard, prog)
    smc = 0
    for k, off in enumerate(sorted(prog.blocks)):
        b = prog.blocks[off]
        if b.offs[-1] in prog.smc:
            smc += 1
            continue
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
    print(f"program: {nblocks} blocks, {smc} end in a self-modified instruction (not run)")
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
