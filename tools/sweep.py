#!/usr/bin/env python3
"""Recursive-descent map of COMANCHE.EXE in its three code modes, checked against the traces (gate 2).

Written for this project; the byte classes and outputs follow X-Wing's tools/sweep.py at
7d52e3c (itself from Secret Weapons of the Luftwaffe), whose MS C and overlay rules do not
apply here.

Units:
- the root: the unpacked load image (tools/root_model.py). Code runs in three modes,
  each with its own code base: real mode (1, CS = load + segment), 16-bit protected mode
  (2, selector 10h, base load) and 32-bit protected mode (4, selector 20h, base
  load + 1800h, so EIP = offset - 1800h);
- the LZEXE stub: the packed file's tail from its CS (16-bit real mode). It runs first
  in place, at (root, CS * 16 + IP), before the image it unpacks overwrites that area,
  then from its relocated copy (tools/root_model.py stub()).

Seeds: the stub's entry; the root's unpacked entry and protected-mode entry; every IDT
gate of the protected-mode snapshot (gate kind gives the mode); each annotations/entries.csv
row in its mode (code that no trace and no gate of that snapshot reaches: an interrupt
gate of an earlier IDT); every traced instruction start with its traced mode (the
tracer's executed bitmaps, dosbox-x-com-map.patch). An entries.csv row is no gate: it
adds no poll point.
Follows fall-through and direct near and far jumps and calls; stops at returns, indirect
jumps and annotations/noreturn.csv calls; never sweeps linearly. A far transfer's
segment word is a real-mode segment when it is a relocation word, else a selector (10h
or 20h; tools/root_model.py DESCRIPTORS); a transfer that changes mode is a mode switch.
A static-only pass (no traced seeds) measures how much the descent alone reaches.

Agreement with the traces (exit 1 on any failure):
- every traced instruction start is a decoded start in its traced mode, and every
  executed byte is a decoded byte (a conflict inside annotations/self-modifying.csv is
  counted, not failed: static bytes there differ from what ran);
- every traced root-to-root edge is a static successor, leaves an indirect transfer, a
  return or an INT, or enters an interrupt handler (interrupts.csv targets); a traced
  target of an annotated computed jump is an entry of its table;
- every annotations/computed-jumps.csv row matches a decoded site and every
  annotations/inline-args.csv callee is a decoded call target (no stale rows);
- every executed byte outside the root and the stub lies in the BIOS area (C0000h up);
- every run carries the read watch on the frame counter (DS 19E74h) and its neighbours,
  and the game's neighbour reads are seen (the control for the counter's own readers,
  which are printed with the decoded instructions that name the counter).

Outputs in tmp/map/: COMANCHE.EXE.cls and stub.cls (byte per offset: 0 unknown, 1
instruction start, 2 instruction body, 3 executed start, 4 executed body, 5 data: an inline string), modes.bin
(the root's decoded mode per byte), coverage.csv, conflicts.csv, far-refs.csv,
switches.csv (mode switches), indirect.csv (every static indirect site: executed and
traced targets), loops.csv (targets of backward direct branches), poll-points.csv (the sync
set, port plan F1: loop heads, mode switches and IDT gate entries, in the tracer's COM_POLLS
format). The sync set's fingerprint (the tracer's polls= FNV-1a digest of that file) must equal
manifest/sync-set.txt; --freeze records it (a deliberate, batched change). With --annotations,
the indirect sites are also written to annotations/indirect.csv.
"""

from __future__ import annotations

import argparse
import csv
import struct
import sys
from collections import defaultdict
from pathlib import Path

import capstone
from capstone import x86

import comanche_model as M
import root_model as R

OUT = M.REPO / 'tmp/map'
UNKNOWN, START, BODY, XSTART, XBODY, DATA = 0, 1, 2, 3, 4, 5
REAL, PM16, PM32 = 1, 2, 4
MODE_NAME = {REAL: 'real', PM16: 'pm16', PM32: 'pm32'}
SELECTOR = {0x10: (PM16, 0), 0x20: (PM32, R.PM_BASE)}  # code selector -> (mode, base)
BIOS = 0xC0000
STOPS = {'ret', 'retf', 'iret', 'iretd', 'ud2', 'hlt'} - {'hlt'}
CONDITIONAL = ('j', 'loop')


def corpus(base: str) -> list[Path]:
    traces = sorted(p / 'trace' for p in M.RUNS.glob(f'{base}-*') if (p / 'trace/summary.txt').exists())
    if not traces:
        raise SystemExit(f'MAP / NO TRACES ref/dosbox/runs/{base}-* (make map-corpus)')
    return traces


