#!/usr/bin/env python3
"""Gate 5, the host lockstep: the generated root program and Comanche's runtime
(build/host386/comanche386.elf, `make host386`) on Unicorn's 68020 against a host
reference (`make host-ref`, ref/dosbox/runs/host-<milestone>).

Written for this project after X-Wing's tests/host_run.py (pinned in
manifest/references.tsv): the same lockstep, on the 386 contract.

The run starts at the unpacked entry from the reference's own state there (m01-boot's
entry snapshot: RAM, registers; the LZEXE stub is outside the program). The runtime posts
each of the reference's interrupts at its poll point and visit count and answers each
port read with the reference's value (src/runtime386/replay386.c), and stops at the
first difference. Checked:
- every service event (svc, svc_ret): its vector and the registers AX..DI, BP, SP, DS,
  ES, SS and FLAGS against the reference's service log;
- at each of the milestone's snapshots (its visit counts of the snapshot site): the
  registers and EIP, RAM (all 4 MiB but the VGA window, which DOSBox-X's RAM image does
  not hold as VGA memory; in the FLAGS images the runtime records stale, rt_flag_masks,
  only the bits not recorded), and in graphics modes the VGA planes and the DAC, against
  the reference's snapshot;
- no direct access to the VGA window by generated code (only the runtime's VGA routines
  reach the planes), and the run ends at the last snapshot (a stop or the end of the
  reference's events fails).

Milestones with keys (gate 6): the keys arrive as the reference's IRQ1s and port 60h
reads like any other interrupt and port. The reference counts the first snapshot's
visits from the last key's release, an emulated instant the replay cannot see; the run
counts them from the release's IRQ1 (replay386.c's cursor `irq` past the reference's
last IRQ1 row before the snapshot) and compares at each of the last KEY_SLACK + 1 counts, the
release-to-IRQ1 visits being the difference (printed). A menu's poll loop keeps its
state for many visits, so the first match may come early; later snapshots count exactly
from it, and the second catches a misplaced count (MEASURED: the plant counting from the
last key's make code passes m08-main-menu-0 and fails m08-main-menu-1).
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import re
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uc as U  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
RUNS = REPO / "ref/dosbox/runs"
ELF = REPO / "build/host386/comanche386.elf"
STATE_H = REPO / "build/gen/state386.h"
GAME = REPO / "tmp/dos/configured/COMANCHE"
MILESTONES = REPO / "reference/milestones.csv"
GUEST = 0x01000000          # src/platform/host/host386.c HOST_GUEST
REPLAY = 0x02000000         # ... HOST_REPLAY
STACK_TOP = 0x00f00000
MAP_END = 0x04000000
GUEST_BYTES = 0x400000
SITES = {"entry": 0x9BC, "pm": 0x2D38, "frame": 0x17408, "keys": 0x1A252}
KEY_SLACK = 8               # site visits allowed between a key's release and its IRQ1
CR0_386 = 0x7FFFFFF0        # MEASURED: DOSBox-X's 386 reads CR0 with bits 4-30 set
# --boot (src/runtime386/load386.c): DOSBox-X's own memory at the entry, which the loader
# leaves zero. The game must never read a byte of these it has not written itself; the
# rest of the 4 MiB must equal m01-boot-0 at the loader's end.
DOSBOX_OWN = [
    # DOSBox-X's DOS kernel tables and its shell (PSP 0701h), below the game's environment,
    # but the three MCB headers of its chain to the PSP (load386.c writes them)
    (0x00500, 0x044FF, "DOSBox-X's DOS kernel tables"),
    (0x04510, 0x06FFF, "DOSBox-X's DOS kernel tables"),
    (0x07010, 0x079AF, "DOSBox-X's shell (PSP 0701h)"),
    (0x079C0, 0x07C8F, "DOSBox-X's shell's environment"),
    (0xA0000, 0xBFFFF, "the VGA window (the text screen; generated code never touches it)"),
    (0xC0000, 0xFFFFF, "the VGA BIOS and DOSBox-X's BIOS area"),
    (0x100000, 0x10FFEF, "the HMA (DOS's CP/M entry jump at FFFF:00D0)"),
]


def state_equates() -> dict[str, int]:
    out = {}
    for line in STATE_H.read_text().splitlines():
        if line.startswith("#define "):
            _, name, value = line.split(None, 2)
            out[name] = int(value.strip("()"), 0)
    return out


class Elf:
    """The loadable segments and symbols of a big-endian ELF32."""

    def __init__(self, path: Path):
        d = path.read_bytes()
        self.data = d
        (phoff, shoff) = struct.unpack_from(">II", d, 28)
        phentsize, phnum, shentsize, shnum, shstrndx = struct.unpack_from(">HHHHH", d, 42)
        self.entry = struct.unpack_from(">I", d, 24)[0]
        self.segments = []
        for k in range(phnum):
            t, off, vaddr, _, filesz, memsz = struct.unpack_from(">IIIIII", d, phoff + k * phentsize)
            if t == 1:
                self.segments.append((vaddr, d[off:off + filesz], memsz))
        secs = [struct.unpack_from(">IIIIIIIIII", d, shoff + k * shentsize) for k in range(shnum)]
        self.symbols = {}
        for s in secs:
            if s[1] == 2:                                   # SHT_SYMTAB
                strtab = secs[s[6]]
                for j in range(s[5] // 16):
                    name, value, size, info, other, shndx = struct.unpack_from(">IIIBBH", d, s[4] + j * 16)
                    end = d.index(b"\0", strtab[4] + name)
                    n = d[strtab[4] + name:end].decode()
                    if n:
                        self.symbols[n] = value

    def sym(self, name: str) -> int:
        return self.symbols[name]


class Reference:
    """A host reference run's trace: services, interrupts, port reads, snapshots."""

    def __init__(self, milestone: str):
        self.name = milestone
        self.run = RUNS / f"host-{milestone}"
        self.trace = self.run / "trace"
        if not self.trace.exists():
            raise SystemExit(f"HOST386 FAIL: no host reference {self.run} (make host-ref)")
        self.services, self.irqs, self.snaps = [], [], []
        self.service_offsets: list[int] = []    # each service event's site (its int, or past it)
        self.irq_icounts: list[int] = []        # per interrupt row
        self.snap_icounts: dict[str, int] = {}
        with gzip.open(self.trace / "events.csv.gz", "rt") as f:
            for row in csv.DictReader(f):
                kind = row["kind"]
                if kind in ("svc", "svc_ret") and row["module"] != "-":
                    vec, *kv = row["detail"].split()
                    regs = dict(x.split("=") for x in kv)
                    self.services.append((kind, int(vec, 16), {k: int(v, 16) for k, v in regs.items()},
                                          int(row["icount"])))
                    self.service_offsets.append(int(row["offset"], 16))
                elif kind == "irq":
                    vec, svc, hits = row["detail"].split()
                    self.irqs.append((int(svc[4:]), int(row["offset"], 16), int(hits[5:]), int(vec, 16)))
                    self.irq_icounts.append(int(row["icount"]))
                elif kind == "snapshot":
                    self.snaps.append(row["detail"])
                    self.snap_icounts[row["detail"]] = int(row["icount"])
        self.ports = [(int(r["service"]), int(r["port"], 16), int(r["width"]), int(r["value"], 16),
                       int(r["repeat"])) for r in csv.DictReader((self.trace / "port-reads.csv").open())]
        self.retrace = [(int(r["service"]), int(r["value"]), int(r["repeat"]))
                        for r in csv.DictReader((self.trace / "retrace.csv").open())]

    def snap(self, name: str) -> Path:
        return self.trace / f"snap-{name}"


