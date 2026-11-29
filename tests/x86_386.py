#!/usr/bin/env python3
"""The 386 forms' x86 semantics differential: State32 IR on the host against Unicorn (gate 3).

Written for this project after tests/x86_diff.py (X-Wing's, from Secret Weapons of the
Luftwaffe), whose oracle conventions it keeps: the same bytes from the same state on both
sides, one instruction per emu_start, the code hook's instruction boundary (REP iterations
stay one instruction), the engine reopened after an exception, and every byte either side
wrote compared.

Machines (translator/interp.py State32), one per code mode of the map (docs/static-map.md):
  real  Unicorn x86-16 in real mode: real-mode segments, CR0.PE clear, the GDT installed
        so a block may enter protected mode;
  pm16  Unicorn x86-32 in protected mode with CS = 10h (a 16-bit code segment);
  pm32  the same with CS = 20h (32-bit code), the game's segment.
The GDT is Comanche's (tools/root_model.py DESCRIPTORS) at fixed bases, every selector
present; SS is 08h (32-bit stack) or 18h (16-bit) in protected mode. Both sides run the
486 model with the AC and ID flags held clear in every stack image (a 386, the reference's
cputype, has neither). Memory is 4 GiB of an address-dependent background (Background: a
load from a wrong address reads another byte), mapped on first touch.

Corpora (deterministic seeds):
  forms     every instruction form of the map's decoded code (tmp/map, make map) per mode:
            op, widths, operand and address size, operand kinds, SIB, prefixes; up to 4
            samples each, random states
  space     random encodings of every opcode the 386 decoder accepts, in each mode,
            with and without 66h, 67h and the FS/GS overrides
  boundary  edge cases random states miss (counts, faults, wraps, selectors, stack sizes)
  blocks    straight-line runs of 2..8 map instructions in their mode, ending at the
            first transfer
A case compares the eight 32-bit registers, the six selectors, EIP, the defined flags
(undefined ones masked per instruction), IOPL and NT, CR0, GDTR, IDTR, every written
byte, the OUT sequence and the raised interrupt or fault. A trap (a selector the GDT does
not define, a null-selector access, a task return, paging, TF) must meet a Unicorn
exception or single-step at the same instruction. A case whose IR reads an undefined flag
fails unless it is a block (game code reading flags left undefined).
"""

from __future__ import annotations

import argparse
import ctypes as C
import random
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import uc as U  # noqa: E402
from translator.decode import DecodeError, Imm, Mem, Reg, decode  # noqa: E402
from translator import interp as I  # noqa: E402
from translator.interp import Sparse, State32, UndefinedFlag, step  # noqa: E402
from translator.ir import FLAG_BIT, FLAGS  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
MAP = REPO / "tmp/map"
MODE_16, MODE_32, CPU_486 = 2, 4, 7
REG = {"eax": 19, "ebx": 21, "ecx": 22, "edx": 24, "esp": 30, "ebp": 20, "esi": 29, "edi": 23,
       "es": 28, "cs": 11, "ss": 49, "ds": 17, "fs": 32, "gs": 33, "eip": 26, "eflags": 25,
       "cr0": 50}
IDTR, GDTR = 242, 243
HOOK_MEM_UNMAPPED = (1 << 4) | (1 << 5) | (1 << 6)
R32 = ("eax", "ecx", "edx", "ebx", "esp", "ebp", "esi", "edi")
SREGS = ("es", "cs", "ss", "ds", "fs", "gs")
STATIC = 0x130000            # mapped at open; the rest of 4 GiB on first touch
GDT_AT, GDT_LIMIT = 0x0800, 0x5F
IDT_AT, IDT_LIMIT = 0x1000, 0x7FF
LOAD, XMS = 0x20000, 0x210000
# Comanche's descriptors (tools/root_model.py), bases fixed here; 28h is left not-accessed
# so a write of its accessed bit (the 386's, never the reference's) is seen. 40h stays empty (the states' selector 43h
# must not load); 48h and 50h are conforming code at DPL 3 and DPL 0, which no Comanche
# selector is: a CS load at CPL 0 takes only the second. 58h's base has a top byte
# (01000000h), which none of Comanche's has.
DESCRIPTORS = {0x08: (LOAD + 0x1800, 0xFFFFF, 0x93, 1, 1), 0x10: (LOAD, 0xFFFF, 0x9B, 0, 0),
               0x18: (LOAD + 0x1800, 0xFFFF, 0x93, 0, 0), 0x20: (LOAD + 0x1800, 0xFFFFF, 0x9B, 1, 1),
               0x28: (0xA0000, 0xFFFF, 0x92, 0, 0), 0x30: (0, 0xFFFFF, 0x93, 1, 1),
               0x38: (XMS, 0xFFFFF, 0x93, 1, 1), 0x48: (LOAD, 0xFFFF, 0xFF, 0, 0),
               0x50: (LOAD, 0xFFFF, 0x9F, 0, 0), 0x58: (0x01000000, 0xFFFFF, 0x93, 1, 1)}
HIGH_BASE = 0x58
DATA_SELS = (0x08, 0x18, 0x28, 0x30, 0x38)
CODE = {"real": None, "pm16": 0x10, "pm32": 0x20}
EXCEPTIONS = {0, 1, 5, 6, 8, 10, 11, 12, 13, 14}
HELD = (1 << 18) | (1 << 21)      # AC, ID: absent on the 386
IMAGE = HELD | (1 << 16) | (1 << 17)   # and RF, VM: held clear in stack images



# X-Wing's tests/x86_diff.py at 7d52e3c (retired here): the oracle conventions the 386
# corpora keep.
def port_value(port: int, size: int) -> int:
    """What an IN reads from `port`, the same on both sides."""
    return ((port * 0x9E37 + size * 0x55) ^ 0xA5C3) & (0xFF if size == 1 else 0xFFFF)


def store_retry(addr, previous, attempted, before, now):
    """A code-page write can re-enter the code hook before retiring.

    Require an attempted store and unchanged architectural state. Real
    self-jumps do not store; self-calls change SP. REP iterations are handled
    separately. Never infer completion from the write hook alone.
    """
    return addr == previous and attempted and before == now


def spans(addrs) -> list[tuple[int, int]]:
    """Contiguous [a, b) runs of a set of addresses."""
    out = []
    for a in sorted(addrs):
        if out and out[-1][1] == a:
            out[-1][1] = a + 1
        else:
            out.append([a, a + 1])
    return [(a, b) for a, b in out]