def smc_regions() -> list[tuple[int, int]]:
    with (M.REPO / 'annotations/self-modifying.csv').open() as f:
        return [(int(r['first'], 16), int(r['last'], 16)) for r in csv.DictReader(f) if r['module'] == M.ROOT]


def inline_args() -> set[int]:
    """annotations/inline-args.csv: callees that return past an ASCIIZ after the call."""
    with (M.REPO / 'annotations/inline-args.csv').open() as f:
        return {int(r['callee'], 16) for r in csv.DictReader(f) if r['module'] == M.ROOT and r['kind'] == 'asciiz'}


def computed_jumps() -> dict[tuple[int, int], int]:
    """annotations/computed-jumps.csv: (base, stride) -> entries of `lea reg,[reg*stride+EIP];
    jmp reg` tables (base as a root offset)."""
    with (M.REPO / 'annotations/computed-jumps.csv').open() as f:
        return {(int(r['base'], 16), int(r['stride'])): int(r['entries'])
                for r in csv.DictReader(f) if r['module'] == M.ROOT}


def entries() -> list[tuple[int, int, int, str]]:
    """annotations/entries.csv rows for the root: (offset, mode, base, reason)."""
    modes = {'real': (REAL, None), 'pm16': (PM16, 0), 'pm32': (PM32, R.PM_BASE)}
    out = []
    with (M.REPO / 'annotations/entries.csv').open() as f:
        for r in csv.DictReader(f):
            if r['module'] != M.ROOT:
                continue
            mode, base = modes[r['mode']]
            if base is None:
                raise SystemExit(f"MAP / ENTRY {r['offset']}: a real-mode entry needs its segment")
            out.append((int(r['offset'], 16), mode, base, f"entry ({r['reason']})"))
    return out


def noreturn() -> set[tuple[str, int]]:
    with (M.REPO / 'annotations/noreturn.csv').open() as f:
        return {(r['module'], int(r['offset'], 16)) for r in csv.DictReader(f)}


