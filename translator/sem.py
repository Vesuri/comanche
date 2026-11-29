# Copied from X-Wing translator/sem.py at 7d52e3c and adapted (docs/upstream.md).
"""Lift a decoded instruction to IR (translator/ir.py).

`lift(i)` of X-Wing's real-mode decode is X-Wing's lifting, unchanged (below). A 386
instruction (decode with `bits`, P3) lifts through _lift386 with `lift(i, stack)`: 32-bit
registers, operand and address sizes, SIB, segment registers with cached bases
(`base`, `sload`), linear memory (`loadl`, `storel`), the stack segment's size, CR0 and
the descriptor-table registers. Where the 386, DOSBox-X's normal core (the reference,
cputype 386) and Unicorn differ, the IR follows the reference: CR0's ET bit reads as 1,
a far pointer's or table image's later words are read at the linear address past the
first (no 64 KiB offset wrap), the AC and ID flags do not exist, and the status flags the
386 leaves undefined take the reference's values (translator/ir.py REF_KEPT). Paging, a return to
virtual-8086 mode and TF are traps (loud stops).

Copied from Secret Weapons of the Luftwaffe's translator/sem.py (commit pinned in
manifest/references.tsv) and extended with the 80186 forms of translator/decode.py:
`push imm`, `imul r16,r/m16,imm` (CF=OF = product not representable in 16 bits),
shifts and rotates by an immediate count (masked to 5 bits; count 0 changes nothing),
`enter size,level` (level masked to 5 bits) and `leave`.

Real-mode semantics as executed by a 386 in real mode (the reference
DOSBox-X cputype): shift and rotate counts masked to 5 bits, `push sp`
pushes the value before the decrement, `pop sp` loads the popped value,
IDIV accepts the most negative quotient, divide errors fault before any
register changes with IP at the instruction. Effective offsets wrap at 64
KiB; a word access is two consecutive linear bytes (no wrap inside the word).
"""

from __future__ import annotations

from .decode import Far, Imm, Insn, Mem, Reg, Rel
from .ir import Op, T

STRING = ("movs", "cmps", "stos", "lods", "scas")


class LiftError(Exception):
    pass


class _B:
    def __init__(self, insn: Insn):
        self.i = insn
        self.ops: list[Op] = []
        self.n = 0
        self.nl = 0

    # -- emission ---------------------------------------------------------
    def v(self, op, w, *args) -> T:
        self.n += 1
        t = T(self.n, w)
        self.ops.append(Op(op, t, args))
        return t

    def e(self, op, *args) -> None:
        self.ops.append(Op(op, None, args))

    def label(self) -> str:
        self.nl += 1
        return f"L{self.nl}"

    def at(self, label: str) -> None:
        self.e("label", label)

    # -- operands ---------------------------------------------------------
    def get(self, r: str) -> T:
        return self.v("get", Reg(r).width, r)

    def ea(self, m: Mem, seg: bool = True) -> tuple[T | None, T | int]:
        seg = self.get(m.seg) if seg else None
        parts = [self.get(r) for r in (m.base, m.index) if r]
        if not parts:
            return seg, m.disp
        off = parts[0]
        if len(parts) == 2:
            off = self.v("add", 16, off, parts[1])
        if m.disp:
            off = self.v("add", 16, off, m.disp)
        return seg, off

    def read(self, o, w: int | None = None):
        if isinstance(o, Reg):
            return self.get(o.name)
        if isinstance(o, Imm):
            return o.value
        if isinstance(o, Mem):
            seg, off = self.ea(o)
            return self.v("load", w or o.width, seg, off)
        raise LiftError(f"read {o!r}")

    def write(self, o, val) -> None:
        if isinstance(o, Reg):
            self.e("put", o.name, val)
        elif isinstance(o, Mem):
            seg, off = self.ea(o)
            self.e("store", seg, off, val, o.width)
        else:
            raise LiftError(f"write {o!r}")

    def far_ptr(self, m: Mem) -> tuple[T, T]:
        seg, off = self.ea(m)
        lo = self.v("load", 16, seg, off)
        hi = self.v("load", 16, seg, self.v("add", 16, off, 2))
        return hi, lo

    def push(self, val) -> None:
        sp = self.v("sub", 16, self.get("sp"), 2)
        self.e("put", "sp", sp)
        self.e("store", self.get("ss"), sp, val, 16)

    def pop(self) -> T:
        sp = self.get("sp")
        val = self.v("load", 16, self.get("ss"), sp)
        self.e("put", "sp", self.v("add", 16, sp, 2))
        return val

    def flags_word(self) -> T:
        word = self.get("flagsx")  # bits 12-15 as the CPU keeps them
        word = self.v("or", 16, word, 2)
        for f, bit in (("CF", 0), ("PF", 2), ("AF", 4), ("ZF", 6), ("SF", 7), ("TF", 8),
                       ("IF", 9), ("DF", 10), ("OF", 11)):
            b = self.v("zext", 16, self.v("flag", 1, f))
            word = self.v("or", 16, word, self.v("shl", 16, b, bit) if bit else b)
        return word

    def trap_tf(self, word) -> None:
        """TF set in a popped FLAGS image stops (the game never sets TF)."""
        go, end = self.label(), self.label()
        self.e("br", self.v("trunc", 1, self.v("shr", 16, word, 8)), go)
        self.e("goto", end)
        self.at(go)
        self.e("trap")
        self.at(end)

    def set_flags_word(self, word, names) -> None:
        for f, bit in (("CF", 0), ("PF", 2), ("AF", 4), ("ZF", 6), ("SF", 7), ("TF", 8),
                       ("IF", 9), ("DF", 10), ("OF", 11)):
            if f in names:
                self.e("setflag", f, self.v("trunc", 1, self.v("shr", word.w, word, bit)))
        if word.w == 16:
            self.e("put", "flagsx", self.v("and", 16, word, 0x7000))


