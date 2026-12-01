#!/usr/bin/env python3
"""Planted defects for the 68020 lowering's differential (tests/m68k_386.py): each must be
caught (gate 4).

Written for this project after tests/x86_386_sabotage.py (gate 3's) and X-Wing's
tests/m68k_sabotage.py. Two kinds of plant:
- one per opcode the map holds (code size and opcode bytes, tests/test_decode386.py
  opcode()): that opcode's lowered 68k code has one effect changed: its last write to a
  guest register, guest memory or the state block xor 1 (AF: its bit 4; an OUT: its
  value), else its branch condition inverted, else its exit target xor 1. The opcode's own
  cases (its map forms and random encodings in each mode with its code size) must show a
  mismatch;
- targeted plants in the lowering (byte order, addressing, flags, the carry and zero setup,
  strings, the stack, far pointers, register halves) and in the support routines (segment
  loads), each run on the full corpora at a reduced size.
The unplanted per-opcode corpus must be clean first. Exit 1 if any plant passes unnoticed.
"""

from __future__ import annotations

import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import m68k_386 as M  # noqa: E402
import x86_386 as X  # noqa: E402
import x86_386_sabotage as S  # noqa: E402
from test_decode386 import opcode  # noqa: E402
from translator import lower386 as L  # noqa: E402

real_lower = L.lower
real_helpers = M.HELPERS
NOT_A_WRITE = re.compile(r"^(jmp|jsr|b(ra|sr|eq|ne|cs|cc|vs|vc|mi|pl|lt|ge|le|gt|hi|ls)(\.\w)?\s|"
                         r"tst|cmp|btst)")
# the destination: after the comma, or the only operand; a bit field's register
GUEST_REG = re.compile(r"(?:,|^\S+\s+)(d[0-5]|a[45])(\{[^}]*\})?$")
GUEST_MEM = re.compile(r"(?:,|^\S+\s+)(\([^)]*\)|\(\S+,a[0-6][^)]*\)|G_\w+(\+\d)?\(a6\))$")


def perturb(lw: L.Lowering) -> None:
    """One effect of the lowered instruction changed (in place)."""
    out = lw.out
    for k, line in enumerate(out):
        if line.startswith("\tjsr rt_out"):       # the value written to the port
            out.insert(k, "\teori.l #1,d7")
            return
    for k in range(len(out) - 1, -1, -1):
        line = out[k].strip()
        if not line or line.endswith(":") or NOT_A_WRITE.match(line):
            continue
        if "-(a7)" in line or "(a7)+" in line or line.startswith(("movem", "lea", "pea")):
            continue
        m = GUEST_REG.search(line)
        if m:
            r = m.group(1)
            out.insert(k + 1, f"\t{'eori.l #1,' if r[0] == 'd' else 'addq.l #1,'}{r}")
            return
        m = GUEST_MEM.search(line)
        if m and line.split()[0].split(".")[0] in ("move", "or", "and", "eor", "add", "sub", "not",
                                                    "clr", "bset", "andi", "ori", "eori", "addq",
                                                    "subq", "neg"):
            ea = m.group(1)
            if ea.startswith("G_FL"):
                ea = "G_FL+1(a6)"
            bit = "$10" if ea.startswith("G_AF") else "1"     # AF is bit 4 of its byte
            out.insert(k + 1, f"\teori.b #{bit},{ea}")
            return
    for k in range(len(out) - 1, -1, -1):
        mm = re.match(r"^\tb(eq|ne|cs|cc|vs|vc|mi|pl|lt|ge|le|gt|hi|ls)\s+(\S+)$", out[k])
        if mm:
            out[k] = f"\tb{L.INVERT[mm.group(1)]} {mm.group(2)}"
            return
    for lines in (out, lw.cold):
        for k, line in enumerate(lines):
            mm = re.match(r"^\tmove\.l #(\S+),d7$", line)
            if mm and any("jmp T_" in x for x in lines[k + 1:k + 4]):
                lines.insert(k + 1, "\teori.l #1,d7")
                return


def opcode_plant(key):
    bits, opc = key

    def lower(i, ctx):
        lw = real_lower(i, ctx)
        if i.bits == bits and opcode(i) == opc:
            perturb(lw)
        return lw
    return lower


def run_opcode(key, planted: bool) -> tuple[str, int, int]:
    L.lower = opcode_plant(key) if planted else real_lower
    try:
        h = M.Harness(7)
        S.opcode_corpus(h, key)
        h.flush()
        return f"{key[0]}:{key[1]}", len(h.bad), sum(h.count.values())
    finally:
        L.lower = real_lower


# -- targeted plants ---------------------------------------------------------------------

def method(name, f):
    return ("method", name, f)


def text(old, new):
    return ("helpers", old, new)


def no_mid_swap(self, r, w):
    if w == 16:
        self.e(f"ror.w #8,{r}")
    elif w == 32:
        self.e(f"ror.w #8,{r}")
        self.e(f"ror.w #8,{r}")