class Unit:
    """One code unit: its bytes, relocation words, and the decoded map."""

    def __init__(self, name: str, data: bytes, fixups: set[int], smc: list[tuple[int, int]] = ()):
        self.name, self.data, self.fixups, self.smc = name, data, fixups, list(smc)
        self.cls = bytearray(len(data))
        self.mode = bytearray(len(data))
        self.insn: dict[int, tuple] = {}     # offset -> (mode, base, capstone insn)
        self.succ: dict[int, list[int]] = {}
        self.kind: dict[int, str] = {}       # offset -> 'indirect', 'return', 'int', 'switch'
        self.conflicts: list[tuple[int, str]] = []
        self.smc_conflicts = 0
        self.far_refs: list[tuple[int, int, int, str]] = []
        self.switches: list[tuple[int, int, int, int]] = []  # site, from, to, target
        self.work: list[tuple[int, int, int, str]] = []
        self.origin: dict[int, str] = {}     # offset -> how the descent reached it
        self.inline: set[int] = set()        # callees returning past an ASCIIZ
        self.strings: list[tuple[int, int]] = []
        self.tables: dict[tuple[int, int], int] = {}
        self.table_sites: dict[int, tuple[int, int]] = {}
        self.const_sites: dict[int, list[int]] = {}
        self.stored: dict[int, int] = {}     # code pointer -> the store that names it
        self.md = {REAL: capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_16),
                   PM16: capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_16),
                   PM32: capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)}
        for md in self.md.values():
            md.detail = True

    def in_smc(self, off: int) -> bool:
        return any(lo <= off <= hi for lo, hi in self.smc)

    def conflict(self, off: int, why: str) -> None:
        if self.in_smc(off):
            self.smc_conflicts += 1
        else:
            self.conflicts.append((off, why))

    def seed(self, off: int, mode: int, base: int, why: str) -> None:
        self.work.append((off, mode, base, why))

    def run(self, stop_calls: set[int]) -> None:
        while self.work:
            off, mode, base, why = self.work.pop()
            while True:
                if not 0 <= off < len(self.data):
                    self.conflict(off, f'outside the unit ({why})')
                    break
                if off in self.insn:
                    if self.insn[off][0] != mode:
                        self.conflict(off, f'decoded as {MODE_NAME[self.insn[off][0]]}, '
                                           f'reached as {MODE_NAME[mode]} ({why})')
                    break
                if self.cls[off] in (BODY, DATA):
                    self.conflict(off, f'inside an instruction ({why})')
                    break
                ip = off - base
                i = next(self.md[mode].disasm(bytes(self.data[off:off + 15]), ip), None)
                if i is None or off + i.size > len(self.data):
                    self.conflict(off, f'no instruction ({why})')
                    break
                if any(self.cls[off + k] for k in range(1, i.size)) or \
                        any(self.cls[off + k] == START for k in range(1, i.size)):
                    self.conflict(off, f'overlaps decoded bytes ({why})')
                    break
                self.insn[off] = (mode, base, i)
                self.origin[off] = why
                self.cls[off] = START
                self.mode[off] = mode
                for k in range(1, i.size):
                    self.cls[off + k] = BODY
                    self.mode[off + k] = mode
                nxt, targets = self.successors(off, mode, base, i, stop_calls)
                after = off + i.size
                if nxt and i.mnemonic == 'call' and targets and targets[0][0] in self.inline:
                    end = self.data.index(0, after) + 1
                    for k in range(after, end):
                        if self.cls[k] in (START, BODY):
                            self.conflict(k, f'inline string over code ({self.name}+{off:X})')
                        self.cls[k] = DATA
                    self.strings.append((after, end))
                    after = end
                if nxt and self.kind.get(off) == 'pe':
                    mode = self.pe_mode(off, mode)
                    if mode is None:
                        nxt = False
                self.succ[off] = [t for t, _, _ in targets] + ([after] if nxt else [])
                for t, tm, tb in targets:
                    self.seed(t, tm, tb, f'{self.name}+{off:X}')
                if not nxt:
                    break
                why = f'after {self.name}+{off:X}'
                off = after

    def pe_mode(self, off: int, mode: int) -> int | None:
        """The mode after `mov cr0, eax`: PE set by `or eax/ax/al, imm` with bit 0, or cleared
        by `and eax/ax/al, imm` without it, as the instruction just before (the code continues
        with the same CS). Decoded here: a traced seed may reach the switch first."""
        for k in range(2, 8):
            i = next(self.md[mode].disasm(bytes(self.data[off - k:off]), 0), None)
            if i is None or i.size != k or i.mnemonic not in ('or', 'and') \
                    or i.op_str.split(',')[0] not in ('eax', 'ax', 'al') \
                    or len(i.operands) != 2 or i.operands[1].type != x86.X86_OP_IMM:
                continue
            imm = i.operands[1].imm
            new = (PM16 if mode == REAL else mode) if i.mnemonic == 'or' and imm & 1 else \
                REAL if i.mnemonic == 'and' and not imm & 1 else mode
            if new != mode:
                self.switches.append((off, mode, new, off + self.insn[off][2].size))
            return new
        return None

    def far(self, off: int, mode: int, i, seg: int, target: int, seg_at: int):
        """A direct far transfer -> (offset, mode, base) or None."""
        if seg_at in self.fixups:
            to = (REAL, seg * 16)
        elif mode != REAL or seg in SELECTOR:
            to = SELECTOR.get(seg)
        else:
            to = None
        if to is None:
            self.far_refs.append((off, seg, target, 'unresolved'))
            return None
        dst = to[1] + target
        self.far_refs.append((off, seg, target, f'{MODE_NAME[to[0]]} {dst:05X}'))
        if to[0] != mode:
            self.switches.append((off, mode, to[0], dst))
            self.kind[off] = 'switch'
        return dst, to[0], to[1]

    def successors(self, off: int, mode: int, base: int, i, stop_calls: set[int]):
        """(falls through, [(target, mode, base)]) of a decoded instruction."""
        m, ops = i.mnemonic, i.operands
        wrap = 0xFFFF if mode != PM32 else 0xFFFFFFFF
        if m in STOPS:
            self.kind[off] = 'return'
            return False, []
        if self.in_smc(off) and (m in ('ljmp', 'lcall', 'jmp', 'call') or m.startswith(CONDITIONAL)):
            self.kind[off] = 'indirect'    # its target field is written at run time
            return m != 'jmp' and m != 'ljmp' and off not in stop_calls, []
        if m in ('ljmp', 'lcall') and len(ops) == 1:   # through memory
            self.kind[off] = 'indirect'
            return m == 'lcall' and off not in stop_calls, []
        if m in ('ljmp', 'lcall'):
            seg, target = ops[0].imm & 0xFFFF, ops[1].imm & wrap
            # EA/9A [66] offset, segment: the segment word is the last two bytes
            to = self.far(off, mode, i, seg, target, off + i.size - 2)
            return m == 'lcall' and off not in stop_calls, [to] if to else []
        if m in ('jmp', 'call') or m.startswith(CONDITIONAL) or m in ('jcxz', 'jecxz'):
            if ops and ops[0].type == x86.X86_OP_IMM:
                t = base + (ops[0].imm & wrap)
                falls = m != 'jmp' and not (m == 'call' and off in stop_calls)
                return falls, [(t, mode, base)]
            self.kind[off] = 'indirect'
            if ops and ops[0].type == x86.X86_OP_REG:
                to = self.computed(off, mode, base, i)
                return m == 'call' and off not in stop_calls, to
            return m == 'call' and off not in stop_calls, []
        if m == 'mov' and i.op_str.startswith('cr0,'):
            self.kind[off] = 'pe'
            return True, []
        if m in ('int', 'int3', 'into'):
            self.kind[off] = 'int'
            return off not in stop_calls, []
        return True, []

    def constants(self, off: int, reg: str, mode: int, base: int) -> list[int]:
        """Every `mov reg, imm` in the straight run of up to six instructions before off,
        stopping at any other write of reg or a transfer that does not fall through: the
        values reg can hold at off when a conditional jump skips one of them."""
        out, at = [], off
        for _ in range(6):
            prev = next((k for k in range(at - 1, at - 16, -1) if k in self.insn
                         and k + self.insn[k][2].size == at), None)
            if prev is None:
                break
            p = self.insn[prev][2]
            if p.mnemonic in ('jmp', 'ret', 'call', 'ljmp', 'lcall', 'iretd', 'iret', 'retf'):
                break
            writes = p.operands and p.operands[0].type == x86.X86_OP_REG and p.reg_name(p.operands[0].reg) == reg \
                and p.mnemonic not in ('cmp', 'test', 'push')
            if writes:
                if p.mnemonic == 'mov' and p.operands[1].type == x86.X86_OP_IMM:
                    t = base + (p.operands[1].imm & (0xFFFFFFFF if mode == PM32 else 0xFFFF))
                    if 0 <= t < len(self.data):
                        out.append(t)
                        if not any(self.insn[k][2].mnemonic.startswith(CONDITIONAL)
                                   for k in range(prev + p.size, off) if k in self.insn):
                            break
                        at = prev
                        continue
                return []
            at = prev
        return out

    def pointer_locations(self) -> tuple[set[int], set[int]]:
        """Slots ([disp]) and tables ([idx*4+disp]) that indirect calls and jumps read their
        target from, directly or by `mov reg,[...]` within three instructions before `call/jmp reg`."""
        slots, tables = set(), set()

        def note(mem):
            if mem.base == 0 and mem.index == 0:
                slots.add(mem.disp & 0xFFFFFFFF)
            elif mem.base == 0 and mem.scale == 4:
                tables.add(mem.disp & 0xFFFFFFFF)
        for off, kind in self.kind.items():
            mode, base, i = self.insn[off]
            if kind != 'indirect' or mode != PM32 or i.mnemonic not in ('call', 'jmp'):
                continue
            op = i.operands[0]
            if op.type == x86.X86_OP_MEM:
                note(op.mem)
                continue
            reg, at = i.op_str, off
            for _ in range(3):
                prev = next((k for k in range(at - 1, at - 16, -1) if k in self.insn
                             and k + self.insn[k][2].size == at), None)
                if prev is None:
                    break
                p = self.insn[prev][2]
                if p.mnemonic == 'mov' and p.op_str.startswith(reg + ',') and p.operands[1].type == x86.X86_OP_MEM:
                    note(p.operands[1].mem)
                    break
                at = prev
        return slots, tables

    def pointer_stores(self) -> int:
        """Seed every immediate stored into a pointer location (`mov dword [slot], imm`,
        `mov dword [idx*4+table], imm`); returns how many seeds are new."""
        slots, tables = self.pointer_locations()
        new = 0
        for off, (mode, base, i) in list(self.insn.items()):
            if mode != PM32 or i.mnemonic != 'mov' or len(i.operands) != 2 \
                    or i.operands[0].type != x86.X86_OP_MEM or i.operands[1].type != x86.X86_OP_IMM \
                    or i.operands[0].size != 4:
                continue
            mem = i.operands[0].mem
            disp = mem.disp & 0xFFFFFFFF
            hit = (mem.base == 0 and mem.index == 0 and disp in slots) or \
                (mem.base == 0 and mem.scale == 4 and disp in tables)
            t = base + (i.operands[1].imm & 0xFFFFFFFF)
            if hit and 0 <= t < len(self.data) and t not in self.insn and t not in self.stored:
                self.stored[t] = off
                self.seed(t, mode, base, f'pointer stored at {self.name}+{off:X}')
                new += 1
        return new

    def computed(self, off: int, mode: int, base: int, i) -> list[tuple[int, int, int]]:
        """Static targets of `jmp/call reg`: `mov reg, imm` just before it (the constant);
        `lea reg,[reg*S+D]` within four instructions with an annotated table (every entry);
        and `push imm` just before a jump (the return address it leaves)."""
        reg, out, at = i.op_str, [], off
        consts = self.constants(off, reg, mode, base)
        if consts:
            self.const_sites[off] = consts
            return [(t, mode, base) for t in consts]
        if i.mnemonic != 'jmp':
            return []
        for _ in range(4):
            prev = next((k for k in range(at - 1, at - 16, -1) if k in self.insn
                         and k + self.insn[k][2].size == at), None)
            if prev is None:
                break
            p = self.insn[prev][2]
            if p.mnemonic == 'push' and p.operands[0].type == x86.X86_OP_IMM and not out:
                ret = base + (p.operands[0].imm & 0xFFFFFFFF)
                if 0 <= ret < len(self.data):
                    out.append((ret, mode, base))
            if p.mnemonic == 'lea' and p.op_str.startswith(reg + ','):
                mem = p.operands[1].mem
                key = (base + (mem.disp & 0xFFFFFFFF), mem.scale)
                if p.reg_name(mem.index) == reg and not mem.base and key in self.tables:
                    self.table_sites[off] = key
                    out += [(key[0] + k * key[1], mode, base) for k in range(self.tables[key])]
                break
            at = prev
        return out

    def mark_executed(self, starts: dict[int, int]) -> list[tuple[int, str]]:
        """Executed classes from traced starts (offset -> mode bits); returns failures."""
        bad = []
        for off, bits in sorted(starts.items()):
            if off not in self.insn:
                if not self.in_smc(off):
                    bad.append((off, 'traced start not decoded'))
                continue
            mode, _, i = self.insn[off]
            if not bits & mode:
                bad.append((off, f'traced {bits}, decoded {MODE_NAME[mode]}'))
            self.cls[off] = XSTART
            for k in range(1, i.size):
                self.cls[off + k] = XBODY
        return bad