ALL_FLAGS = ("CF", "PF", "AF", "ZF", "SF", "TF", "IF", "DF", "OF")


def _lift186(i: Insn) -> list[Op]:
    b = _B(i)
    op, w, ops = i.op, i.width, i.operands
    acc = "al" if w == 8 else "ax"

    if op in ("add", "adc", "sub", "sbb", "cmp", "and", "or", "xor", "test"):
        x = b.read(ops[0])
        y = b.read(ops[1])
        if op in ("adc", "sbb"):
            c = b.v("zext", w, b.v("flag", 1, "CF"))
            r = b.v("add" if op == "adc" else "sub", w, b.v("add" if op == "adc" else "sub", w, x, y), c)
            b.e("flags", op, w, x, y, r, c)
        elif op in ("add", "sub", "cmp"):
            r = b.v("sub" if op == "cmp" else op, w, x, y)
            b.e("flags", "add" if op == "add" else "sub", w, x, y, r)
        else:
            r = b.v("and" if op == "test" else op, w, x, y)
            b.e("flags", "logic", w, x, y, r)
        if op not in ("cmp", "test"):
            b.write(ops[0], r)
    elif op in ("inc", "dec"):
        x = b.read(ops[0])
        r = b.v("add" if op == "inc" else "sub", w, x, 1)
        b.e("flags", op, w, x, 1, r)
        b.write(ops[0], r)
    elif op == "neg":
        x = b.read(ops[0])
        r = b.v("neg", w, x)
        b.e("flags", "neg", w, 0, x, r)
        b.write(ops[0], r)
    elif op == "not":
        b.write(ops[0], b.v("not", w, b.read(ops[0])))
    elif op == "imul" and len(ops) == 3:
        x = b.read(ops[1])
        y = ops[2].value
        p = b.v("mul", 32, b.v("sext", 32, x), (y - 0x10000 if y & 0x8000 else y) & 0xFFFFFFFF)
        b.e("put", ops[0].name, b.v("trunc", 16, p))
        b.e("flags", "imul", 16, x, y, p)
    elif op in ("mul", "imul"):
        ext = "zext" if op == "mul" else "sext"
        x = b.get(acc)
        y = b.read(ops[0])
        p = b.v("mul", 2 * w, b.v(ext, 2 * w, x), b.v(ext, 2 * w, y))
        if w == 8:
            b.e("put", "ax", p)
        else:
            b.e("put", "ax", b.v("trunc", 16, p))
            b.e("put", "dx", b.v("trunc", 16, b.v("shr", 32, p, 16)))
        b.e("flags", op, w, x, y, p)
    elif op in ("div", "idiv"):
        signed = op == "idiv"
        ext = "sext" if signed else "zext"
        y = b.read(ops[0])
        if w == 8:
            n = b.get("ax")
        else:
            hi = b.v("shl", 32, b.v("zext", 32, b.get("dx")), 16)
            n = b.v("or", 32, hi, b.v("zext", 32, b.get("ax")))
        d = b.v(ext, 2 * w, y)
        fault, end = b.label(), b.label()
        b.e("br", b.v("eq", 1, y, 0), fault)
        q = b.v("sdiv" if signed else "udiv", 2 * w, n, d)
        if signed:
            fits = b.v("eq", 1, b.v("sext", 2 * w, b.v("trunc", w, q)), q)
            b.e("br", b.v("eq", 1, fits, 0), fault)
        else:
            b.e("br", b.v("ltu", 1, (1 << w) - 1, q), fault)
        r = b.v("srem" if signed else "urem", w, n, d)
        if w == 8:
            b.e("put", "al", b.v("trunc", 8, q))
            b.e("put", "ah", r)
        else:
            b.e("put", "ax", b.v("trunc", 16, q))
            b.e("put", "dx", r)
        b.e("flags", "div", w, n, d, q)
        b.e("goto", end)
        b.at(fault)
        b.e("fault", 0)
        b.at(end)
    elif op in ("rol", "ror", "rcl", "rcr", "shl", "shr", "sar"):
        if isinstance(ops[1], Imm) and not ops[1].value & 0x1F:
            return b.ops  # 186+: the count is masked to 5 bits; 0 changes nothing
        x = b.read(ops[0])
        end = None
        if isinstance(ops[1], Imm):
            n = ops[1].value & 0x1F
        else:
            n = b.v("and", 8, b.get("cl"), 0x1F)
            end = b.label()
            b.e("br", b.v("eq", 1, n, 0), end)
        if op in ("rcl", "rcr"):
            c = b.v("flag", 1, "CF")
            r = b.v(op, w, x, n, c)
            b.e("flags", op, w, x, n, r, c)
        else:
            r = b.v(op, w, x, n)
            b.e("flags", op, w, x, n, r)
        b.write(ops[0], r)
        if end:
            b.at(end)
    elif op in STRING:
        string(b, i)
    elif op == "mov":
        b.write(ops[0], b.read(ops[1]))
    elif op == "lea":
        _, off = b.ea(ops[1], seg=False)
        b.e("put", ops[0].name, off)
    elif op in ("les", "lds"):
        hi, lo = b.far_ptr(ops[1])
        b.e("put", ops[0].name, lo)
        b.e("put", "es" if op == "les" else "ds", hi)
    elif op == "xchg":
        x, y = b.read(ops[0]), b.read(ops[1])
        b.write(ops[0], y)
        b.write(ops[1], x)
    elif op == "push":
        b.push(b.read(ops[0]))
    elif op == "pop":
        b.write(ops[0], b.pop())
    elif op == "enter":
        size, level = ops[0].value, ops[1].value & 0x1F
        bp = b.get("bp")
        b.push(bp)
        frame = b.get("sp")
        for _ in range(1, level):
            bp = b.v("sub", 16, bp, 2)
            b.push(b.v("load", 16, b.get("ss"), bp))
        if level:
            b.push(frame)
        b.e("put", "bp", frame)
        b.e("put", "sp", b.v("sub", 16, b.get("sp"), size))
    elif op == "leave":
        b.e("put", "sp", b.get("bp"))
        b.e("put", "bp", b.pop())
    elif op == "cbw":
        b.e("put", "ax", b.v("sext", 16, b.get("al")))
    elif op == "cwd":
        b.e("put", "dx", b.v("sar", 16, b.get("ax"), 15))
    elif op == "lahf":
        ah = b.v("const", 8, 2)
        for f, bit in (("CF", 0), ("PF", 2), ("AF", 4), ("ZF", 6), ("SF", 7)):
            x = b.v("zext", 8, b.v("flag", 1, f))
            ah = b.v("or", 8, ah, b.v("shl", 8, x, bit) if bit else x)
        b.e("put", "ah", ah)
    elif op == "sahf":
        b.set_flags_word(b.get("ah"), ("CF", "PF", "AF", "ZF", "SF"))
    elif op == "pushf":
        b.push(b.flags_word())
    elif op == "popf":
        word = b.pop()
        b.trap_tf(word)
        b.set_flags_word(word, ALL_FLAGS)
    elif op in ("clc", "stc", "cli", "sti", "cld", "std"):
        b.e("setflag", {"c": "CF", "i": "IF", "d": "DF"}[op[2]], 1 if op[0] == "s" else 0)
    elif op == "cmc":
        b.e("setflag", "CF", b.v("xor", 1, b.v("flag", 1, "CF"), 1))
    elif op == "nop":
        pass
    elif op == "xlat":
        seg = b.get(i.seg or "ds")
        off = b.v("add", 16, b.get("bx"), b.v("zext", 16, b.get("al")))
        b.e("put", "al", b.v("load", 8, seg, off))
    elif op == "in":
        port = b.read(ops[1])
        b.e("put", ops[0].name, b.v("in", w, port))
    elif op == "out":
        port = b.read(ops[0])
        b.e("out", port, b.get(ops[1].name))
    elif op in ("daa", "das", "aaa", "aas"):
        b.e("bcd", op)
    elif op in ("aam", "aad"):
        if op == "aam" and ops[0].value == 0:
            b.e("fault", 0)
        else:
            b.e("bcd", op, ops[0].value)
    elif op in ("int", "int3"):
        b.e("int", ops[0].value if op == "int" else 3, i.next_ip)
    elif op == "into":
        go, end = b.label(), b.label()
        b.e("br", b.v("flag", 1, "OF"), go)
        b.e("goto", end)
        b.at(go)
        b.e("int", 4, i.next_ip)
        b.at(end)
    elif op == "iret":
        ip = b.pop()
        cs = b.pop()
        word = b.pop()
        b.trap_tf(word)
        b.set_flags_word(word, ALL_FLAGS)
        b.e("iret", cs, ip)
    elif op in ("ret", "retf"):
        ip = b.pop()
        cs = b.pop() if op == "retf" else None
        if ops:
            b.e("put", "sp", b.v("add", 16, b.get("sp"), ops[0].value))
        if cs is None:
            b.e("ret", ip)
        else:
            b.e("retf", cs, ip)
    elif op in ("jmp", "call"):
        if isinstance(ops[0], Rel):
            target = ops[0].target
        else:
            target = b.read(ops[0])
        if op == "call":
            b.push(i.next_ip)
        b.e("jump" if op == "jmp" else "call", target)
    elif op in ("jmpf", "callf"):
        if isinstance(ops[0], Far):
            seg, off = ops[0].seg, ops[0].off
        else:
            seg, off = b.far_ptr(ops[0])
        if op == "callf":
            b.push(b.get("cs"))
            b.push(i.next_ip)
        b.e("jumpf" if op == "jmpf" else "callf", seg, off)
    elif op in ("jcc", "loop", "loope", "loopne", "jcxz"):
        if op == "jcc":
            c = b.v("cond", 1, i.cc)
        elif op == "jcxz":
            c = b.v("eq", 1, b.get("cx"), 0)
        else:
            cx = b.v("sub", 16, b.get("cx"), 1)
            b.e("put", "cx", cx)
            c = b.v("ne", 1, cx, 0)
            if op != "loop":
                z = b.v("flag", 1, "ZF")
                if op == "loopne":
                    z = b.v("xor", 1, z, 1)
                c = b.v("and", 1, c, z)
        go, end = b.label(), b.label()
        b.e("br", c, go)
        b.e("goto", end)
        b.at(go)
        b.e("jump", ops[0].target)
        b.at(end)
    elif op == "hlt":
        b.e("halt")
    else:
        raise LiftError(f"no semantics for {i}")
    return b.ops


