#!/usr/bin/env python3
"""The 68020 lowering of the 386 forms against Unicorn x86 (gate 4): the original bytes on
Unicorn x86 (tests/x86_386.py, the oracle) against the lowered 68020 code on Unicorn's
68020, little-endian guest RAM.

Written for this project after tests/m68k_diff.py (X-Wing's): the same corpora and states
as tests/x86_386.py (forms, space, boundary, blocks), each case lowered in test mode
(translator/lower386.py lower_run: every transfer leaves through a stub that reports EIP;
every flag live at the end), assembled with vasm in batches and run on the 68020 core over
the same guest memory: a6 = GUEST, guest linear L at host GUEST + L, pages mapped on first
touch with the case's background; the selectors' bases in the state block and a1-a3 as
the x86 side caches them. The 68k side never sees the x86 results; the IR only supplies
the undefined-flag mask, the reference's values of the flags the 386 leaves undefined
(DOSBox-X's, translator/ir.py REF_KEPT) and the trap cases.

Compared: the eight 32-bit registers, the six selectors, EIP, CR0, GDTR, IDTR, the flags
the 386 defines (with Unicorn) and those it does not (with the reference), FLAGS bits 12-14, every byte either side wrote, the OUT sequence, the interrupt or
fault, and a trap (the IR's stops: rt_trap at the instruction Unicorn raises at). Not
compared, counted: a case touching the harness's own memory (its code, stubs, stack or
state block, at linear GUEST-relative addresses), a block whose stack size changes before
its last instruction, and forms the map does not hold (LowerError: the lowering raises).
"""

from __future__ import annotations

import atexit
import os
import random
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import uc as U  # noqa: E402
import x86_386 as X  # noqa: E402
from x86_diff import port_value  # noqa: E402
from translator import lower386 as L  # noqa: E402
from translator.decode import Reg  # noqa: E402
from translator import interp as I  # noqa: E402
from translator.interp import Sparse  # noqa: E402
from translator.ir import FLAG_BIT, FLAGS  # noqa: E402
from translator.support386 import HELPERS, equates  # noqa: E402

VASM = Path(os.environ.get("VASM") or Path.home() / ".local/vasmm68k_mot")
GUEST = 0x80000000           # a6: linear L at host GUEST + L
HARNESS = (0x00300000, 0x01000000)   # host: stubs, native stack, code
STUB, STACK, CODE = 0x00300000, 0x00380000, 0x00400000
STATE_PAGE = GUEST - 0x1000
# exits (the program mode's runtime stops among them: tests/m68k_prog386.py), then ports
STUBS = ("T_JUMP", "T_CALL", "T_RET", "T_FAR", "T_INT", "T_FAULT", "T_HALT", "T_END", "T_LEADER", "rt_trap",
         "rt_ret_mismatch", "rt_ret_stop", "rt_poll", "rt_unmapped",
         "rt_in8", "rt_in16", "rt_in32", "rt_out8", "rt_out16", "rt_out32")
STUB_AT = {n: STUB + 4 * k for k, n in enumerate(STUBS)}
PORT = ("rt_in", "rt_out")
EXITS = {STUB_AT[n]: n for n in STUBS if not n.startswith(PORT)}
M68 = {"eax": "d0", "ecx": "d1", "edx": "d2", "ebx": "d3", "esp": "d4", "ebp": "d5",
       "esi": "a4", "edi": "a5"}
BATCH = 1500
SEGA = {"es": "a1", "ss": "a2", "ds": "a3"}


def lin(host: int) -> int:
    return (host - GUEST) & 0xFFFFFFFF


def host(linear: int) -> int:
    return (GUEST + linear) & 0xFFFFFFFF


HARNESS_LIN = [(lin(HARNESS[0]), lin(HARNESS[1])), (lin(STATE_PAGE), lin(STATE_PAGE) + 0x1000)]


def in_harness(a: int) -> bool:
    return any(lo <= a < hi for lo, hi in HARNESS_LIN)


def assemble(src: str, out: Path) -> bytes:
    s = out.with_suffix(".s")
    s.write_text(src)
    r = subprocess.run([str(VASM), "-quiet", "-m68020", "-Fbin", "-o", str(out), str(s)],
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"vasm failed ({s}):\n{r.stdout}{r.stderr}"[:4000])
    return out.read_bytes()