class MMR(C.Structure):
    _fields_ = [("selector", C.c_uint16), ("base", C.c_uint64), ("limit", C.c_uint32),
                ("flags", C.c_uint32)]


def desc(base: int, limit: int, access: int, g: int, d: int) -> bytes:
    lo = (limit & 0xFFFF) | (base & 0xFFFF) << 16
    hi = (base >> 16) & 0xFF | access << 8 | (limit & 0xF0000) | g << 23 | d << 22 | (base & 0xFF000000)
    return struct.pack("<II", lo, hi)


GDT = bytearray(GDT_LIMIT + 1)
for _sel, _d in DESCRIPTORS.items():
    GDT[_sel:_sel + 8] = desc(*_d)
GDT = bytes(GDT)



def oracle_deviation(first, cache: dict, regs: dict) -> str | None:
    """Known Unicorn (QEMU) deviations from the 386 and DOSBox-X's normal core, counted
    instead of compared (single-instruction cases)."""
    if first.op == "pop" and isinstance(first.operands[0], Mem) and first.operands[0].base == "esp" \
            and not cache["ss"][1] and (regs["esp"] & 0xFFFF) + first.osize // 8 > 0xFFFF:
        return "pop to an ESP-based operand on a 16-bit stack across the SP wrap (QEMU adds to the unwrapped ESP)"
    if first.op in ("ret", "retf") and first.operands and first.operands[0].value & 0x8000 and cache["ss"][1]:
        return "ret imm16 of 8000h or more on a 32-bit stack (QEMU sign-extends the immediate)"
    if first.op == "int" and first.operands and first.operands[0].value == 6:
        return ("int 6: Unicorn ends the run with an invalid instruction, the interrupt hook never "
                "called (QEMU's EXCP06 taken as #UD; MEASURED: int 5, 7 and 0Dh are delivered)")
    if first.op == "retf" and not cache["ss"][1] and (regs["esp"] & 0xFFFF) >= 0x10000 - first.osize // 4 + 1:
        return "retf's CS read across the 16-bit SP wrap (QEMU does not wrap; X-Wing's oracle_deviation)"
    return None


def insns_of(code: bytes, ip: int, mode: str) -> list:
    out, k = [], 0
    bits = 32 if mode == "pm32" else 16
    while k < len(code):
        try:
            n = decode(code + bytes(16), ip, k, bits)
        except DecodeError:
            break
        out.append(n)
        k += n.size
        ip = n.next_ip
    return out


def is_rep_string(code: bytes) -> bool:
    k, rep = 0, False
    while k < len(code) and code[k] in (0x26, 0x2E, 0x36, 0x3E, 0x64, 0x65, 0x66, 0x67, 0xF2, 0xF3):
        rep |= code[k] in (0xF2, 0xF3)
        k += 1
    return rep and k < len(code) and code[k] in (0xA4, 0xA5, 0xA6, 0xA7, 0xAA, 0xAB, 0xAC, 0xAD,
                                                0xAE, 0xAF, 0x6E, 0x6F)


class Background:
    """The memory outside a case's patches: a byte per address (a 64 KiB random block,
    xor a byte per 64 KiB), so a load from a wrong address reads another value."""

    def __init__(self, seed: int):
        r = random.Random(seed ^ 0x5EED)
        self.low = bytes(r.randrange(256) for _ in range(0x10000))
        self.high = bytes(r.randrange(256) for _ in range(0x10000))
        self.xor = [bytes(b ^ c for b in range(256)) for c in range(256)]

    def __call__(self, a: int) -> int:
        return self.low[a & 0xFFFF] ^ self.high[a >> 16 & 0xFFFF]

    def span(self, a: int, n: int) -> bytes:
        out = bytearray()
        while n:
            k = min(n, 0x10000 - (a & 0xFFFF))
            lo = a & 0xFFFF
            out += self.low[lo:lo + k].translate(self.xor[self.high[a >> 16 & 0xFFFF]])
            a, n = (a + k) & 0xFFFFFFFF, n - k
        return bytes(out)