def traced_starts(traces: list[Path], stub_lo: int, stub_hi: int, stub_root: tuple[int, int],
                  ) -> tuple[dict[int, int], dict[int, int], list[tuple[int, int, int]]]:
    """Root starts (offset -> mode bits), stub starts, and executed bytes elsewhere."""
    root, stub, other = defaultdict(int), defaultdict(int), []
    s_lo, s_hi = stub_root
    for t in traces:
        bm = t / f'executed-{M.ROOT}.bin'
        for off, bits in enumerate(bm.read_bytes() if bm.exists() else b''):
            if not bits:
                continue
            if s_lo <= off < s_hi and bits & REAL:
                stub[off - s_lo] |= REAL
                bits &= ~REAL
            if bits:
                root[off] |= bits
        with (t / 'executed-other.csv').open() as f:
            for r in csv.DictReader(f):
                lo, hi, modes = int(r['first_linear'], 16), int(r['last_linear'], 16), int(r['modes'])
                if stub_lo <= lo and hi < stub_hi:
                    for a in range(lo, hi + 1):
                        stub[a - stub_lo] |= modes
                else:
                    other.append((lo, hi, modes))
    return dict(root), dict(stub), other


def idt_seeds(traces: list[Path]) -> list[tuple[int, int, int, str]]:
    """Every IDT gate in the last protected-mode snapshot of the corpus."""
    snaps = sorted((s for t in traces for s in t.glob('snap-*')
                    if (s / 'regs.txt').exists() and 'pmode=1' in (s / 'regs.txt').read_text()),
                   key=lambda s: int(dict(kv.split('=') for kv in (s / 'regs.txt').read_text().split())['icount']))
    if not snaps:
        raise SystemExit('MAP / NO PROTECTED-MODE SNAPSHOT IN THE CORPUS')
    snap = snaps[-1]
    regs = dict(kv.split('=') for kv in (snap / 'regs.txt').read_text().split())
    load = int(regs['load_seg'], 16) * 16
    ram = (snap / 'ram.bin').read_bytes()
    seeds = []
    for v in range(256):
        sel, kind, off = R.gate(ram[load + R.IDT + v * 8:load + R.IDT + v * 8 + 8])
        if sel in SELECTOR:
            mode, base = SELECTOR[sel]
            seeds.append((base + off, mode, base, f'gate {v:02X}'))
    return seeds