class Tracked(Sparse):
    """The IR's memory, recording the addresses it reads."""

    def __init__(self, bg):
        super().__init__(bg)
        self.reads = set()

    def __getitem__(self, k):
        if isinstance(k, slice):
            self.reads.update(a & 0xFFFFFFFF for a in range(k.start, k.stop))
        else:
            self.reads.add(k & 0xFFFFFFFF)
        return super().__getitem__(k)


class M68k:
    """Unicorn 68020 with the harness at HARNESS and guest memory mapped on first touch."""

    def __init__(self, bg: X.Background):
        self.bg = bg
        self.open()

    def open(self) -> None:
        e = self.e = U.Engine(U.ARCH_M68K, U.MODE_BIG_ENDIAN, U.CPU_M68K_M68020)
        e.map(HARNESS[0], HARNESS[1] - HARNESS[0])
        e.map(STATE_PAGE, 0x1000)
        stub = bytearray()
        for _ in STUBS:
            stub += bytes.fromhex("4e714e75")          # nop; rts
        e.write(STUB, bytes(stub))
        self.pages = set()
        self.image = None

        @U.MEM_CB
        def unmapped(h, kind, addr, size, value, user):
            for page in {addr & ~0xFFF, (addr + max(size, 1) - 1) & ~0xFFF}:
                page &= 0xFFFFFFFF
                if page in self.pages or HARNESS[0] <= page < HARNESS[1] or page == STATE_PAGE:
                    continue
                self.e.map(page, 0x1000)
                self.e.write(page, self.bg.span(lin(page), 0x1000))
                self.pages.add(page)
            return True

        @U.MEM_CB
        def write(h, kind, addr, size, value, user):
            for a in range(addr, addr + size):
                a &= 0xFFFFFFFF
                if not (HARNESS[0] <= a < HARNESS[1] or STATE_PAGE <= a < STATE_PAGE + 0x1000):
                    self.writes.add(lin(a))
            return True

        @U.CODE_CB
        def code(h, addr, size, user):
            n = EXITS.get(addr)
            if n:
                self.stop = n
                U.uc.uc_emu_stop(h)
                return
            if addr in self.ports:
                name = self.ports[addr]
                w = int(name.rstrip("0123456789")[-0:] and name[len(name.rstrip("0123456789")):])
                port = self.r("d6") & 0xFFFF
                if name.startswith("rt_in"):
                    v = port_value(port, w // 8) if w < 32 else port_value(port, 2) * 0x10001
                    self.e.reg_write(U.M68K["d7"], v)
                else:
                    self.outs.append((port, w, self.r("d7") & ((1 << w) - 1)))

        e.hook(X.HOOK_MEM_UNMAPPED, unmapped)
        e.hook(U.HOOK_MEM_WRITE, write)
        e.hook_range(U.HOOK_CODE, code, STUB, STUB + 4 * len(STUBS))
        self.ports = {STUB_AT[n]: n for n in STUBS if n.startswith(PORT)}
        self.callbacks = (unmapped, write, code)

    def r(self, name: str) -> int:
        return self.e.reg_read(U.M68K[name])

    def load(self, image: bytes) -> None:
        if len(self.pages) > 2048:
            U.uc.uc_close(self.e.h)
            self.open()
        self.e.write(CODE, image)
        self.e.flush()

    def gwrite(self, a: int, data: bytes) -> None:
        h = host(a)
        for page in range(h & ~0xFFF, h + len(data), 0x1000):
            page &= 0xFFFFFFFF
            if page not in self.pages and not (HARNESS[0] <= page < HARNESS[1]) and page != STATE_PAGE:
                self.e.map(page, 0x1000)
                self.e.write(page, self.bg.span(lin(page), 0x1000))
                self.pages.add(page)
        self.e.write(h, bytes(data))

    def gread(self, a: int) -> int:
        h = host(a)
        if (h & ~0xFFF) not in self.pages:
            return self.bg(a)
        return self.e.read(h, 1)[0]

    def run(self, entry: int, st: dict, cache: dict, rng: random.Random):
        regs, flags = st["regs"], st["flags"]
        e = self.e
        for a, data in st["patches"]:
            self.gwrite(a, data)
        for r, m in M68.items():
            e.reg_write(U.M68K[m], regs[r])
        for j in ("d6", "d7", "a0"):
            e.reg_write(U.M68K[j], rng.randrange(1 << 32))
        e.reg_write(U.M68K["a6"], GUEST)
        state = bytearray(L.STATE_SIZE)

        def put(name, value, n):
            off = L.STATE_SIZE + L.STATE[name]
            state[off:off + n] = (value & ((1 << 8 * n) - 1)).to_bytes(n, "big")

        image = flags["CF"] | flags["OF"] << 1 | flags["ZF"] << 2 | flags["SF"] << 3
        put("G_FL", image | rng.randrange(2) << 4, 2)          # X: not guest state
        put("G_PF", 0 if flags["PF"] else 1, 1)
        put("G_AF", flags["AF"] << 4 | rng.randrange(16) & 0xEF, 1)
        put("G_DF", flags["DF"], 1)
        put("G_IF", flags["IF"], 1)
        put("G_TF", flags["TF"], 1)
        put("G_FX", regs["flagsx"], 2)
        put("G_CR0", regs["cr0"], 4)
        put("G_GDTB", regs["gdtb"], 4)
        put("G_GDTL", regs["gdtl"], 2)
        put("G_IDTB", regs["idtb"], 4)
        put("G_IDTL", regs["idtl"], 2)
        for s in L.SREGS:
            base, big = cache[s]
            put(L.SEL[s], regs[s], 2)
            put(L.HOST[s], host(base), 4)
            put(L.SIZE[s], big, 1)
            if s in SEGA:
                e.reg_write(U.M68K[SEGA[s]], host(base))
        e.write(GUEST - L.STATE_SIZE, bytes(state))
        e.reg_write(U.M68K["sr"], 0)
        e.reg_write(U.M68K["a7"], STACK + 0x7000)
        e.write(STACK + 0x7000, STUB_AT["T_RET"].to_bytes(4, "big"))   # a program's rts
        self.writes, self.outs, self.stop = set(), [], None
        err = e.start(entry, 0xFFFFFFFF, timeout_us=2_000_000)
        st2 = e.read(GUEST - L.STATE_SIZE, L.STATE_SIZE)

        def get(name, n):
            off = L.STATE_SIZE + L.STATE[name]
            return int.from_bytes(st2[off:off + n], "big")

        out = {r: self.r(m) & 0xFFFFFFFF for r, m in M68.items()}
        for s in L.SREGS:
            out[s] = get(L.SEL[s], 2)
        out["cr0"] = get("G_CR0", 4)
        out["gdtb"], out["gdtl"] = get("G_GDTB", 4), get("G_GDTL", 2)
        out["idtb"], out["idtl"] = get("G_IDTB", 4), get("G_IDTL", 2)
        fl = get("G_FL", 2) & 0xFF
        f = {"CF": fl & 1, "OF": fl >> 1 & 1, "ZF": fl >> 2 & 1, "SF": fl >> 3 & 1,
             "PF": int(bin(get("G_PF", 1)).count("1") % 2 == 0), "AF": get("G_AF", 1) >> 4 & 1,
             "DF": get("G_DF", 1), "IF": get("G_IF", 1), "TF": get("G_TF", 1)}
        info = {"stop": self.stop, "err": err, "d7": self.r("d7") & 0xFFFFFFFF, "a0": self.r("a0"),
                "d6": self.r("d6") & 0xFFFFFFFF, "eip_trap": get("G_EIP", 4),
                "fx": get("G_FX", 2), "timeout": e.timed_out(),
                "if0": flags["IF"], "irq": get("G_IRQ", 1)}
        return out, f, info

    def restore(self, addrs) -> None:
        for a in addrs:
            h = host(a)
            if (h & ~0xFFF) in self.pages:
                self.e.write(h, bytes([self.bg(a)]))


class Harness(X.Harness):
    def __init__(self, seed: int):
        super().__init__(seed)
        self.m = M68k(self.bg)
        self.pending: list = []
        self.lowered = Counter()
        self.unlowered = Counter()
        self.tmp = Path(tempfile.mkdtemp(prefix="m68k-386-", dir=X.REPO / "tmp"))
        if not os.environ.get("COM_KEEP_68K"):     # a failing batch's files stay only on request
            atexit.register(shutil.rmtree, self.tmp, True)
        self.nbatch = 0
        self.m68rng = random.Random(seed ^ 0x68020)
        self.extra: list[str] = []        # more equates (program mode: the runtime's names)

    def memory(self):
        self.ir_mem = Tracked(self.bg)
        return self.ir_mem

    def side(self, label, code, mode, n, st, s, mem, first, exit_vec, trap, uc) -> None:
        err, out, fl, umem, ints, outs, uwrites = uc
        touched = self.ir_mem.reads | s.writes | set(uwrites)
        touched |= {(a + k) & 0xFFFFFFFF for a, d in st["patches"] for k in range(len(d))}
        if any(in_harness(a) for a in touched):
            self.skipped["touches the 68k harness's memory"] += 1
            return
        ip = st["ip"]
        insns = X.insns_of(code, ip & (0xFFFFFFFF if mode == "pm32" else 0xFFFF), mode)[:n]
        if len(insns) < n:
            self.skipped["undecodable tail"] += 1
            return
        stack = 32 if self.cache(st)["ss"][1] else 16
        if any(loads_ss(i) for i in insns[:-1]):
            self.skipped["a block whose stack size may change before its end"] += 1
            return
        tag = f"c{len(self.pending)}"
        try:
            lines, cold = L.lower_run(insns, tag, stack, stats=self.lowered)
        except L.LowerError as e:
            self.unlowered[f"{insns[0].op}: {e}"[:90]] += 1
            return
        end = insns[-1].next_ip
        text = [f"{tag}:"] + lines + [f"{tag}_end:", f"\tmove.l #{L.hx(end)},d7", "\tjmp T_END"] + cold
        expect = {"regs": {k: out[k] for k in X.R32 + X.SREGS + ("cr0", "gdtb", "gdtl", "idtb", "idtl")},
                  "eip": out["eip"], "fl": fl, "undef": set(s.undef), "umem": dict(umem),
                  # where the 386 leaves a flag undefined, the reference's value (the IR's)
                  "ref": {x: s.flags[x] for x in s.undef - s.noref},
                  # loaded descriptors' access bytes: the IR's (the reference sets no accessed bit)
                  "acc": {a: s.load_lin(a, 8) for a in s.accessed},
                  "uwrites": set(uwrites), "ints": list(ints[:1]), "outs": list(outs),
                  "err": err, "trap": trap,
                  # Unicorn's own descriptor writes (the accessed bit) reach no write hook
                  "peek": {a: self.oracle.peek(a) for a in s.writes - set(uwrites)},
                  "uc_trap": out.get("trap", out["eip"] if ints and ints[0] in X.EXCEPTIONS else None),
                  "single_step": "trap" in out,
                  "null_load": any(s.cache[x][0] is I.NULL for x in X.SREGS),
                  # where a null DS, ES, FS or GS may load (the port stops there)
                  "data_loads": {n.ip for n in insns if any(
                      op.op == "sload" and op.args[0] in ("ds", "es", "fs", "gs")
                      for op in L.lift(n, stack))}}
        self.pending.append((label, code, mode, st, self.cache(st), text, expect))
        if len(self.pending) >= BATCH:
            self.flush()

    def flush(self) -> None:
        if not self.pending:
            return
        self.nbatch += 1
        src = [equates()] + [f"{k}\tequ\t${v:x}" for k, v in STUB_AT.items()] + self.extra
        src += [f"\torg\t${CODE:x}", "labels:"] + [f"\tdc.l\tc{k}" for k in range(len(self.pending))]
        for item in self.pending:
            src += item[5]
        src += [HELPERS]
        out = self.tmp / f"batch{self.nbatch}.bin"
        image = assemble("\n".join(src) + "\n", out)
        self.m.load(image)
        addrs = [int.from_bytes(image[4 * k:4 * k + 4], "big") for k in range(len(self.pending))]
        failed = False
        for k, (label, code, mode, st, cache, text, ex) in enumerate(self.pending):
            got, f, info = self.m.run(addrs[k], st, cache, self.m68rng)
            diffs = self.compare(st, ex, got, f, info)
            self.count[label] += 1
            if diffs:
                failed = True
                rs = " ".join(f"{a}={v:x}" for a, v in st["regs"].items())
                fs = "".join(x for x in FLAGS if st["flags"][x])
                self.bad.append(f"{label} {code.hex()} {mode} ip={st['ip']:x} c{k}@b{self.nbatch} "
                                f"[{rs} {fs}]: {'; '.join(diffs[:6])}")
            self.m.restore(self.m.writes | {(a + j) & 0xFFFFFFFF for a, d in st["patches"]
                                            for j in range(len(d))})
        if not failed:
            out.unlink()
            out.with_suffix(".s").unlink()
        self.pending = []

    def compare(self, st, ex, got, f, info) -> list[str]:
        diffs = []
        stop = info["stop"]
        if info["timeout"]:
            return ["68k timed out"]
        if info["err"]:
            return [f"68k unicorn error {info['err']} stop={stop}"]
        if stop == "rt_trap" and ex["null_load"] and info["eip_trap"] in ex["data_loads"]:
            self.skipped["port: a null selector load stops (the CPU stops at the access)"] += 1
            return []
        if ex["trap"] is not None:
            if stop != "rt_trap" or info["eip_trap"] != ex["uc_trap"]:
                diffs.append(f"trap uc={ex['uc_trap']} 68k {stop} at {info['eip_trap']:x}")
            return diffs
        if stop == "rt_trap":
            return [f"68k stops at {info['eip_trap']:x}, uc does not"]
        if ex["err"]:
            diffs.append(f"unicorn x86 error {ex['err']}")
        if ex["single_step"]:
            diffs.append("uc single-steps, the 68k does not")
        for r, v in ex["regs"].items():
            if got[r] != v:
                diffs.append(f"{r} 68k={got[r]:x} uc={v:x}")
        if info["d7"] != ex["eip"]:
            diffs.append(f"eip 68k={info['d7']:x} ({stop}) uc={ex['eip']:x}")
        fl = ex["fl"]
        for x in FLAGS:
            if x in ex["ref"]:
                if f[x] != ex["ref"][x]:
                    diffs.append(f"{x} 68k={f[x]} reference={ex['ref'][x]}")
            elif x not in ex["undef"] and f[x] != fl >> FLAG_BIT[x] & 1:
                diffs.append(f"{x} 68k={f[x]} uc={fl >> FLAG_BIT[x] & 1}")
        if not info["if0"] and f["IF"] and info["irq"] != 1:
            # machine386.c rt_poll_c: with IF clear a poll asks nothing, so whatever sets
            # IF asks again (X-Wing's re-arm, tests/m68k_diff.py irq_diffs)
            diffs.append(f"IF set, G_IRQ not re-armed (G_IRQ {info['irq']})")
        if (info["fx"] >> 12) & 7 != (fl >> 12) & 7:
            diffs.append(f"flags[14:12] 68k={info['fx'] >> 12 & 7} uc={fl >> 12 & 7}")
        vec = info["d6"] & 0xFF if stop in ("T_INT", "T_FAULT") else None
        if [vec] != (ex["ints"] or [None]):
            diffs.append(f"interrupt 68k={vec} ({stop}) uc={ex['ints']}")
        if self.m.outs != ex["outs"]:
            diffs.append(f"out 68k={self.m.outs} uc={ex['outs']}")
        init = None
        for a in sorted(self.m.writes | ex["uwrites"]):
            want = ex["acc"].get(a, ex["umem"].get(a, ex["peek"].get(a)))
            if want is None:
                if init is None:
                    init = Sparse(self.bg)
                    for p, data in st["patches"]:
                        init[p:p + len(data)] = data
                want = init[a]
            have = self.m.gread(a)
            if have != want:
                diffs.append(f"mem {a:08x} 68k={have:02x} uc={want:02x}")
                break
        return diffs


def loads_ss(i) -> bool:
    o = i.operands[0] if i.operands else None
    return i.op in ("mov", "pop") and isinstance(o, Reg) and o.name == "ss"


def main() -> int:
    h = X.run(harness=Harness)
    h.flush()
    total = sum(h.count.values())
    groups = Counter()
    for k, v in h.count.items():
        groups[k.split(":")[0]] += v
    print("cases", total, dict(groups))
    if h.skipped:
        print("not compared:", dict(h.skipped))
    if h.unlowered:
        print("not lowered (forms the map does not hold):", sum(h.unlowered.values()))
        for k, v in h.unlowered.most_common(12):
            print(f"  {v:6} {k}")
    if h.undefined:
        print("undefined-flag reads:", dict(h.undefined))
    stats = {k: v for k, v in h.lowered.items()}
    print("lowering:", dict(sorted(stats.items())))
    kinds = Counter()
    for b in h.bad:
        kinds[b.split(" ")[0] + " " + ";".join(sorted({d.split(" ")[0] for d in b.split(": ", 1)[1].split("; ")}))] += 1
    for k, v in kinds.most_common(40):
        print(f"  {v:5} {k}")
    for b in h.bad[:12]:
        print(b)
    print(f"{len(h.bad)} mismatches")
    return 1 if h.bad or total == 0 else 0


if __name__ == "__main__":
    sys.exit(main())
