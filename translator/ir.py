# Copied from X-Wing translator/ir.py at 7d52e3c.
"""Per-instruction semantic IR (docs/translator-design.md §IR).

An instruction lifts to a list of `Op`s over temporaries `T(n, w)` (w in
bits: 1, 8, 16, 32). Value arguments are temporaries or int constants
(read at the destination width). Guest registers are 16-bit with explicit
8-bit halves; segment registers are separate; flags are single bits;
`flagsx` holds FLAGS bits 12-15 (IOPL/NT as the CPU keeps them).

Value ops (dst = result):
  const v | get r | flag f | load seg off | in port
  add sub and or xor a b | not neg a | mul a b (operands extended by the
  lifter; result at dst width) | udiv urem sdiv srem a b (truncated to dst)
  shl shr sar a n (n any count; >= width gives 0 / sign fill) | rol ror a n
  rcl rcr a n c (through carry c; n masked count, mod w+1)
  zext sext trunc a (to dst width) | eq ne ltu lts a b (dst w=1)
  select c a b | cond cc (x86 condition from the current flags, w=1)
Effects:
  put r v | setflag f v | store seg off v w | out port v
  flags kind w a b r [c]: define the status flags `kind` writes (FLAG_KINDS)
    for operand width w (mul/imul: r is the double-width product)
  bcd kind [imm]: daa das aaa aas aam aad on AL/AH and flags
Local control: label L | goto L | br c L (taken when c != 0)
Exits (end the instruction; without one it falls through to the next IP):
  jump ip | jumpf seg ip | call ip | callf seg ip | ret ip | retf seg ip |
  iret seg ip | int vector ip | fault vector | halt |
  trap (TF set by POPF/IRET: a loud stop, no single-step delivery)
Call/return exits carry targets only; the stack traffic is explicit ops.

The 386 forms (translator/sem.py, decode with `bits`) name registers at their width
(eax, ax, al; cr0, gdtb, gdtl, idtb, idtl) and add:
  base sreg (the segment register's cached base, w=32) | loadl base off (linear
  (base + off) mod 2^32)
  storel base off v w | sload sreg v (a segment register load: real mode base v*16,
  protected mode the GDT descriptor; an undefined selector is a trap)
Far exits load CS the same way. Widths reach 64 bits for 32-bit products and dividends.
"""

from __future__ import annotations

from dataclasses import dataclass

STATUS = ("CF", "PF", "AF", "ZF", "SF", "OF")
FLAGS = STATUS + ("TF", "IF", "DF")
FLAG_BIT = {"CF": 0, "PF": 2, "AF": 4, "ZF": 6, "SF": 7, "TF": 8, "IF": 9, "DF": 10, "OF": 11}

# kind -> (flags the 386 writes with a defined value, flags the 386 leaves undefined)
ALL = set(STATUS)
FLAG_KINDS = {
    "add": (ALL, set()), "adc": (ALL, set()), "sub": (ALL, set()), "sbb": (ALL, set()),
    "inc": (ALL - {"CF"}, set()), "dec": (ALL - {"CF"}, set()), "neg": (ALL, set()),
    "logic": (ALL - {"AF"}, {"AF"}),
    "mul": ({"CF", "OF"}, {"SF", "ZF", "AF", "PF"}), "imul": ({"CF", "OF"}, {"SF", "ZF", "AF", "PF"}),
    "div": (set(), set(ALL)),
    # Shifts and rotates (count != 0, guarded by the lifter); count-dependent
    # parts (OF unless count 1, CF for SHL/SHR counts > width) are refined by
    # the interpreter.
    "shl": (ALL - {"AF"}, {"AF"}), "shr": (ALL - {"AF"}, {"AF"}), "sar": (ALL - {"AF"}, {"AF"}),
    "rol": ({"CF", "OF"}, set()), "ror": ({"CF", "OF"}, set()),
    "rcl": ({"CF", "OF"}, set()), "rcr": ({"CF", "OF"}, set()),
    # shld (count 1-31): OF unless count 1 is refined by the interpreter
    "shld": (ALL - {"AF"}, {"AF"}),
    # the one-operand imul (the reference writes ZF and SF there, not after imul r,r/m,imm)
    "imul1": ({"CF", "OF"}, {"SF", "ZF", "AF", "PF"}),
}

# The 386 leaves the second set undefined; the reference (DOSBox-X's normal core, cputype
# 386: src/cpu/instructions.h, flags.cpp) gives every one of them a value, except these,
# which it leaves as they were (FillFlagsNoCFOF). The IR and the lowering follow the
# reference; the Unicorn differential compares only what the 386 defines.
REF_KEPT = {"mul": {"SF", "AF"}, "imul1": {"AF", "PF"}, "imul": {"SF", "ZF", "AF", "PF"}}


def ref_written(kind: str) -> set:
    """The status flags a flags op of `kind` writes on the reference."""
    d, u = FLAG_KINDS[kind]
    return set(d) | (set(u) - REF_KEPT.get(kind, set()))

EXITS = {"jump", "jumpf", "call", "callf", "ret", "retf", "iret", "int", "fault", "halt", "trap"}


@dataclass(frozen=True)
class T:
    n: int
    w: int

    def __str__(self) -> str:
        return f"t{self.n}"


@dataclass(frozen=True)
class Op:
    op: str
    dst: T | None
    args: tuple

    def __str__(self) -> str:
        a = ", ".join(str(x) if not isinstance(x, int) else f"0x{x:x}" for x in self.args)
        if self.dst is None:
            return f"{self.op} {a}".rstrip()
        return f"{self.dst}:{self.dst.w} = {self.op} {a}".rstrip()


def mask(w: int) -> int:
    return (1 << w) - 1