class Oracle:
    """Unicorn: one engine per machine kind (x86-16 for real, x86-32 for protected),
    reopened after every exception (QEMU's skipped delivery leaves old_exception set)."""

    def __init__(self, bg: Background):
        self.bg = bg
        self.static = bg.span(0, STATIC)
        self.engines: dict[str, U.Engine] = {}
        self.lazy: dict[str, set[int]] = {"real": set(), "pm": set()}
        self.ints: list[int] = []
        self.outs: list[tuple[int, int, int]] = []
        self.writes: set[int] = set()
        self.cur = None

        @U.CODE_CB
        def code(h, addr, size, user):
            state = tuple(self.reg(r) for r in R32 + SREGS + ("eflags",))
            retry = store_retry(addr, self.prev, self.attempted, self.before, state)
            if self.prev is not None and not retry and (addr != self.prev or not is_rep_string(
                    self.e.read(addr, 15))):
                self.done += 1
                if self.done >= 1:
                    U.uc.uc_emu_stop(h)
            self.prev = addr
            self.before, self.attempted = state, False

        @U.INTR_CB
        def intr(h, no, user):
            self.ints.append(no)
            U.uc.uc_emu_stop(h)

        @U.OUT_CB
        def out(h, port, size, value, user):
            self.outs.append((port, size * 8, value))

        @U.IN_CB
        def inp(h, port, size, user):
            return port_value(port, size) if size < 4 else port_value(port, 2) * 0x10001

        @U.MEM_CB
        def write(h, kind, addr, size, value, user):
            self.attempted = True
            self.writes.update(a & 0xFFFFFFFF for a in range(addr, addr + size))
            return True

        @U.MEM_CB
        def unmapped(h, kind, addr, size, value, user):
            for page in {addr & ~0xFFF, (addr + max(size, 1) - 1) & ~0xFFF}:
                self.map_page(page & 0xFFFFFFFF)
            return True

        self.callbacks = ((U.HOOK_CODE, code), (U.HOOK_INTR, intr),
                          (U.HOOK_INSN, out, U.X86_INS_OUT), (U.HOOK_INSN, inp, U.X86_INS_IN),
                          (U.HOOK_MEM_WRITE, write), (HOOK_MEM_UNMAPPED, unmapped))

    def reg(self, r: str) -> int:
        v = C.c_uint64()
        U.uc.uc_reg_read(self.e.h, REG[r], C.byref(v))
        return v.value

    def set(self, r: str, v: int) -> None:
        U.check(U.uc.uc_reg_write(self.e.h, REG[r], C.byref(C.c_uint64(v))), f"write {r}={v:x}")

    def map_page(self, page: int) -> None:
        if page < STATIC or page in self.lazy[self.cur]:
            return
        self.e.map(page, 0x1000)
        self.e.write(page, self.bg.span(page, 0x1000))
        self.lazy[self.cur].add(page)

    def open(self, kind: str) -> None:
        old = self.engines.pop(kind, None)
        if old:
            U.uc.uc_close(old.h)
        e = U.Engine(U.ARCH_X86, MODE_16 if kind == "real" else MODE_32, CPU_486)
        e.map(0, STATIC)
        e.write(0, self.static)
        for hk, cb, *extra in self.callbacks:
            e.hook(hk, cb, *extra)
        self.engines[kind] = e
        self.lazy[kind] = set()

    def engine(self, kind: str) -> U.Engine:
        if kind not in self.engines:
            self.open(kind)
        self.cur = kind
        self.e = self.engines[kind]
        return self.e

    def table(self, which: int, base: int, limit: int) -> None:
        m = MMR(0, base, limit, 0)
        U.check(U.uc.uc_reg_write(self.e.h, which, C.byref(m)), "table register")

    def table_read(self, which: int) -> tuple[int, int]:
        m = MMR()
        U.uc.uc_reg_read(self.e.h, which, C.byref(m))
        return m.base & 0xFFFFFFFF, m.limit & 0xFFFF

    def run(self, case, n: int):
        kind = "real" if case["mode"] == "real" else "pm"
        e = self.engine(kind)
        for a, data in case["patches"]:
            for page in range(a & ~0xFFF, a + len(data), 0x1000):
                self.map_page(page & 0xFFFFFFFF)
            e.write(a, data)
        e.flush()
        regs = case["regs"]
        self.table(GDTR, regs["gdtb"], regs["gdtl"])
        self.table(IDTR, regs["idtb"], regs["idtl"])
        self.set("cr0", regs["cr0"])
        for r in ("ds", "es", "fs", "gs", "ss", "cs"):
            self.set(r, regs[r])
        for r in R32:
            self.set(r, regs[r])
        self.set("eip", case["ip"])
        word = 2 | regs["flagsx"] | sum(case["flags"][f] << FLAG_BIT[f] for f in FLAGS)
        self.set("eflags", word)
        self.ints, self.outs, self.writes = [], [], set()
        err, trap = 0, None
        for _ in range(n):
            self.done, self.prev, self.before, self.attempted = 0, None, None, False
            eip = self.reg("eip")
            begin = (self.reg("cs") * 16 + eip) if kind == "real" else eip
            err = e.start(begin, 0xFFFFFFFFFFFF)
            if err or self.ints:
                break
            if self.reg("eflags") & 0x100:
                trap = eip
                break
        out = {r: self.reg(r) & 0xFFFFFFFF for r in R32}
        out.update({r: self.reg(r) & 0xFFFF for r in SREGS})
        out["eip"] = self.reg("eip") & 0xFFFFFFFF
        out["cr0"] = self.reg("cr0") & 0xFFFFFFFF
        out["gdtb"], out["gdtl"] = self.table_read(GDTR)
        out["idtb"], out["idtl"] = self.table_read(IDTR)
        if trap is not None:
            out["trap"] = trap
        fl = self.reg("eflags")
        mem = {a: e.read(a, 1)[0] for a in self.writes}
        writes = set(self.writes)
        ints = list(self.ints)
        if ints and ints[0] in EXCEPTIONS or fl & (1 << 17) or (kind == "pm" and self.reg("cs") & 3):
            # an exception, V86 entered or an outer privilege level: a fresh engine
            self.open(kind)
            self.e = self.engines[kind]
        return err, out, fl, mem, ints, list(self.outs), writes

    def mapped(self, a: int) -> bool:
        return a < STATIC or (a & ~0xFFF) in self.lazy[self.cur]

    def peek(self, a: int) -> int:
        return self.e.read(a, 1)[0] if self.mapped(a) else self.bg(a)

    def restore(self, kind: str, addrs) -> None:
        e = self.engine("real" if kind == "real" else "pm")
        for a, b in spans(a for a in addrs if self.mapped(a)):
            e.write(a, self.bg.span(a, b - a))
        if len(self.lazy[self.cur]) > 512:
            self.open(self.cur)
            self.e = self.engines[self.cur]


def mixed(r: random.Random) -> int:
    """A 32-bit register value: full random, a small or a high-half-only value."""
    k = r.randrange(4)
    return (r.randrange(1 << 32) if k < 2 else r.randrange(0x10000) if k == 2
            else r.randrange(1 << 32) & 0xFFFF0000 | r.choice((0, 1, 0x7FFF, 0x8000, 0xFFFF)))