def string(b: _B, i: Insn) -> None:
    """One element per iteration; REP checks CX before each, REPE/REPNE stop on ZF after."""
    w, op = i.width, i.op
    k = w // 8
    src = i.seg or "ds"
    top = end = None
    if i.rep:
        top, end = b.label(), b.label()
        b.at(top)
        b.e("br", b.v("eq", 1, b.get("cx"), 0), end)
    step = b.v("select", 16, b.v("flag", 1, "DF"), (-k) & 0xFFFF, k)
    if op in ("movs", "cmps", "lods"):
        si = b.get("si")
        x = b.v("load", w, b.get(src), si)
        b.e("put", "si", b.v("add", 16, si, step))
    if op in ("movs", "stos", "cmps", "scas"):
        di = b.get("di")
        if op == "movs":
            b.e("store", b.get("es"), di, x, w)
        elif op == "stos":
            b.e("store", b.get("es"), di, b.get("al" if w == 8 else "ax"), w)
        else:
            y = b.v("load", w, b.get("es"), di)
            a = x if op == "cmps" else b.get("al" if w == 8 else "ax")
            b.e("flags", "sub", w, a, y, b.v("sub", w, a, y))
        b.e("put", "di", b.v("add", 16, di, step))
    if op == "lods":
        b.e("put", "al" if w == 8 else "ax", x)
    if i.rep:
        b.e("put", "cx", b.v("sub", 16, b.get("cx"), 1))
        if op in ("cmps", "scas"):
            z = b.v("flag", 1, "ZF")
            # repe stops when ZF = 0, repne when ZF = 1
            b.e("br", b.v("eq", 1, z, 0 if i.rep == "repe" else 1), end)
        b.e("goto", top)
        b.at(end)