def interrupt_targets(traces: list[Path]) -> set[int]:
    return {int(r['target_offset'], 16) for r in M.csv_rows(traces, 'interrupts.csv')
            if r['target_module'] == M.ROOT}


def stub_unit(ref: Path) -> tuple[Unit, int]:
    data = (ref / M.ROOT).read_bytes()
    hdr = struct.unpack_from('<H', data, 8)[0] * 16
    ip, cs = struct.unpack_from('<HH', data, 0x14)
    return Unit('stub', data[hdr + cs * 16:], set()), ip


def build(traces: list[Path], ref: Path = M.REF, traced: bool = True) -> dict:
    root_mod = R.root(ref)
    root = Unit(M.ROOT, root_mod.data, set(root_mod.fixups), smc_regions())
    root.inline = inline_args()
    root.tables = computed_jumps()
    stub, stub_ip = stub_unit(ref)
    data = (ref / M.ROOT).read_bytes()
    cs = struct.unpack_from('<H', data, 0x16)[0]
    stub_root = (cs * 16, cs * 16 + len(stub.data))
    regs0 = next(iter(traces[0].glob('snap-*/regs.txt'))).read_text()
    load = int(dict(kv.split('=') for kv in regs0.split())['load_seg'], 16)
    stub_lo, stub_hi = R.stub(load, ref)
    nr = noreturn()
    root.seed(R.ENTRY[0] * 16 + R.ENTRY[1], REAL, R.ENTRY[0] * 16, 'unpacked entry')
    root.seed(R.PM_ENTRY, PM32, R.PM_BASE, 'protected-mode entry')
    gates = idt_seeds(traces)
    for s in gates:
        root.seed(*s)
    for s in entries():
        root.seed(*s)
    stub.seed(stub_ip, REAL, 0, 'stub entry')
    starts, stub_starts, other = traced_starts(traces, stub_lo, stub_hi, stub_root)
    if traced:
        for off, bits in starts.items():
            for mode in (REAL, PM16, PM32):
                if bits & mode:
                    base = R.PM_BASE if mode == PM32 else 0
                    root.seed(off, mode, base, 'traced')
                    break
        for off, bits in stub_starts.items():
            stub.seed(off, REAL, 0, 'traced')
    stops = {o for m, o in nr if m == M.ROOT}
    root.run(stops)
    while root.pointer_stores():
        root.run(stops)
    stub.run(set())
    return {'root': root, 'stub': stub, 'starts': starts, 'stub_starts': stub_starts,
            'other': other, 'stub_root': stub_root, 'gates': gates}