def regs_of(snap: Path) -> dict[str, str]:
    return dict(kv.split("=") for kv in (snap / "regs.txt").read_text().split())


def keyed(milestone: str) -> bool:
    """Whether the milestone's run has keys (its own or those of its `after` chain)."""
    with MILESTONES.open() as f:
        rows = {r["name"]: r for r in csv.DictReader(f)}
    row = rows[milestone]
    return bool(row["keys"]) or bool(row["after"] and keyed(row["after"]))


def triggers(milestone: str) -> list[tuple[str, int, int, bool]]:
    """The milestone's snapshots: (name, site offset, visits after the previous one, whether
    counted from the last key's release)."""
    with MILESTONES.open() as f:
        row = {r["name"]: r for r in csv.DictReader(f)}[milestone]
    out = []
    for k, tok in enumerate(row["snapshots"].split()):
        site, _, n = tok.partition("#")
        out.append((f"{milestone}-{k}", SITES.get(site, None) or int(site.split("+")[1], 16), int(n or 1),
                    k == 0 and keyed(milestone)))
    return out


EXIT = re.compile(rb"\xfb\xb8(.)\x4c\xcd\x21", re.S)    # sti; mov ax, 4Cxxh; int 21h


def exit_code(ref: Reference) -> int | None:
    """The exit to DOS (m19-exit): the reference stops at its last snapshot, just short of
    the game's INT 21h 4Ch. A milestone whose last snapshot's CS:IP holds sti, mov ax,
    4Cxxh, int 21h (real mode, in that snapshot's RAM) runs on to the runtime's plat_exit,
    which must carry the game's code xx."""
    if not ref.snaps:
        return None
    snap = ref.snap(ref.snaps[-1])
    r = regs_of(snap)
    if r.get("pmode") == "1" or "cs" not in r:
        return None
    at = int(r["cs"], 16) * 16 + int(r["ip"], 16)
    m = EXIT.match((snap / "ram.bin").read_bytes(), at)
    return m.group(1)[0] if m else None


