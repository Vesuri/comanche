#!/usr/bin/env python3
"""Planted defects for the 386 differential (tests/x86_386.py): each must be caught (gate 3).

Written for this project after tests/x86_sabotage.py (X-Wing's, from Secret Weapons of the
Luftwaffe). Two kinds of plant:
- one per opcode the map holds (tests/test_decode386.py opcode(): code size and the
  opcode bytes after the prefixes): the lifted IR of that opcode alone has its result
  perturbed (the last register or memory write xor 1, else the status flags' result, else
  the branch condition, the flag written, the exit target or the vector). The opcode's own
  cases (its map forms and random encodings of it in each mode with its code size) must
  show a mismatch;
- targeted plants in the decoder (SIB, displacements, prefixes), the semantics and the
  machine model (segment bases, descriptors, stack size, CR0, the table registers), each
  run on the full corpora at a reduced size.
The unplanted per-opcode corpus must be clean first. Exit 1 if any plant passes unnoticed.
"""

from __future__ import annotations

import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import x86_386 as X  # noqa: E402
from test_decode386 import opcode  # noqa: E402
from translator import decode as D, interp as I, sem as S  # noqa: E402
from translator.decode import DecodeError  # noqa: E402
from translator.ir import Op, T  # noqa: E402

real_lift, real_decode, real_status = S.lift, D.decode, I.status
INSNS = X.map_insns()
MODE_BITS = {"real": 16, "pm16": 16, "pm32": 32}


def keys() -> list[tuple[int, str]]:
    return sorted({(MODE_BITS[m], opcode(n)) for _, m, _, _, n in INSNS if n.op != "hlt"})


def perturb(ops: list[Op]) -> list[Op]:
    """The opcode plant: one effect of the instruction changed."""
    ops = list(ops)
    top = max((x.n for o in ops for x in (o.dst, *o.args) if isinstance(x, T)), default=0) + 1

    def xor(k: int, arg: int, by: int = 1, w: int | None = None) -> list[Op]:
        v = ops[k].args[arg]
        if isinstance(v, int):
            args = list(ops[k].args)
            args[arg] = v ^ by
            ops[k] = Op(ops[k].op, ops[k].dst, tuple(args))
            return ops
        t = T(top, v.w)
        args = list(ops[k].args)
        args[arg] = t
        new = Op(ops[k].op, ops[k].dst, tuple(args))
        return ops[:k] + [Op("xor", t, (v, by)), new] + ops[k + 1:]

    def last(*names):
        return next((k for k in range(len(ops) - 1, -1, -1) if ops[k].op in names), None)

    k = last("put", "storel")
    if k is not None and not (ops[k].op == "put" and ops[k].args[0] == "flagsx"):
        return xor(k, 1 if ops[k].op == "put" else 2)
    for names, arg, by in ((("flags",), 4, 1), (("out",), 1, 1), (("sload",), 1, 8), (("br",), 0, 1),
                           (("setflag",), 1, 1), (("jump", "call", "ret"), 0, 1),
                           (("jumpf", "callf", "retf", "iret"), 1, 1), (("int",), 0, 1),
                           (("put",), 1, 0x100)):
        k = last(*names)
        if k is not None:
            return xor(k, arg, by)
    return ops      # no effect at all (a shift by 0, nop): other cases of the opcode carry the plant


def opcode_plant(key):
    bits, opc = key

    def lift(i, stack=None):
        ops = real_lift(i, stack)
        if i.cpu == 386 and i.bits == bits and opcode(i) == opc:
            ops = perturb(ops)
        return ops
    return lift


def opcode_corpus(h: X.Harness, key) -> None:
    bits, opc = key
    rng = h.rng
    samples = {}
    for _, mode, _, raw, n in INSNS:
        if MODE_BITS[mode] == bits and opcode(n) == opc and n.op != "hlt":
            samples.setdefault((mode, raw), n.ip)
    picks = sorted(samples)
    for mode, raw in rng.sample(picks, min(8, len(picks))):
        for _ in range(6):
            h.case(raw, f"f:{opc}", mode)
    head = bytes.fromhex(opc)
    for mode in [m for m, b in MODE_BITS.items() if b == bits]:
        for _ in range(16):
            pre = rng.choice((b"", b"", b"\x66", b"\x67"))
            raw = pre + head + bytes(rng.randrange(256) for _ in range(10))
            try:
                n = D.decode(raw, 0, 0, bits)
            except DecodeError:
                continue
            if n.op != "hlt" and opcode(n) == opc:
                h.case(raw[:n.size], f"s:{opc}", mode)


def run_opcode(key, planted: bool) -> tuple[str, int, int]:
    I.lift = opcode_plant(key) if planted else real_lift
    try:
        h = X.Harness(7)
        opcode_corpus(h, key)
        return f"{key[0]}:{key[1]}", len(h.bad), sum(h.count.values())
    finally:
        I.lift = real_lift