def check(traces: list[Path], mp: dict) -> list[str]:
    root, stub = mp['root'], mp['stub']
    fails = []
    for unit, starts in ((root, mp['starts']), (stub, mp['stub_starts'])):
        for off, why in unit.mark_executed(starts):
            fails.append(f'{unit.name}+{off:05X}: {why}')
        for off, why in unit.conflicts:
            fails.append(f'{unit.name}+{off:05X}: conflict: {why}')
    for lo, hi, modes in mp['other']:
        if lo < BIOS:
            fails.append(f'executed outside the root, the stub and the BIOS: {lo:06X}-{hi:06X}')
    entries = interrupt_targets(traces)
    s_lo, s_hi = mp['stub_root']
    unexplained = defaultdict(int)
    for fm, fo, tm, to in M.edges(traces):
        if fm != M.ROOT or tm != M.ROOT or fo == to:
            continue
        if to in entries:
            continue
        ok = False
        for unit, delta in ((root, 0), (stub, s_lo)):
            a, b = fo - delta, to - delta
            if a in unit.succ and (b in unit.succ[a] or unit.kind.get(a) in ('indirect', 'return', 'int')):
                ok = True
            if a in unit.insn and unit.in_smc(a):
                ok = True
        if not ok and s_lo <= fo < s_hi and s_lo <= to < s_hi:
            ok = (fo - s_lo) in stub.insn and (to - s_lo) in stub.succ.get(fo - s_lo, ())
        if not ok:
            unexplained[(fo, to)] += 1
    for (fo, to) in sorted(unexplained):
        fails.append(f'{M.ROOT}+{fo:05X} -> {to:05X}: traced edge with no static reason')
    used = set(root.table_sites.values())
    for (disp, scale), n in sorted(root.tables.items()):
        if (disp, scale) not in used:
            fails.append(f'annotations/computed-jumps.csv {disp:05X}*{scale}: matches no decoded `lea`/`jmp reg` site')
    for fm, fo, tm, to in M.edges(traces):
        key = root.table_sites.get(fo) if fm == tm == M.ROOT else None
        if key and to not in {key[0] + k * key[1] for k in range(root.tables[key])}:
            fails.append(f'{M.ROOT}+{fo:05X} -> {to:05X}: traced target outside its table {key[0]:05X}*{key[1]}')
    called = {t for off, (mode, base, i) in root.insn.items() if i.mnemonic == 'call' for t in root.succ.get(off, ())}
    for callee in sorted(root.inline):
        if callee not in called:
            fails.append(f'annotations/inline-args.csv {callee:05X}: not a decoded call target')
    return fails


def indirect_rows(traces: list[Path], root: Unit) -> list[tuple]:
    targets = defaultdict(set)
    for fm, fo, tm, to in M.edges(traces):
        if fm == M.ROOT and root.kind.get(fo) == 'indirect':
            i = root.insn[fo][2]
            if not (i.mnemonic == 'call' and to == fo + i.size):
                targets[fo].add(f'{tm}+{to:05X}' if tm != M.ROOT else f'{to:05X}')
    rows = []
    for off in sorted(o for o, k in root.kind.items() if k == 'indirect'):
        mode, _, i = root.insn[off]
        rows.append((M.ROOT, f'{off:05X}', f'{MODE_NAME[mode]} {i.mnemonic} {i.op_str}',
                     int(root.cls[off] == XSTART), ' '.join(sorted(targets[off]))))
    return rows


