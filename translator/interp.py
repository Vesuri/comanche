# Copied from X-Wing translator/interp.py at 7d52e3c and adapted (docs/upstream.md).
"""Host interpreter for the IR: the semantics under test in the x86 differential.

Guest RAM is linear (seg*16 + off, A20 on, no 1 MiB wrap), byte-exact and
little-endian. Flags carry the reference's value (DOSBox-X's normal core: where the 386
leaves a status flag undefined, translator/ir.py REF_KEPT). `undef` holds the flags the
386 leaves undefined, which the Unicorn differential does not compare; with `strict`
(the default) reading one (cond, flag, pushf, lahf) raises UndefinedFlag. `noref` holds
the flags neither defines (the BCD forms'): reading one always raises, so a program
that depends on one is reported, never given an invented value.

State is X-Wing's real-mode machine (16-bit registers). State32 is the 386 machine of
the 386 forms (P3): 32-bit registers, segment registers with a cached base and size
bit (loaded from the GDT in guest memory when CR0.PE is set), CR0, GDTR and IDTR, and
linear memory wrapping at 4 GiB. Segment limits are not checked (as DOSBox-X's normal
core and Unicorn). Paging, task switches, virtual-8086 mode, privilege changes and LDT
selectors are traps: the game uses none of them (docs/static-map.md).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .decode import decode
from .ir import FLAG_KINDS, Op, T, mask, ref_written
from .sem import lift

R16 = ("ax", "cx", "dx", "bx", "sp", "bp", "si", "di", "es", "cs", "ss", "ds", "flagsx")
HALF = {"al": ("ax", 0), "ah": ("ax", 8), "bl": ("bx", 0), "bh": ("bx", 8),
        "cl": ("cx", 0), "ch": ("cx", 8), "dl": ("dx", 0), "dh": ("dx", 8)}


class UndefinedFlag(Exception):
    pass


class InterpError(Exception):
    pass


@dataclass
class Exit:
    kind: str               # fallthrough, jump, jumpf, call, callf, ret, retf, iret, int, fault, halt, trap
    vector: int | None = None


@dataclass
class State:
    regs: dict[str, int]
    flags: dict[str, int]
    mem: bytearray
    ip: int = 0
    undef: set[str] = field(default_factory=set)
    noref: set[str] = field(default_factory=set)
    strict: bool = True
    outs: list[tuple[int, int, int]] = field(default_factory=list)
    writes: set[int] = field(default_factory=set)
    port_in = staticmethod(lambda port, w: 0)

    def get(self, r: str) -> int:
        if r in HALF:
            full, sh = HALF[r]
            return self.regs[full] >> sh & 0xFF
        return self.regs[r]

    def put(self, r: str, v: int) -> None:
        if r in HALF:
            full, sh = HALF[r]
            self.regs[full] = self.regs[full] & ~(0xFF << sh) & 0xFFFF | (v & 0xFF) << sh
        else:
            self.regs[r] = v & 0xFFFF

    def load(self, seg: int, off: int, w: int) -> int:
        a = seg * 16 + off
        return int.from_bytes(self.mem[a:a + w // 8], "little")

    def store(self, seg: int, off: int, v: int, w: int) -> None:
        a = seg * 16 + off
        self.mem[a:a + w // 8] = (v & mask(w)).to_bytes(w // 8, "little")
        self.writes.update(range(a, a + w // 8))

    def flag(self, f: str) -> int:
        if f in self.noref or self.strict and f in self.undef:
            raise UndefinedFlag(f)
        return self.flags[f]

    ipw = 16

    def reg_width(self, r: str) -> int:
        return 8 if r in HALF else 16

    def far(self, seg: int, ip: int) -> bool:
        self.regs["cs"] = seg
        self.ip = ip
        return True


R32 = ("eax", "ecx", "edx", "ebx", "esp", "ebp", "esi", "edi")
E32 = {r[1:]: r for r in R32}
HALF32 = {k: (E32[full], sh) for k, (full, sh) in HALF.items()}
SREGS = ("es", "cs", "ss", "ds", "fs", "gs")
WIDE = {"cr0": 32, "gdtb": 32, "idtb": 32, "gdtl": 16, "idtl": 16, "flagsx": 16}
NULL = object()             # the cached base of a null selector: any access traps


class Budget(Exception):
    """More local jumps in one instruction than BUDGET allows (a harness bound)."""


BUDGET: int | None = None    # the most gotos one instruction may take; None: unbounded


class Trap(Exception):
    """A machine state the translated program does not enter (State32)."""


class Sparse:
    """Linear memory over 4 GiB: a background (one byte, or a function of the address)
    and the bytes written."""

    def __init__(self, background):
        self.bg = background if callable(background) else (lambda a, b=background: b)
        self.d = {}

    def __getitem__(self, k):
        if isinstance(k, slice):
            d, bg = self.d, self.bg
            out = []
            for a in range(k.start, k.stop):
                a &= 0xFFFFFFFF
                v = d.get(a)
                out.append(bg(a) if v is None else v)
            return bytes(out)
        v = self.d.get(k & 0xFFFFFFFF)
        return self.bg(k & 0xFFFFFFFF) if v is None else v

    def __setitem__(self, k, v):
        if isinstance(k, slice):
            for j, a in enumerate(range(k.start, k.stop)):
                self.d[a & 0xFFFFFFFF] = v[j]
        else:
            self.d[k & 0xFFFFFFFF] = v


@dataclass
class State32:
    """regs: eax..edi, es..gs (selectors), cr0, gdtb, gdtl, idtb, idtl, flagsx;
    cache: segment register -> (base, big) as the CPU holds it."""
    regs: dict[str, int]
    flags: dict[str, int]
    mem: object
    cache: dict[str, tuple]
    ip: int = 0
    undef: set[str] = field(default_factory=set)
    accessed: set[int] = field(default_factory=set)    # loaded descriptors' access bytes
    noref: set[str] = field(default_factory=set)
    strict: bool = True
    outs: list[tuple[int, int, int]] = field(default_factory=list)
    writes: set[int] = field(default_factory=set)
    port_in = staticmethod(lambda port, w: 0)
    ipw = 32

    @property
    def pm(self) -> bool:
        return bool(self.regs["cr0"] & 1)

    def reg_width(self, r: str) -> int:
        return 8 if r in HALF32 else 32 if r in R32 else WIDE.get(r, 16)

    def get(self, r: str) -> int:
        if r in HALF32:
            full, sh = HALF32[r]
            return self.regs[full] >> sh & 0xFF
        if r in E32:
            return self.regs[E32[r]] & 0xFFFF
        return self.regs[r]

    def put(self, r: str, v: int) -> None:
        if r in HALF32:
            full, sh = HALF32[r]
            self.regs[full] = self.regs[full] & ~(0xFF << sh) & 0xFFFFFFFF | (v & 0xFF) << sh
        elif r in E32:
            self.regs[E32[r]] = self.regs[E32[r]] & 0xFFFF0000 | v & 0xFFFF
        elif r in SREGS:
            raise InterpError(f"put {r}: segment registers load through sload")
        else:
            self.regs[r] = v & mask(self.reg_width(r))

    def base(self, sreg: str):
        return self.cache[sreg][0]

    def load_lin(self, a: int, w: int) -> int:
        return int.from_bytes(self.mem[a:a + w // 8], "little")

    def store_lin(self, a: int, v: int, w: int) -> None:
        n = w // 8
        self.mem[a:a + n] = (v & mask(w)).to_bytes(n, "little")
        self.writes.update(x & 0xFFFFFFFF for x in range(a, a + n))

    def descriptor(self, sel: int, code: bool, stack: bool = False) -> tuple[int, int]:
        """(base, big) of a GDT selector at CPL 0. The accessed bit stays as it is: the 386
        sets it, the reference (DOSBox-X, src/cpu/cpu.cpp) never does."""
        if sel & 7:
            raise Trap(f"selector {sel:04x}: LDT or RPL {sel & 3}")
        if (sel | 7) > self.regs["gdtl"]:
            raise Trap(f"selector {sel:04x} beyond the GDT limit")
        at = self.regs["gdtb"] + sel
        lo, hi = self.load_lin(at, 32), self.load_lin(at + 4, 32)
        self.accessed.add((at + 5) & 0xFFFFFFFF)
        access = hi >> 8 & 0xFF
        dpl, kind = access >> 5 & 3, access & 0x1E
        ok = access & 0x80 and access & 0x10
        if code:
            # conforming or not, a code segment entered at CPL 0 has DPL 0 (conforming:
            # DPL <= CPL; Unicorn raises #GP)
            ok = ok and kind & 8 and dpl == 0
        elif stack:
            ok = ok and kind & 0xA == 2 and dpl == 0
        else:
            ok = ok and (not kind & 8 or kind & 2)
        if not ok:
            raise Trap(f"selector {sel:04x}: access {access:02x} not a usable segment")
        base = (lo >> 16) | (hi & 0xFF) << 16 | (hi & 0xFF000000)
        return base, hi >> 22 & 1

    def sload(self, sreg: str, sel: int) -> None:
        sel &= 0xFFFF
        if not self.pm:
            self.cache[sreg] = (sel * 16, self.cache[sreg][1])
        elif sel & ~3 == 0 and sreg not in ("ss", "cs"):
            self.cache[sreg] = (NULL, 0)
        else:
            self.cache[sreg] = self.descriptor(sel, sreg == "cs", sreg == "ss")
        self.regs[sreg] = sel

    def far(self, seg: int, ip: int) -> bool:
        self.sload("cs", seg)
        self.ip = ip
        return True

    def flag(self, f: str) -> int:
        if f in self.noref or self.strict and f in self.undef:
            raise UndefinedFlag(f)
        return self.flags[f]


def signed(v: int, w: int) -> int:
    v &= mask(w)
    return v - (1 << w) if v >> (w - 1) else v


def parity(v: int) -> int:
    return int(bin(v & 0xFF).count("1") % 2 == 0)


def _szp(r: int, w: int) -> dict[str, int]:
    return {"SF": r >> (w - 1) & 1, "ZF": int(r & mask(w) == 0), "PF": parity(r)}


def even(v: int) -> int:
    """Even parity over all of v's bits (DOSBox-X's PARITY16/PARITY32 of a whole value)."""
    return int(bin(v).count("1") % 2 == 0)


def status(kind: str, w: int, a: int, b: int, r: int, c: int = 0) -> tuple[dict[str, int], set[str]]:
    """The reference's status flag values of a flags op and the flags the 386 leaves
    undefined. The values cover every flag the reference writes (ir.ref_written): where
    the 386 leaves one undefined they are DOSBox-X's normal core's (instructions.h,
    flags.cpp). A flag in REF_KEPT has no value: the reference leaves it as it was."""
    m, top = mask(w), w - 1
    _, undef = FLAG_KINDS[kind]
    undef = set(undef)
    f: dict[str, int] = {}
    if kind in ("add", "adc", "inc"):
        f = {"CF": int(a + b + c > m), "OF": ((a ^ r) & (b ^ r)) >> top & 1,
             "AF": (a ^ b ^ r) >> 4 & 1, **_szp(r, w)}
    elif kind in ("sub", "sbb", "dec", "neg"):
        f = {"CF": int(a < b + c), "OF": ((a ^ b) & (a ^ r)) >> top & 1,
             "AF": (a ^ b ^ r) >> 4 & 1, **_szp(r, w)}
    elif kind == "logic":
        f = {"CF": 0, "OF": 0, "AF": 0, **_szp(r, w)}
    elif kind == "mul":
        # ZF of the low half, PF over the whole product (MULB/MULW/MULD)
        f = {"CF": int(r >> w != 0), "ZF": int(r & m == 0), "PF": even(r & mask(2 * w))}
        f["OF"] = f["CF"]
    elif kind in ("imul", "imul1"):
        f = {"CF": int(signed(r & m, w) != signed(r, 2 * w))}
        f["OF"] = f["CF"]
        if kind == "imul1":
            f.update(ZF=int(r & m == 0), SF=r >> top & 1)
    elif kind in ("shl", "shr", "sar"):
        n = b
        f = _szp(r, w)
        f["AF"] = 1                             # get_AF: the count (non-zero here)
        if kind == "shl":
            f["CF"] = a >> (w - n) & 1 if n <= w else 0
            f["OF"] = (r ^ a) >> top & 1        # any count
        elif kind == "shr":
            f["CF"] = a >> (n - 1) & 1 if n <= w else 0
            f["OF"] = int(n == 1 and a & m > 1 << top)   # get_OF: var1 > the sign bit
            if n == 1 and a & m == 1 << top:
                undef.add("OF")                 # the 386 has 1, the reference 0
        else:
            f["CF"] = signed(a, w) >> (n - 1) & 1
            f["OF"] = 0
        if kind != "sar" and n >= w:  # Intel: CF undefined for SHL/SHR counts >= width
            undef.add("CF")
        if n != 1:
            undef.add("OF")
    elif kind in ("rol", "ror"):
        n = b
        if kind == "rol":
            f = {"CF": r & 1}
            f["OF"] = (r >> top & 1) ^ f["CF"]
        else:
            f = {"CF": r >> top & 1}
            f["OF"] = (r >> top & 1) ^ (r >> (top - 1) & 1)
        if n != 1:
            undef.add("OF")
    elif kind in ("rcl", "rcr"):
        n = b
        t = n % (w + 1)
        full = c << w | a
        if not t:
            # the reference changes no flag (RCLB: op2 % 9 == 0): CF stays, OF keeps its
            # value (no entry here), the 386 leaves OF undefined
            return {"CF": c}, undef | {"OF"}
        if kind == "rcl":
            full = (full << t | full >> (w + 1 - t)) & mask(w + 1)
            f = {"CF": full >> w & 1}
            f["OF"] = (r >> top & 1) ^ f["CF"]
        else:
            full = (full >> t | full << (w + 1 - t)) & mask(w + 1)
            f = {"CF": full >> w & 1}
            f["OF"] = (r >> top & 1) ^ (r >> (top - 1) & 1)
        if n != 1:
            undef.add("OF")
    elif kind == "shld":
        n = b
        f = {"CF": a >> (w - n) & 1, "AF": 0, **_szp(r, w)}
        f["OF"] = (r ^ a) >> top & 1            # any count (get_OF t_DSHLd)
        if n != 1:
            undef.add("OF")
    elif kind == "div":
        # DIVB..IDIVD: a the dividend, b the divisor (2w bits), r the quotient
        quo = r & m
        rem = (a - r * b) & m
        f = {"CF": int(1 <= rem & 3 <= 2), "ZF": int(rem == 0 and quo & 1 == 1),
             "PF": even(rem << w | quo), "AF": 0, "SF": 0, "OF": 0}
    else:
        raise InterpError(f"flags kind {kind}")
    return {k: v for k, v in f.items() if k in ref_written(kind)}, undef


def bcd(s: State, kind: str, imm: int | None) -> None:
    """DAA DAS AAA AAS AAM AAD (Intel SDM pseudocode; AAA/AAS as AX ± 106h, as QEMU)."""
    al, ah, cf, af = s.get("al"), s.get("ah"), s.flag("CF"), s.flag("AF")
    if kind == "daa":
        old, ncf = al, 0
        if al & 0xF > 9 or af:
            ncf, af = cf or al + 6 > 0xFF, 1
            al = (al + 6) & 0xFF
        else:
            af = 0
        if old > 0x99 or cf:
            al, ncf = (al + 0x60) & 0xFF, 1
        else:
            ncf = 0
        s.put("al", al)
        out, undef = {"CF": int(ncf), "AF": af, **_szp(al, 8)}, {"OF"}
    elif kind == "das":
        old, ncf = al, 0
        if al & 0xF > 9 or af:
            ncf, af = cf or al < 6, 1
            al = (al - 6) & 0xFF
        else:
            af = 0
        if old > 0x99 or cf:
            al, ncf = (al - 0x60) & 0xFF, 1
        s.put("al", al)
        out, undef = {"CF": int(ncf), "AF": af, **_szp(al, 8)}, {"OF"}
    elif kind in ("aaa", "aas"):
        if al & 0xF > 9 or af:
            ax = (s.get("ax") + (0x106 if kind == "aaa" else -0x106)) & 0xFFFF
            s.put("ax", ax)
            s.put("al", s.get("al") & 0xF)
            out = {"AF": 1, "CF": 1}
        else:
            s.put("al", al & 0xF)
            out = {"AF": 0, "CF": 0}
        undef = {"OF", "SF", "ZF", "PF"}
    elif kind == "aam":
        s.put("ah", al // imm)
        s.put("al", al % imm)
        out, undef = _szp(s.get("al"), 8), {"OF", "AF", "CF"}
    elif kind == "aad":
        s.put("al", (al + ah * imm) & 0xFF)
        s.put("ah", 0)
        out, undef = _szp(s.get("al"), 8), {"OF", "AF", "CF"}
    else:
        raise InterpError(f"bcd {kind}")
    s.flags.update(out)
    s.undef = (s.undef - set(out)) | undef
    s.noref = (s.noref - set(out)) | undef


CC = {
    "o": lambda f: f("OF"), "no": lambda f: 1 - f("OF"),
    "b": lambda f: f("CF"), "ae": lambda f: 1 - f("CF"),
    "e": lambda f: f("ZF"), "ne": lambda f: 1 - f("ZF"),
    "be": lambda f: f("CF") | f("ZF"), "a": lambda f: 1 - (f("CF") | f("ZF")),
    "s": lambda f: f("SF"), "ns": lambda f: 1 - f("SF"),
    "p": lambda f: f("PF"), "np": lambda f: 1 - f("PF"),
    "l": lambda f: f("SF") ^ f("OF"), "ge": lambda f: 1 - (f("SF") ^ f("OF")),
    "le": lambda f: (f("SF") ^ f("OF")) | f("ZF"), "g": lambda f: 1 - ((f("SF") ^ f("OF")) | f("ZF")),
}


def execute(ops: list[Op], s, ip: int, next_ip: int) -> Exit:
    """Run one instruction's IR on `s` (State or State32); sets s.ip (and CS for far
    exits). On State32 a trap (sload of an undefined selector, an access through a
    null selector, a task return) ends the instruction as Exit("trap")."""
    try:
        return _execute(ops, s, ip, next_ip)
    except Trap as e:
        s.ip = ip
        s.trap_why = str(e)
        return Exit("trap")


def _lin(base, off: int) -> int:
    if base is NULL:
        raise Trap("access through a null selector")
    return (base + off) & 0xFFFFFFFF


def _execute(ops: list[Op], s, ip: int, next_ip: int) -> Exit:
    labels = {o.args[0]: k for k, o in enumerate(ops) if o.op == "label"}
    env: dict[T, int] = {}
    nt = isinstance(s, State32) and s.pm and s.regs["flagsx"] >> 14 & 1
    taken = 0

    def val(x, w: int) -> int:
        return env[x] if isinstance(x, T) else x & mask(w)

    def width(args, default):
        return next((a.w for a in args if isinstance(a, T)), default)

    pc = 0
    while pc < len(ops):
        o = ops[pc]
        pc += 1
        op, d, a = o.op, o.dst, o.args
        w = d.w if d else 16
        if op == "const":
            env[d] = a[0] & mask(w)
        elif op == "get":
            env[d] = s.get(a[0])
        elif op == "flag":
            env[d] = s.flag(a[0])
        elif op == "load":
            env[d] = s.load(val(a[0], 16), val(a[1], 16), w)
        elif op == "base":
            env[d] = s.base(a[0])
        elif op == "loadl":
            env[d] = s.load_lin(_lin(env[a[0]], val(a[1], 32)), w)
        elif op == "storel":
            s.store_lin(_lin(env[a[0]], val(a[1], 32)), val(a[2], a[3]), a[3])
        elif op == "sload":
            s.sload(a[0], val(a[1], 16))
        elif op == "in":
            env[d] = s.port_in(val(a[0], 16), w) & mask(w)
        elif op in ("add", "sub", "and", "or", "xor", "mul"):
            x, y = val(a[0], w), val(a[1], w)
            r = {"add": x + y, "sub": x - y, "and": x & y, "or": x | y, "xor": x ^ y,
                 "mul": x * y}[op]
            env[d] = r & mask(w)
        elif op == "not":
            env[d] = ~val(a[0], w) & mask(w)
        elif op == "neg":
            env[d] = -val(a[0], w) & mask(w)
        elif op in ("udiv", "urem"):
            x, y = val(a[0], width(a[:1], w)), val(a[1], width(a[1:], w))
            env[d] = (x // y if op == "udiv" else x % y) & mask(w)
        elif op in ("sdiv", "srem"):
            wx, wy = width(a[:1], w), width(a[1:], w)
            x, y = signed(val(a[0], wx), wx), signed(val(a[1], wy), wy)
            q = abs(x) // abs(y) * (1 if (x < 0) == (y < 0) else -1)
            env[d] = (q if op == "sdiv" else x - q * y) & mask(w)
        elif op in ("shl", "shr", "sar"):
            x, n = val(a[0], w), val(a[1], 8 if not isinstance(a[1], T) else a[1].w)
            r = x << n if op == "shl" else x >> n if op == "shr" else signed(x, w) >> n
            env[d] = r & mask(w)
        elif op in ("rol", "ror"):
            x, n = val(a[0], w), val(a[1], 8) % w
            r = (x << n | x >> (w - n)) if op == "rol" else (x >> n | x << (w - n))
            env[d] = r & mask(w)
        elif op in ("rcl", "rcr"):
            x, n, c = val(a[0], w), val(a[1], 8), val(a[2], 1)
            t = n % (w + 1)
            full = c << w | x
            if t:
                if op == "rcl":
                    full = (full << t | full >> (w + 1 - t)) & mask(w + 1)
                else:
                    full = (full >> t | full << (w + 1 - t)) & mask(w + 1)
            env[d] = full & mask(w)
        elif op == "zext":
            env[d] = val(a[0], w) & mask(w)
        elif op == "sext":
            env[d] = signed(env[a[0]], a[0].w) & mask(w)
        elif op == "trunc":
            env[d] = val(a[0], w) & mask(w)
        elif op in ("eq", "ne", "ltu", "lts"):
            ww = width(a, 16)
            x, y = val(a[0], ww), val(a[1], ww)
            if op == "lts":
                x, y = signed(x, ww), signed(y, ww)
            env[d] = int({"eq": x == y, "ne": x != y, "ltu": x < y, "lts": x < y}[op])
        elif op == "select":
            env[d] = val(a[1], w) if val(a[0], 1) else val(a[2], w)
        elif op == "cond":
            env[d] = CC[a[0]](s.flag)
        elif op == "put":
            s.put(a[0], val(a[1], s.reg_width(a[0])))
        elif op == "setflag":
            s.flags[a[0]] = val(a[1], 1)
            s.undef.discard(a[0])
            s.noref.discard(a[0])
        elif op == "store":
            s.store(val(a[0], 16), val(a[1], 16), val(a[2], a[3]), a[3])
        elif op == "out":
            ow = a[1].w
            s.outs.append((val(a[0], 16), ow, val(a[1], ow)))
        elif op == "flags":
            kind, fw = a[0], a[1]
            rest = [val(x, fw) for x in a[2:4]] + [env[a[4]]] + [val(x, 1) for x in a[5:]]
            if kind in ("shl", "shr", "sar", "rol", "ror", "rcl", "rcr", "shld"):
                rest[1] = val(a[3], 8)
            defined, undef = status(kind, fw, *rest)
            s.flags.update(defined)
            s.undef = (s.undef - set(defined)) | undef
            s.noref -= set(defined)
        elif op == "bcd":
            bcd(s, a[0], a[1] if len(a) > 1 else None)
        elif op == "label":
            pass
        elif op == "goto":
            pc = labels[a[0]]
            if BUDGET is not None:
                taken += 1
                if taken > BUDGET:
                    raise Budget(f"{taken} iterations")
        elif op == "br":
            if val(a[0], 1):
                pc = labels[a[1]]
        elif op in ("jump", "call", "ret"):
            s.ip = val(a[0], s.ipw)
            return Exit(op)
        elif op in ("jumpf", "callf", "retf", "iret"):
            if op == "iret" and nt:
                raise Trap("iret with NT set: a task return")
            s.far(val(a[0], 16), val(a[1], s.ipw))
            return Exit(op)
        elif op == "int":
            s.ip = a[1]
            return Exit("int", a[0])
        elif op == "fault":
            s.ip = ip
            return Exit("fault", a[0])
        elif op == "halt":
            s.ip = next_ip
            return Exit("halt")
        elif op == "trap":
            s.ip = ip
            return Exit("trap")
        else:
            raise InterpError(f"op {op}")
    s.ip = next_ip
    return Exit("fallthrough")


def step(s) -> tuple[Exit, object]:
    """Fetch, decode, lift and execute the instruction at CS:IP. State32 decodes in the
    code segment's size and runs on the stack segment's."""
    if isinstance(s, State32):
        base, big = s.cache["cs"]
        a = base + s.ip
        i = decode(bytes(s.mem[a:a + 16]), s.ip, 0, 32 if big else 16)
        return execute(lift(i, 32 if s.cache["ss"][1] else 16), s, i.ip, i.next_ip), i
    base = s.regs["cs"] * 16
    i = decode(bytes(s.mem[base + s.ip: base + s.ip + 16]), s.ip)
    return execute(lift(i), s, i.ip, i.next_ip), i
