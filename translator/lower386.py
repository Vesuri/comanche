"""Lower one decoded 386 instruction (translator/decode.py with `bits`) to 68020, Motorola
syntax for vasm, under Comanche's register and memory contract (docs/translator-design.md,
"Comanche's back end (P4)").

Written for this project after X-Wing's translator/lower.py (pinned in
manifest/references.tsv): the same shape (one instruction, a context from its program or
test, demand-driven flag stores, the CCR fused with the next reader), rewritten for the
386 forms, 32-bit registers and little-endian guest RAM.

Registers: d0 EAX, d1 ECX, d2 EDX, d3 EBX, d4 ESP, d5 EBP, a4 ESI, a5 EDI, whole (a 16-
or 8-bit write keeps the other bits, as on the 386). a6 = GUEST, the host address of
linear 0: guest byte L is at a6 + L (little-endian: a word or dword is swapped on every
load and store). a1, a2, a3 = the host addresses of the ES, SS and DS bases (a6 + base);
the state block below a6 holds every segment register's selector, host base and size bit
(`G_xS`, `G_xSH`, `G_xSZ`). d6, d7, a0 are scratch; a7 is the native stack.

Flags (state block): G_FL's low byte (G_FL+1) is a 68k CCR image of CF (C), OF (V), ZF (Z)
and SF (N); X is not guest state. PF is the even parity of G_PF; AF is bit 4 of G_AF;
DF, IF, TF bytes; G_FX = FLAGS bits 12-15. An instruction stores the flags it defines
that are live after it (`Ctx.live`); with `Ctx.fuse` the next instruction reads them from
the CCR (`Ctx.ccr_in`) and the setter leaves out what only that reader needs.

Segment loads, descriptor checks and the FLAGS image are support routines
(translator/support386.py). States the game never enters (paging, a null selector load,
an undefined selector, TF, a return to virtual-8086 mode) stop through rt_trap with the
instruction's EIP in G_EIP: loud stops. Forms the P2 map does not hold raise LowerError.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field, replace

from .decode import Far, Imm, Insn, Mem, Reg, Rel
from .ir import FLAG_KINDS, STATUS, ref_written
from .sem import lift

GREG = {"eax": "d0", "ecx": "d1", "edx": "d2", "ebx": "d3", "esp": "d4", "ebp": "d5",
        "esi": "a4", "edi": "a5"}
SHORT = {r[1:]: r for r in GREG}                       # ax -> eax
LOW8 = {"al": "eax", "cl": "ecx", "dl": "edx", "bl": "ebx"}
HIGH8 = {"ah": "eax", "ch": "ecx", "dh": "edx", "bh": "ebx"}
SREGS = ("es", "cs", "ss", "ds", "fs", "gs")
SEGA = {"es": "a1", "ss": "a2", "ds": "a3"}
SZ = {8: "b", 16: "w", 32: "l"}
MASK = {8: 0xFF, 16: 0xFFFF, 32: 0xFFFFFFFF}
CC4 = frozenset({"CF", "OF", "ZF", "SF"})
ALL = frozenset(STATUS)
CCR_BIT = {"CF": 1, "OF": 2, "ZF": 4, "SF": 8}
CC68 = {"o": "vs", "no": "vc", "b": "cs", "ae": "cc", "e": "eq", "ne": "ne", "be": "ls",
        "a": "hi", "s": "mi", "ns": "pl", "l": "lt", "ge": "ge", "le": "le", "g": "gt"}
CC_READS = {"o": {"OF"}, "no": {"OF"}, "b": {"CF"}, "ae": {"CF"}, "e": {"ZF"}, "ne": {"ZF"},
            "be": {"CF", "ZF"}, "a": {"CF", "ZF"}, "s": {"SF"}, "ns": {"SF"},
            "p": {"PF"}, "np": {"PF"}, "l": {"SF", "OF"}, "ge": {"SF", "OF"},
            "le": {"SF", "OF", "ZF"}, "g": {"SF", "OF", "ZF"}}
INVERT = {"eq": "ne", "ne": "eq", "cs": "cc", "cc": "cs", "vs": "vc", "vc": "vs", "mi": "pl",
          "pl": "mi", "lt": "ge", "ge": "lt", "le": "gt", "gt": "le", "hi": "ls", "ls": "hi"}

# The state block below a6 (negative offsets; words and longs even).
STATE_EQU = (
    ("G_FL", -2), ("G_PF", -3), ("G_AF", -4), ("G_DF", -5), ("G_IF", -6), ("G_TF", -7),
    ("G_IRQ", -8), ("G_FX", -10), ("G_EIP", -16), ("G_CR0", -20), ("G_GDTB", -24),
    ("G_IDTB", -28), ("G_GDTL", -30), ("G_IDTL", -32),
    # selectors: G_SEL - 2 * index (es cs ss ds fs gs)
    ("G_ES", -34), ("G_CS", -36), ("G_SS", -38), ("G_DS", -40), ("G_FS", -42), ("G_GS", -44),
    # host bases (a6 + base): G_SH - 4 * index
    ("G_ESH", -48), ("G_CSH", -52), ("G_SSH", -56), ("G_DSH", -60), ("G_FSH", -64),
    ("G_GSH", -68),
    # size bits (0/1): G_SZ - index
    ("G_ESZ", -69), ("G_CSZ", -70), ("G_SSZ", -71), ("G_DSZ", -72), ("G_FSZ", -73),
    ("G_GSZ", -74),
)
STATE = dict(STATE_EQU)
STATE_SIZE = 80                 # bytes of state block below a6
SEL = {s: f"G_{s.upper()}" for s in SREGS}
HOST = {s: f"G_{s.upper()}H" for s in SREGS}
SIZE = {s: f"G_{s.upper()}Z" for s in SREGS}

# 68k mnemonics that leave the CCR as it was (the rest change it).
CCR_NEUTRAL = re.compile(r"^(lea|movea|adda|suba|pea|exg|jmp|nop|move\.w\s+ccr,|movem|dc\.|"
                         r"b(ra|hi|ls|cc|cs|ne|eq|vc|vs|pl|mi|ge|lt|gt|le)(\.[sbwl])?\s)")
# 68k mnemonics that change X (the rest keep it).
X_CHANGERS = re.compile(r"^(add(?!a)|addq|addx|addi|sub(?!a)|subq|subx|subi|neg|negx|as[lr]|"
                        r"ls[lr]|rox[lr]|abcd|sbcd|nbcd|jsr|bsr|move(\.w)?\s+[^,]+,ccr|"
                        r"(andi|eori)(\.b)?\s+#\S+,ccr)")


class LowerError(Exception):
    pass


def hx(v: int) -> str:
    return f"${v:x}" if v > 9 else str(v)


def sx(v: int) -> str:
    return f"-{hx(-v)}" if v < 0 else hx(v)


def signed(v: int, w: int) -> int:
    v &= (1 << w) - 1
    return v - (1 << w) if v >> (w - 1) else v


def bswap(v: int, w: int) -> int:
    return int.from_bytes((v & MASK[w]).to_bytes(w // 8, "little"), "big") if w > 8 else v & 0xFF


def flag_effects(i: Insn, stack: int) -> tuple[set, set, set]:
    """(reads, must-writes, may-writes) of the six status flags, from the IR: a flags op
    or setflag skipped by a forward branch (a count of 0, a REP count of 0) may write."""
    ops = lift(i, stack)
    reads, must, may = set(), set(), set()
    open_to: list[str] = []
    for op in ops:
        if op.op == "label":
            while op.args[0] in open_to:
                open_to.remove(op.args[0])
            continue
        if op.op == "br":
            open_to.append(op.args[1])
        if op.op == "flag" and op.args[0] in ALL:
            reads.add(op.args[0])
        elif op.op == "cond":
            reads |= CC_READS[op.args[0]]
        elif op.op == "bcd":
            reads |= {"CF", "AF"}
        w = set()
        if op.op == "flags":
            w = ref_written(op.args[0])            # REF_KEPT flags pass through
        elif op.op == "setflag" and op.args[0] in ALL:
            w = {op.args[0]}
        elif op.op == "bcd":
            w = set(ALL)
        (may if open_to else must).update(w)
    return reads, must, may - must


RUNTIME_EXITS = ("fault", "trap", "int", "halt")


def side_live(i: Insn, stack: int) -> set:
    """Flags live at an exit to the runtime inside the instruction (a divide fault, a trap,
    an interrupt): all but those it surely wrote before the first such exit."""
    written = set()
    open_to: list[str] = []
    for op in lift(i, stack):
        if op.op == "label":
            while op.args[0] in open_to:
                open_to.remove(op.args[0])
        elif op.op == "br":
            open_to.append(op.args[1])
        elif op.op in RUNTIME_EXITS and not (op.op == "int" and i.op == "int"):
            return set(ALL) - written           # (int n: its successor's flags, prog386 16f)
        elif not open_to:
            if op.op == "flags":
                written |= ref_written(op.args[0])
            elif op.op == "setflag" and op.args[0] in ALL:
                written.add(op.args[0])
    return set()


def transfer(i: Insn, stack: int, live_out: set) -> set:
    reads, must, _ = flag_effects(i, stack)
    return reads | (set(live_out) - must) | side_live(i, stack)


@dataclass
class Ctx:
    """What the lowering of one instruction needs from its program or test."""
    label: str                                 # this instruction's label
    stack: int = 32                            # the stack segment's size (SS's B bit)
    live: frozenset = ALL                      # status flags live after (to store)
    ccr_in: frozenset = frozenset()            # flags valid in the CCR at entry (x86 meaning)
    x_in: bool = False                         # X = guest CF at entry
    exits: object = None                       # Exits: where transfers go (test or program)
    stats: Counter = field(default_factory=Counter)
    vga: bool = False                          # a VGA site: memory through the VGA model
    smc: tuple | None = None                   # a self-modified field: (kind, its EIP, bytes)
    df0: bool = False                          # the program's DF-0 contract (prog386): DF is 0


class TestExits:
    """Test mode: every transfer leaves through a stub that reports EIP in d7 (and the
    vector in d6)."""

    def branch(self, lw, target: int) -> str | None:
        """A label a conditional branch may take straight to target, if any."""
        return None

    def jump(self, lw, target: int) -> list[str]:
        return [f"move.l #{hx(target)},d7", "jmp T_JUMP"]

    def call(self, lw, target: int) -> list[str]:
        return [f"move.l #{hx(target)},d7", "jmp T_CALL"]

    def jump_reg(self, lw, kind: str) -> list[str]:
        """d7 holds the target EIP (kind: jump, call, ret, far)."""
        return [f"jmp T_{kind.upper()}"]

    def int(self, lw, vector: int, next_ip: int) -> list[str]:
        return [f"move.l #{hx(next_ip)},d7", f"move.l #{hx(vector)},d6", "jmp T_INT"]

    def fault(self, lw, vector: int) -> list[str]:
        return [f"move.l #{hx(lw.i.ip)},d7", f"move.l #{hx(vector)},d6", "jmp T_FAULT"]

    def halt(self, lw) -> list[str]:
        return [f"move.l #{hx(lw.i.next_ip)},d7", "jmp T_HALT"]


class Lowering:
    def __init__(self, insn: Insn, ctx: Ctx):
        self.i, self.c = insn, ctx
        self.x = ctx.exits or TestExits()
        self.out: list[str] = []
        self.cold: list[str] = []
        self.nl = 0
        self.ccr: set = set(ctx.ccr_in)
        self.x_cf = ctx.x_in
        self.stats = ctx.stats
        self.reads, self.must, self.may = flag_effects(insn, ctx.stack)

    # -- emission ------------------------------------------------------------
    def e(self, line: str) -> None:
        if not CCR_NEUTRAL.match(line):
            self.ccr = set()
        if X_CHANGERS.match(line):
            self.x_cf = False
        self.out.append("\t" + line)

    def local(self) -> str:
        self.nl += 1
        return f"{self.c.label}_{self.nl}"

    def at(self, label: str) -> None:
        self.out.append(f"{label}:")

    def cold_exit(self, lines: list[str]) -> str:
        lab = self.local()
        self.cold.append(f"{lab}:")
        self.cold += [x if x.endswith(":") else "\t" + x for x in lines]
        return lab

    def emit_exit(self, lines: list[str]) -> None:
        """Exit lines (an exit's own labels end in a colon)."""
        for x in lines:
            if x.endswith(":"):
                self.at(x[:-1])
            else:
                self.e(x)

    def trap(self, why: str) -> list[str]:
        """A loud stop at this instruction."""
        self.stats[f"trap site: {why}"] += 1
        return [f"move.l #{hx(self.i.ip)},G_EIP(a6)", "jmp rt_trap"]

    def need(self, defined) -> set:
        return set(defined) & set(self.c.live)

    # -- registers -------------------------------------------------------------
    def reg(self, name: str):
        """(kind, 68k register, width): kind d (data, low part), a (address), h (bits 15-8)."""
        if name in GREG:
            r = GREG[name]
            return ("a" if r[0] == "a" else "d", r, 32)
        if name in SHORT:
            r = GREG[SHORT[name]]
            return ("a" if r[0] == "a" else "d", r, 16)
        if name in LOW8:
            return ("d", GREG[LOW8[name]], 8)
        if name in HIGH8:
            return ("h", GREG[HIGH8[name]], 8)
        raise LowerError(f"register {name}")

    def get_reg(self, name: str, dst: str) -> str:
        """The register's value into data register dst (low w bits; upper bits are those
        of the 68k register for d/a kinds, zero for h)."""
        kind, r, w = self.reg(name)
        if kind == "h":
            self.e(f"bfextu {r}{{16:8}},{dst}")
        elif r != dst:
            self.e(f"move.l {r},{dst}")
        return dst

    def put_reg(self, name: str, src: str) -> None:
        """Write the low w bits of data register src into the guest register."""
        kind, r, w = self.reg(name)
        if kind == "h":
            self.e(f"bfins {src},{r}{{16:8}}")
        elif kind == "a":
            if w == 32:
                self.e(f"movea.l {src},{r}")
            else:
                scratch = "d6" if src != "d6" else "d7"
                self.e(f"move.l {r},{scratch}")
                self.e(f"move.w {src},{scratch}")
                self.e(f"movea.l {scratch},{r}")
        elif src != r:
            self.e(f"move.{SZ[w]} {src},{r}")

    # -- memory ----------------------------------------------------------------
    def seg_base(self, seg: str) -> str:
        if seg in SEGA:
            return SEGA[seg]
        self.e(f"movea.l {HOST[seg]}(a6),a0")
        return "a0"

    def ea(self, m: Mem) -> str:
        """A 68k effective address of the operand's first byte (a0 and d6 may be used to
        form it; a0 then holds it)."""
        if m.asize == 32 and self.c.smc and self.c.smc[0] == "disp":
            return self.ea_live(m)
        if m.asize == 32:
            disp = signed(m.disp, 32)
            sb = self.seg_base(m.seg)
            base = GREG[m.base] if m.base else None
            index = GREG[m.index] if m.index else None
            scale = f"*{m.scale}" if m.scale > 1 else ""
            if base and index:
                if sb == "a0":
                    self.e(f"adda.l {base},a0")
                else:
                    self.e(f"lea (0,{sb},{base}.l),a0")
                return f"({sx(disp)},a0,{index}.l{scale})"
            if base or index:
                return f"({sx(disp)},{sb},{base or index}.l{scale if index else ''})"
            return f"({sx(disp)},{sb})"
        # 16-bit offsets wrap at 64 KiB
        sb = self.seg_base(m.seg)
        parts = [r for r in (m.base, m.index) if r]
        if not parts:
            return f"({hx(m.disp & 0xFFFF)},{sb})"
        if sb == "a0":
            self.e("move.l a0,-(a7)")
        self.e("moveq #0,d6")
        self.e(f"move.w {GREG[SHORT[parts[0]]]},d6")
        if len(parts) == 2:
            self.e(f"add.w {GREG[SHORT[parts[1]]]},d6")
        if m.disp & 0xFFFF:
            self.e(f"add.w #{hx(m.disp & 0xFFFF)},d6")
        if sb == "a0":
            self.e("movea.l (a7)+,a0")
        self.e(f"lea (0,{sb},d6.l),a0")
        return "(a0)"

    def ea_live(self, m: Mem) -> str:
        """ea() with the displacement read from the code (a self-modified field): d6 = the
        little-endian dword at CS:field, a0 = segment base + d6 (+ base)."""
        self.e("movea.l G_CSH(a6),a0")
        self.e(f"move.l ({sx(self.c.smc[1])},a0),d6")
        self.swap("d6", 32)
        sb = self.seg_base(m.seg)
        self.e(f"lea (0,{sb},d6.l),a0")
        if m.base:
            self.e(f"adda.l {GREG[m.base]},a0")
        if m.index:
            return f"(0,a0,{GREG[m.index]}.l{f'*{m.scale}' if m.scale > 1 else ''})"
        return "(a0)"

    def load(self, ea: str, w: int, dst: str) -> str:
        """The little-endian value at ea into data register dst (low w bits). At a VGA
        site through rt_vga_ld<w> (a0 = the host address, d7 = the value; the VGA window
        through the VGA model, the rest as memory)."""
        if self.c.vga:
            self.e(f"lea {ea},a0")
            self.e(f"jsr rt_vga_ld{w}")
            if dst != "d7":
                self.e(f"move.{SZ[w]} d7,{dst}")
            self.stats["vga access"] += 1
            return dst
        self.e(f"move.{SZ[w]} {ea},{dst}")
        self.swap(dst, w)
        return dst

    def vga_st8(self, src: str) -> None:
        """A byte store at a VGA site (16x), a0 its host address: its window offset below
        vga_st_size (0 unless the write form is mode 0's plain one with a single plane
        enabled, src/runtime386/vga386.c) goes to that plane's bytes (vga_st_one) with one
        move.b, and a store in the shown page counts a shown change, as rt_vga_st8 does;
        any other store calls rt_vga_st8 (a cold call). The view's copy (root, 0929Bh)
        and the panel's scaler (root, 171AFh) store a byte at a time into one plane."""
        t = "d6" if src != "d6" else "d7"
        done = self.local()
        call = self.cold_exit([f"move.l {src},-(a7)", "jsr rt_vga_st8", "lea 4(a7),a7",
                               f"bra {done}"])
        self.e(f"move.l a0,{t}")
        self.e(f"sub.l a6,{t}")
        self.e(f"sub.l vga_win_base,{t}")
        self.e(f"cmp.l vga_st_size,{t}")
        self.e(f"bhs {call}")
        self.e("movea.l vga_st_one,a0")
        self.e(f"move.b {src},(a0,{t}.l)")
        self.e(f"sub.l vga_shown_start,{t}")
        self.e(f"andi.l #$ffff,{t}")
        self.e(f"cmp.l vga_shown_bytes,{t}")
        self.e(f"bhs.s {done}")
        self.e("addq.l #1,vga_shown_changes")
        self.at(done)
        self.stats["vga st8 inline"] += 1

    def swap(self, r: str, w: int) -> None:
        if w == 16:
            self.e(f"ror.w #8,{r}")
        elif w == 32:
            self.e(f"ror.w #8,{r}")
            self.e(f"swap {r}")
            self.e(f"ror.w #8,{r}")

    def store(self, ea: str, w: int, src: str, keep: bool = False) -> None:
        """Data register src's low w bits to ea, little-endian (src swapped back if keep).
        At a VGA site through rt_vga_st<w> (a0 = the host address, the value on the stack;
        src is left as it is), a byte inline first (vga_st8)."""
        if self.c.vga:
            self.e(f"lea {ea},a0")
            if w == 8:
                self.vga_st8(src)
                return
            self.e(f"move.l {src},-(a7)")
            self.e(f"jsr rt_vga_st{w}")
            self.e("lea 4(a7),a7")
            self.stats["vga access"] += 1
            return
        if w == 8:
            self.e(f"move.b {src},{ea}")
            return
        self.swap(src, w)
        self.e(f"move.{SZ[w]} {src},{ea}")
        if keep:
            self.swap(src, w)

    def read(self, o, w: int, dst: str) -> str:
        """Operand o's value (low w bits) into data register dst."""
        if isinstance(o, Imm):
            self.movei(o.value & MASK[w], dst, w)
        elif isinstance(o, Reg):
            if o.name in SREGS:
                self.e(f"moveq #0,{dst}")
                self.e(f"move.w {SEL[o.name]}(a6),{dst}")
            else:
                self.get_reg(o.name, dst)
        else:
            self.load(self.ea(o), w, dst)
        return dst

    def movei(self, v: int, dst: str, w: int = 32) -> None:
        sv = signed(v, 32) if w == 32 else v
        if w == 32 and -128 <= sv <= 127:
            self.e(f"moveq #{sv},{dst}")
        else:
            self.e(f"move.{SZ[w]} #{hx(v & MASK[w])},{dst}")

    def write(self, o, w: int, src: str) -> None:
        """Data register src's low w bits into operand o."""
        if isinstance(o, Reg):
            if o.name in SREGS:
                self.sload(o.name, src)
            else:
                self.put_reg(o.name, src)
        else:
            self.store(self.ea(o), w, src)

    def sload(self, sreg: str, src: str) -> None:
        """Load a segment register from src's low word (support386 __sload_<sreg>)."""
        if src != "d7":
            self.e(f"move.l {src},d7")
        self.e(f"move.l #{hx(self.i.ip)},G_EIP(a6)")
        self.e(f"jsr __sload_{sreg}")
        self.stats["segment load"] += 1

    # -- flags -------------------------------------------------------------------
    def store_ccr(self, flags: set, defined: set) -> None:
        """Store `flags` (of CF OF ZF SF) from the CCR, which holds them with x86 meaning."""
        flags = set(flags) & CC4
        if not flags:
            return
        others = CC4 - flags
        if all(f not in self.c.live or f in defined for f in others):
            self.e("move.w ccr,G_FL(a6)")
            return
        m = sum(CCR_BIT[f] for f in flags)
        self.e("move.w ccr,d6")
        self.e(f"andi.b #{hx(m)},d6")
        self.e(f"andi.b #{hx(~m & 0xFF)},G_FL+1(a6)")
        self.e("or.b d6,G_FL+1(a6)")
        self.stats["flag merge"] += 1

    def set_flag_bit(self, f: str, src: str) -> None:
        """Flag f (CF OF ZF SF) from bit 0 of data register src (other bits ignored)."""
        bit = CCR_BIT[f]
        self.e(f"andi.b #1,{src}")
        if bit > 1:
            self.e(f"lsl.b #{bit.bit_length() - 1},{src}")
        self.e(f"andi.b #{hx(~bit & 0xFF)},G_FL+1(a6)")
        self.e(f"or.b {src},G_FL+1(a6)")

    def pf(self, src: str) -> None:
        self.e(f"move.b {src},G_PF(a6)")

    def flag_to(self, f: str, dst: str) -> None:
        """Flag f's value (0/1) into data register dst from the state block."""
        if f in CC4:
            self.e(f"moveq #0,{dst}")
            self.e(f"btst #{CCR_BIT[f].bit_length() - 1},G_FL+1(a6)")
            self.e(f"sne {dst}")
            self.e(f"neg.b {dst}")
        elif f == "PF":
            self.e(f"moveq #0,{dst}")
            self.e(f"move.b G_PF(a6),{dst}")
            self.e(f"move.b __parity(pc,{dst}.w),{dst}")
            self.e(f"lsr.b #2,{dst}")
        elif f == "AF":
            self.e(f"moveq #0,{dst}")
            self.e(f"btst #4,G_AF(a6)")
            self.e(f"sne {dst}")
            self.e(f"neg.b {dst}")
        else:
            self.e(f"moveq #0,{dst}")
            self.e(f"move.b G_{f}(a6),{dst}")

    def x_from_cf(self) -> None:
        """X = guest CF (from the CCR if it holds it there)."""
        if self.x_cf:
            return
        self.e("move.w G_FL(a6),-(a7)")
        self.e("lsr.w (a7)+")                   # C = X = bit 0 of the image
        self.x_cf = True

    def branch_cc(self, cc: str, target: str, taken: bool = True) -> None:
        """Branch to target when x86 condition cc holds (or does not, taken=False)."""
        if cc in ("p", "np"):
            self.e("moveq #0,d6")
            self.e("move.b G_PF(a6),d6")
            self.e("tst.b __parity(pc,d6.w)")
            even = "ne" if (cc == "p") == taken else "eq"
            self.e(f"b{even} {target}")
            return
        m = CC68[cc] if taken else INVERT[CC68[cc]]
        if not CC_READS[cc] <= self.ccr:
            self.e("move.w G_FL(a6),ccr")
            self.ccr = set(CC4)
            self.stats["flags loaded"] += 1
        else:
            self.stats["flags fused"] += 1
        self.e(f"b{m} {target}")

    def cond_to(self, cc: str, dst: str) -> None:
        """Condition cc as 0/1 in data register dst's low byte."""
        if cc in ("p", "np"):
            self.flag_to("PF", dst)
            if cc == "np":
                self.e(f"eori.b #1,{dst}")
            return
        if not CC_READS[cc] <= self.ccr:
            self.e("move.w G_FL(a6),ccr")
            self.ccr = set(CC4)
        self.e(f"s{CC68[cc]} {dst}")
        self.e(f"neg.b {dst}")

    def af(self, a: str, b: str, r: str) -> None:
        """G_AF = a ^ b ^ r (bit 4 is AF); a, b, r are byte sources, d6 is used."""
        self.e(f"move.b {a},d6")
        self.e(f"eor.b {b},d6") if b.startswith("d") else (self.e(f"move.b {b},-(a7)"),
                                                           self.e("eor.b d6,(a7)"),
                                                           self.e("move.b (a7)+,d6"))
        self.e(f"eor.b {r},d6")
        self.e("move.b d6,G_AF(a6)")

    # -- dispatch ------------------------------------------------------------------
    def lower(self) -> "Lowering":
        if self.c.smc:
            self.live_operands()
        op = self.i.op
        fn = getattr(self, "op_" + op, None)
        if fn is None:
            raise LowerError(f"no lowering for {self.i} (not in the map)")
        # X stands for CF after the instruction only if it wrote CF through X on every path
        self.x_before, self.x_asserted = self.x_cf, False
        fn()
        if "CF" in self.must | self.may and not self.x_asserted:
            self.x_cf = False
        return self

    def live_operands(self) -> None:
        """A self-modified instruction (D16, code-writes.csv): the written field is read
        from guest code memory when the instruction runs. An immediate becomes the bytes
        at CS:field (add ch,imm8 is add ch,byte [cs:field]; a shift count likewise), a
        far jump's pointer the m16:16 at CS:field, a displacement a dword load in ea()."""
        kind, at, n = self.c.smc
        i = self.i
        if kind == "disp":
            if not any(isinstance(o, Mem) and o.asize == 32 for o in i.operands) or n != 4:
                raise LowerError(f"a live displacement of {n} bytes in {i}")
            self.stats["live operand"] += 1
            return
        new = []
        for o in i.operands:
            if kind == "imm" and isinstance(o, Imm):
                if o.width // 8 != n and not (i.op in ("shl", "shr", "sar") and n == 1):
                    raise LowerError(f"a live immediate of {n} bytes in {i}")
                o = Mem(8 * n, "cs", None, None, at, True, 32 if i.bits == 32 else 16)
            elif kind == "imm" and isinstance(o, Far):
                if n != 2 or at != i.ip + 1:
                    raise LowerError(f"a live far offset of {n} bytes in {i}")
                o = Mem(32, "cs", None, None, at, True, 32 if i.bits == 32 else 16)
            new.append(o)
        self.i = replace(i, operands=tuple(new))
        self.stats["live operand"] += 1

    # -- data movement ---------------------------------------------------------------
    def op_mov(self) -> None:
        i = self.i
        dst, src = i.operands
        w = i.width
        if isinstance(dst, Reg) and dst.name == "cr0":
            self.get_reg(src.name, "d7")
            go = self.cold_exit(self.trap("paging"))
            self.e("tst.l d7")
            self.e(f"bmi {go}")
            self.e("ori.b #$10,d7")
            self.e("move.l d7,G_CR0(a6)")
            return
        if isinstance(src, Reg) and src.name == "cr0":
            self.e("move.l G_CR0(a6),d7")
            self.put_reg(dst.name, "d7")
            return
        if isinstance(dst, Reg) and dst.name in SREGS:
            self.read(src, 16, "d7")
            self.sload(dst.name, "d7")
            return
        if isinstance(src, Reg) and src.name in SREGS:
            if isinstance(dst, Reg):
                self.read(src, 16, "d7")
                self.put_reg(dst.name, "d7")
            else:
                ea = self.ea(dst)
                self.e(f"move.w {SEL[src.name]}(a6),d7")
                self.store(ea, 16, "d7")
            return
        if isinstance(dst, Mem):
            ea = self.ea(dst)
            if isinstance(src, Imm) and self.c.vga:
                self.movei(src.value & MASK[w], "d7", w)
                self.store(ea, w, "d7")
                return
            if isinstance(src, Imm):
                v = bswap(src.value, w)
                self.e(f"move.{SZ[w]} #{hx(v)},{ea}")
                return
            kind, r, _ = self.reg(src.name)
            if w == 8 and kind == "d" and not self.c.vga:
                self.e(f"move.b {r},{ea}")
                return
            self.get_reg(src.name, "d7")
            self.store(ea, w, "d7")
            return
        # register destination
        kind, r, _ = self.reg(dst.name)
        if isinstance(src, Imm):
            if kind == "d":
                self.movei(src.value & MASK[w], r, w)
            elif kind == "a" and w == 32:
                self.e(f"movea.l #{hx(src.value)},{r}")
            else:
                self.movei(src.value & MASK[w], "d7", w)
                self.put_reg(dst.name, "d7")
            return
        if isinstance(src, Mem):
            if kind == "d":
                self.load(self.ea(src), w, r)
            elif kind == "a" and w == 32:
                ea = self.ea(src)
                self.load(ea, w, "d7")
                self.e(f"movea.l d7,{r}")
            else:
                self.load(self.ea(src), w, "d7")
                self.put_reg(dst.name, "d7")
            return
        skind, sr, _ = self.reg(src.name)
        if kind == "d" and skind in ("d", "a"):
            self.e(f"move.{SZ[w]} {sr},{r}")
        elif kind == "a" and w == 32:
            self.e(f"movea.l {sr},{r}")
        else:
            self.get_reg(src.name, "d7")
            self.put_reg(dst.name, "d7")

    def op_movzx(self) -> None:
        self._ext(False)

    def op_movsx(self) -> None:
        self._ext(True)

    def _ext(self, sign: bool) -> None:
        i = self.i
        dst, src = i.operands
        sw = src.width
        self.read(src, sw, "d7")
        if sign:
            if sw == 8 and i.osize == 32:
                self.e("extb.l d7")
            elif sw == 8:
                self.e("ext.w d7")
            else:
                self.e("ext.l d7")
        else:
            if sw == 8:
                self.e("andi.l #$ff,d7" if i.osize == 32 else "andi.w #$ff,d7")
            else:
                self.e("andi.l #$ffff,d7")
        self.put_reg(dst.name, "d7")

    def op_lea(self) -> None:
        i = self.i
        dst, m = i.operands
        ow = i.osize
        if m.asize == 32:
            if m.base:
                self.e(f"move.l {GREG[m.base]},d7")
            else:
                self.e("moveq #0,d7")
            if m.index:
                self.e(f"move.l {GREG[m.index]},d6")
                if m.scale > 1:
                    self.e(f"lsl.l #{ {2: 1, 4: 2, 8: 3}[m.scale]},d6")
                self.e("add.l d6,d7")
            if m.disp:
                self.e(f"add.l #{hx(m.disp & MASK[32])},d7")
        else:
            self.e("moveq #0,d7")
            for r in (m.base, m.index):
                if r:
                    self.e(f"add.w {GREG[SHORT[r]]},d7")
            if m.disp & 0xFFFF:
                self.e(f"add.w #{hx(m.disp & 0xFFFF)},d7")
        self.put_reg(dst.name, "d7")

    def op_xchg(self) -> None:
        i = self.i
        a, b = i.operands
        w = i.width
        if isinstance(a, Reg) and isinstance(b, Reg):
            ka, ra, _ = self.reg(a.name)
            kb, rb, _ = self.reg(b.name)
            if w == 32:
                if ra != rb:
                    self.e(f"exg {ra},{rb}")
                return
            self.get_reg(a.name, "d7")
            self.e("move.l d7,-(a7)")
            self.get_reg(b.name, "d7")
            self.put_reg(a.name, "d7")
            self.e("move.l (a7)+,d7")
            self.put_reg(b.name, "d7")
            return
        m, r = (a, b) if isinstance(a, Mem) else (b, a)
        ea = self.ea(m)
        self.load(ea, w, "d7")
        self.get_reg(r.name, "d6")
        self.store(ea, w, "d6")
        self.put_reg(r.name, "d7")

    def op_cbw(self) -> None:
        self.e("ext.w d0")

    def op_cwde(self) -> None:
        self.e("ext.l d0")

    def op_cwd(self) -> None:
        self.e("move.w d0,d7")
        self.e("ext.l d7")
        self.e("swap d7")
        self.e("move.w d7,d2")

    def op_cdq(self) -> None:
        self.e("tst.l d0")
        self.e("smi d2")
        self.e("extb.l d2")

    # -- stack -----------------------------------------------------------------------
    def sp_ea(self) -> str:
        """The stack top's address (SS:ESP or SS:SP) after an ESP change."""
        if self.c.stack == 32:
            return "(a2,d4.l)"
        self.e("moveq #0,d6")
        self.e("move.w d4,d6")
        return "(a2,d6.l)"

    def sp_add(self, k: int) -> None:
        sz = "l" if self.c.stack == 32 else "w"
        if k > 0:
            self.e(f"addq.{sz} #{k},d4" if k <= 8 else f"add.{sz} #{hx(k)},d4")
        elif k < 0:
            self.e(f"subq.{sz} #{-k},d4" if -k <= 8 else f"sub.{sz} #{hx(-k)},d4")

    def push_d7(self, w: int) -> None:
        self.sp_add(-w // 8)
        self.store(self.sp_ea(), w, "d7")

    def pop_d7(self, w: int) -> None:
        self.load(self.sp_ea(), w, "d7")
        self.sp_add(w // 8)

    def op_push(self) -> None:
        i = self.i
        o = i.operands[0]
        w = i.osize
        if isinstance(o, Imm):
            self.sp_add(-w // 8)
            self.e(f"move.{SZ[w]} #{hx(bswap(o.value, w))},{self.sp_ea()}")
            return
        if isinstance(o, Reg) and o.name in SREGS:
            self.e("moveq #0,d7")
            self.e(f"move.w {SEL[o.name]}(a6),d7")
        else:
            self.read(o, w, "d7")
        self.push_d7(w)

    def op_pop(self) -> None:
        i = self.i
        o = i.operands[0]
        w = i.osize
        self.pop_d7(w)
        if isinstance(o, Reg) and o.name in SREGS:
            self.sload(o.name, "d7")
        else:
            self.write(o, w, "d7")

    def op_pushf(self) -> None:
        self.e("jsr __flags_word")
        if self.i.osize == 32:
            self.e("andi.l #$ffff,d7")
        self.push_d7(self.i.osize)

    def op_popf(self) -> None:
        self.pop_d7(self.i.osize)
        go = self.cold_exit(self.trap("TF set by POPF"))
        self.e("btst #8,d7")
        self.e(f"bne {go}")
        if self.c.df0:
            df = self.cold_exit(self.trap("DF set by POPF"))
            self.e("btst #10,d7")
            self.e(f"bne {df}")
        self.e("jsr __set_flags_word")

    # -- arithmetic and logic -----------------------------------------------------------
    def alu_src(self, o, w: int, scratch: str, logic: bool) -> str:
        """A 68k source operand for an ALU op at width w."""
        if isinstance(o, Imm):
            return f"#{hx(o.value & MASK[w])}"
        if isinstance(o, Reg):
            kind, r, _ = self.reg(o.name)
            if kind == "d" or (kind == "a" and not logic and w > 8):
                return r
            return self.get_reg(o.name, scratch)
        return self.load(self.ea(o), w, scratch)

    def dst_begin(self, o, w: int):
        """(68k data register holding the destination's value, write-back) for an RMW."""
        if isinstance(o, Reg):
            kind, r, _ = self.reg(o.name)
            if kind == "d":
                return r, lambda: None
            if kind == "a":
                self.e(f"move.l {r},d7")
                return "d7", lambda: self.e(f"movea.l d7,{r}")
            self.e(f"bfextu {r}{{16:8}},d7")
            return "d7", lambda: self.e(f"bfins d7,{r}{{16:8}}")
        ea = self.ea(o)
        self.load(ea, w, "d7")
        return "d7", lambda: self.store(ea, w, "d7")

    def op_add(self) -> None:
        self.arith("add")

    def op_sub(self) -> None:
        self.arith("sub")

    def op_cmp(self) -> None:
        self.arith("cmp")

    def op_and(self) -> None:
        self.arith("and")

    def op_or(self) -> None:
        self.arith("or")

    def op_xor(self) -> None:
        self.arith("eor")

    def op_test(self) -> None:
        self.arith("test")

    def op_adc(self) -> None:
        self.arith("addx")

    def op_sbb(self) -> None:
        self.arith("subx")

    def arith(self, op: str) -> None:
        i = self.i
        dst, src = i.operands
        w = i.width
        logic = op in ("and", "or", "eor", "test")
        carry = op in ("addx", "subx")
        kind = {"add": "add", "addx": "adc", "sub": "sub", "subx": "sbb", "cmp": "sub"}.get(op, "logic")
        defined = ref_written(kind)
        need = self.need(defined)
        if logic and "AF" in need:
            self.e("clr.b G_AF(a6)")              # the reference's AF after a logic op
        same = isinstance(dst, Reg) and isinstance(src, Reg) and dst.name == src.name
        if op == "eor" and same and not need:
            k, r, _ = self.reg(dst.name)
            if k == "d":
                self.e(f"moveq #0,{r}" if w == 32 else f"clr.{SZ[w]} {r}")
            else:
                self.e("moveq #0,d7")
                self.write(dst, w, "d7")
            return
        writes = op not in ("cmp", "test")
        if not writes and isinstance(dst, Reg) and self.reg(dst.name)[0] == "d":
            d, back = self.reg(dst.name)[1], (lambda: None)
        elif not writes:
            d, back = self.read(dst, w, "d7"), (lambda: None)
        else:
            d, back = self.dst_begin(dst, w)
        if op == "test" and same:
            self.e(f"tst.{SZ[w]} {d}")
            self.after_logic(need, defined, d)
            return
        if op == "test" and d != "d7" or op == "cmp" and need & {"PF", "AF"} and d != "d7":
            self.e(f"move.{SZ[w]} {d},d7")         # the result into a copy
            d = "d7"
        if op == "cmp" and need & {"PF", "AF"}:
            op = "sub"                             # the same flags, the result kept in d7
        s = d if same else self.alu_src(src, w, "d6", logic or carry or "AF" in need)
        if carry and not s.startswith("d"):
            self.e(f"move.{SZ[w]} {s},d6")
            s = "d6"
        if carry:
            self.x_from_cf()
        if "AF" in need and not logic:
            self.e(f"move.b {d},-(a7)")
            self.e(f"move.b #{hx(int(s[1:].replace('$', '0x'), 0) & 0xFF)},-(a7)" if s.startswith("#")
                   else f"move.b {s},-(a7)")
        if carry:
            self.e("ori #4,ccr")                  # Z = 1: addx and subx only clear it
        m68 = {"test": "and"}.get(op, op)
        if s.startswith("#") and m68 in ("add", "sub") and 1 <= int(s[1:].replace("$", "0x"), 0) <= 8:
            self.e(f"{m68}q.{SZ[w]} {s},{d}")
        elif s.startswith("#"):
            self.e(f"{m68}i.{SZ[w]} {s},{d}")
        else:
            self.e(f"{m68}.{SZ[w]} {s},{d}")
        if logic:
            self.after_logic(need, defined, d)
            if writes:
                back()
            return
        self.ccr = set(CC4)
        if op != "cmp":
            self.x_cf = self.x_asserted = True
        self.store_ccr(need & CC4, defined)
        if "PF" in need:
            self.pf(d)
        if "AF" in need:
            self.e("move.b (a7)+,d6")             # b
            self.e("eor.b d6,(a7)")               # a ^ b
            self.e("move.b (a7)+,d6")
            self.e(f"eor.b {d},d6")
            self.e("move.b d6,G_AF(a6)")
        if writes:
            back()

    def after_logic(self, need: set, defined: set, d: str) -> None:
        self.ccr = set(CC4)
        self.store_ccr(need & CC4, defined)
        if "PF" in need:
            self.pf(d)

    def op_inc(self) -> None:
        self.incdec("add")

    def op_dec(self) -> None:
        self.incdec("sub")

    def incdec(self, op: str) -> None:
        i = self.i
        o = i.operands[0]
        w = i.width
        defined = set(FLAG_KINDS["inc"][0])
        need = self.need(defined)
        d, back = self.dst_begin(o, w)
        if "AF" in need:
            self.e(f"move.b {d},-(a7)")
        self.e(f"{op}q.{SZ[w]} #1,{d}")
        self.ccr = {"OF", "ZF", "SF"}
        self.store_ccr(need & CC4, defined)
        if "PF" in need:
            self.pf(d)
        if "AF" in need:
            self.e("move.b (a7)+,d6")
            self.e(f"eor.b {d},d6")
            self.e("eori.b #1,d6")
            self.e("move.b d6,G_AF(a6)")
        back()

    def op_neg(self) -> None:
        i = self.i
        o = i.operands[0]
        w = i.width
        defined = set(FLAG_KINDS["neg"][0])
        need = self.need(defined)
        d, back = self.dst_begin(o, w)
        if "AF" in need:
            self.e(f"move.b {d},-(a7)")
        self.e(f"neg.{SZ[w]} {d}")
        self.ccr = set(CC4)
        self.x_cf = self.x_asserted = True
        self.store_ccr(need & CC4, defined)
        if "PF" in need:
            self.pf(d)
        if "AF" in need:
            self.e("move.b (a7)+,d6")
            self.e(f"eor.b {d},d6")
            self.e("move.b d6,G_AF(a6)")
        back()

    def op_not(self) -> None:
        i = self.i
        o = i.operands[0]
        w = i.width
        if isinstance(o, Mem):
            self.e(f"not.{SZ[w]} {self.ea(o)}")      # bytewise: no swap
            return
        d, back = self.dst_begin(o, w)
        self.e(f"not.{SZ[w]} {d}")
        back()

    # -- shifts and rotates -----------------------------------------------------------------
    def count(self, o, skip: str) -> str:
        """The masked count as a 68k count operand; a CL count of 0 branches to skip."""
        if isinstance(o, Imm):
            n = o.value & 0x1F
            if n <= 8:
                return f"#{n}"
            self.e(f"moveq #{n},d6")
            return "d6"
        if isinstance(o, Mem):                     # a live count (self-modified)
            self.read(o, 8, "d6")
            self.e("andi.l #$1f,d6")
            self.e(f"beq {skip}")
            return "d6"
        self.e("moveq #$1f,d6")
        self.e("and.b d1,d6")
        self.e(f"beq {skip}")
        return "d6"

    def op_shl(self) -> None:
        self.shift("asl", "shl")

    def op_shr(self) -> None:
        self.shift("lsr", "shr")

    def op_sar(self) -> None:
        self.shift("asr", "sar")

    def op_rol(self) -> None:
        self.shift("rol", "rol")

    def op_ror(self) -> None:
        self.shift("ror", "ror")

    def op_rcl(self) -> None:
        self.shift("roxl", "rcl")

    def op_rcr(self) -> None:
        self.shift("roxr", "rcr")

    # The flags the 68k shift leaves in the CCR with x86 meaning (OF: count 1, where it is
    # defined): asl's V is the sign change of one step, asr's and x86 SAR's are 0.
    SHIFT_CCR = {"shl": CC4, "sar": CC4, "shr": frozenset({"CF", "ZF", "SF"}),
                 "rol": frozenset({"CF"}), "ror": frozenset({"CF"}), "rcl": frozenset({"CF"}),
                 "rcr": frozenset({"CF"})}

    def shift(self, m68: str, kind: str) -> None:
        i = self.i
        o, cnt = i.operands
        w = i.width
        if isinstance(cnt, Imm) and not cnt.value & 0x1F:
            return
        defined = ref_written(kind)
        need = self.need(defined)
        imm = cnt.value & 0x1F if isinstance(cnt, Imm) else None
        if kind in ("rcl", "rcr") and (imm is None or not imm % (w + 1)):
            # the reference changes no flag at a count of a multiple of w + 1 (RCLB)
            raise LowerError(f"{kind} by CL or by a multiple of {w + 1} is not in the map")
        skip = self.local()
        d, back = self.dst_begin(o, w)
        c = self.count(cnt, skip)
        if kind in ("rcl", "rcr"):
            self.x_from_cf()
        if "AF" in need:
            self.e("move.b #$10,G_AF(a6)")        # the reference's AF: the count, non-zero
        keep_a = kind in ("shl", "shr") and "OF" in need
        if keep_a:
            self.e(f"move.l {d},-(a7)")           # the operand before, for OF
        self.e(f"{m68}.{SZ[w]} {c},{d}")
        if kind not in ("rol", "ror"):
            # a CL count of 0 skips the shift: X is CF there only if it was before
            self.x_cf = self.x_asserted = isinstance(cnt, Imm) or self.x_before
        valid = self.SHIFT_CCR[kind] - ({"OF"} if keep_a else set())
        self.ccr = set(valid)
        if "OF" in need and "OF" not in valid:
            self.e("move.w ccr,-(a7)")
            if keep_a:
                self.of_ref(kind, d, w, imm)        # d6 bit 1 = OF
            else:
                self.of_shift(kind, d, w)           # d6 bit 1 = OF
            self.e("andi.b #$fd,1(a7)")
            self.e("or.b d6,1(a7)")
            self.e("move.w (a7)+,d6")
            if keep_a:
                self.e("lea 4(a7),a7")
            self.store_image(need & CC4, defined)
        else:
            self.store_ccr(need & CC4, defined)
        if "PF" in need:
            self.pf(d)
        back()
        self.at(skip)
        self.ccr = set()

    def of_shift(self, kind: str, d: str, w: int) -> None:
        """d6 = OF in bit 1 (count 1): shr bit w-2 of r (the operand's sign before);
        rol MSB(r) ^ LSB(r); ror and rcr MSB(r) ^ bit w-2 of r; rcl MSB(r) ^ CF, the C bit
        of the image at 1(a7)."""
        s = SZ[w]
        if kind == "shr":
            self.e(f"btst #{w - 2},{d}")
            self.e("sne d6")
        else:
            if kind == "rcl":
                self.e("move.w (a7),d6")
                self.e(f"ror.{s} #1,d6")           # C to bit w-1
            else:
                self.e(f"move.{s} {d},d6")
                self.e(f"ror.{s} #1,d6" if kind == "rol" else f"add.{s} d6,d6")
            self.e(f"eor.{s} {d},d6")
            self.e(f"btst #{w - 1},d6")
            self.e("sne d6")
        self.e("andi.b #2,d6")

    def of_ref(self, kind: str, d: str, w: int, imm) -> None:
        """d6 bit 1 = the reference's OF of shl or shr at any count (flags.cpp get_OF),
        with the CCR image at (a7) and the operand before at 2(a7): shl MSB(a ^ r); shr
        a > the sign bit at a count of 1, else 0 (the 386 has MSB(a) at count 1)."""
        s = SZ[w]
        if kind == "shl":
            self.e(f"move.{s} {6 - w // 8}(a7),d6")
            self.e(f"eor.{s} {d},d6")
            self.e("smi d6")
            self.e("andi.b #2,d6")
            return
        zero = self.local()
        if imm is None:
            self.e("cmpi.b #1,d6")               # the masked CL count
            self.e(f"bne.s {zero}")
        elif imm != 1:
            self.e("moveq #0,d6")
            return
        self.e(f"move.{s} {6 - w // 8}(a7),d6")
        self.e(f"cmpi.{s} #{hx(1 << (w - 1))},d6")
        self.e("shi d6")                         # unsigned a > the sign bit
        self.e("andi.b #2,d6")
        done = self.local()
        self.e(f"bra.s {done}")
        self.at(zero)
        self.e("moveq #0,d6")
        self.at(done)

    def store_image(self, flags: set, defined: set) -> None:
        """Store `flags` (of CF OF ZF SF) from a CCR image in d6."""
        if not flags:
            return
        if all(f not in self.c.live or f in defined for f in CC4 - flags):
            self.e("move.b d6,G_FL+1(a6)")
            return
        m = sum(CCR_BIT[f] for f in flags)
        self.e(f"andi.b #{hx(m)},d6")
        self.e(f"andi.b #{hx(~m & 0xFF)},G_FL+1(a6)")
        self.e("or.b d6,G_FL+1(a6)")
        self.stats["flag merge"] += 1

    def lsl_n(self, n: int, d: str) -> None:
        """d <<= n (1-31) in immediate steps; the last step's C is the last bit out."""
        if n > 16:
            self.e(f"swap {d}")
            self.e(f"clr.w {d}")
            n -= 16
        while n:
            k = min(n, 8)
            self.e(f"lsl.l #{k},{d}")
            n -= k

    def op_shld(self) -> None:
        i = self.i
        o, src, cnt = i.operands
        if not isinstance(cnt, Imm):
            raise LowerError("shld by CL is not in the map")
        n = cnt.value & 0x1F
        if not n:
            return
        defined = ref_written("shld")
        need = self.need(defined)
        if "AF" in need:
            self.e("clr.b G_AF(a6)")              # the reference's AF after shld
        d, back = self.dst_begin(o, 32)
        k, r, _ = self.reg(src.name)
        keep_a = "OF" in need and n != 1
        if keep_a:
            self.e(f"move.l {d},-(a7)")           # the operand before, for OF
        if k != "d":
            self.e(f"move.l {r},d6")
            r = "d6"
        self.e(f"bfextu {r}{{0:{n}}},d6")         # src >> (32 - n)
        self.lsl_n(n, d)                          # C = CF
        if need & CC4:
            self.e("move.w ccr,-(a7)")
        self.e(f"or.l d6,{d}")                    # N, Z of the result
        if need & CC4:
            self.e("move.w ccr,d6")
            self.e("andi.b #$0c,d6")
            self.e("andi.w #1,(a7)")
            self.e("or.w d6,(a7)")
            if keep_a:                            # any count: OF = MSB(a ^ r)
                self.e("move.l 2(a7),d6")
                self.e(f"eor.l {d},d6")
                self.e("smi d6")
                self.e("andi.b #2,d6")
                self.e("or.b d6,1(a7)")
            elif "OF" in need:                    # count 1: OF = MSB(r) ^ CF = N ^ C
                self.e("btst #3,1(a7)")
                self.e("sne d6")
                self.e("btst #0,1(a7)")
                ok = self.local()
                self.e(f"beq.s {ok}")
                self.e("not.b d6")
                self.at(ok)
                self.e("andi.b #2,d6")
                self.e("or.b d6,1(a7)")
            self.e("move.w (a7)+,d6")
            if keep_a:
                self.e("lea 4(a7),a7")
            self.store_image(need & CC4, defined)
        if "PF" in need:
            self.pf(d)
        back()

    # -- multiply and divide --------------------------------------------------------------------
    def op_mul(self) -> None:
        self.mul(False)

    def op_imul(self) -> None:
        if len(self.i.operands) == 3:
            self.imul3()
        else:
            self.mul(True)

    def mul(self, sign: bool) -> None:
        i = self.i
        o = i.operands[0]
        w = i.width
        need = self.need(ref_written("imul1" if sign else "mul"))
        u = "s" if sign else "u"
        if w == 32:
            s = self.alu_src(o, 32, "d7", True)
            self.e(f"mul{u}.l {s},d2:d0")
            if need:
                if sign:
                    self.e("move.l d0,d7")
                    self.e("smi d6")
                    self.e("extb.l d6")
                    self.e("cmp.l d2,d6")
                else:
                    self.e("tst.l d2")
                self.cf_of_from_ne()
                self.mul_ref(need, sign, "l", "d0", ["move.l d0,d6", "eor.l d2,d6", "move.l d6,d7",
                                                      "swap d7", "eor.w d7,d6"])
            return
        if w == 16:
            self.read(o, 16, "d7")
            self.e(f"mul{u}.w d0,d7")
            self.e("move.w d7,d0")
            self.e("move.l d7,d6")
            self.e("swap d6")
            self.e("move.w d6,d2")
            if need:
                if sign:
                    self.e("move.w d7,d6")
                    self.e("ext.l d6")
                    self.e("cmp.l d7,d6")
                else:
                    self.e("tst.w d6")
                self.cf_of_from_ne()
                self.mul_ref(need, sign, "w", "d0", ["move.l d7,d6", "swap d6", "eor.w d7,d6"])
            return
        self.read(o, 8, "d7")
        if sign:
            self.e("ext.w d7")
            self.e("move.b d0,d6")
            self.e("ext.w d6")
            self.e("muls.w d6,d7")
        else:
            self.e("andi.w #$ff,d7")
            self.e("moveq #0,d6")
            self.e("move.b d0,d6")
            self.e("mulu.w d6,d7")
        self.e("move.w d7,d0")
        if need:
            if sign:
                self.e("move.b d7,d6")
                self.e("ext.w d6")
                self.e("cmp.w d7,d6")
            else:
                self.e("move.w d7,d6")
                self.e("lsr.w #8,d6")
            self.cf_of_from_ne()
            self.mul_ref(need, sign, "b", "d0", ["move.w d7,d6", "lsr.w #8,d6", "eor.b d7,d6"])

    def mul_ref(self, need: set, sign: bool, s: str, low: str, fold: list[str]) -> None:
        """The reference's flags past CF and OF (instructions.h MULB..IMULD): mul ZF of
        the low half and PF over the whole product (`fold` leaves a byte of its parity
        in d6); the one-operand imul ZF and SF of the low half. d6 and d7 are free."""
        if sign and need & {"ZF", "SF"}:
            self.e(f"tst.{s} {low}")
            self.e("move.w ccr,d6")
            self.e("andi.b #$0c,d6")
            self.e("andi.b #$f3,G_FL+1(a6)")
            self.e("or.b d6,G_FL+1(a6)")
        if not sign and "PF" in need:
            for x in fold:
                self.e(x)
            if s != "b":
                self.e("move.w d6,d7")
                self.e("lsr.w #8,d7")
                self.e("eor.b d7,d6")
            self.pf("d6")
        if not sign and "ZF" in need:
            self.e(f"tst.{s} {low}")
            self.e("seq d6")
            self.e("andi.b #4,d6")
            self.e("andi.b #$fb,G_FL+1(a6)")
            self.e("or.b d6,G_FL+1(a6)")

    def cf_of_from_ne(self) -> None:
        """CF = OF = the CCR's Z clear (the product does not fit)."""
        self.e("sne d6")
        self.e("andi.b #3,d6")
        self.e("andi.b #$fc,G_FL+1(a6)")
        self.e("or.b d6,G_FL+1(a6)")

    def imul3(self) -> None:
        i = self.i
        dst, src, imm = i.operands
        w = i.width
        need = self.need(FLAG_KINDS["imul"][0])
        self.read(src, w, "d7")
        v = imm.value & MASK[w]
        if w == 32:
            self.e(f"muls.l #{hx(v)},d7")
            if need:
                self.e("svs d6")
                self.e("andi.b #3,d6")
                self.e("andi.b #$fc,G_FL+1(a6)")
                self.e("or.b d6,G_FL+1(a6)")
            self.put_reg(dst.name, "d7")
            return
        self.e(f"muls.w #{hx(v)},d7")
        if need:
            self.e("move.w d7,d6")
            self.e("ext.l d6")
            self.e("cmp.l d7,d6")
            self.cf_of_from_ne()
        self.put_reg(dst.name, "d7")

    def op_div(self) -> None:
        self.div(False)

    def op_idiv(self) -> None:
        self.div(True)

    def div(self, sign: bool) -> None:
        i = self.i
        o = i.operands[0]
        w = i.width
        u = "s" if sign else "u"
        fault = self.cold_exit(self.x.fault(self, 0))
        if w == 32:
            s = self.alu_src(o, 32, "d7", False)
            if s.startswith("a"):
                self.e(f"move.l {s},d7")
                s = "d7"
            self.e(f"tst.l {s}")
            self.e(f"beq {fault}")
            self.e(f"div{u}.l {s},d2:d0")
            self.e(f"bvs {fault}")
            self.div_ref("l", "d2", ["move.l d2,d6", "eor.l d0,d6", "move.l d6,d7", "swap d7",
                                     "eor.w d7,d6", "move.w d6,d7", "lsr.w #8,d7", "eor.b d7,d6"])
            return
        if w == 16:
            self.read(o, 16, "d6")
            self.e("tst.w d6")
            self.e(f"beq {fault}")
            self.e("move.w d2,d7")
            self.e("swap d7")
            self.e("move.w d0,d7")
            self.e(f"div{u}.w d6,d7")
            self.e(f"bvs {fault}")
            self.e("move.w d7,d0")
            self.e("swap d7")
            self.e("move.w d7,d2")
            self.div_ref("w", "d2", ["move.w d2,d6", "eor.w d0,d6", "move.w d6,d7", "lsr.w #8,d7",
                                     "eor.b d7,d6"])
            return
        self.read(o, 8, "d6")
        self.e("tst.b d6")
        self.e(f"beq {fault}")
        if sign:
            self.e("ext.w d6")
            self.e("move.w d0,d7")
            self.e("ext.l d7")
            self.e("divs.w d6,d7")
            self.e(f"bvs {fault}")
            self.e("move.b d7,d6")
            self.e("ext.w d6")
            self.e("cmp.w d7,d6")
            self.e(f"bne {fault}")
        else:
            self.e("andi.w #$ff,d6")
            self.e("moveq #0,d7")
            self.e("move.w d0,d7")
            self.e("divu.w d6,d7")
            self.e("cmp.w #$ff,d7")
            self.e(f"bhi {fault}")
        self.e("move.b d7,d0")
        self.e("swap d7")
        self.e("bfins d7,d0{16:8}")
        self.div_ref("b", "d7", ["move.b d7,d6", "eor.b d0,d6"])

    def div_ref(self, s: str, rem: str, fold: list[str]) -> None:
        """The reference's flags after div and idiv (instructions.h DIVB..IDIVD): CF =
        the remainder's low two bits are 01 or 10, ZF = remainder 0 and the quotient
        odd, PF the even parity of remainder and quotient together (`fold` leaves a byte
        of it in d6), AF = SF = OF = 0. The quotient is in d0, the remainder in `rem`."""
        need = self.need(ref_written("div"))
        if not need:
            return
        if "PF" in need:
            for x in fold:
                self.e(x)
            self.pf("d6")
        if "AF" in need:
            self.e("clr.b G_AF(a6)")
        if need & CC4:
            nz, done = self.local(), self.local()
            self.e("moveq #0,d6")
            self.e(f"move.{s} {rem},d7")
            self.e(f"bne.s {nz}")
            self.e("btst #0,d0")
            self.e(f"beq.s {done}")
            self.e("moveq #4,d6")                 # Z
            self.e(f"bra.s {done}")
            self.at(nz)
            self.e("addq.b #1,d7")                # (rem + 1) & 2: rem & 3 is 1 or 2
            self.e("lsr.b #1,d7")
            self.e("andi.b #1,d7")
            self.e("move.b d7,d6")                # C
            self.at(done)
            self.e("move.b d6,G_FL+1(a6)")

    # -- strings -----------------------------------------------------------------------------
    def op_movs(self) -> None:
        self.string()

    def op_stos(self) -> None:
        self.string()

    def op_lods(self) -> None:
        self.string()

    def op_scas(self) -> None:
        self.string()

    def op_cmps(self) -> None:
        self.string()

    def op_outs(self) -> None:
        self.string()

    def vga_string(self) -> None:
        """A string op at a VGA site: rt_vga_string runs it whole (each byte in the VGA
        window through the VGA model, the rest as memory), d6 = op 0 movs 1 stos | width
        in bytes << 4 | rep << 8 | 32-bit addresses << 9 | the source segment << 12."""
        i = self.i
        if i.op not in ("movs", "stos") or getattr(i, "rep", None) not in (None, "rep"):
            raise LowerError(f"{i.op} with {getattr(i, 'rep', None)} at a VGA site")
        if i.op == "stos" and not getattr(i, "rep", None):
            self.vga_stos_one()
            return
        src = SREGS.index(i.seg or "ds")
        d = (i.op == "stos") | (i.width // 8) << 4 | (i.rep == "rep") << 8 | (i.asize == 32) << 9 | src << 12
        self.e(f"move.l #{hx(d)},d6")
        self.e("jsr rt_vga_string")
        self.stats["vga string"] += 1

    def vga_stos_one(self) -> None:
        """A single stos at a VGA site (16p): AL, AX or EAX stored at ES:EDI (DI) through
        rt_vga_st<w>, then EDI stepped by DF. rt_vga_string_c's one element writes the
        same bytes in the same ascending order (mem_wr, as rt_vga_st_c), so only the call's
        cost differs: the console's chunky-to-planar blit (root, 18440h) is a stosw per
        word."""
        i = self.i
        w, aw = i.width, i.asize
        k = w // 8
        self.get_reg({8: "al", 16: "ax", 32: "eax"}[w], "d7")
        if aw == 32:
            ea = "(a1,a5.l)"
        else:
            self.idx16("a5", "d6")
            ea = "(a1,d6.l)"
        self.store(ea, w, "d7")
        if self.c.df0:                  # forward only (prog386: the DF-0 contract)
            self.step_idx("a5", k, aw)
        else:
            back_, end = self.local(), self.local()
            self.e("tst.b G_DF(a6)")
            self.e(f"bne {back_}")
            self.step_idx("a5", k, aw)
            self.e(f"bra {end}")
            self.at(back_)
            self.step_idx("a5", -k, aw)
            self.at(end)
        self.stats["vga stos one"] += 1

    def string(self) -> None:
        i = self.i
        if self.c.vga:
            self.vga_string()
            return
        op, w, aw = i.op, i.width, i.asize
        k = w // 8
        src = i.seg or "ds"
        cx = "l" if aw == 32 else "w"
        top, end = self.local(), self.local()
        flags = op in ("cmps", "scas")
        need = self.need(FLAG_KINDS["sub"][0]) if flags else set()
        # DF chooses one of two loops (forward, backward)
        fwd, back_ = self.local(), self.local()
        if op == "stos":
            self.get_reg({8: "al", 16: "ax", 32: "eax"}[w], "d7")
            if w > 8:
                self.swap("d7", w)

        def element(step: int) -> None:
            if op == "movs":
                if aw == 32:
                    if src in SEGA:
                        self.e(f"move.{SZ[w]} ({SEGA[src]},a4.l),(a1,a5.l)")
                    else:
                        self.e(f"movea.l {HOST[src]}(a6),a0")
                        self.e(f"move.{SZ[w]} (a0,a4.l),(a1,a5.l)")
                else:
                    self.idx16("a4", "d6")
                    self.e(f"movea.l {HOST[src]}(a6),a0" if src not in SEGA else
                           f"lea (0,{SEGA[src]},d6.l),a0")
                    if src not in SEGA:
                        self.e("adda.l d6,a0")
                    self.idx16("a5", "d6")
                    self.e(f"move.{SZ[w]} (a0),(a1,d6.l)")
                self.step_idx("a4", step, aw)
                self.step_idx("a5", step, aw)
            elif op == "stos":
                if aw == 32:
                    self.e(f"move.{SZ[w]} d7,(a1,a5.l)")
                else:
                    self.idx16("a5", "d6")
                    self.e(f"move.{SZ[w]} d7,(a1,d6.l)")
                self.step_idx("a5", step, aw)
            elif op in ("lods", "outs"):
                self.src_ea_load(src, aw, w)
                if op == "lods":
                    self.put_reg({8: "al", 16: "ax", 32: "eax"}[w], "d7")
                else:
                    self.e("move.w d2,d6")
                    self.e(f"jsr rt_out{w}")
                self.step_idx("a4", step, aw)
            else:   # cmps, scas: flags of a - b
                if op == "cmps":
                    self.src_ea_load(src, aw, w)          # d7 = [esi]
                else:
                    self.get_reg({8: "al", 16: "ax", 32: "eax"}[w], "d7")
                if aw == 32:
                    self.e(f"move.{SZ[w]} (a1,a5.l),d6")
                else:
                    self.e("move.l d7,-(a7)")
                    self.idx16("a5", "d7")
                    self.e(f"move.{SZ[w]} (a1,d7.l),d6")
                    self.e("move.l (a7)+,d7")
                self.swap("d6", w)
                if "AF" in need or "PF" in need:
                    self.e(f"move.b d7,-(a7)")
                self.e(f"cmp.{SZ[w]} d6,d7")
                self.e("move.w ccr,G_FL(a6)")
                if "AF" in need or "PF" in need:
                    self.e(f"sub.b d6,d7")             # d7.b = r
                    if "PF" in need:
                        self.pf("d7")
                    self.e("eor.b d6,d7")
                    self.e("move.b (a7)+,d6")
                    self.e("eor.b d6,d7")
                    self.e("move.b d7,G_AF(a6)")
                self.step_idx("a4", step, aw) if op == "cmps" else None
                self.step_idx("a5", step, aw)

        def loop(step: int, lab_top: str, last: bool) -> None:
            if i.rep:
                self.at(lab_top)
                self.e(f"tst.{cx} d1")
                self.e(f"beq {end}")
            element(step)
            if i.rep:
                self.e(f"subq.{cx} #1,d1")
                if flags:
                    self.e("btst #2,G_FL+1(a6)")
                    self.e(f"{'beq' if i.rep == 'repe' else 'bne'} {end}")
                self.e(f"bra {lab_top}")
            elif not last:              # past the other loop; the last one falls through (16k)
                self.e(f"bra {end}")

        if self.c.df0:                  # forward only (prog386: the DF-0 contract)
            loop(k, fwd, True)
        else:
            self.e("tst.b G_DF(a6)")
            self.e(f"bne {back_}")
            loop(k, fwd, False)
            self.at(back_)
            loop(-k, self.local(), True)
        self.at(end)
        self.ccr = set()
        self.stats[f"string {op}{' rep' if i.rep else ''}"] += 1

    def src_base(self, src: str) -> str:
        if src in SEGA:
            return SEGA[src]
        self.e(f"movea.l {HOST[src]}(a6),a0")
        return "a0"

    def src_ea_load(self, src: str, aw: int, w: int) -> None:
        """d7 = the element at src:ESI (or SI)."""
        if aw == 32:
            b = self.src_base(src)
            self.load(f"({b},a4.l)", w, "d7")
        else:
            self.idx16("a4", "d6")
            b = self.src_base(src)
            self.load(f"({b},d6.l)", w, "d7")

    def idx16(self, areg: str, dst: str) -> None:
        self.e(f"moveq #0,{dst}")
        self.e(f"move.w {areg},{dst}")

    def step_idx(self, areg: str, step: int, aw: int) -> None:
        if aw == 32:
            self.e(f"addq.l #{step},{areg}" if step > 0 else f"subq.l #{-step},{areg}")
        else:
            self.e("move.l d6,-(a7)")
            self.e(f"move.l {areg},d6")
            self.e(f"addq.w #{step},d6" if step > 0 else f"subq.w #{-step},d6")
            self.e(f"movea.l d6,{areg}")
            self.e("move.l (a7)+,d6")

    # -- control transfer -----------------------------------------------------------------------
    def op_jcc(self) -> None:
        i = self.i
        t = i.operands[0].target
        go = self.x.branch(self, t) or self.cold_exit(self.x.jump(self, t))
        self.branch_cc(i.cc, go)

    def op_setcc(self) -> None:
        i = self.i
        o = i.operands[0]
        self.cond_to(i.cc, "d7")
        self.write(o, 8, "d7")

    def op_jmp(self) -> None:
        i = self.i
        o = i.operands[0]
        if isinstance(o, Rel):
            self.emit_exit(self.x.jump(self, o.target))
            return
        self.read(o, i.osize, "d7")
        if i.osize == 16:
            self.e("andi.l #$ffff,d7")
        self.emit_exit(self.x.jump_reg(self, "jump"))

    def op_call(self) -> None:
        i = self.i
        o = i.operands[0]
        w = i.osize
        ret = i.next_ip & MASK[w]
        if isinstance(o, Rel):
            self.sp_add(-w // 8)
            self.e(f"move.{SZ[w]} #{hx(bswap(ret, w))},{self.sp_ea()}")
            self.emit_exit(self.x.call(self, o.target))
            return
        self.read(o, w, "d7")
        if w == 16:
            self.e("andi.l #$ffff,d7")
        self.e("move.l d7,-(a7)")
        self.sp_add(-w // 8)
        self.e(f"move.{SZ[w]} #{hx(bswap(ret, w))},{self.sp_ea()}")
        self.e("move.l (a7)+,d7")
        self.emit_exit(self.x.jump_reg(self, "call"))

    def op_ret(self) -> None:
        i = self.i
        w = i.osize
        self.pop_d7(w)
        if i.operands:
            self.sp_add(i.operands[0].value & 0xFFFF)
        if w == 16:
            self.e("andi.l #$ffff,d7")
        self.emit_exit(self.x.jump_reg(self, "ret"))

    def op_loop(self) -> None:
        self.loop_op(None)

    def op_loope(self) -> None:
        self.loop_op("e")

    def op_loopne(self) -> None:
        self.loop_op("ne")

    def loop_op(self, z) -> None:
        i = self.i
        cx = "l" if i.asize == 32 else "w"
        t = i.operands[0].target
        go = self.x.branch(self, t) or self.cold_exit(self.x.jump(self, t))
        if z is None:
            self.e(f"subq.{cx} #1,d1")
            self.e(f"bne {go}")
            return
        no = self.local()
        self.e(f"subq.{cx} #1,d1")
        self.e(f"beq {no}")
        self.e("btst #2,G_FL+1(a6)")
        self.e(f"{'bne' if z == 'e' else 'beq'} {go}")
        self.at(no)

    def far_cs(self, sel: str, ip: str) -> None:
        """CS from sel's low word (descriptor checks), then leave for ip (both data
        registers; ip is moved to d7)."""
        self.e(f"move.l {ip},-(a7)")
        self.sload("cs", sel)
        self.e("move.l (a7)+,d7")
        self.emit_exit(self.x.jump_reg(self, "far"))

    def far_ptr(self, m: Mem, ow: int) -> None:
        """d7 = offset, d6 = selector of a far pointer (the selector at the linear address
        past the offset)."""
        ea = self.ea(m)
        if ea != "(a0)":
            self.e(f"lea {ea},a0")
        if ow == 16:
            self.e("moveq #0,d7")
        self.load("(a0)", ow, "d7")
        self.e("moveq #0,d6")
        self.load(f"({ow // 8},a0)", 16, "d6")

    def op_jmpf(self) -> None:
        i = self.i
        o = i.operands[0]
        if isinstance(o, Far):
            self.e(f"move.l #{hx(o.seg)},d6")
            self.e(f"move.l #{hx(o.off)},d7")
        else:
            self.far_ptr(o, i.osize)
        self.far_cs("d6", "d7")

    def op_callf(self) -> None:
        i = self.i
        o = i.operands[0]
        w = i.osize
        if isinstance(o, Far):
            self.e(f"move.l #{hx(o.seg)},d6")
            self.e(f"move.l #{hx(o.off)},d7")
        else:
            self.far_ptr(o, w)
        self.e("movem.l d6-d7,-(a7)")
        self.e("moveq #0,d7")
        self.e("move.w G_CS(a6),d7")
        self.push_d7(w)
        self.e(f"move.l #{hx(i.next_ip & MASK[w])},d7")
        self.push_d7(w)
        self.e("movem.l (a7)+,d6-d7")
        self.far_cs("d6", "d7")

    def op_retf(self) -> None:
        i = self.i
        w = i.osize
        self.pop_d7(w)
        self.e("move.l d7,-(a7)")
        self.pop_d7(w)
        if i.operands:
            self.sp_add(i.operands[0].value & 0xFFFF)
        self.e("move.l d7,d6")
        self.e("move.l (a7)+,d7")
        if w == 16:
            self.e("andi.l #$ffff,d7")
        self.far_cs("d6", "d7")

    def op_iret(self) -> None:
        i = self.i
        w = i.osize
        # NT set in protected mode: a task return (G_FX holds FLAGS bits 12-15 in place)
        ok = self.local()
        nt = self.cold_exit(["btst #0,G_CR0+3(a6)", f"beq {ok}"]
                            + self.trap("iret with NT set: a task return"))
        self.e("btst #6,G_FX(a6)")
        self.e(f"bne {nt}")
        self.at(ok)
        self.pop_d7(w)
        self.e("move.l d7,-(a7)")           # EIP
        self.pop_d7(w)
        self.e("move.l d7,-(a7)")           # CS
        self.pop_d7(w)                      # FLAGS image
        tf = self.cold_exit(["addq.l #8,a7"] + self.trap("TF set by IRET"))
        self.e("btst #8,d7")
        self.e(f"bne {tf}")
        if w == 32:
            # VM loads only in protected mode: a real-mode IRETD keeps VM, VIP and VIF
            # (Intel's real-address-mode IRET; Unicorn agrees, tests/m68k_386.py)
            vm = self.cold_exit(["addq.l #8,a7"] + self.trap("IRETD to virtual-8086 mode"))
            stay = self.local()
            self.e("btst #17,d7")
            self.e(f"beq {stay}")
            self.e("btst #0,G_CR0+3(a6)")
            self.e(f"bne {vm}")
            self.at(stay)
        if self.c.df0:
            df = self.cold_exit(["addq.l #8,a7"] + self.trap("DF set by IRET"))
            self.e("btst #10,d7")
            self.e(f"bne {df}")
        self.e("jsr __set_flags_word")
        self.e("move.l (a7)+,d6")
        self.e("move.l (a7)+,d7")
        if w == 16:
            self.e("andi.l #$ffff,d7")
        self.far_cs("d6", "d7")

    def op_int(self) -> None:
        self.emit_exit(self.x.int(self, self.i.operands[0].value, self.i.next_ip))

    def op_hlt(self) -> None:
        self.emit_exit(self.x.halt(self))

    # -- ports -------------------------------------------------------------------------
    def op_in(self) -> None:
        i = self.i
        dst, port = i.operands
        w = i.width
        if isinstance(port, Imm):
            self.e(f"move.w #{hx(port.value & 0xFF)},d6")
        else:
            self.e("move.w d2,d6")
        self.e(f"jsr rt_in{w}")
        self.put_reg(dst.name, "d7")

    def op_out(self) -> None:
        i = self.i
        port, src = i.operands
        w = i.width
        if isinstance(port, Imm):
            self.e(f"move.w #{hx(port.value & 0xFF)},d6")
        else:
            self.e("move.w d2,d6")
        self.get_reg(src.name, "d7")
        self.e(f"jsr rt_out{w}")

    # -- flags and system ----------------------------------------------------------------
    def op_clc(self) -> None:
        if "CF" in self.c.live:
            self.e("andi.b #$fe,G_FL+1(a6)")

    def op_stc(self) -> None:
        if "CF" in self.c.live:
            self.e("ori.b #1,G_FL+1(a6)")

    def op_cli(self) -> None:
        self.e("clr.b G_IF(a6)")

    def op_sti(self) -> None:
        self.e("move.b #1,G_IF(a6)")
        self.e("move.b #1,G_IRQ(a6)")   # a held request may be due (rt_poll_c)

    def op_cld(self) -> None:
        self.e("clr.b G_DF(a6)")

    def op_std(self) -> None:
        if self.c.df0:
            raise LowerError(f"{self.i.ip:05X}: std in a program under the DF-0 contract")
        self.e("move.b #1,G_DF(a6)")

    def op_clts(self) -> None:
        self.e("andi.b #$f7,G_CR0+3(a6)")

    def op_lgdt(self) -> None:
        self.ldt("GDT")

    def op_lidt(self) -> None:
        self.ldt("IDT")

    def ldt(self, t: str) -> None:
        i = self.i
        ea = self.ea(i.operands[0])
        if ea != "(a0)":
            self.e(f"lea {ea},a0")
        self.load("(a0)", 16, "d7")
        self.e(f"move.w d7,G_{t}L(a6)")
        self.load("(2,a0)", 32, "d7")
        if i.osize == 16:
            self.e("andi.l #$ffffff,d7")
        self.e(f"move.l d7,G_{t}B(a6)")

    def op_sgdt(self) -> None:
        self.sdt("GDT")

    def op_sidt(self) -> None:
        self.sdt("IDT")

    def sdt(self, t: str) -> None:
        i = self.i
        ea = self.ea(i.operands[0])
        if ea != "(a0)":
            self.e(f"lea {ea},a0")
        self.e(f"move.w G_{t}L(a6),d7")
        self.store("(a0)", 16, "d7")
        self.e(f"move.l G_{t}B(a6),d7")
        if i.osize == 16:
            self.e("andi.l #$ffffff,d7")
        self.store("(2,a0)", 32, "d7")

    def op_les(self) -> None:
        self.lptr("es")

    def op_lds(self) -> None:
        self.lptr("ds")

    def lptr(self, sreg: str) -> None:
        i = self.i
        dst, m = i.operands
        self.far_ptr(m, i.osize)
        self.e("move.l d7,-(a7)")
        self.sload(sreg, "d6")
        self.e("move.l (a7)+,d7")
        self.put_reg(dst.name, "d7")


def lower(insn: Insn, ctx: Ctx) -> Lowering:
    if insn.cpu != 386:
        raise LowerError(f"{insn}: not a 386 decode")
    return Lowering(insn, ctx).lower()


FUSE_READERS = ("jcc", "setcc")


def lower_run(insns, tag: str, stack: int, live_end=ALL, exits=None,
              stats: Counter | None = None, vga=frozenset(), fields=None,
              df0: bool = False) -> tuple[list[str], list[str]]:
    """A straight-line run (each instruction's fall-through is the next): (lines, cold).
    Flags live at the end: live_end; a setter followed by a fusing reader leaves the
    reader's flags in the CCR when its lowering keeps them there."""
    stats = Counter() if stats is None else stats
    lives = [set()] * len(insns)
    live = set(live_end)
    for k in reversed(range(len(insns))):
        lives[k] = set(live)
        live = transfer(insns[k], stack, live)
    lines, cold = [], []
    ccr, x = frozenset(), False
    k = 0
    while k < len(insns):
        i = insns[k]
        lab = f"{tag}_{k}"
        nxt = insns[k + 1] if k + 1 < len(insns) else None
        lw = None
        if nxt is not None and nxt.op in FUSE_READERS:
            r, _, _ = flag_effects(nxt, stack)
            if r and r <= CC4:
                trial = lower(i, Ctx(lab, stack, frozenset(lives[k + 1]), ccr, x, exits, Counter(),
                                     i.ip in vga, (fields or {}).get(i.ip), df0))
                if r <= trial.ccr:
                    lw = trial
                    stats.update(trial.stats)
                    stats["fused setter"] += 1
        if lw is None:
            lw = lower(i, Ctx(lab, stack, frozenset(lives[k]), ccr, x, exits, stats, i.ip in vga,
                              (fields or {}).get(i.ip), df0))
        lines.append(f"{lab}:")
        lines += lw.out
        cold += lw.cold
        ccr, x = frozenset(lw.ccr), lw.x_cf
        k += 1
    return lines, cold