class Host:
    def __init__(self, ref: Reference, verbose: bool, elf: Path = ELF):
        self.ref = ref
        self.verbose = verbose
        self.elf = Elf(elf)
        self.st = state_equates()
        e = self.e = U.Engine(U.ARCH_M68K, U.MODE_BIG_ENDIAN, U.CPU_M68K_M68020)
        e.map(0, MAP_END)
        for vaddr, data, memsz in self.elf.segments:
            e.write(vaddr, data + bytes(memsz - len(data)))
        self.problem = None
        self.done = False
        self.svc_at = 0
        self.exit_code = exit_code(ref)
        self.exited = False
        self.files: dict[int, object] = {}
        self.created: dict[int, str] = {}       # open handles of files the run created
        self.written: dict[str, bytes] = {}     # their contents at close, by path
        self.console = bytearray()
        self.log = []
        self.vga_window_hits = 0
        self.leaders = self.read_leaders()
        self.polls = self.read_polls()
        self.watch: list[tuple[int, int]] = []
        self.boot = False                       # --boot: the runtime's DOS loader
        self.loaded = False
        self.own = list(DOSBOX_OWN)
        self.own_written: set[int] = set()
        self.native: set[str] = set()           # platform calls the image implements itself
        self.plant_anchor = False               # --plant-anchor (tests/host386_sabotage.py)

    def in_own(self, a: int) -> bool:
        return any(lo <= a <= hi for lo, hi, _ in self.own)

    # -- memory helpers ------------------------------------------------------------------
    def u32(self, a: int) -> int:
        return struct.unpack(">I", self.e.read(a, 4))[0]

    def cstr(self, a: int) -> str:
        out = bytearray()
        while True:
            b = self.e.read(a + len(out), 64)
            k = b.find(b"\0")
            if k >= 0:
                return (out + b[:k]).decode("latin-1")
            out += b

    def read_leaders(self) -> dict[int, int]:
        a, end = self.elf.sym("__leaders"), self.elf.sym("__leaders_end")
        data = self.e.read(a, end - a)
        out = {}
        for k in range(0, len(data) - 8, 8):
            off, lab = struct.unpack_from(">II", data, k)
            out[off & 0xFFFFFF] = lab
        return out

    def read_polls(self) -> list[int]:
        a = self.elf.sym("__polls")
        n = self.u32(a)
        return list(struct.unpack(f">{n}I", self.e.read(a + 4, 4 * n)))

    # -- the start -----------------------------------------------------------------------
    @staticmethod
    def entry_fields(r: dict) -> list[tuple[str, int, int]]:
        """The state block at the unpacked entry from its registers: (name, value, size)."""
        out = []

        def put(name, value, size):
            out.append((name, value, size))
        f = int(r["eflags"], 16)
        ccr = (f & 1) | (f >> 10 & 2) | (f >> 4 & 4) | (f >> 4 & 8)
        put("G_FL", ccr, 2)
        put("G_PF", 0 if f & 4 else 1, 1)
        put("G_AF", f & 0x10, 1)
        put("G_DF", f >> 10 & 1, 1)
        put("G_IF", f >> 9 & 1, 1)
        put("G_TF", f >> 8 & 1, 1)
        put("G_FX", f & 0x7000, 2)
        put("G_EIP", int(r["eip"], 16), 4)
        put("G_CR0", CR0_386 | (int(r["cr0"], 16) & 1), 4)
        put("G_GDTB", int(r["gdt_base"], 16), 4)
        put("G_GDTL", int(r["gdt_limit"], 16), 2)
        put("G_IDTB", int(r["idt_base"], 16), 4)
        put("G_IDTL", int(r["idt_limit"], 16), 2)
        for k, s in enumerate(("es", "cs", "ss", "ds", "fs", "gs")):
            sel = int(r.get(s, "0"), 16)
            put(f"G_{s.upper()}", sel, 2)
            put(f"G_{s.upper()}H", GUEST + (sel << 4), 4)
            put(f"G_{s.upper()}Z", 0, 1)
        return out

    REGS = ("eax", "ecx", "edx", "ebx", "esp", "ebp", "esi", "edi")

    def load_entry(self) -> None:
        """Guest RAM, registers and the state block at the unpacked entry (m01-boot-0), or
        with --boot only the replay blob and the loader's switch (host386.c host_boot)."""
        self.e.write(REPLAY, self.replay_blob())
        if self.boot:
            self.e.write(self.elf.sym("host_boot"), struct.pack(">I", 1))
            return
        snap = Reference("m01-boot").snap("m01-boot-0")
        self.e.write(GUEST, (snap / "ram.bin").read_bytes())
        r = regs_of(snap)
        regs = [int(r[k], 16) for k in self.REGS]
        self.e.write(self.elf.sym("rt_r"), struct.pack(">8I", *regs))
        for name, value, size in self.entry_fields(r):
            self.e.write(GUEST + self.st[name], value.to_bytes(size, "big"))

    def compare_entry(self) -> list[str]:
        """The loader's state (host386.c host_loaded) against m01-boot-0: the registers,
        the state block, and all 4 MiB but DOSBox-X's own areas, which must be zero."""
        snap = Reference("m01-boot").snap("m01-boot-0")
        r = regs_of(snap)
        problems = []
        regs = struct.unpack(">8I", self.e.read(self.elf.sym("rt_r"), 32))
        for n, v in zip(self.REGS, regs):
            if v != int(r[n], 16):
                problems.append(f"{n} {v:08x} (reference {r[n]})")
        for name, value, size in self.entry_fields(r):
            v = int.from_bytes(self.e.read(GUEST + self.st[name], size), "big")
            if v != value:
                problems.append(f"{name} {v:x} (reference {value:x})")
        ram = self.e.read(GUEST, GUEST_BYTES)
        want = (snap / "ram.bin").read_bytes()
        own = [(lo, hi) for lo, hi, _ in DOSBOX_OWN]     # a planted extra is checked as made
        diff = [a for a in range(GUEST_BYTES)
                if ram[a] != (0 if any(lo <= a <= hi for lo, hi in own) else want[a])]
        if diff:
            problems.append("RAM: " + self.runs_text(diff))
        return problems

    @staticmethod
    def runs_text(diff: list[int]) -> str:
        runs = []
        for a in diff:
            if runs and a == runs[-1][1] + 1:
                runs[-1][1] = a
            else:
                runs.append([a, a])
        return f"{len(diff)} bytes differ in {len(runs)} runs: " + \
            ", ".join(f"{a:05X}-{b:05X}" for a, b in runs[:16])

    def replay_blob(self) -> bytes:
        index = {off: k for k, off in enumerate(self.polls)}
        ref = self.ref
        irqs = []
        for svc, off, hits, vec in ref.irqs:
            if off not in index:
                raise SystemExit(f"HOST386 FAIL: a reference interrupt at {off:05X}, no poll point")
            irqs.append(struct.pack(">4I", svc, index[off], hits, vec))
        ports = [struct.pack(">4I", svc, port << 16 | 8 * w, v, n) for svc, port, w, v, n in ref.ports]
        rt = [struct.pack(">3I", svc, v, n) for svc, v, n in ref.retrace]
        head = struct.pack(">4I", 0x43355250, len(irqs), len(ports), len(rt))
        blob = head + b"".join(irqs) + b"".join(ports) + b"".join(rt)
        if REPLAY + len(blob) > MAP_END:
            raise SystemExit("HOST386 FAIL: the replay blob does not fit the host map")
        return blob

    # -- platform calls (src/runtime386/platform.h) ------------------------------------------
    def arg(self, k: int) -> int:
        return self.u32(self.e.reg_read(U.M68K["a7"]) + 4 + 4 * k)

    def ret(self, v: int) -> None:
        self.e.reg_write(U.M68K["d0"], v & 0xFFFFFFFF)

    def platform(self, name: str) -> None:
        if name == "plat_open":
            path, mode = self.cstr(self.arg(0)), self.arg(1)
            p = GAME / path
            if self.verbose:
                print(f"open {path!r} mode {mode}: {'found' if p.is_file() else 'missing'}", flush=True)
            if mode != 0 or not (path in self.written or p.is_file()):
                self.ret(-1)
                return
            h = max(self.files, default=0) + 1
            self.files[h] = io.BytesIO(self.written[path]) if path in self.written else p.open("rb")
            self.ret(h)
        elif name == "plat_create":
            # a file the run writes: kept here, never in the install (GAME)
            path = self.cstr(self.arg(0))
            if self.verbose:
                print(f"create {path!r}", flush=True)
            h = max(self.files, default=0) + 1
            self.files[h], self.created[h] = io.BytesIO(), path
            self.ret(h)
        elif name == "plat_write":
            f = self.files.get(self.arg(0))
            if self.arg(0) not in self.created:
                self.ret(-1)
                return
            n = self.arg(2)
            if n:
                f.write(self.e.read(self.arg(1), n))
            else:
                f.truncate()
            self.ret(n)
        elif name == "plat_read":
            f = self.files.get(self.arg(0))
            if f is None:
                self.ret(-1)
                return
            data = f.read(self.arg(2))
            self.e.write(self.arg(1), data)
            self.ret(len(data))
        elif name == "plat_close":
            h = self.arg(0)
            f = self.files.pop(h, None)
            if h in self.created:
                self.written[self.created.pop(h)] = f.getvalue()
            if f:
                f.close()
        elif name == "plat_seek":
            f = self.files.get(self.arg(0))
            off = self.arg(1)
            off = off - (1 << 32) if off & 0x80000000 else off
            self.ret(f.seek(off, self.arg(2)) if f else -1)
        elif name == "plat_console":
            self.console += self.e.read(self.arg(0), self.arg(1))
        elif name == "plat_log":
            line = self.cstr(self.arg(0))
            self.log.append(line)
            print(f"runtime: {line}", flush=True)
        elif name == "plat_exit":
            code = self.arg(0)
            if self.exit_code is not None and self.done and code == 0x100 | self.exit_code:
                self.exited = True
            elif self.exit_code is not None and self.done:
                self.fail(f"the run ended with {code:#x}, not the game's exit {0x100 | self.exit_code:#x}")
            elif not self.done:
                self.fail(f"the runtime stopped (exit {code}): {self.log[-1] if self.log else ''}")
            self.e.stop()
        else:
            self.fail(f"a platform call the host does not serve: {name}")

    # -- checks --------------------------------------------------------------------------
    def fail(self, why: str) -> None:
        if self.problem is None:
            self.problem = why
        self.e.stop()

    def service(self) -> None:
        ret, vec = self.arg(0), self.arg(1)
        names = ("ax", "bx", "cx", "dx", "si", "di", "bp", "sp", "ds", "es", "ss", "flags")
        regs = struct.unpack(">14H", self.e.read(self.elf.sym("rt_service_regs"), 28))
        got, dead = dict(zip(names, regs)), regs[13]    # the int's dead status flags (16f)
        k = self.svc_at
        if k >= len(self.ref.services) and self.done and self.exit_code is not None and not ret \
                and vec == 0x21 and got["ax"] == 0x4C00 | self.exit_code:
            return                              # the game's exit, past the reference's end
        if k >= len(self.ref.services):
            self.fail(f"service event {k} past the reference's {len(self.ref.services)}")
            return
        kind, rvec, want, icount = self.ref.services[k]
        self.svc_at += 1
        mine = "svc_ret" if ret else "svc"
        diffs = [f"{n} {got[n]:04x} (reference {want[n]:04x})" for n in names
                 if (got[n] ^ (want[n] & ~dead if n == "flags" else want[n])) & 0xFFFF]
        if kind != mine or rvec != vec or diffs:
            self.fail(f"service event {k} (icount {icount}): {mine} {vec:02x} against the reference's "
                      f"{kind} {rvec:02x}: {'; '.join(diffs) or 'kind or vector'}")
        elif self.verbose:
            print(f"service {k} {mine} {vec:02x} ok", flush=True)

    def stale_bits(self) -> dict[int, int]:
        """Per guest byte, the FLAGS bits the runtime recorded stale (machine386.c
        rt_flag_masks: a frame pushed at a poll point with those status flags dead, X-Wing's
        rule): only those bits of those images may differ from the reference. A live build
        keeps none (its snapshot differences are reported, not failed: host386_live.py)."""
        try:
            at = self.elf.sym("rt_flag_masks")
        except KeyError:
            return {}
        raw = self.e.read(at, 64 * 8)
        out = {}
        for k in range(64):
            lin, bits = struct.unpack(">II", raw[k * 8:k * 8 + 8])
            if bits:
                out[lin], out[lin + 1] = bits & 0xFF, bits >> 8
        return out

    def compare_snapshot(self, name: str) -> list[str]:
        snap = self.ref.snap(name)
        problems = []
        r = regs_of(snap)
        st = self.st
        regs = struct.unpack(">8I", self.e.read(self.elf.sym("rt_r"), 32))
        live = {n: self.e.reg_read(U.M68K[m]) for n, m in
                zip(("eax", "ecx", "edx", "ebx", "esp", "ebp", "esi", "edi"),
                    ("d0", "d1", "d2", "d3", "d4", "d5", "a4", "a5"))}
        del regs
        for n, v in live.items():
            if v != int(r[n], 16):
                problems.append(f"{n} {v:08x} (reference {r[n]})")
        for s in ("cs", "ds", "es", "ss"):
            v = int.from_bytes(self.e.read(GUEST + st[f"G_{s.upper()}"], 2), "big")
            if v != int(r[s], 16):
                problems.append(f"{s} {v:04x} (reference {r[s]})")
        ram = self.e.read(GUEST, GUEST_BYTES)
        want = (snap / "ram.bin").read_bytes()
        stale = self.stale_bits()
        diff = [a for a in range(GUEST_BYTES) if ram[a] != want[a] and not 0xA0000 <= a < 0xC0000
                and not (self.boot and self.in_own(a) and a not in self.own_written)
                and (ram[a] ^ want[a]) & ~stale.get(a, 0)] \
            if ram != want else []
        if diff:
            problems.append("RAM: " + self.runs_text(diff))
        if int(r["vga_mode"], 16) != 3:
            planes = self.e.read(self.elf.sym("vga_planes"), 0x40000)
            vram = (snap / "vram.bin").read_bytes()
            mine = bytearray(0x40000)
            for p in range(4):
                mine[p::4] = planes[p * 0x10000:(p + 1) * 0x10000]
            if bytes(mine) != vram[:0x40000]:
                n = sum(1 for a in range(0x40000) if mine[a] != vram[a])
                problems.append(f"VRAM: {n} of 256 KiB differ")
            dac = self.e.read(self.elf.sym("vga_dac"), 768)
            if dac != (snap / "dac.bin").read_bytes():
                problems.append("DAC differs")
        return problems

    def exit_problem(self) -> str | None:
        """The game's exit to DOS: the runtime ended at its INT 21h 4Ch with its code, and the
        console ends with the reference's last INT 21h 09h string (DS:DX to '$', real mode,
        in the last snapshot's RAM)."""
        if not self.exited:
            return "the run ended before the game's exit (INT 21h 4Ch)"
        prints = [r for k, v, r, _ in self.ref.services if k == "svc" and v == 0x21 and r["ax"] >> 8 == 9]
        if not prints:
            return "the reference prints nothing before its exit"
        ram = (self.ref.snap(self.ref.snaps[-1]) / "ram.bin").read_bytes()
        at = prints[-1]["ds"] * 16 + prints[-1]["dx"]
        want = ram[at:ram.index(b"$", at)]
        if not bytes(self.console).endswith(want):
            return f"the console does not end with the reference's exit message {want[:40]!r}"
        print(f"the game's exit: code {self.exit_code}, the console ends with its {len(want)}-byte message")
        return None

    def compare_files(self, milestone: str) -> str | None:
        """Each file of the milestone's `files` (reference/milestones.csv) as the run left it
        (written, or the install's) against the reference run's copy; and every file the run
        wrote is one of them."""
        with (REPO / "reference/milestones.csv").open() as f:
            row = next(r for r in csv.DictReader(f) if r["name"] == milestone)
        names = row["files"].split()
        stray = sorted(set(self.written) - set(names))
        if stray:
            return f"wrote {' '.join(stray)}, not in the milestone's files"
        for n in names:
            want = (self.ref.run / "c/COMANCHE" / n).read_bytes()
            got = self.written[n] if n in self.written else (GAME / n).read_bytes()
            if got != want:
                k = next((i for i in range(min(len(got), len(want))) if got[i] != want[i]), None)
                return f"{n}: {len(got)} bytes against the reference's {len(want)}" + \
                    (f", first difference at {k}" if k is not None else "")
            print(f"file {n}: equal ({len(got)} bytes{', written' if n in self.written else ''})", flush=True)
        return None

    # -- the run -------------------------------------------------------------------------
    def schedule(self, milestone: str) -> list[tuple]:
        """The run's site events, in order: (name, site offset, visits after the previous)."""
        return triggers(milestone)

    def at_site(self, off: int) -> None:
        """A visit of a schedule site: the next snapshot at its count."""
        if not self.pending or self.pending[0][1] != off:
            return
        name, _, n = self.pending[0][:3]
        after_keys = self.pending[0][3:] == (True,)
        if after_keys:
            rows = (self.u32(self.irq_cursor) - REPLAY - 16) // 16
            if not 0 <= rows <= len(self.ref.irqs):
                self.fail(f"replay386.c's interrupt cursor reads row {rows} of {len(self.ref.irqs)}")
                return
            if rows < self.irq1_anchor:
                return
            self.visits += 1
            if self.visits < n - KEY_SLACK:
                return
            problems = self.compare_snapshot(name)
            if problems and self.visits < n:
                return
            note = f" (equal {n - self.visits} visits before the count from the release's IRQ1)" \
                if not problems else ""
        else:
            self.visits += 1
            if self.visits != n:
                return
            problems = self.compare_snapshot(name)
            note = ""
        if True:
            self.visits = 0
            self.pending.pop(0)
            status = "ok" + note if not problems else "FAIL " + "; ".join(problems)
            print(f"snapshot {name}: {status}", flush=True)
            if problems:
                self.fail(f"snapshot {name} differs")
            elif not self.pending:
                self.done = True
                if self.exit_code is None:
                    self.e.stop()               # an exit milestone runs on to the game's exit

    def run(self, milestone: str, limit_s: float) -> int:
        self.load_entry()
        e = self.e
        stubs = {self.elf.sym(n): n for n in self.elf.symbols
                 if n.startswith("plat_") and n not in self.native}
        svc_hook = self.elf.sym("rt_service_hook")
        trig = self.schedule(milestone)
        if trig[0][0].endswith("-0") and milestone == "m01-boot":
            trig = trig[1:]                     # the run starts at the entry snapshot
        loaded = self.elf.sym("host_loaded") if self.boot else None
        self.pending = list(trig)
        self.visits = 0
        if trig and trig[0][3:] == (True,):
            first = self.ref.snap_icounts[trig[0][0]]
            rows = [k for k, (r, i) in enumerate(zip(self.ref.irqs, self.ref.irq_icounts))
                    if r[3] == 0x09 and i < first]
            if not rows:
                raise SystemExit(f"HOST386 FAIL {milestone}: keys but no IRQ1 before {trig[0][0]}")
            self.irq1_anchor = rows[-1] + 1     # the release's row taken
            if self.plant_anchor and len(rows) > 1:
                self.irq1_anchor = rows[-2] + 1 # tests/host386_sabotage.py: from the make code
            self.irq_cursor = self.elf.sym("irq")
        sites = {self.leaders[t[1]]: t[1] for t in trig}

        @U.CODE_CB
        def code(h, addr, size, user):
            try:
                if addr == loaded:
                    problems = self.compare_entry()
                    print(f"entry m01-boot-0 (the loader): "
                          f"{'ok' if not problems else 'FAIL ' + '; '.join(problems)}", flush=True)
                    if problems:
                        self.fail("the loader's entry state differs from m01-boot-0")
                    self.loaded = True
                elif addr in stubs:
                    self.platform(stubs[addr])
                elif addr == svc_hook:
                    self.service()
                elif addr in sites:
                    self.at_site(sites[addr])
            except Exception as x:       # a harness error is a failure, never a pass
                self.fail(f"harness error: {x!r}")

        for a in list(stubs) + [svc_hook] + list(sites) + ([loaded] if loaded else []):
            e.hook_range(U.HOOK_CODE, code, a, a)

        if self.boot:
            labels = sorted((v, k) for k, v in self.leaders.items())
            import bisect

            @U.MEM_CB
            def own(h, kind, addr, size, value, user):
                if not self.loaded:
                    return True                 # the loader clearing guest RAM
                lin = addr - GUEST
                if kind == 17:                  # UC_MEM_WRITE
                    self.own_written.update(range(lin, lin + size))
                    return True
                unwritten = [a for a in range(lin, lin + size) if a not in self.own_written]
                if unwritten:
                    pc = e.reg_read(U.M68K["pc"])
                    k = bisect.bisect_right(labels, (pc, 1 << 30)) - 1
                    where = f"leader {labels[k][1]:05X}" if k >= 0 and pc >= labels[0][0] else "the runtime"
                    name = next(w for lo, hi, w in self.own if lo <= unwritten[0] <= hi)
                    self.fail(f"a read of DOSBox-X's own byte {unwritten[0]:05X} ({name}), which the "
                              f"loader leaves zero, by {where} (pc {pc:08x}, after service {self.svc_at})")
                return True
            for lo, hi, _ in self.own:
                if lo != 0xA0000:               # the VGA window: any access fails below
                    e.hook_range(U.HOOK_MEM_READ | U.HOOK_MEM_WRITE, own, GUEST + lo, GUEST + hi)

        @U.MEM_CB
        def vga(h, kind, addr, size, value, user):
            if self.boot and not self.loaded:
                return True                     # the loader clearing guest RAM
            self.vga_window_hits += 1
            self.fail(f"generated code reached the VGA window directly at linear "
                      f"{addr - GUEST:05X} (pc {e.reg_read(U.M68K['pc']):08x})")
            return True
        e.hook_range(U.HOOK_MEM_READ | U.HOOK_MEM_WRITE, vga, GUEST + 0xA0000, GUEST + 0xBFFFF)

        @U.MEM_CB
        def unmapped(h, kind, addr, size, value, user):
            pc = e.reg_read(U.M68K["pc"])
            self.fail(f"an access to unmapped host memory at {addr:08x} (size {size}, pc {pc:08x}, "
                      f"a7 {e.reg_read(U.M68K['a7']):08x}, after service {self.svc_at})")
            return False
        e.hook_range((1 << 4) | (1 << 5) | (1 << 6), unmapped, 0, 0xFFFFFFFF)   # UC_HOOK_MEM_*_UNMAPPED

        if self.watch:
            labels = sorted((v, k) for k, v in self.leaders.items())
            import bisect

            @U.MEM_CB
            def watch(h, kind, addr, size, value, user):
                pc = e.reg_read(U.M68K["pc"])
                k = bisect.bisect_right(labels, (pc, 1 << 30)) - 1
                where = f"leader {labels[k][1]:05X} +{pc - labels[k][0]:x}" if k >= 0 else "runtime"
                print(f"watch: write {addr - GUEST:05X} size {size} value {value & 0xffffffff:x} "
                      f"pc {pc:08x} ({where}) services {self.svc_at}", flush=True)
                return True
            for a0, a1 in self.watch:
                e.hook_range(U.HOOK_MEM_WRITE, watch, GUEST + a0, GUEST + a1)
        e.reg_write(U.M68K["sr"], 0)            # user mode first: a7 is then the user stack
        e.reg_write(U.M68K["a7"], STACK_TOP)
        t0 = time.monotonic()
        err = e.start(self.elf.entry, 0xFFFFFFFF, timeout_us=int(limit_s * 1e6))
        dt = time.monotonic() - t0
        if self.console:
            print("console:", self.console.decode("latin-1").rstrip())
        if err and self.problem is None:
            self.problem = f"68k error {err} at pc {e.reg_read(U.M68K['pc']):08x}"
        if e.timed_out() and self.problem is None:
            self.problem = f"the run timed out after {limit_s:.0f} s"
        print(f"services {self.svc_at} of {len(self.ref.services)}, {dt:.1f} s")
        if self.problem is None and self.done:
            self.problem = self.compare_files(milestone)
        if self.problem is None and self.done and self.exit_code is not None:
            self.problem = self.exit_problem()
        if self.problem is None and self.done and not self.exited:
            self.problem = self.narrow_entry_problem()
        if self.problem or not self.done:
            print(f"HOST386 FAIL {milestone}: {self.problem or 'the run ended before its last snapshot'}")
            return 1
        print(f"HOST386 PASS {milestone}")
        return 0

    def narrow_entry_problem(self) -> str | None:
        """machine386.c code_at's stop on no run's path, after the run in its 32-bit code:
        the dispatcher entering a block of a narrowed ret's region (the leader table's bit 3,
        translator/prog386.py narrow_rets, step 16f) stops; its control, a 32-bit leader
        outside every region, dispatches to its label."""
        e, PM_BASE = self.e, self.st["PM_BASE"]
        a, end = self.elf.sym("__leaders"), self.elf.sym("__leaders_end")
        rows = [struct.unpack_from(">II", e.read(a, end - a), k) for k in range(0, end - a - 8, 8)]
        narrow = next((o & 0xFFFFFF, lab) for o, lab in rows if o >> 24 == 0xC)
        plain = next((o & 0xFFFFFF, lab) for o, lab in rows if o >> 24 == 0x4)
        ret = self.elf.sym("plat_exit") + 2     # a stop address no call reaches
        got = {}
        for what, (off, lab) in (("narrowed", narrow), ("plain", plain)):
            e.write(STACK_TOP - 8, struct.pack(">II", ret, off - PM_BASE))
            e.reg_write(U.M68K["sr"], 0x2700)
            e.reg_write(U.M68K["a7"], STACK_TOP - 8)
            logged, problem = len(self.log), self.problem
            e.start(self.elf.sym("rt_dispatch_c"), ret, timeout_us=1_000_000)
            self.problem = problem
            line = self.log[-1] if len(self.log) > logged else ""
            pc = e.reg_read(U.M68K["pc"])
            got[what] = (pc == ret and e.reg_read(U.M68K["d0"]) == lab, line)
        if "another mode" in got["plain"][1]:
            print("dispatcher's narrowed-region stop: not checked, the run ends outside 32-bit code")
            return None
        print(f"dispatcher's narrowed-region stop: narrowed {got['narrowed'][1] or 'dispatched'}; "
              f"plain {'dispatched' if got['plain'][0] else got['plain'][1] or 'wrong'}")
        if not got["plain"][0]:
            return f"the dispatcher's control: a plain leader not dispatched ({got['plain'][1]})"
        if "keep only their callers' flags" not in got["narrowed"][1]:
            return "the dispatcher entered a narrowed region"
        return self.unwind_check_problem(rows)

    def unwind_check_problem(self, rows) -> str | None:
        """rt_ret_mismatch's unwinding from a narrowed ret (d6 4E52h and its kept flags,
        step 16f) to a translated call's return site, entered with that call's frame: a
        site with live status flags (__leader_live) stops when the ret kept none of them;
        its control, the ret keeping them all, lands on the site's return check."""
        e, PM_BASE = self.e, self.st["PM_BASE"]
        live = struct.unpack(f">{len(rows)}H", e.read(self.elf.sym("__leader_live"), 2 * len(rows)))
        lo, hi = self.elf.sym("__code"), self.elf.sym("__code_end")
        code = e.read(lo, hi - lo)
        site = None
        for (o, _), f in zip(rows, live):
            if o >> 24 & 4 and f:
                k = code.find(b"\xbe\xbc" + struct.pack(">I", (o & 0xFFFFFF) - PM_BASE))
                if k >= 0 and k % 2 == 0:
                    site = (o & 0xFFFFFF, f, lo + k)
                    break
        if site is None:
            return "the unwinding check: no 32-bit return site with live flags"
        off, flags, at = site
        got = {}
        for what, kept in (("none kept", 0), ("all kept", 0x8D5)):
            e.write(STACK_TOP - 4, struct.pack(">I", at))
            e.reg_write(U.M68K["sr"], 0x2700)
            e.reg_write(U.M68K["a7"], STACK_TOP - 4)
            e.reg_write(U.M68K["d7"], off - PM_BASE)
            e.reg_write(U.M68K["d6"], 0x4E520000 | kept)
            logged, problem = len(self.log), self.problem
            e.start(self.elf.sym("rt_ret_mismatch"), at, timeout_us=1_000_000)
            self.problem = problem
            got[what] = (e.reg_read(U.M68K["pc"]) == at, self.log[-1] if len(self.log) > logged else "")
        print(f"the unwinding past a narrowed ret at ({off:05X}h, live {flags:03x}): none kept "
              f"{got['none kept'][1] or 'landed'}; all kept {'landed' if got['all kept'][0] else got['all kept'][1]}")
        if not got["all kept"][0]:
            return f"the unwinding check's control did not land ({got['all kept'][1]})"
        if "needs a flag it did not keep" not in got["none kept"][1]:
            return "the unwinding past a narrowed ret not checked"
        return None