# -- targeted plants ------------------------------------------------------------------

def _mem(o, **kw):
    return D.Mem(**{**o.__dict__, **kw}) if isinstance(o, D.Mem) else o


def _ops(n, f):
    return D.Insn(n.ip, n.size, n.raw, n.op, n.width, tuple(f(o) for o in n.operands), n.cc, n.rep,
                  n.seg, n.cpu, n.bits, n.osize, n.asize)


def sib_scale_ignored(code, ip, pos=0, bits=None):
    n = real_decode(code, ip, pos, bits)
    return _ops(n, lambda o: _mem(o, scale=1)) if bits else n


def disp8_unsigned32(code, ip, pos=0, bits=None):
    n = real_decode(code, ip, pos, bits)
    return _ops(n, lambda o: _mem(o, disp=o.disp & 0xFF) if isinstance(o, D.Mem) and o.asize == 32
                and o.disp >= 0xFFFFFF80 else o) if bits else n


def fs_as_ds(code, ip, pos=0, bits=None):
    n = real_decode(code, ip, pos, bits)
    return _ops(n, lambda o: _mem(o, seg="ds") if isinstance(o, D.Mem) and o.seg == "fs" else o) if bits else n


def operand_prefix_ignored(code, ip, pos=0, bits=None):
    if bits and code[pos] == 0x66 and pos + 1 < len(code) and code[pos + 1] in (0x8B, 0x89, 0x01, 0x03):
        n = real_decode(code, ip, pos + 1, bits)
        return D.Insn(n.ip, n.size + 1, bytes(code[pos:pos + n.size + 1]), n.op, n.width, n.operands,
                      n.cc, n.rep, n.seg, n.cpu, n.bits, n.osize, n.asize)
    return real_decode(code, ip, pos, bits)


def real_base_off_by_one(self, sreg, sel):
    real_sload(self, sreg, sel)
    if not self.pm:
        self.cache[sreg] = (self.cache[sreg][0] + 16, self.cache[sreg][1])


def descriptor_low_base(self, sel, code, stack=False):
    base, big = real_descriptor(self, sel, code, stack)
    return base & 0xFFFF, big


def stack_size_from_code(i, stack=None):
    return real_lift(i, None)


def shld_carry_from_low(kind, w, a, b, r, c=0):
    d, u = real_status(kind, w, a, b, r, c)
    if kind == "shld" and "CF" in d:
        d["CF"] = a & 1
    return d, u


def sets_accessed_bit(self, sel, code, stack=False):
    """The 386's accessed-bit write, which the reference never makes."""
    out = real_descriptor(self, sel, code, stack)
    at = self.regs["gdtb"] + sel
    self.store_lin(at + 5, self.load_lin(at + 5, 8) | 1, 8)
    return out


def conforming_any_dpl(self, sel, code, stack=False):
    """A CS load takes conforming code at any DPL (the 386 at CPL 0 needs DPL 0)."""
    at = self.regs["gdtb"] + sel
    acc = self.load_lin(at + 5, 8)
    if code and acc & 0x9C == 0x9C and acc & 0x60 and not sel & 7 and (sel | 7) <= self.regs["gdtl"]:
        if not acc & 1:
            self.store_lin(at + 5, acc | 1, 8)
        lo, hi = self.load_lin(at, 32), self.load_lin(at + 4, 32)
        return (lo >> 16) | (hi & 0xFF) << 16 | (hi & 0xFF000000), hi >> 22 & 1
    return real_descriptor(self, sel, code, stack)


def lift_rewrite(match, change):
    def lift(i, stack=None):
        ops = real_lift(i, stack)
        return change(ops) if i.cpu == 386 and match(i) else ops
    return lift


def _replace(ops, pred, new):
    return [new(o) if pred(o) else o for o in ops]