class Harness:
    def __init__(self, seed: int):
        I.BUDGET = 4096
        self.rng = random.Random(seed)
        self.bg = Background(seed)
        self.oracle = Oracle(self.bg)
        self.count = Counter()
        self.undefined = Counter()
        self.skipped = Counter()
        self.bad: list[str] = []

    def memory(self):
        """The IR's memory for one case (tests/m68k_386.py records its reads)."""
        return Sparse(self.bg)

    def state(self, mode: str, overrides=None) -> dict:
        r = self.rng
        regs = {x: mixed(r) for x in R32}
        if mode == "real":
            regs.update({s: r.randrange(0x10000) for s in SREGS})
            regs["cs"] = r.randrange(0x0100, 0xF000)
            regs["cr0"] = 0x10
            ip = r.randrange(0, 0xFF00)
        else:
            regs.update({s: r.choice(DATA_SELS) for s in ("ds", "es", "fs", "gs")})
            regs["ss"] = r.choice((0x08, 0x08, 0x18))
            regs["cs"] = CODE[mode]
            regs["cr0"] = 0x11
            ip = r.randrange(0, 0xFF00) if mode == "pm16" else r.randrange(0, 0x100000)
        regs.update(gdtb=GDT_AT, gdtl=GDT_LIMIT, idtb=IDT_AT, idtl=IDT_LIMIT, flagsx=r.randrange(4) << 12)
        flags = {f: r.randrange(2) for f in FLAGS}
        flags["TF"] = 0
        st = {"mode": mode, "regs": regs, "flags": flags, "ip": ip}
        for k, v in (overrides or {}).items():
            if k in ("regs", "flags"):
                st[k] = dict(st[k], **v)
            elif k != "mem":
                st[k] = v
        return st

    def cache(self, st: dict) -> dict:
        regs = st["regs"]
        if st["mode"] == "real":
            return {s: (regs[s] * 16, 0) for s in SREGS}
        out = {}
        for s in SREGS:
            sel = regs[s]
            base, _, _, _, d = DESCRIPTORS[sel]
            out[s] = (base, d)
        return out

    def case(self, code: bytes, label: str, mode: str, n: int = 1, overrides=None, block=False):
        st = self.state(mode, overrides)
        regs, cache = st["regs"], self.cache(st)
        ip = st["ip"]
        # Stack images: TF clear in every word (a set TF single-steps Unicorn), RF, VM, AC
        # and ID clear in every dword, NT clear in protected mode (a task return).
        big = cache["ss"][1]
        sp = regs["esp"] if big else regs["esp"] & 0xFFFF
        sp_lin = (cache["ss"][0] + sp) & 0xFFFFFFFF
        stack = bytearray(self.rng.randrange(256) for _ in range(16))
        for k in range(1, 16, 2):
            stack[k] &= 0xFE if mode == "real" else 0xBE
        for k in (2, 6, 10, 14):
            stack[k] &= ~(IMAGE >> 16) & 0xFF
        first = decode(code + bytes(16), ip & (0xFFFF if mode != "pm32" else 0xFFFFFFFF), 0, 32 if mode == "pm32" else 16)
        if mode != "real" and first.op in ("retf", "iret") and self.rng.randrange(2):
            # a valid code selector in the CS slot, half the time
            at = first.osize // 8
            stack[at:at + 2] = self.rng.choice((0x10, 0x20)).to_bytes(2, "little")
            if first.osize == 32:
                stack[at + 2:at + 4] = bytes(2)
        if first.op == "pop" and isinstance(first.operands[0], Reg) and first.operands[0].name in SREGS \
                and mode != "real" and self.rng.randrange(4):
            stack[0:4] = self.rng.choice(DATA_SELS).to_bytes(4, "little")   # a defined selector
        if any(x.rep for x in insns_of(code, ip, mode)) and "ecx" not in (overrides or {}).get("regs", {}):
            # a REP count the interpreter runs in reasonable time; the upper word stays random
            # where the count is CX
            regs["ecx"] = regs["ecx"] & 0xFFFF0000 | self.rng.randrange(64) if first.asize == 16 \
                else self.rng.randrange(64)
        if any(x.op == "mov" and isinstance(x.operands[0], Reg) and x.operands[0].name == "cr0"
               for x in insns_of(code, ip, mode)[1:]):
            regs["eax"] &= 0x0005003F       # a block into mov cr0, eax: no paging
        if first.op == "mov" and isinstance(first.operands[0], Reg) and first.operands[0].name == "cr0":
            src = first.operands[1].name
            regs[src] = regs[src] & 0x0005003F | self.rng.randrange(2)   # no paging, cache bits
        if first.op == "mov" and isinstance(first.operands[0], Reg) and \
                first.operands[0].name in SREGS and isinstance(first.operands[1], Reg) and mode != "real":
            src = first.operands[-1].name
            full = src if src in R32 else "e" + src
            # a random selector, unless the case sets it
            if self.rng.randrange(4) and full not in (overrides or {}).get("regs", {}):
                regs[full] = regs[full] & 0xFFFF0000 | self.rng.choice(DATA_SELS + (0, 0x10, 0x20, 0x43))
        patches = [(GDT_AT, GDT), (sp_lin, bytes(stack))]
        for a, data in (overrides or {}).get("mem", []):
            patches.append((a(st, cache) if callable(a) else a, data))
        code_lin = (cache["cs"][0] + ip) & 0xFFFFFFFF
        patches.append((code_lin, code))
        st["patches"] = patches
        mem = self.memory()
        for a, data in patches:
            mem[a:a + len(data)] = data
        s = State32(dict(regs), dict(st["flags"]), mem, dict(cache), ip)
        s.port_in = lambda port, w: port_value(port, w // 8) if w < 32 else port_value(port, 2) * 0x10001
        exit_vec = trap = None
        try:
            for _ in range(n):
                ex, insn = step(s)
                if ex.kind in ("int", "fault"):
                    exit_vec = ex.vector
                    break
                if ex.kind == "trap":
                    trap = s.ip
                    break
        except UndefinedFlag as e:
            self.undefined[label if not block else "block"] += 1
            if not block:
                self.bad.append(f"{label} {code.hex()}: IR reads undefined {e}")
            self.oracle.restore(mode, {a + k for a, d in patches for k in range(len(d))})
            return
        except DecodeError:
            self.oracle.restore(mode, {a + k for a, d in patches for k in range(len(d))})
            return
        except I.Budget:
            self.skipped["a REP count above the harness bound (4096)"] += 1
            self.oracle.restore(mode, {a + k for a, d in patches for k in range(len(d))})
            return
        err, out, fl, umem, ints, outs, uwrites = self.oracle.run(st, n)
        touched = s.writes | uwrites | {(a + k) & 0xFFFFFFFF for a, d in patches for k in range(len(d))}
        code_span = {(code_lin + k) & 0xFFFFFFFF for k in range(len(code))}
        if code_span & (s.writes | uwrites):
            self.skipped["writes its own code"] += 1
            self.oracle.restore(mode, touched)
            return
        pages = {a >> 12 for a in code_span}
        if out["eip"] == ip and not ints and "trap" not in out and any(a >> 12 in pages for a in s.writes):
            self.skipped["oracle: store into its code's page restarts it"] += 1
            self.oracle.restore(mode, touched)
            return
        why = oracle_deviation(first, cache, regs) if n == 1 else None
        if trap is not None and not ints and "null selector" in getattr(s, "trap_why", ""):
            why = "an access through a null selector: the IR stops (the CPU's #GP), QEMU does not check"
        if trap is not None and not ints and "RPL" in getattr(s, "trap_why", "") and out["cs"] & 3:
            why = "a return to an outer privilege level: the IR stops (the game runs at CPL 0)"
        if trap is not None and not ints and fl & (1 << 17):
            why = "an IRETD image with VM set: the IR stops, the CPU enters virtual-8086 mode"
        if trap is None and fl & HELD and not why:
            why = "a POPF image with AC or ID set: the 486 model keeps them, the 386 holds them clear"
        if why:
            self.skipped[f"oracle: {why}"] += 1
            self.oracle.restore(mode, touched)
            return
        self.side(label, code, mode, n, st, s, mem, first, exit_vec, trap,
                  (err, out, fl, umem, ints, outs, uwrites))
        self.oracle.restore(mode, touched)

    def side(self, label, code, mode, n, st, s, mem, first, exit_vec, trap, uc) -> None:
        """Compare the IR's run (s, mem) with Unicorn's (uc); tests/m68k_386.py compares
        the generated 68020 code instead."""
        err, out, fl, umem, ints, outs, uwrites = uc
        regs, ip = st["regs"], st["ip"]
        diffs = []
        if err:
            diffs.append(f"unicorn error {err}")
        if trap is not None:
            # a stop: Unicorn must raise an exception or single-step at the same instruction
            uc_at = out.get("trap", out["eip"] if ints and ints[0] in EXCEPTIONS else None)
            if uc_at != trap:
                diffs.append(f"trap ir={trap:x} uc={ints} eip={out['eip']:x}")
            self.count[label] += 1
            if diffs:
                self.bad.append(f"{label} {code.hex()} ip={ip:x}: {'; '.join(diffs)}")
            return
        if "trap" in out:
            diffs.append(f"uc single-steps at {out['trap']:x}, ir does not")
        # The reference (DOSBox-X) never writes a descriptor's accessed bit, as the 386
        # does: the IR follows the reference and Unicorn's own write is not compared.
        if s.regs["gdtb"] == GDT_AT:
            for sel in DESCRIPTORS:
                v = s.load_lin(GDT_AT + sel + 5, 8)
                if v == GDT[sel + 5] | 1 != GDT[sel + 5]:
                    diffs.append(f"descriptor {sel:02x}: accessed bit set ({v:02x})")
        for r in R32 + SREGS + ("cr0", "gdtb", "gdtl", "idtb", "idtl"):
            if s.regs[r] != out[r]:
                diffs.append(f"{r} ir={s.regs[r]:x} uc={out[r]:x}")
        if s.ip != out["eip"]:
            diffs.append(f"eip ir={s.ip:x} uc={out['eip']:x}")
        for f in FLAGS:
            if f not in s.undef and s.flags[f] != fl >> FLAG_BIT[f] & 1:
                diffs.append(f"{f} ir={s.flags[f]} uc={fl >> FLAG_BIT[f] & 1}")
        if (s.regs["flagsx"] >> 12) & 7 != (fl >> 12) & 7:
            diffs.append(f"flags[14:12] ir={s.regs['flagsx'] >> 12 & 7} uc={fl >> 12 & 7}")
        if fl & HELD:
            diffs.append(f"uc eflags {fl:x}: AC or ID set")
        for a in sorted(s.writes | uwrites):
            uv = umem.get(a)
            if uv is None:
                uv = self.oracle.peek(a)
            if a in s.accessed and uv == mem[a] | 1 and not mem[a] & 1:
                uv = mem[a]          # the 386's accessed-bit write: the reference makes none
            if mem[a] != uv:
                diffs.append(f"mem {a:08x} ir={mem[a]:02x} uc={uv:02x}")
                break
        if [exit_vec] != (ints[:1] or [None]):
            diffs.append(f"interrupt ir={exit_vec} uc={ints}")
        if s.outs != outs:
            diffs.append(f"out ir={s.outs} uc={outs}")
        self.count[label] += 1
        if diffs:
            rs = " ".join(f"{k}={v:x}" for k, v in regs.items())
            fs = "".join(f for f in FLAGS if st["flags"][f])
            self.bad.append(f"{label} {code.hex()} {mode} ip={ip:x} [{rs} {fs}]: {'; '.join(diffs[:6])}")


def form_key(n, mode: str) -> tuple:
    def kind(o):
        if isinstance(o, Reg):
            return ("r", o.width, o.name if o.name in ("cl", "dx", "al", "ax", "eax", "cr0") or
                    o.name in SREGS else "")
        if isinstance(o, Mem):
            return ("m", o.width, o.asize, bool(o.base), o.base in ("esp", "ebp", "bp"), bool(o.index),
                    o.scale, bool(o.disp), o.override, o.seg if o.override else "")
        if isinstance(o, Imm):
            return ("i", o.width)
        return (type(o).__name__,)
    return (mode, n.op, n.width, n.osize, n.asize, n.cc, n.rep, n.seg is not None,
            tuple(kind(o) for o in n.operands))


MODES = {1: "real", 2: "pm16", 4: "pm32"}


def map_insns() -> list[tuple[str, str, int, bytes, object]]:
    """(unit, mode, ip, bytes from that start, Insn) of every decoded start of the P2 map
    (tmp/map/COMANCHE.EXE.cls and modes.bin, stub.cls; make map)."""
    import root_model as R
    import sweep as S
    import comanche_model as M
    out = []
    root = R.root().data
    stub, _ = S.stub_unit(M.REF)
    cls = (MAP / f"{M.ROOT}.cls").read_bytes()
    modes = (MAP / "modes.bin").read_bytes()
    for name, data, cl, md in ((M.ROOT, root, cls, modes), ("stub", stub.data, (MAP / "stub.cls").read_bytes(), None)):
        for off, c in enumerate(cl):
            if c not in (1, 3):
                continue
            mode = MODES[md[off]] if md else "real"
            base = 0x1800 if mode == "pm32" else 0
            bits = 32 if mode == "pm32" else 16
            ip = off - base
            if mode == "real" and name == M.ROOT:
                ip = off & 0xFFFF       # the root's real-mode code runs at CS = load + 0
            raw = bytes(data[off:off + 16])
            n = decode(raw + bytes(16), ip, 0, bits)
            out.append((name, mode, off, raw[:n.size], n))
    return out


TRANSFERS = ("jmp", "jmpf", "jcc", "call", "callf", "ret", "retf", "iret", "int", "loop", "loope",
             "loopne", "jcxz", "hlt", "into", "int3")


def space_bytes(r: random.Random, mode: str) -> list[bytes]:
    """Random encodings of every first opcode byte (and 0Fh second byte), prefixed."""
    out = []
    firsts = [b for b in range(256) if b not in (0x26, 0x2E, 0x36, 0x3E, 0x64, 0x65, 0x66, 0x67,
                                                  0xF0, 0xF2, 0xF3, 0xF4)]
    for b in firsts:
        for second in (range(256) if b == 0x0F else (None,)):
            head = bytes([b]) if second is None else bytes([b, second])
            out.append(head)
    return out


def boundary(h: Harness) -> None:
    """Edge cases random states miss; label b:<what>."""
    rng = h.rng
    M32, M16 = ("pm32", b""), ("real", b"\x66")     # a 32-bit operation in each code size

    def c(code, what, mode, n=1, **ov):
        h.case(code, f"b:{what}", mode, n=n, overrides=ov or None)

    # Far transfers to conforming code: DPL 3 faults at CPL 0, DPL 0 does not.
    for mode in ("pm16", "pm32"):
        for sel in (0x48, 0x50):
            far = (0x1234).to_bytes(2 if mode == "pm16" else 4, "little") + sel.to_bytes(2, "little")
            c(b"\xea" + far, "jmpf-conforming", mode)
            c(b"\x9a" + far, "callf-conforming", mode, regs={"ss": 0x08})
    # Shifts and rotates by CL at 32 bits: every op, counts around 32.
    for mode, pre in (M32, M16, ("pm16", b"\x66")):
        for op in (0, 1, 2, 3, 4, 5, 7):
            for cnt in (0, 1, 2, 15, 16, 17, 30, 31, 32, 33, 63, 255):
                for v in (0x80000001, 0x7FFFFFFF, 1, 0xFFFFFFFF):
                    c(pre + bytes((0xD3, 0xC0 | op << 3)), "shift32-cl", mode,
                      regs={"ecx": cnt | rng.randrange(1 << 24) << 8, "eax": v})
            c(pre + bytes((0xC1, 0xC0 | op << 3, 32)), "shift32-imm32", mode)
            c(pre + bytes((0xC1, 0xC0 | op << 3, 33)), "shift32-imm33", mode)
    # shld by an immediate and by CL.
    for mode, pre in (M32, ("real", b"\x66")):
        for cnt in (0, 1, 2, 16, 31, 32, 33, 63):
            for x, y in ((0x80000000, 0xFFFFFFFF), (0x12345678, 0x9ABCDEF0), (0, 0x80000000),
                         (0x00010000, 0), (0xFFFFFFFF, 0x12345678)):   # the last bit out set
                c(pre + bytes((0x0F, 0xA4, 0xD8, cnt)), "shld-imm", mode, regs={"eax": x, "ebx": y})
                c(pre + bytes((0x0F, 0xA5, 0xD8)), "shld-cl", mode, regs={"eax": x, "ebx": y, "ecx": cnt})
    # Divides: zero, overflow, the most negative quotient.
    for mode, pre in (M32, M16):
        for edx, eax, ebx in ((0, 5, 0), (1, 0, 1), (0xFFFFFFFF, 0x80000000, 0xFFFFFFFF),
                              (0xFFFFFFFF, 0x80000000, 1), (0, 0x80000000, 0xFFFFFFFF),
                              (0x7FFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF), (0x3FFFFFFF, 0xFFFFFFFF, 0x80000000),
                              (0xC0000000, 0, 0x80000000), (0, 0xFFFFFFFF, 0xFFFFFFFF), (5, 7, 6)):
            for op in (6, 7):
                c(pre + bytes((0xF7, 0xC0 | op << 3 | 3)), "div32", mode, regs={"edx": edx, "eax": eax, "ebx": ebx})
            for op in (4, 5):
                c(pre + bytes((0xF7, 0xC0 | op << 3 | 3)), "mul32", mode, regs={"edx": edx, "eax": eax, "ebx": ebx})
            for imm in (b"\x6b\xc3\x80", b"\x6b\xc3\x7f", b"\x69\xc3\x00\x00\x00\x80", b"\x69\xc3\xff\xff\xff\x7f"):
                c(pre + imm, "imul3-32", mode, regs={"ebx": ebx})
        # 8-bit divides: a quotient out of the byte's range but within 16 bits faults
        for ax, bl in ((0x0100, 1), (0x0080, 1), (0xFF7F, 1), (0x0080, 0xFF), (0x7FFF, 0x80),
                       (0xFF80, 0xFF), (0x00FF, 1), (0x0105, 2), (0xFF81, 0xFF)):
            for op in (6, 7):
                c(pre + bytes((0xF6, 0xC3 | op << 3)), "div8", mode, regs={"eax": ax, "ebx": bl})
    # A data segment whose base has a top byte, read through.
    c(b"\x8e\xd8\x8b\x03", "sreg-high-base", "pm32", n=2,
      regs={"eax": HIGH_BASE, "ebx": LOAD + 0x1800}, mem=[(0x01000000 + LOAD + 0x1800, bytes.fromhex("78563412"))])
    # Extensions.
    for mode in ("pm32", "real"):
        for v in (0x7F, 0x80, 0xFF, 0x7FFF, 0x8000, 0xFFFF):
            for code in (b"\x0f\xb6\xc3", b"\x0f\xbe\xc3", b"\x0f\xb7\xc3", b"\x0f\xbf\xc3",
                         b"\x66\x0f\xb6\xc3", b"\x66\x0f\xbe\xc3", b"\x98", b"\x99", b"\x66\x98", b"\x66\x99"):
                c(code, "extend", mode, regs={"ebx": v | 0xA5A50000, "eax": v << 16 | v})
    # setcc and jcc rel16/rel32 over the condition bits.
    for cc in range(16):
        for bits in range(32):
            flags = {f: bits >> k & 1 for k, f in enumerate(("CF", "PF", "ZF", "SF", "OF"))}
            c(bytes((0x0F, 0x90 + cc, 0xC0)), "setcc", "pm32", flags=flags)
            if bits % 4 == 0:
                c(bytes((0x0F, 0x80 + cc)) + (0x10).to_bytes(4, "little"), "jcc32", "pm32", flags=flags)
                c(bytes((0x0F, 0x80 + cc)) + (0x8000).to_bytes(2, "little"), "jcc16", "real", flags=flags)
        for ip in (0, 0xFFFFFFF0):
            c(bytes((0x0F, 0x80 + cc)) + (0x7FFFFFF0).to_bytes(4, "little"), "jcc32-wrap", "pm32", ip=ip,
              flags={"CF": 1, "ZF": 1, "SF": 1, "OF": 0, "PF": 1})
    # REP strings: counts 0..3, both directions, 16-bit addressing in 32-bit code.
    for mode, pre in (("pm32", b""), ("pm32", b"\x67"), ("real", b"\x67"), ("real", b"\x66")):
        for op in (0xA4, 0xA5, 0xAA, 0xAB, 0xAC, 0xAD, 0xAE, 0xA6, 0x6E):
            for rep in (b"\xf3", b"\xf2"):
                if rep == b"\xf2" and op not in (0xAE, 0xA6):
                    continue
                a16 = (mode == "real") != (pre == b"\x67")
                for cnt in (0, 1, 2, 3) + ((0x10000, 0x10001, 0xFFFF0002) if a16 else (0x10,)):
                    for df in (0, 1):
                        c(rep + pre + bytes((op,)), "rep", mode, regs={"ecx": cnt}, flags={"DF": df})
    # loop, loope, loopne, jecxz at both address sizes.
    for mode, pre in (("pm32", b""), ("pm32", b"\x67"), ("real", b""), ("real", b"\x67")):
        for op in (0xE0, 0xE1, 0xE2, 0xE3):
            for cnt in (0, 1, 2, 0x10000, 0x10001, 0xFFFFFFFF):
                for z in (0, 1):
                    c(pre + bytes((op, 0xFC)), "loop", mode, regs={"ecx": cnt}, flags={"ZF": z})
    # Stacks: 16- and 32-bit stacks under 16- and 32-bit code, wraps, (e)sp itself.
    for mode, ss in (("pm32", 0x08), ("pm32", 0x18), ("pm16", 0x08), ("pm16", 0x18), ("real", None)):
        for esp in (0, 2, 4, 0xFFFE, 0xFFFF0000, 0x00010002, 0xFFFFFFFC):
            regs = {"esp": esp} if ss is None else {"esp": esp, "ss": ss}
            for code in (b"\x50", b"\x66\x50", b"\x58", b"\x66\x58", b"\x54", b"\x66\x54", b"\x5c", b"\x66\x5c",
                         b"\x8f\x04\x24", b"\xff\x34\x24", b"\x0f\xa0", b"\x0f\xa9", b"\x66\x0f\xa0", b"\x1e",
                         b"\x9c", b"\x66\x9c", b"\x9d", b"\x66\x9d", b"\x68\x78\x56\x34\x12", b"\x6a\x80",
                         b"\xc3", b"\x66\xc3", b"\xc2\x04\x00", b"\xe8\x00\x00\x00\x00", b"\x66\xe8\x00\x00",
                         b"\xc9", b"\x66\xc9"):
                bits = 32 if mode == "pm32" else 16
                try:
                    if decode(code + bytes(8), 0, 0, bits).size != len(code):
                        continue
                except DecodeError:
                    continue
                c(code, "stack", mode, regs=regs)
    # Segment register loads: every selector form in protected mode, then an access.
    for mode in ("pm32", "pm16"):
        for sel in list(range(0, 0x48, 8)) + [0x0B, 0x0C, 0x13, 0x29, 0x3B, 0xFFF8]:
            for code in (b"\x8e\xd8", b"\x8e\xc0", b"\x8e\xe0", b"\x8e\xe8", b"\x8e\xd0", b"\x66\x8e\xd8"):
                c(code, "sreg", mode, regs={"eax": 0x12340000 | sel})
            c(b"\x8e\xd8\x8b\x00", "sreg-access", mode, n=2, regs={"eax": sel})
            c(b"\x1f", "pop-sreg", mode, mem=[(lambda st, ca: (ca["ss"][0] + (st["regs"]["esp"] if ca["ss"][1]
                                                                             else st["regs"]["esp"] & 0xFFFF)) & 0xFFFFFFFF,
                                                sel.to_bytes(2, "little"))])
    # A segment register load, then an access through it: every register, both machines.
    for mode in ("real", "pm16", "pm32"):
        for r, pre in ((0, b"\x26"), (2, b"\x36"), (3, b"\x3e"), (4, b"\x64"), (5, b"\x65")):
            for k in range(4):
                sel = rng.randrange(0x10000) if mode == "real" else rng.choice(DATA_SELS)
                acc = b"\x8b\x07" if mode != "pm32" else b"\x8b\x03"
                c(bytes((0x8E, 0xC0 | r << 3)) + pre + acc, "sreg-then-access", mode, n=2,
                  regs={"eax": sel, "ebx": rng.randrange(0x10000)})
        for op in (b"\xc4", b"\xc5"):
            c(op + (b"\x07" if mode != "pm32" else b"\x03") + (b"\x26" if op == b"\xc4" else b"\x3e") +
              (b"\x8b\x0e\x10\x00" if mode != "pm32" else b"\x8b\x0d\x10\x00\x00\x00"), "les-then-access",
              mode, n=2, mem=[(lambda st, ca: (ca["ds"][0] + (st["regs"]["ebx"] & (0xFFFF if mode != "pm32"
                                                                                    else 0xFFFFFFFF))) & 0xFFFFFFFF,
                               (0x1234).to_bytes(4 if mode == "pm32" else 2, "little") +
                               rng.choice(DATA_SELS).to_bytes(2, "little"))])
    # Far transfers in protected mode: valid, data, null and undefined selectors.
    for mode in ("pm32", "pm16"):
        for sel in (0x10, 0x20, 0x08, 0x00, 0x48, 0x23):
            c(b"\xea" + ((0x1234).to_bytes(4, "little") if mode == "pm32" else (0x1234).to_bytes(2, "little"))
              + sel.to_bytes(2, "little"), "jmpf", mode)
            c(b"\x9a" + ((0x1234).to_bytes(4, "little") if mode == "pm32" else (0x1234).to_bytes(2, "little"))
              + sel.to_bytes(2, "little"), "callf", mode)
        for code in (b"\xcb", b"\x66\xcb", b"\xcf", b"\x66\xcf", b"\xca\x08\x00"):
            for k in range(6):
                c(code, "far-return", mode)
        c(b"\xcf", "iret-nt", mode, regs={"flagsx": 0x4000})
    # Descriptor-table and control registers.
    for mode in ("real", "pm16", "pm32"):
        for code in (b"\x0f\x01\x00", b"\x0f\x01\x08", b"\x0f\x01\x10", b"\x0f\x01\x18",
                     b"\x66\x0f\x01\x00", b"\x66\x0f\x01\x10", b"\x0f\x20\xc0", b"\x0f\x06"):
            c(code, "tables", mode, regs={"eax": 0x1000, "cr0": 0x18 | (mode != "real")})
        for v in (0, 1, 0x10, 0x11, 0x1B, 0x8, 0x50000, 0x20):
            c(b"\x0f\x22\xc0", "cr0", mode, regs={"eax": v})
    # A switch to protected mode and a load through the GDT, as the extender does.
    c(bytes.fromhex("0f20c0" "0c01" "0f22c0" "b81800" "8ed8" "8b07"), "enter-pm", "real", n=6)
    c(bytes.fromhex("0f20c0" "6683e0fe" "0f22c0" "b80010" "8ed8" "8b07"), "leave-pm", "pm16", n=6)
    # SIB: every scale with ESP, EBP and no base, no index, negative disp8, disp32.
    for mode, pre in (("pm32", b""), ("real", b"\x67")):
        for mod in (0, 1, 2):
            for base in (0, 4, 5):
                for index in (1, 4):
                    for scale in range(4):
                        sib = scale << 6 | index << 3 | base
                        disp = {0: b"", 1: b"\x80", 2: b"\x00\x00\x00\x80"}[mod]
                        if mod == 0 and base == 5:
                            disp = b"\xfc\xff\xff\xff"
                        for op in (b"\x8b", b"\x8d"):
                            c(pre + op + bytes((mod << 6 | 0 << 3 | 4, sib)) + disp, "sib", mode)
        c(pre + b"\x8b\x05\x00\x00\x00\x80", "disp32", mode)
        c(pre + b"\x8b\x40\xff", "disp8", mode)
    # 16-bit addressing in 32-bit code and the reverse; lea at every size pair.
    for mode in ("pm32", "real"):
        for code in (b"\x67\x8b\x07", b"\x67\x8b\x46\xff", b"\x67\x8d\x00", b"\x66\x67\x8d\x00",
                     b"\x66\x8d\x04\x24", b"\x8d\x84\x24\x00\x00\x00\x80", b"\x67\x66\x8b\x46\x02"):
            c(code, "address-size", mode)
    # 32-bit carries and overflows.
    for a, b in ((0x7FFFFFFF, 1), (0x80000000, 0xFFFFFFFF), (0xFFFFFFFF, 1), (0, 0), (0x80000000, 0x80000000)):
        for op in (0x01, 0x11, 0x19, 0x29, 0x39, 0x21, 0x31):
            for cf in (0, 1):
                c(bytes((op, 0xD8)), "alu32", "pm32", regs={"eax": a, "ebx": b}, flags={"CF": cf})
    # Ports at 32 bits, moffs32 with FS and GS, xlat with 32-bit addressing.
    for code in (b"\xed", b"\xef", b"\xe5\x40", b"\xe7\x40", b"\x66\xed", b"\x64\xa1\x17\x04\x00\x00",
                 b"\x65\xa3\x00\x00\x00\x00", b"\x64\xa2\x17\x04\x00\x00", b"\xd7", b"\x67\xd7"):
        c(code, "misc32", "pm32")
        c(code, "misc32", "real")
    # Flags words with every IOPL and NT in real mode; TF set traps.
    for flagsx in (0, 0x1000, 0x3000, 0x4000, 0x7000):
        for code in (b"\x66\x9c", b"\x9c"):
            c(code, "flags-word", "real", regs={"flagsx": flagsx})
    for code in (b"\x66\x9d", b"\x9d"):
        c(code, "popf-tf", "real", mem=[(lambda st, ca: (ca["ss"][0] + (st["regs"]["esp"] & 0xFFFF)) & 0xFFFFFFFF,
                                         bytes((0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0)))])


def run(argv: list[str] | None = None, quiet: bool = False, harness=None) -> Harness:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--states", type=int, default=24, help="random states per form sample")
    ap.add_argument("--space", type=int, default=24, help="random encodings per opcode and mode")
    ap.add_argument("--blocks", type=int, default=20000)
    ap.add_argument("--only", default="", help="comma list of corpora: forms,space,boundary,blocks")
    ap.add_argument("--shard", default="0/1")
    ap.add_argument("--filter", default="", help="only forms and space cases whose op is in this comma list")
    args = ap.parse_args(argv)
    shard, shards = map(int, args.shard.split("/"))
    only = set(args.only.split(",")) if args.only else {"forms", "space", "boundary", "blocks"}
    want = set(args.filter.split(",")) if args.filter else None
    h = (harness or Harness)(args.seed)
    insns = map_insns() if only & {"forms", "blocks"} else []
    if "forms" in only:
        forms = defaultdict(list)
        for name, mode, off, raw, n in insns:
            if n.op != "hlt":
                forms[form_key(n, mode)].append((raw, n.ip))
        for index, key in enumerate(sorted(forms, key=str)):
            if index % shards != shard or (want and key[1] not in want):
                continue
            samples = forms[key]
            for raw, ip in h.rng.sample(samples, min(4, len(samples))):
                for _ in range(args.states):
                    h.case(raw, f"f:{key[0]}:{key[1]}{key[2] or ''}", key[0])
        if not quiet:
            print(f"forms {len(forms)}")
    if "space" in only:
        heads = space_bytes(h.rng, "")
        for mode in ("real", "pm16", "pm32"):
            bits = 32 if mode == "pm32" else 16
            for index, head in enumerate(heads):
                if index % shards != shard:
                    continue
                for k in range(args.space):
                    pre = h.rng.choice((b"", b"", b"\x66", b"\x67", b"\x66\x67", b"\x64", b"\x65",
                                        b"\x26", b"\xf3"))
                    raw = pre + head + bytes(h.rng.randrange(256) for _ in range(10))
                    try:
                        n = decode(raw, 0, 0, bits)
                    except DecodeError:
                        continue
                    if n.op == "hlt" or (want and n.op not in want):
                        continue
                    h.case(raw[:n.size], f"s:{mode}:{n.op}{n.width or ''}", mode)
    if "boundary" in only and shard == 0:
        boundary(h)
    if "blocks" in only:
        by = {(name, off): (mode, raw, n) for name, mode, off, raw, n in insns}
        starts = sorted(by)
        for index in range(args.blocks):
            if index % shards != shard:
                continue
            name, off = h.rng.choice(starts)
            mode0 = by[(name, off)][0]
            want_n = h.rng.randrange(2, 9)
            run_, k, code = [], off, b""
            while len(run_) < want_n and (name, k) in by and by[(name, k)][0] == mode0:
                mode, raw, n = by[(name, k)]
                run_.append(n)
                code += raw
                if n.op in TRANSFERS or (n.op == "mov" and any(isinstance(o, Reg) and o.name == "cr0"
                                                                for o in n.operands[:1])):
                    break
                k += n.size
            if len(run_) < 2 or any(n.op == "hlt" for n in run_):
                continue
            h.case(code, "blocks", mode0, n=len(run_), overrides={"ip": run_[0].ip}, block=True)
    return h


def main() -> int:
    h = run()
    total = sum(h.count.values())
    groups = Counter()
    for k, v in h.count.items():
        groups[k.split(":")[0]] += v
    print("cases", total, dict(groups))
    if h.skipped:
        print("not compared:", dict(h.skipped))
    if h.undefined:
        print("undefined-flag reads:", dict(h.undefined))
    for b in h.bad[:40]:
        print(b)
    print(f"{len(h.bad)} mismatches")
    return 1 if h.bad or total == 0 else 0


if __name__ == "__main__":
    sys.exit(main())