real_ea, real_branch = L.Lowering.ea, L.Lowering.branch_cc
real_far_ptr, real_put = L.Lowering.far_ptr, L.Lowering.put_reg


def ea_no_scale(self, m):
    return real_ea(self, L.Mem(**{**m.__dict__, "scale": 1}) if m.scale > 1 else m)


def ea16_no_clear(self, m):
    s = real_ea(self, m)
    if m.asize == 16:
        self.out[:] = [x for x in self.out if x != "\tmoveq #0,d6"]
    return s


def branch_always_ccr(self, cc, target, taken=True):
    self.ccr = set(L.CC4)
    real_branch(self, cc, target, taken)


def store_ccr_full(self, flags, defined):
    if flags & L.CC4:
        self.e("move.w ccr,G_FL(a6)")


def x_never(self):
    self.x_cf = True


def sp_add_long(self, k):
    sz = "l"
    if k > 0:
        self.e(f"addq.{sz} #{k},d4" if k <= 8 else f"add.{sz} #{L.hx(k)},d4")
    elif k < 0:
        self.e(f"subq.{sz} #{-k},d4" if -k <= 8 else f"sub.{sz} #{L.hx(-k)},d4")


def far_ptr_at_2(self, m, ow):
    real_far_ptr(self, m, 16 if ow == 32 else ow)


def put_high_byte_wrong(self, name, src):
    kind, r, w = self.reg(name)
    if kind == "h":
        self.e(f"bfins {src},{r}{{8:8}}")
        return
    real_put(self, name, src)


def lsl_n_swap16(self, n, d):
    if n >= 16:
        self.e(f"swap {d}")
        self.e(f"clr.w {d}")
        n -= 16
    while n:
        k = min(n, 8)
        self.e(f"lsl.l #{k},{d}")
        n -= k


def no_z_preset(self):
    real = L.Lowering.e

    def e(self2, line):
        if line != "ori #4,ccr":
            real(self2, line)
    self.e = e.__get__(self)


def arith_no_z(self, op):
    no_z_preset(self)
    real_arith(self, op)


real_arith = L.Lowering.arith


def string_forward_only(self):
    """The DF test and its branch dropped: always the forward loop."""
    real_string(self)
    k = self.out.index("\ttst.b G_DF(a6)")
    del self.out[k:k + 2]


real_string = L.Lowering.string


def string_into_back(self):
    """A single string op's forward loop falls into the backward one (step 16k)."""
    real_string(self)
    if not self.i.rep and "\ttst.b G_DF(a6)" in self.out:
        k = self.out.index("\ttst.b G_DF(a6)")
        del self.out[next(j for j in range(k + 2, len(self.out)) if self.out[j].startswith("\tbra "))]


def rep_count_long(self):
    real_string(self)
    self.out[:] = [x.replace("tst.w d1", "tst.l d1").replace("subq.w #1,d1", "subq.l #1,d1")
                   for x in self.out]


def cdq_spl(self):
    self.e("tst.l d0")
    self.e("spl d2")
    self.e("extb.l d2")


def idiv8_no_range(self, sign):
    real_div(self, sign)
    if self.i.width == 8 and sign:
        k = max(j for j, x in enumerate(self.out) if x.startswith("\tbne "))
        del self.out[k]


real_div = L.Lowering.div


def sti_no_rearm(self):
    self.e("move.b #1,G_IF(a6)")


def parity_inverted(self, cc, target, taken=True):
    if cc in ("p", "np"):
        cc = "np" if cc == "p" else "p"
    real_branch(self, cc, target, taken)