TARGETED = {
    "SIB scale ignored (decode)": ("decode", sib_scale_ignored),
    "32-bit disp8 not sign-extended (decode)": ("decode", disp8_unsigned32),
    "FS override taken as DS (decode)": ("decode", fs_as_ds),
    "66h ignored on mov and add (decode)": ("decode", operand_prefix_ignored),
    "real-mode segment base sel*16+16 (State32.sload)": ("sload", real_base_off_by_one),
    "descriptor base without its high bytes (State32.descriptor)": ("descriptor", descriptor_low_base),
    "the descriptor's accessed bit set (State32.descriptor)": ("descriptor", sets_accessed_bit),
    "conforming code at any DPL (State32.descriptor)": ("descriptor", conforming_any_dpl),
    "stack size from the code size (lift)": ("lift", stack_size_from_code),
    "shld CF from bit 0 (status)": ("status", shld_carry_from_low),
    "CR0 ET not forced (lift)": ("lift", lift_rewrite(
        lambda i: i.op == "mov" and isinstance(i.operands[0], D.Reg) and i.operands[0].name == "cr0",
        lambda ops: _replace(ops, lambda o: o.op == "or" and 0x10 in o.args, lambda o: Op("or", o.dst, (o.args[0], 0))))),
    "lgdt/lidt 16-bit base not masked to 24 bits (lift)": ("lift", lift_rewrite(
        lambda i: i.op in ("lgdt", "lidt") and i.osize == 16,
        lambda ops: _replace(ops, lambda o: o.op == "and" and 0xFFFFFF in o.args,
                             lambda o: Op("and", o.dst, (o.args[0], 0xFFFFFFFF))))),
    "rep count always ECX (lift)": ("lift", lift_rewrite(
        lambda i: i.rep and i.asize == 16,
        lambda ops: [Op(o.op, o.dst, ("ecx",) + o.args[1:])
                     if o.args[:1] == ("cx",) and o.op in ("get", "put") else o for o in ops])),
    "movsx extends with zeros (lift)": ("lift", lift_rewrite(
        lambda i: i.op == "movsx", lambda ops: _replace(ops, lambda o: o.op == "sext",
                                                        lambda o: Op("zext", o.dst, o.args)))),
    "push of a segment register at 32 bits writes a word (lift)": ("lift", lift_rewrite(
        lambda i: i.op == "push" and isinstance(i.operands[0], D.Reg) and i.operands[0].name in S.SREGS
        and i.osize == 32,
        lambda ops: _replace(ops, lambda o: o.op == "storel", lambda o: Op("storel", None, o.args[:3] + (16,))))),
    "idiv 32 accepts any quotient (lift)": ("lift", lift_rewrite(
        lambda i: i.op == "idiv" and i.width == 32,
        lambda ops: _replace(ops, lambda o: o.op == "eq" and o.args[1:] == (0,) and isinstance(o.args[0], T)
                             and o.args[0].w == 1, lambda o: Op("const", o.dst, (0,))))),
    "iretd pops a 16-bit EFLAGS (lift)": ("lift", lift_rewrite(
        lambda i: i.op == "iret" and i.osize == 32,
        lambda ops: _replace(ops, lambda o: o.op == "trunc" and o.dst.w == 16 and o.args[0].w == 32,
                             lambda o: Op("and", o.dst, (o.args[0], 0x00FF))))),
}
real_sload, real_descriptor = I.State32.sload, I.State32.descriptor


def run_targeted(name: str) -> tuple[str, int, int]:
    where, f = TARGETED[name]
    saved = (D.decode, I.decode, I.lift, I.status, I.State32.sload, I.State32.descriptor)
    if where == "decode":
        D.decode = I.decode = f
        X.decode = f
    elif where == "lift":
        I.lift = f
    elif where == "status":
        I.status = f
    elif where == "sload":
        I.State32.sload = f
    elif where == "descriptor":
        I.State32.descriptor = f
    try:
        h = X.run(["--states", "3", "--space", "3", "--blocks", "1500"], quiet=True)
        return name, len(h.bad), sum(h.count.values())
    finally:
        D.decode, I.decode, I.lift, I.status, I.State32.sload, I.State32.descriptor = saved
        X.decode = real_decode


def main() -> int:
    ks = keys()
    workers = int(os.environ.get("COM_WORKERS") or max(1, (os.cpu_count() or 2) // 2))   # half the machine (AGENTS.md)
    with ProcessPoolExecutor(workers) as ex:
        clean = list(ex.map(run_opcode, ks, [False] * len(ks)))
        dirty = [c for c in clean if c[1]]
        if dirty:
            print("SABOTAGE-386 FAIL: the unplanted opcode corpus has mismatches:", dirty[:10])
            return 1
        empty = [c[0] for c in clean if not c[2]]
        if empty:
            print("SABOTAGE-386 FAIL: opcodes with no cases:", empty)
            return 1
        planted = list(ex.map(run_opcode, ks, [True] * len(ks)))
        targeted = list(ex.map(run_targeted, TARGETED))
    missed = [p[0] for p in planted if not p[1]]
    for name, bad, total in targeted:
        print(f"{'caught' if bad else 'MISSED'}: {name} ({bad} of {total} cases)")
        if not bad:
            missed.append(name)
    print(f"opcode plants: {len(planted) - sum(1 for p in planted if not p[1])} of {len(planted)} caught"
          f" ({sum(c[2] for c in clean)} cases per pass)")
    if missed:
        print("SABOTAGE-386 FAIL: not caught:", "; ".join(missed))
        return 1
    print(f"SABOTAGE-386 PASS: {len(planted)} opcode plants and {len(targeted)} targeted plants caught")
    return 0


if __name__ == "__main__":
    sys.exit(main())