def loops(unit: Unit) -> list[tuple[int, int]]:
    """(head, branch site) of every backward direct branch in the same mode."""
    out = []
    for off, (mode, base, i) in unit.insn.items():
        if i.mnemonic in ('call', 'lcall') or unit.kind.get(off) in ('indirect', 'switch', 'pe'):
            continue
        for t in unit.succ.get(off, ()):
            if t <= off and t != off + i.size and t in unit.insn and unit.insn[t][0] == mode:
                out.append((t, off))
    return sorted(set(out))


SYNC = M.REPO / 'manifest/sync-set.txt'
FRAME = 0x1B674            # the frame counter, DS 19E74h (DS offset + 1800h)
WATCH = (0x1B66C, 12)      # the corpus's read watch: the counter and its read neighbours (control)


def frame_counter(traces: list[Path], root: Unit) -> tuple[dict, list[str]]:
    """Readers of the frame counter in the corpus (every run's watched-reads.csv, read watch
    WATCH) beside the control: game reads of the watched neighbours must be seen, or the
    watch proves nothing. Also every decoded root instruction whose displacement or
    immediate is the counter's DS offset."""
    fails, counter, control = [], defaultdict(int), defaultdict(int)
    for t in traces:
        if not (t / 'watched-reads.csv').exists():
            fails.append(f'{t.parent.name}: no watched-reads.csv (make map-corpus sets the read watch)')
    for r in M.csv_rows(traces, 'watched-reads.csv'):
        if r['reader_module'] != M.ROOT:
            continue
        off, at = int(r['offset'], 16), int(r['reader_offset'], 16)
        if not WATCH[0] <= off < WATCH[0] + WATCH[1]:
            fails.append(f'watched read at {off:05X} outside the read watch {WATCH[0]:05X}:{WATCH[1]}')
        (counter if FRAME <= off < FRAME + 4 else control)[at] += int(r['count'])
    if not control:
        fails.append('no game read of the frame counter\'s neighbours: the read watch has no control')
    refs = sorted(off for off, (mode, base, i) in root.insn.items()
                  if mode == PM32 and any((op.type == x86.X86_OP_MEM and op.mem.disp == FRAME - R.PM_BASE)
                                          or (op.type == x86.X86_OP_IMM and op.imm == FRAME - R.PM_BASE)
                                          for op in i.operands))
    return {'readers': dict(counter), 'control': dict(control), 'refs': refs}, fails


def sync_points(mp: dict) -> list[tuple[int, str]]:
    """The sync set (port plan F1): every loop head of the decoded root, every mode-switch
    site, and every IDT gate entry (the interrupt entries and the reflector's 16-bit gates)."""
    root = mp['root']
    out = {h: 'loop' for h, _ in loops(root)}
    for off, *_ in root.switches:
        out.setdefault(off, 'switch')
    for off, *_ in mp['gates']:
        out.setdefault(off, 'gate')
    return sorted(out.items())


def poll_file(points: list[tuple[int, str]]) -> str:
    """The COM_POLLS file (dosbox-x-com-*.patch reads `module,0xoffset` lines)."""
    return 'module,offset,kind\n' + ''.join(f'{M.ROOT},0x{o:05x},{k}\n' for o, k in points)