def run_all(jobs: int, extra: list[str]) -> int:
    """Gate 6: every milestone of reference/milestones.csv, each its own run from the
    entry (the longest, m06-attract-second, 213 s on the host, MEASURED), JOBS at a time;
    the logs in tmp/test/host386/."""
    import subprocess
    from concurrent.futures import ThreadPoolExecutor
    with MILESTONES.open() as f:
        names = [r["name"] for r in csv.DictReader(f)]
    logs = REPO / "tmp/test/host386"
    logs.mkdir(parents=True, exist_ok=True)

    def one(m: str) -> tuple[str, int, str]:
        log = logs / f"{m}.log"
        with log.open("w") as out:
            r = subprocess.run([sys.executable, __file__, m, *extra], stdout=out, stderr=subprocess.STDOUT)
        lines = log.read_text().splitlines()
        return m, r.returncode, "\n".join(lines[-12:] if r.returncode else lines[-2:])
    failed = []
    with ThreadPoolExecutor(jobs) as ex:
        for m, code, tail in ex.map(one, names):
            print(tail, flush=True)
            if code:
                failed.append(m)
    print(f"HOST386 {'FAIL' if failed else 'PASS'}: {len(names) - len(failed)} of {len(names)} milestones"
          + (f"; failed {' '.join(failed)} (tmp/test/host386/)" if failed else ""))
    return 1 if failed else 0