TARGETED = {
    "a dword load without its middle swap (Lowering.swap)": method("swap", no_mid_swap),
    "SIB scale ignored (Lowering.ea)": method("ea", ea_no_scale),
    "a 16-bit offset not cleared above its word (Lowering.ea)": method("ea", ea16_no_clear),
    "a reader trusts the CCR without its setter (Lowering.branch_cc)": method("branch_cc", branch_always_ccr),
    "flags stored whole, the kept ones lost (Lowering.store_ccr)": method("store_ccr", store_ccr_full),
    "adc and sbb take a stale X (Lowering.x_from_cf)": method("x_from_cf", x_never),
    "addx and subx without the Z preset (Lowering.arith)": method("arith", arith_no_z),
    "parity sense inverted (Lowering.branch_cc)": method("branch_cc", parity_inverted),
    "strings ignore DF (Lowering.string)": method("string", string_forward_only),
    "a single string op runs both loops (Lowering.string)": method("string", string_into_back),
    "a 16-bit REP count taken as ECX (Lowering.string)": method("string", rep_count_long),
    "cdq fills with the inverted sign (Lowering.op_cdq)": method("op_cdq", cdq_spl),
    "idiv r/m8 accepts any 16-bit quotient (Lowering.div)": method("div", idiv8_no_range),
    "a 16-bit stack does not wrap (Lowering.sp_add)": method("sp_add", sp_add_long),
    "a far pointer's selector read at +2 always (Lowering.far_ptr)": method("far_ptr", far_ptr_at_2),
    "a high-byte write into bits 23-16 (Lowering.put_reg)": method("put_reg", put_high_byte_wrong),
    "shld's shift by 16 without a last step (Lowering.lsl_n)": method("lsl_n", lsl_n_swap16),
    "sti does not re-arm G_IRQ (Lowering.op_sti)": method("op_sti", sti_no_rearm),
    "popf/iret do not re-arm G_IRQ (support __set_flags_word)": text(
        "\tbne.s\t.5\t\t\t; IF already set: nothing was held by it\n\tmove.b\t#1,G_IRQ(a6)",
        "\tbne.s\t.5\t\t\t; IF already set: nothing was held by it\n\tnop"),
    "real-mode segment base selector * 8 (support __sload)": text("\tmove.l\td7,d0\n\tlsl.l\t#4,d0",
                                                                  "\tmove.l\td7,d0\n\tlsl.l\t#3,d0"),
    "descriptor accessed bit set (support __sload)": text("\tmove.b\t7(a0),d0", "\tbset\t#0,5(a0)\n\tmove.b\t7(a0),d0"),
    "descriptor base without its top byte (support __sload)": text("\tmove.b\t7(a0),d0", "\tmoveq\t#0,d0"),
    "conforming code at any DPL (support __sload)": text(
        "\tbtst\t#3,d2\n\tbeq\t.trap\n\tmove.b\td1,d0",
        "\tbtst\t#3,d2\n\tbeq\t.trap\n\tbtst\t#2,d2\n\tbne.s\t.ok\n\tmove.b\td1,d0"),
}


class Caught(Exception):
    """A targeted plant's first caught batch: the rest of the corpus is not needed."""


class FirstCatch(M.Harness):
    """The harness, stopping at the end of the first batch with a mismatch (a plant that
    makes cases run to the 68k timeout would otherwise spend it on every such case)."""
    last = None

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        FirstCatch.last = self

    def flush(self) -> None:
        super().flush()
        if self.bad:
            raise Caught


def run_targeted(name: str) -> tuple[str, int, int]:
    kind, a, b = TARGETED[name]
    saved = getattr(L.Lowering, a) if kind == "method" else None
    if kind == "method":
        setattr(L.Lowering, a, b)
    else:
        assert a in real_helpers, a
        M.HELPERS = real_helpers.replace(a, b)
    try:
        try:
            h = X.run(["--states", "3", "--space", "3", "--blocks", "1500"], quiet=True, harness=FirstCatch)
            h.flush()
        except Caught:
            h = FirstCatch.last
        return name, len(h.bad), sum(h.count.values())
    finally:
        if kind == "method":
            setattr(L.Lowering, a, saved)
        M.HELPERS = real_helpers


def main() -> int:
    ks = S.keys()
    workers = int(os.environ.get("COM_WORKERS") or max(1, (os.cpu_count() or 2) // 2))   # half the machine (AGENTS.md)
    def progress(what, results):
        out = []
        for k, r in enumerate(results, 1):
            out.append(r)
            if k % 25 == 0 or k == len(ks):
                print(f"  {what}: {k} done", file=sys.stderr, flush=True)
        return out

    with ProcessPoolExecutor(workers) as ex:
        clean = progress("clean opcodes", ex.map(run_opcode, ks, [False] * len(ks)))
        dirty = [c for c in clean if c[1]]
        if dirty:
            print("SABOTAGE-68K-386 FAIL: the unplanted opcode corpus has mismatches:", dirty[:10])
            return 1
        empty = [c[0] for c in clean if not c[2]]
        if empty:
            print("SABOTAGE-68K-386 FAIL: opcodes with no cases:", empty)
            return 1
        planted = progress("planted opcodes", ex.map(run_opcode, ks, [True] * len(ks)))
        targeted = []
        for r in ex.map(run_targeted, TARGETED):
            print(f"  targeted: {r[0]}", file=sys.stderr, flush=True)
            targeted.append(r)
    missed = [p[0] for p in planted if not p[1]]
    for name, bad, total in targeted:
        print(f"{'caught' if bad else 'MISSED'}: {name} ({bad} of {total} cases)")
        if not bad:
            missed.append(name)
    print(f"opcode plants: {len(planted) - sum(1 for p in planted if not p[1])} of {len(planted)} caught"
          f" ({sum(c[2] for c in clean)} cases per pass)")
    if missed:
        print("SABOTAGE-68K-386 FAIL: not caught:", "; ".join(missed))
        return 1
    print(f"SABOTAGE-68K-386 PASS: {len(planted)} opcode plants and {len(targeted)} targeted plants caught")
    return 0


if __name__ == "__main__":
    sys.exit(main())
