#!/usr/bin/env python3
# Copied from X-Wing tests/x86_sabotage.py at 7d52e3c and adapted (docs/upstream.md).
"""Copied from Secret Weapons of the Luftwaffe's tests/x86_sabotage.py (commit pinned in
manifest/references.tsv), with plants in the 80186 forms X-Wing adds.

Sabotage the x86 differential (translation-lessons #42): each planted fault in
the IR semantics or the decoder must produce mismatches on a small corpus.
Exit 1 if any sabotage passes unnoticed. The plants run in parallel, one at a
time per worker process.
"""

from __future__ import annotations

import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import x86_diff as X  # noqa: E402
from translator import decode as D, interp as I  # noqa: E402

real_status, real_decode, real_execute = I.status, D.decode, I.execute


def adc_ignores_carry(kind, w, a, b, r, c=0):
    return real_status(kind, w, a, b, r, 0 if kind == "adc" else c)


def of_from_carry(kind, w, a, b, r, c=0):
    d, u = real_status(kind, w, a, b, r, c)
    if kind == "sub" and "OF" in d:
        d["OF"] = d["CF"]
    return d, u


def rcl_mod16(kind, w, a, b, r, c=0):
    return real_status(kind, w, a, b % 16 if kind == "rcl" else b, r, c)


def disp8_unsigned(code, ip, pos=0):
    n = real_decode(code, ip, pos)
    ops = tuple(D.Mem(o.width, o.seg, o.base, o.index, o.disp & 0xFF, o.override)
                if isinstance(o, D.Mem) and o.disp >= 0xFF80 else o for o in n.operands)
    return D.Insn(n.ip, n.size, n.raw, n.op, n.width, ops, n.cc, n.rep, n.seg)


def _swap(n, ops):
    return D.Insn(n.ip, n.size, n.raw, n.op, n.width, ops, n.cc, n.rep, n.seg)


def first_byte(raw):
    k = 0
    while raw[k] in (0x26, 0x2E, 0x36, 0x3E, 0xF2, 0xF3):
        k += 1
    return raw[k]


def imul_imm8_unsigned(code, ip, pos=0):
    n = real_decode(code, ip, pos)
    if n.op == "imul" and len(n.operands) == 3 and first_byte(n.raw) == 0x6B:
        return _swap(n, n.operands[:2] + (D.Imm(n.operands[2].value & 0xFF, 16),))
    return n


def push_imm8_unsigned(code, ip, pos=0):
    n = real_decode(code, ip, pos)
    if n.op == "push" and first_byte(n.raw) == 0x6A:
        return _swap(n, (D.Imm(n.operands[0].value & 0xFF, 16),))
    return n


def shift_imm_as_one(code, ip, pos=0):
    n = real_decode(code, ip, pos)
    if first_byte(n.raw) in (0xC0, 0xC1):
        return _swap(n, (n.operands[0], D.Imm(1, 8)))
    return n


def enter_level_ignored(code, ip, pos=0):
    n = real_decode(code, ip, pos)
    if n.op == "enter":
        return _swap(n, (n.operands[0], D.Imm(0, 8)))
    return n


def leave_keeps_bp(code, ip, pos=0):
    n = real_decode(code, ip, pos)
    if n.op == "leave":
        return D.Insn(n.ip, n.size, n.raw, "mov", 16, (D.Reg("sp"), D.Reg("bp")))
    return n


def df_ignored(ops, s, ip, next_ip):
    df = s.flags["DF"]
    s.flags["DF"] = 0
    try:
        return real_execute(ops, s, ip, next_ip)
    finally:
        s.flags["DF"] = df


def sp_no_wrap(ops, s, ip, next_ip):
    ex = real_execute(ops, s, ip, next_ip)
    if s.regs["sp"] < 2:
        s.regs["sp"] += 0x10000
    return ex


SABOTAGE = [
    ("adc ignores carry", "status", adc_ignores_carry, "boundary"),
    ("sub OF = CF", "status", of_from_carry, "forms,boundary"),
    ("rcl count mod 16", "status", rcl_mod16, "boundary"),
    ("disp8 not sign-extended", "decode", disp8_unsigned, "forms,boundary"),
    ("DF ignored", "execute", df_ignored, "boundary"),
    ("SP not 16-bit", "execute", sp_no_wrap, "boundary"),
    ("imul imm8 not sign-extended", "decode", imul_imm8_unsigned, "boundary"),
    ("push imm8 not sign-extended", "decode", push_imm8_unsigned, "boundary"),
    ("shift imm count read as 1", "decode", shift_imm_as_one, "boundary"),
    ("enter level ignored", "decode", enter_level_ignored, "boundary"),
    ("leave keeps BP", "decode", leave_keeps_bp, "boundary"),
]


class CaughtCase(Exception):
    pass


class PlantHarness(X.Harness):
    def case(self, *args, **kwargs):
        super().case(*args, **kwargs)
        if self.bad:
            raise CaughtCase(len(self.bad))


def plant(k: int) -> int:
    """Plant SABOTAGE[k] and run its corpus: the mismatches."""
    _name, target, fake, corpus = SABOTAGE[k]
    mod = I if target in ("status", "execute") else D
    setattr(mod, target, fake)
    if target == "decode":
        I.decode = fake
    try:
        return len(X.run(["--only", corpus, "--states", "2", "--space", "4"], quiet=True, harness=PlantHarness).bad)
    except CaughtCase as caught:
        return caught.args[0]
    finally:
        I.status, I.execute, D.decode, I.decode = real_status, real_execute, real_decode, real_decode


def main() -> int:
    missed = []
    with ProcessPoolExecutor(min(len(SABOTAGE), int(os.environ.get("COM_WORKERS") or max(1, (os.cpu_count() or 2) // 2)))) as pool:
        for (name, _t, _f, corpus), caught in zip(SABOTAGE, pool.map(plant, range(len(SABOTAGE)))):
            print(f"{name:28} {corpus:9} mismatches {caught}", flush=True)
            if not caught:
                missed.append(name)
    if missed:
        print("not caught:", ", ".join(missed))
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
