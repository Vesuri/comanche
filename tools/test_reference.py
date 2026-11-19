#!/usr/bin/env python3
"""Planted defects for gate 1's checks (tools/reference.py, tools/load_image.py): each must fail.

Runs the m01-boot and m10-mission-start milestones once (about 30 s: the unpacked entry,
the protected-mode entry and the mission's protected-mode state with self-modified code
and a written file), checks that the clean runs pass and match their pins, then plants
each defect into a fresh copy of a run and requires reference.check() or compare() to
report it. Prints REFERENCE SABOTAGE PASS; removes its runs.
"""

from __future__ import annotations

import csv
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import reference as F
import root_model as R

BOOT, MISSION = 'm01-boot', 'm10-mission-start'


def regs(snap: Path) -> dict[str, str]:
    return F.regs_of(snap)


def set_reg(snap: Path, key: str, value: str) -> None:
    text = (snap / 'regs.txt').read_text().split()
    (snap / 'regs.txt').write_text(' '.join(f'{key}={value}' if t.startswith(key + '=') else t
                                            for t in text) + '\n')


def poke(snap: Path, linear: int, xor: int = 1) -> None:
    ram = bytearray((snap / 'ram.bin').read_bytes())
    ram[linear] ^= xor
    (snap / 'ram.bin').write_bytes(ram)


def load(snap: Path) -> int:
    return int(regs(snap)['load_seg'], 16) * 16


def plants() -> dict[str, tuple[str, callable, str]]:
    """name -> (milestone, mutation of the copied run's trace dir, expected problem text)."""
    def boot0(t): return t / f'snap-{BOOT}-0'
    def boot1(t): return t / f'snap-{BOOT}-1'
    def last(t): return t / f'snap-{MISSION}-1'

    def gdt_access(t):
        poke(last(t), load(last(t)) + R.GDT + 0x20 + 5, 0x08)  # 32-bit code -> data

    def gdt_base(t):
        poke(last(t), load(last(t)) + R.GDT + 0x08 + 2, 0x10)

    def gate(t):
        poke(last(t), load(last(t)) + R.IDT + 0x21 * 8 + 2, 0x08)  # selector 20h -> 28h

    def xms(t):
        ram = bytearray((last(t) / 'ram.bin').read_bytes())
        struct.pack_into('<I', ram, load(last(t)) + R.XMS_BASE, 0x100000)
        (last(t) / 'ram.bin').write_bytes(ram)

    def cs_base(t):
        set_reg(last(t), 'cs_base', f"{int(regs(last(t))['cs_base'], 16) + 16:08x}")

    def gdtr(t):
        set_reg(boot1(t), 'gdt_limit', '0047')

    def unwritten(t):
        # an image byte nobody but the stub wrote, changed after the stub
        snap = last(t)
        lo, hi = R.stub(load(snap) // 16)
        written = set()
        with (snap / 'writes.csv').open() as f:
            for r in csv.DictReader(f):
                if r['writer_module'] != '-' or not lo <= int(r['writer_offset'], 16) < hi:
                    written.update(range(int(r['first_linear'], 16), int(r['last_linear'], 16) + 1))
        a = next(a for a in range(load(snap) + R.ENTRY[1], load(snap) + 0x10000) if a not in written)
        poke(snap, a)

    def duplicate(t):
        shutil.copy(boot0(t) / 'ram.bin', boot1(t) / 'ram.bin')

    def vga(t):
        set_reg(last(t), 'vga_mode', '13')

    def file_gone(t):
        (t.parent / 'c/COMANCHE/COMANCHE.NAM').unlink()

    def vram(t):
        data = bytearray((last(t) / 'vram.bin').read_bytes())
        data[12345] ^= 1
        (last(t) / 'vram.bin').write_bytes(data)

    def dac(t):
        data = bytearray((last(t) / 'dac.bin').read_bytes())
        data[3] ^= 1
        (last(t) / 'dac.bin').write_bytes(data)

    return {
        'a stub-written byte changed at the unpacked entry (--exact)':
            (BOOT, lambda t: poke(boot0(t), load(boot0(t)) + 0x100), 'image proof'),
        'a stub-only image byte changed in the mission': (MISSION, unwritten, 'image proof'),
        'the GDTR limit off by a descriptor': (BOOT, gdtr, 'image proof'),
        'selector 20h made a data segment': (MISSION, gdt_access, 'image proof'),
        'selector 08h base moved': (MISSION, gdt_base, 'image proof'),
        'gate 21h into selector 28h': (MISSION, gate, 'image proof'),
        'the XMS base below the HMA end': (MISSION, xms, 'image proof'),
        'the 32-bit code base moved': (MISSION, cs_base, 'image proof'),
        'a snapshot repeated (no progress)': (BOOT, duplicate, 'did not advance'),
        'the wrong video mode': (MISSION, vga, 'vga mode'),
        'the written file missing': (MISSION, file_gone, 'COMANCHE.NAM differs from its pin'),
        'one VRAM byte changed': (MISSION, vram, 'vram differs from its pin'),
        'one DAC byte changed': (MISSION, dac, 'dac differs from its pin'),
    }


def main() -> int:
    base = 'sab-' + time.strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:6]
    status = subprocess.run([sys.executable, str(F.REPO / 'tools/reference.py'), '--name', base,
                             '--keep', BOOT, MISSION]).returncode
    runs = {n: F.RUNS / f'{base}-{n}' for n in (BOOT, MISSION)}
    try:
        if status:
            print('REFERENCE SABOTAGE FAIL: the clean milestones do not pass', file=sys.stderr)
            return 1
        with F.TABLE.open() as f:
            rows = {r['name']: r for r in csv.DictReader(f)}
        pins = F.read_pins(F.PINS)
        missed = []
        with tempfile.TemporaryDirectory(dir=F.REPO / 'tmp') as tmp:
            for i, (name, (milestone, plant, expect)) in enumerate(plants().items()):
                copy = Path(tmp) / str(i)
                shutil.copytree(runs[milestone], copy)
                plant(copy / 'trace')
                problems, actual = F.check(rows[milestone], copy / 'trace')
                problems += F.compare(actual, pins)
                shutil.rmtree(copy)
                if any(expect in p for p in problems):
                    print(f'caught: {name}: {"; ".join(problems)}')
                else:
                    missed.append(f'{name} ({"; ".join(problems) or "no problem"})')
        if missed:
            print('REFERENCE SABOTAGE FAIL: not caught: ' + ', '.join(missed), file=sys.stderr)
            return 1
        print(f'REFERENCE SABOTAGE PASS: {len(plants())} plants caught')
        return 0
    finally:
        for r in runs.values():
            shutil.rmtree(r, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