def main() -> int:
    if sys.argv[1:2] == ["--all"]:
        import os
        return run_all(int(os.environ.get("JOBS", "4")), sys.argv[2:])
    ap = argparse.ArgumentParser()
    ap.add_argument("milestone", nargs="?", default="m01-boot")
    ap.add_argument("--limit", type=float, default=3600, help="host seconds")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--elf", type=Path, default=ELF, help="the image (a planted build)")
    ap.add_argument("--watch", action="append", default=[], help="LO-HI linear: report writes (hex)")
    ap.add_argument("--boot", action="store_true",
                    help="start from the runtime's DOS loader, checked against m01-boot-0")
    ap.add_argument("--own-extra", action="append", default=[],
                    help="LO-HI linear: also treat as DOSBox-X's own (a planted mask)")
    ap.add_argument("--plant-anchor", action="store_true",
                    help="count the first snapshot after keys from the last key's make code (a plant)")
    args = ap.parse_args()
    h = Host(Reference(args.milestone), args.verbose, args.elf)
    h.watch = [tuple(int(x, 16) for x in w.split("-")) for w in args.watch]
    h.boot = args.boot
    h.plant_anchor = args.plant_anchor
    h.own += [(*(int(x, 16) for x in w.split("-")), "planted") for w in args.own_extra]
    return h.run(args.milestone, args.limit)


if __name__ == "__main__":
    sys.exit(main())