# -- the 386 forms (decode(..., bits)) -------------------------------------------------
#
# Registers are named at their width (eax, ax, al, ah); segment registers hold the
# selector and a cached base: `base sreg` reads the base, `sload sreg v` loads the
# register (real mode: base v*16; protected mode: the GDT descriptor, a selector the
# descriptor table does not define as a present segment of the right type is a trap).
# Memory is linear: `loadl base off` and `storel base off v w` at (base + off) mod 2^32,
# the offset already wrapped to the address size. `stack` is the stack segment's size
# (SS's B bit: 32 uses ESP, 16 SP), which belongs to the machine state, not to the
# instruction. cr0, gdtb/gdtl and idtb/idtl are the control and table registers.

E32 = {"ax": "eax", "cx": "ecx", "dx": "edx", "bx": "ebx", "sp": "esp", "bp": "ebp", "si": "esi",
       "di": "edi"}


def _r(name: str, w: int) -> str:
    """The register `name` (16- or 32-bit spelling) at width w (16 or 32)."""
    short = name[1:] if name.startswith("e") and len(name) == 3 else name
    return E32[short] if w == 32 else short


class _B386(_B):
    def __init__(self, insn: Insn, stack: int):
        super().__init__(insn)
        self.stack = stack
        self.sp = "esp" if stack == 32 else "sp"

    def get(self, r: str) -> T:
        return self.v("get", WIDTH.get(r) or Reg(r).width, r)

    def base(self, sreg: str) -> T:
        return self.v("base", 32, sreg)

    def ea(self, m: Mem, seg: bool = True):
        aw = m.asize
        base = self.base(m.seg) if seg else None
        off = None
        if m.base:
            off = self.get(m.base)
        if m.index:
            ix = self.get(m.index)
            if m.scale > 1:
                ix = self.v("shl", aw, ix, {2: 1, 4: 2, 8: 3}[m.scale])
            off = ix if off is None else self.v("add", aw, off, ix)
        if off is None:
            return base, m.disp
        if m.disp:
            off = self.v("add", aw, off, m.disp)
        return base, off

    def read(self, o, w: int | None = None):
        if isinstance(o, Mem):
            base, off = self.ea(o)
            return self.v("loadl", w or o.width, base, off)
        return super().read(o, w)

    def write(self, o, val) -> None:
        if isinstance(o, Mem):
            base, off = self.ea(o)
            self.e("storel", base, off, val, o.width)
        elif isinstance(o, Reg) and o.name in SREGS:
            self.e("sload", o.name, val)
        else:
            super().write(o, val)

    def beyond(self, off, k: int):
        """The offset k bytes past a memory operand's: linear, not wrapped to the address
        size (DOSBox-X's normal core reads the later words of a far pointer or a table
        register image at eaa + k)."""
        if isinstance(off, int):
            return off + k
        return self.v("add", 32, self.v("zext", 32, off) if off.w < 32 else off, k)

    def far_ptr(self, m: Mem, ow: int):
        base, off = self.ea(m)
        lo = self.v("loadl", ow, base, off)
        hi = self.v("loadl", 16, base, self.beyond(off, ow // 8))
        return hi, lo

    def push(self, val, w: int | None = None) -> None:
        w = w or self.i.osize
        sp = self.v("sub", self.stack, self.get(self.sp), w // 8)
        self.e("put", self.sp, sp)
        self.e("storel", self.base("ss"), sp, val, w)

    def pop(self, w: int | None = None) -> T:
        w = w or self.i.osize
        sp = self.get(self.sp)
        val = self.v("loadl", w, self.base("ss"), sp)
        self.e("put", self.sp, self.v("add", self.stack, sp, w // 8))
        return val

    def flags_word(self) -> T:
        word = super().flags_word()
        return self.v("zext", 32, word) if self.i.osize == 32 else word


SREGS = ("es", "cs", "ss", "ds", "fs", "gs")
WIDTH = {"cr0": 32, "gdtb": 32, "idtb": 32, "gdtl": 16, "idtl": 16, "flagsx": 16}


def lift(i: Insn, stack: int | None = None) -> list[Op]:
    """IR of one instruction; a 386 instruction (decode with `bits`) runs on a stack of
    `stack` bits (default: its code size)."""
    if i.cpu == 386:
        return _lift386(i, stack or i.bits)
    return _lift186(i)


def _lift386(i: Insn, stack: int) -> list[Op]:
    b = _B386(i, stack)
    op, w, ops = i.op, i.width, i.operands
    ow, aw = i.osize, i.asize
    acc = {8: "al", 16: "ax", 32: "eax"}.get(w, "ax")

    if op in ("add", "adc", "sub", "sbb", "cmp", "and", "or", "xor", "test", "inc", "dec",
              "neg", "not", "rol", "ror", "rcl", "rcr", "shl", "shr", "sar", "mov", "xchg",
              "lahf", "sahf", "clc", "stc", "cli", "sti", "cld", "std", "cmc", "nop",
              "daa", "das", "aaa", "aas", "aam", "aad", "int", "int3", "into", "hlt"):
        _common(b, i)
    elif op == "imul" and len(ops) == 3:
        x = b.read(ops[1])
        y = ops[2].value
        p = b.v("mul", 2 * w, b.v("sext", 2 * w, x), (y - (1 << w) if y >> (w - 1) else y) & ((1 << 2 * w) - 1))
        b.e("put", ops[0].name, b.v("trunc", w, p))
        b.e("flags", "imul", w, x, y, p)
    elif op in ("mul", "imul"):
        ext = "zext" if op == "mul" else "sext"
        x = b.get(acc)
        y = b.read(ops[0])
        p = b.v("mul", 2 * w, b.v(ext, 2 * w, x), b.v(ext, 2 * w, y))
        if w == 8:
            b.e("put", "ax", p)
        else:
            b.e("put", _r("ax", w), b.v("trunc", w, p))
            b.e("put", _r("dx", w), b.v("trunc", w, b.v("shr", 2 * w, p, w)))
        b.e("flags", "imul1" if op == "imul" else op, w, x, y, p)
    elif op in ("div", "idiv"):
        signed = op == "idiv"
        ext = "sext" if signed else "zext"
        y = b.read(ops[0])
        if w == 8:
            n = b.get("ax")
        else:
            hi = b.v("shl", 2 * w, b.v("zext", 2 * w, b.get(_r("dx", w))), w)
            n = b.v("or", 2 * w, hi, b.v("zext", 2 * w, b.get(_r("ax", w))))
        d = b.v(ext, 2 * w, y)
        fault, end = b.label(), b.label()
        b.e("br", b.v("eq", 1, y, 0), fault)
        q = b.v("sdiv" if signed else "udiv", 2 * w, n, d)
        if signed:
            fits = b.v("eq", 1, b.v("sext", 2 * w, b.v("trunc", w, q)), q)
            b.e("br", b.v("eq", 1, fits, 0), fault)
        else:
            b.e("br", b.v("ltu", 1, (1 << w) - 1, q), fault)
        rem = b.v("srem" if signed else "urem", w, n, d)
        if w == 8:
            b.e("put", "al", b.v("trunc", 8, q))
            b.e("put", "ah", rem)
        else:
            b.e("put", _r("ax", w), b.v("trunc", w, q))
            b.e("put", _r("dx", w), rem)
        b.e("flags", "div", w, n, d, q)
        b.e("goto", end)
        b.at(fault)
        b.e("fault", 0)
        b.at(end)
    elif op == "shld":
        # count masked to 5 bits; 0 changes nothing (32-bit only, decode.py)
        end = None
        if isinstance(ops[2], Imm):
            n = ops[2].value & 0x1F
            if not n:
                return b.ops
        else:
            n = b.v("and", 8, b.get("cl"), 0x1F)
            end = b.label()
            b.e("br", b.v("eq", 1, n, 0), end)
        x = b.read(ops[0])
        y = b.get(ops[1].name)
        pair = b.v("or", 64, b.v("shl", 64, b.v("zext", 64, x), 32), b.v("zext", 64, y))
        r = b.v("trunc", 32, b.v("shr", 64, b.v("shl", 64, pair, n), 32))
        b.e("flags", "shld", 32, x, n, r)
        b.write(ops[0], r)
        if end:
            b.at(end)
    elif op in STRING386:
        string386(b, i)
    elif op in ("movzx", "movsx"):
        b.e("put", ops[0].name, b.v("zext" if op == "movzx" else "sext", ow, b.read(ops[1])))
    elif op == "setcc":
        b.write(ops[0], b.v("zext", 8, b.v("cond", 1, i.cc)))
    elif op == "lea":
        _, off = b.ea(ops[1], seg=False)
        if isinstance(off, int):
            off &= (1 << ow) - 1
        elif off.w != ow:
            off = b.v("zext" if ow > off.w else "trunc", ow, off)
        b.e("put", ops[0].name, off)
    elif op in ("les", "lds"):
        hi, lo = b.far_ptr(ops[1], ow)
        b.e("sload", "es" if op == "les" else "ds", hi)
        b.e("put", ops[0].name, lo)
    elif op == "push":
        o = ops[0]
        if isinstance(o, Reg) and o.name in SREGS:
            b.push(b.v("zext", ow, b.get(o.name)) if ow == 32 else b.get(o.name))
        else:
            b.push(b.read(o))       # push (e)sp pushes the value before the decrement
    elif op == "pop":
        o = ops[0]
        v = b.pop()
        if isinstance(o, Reg) and o.name in SREGS:
            b.e("sload", o.name, b.v("trunc", 16, v) if ow == 32 else v)
        else:
            b.write(o, v)
    elif op == "leave":
        bp = b.get(_r("bp", stack))
        b.e("put", b.sp, bp)
        b.e("put", _r("bp", ow), b.pop())
    elif op == "cbw":
        b.e("put", "ax", b.v("sext", 16, b.get("al")))
    elif op == "cwde":
        b.e("put", "eax", b.v("sext", 32, b.get("ax")))
    elif op == "cwd":
        b.e("put", "dx", b.v("sar", 16, b.get("ax"), 15))
    elif op == "cdq":
        b.e("put", "edx", b.v("sar", 32, b.get("eax"), 31))
    elif op == "pushf":
        b.push(b.flags_word())
    elif op == "popf":
        word = b.pop()
        b.trap_tf(word)
        b.set_flags_word(b.v("trunc", 16, word) if ow == 32 else word, ALL_FLAGS)
    elif op == "xlat":
        base = b.base(i.seg or "ds")
        bx = _r("bx", aw)
        off = b.v("add", aw, b.get(bx), b.v("zext", aw, b.get("al")))
        b.e("put", "al", b.v("loadl", 8, base, off))
    elif op == "in":
        port = b.read(ops[1])
        b.e("put", ops[0].name, b.v("in", w, port))
    elif op == "out":
        port = b.read(ops[0])
        b.e("out", port, b.get(ops[1].name))
    elif op == "iret":
        ip = b.pop()
        cs = b.pop()
        word = b.pop()
        b.trap_tf(word)
        if ow == 32:
            # VM set in the image would return to virtual-8086 mode in protected mode: a
            # stop (never used). A real-mode IRETD keeps VM, VIP and VIF (Intel's
            # real-address-mode IRET), so there the bit is ignored.
            go, end = b.label(), b.label()
            vm = b.v("trunc", 1, b.v("shr", 32, word, 17))
            pe = b.v("trunc", 1, b.get("cr0"))
            b.e("br", b.v("and", 1, vm, pe), go)
            b.e("goto", end)
            b.at(go)
            b.e("trap")
            b.at(end)
            cs = b.v("trunc", 16, cs)
        b.set_flags_word(b.v("trunc", 16, word) if ow == 32 else word, ALL_FLAGS)
        b.e("iret", cs, ip)
    elif op in ("ret", "retf"):
        ip = b.pop()
        cs = b.pop() if op == "retf" else None
        if ops:
            b.e("put", b.sp, b.v("add", stack, b.get(b.sp), ops[0].value))
        if cs is None:
            b.e("ret", ip)
        else:
            b.e("retf", b.v("trunc", 16, cs) if ow == 32 else cs, ip)
    elif op in ("jmp", "call"):
        target = ops[0].target if isinstance(ops[0], Rel) else b.read(ops[0])
        if op == "call":
            b.push(i.next_ip & ((1 << ow) - 1))
        b.e("jump" if op == "jmp" else "call", target)
    elif op in ("jmpf", "callf"):
        if isinstance(ops[0], Far):
            seg, off = ops[0].seg, ops[0].off
        else:
            seg, off = b.far_ptr(ops[0], ow)
        if op == "callf":
            b.push(b.v("zext", ow, b.get("cs")) if ow == 32 else b.get("cs"))
            b.push(i.next_ip & ((1 << ow) - 1))
        b.e("jumpf" if op == "jmpf" else "callf", seg, off)
    elif op in ("jcc", "loop", "loope", "loopne", "jcxz"):
        cx = _r("cx", aw)
        if op == "jcc":
            c = b.v("cond", 1, i.cc)
        elif op == "jcxz":
            c = b.v("eq", 1, b.get(cx), 0)
        else:
            n = b.v("sub", aw, b.get(cx), 1)
            b.e("put", cx, n)
            c = b.v("ne", 1, n, 0)
            if op != "loop":
                z = b.v("flag", 1, "ZF")
                if op == "loopne":
                    z = b.v("xor", 1, z, 1)
                c = b.v("and", 1, c, z)
        go, end = b.label(), b.label()
        b.e("br", c, go)
        b.e("goto", end)
        b.at(go)
        b.e("jump", ops[0].target)
        b.at(end)
    elif op in ("sgdt", "sidt"):
        t = "gdt" if op == "sgdt" else "idt"
        base, off = b.ea(ops[0])
        b.e("storel", base, off, b.get(t + "l"), 16)
        v = b.get(t + "b")
        if ow == 16:
            v = b.v("and", 32, v, 0xFFFFFF)      # the 16-bit form stores 24 bits and a zero byte
        b.e("storel", base, b.beyond(off, 2), v, 32)
    elif op in ("lgdt", "lidt"):
        t = "gdt" if op == "lgdt" else "idt"
        base, off = b.ea(ops[0])
        lim = b.v("loadl", 16, base, off)
        v = b.v("loadl", 32, base, b.beyond(off, 2))
        if ow == 16:
            v = b.v("and", 32, v, 0xFFFFFF)
        b.e("put", t + "l", lim)
        b.e("put", t + "b", v)
    elif op == "clts":
        b.e("put", "cr0", b.v("and", 32, b.get("cr0"), 0xFFFFFFF7))
    else:
        raise LiftError(f"no semantics for {i}")
    return b.ops


def _common(b: _B386, i: Insn) -> None:
    """The forms whose IR is X-Wing's at any width (the 386 builder's operands)."""
    op, w, ops = i.op, i.width, i.operands
    if op in ("add", "adc", "sub", "sbb", "cmp", "and", "or", "xor", "test"):
        x = b.read(ops[0])
        y = b.read(ops[1])
        if op in ("adc", "sbb"):
            c = b.v("zext", w, b.v("flag", 1, "CF"))
            r = b.v("add" if op == "adc" else "sub", w, b.v("add" if op == "adc" else "sub", w, x, y), c)
            b.e("flags", op, w, x, y, r, c)
        elif op in ("add", "sub", "cmp"):
            r = b.v("sub" if op == "cmp" else op, w, x, y)
            b.e("flags", "add" if op == "add" else "sub", w, x, y, r)
        else:
            r = b.v("and" if op == "test" else op, w, x, y)
            b.e("flags", "logic", w, x, y, r)
        if op not in ("cmp", "test"):
            b.write(ops[0], r)
    elif op in ("inc", "dec"):
        x = b.read(ops[0])
        r = b.v("add" if op == "inc" else "sub", w, x, 1)
        b.e("flags", op, w, x, 1, r)
        b.write(ops[0], r)
    elif op == "neg":
        x = b.read(ops[0])
        r = b.v("neg", w, x)
        b.e("flags", "neg", w, 0, x, r)
        b.write(ops[0], r)
    elif op == "not":
        b.write(ops[0], b.v("not", w, b.read(ops[0])))
    elif op in ("rol", "ror", "rcl", "rcr", "shl", "shr", "sar"):
        if isinstance(ops[1], Imm) and not ops[1].value & 0x1F:
            return
        x = b.read(ops[0])
        end = None
        if isinstance(ops[1], Imm):
            n = ops[1].value & 0x1F
        else:
            n = b.v("and", 8, b.get("cl"), 0x1F)
            end = b.label()
            b.e("br", b.v("eq", 1, n, 0), end)
        if op in ("rcl", "rcr"):
            c = b.v("flag", 1, "CF")
            r = b.v(op, w, x, n, c)
            b.e("flags", op, w, x, n, r, c)
        else:
            r = b.v(op, w, x, n)
            b.e("flags", op, w, x, n, r)
        b.write(ops[0], r)
        if end:
            b.at(end)
    elif op == "mov":
        dst, src = ops
        if isinstance(src, Reg) and src.name in SREGS and isinstance(dst, Reg) and dst.width == 32:
            b.e("put", dst.name, b.v("zext", 32, b.get(src.name)))
        elif isinstance(dst, Reg) and dst.name == "cr0":
            v = b.get(src.name)
            go, end = b.label(), b.label()
            b.e("br", b.v("trunc", 1, b.v("shr", 32, v, 31)), go)   # paging: a stop (never used)
            b.e("goto", end)
            b.at(go)
            b.e("trap")
            b.at(end)
            b.e("put", "cr0", b.v("or", 32, v, 0x10))              # ET reads as 1
        else:
            b.write(dst, b.read(src))
    elif op == "xchg":
        x, y = b.read(ops[0]), b.read(ops[1])
        b.write(ops[0], y)
        b.write(ops[1], x)
    elif op == "lahf":
        ah = b.v("const", 8, 2)
        for f, bit in (("CF", 0), ("PF", 2), ("AF", 4), ("ZF", 6), ("SF", 7)):
            x = b.v("zext", 8, b.v("flag", 1, f))
            ah = b.v("or", 8, ah, b.v("shl", 8, x, bit) if bit else x)
        b.e("put", "ah", ah)
    elif op == "sahf":
        b.set_flags_word(b.get("ah"), ("CF", "PF", "AF", "ZF", "SF"))
    elif op in ("clc", "stc", "cli", "sti", "cld", "std"):
        b.e("setflag", {"c": "CF", "i": "IF", "d": "DF"}[op[2]], 1 if op[0] == "s" else 0)
    elif op == "cmc":
        b.e("setflag", "CF", b.v("xor", 1, b.v("flag", 1, "CF"), 1))
    elif op == "nop":
        pass
    elif op in ("daa", "das", "aaa", "aas"):
        b.e("bcd", op)
    elif op in ("aam", "aad"):
        if op == "aam" and ops[0].value == 0:
            b.e("fault", 0)
        else:
            b.e("bcd", op, ops[0].value)
    elif op in ("int", "int3"):
        b.e("int", ops[0].value if op == "int" else 3, i.next_ip)
    elif op == "into":
        go, end = b.label(), b.label()
        b.e("br", b.v("flag", 1, "OF"), go)
        b.e("goto", end)
        b.at(go)
        b.e("int", 4, i.next_ip)
        b.at(end)
    elif op == "hlt":
        b.e("halt")


STRING386 = ("movs", "cmps", "stos", "lods", "scas", "outs")


def string386(b: _B386, i: Insn) -> None:
    """One element per iteration; the index and count registers follow the address
    size, the element the operand size; REP checks the count before each element,
    REPE/REPNE stop on ZF after."""
    w, op, aw = i.width, i.op, i.asize
    k = w // 8
    src = i.seg or "ds"
    si, di, cx = _r("si", aw), _r("di", aw), _r("cx", aw)
    acc = {8: "al", 16: "ax", 32: "eax"}[w]
    top = end = None
    if i.rep:
        top, end = b.label(), b.label()
        b.at(top)
        b.e("br", b.v("eq", 1, b.get(cx), 0), end)
    step = b.v("select", aw, b.v("flag", 1, "DF"), (-k) & ((1 << aw) - 1), k)
    if op in ("movs", "cmps", "lods", "outs"):
        s = b.get(si)
        x = b.v("loadl", w, b.base(src), s)
        b.e("put", si, b.v("add", aw, s, step))
    if op == "outs":
        b.e("out", b.get("dx"), x)
    if op in ("movs", "stos", "cmps", "scas"):
        d = b.get(di)
        if op == "movs":
            b.e("storel", b.base("es"), d, x, w)
        elif op == "stos":
            b.e("storel", b.base("es"), d, b.get(acc), w)
        else:
            y = b.v("loadl", w, b.base("es"), d)
            a = x if op == "cmps" else b.get(acc)
            b.e("flags", "sub", w, a, y, b.v("sub", w, a, y))
        b.e("put", di, b.v("add", aw, d, step))
    if op == "lods":
        b.e("put", acc, x)
    if i.rep:
        b.e("put", cx, b.v("sub", aw, b.get(cx), 1))
        if op in ("cmps", "scas"):
            z = b.v("flag", 1, "ZF")
            b.e("br", b.v("eq", 1, z, 0 if i.rep == "repe" else 1), end)
        b.e("goto", top)
        b.at(end)
