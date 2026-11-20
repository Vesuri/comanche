#!/usr/bin/env python3
"""The 386 decoder (translator/decode.py with `bits`) against Capstone (gate 3).

Written for this project after tests/test_decode.py (X-Wing's), whose comparison it keeps:
length, mnemonic and operands.

1. Every decoded start of the P2 map (tmp/map, make map), root and stub, decodes in its
   mode (real and 16-bit protected mode at 16 bits, 32-bit protected mode at 32) and
   matches Capstone.
2. Opcode space, at 16 and 32 bits: every first byte and every 0Fh second byte, with
   random prefixes (66h, 67h, the segment overrides) and tails, either raises DecodeError
   or matches Capstone. Every opcode the map holds must decode in the space at least once.
Exit 1 on any mismatch; prints counts (zero comparisons fail).
"""

from __future__ import annotations

import random
import sys
from collections import Counter
from pathlib import Path

import capstone
from capstone import x86

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from translator.decode import CC, DecodeError, Far, Imm, Insn, Mem, Reg, Rel, decode  # noqa: E402

NAME = {"lcall": "callf", "ljmp": "jmpf", "xlatb": "xlat", "pushfd": "pushf", "popfd": "popf",
        "iretd": "iret", "pushal": None, "popal": None}
STRING = {"movs", "cmps", "stos", "lods", "scas", "outs"}
MD = {16: capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_16),
      32: capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)}
for _md in MD.values():
    _md.detail = True


def capstone_form(i, bits: int):
    mn = i.mnemonic.removeprefix("notrack ")
    rep = None
    for p in ("rep ", "repe ", "repne "):
        if mn.startswith(p):
            rep, mn = p.strip(), mn[len(p):]
    mn = NAME.get(mn, mn)
    if mn and mn[:-1] in STRING and mn[-1] in "bwd":
        mn = mn[:-1]
    if mn and mn.startswith("j") and mn[1:] in CC:
        mn = "jcc:" + mn[1:]
    if mn and mn.startswith("set") and mn[3:] in CC:
        mn = "setcc:" + mn[3:]
    if mn == "jecxz":
        mn = "jcxz"
    ops = []
    for o in i.operands:
        if o.type == x86.X86_OP_REG:
            ops.append(("reg", i.reg_name(o.reg)))
        elif o.type == x86.X86_OP_IMM:
            ops.append(("imm", o.imm & 0xFFFFFFFF))
        elif o.type == x86.X86_OP_MEM:
            m = o.mem
            ops.append(("mem", o.size, i.reg_name(m.segment) if m.segment else None,
                        i.reg_name(m.base) if m.base else None,
                        i.reg_name(m.index) if m.index else None, m.scale if m.index else 1,
                        m.disp & 0xFFFFFFFF))
    return i.size, mn, rep, ops


def own_form(n: Insn):
    mn = f"jcc:{n.cc}" if n.op == "jcc" else f"setcc:{n.cc}" if n.op == "setcc" else n.op
    mn = {"cwde": "cwde", "cdq": "cdq"}.get(mn, mn)
    if n.op in STRING:
        return n.size, mn, n.rep, None
    ops = []
    for o in n.operands:
        if isinstance(o, Reg):
            ops.append(("reg", o.name))
        elif isinstance(o, Imm):
            ops.append(("imm", o.value))
        elif isinstance(o, Rel):
            ops.append(("imm", o.target))
        elif isinstance(o, Far):
            ops += [("imm", o.seg), ("imm", o.off)]
        elif isinstance(o, Mem):
            ops.append(("mem", o.width // 8, o.seg if o.override else None, o.base, o.index, o.scale,
                        o.disp))
    return n.size, mn, n.rep, ops