def fnv(text: str) -> str:
    """The tracer's polls= digest: FNV-1a 64 over the file's bytes."""
    h = 0xcbf29ce484222325
    for b in text.encode():
        h = ((h ^ b) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return f'{h:016x}'


def coverage(unit: Unit) -> dict[str, int]:
    c = [0] * 6
    for b in unit.cls:
        c[b] += 1
    return {'bytes': len(unit.cls), 'unknown': c[0], 'static': c[1] + c[2], 'executed': c[3] + c[4],
            'data': c[5]}


def write(mp: dict, static: dict, traces: list[Path], annotations: bool) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    root, stub = mp['root'], mp['stub']
    (OUT / f'{M.ROOT}.cls').write_bytes(root.cls)
    (OUT / 'stub.cls').write_bytes(stub.cls)
    (OUT / 'modes.bin').write_bytes(root.mode)
    with (OUT / 'coverage.csv').open('w') as f:
        w = csv.writer(f)
        w.writerow(['unit', 'pass', 'bytes', 'unknown', 'decoded_static', 'decoded_executed'])
        for name, m in (('traced+static', mp), ('static only', static)):
            for u in (m['root'], m['stub']):
                c = coverage(u)
                w.writerow([u.name, name, c['bytes'], c['unknown'], c['static'], c['executed']])
    with (OUT / 'conflicts.csv').open('w') as f:
        w = csv.writer(f)
        w.writerow(['unit', 'offset', 'why'])
        for u in (root, stub):
            w.writerows((u.name, f'{o:05X}', why) for o, why in u.conflicts)
    with (OUT / 'far-refs.csv').open('w') as f:
        w = csv.writer(f)
        w.writerow(['unit', 'offset', 'segment', 'target', 'resolved'])
        for u in (root, stub):
            w.writerows((u.name, f'{o:05X}', f'{s:04X}', f'{t:X}', r) for o, s, t, r in u.far_refs)
    with (OUT / 'switches.csv').open('w') as f:
        w = csv.writer(f)
        w.writerow(['module', 'offset', 'from', 'to', 'target', 'instruction', 'executed'])
        for o, a, b, t in sorted(set(root.switches)):
            i = root.insn[o][2]
            w.writerow([M.ROOT, f'{o:05X}', MODE_NAME[a], MODE_NAME[b], f'{t:05X}',
                        f'{i.mnemonic} {i.op_str}', int(root.cls[o] == XSTART)])
    rows = indirect_rows(traces, root)
    for path in [OUT / 'indirect.csv'] + ([M.REPO / 'annotations/indirect.csv'] if annotations else []):
        with path.open('w') as f:
            w = csv.writer(f)
            w.writerow(['module', 'offset', 'instruction', 'executed', 'traced_targets'])
            w.writerows(rows)
    with (OUT / 'loops.csv').open('w') as f:
        w = csv.writer(f)
        w.writerow(['module', 'head', 'branch', 'mode', 'executed'])
        for h, s in loops(root):
            w.writerow([M.ROOT, f'{h:05X}', f'{s:05X}', MODE_NAME[root.mode[h]], int(root.cls[h] == XSTART)])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--corpus', default='map', help='run name base under ref/dosbox/runs (make map-corpus)')
    ap.add_argument('--annotations', action='store_true', help='also write annotations/indirect.csv')
    ap.add_argument('--freeze', action='store_true', help='record the sync set in manifest/sync-set.txt')
    args = ap.parse_args()
    traces = corpus(args.corpus)
    static = build(traces, traced=False)
    mp = build(traces)
    fails = check(traces, mp)
    write(mp, static, traces, args.annotations)
    for name, m in (('static only', static), ('traced+static', mp)):
        for u in (m['root'], m['stub']):
            c = coverage(u)
            print(f"{u.name:13} {name:14} {c['bytes']:7} bytes: {c['static'] + c['executed']:7} decoded, "
                  f"{c['executed']:6} executed, {c['unknown']:7} unknown")
    root = mp['root']
    print(f"switches {len(set(root.switches))}, indirect sites "
          f"{sum(1 for k in root.kind.values() if k == 'indirect')}, loop heads {len({h for h, _ in loops(root)})}, "
          f"self-modified conflicts {root.smc_conflicts}, traces {len(traces)}")
    fc, fc_fails = frame_counter(traces, root)
    fails += fc_fails
    print(f"frame counter DS {FRAME - R.PM_BASE:X}h: game readers "
          f"{' '.join(f'+{o:05X}' for o in sorted(fc['readers'])) or 'none'}; control (neighbour) readers "
          f"{' '.join(f'+{o:05X}' for o in sorted(fc['control'])) or 'none'}; decoded references "
          f"{' '.join(f'+{o:05X}' for o in fc['refs']) or 'none'}")
    points = sync_points(mp)
    text = poll_file(points)
    (OUT / 'poll-points.csv').write_text(text)
    kinds = {k: sum(1 for _, x in points if x == k) for k in ('loop', 'switch', 'gate')}
    record = f'polls={fnv(text)}\npoints={len(points)}\n' + ''.join(f'{k}={n}\n' for k, n in kinds.items())
    if args.freeze:
        SYNC.write_text(record)
    frozen = SYNC.read_text() if SYNC.exists() else ''
    print(f"sync set: polls={fnv(text)}, {len(points)} points ({', '.join(f'{k} {n}' for k, n in kinds.items())})"
          f"{'' if frozen == record else ' DIFFERS FROM manifest/sync-set.txt'}")
    if frozen != record:
        fails.append('the sync set differs from manifest/sync-set.txt (a deliberate change: --freeze)')
    for line in fails[:40]:
        print('FAIL', line)
    if len(fails) > 40:
        print(f'FAIL ... {len(fails) - 40} more')
    print(f"MAP {'FAIL' if fails else 'PASS'}: {len(fails)} failures; tmp/map")
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