def compare(code: bytes, ip: int, n: Insn, bits: int) -> str | None:
    c = next(MD[bits].disasm(code[:16], ip), None)
    if c is None:
        return "capstone cannot decode"
    size, mn, rep, ops = capstone_form(c, bits)
    osz, omn, orep, oops = own_form(n)
    # Capstone's names: cwde and cdq for cbw and cwd in 16-bit code (as X-Wing's CS_NAME);
    # call and jmp for the far indirect forms with an operand-size prefix
    if bits == 16 and n.osize == 16 and mn in ("cwde", "cdq"):
        mn = {"cwde": "cbw", "cdq": "cwd"}[mn]
    if omn in ("callf", "jmpf") and mn in ("call", "jmp") and not any(isinstance(o, Far) for o in n.operands):
        mn = omn
    if (size, mn) != (osz, omn):
        return f"capstone {c.mnemonic} {c.op_str} ({size}) vs {n} ({osz})"
    if omn in STRING:
        if (rep or None) != orep and not (omn in ("movs", "stos", "lods", "outs") and rep and orep):
            return f"rep {rep} vs {orep}"
        return None
    am = next((0xFFFF if o.asize == 16 else 0xFFFFFFFF for o in n.operands if isinstance(o, Mem)), 0xFFFFFFFF)
    ops = [t[:6] + (t[6] & am,) if t[0] == "mem" else t for t in ops]
    if mn in ("in", "out", "int"):      # capstone keeps the port or vector as 8 bits
        ops = [(t[0], t[1] & 0xFF) if t[0] == "imm" else t for t in ops]
    if mn in ("push",) and ops and ops[0][0] == "imm":
        ops = [("imm", ops[0][1] & ((1 << n.osize) - 1))]
    if ops and mn not in ("in", "out", "int", "push"):
        # an immediate at the operation's width (capstone sign-extends short forms)
        w = n.width if n.width in (8, 16, 32) else 32
        ops = [("imm", t[1] & ((1 << w) - 1)) if t[0] == "imm" and not
               (mn.startswith("jcc") or mn in ("jmp", "call", "loop", "loope", "loopne", "jcxz",
                                               "jmpf", "callf", "shld", "ret", "retf")) else t for t in ops]
    if mn in ("les", "lds", "lgdt", "lidt", "sgdt", "sidt", "callf", "jmpf", "movzx", "movsx",
              "mov", "setcc"):
        # capstone sizes these memory operands its own way; the width is the IR's business
        ops = [t[:1] + (None,) + t[2:] if t[0] == "mem" else t for t in ops]
        oops = [t[:1] + (None,) + t[2:] if t[0] == "mem" else t for t in oops]
    if mn in ("jmp", "call") and n.osize == 16 and ops and ops[0][0] == "imm":
        ops = [("imm", ops[0][1] & 0xFFFF)]
    if (n.osize == 16 or n.asize == 16) and any(isinstance(o, Rel) for o in n.operands):
        # Capstone wraps a relative target by the address size, the CPU by the operand
        # size (EIP masked to 16 bits with operand size 16; the Unicorn differential checks
        # it): with either size 16 the low word is compared
        ops = [("imm", t[1] & 0xFFFF) for t in ops]
        oops = [("imm", t[1] & 0xFFFF) for t in oops]
    if mn == "mov" and oops and oops[0][0] == "reg" and oops[0][1] in ("es", "ss", "ds", "fs", "gs") \
            and ops[1][0] == "reg" and ops[1][1].startswith("e"):
        ops = [ops[0], ("reg", ops[1][1][1:])]     # Capstone names the register at 32 bits; a word is read
    if ops != oops:
        return f"capstone {c.mnemonic} {c.op_str} {ops} vs {n} {oops}"
    return None


def main() -> int:
    import x86_386 as X
    bad, counts = [], Counter()
    for name, mode, off, raw, n in X.map_insns():
        bits = 32 if mode == "pm32" else 16
        counts[f"map {mode}"] += 1
        why = compare(raw + bytes(16), n.ip, n, bits)
        if why:
            bad.append(f"{name}+{off:05X} {mode}: {why}")
    opcodes = {(32 if mode == "pm32" else 16, opcode(n)) for _, mode, _, _, n in X.map_insns()}
    rng = random.Random(3)
    hit = set()
    for bits in (16, 32):
        for first in range(256):
            for second in (range(256) if first == 0x0F else (None,)):
                head = bytes([first]) if second is None else bytes([first, second])
                for _ in range(64 if second is None else 24):
                    pre = rng.choice((b"", b"", b"\x66", b"\x67", b"\x66\x67", b"\x64", b"\x2e", b"\xf3"))
                    raw = pre + head + bytes(rng.randrange(256) for _ in range(10))
                    try:
                        n = decode(raw, 0x1000, 0, bits)
                    except DecodeError:
                        counts["space rejected"] += 1
                        continue
                    counts[f"space {bits}"] += 1
                    hit.add((bits, opcode(n)))
                    why = compare(raw, 0x1000, n, bits)
                    if why:
                        bad.append(f"{bits} {raw.hex()}: {why}")
    missing = sorted(opcodes - hit)
    if missing:
        bad.append(f"map opcodes never decoded in the space: {missing}")
    for k, v in sorted(counts.items()):
        print(f"{k:24} {v}")
    print(f"map opcodes {len(opcodes)}, all in the space" if not missing else "")
    for b in bad[:30]:
        print(b)
    print(f"{len(bad)} mismatches")
    return 1 if bad or not counts["map pm32"] or not counts["space 32"] else 0


def opcode(n: Insn) -> str:
    """The opcode bytes after the prefixes (and the 0Fh second byte)."""
    k = 0
    while n.raw[k] in (0x26, 0x2E, 0x36, 0x3E, 0x64, 0x65, 0x66, 0x67, 0xF2, 0xF3):
        k += 1
    return n.raw[k:k + (2 if n.raw[k] == 0x0F else 1)].hex()


if __name__ == "__main__":
    sys.exit(main())
