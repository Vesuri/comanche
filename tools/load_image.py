#!/usr/bin/env python3
# Adapted from X-Wing tools/load_image.py at 7d52e3c: COMANCHE.EXE's LZEXE unpack and protected-mode layout.
"""Rebuild the root image from the files and compare it with a snapshot (gate 1).

The loader model is tools/root_model.py: the LZEXE 0.91 unpack (tools/unlzexe.py) of
COMANCHE.EXE at the load segment, each relocation word += load segment.

Every snapshot residency row is compared with the rebuilt bytes; bytes of a row past the
end of the load image are counted as beyond. A byte that differs from the model must
have a CPU writer since its load (snapshot writes.csv) or be the byte the last traced
DOS read put there (reads.bin). A writer is the game's own code or system code (module
"-": the BIOS, DOS and the interrupt frames they push on the game's stack), except the
LZEXE stub: a byte whose last writer is the stub's relocated copy (tools/root_model.py
stub()) must equal the model, because the stub's output is what the model claims.
Bytes the game wrote are split into executed instruction bytes (trace bitmap + Capstone
length: self-modifying code, summarised by writer) and data.

A snapshot with descriptor tables (GDTR set, or protected mode) must also match the
model's protected-mode layout: the GDTR and IDTR, every descriptor, every IDT gate's kind
and target, and the 32-bit code segment's base.

--exact (the unpacked entry, before any game instruction): no byte may differ at all.
Exit 1 on any unexplained byte or layout difference.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

import capstone

import comanche_model as M
import root_model as R


def dos_reads(trace: Path, until: int) -> dict[int, int]:
    """Linear address -> byte from the last traced DOS read before `until`."""
    payload = (trace / 'reads.bin').read_bytes()
    out = {}
    for row in M.events(trace, ('read',)):
        if int(row[0]) > until:
            break
        name, *kv = row[4].split()
        kv = dict(x.split('=') for x in kv)
        lin, got, offset = int(kv['linear'], 16), int(kv['got']), int(kv['data'])
        data = payload[offset:offset + got]
        if len(data) != got:
            raise ValueError(f'{trace}: {name} read: expected {got} bytes, got {len(data)}')
        for k, byte in enumerate(data):
            out[lin + k] = byte
    return out


def code_bytes(image: bytes, bitmap: bytes) -> set[int]:
    """Module offsets covered by executed instructions (lengths from Capstone): 16-bit
    code below the protected-mode segment, 32-bit in it."""
    md16 = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_16)
    md32 = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
    cover = set()
    for off, hit in enumerate(bitmap):
        if hit and off < len(image):
            md = md32 if off >= R.PM_BASE else md16
            insn = next(md.disasm(bytes(image[off:off + 16]), 0), None)
            cover.update(range(off, off + (insn.size if insn else 1)))
    return cover


def regs_of(snap: Path) -> dict[str, str]:
    return dict(kv.split('=') for kv in (snap / 'regs.txt').read_text().split())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('snapshot', type=Path, help='ref/dosbox/runs/<run>/trace/snap-<name>')
    ap.add_argument('--ref', type=Path, default=M.REF)
    ap.add_argument('--exact', action='store_true', help='no byte may differ from the model')
    ap.add_argument('-v', '--verbose', action='store_true')
    args = ap.parse_args()
    snap, trace = args.snapshot, args.snapshot.parent
    regs = regs_of(snap)
    load, until = int(regs['load_seg'], 16), int(regs['icount'])
    ram = (snap / 'ram.bin').read_bytes()
    root = R.root(args.ref)
    img = M.relocated(root, load)
    stub_lo, stub_hi = R.stub(load, args.ref)
    read = dos_reads(trace, until)
    writer, by_stub, by_system = {}, set(), set()
    with (snap / 'writes.csv').open() as f:
        for r in csv.DictReader(f):
            off = int(r['writer_offset'], 16)
            stub = r['writer_module'] == '-' and stub_lo <= off < stub_hi
            w = f"{r['writer_module']}+{off:05X}"
            for a in range(int(r['first_linear'], 16), int(r['last_linear'], 16) + 1):
                if stub:
                    by_stub.add(a)
                elif r['writer_module'] == M.ROOT:
                    writer[a] = w
                else:
                    by_system.add(a)
    bm = trace / f'executed-{M.ROOT}.bin'
    cover = None
    smc = Counter()
    failed = False
    print(f'load segment {load:04X}, LZEXE stub at {stub_lo:06X}-{stub_hi:06X}')
    print(f"{'module':12} {'linear':>13} {'bytes':>7} {'same':>7} {'stub':>7} {'code-wr':>7} "
          f"{'data-wr':>7} {'sys-wr':>6} {'beyond':>6} {'unexpl':>6}")
    with (snap / 'residency.csv').open() as f:
        rows = list(csv.DictReader(f))
    if not rows:
        print('no resident module')
        failed = True
    for r in rows:
        mod = r['module']
        lo, hi = int(r['first_para'], 16) * 16, (int(r['last_para'], 16) + 1) * 16
        if mod != M.ROOT:
            print(f'{mod:12} {lo:06X}-{hi:06X} no loader model')
            failed = True
            continue
        moff = int(r['module_offset'], 16)
        same = stubbed = code_wr = data_wr = sys_wr = beyond = 0
        bad = []
        for k in range(hi - lo):
            off, a = moff + k, lo + k
            if not 0 <= off < len(img):
                beyond += 1  # past the end of the load image: the loader wrote nothing
                continue
            if img[off] == ram[a]:
                same += 1
                stubbed += a in by_stub
            elif args.exact or a in by_stub:
                bad.append(off)
            elif a in by_system:
                sys_wr += 1
            elif a not in writer:
                if read.get(a) == ram[a]:
                    data_wr += 1
                else:
                    bad.append(off)
            else:
                if cover is None:
                    cover = code_bytes(img, bm.read_bytes() if bm.exists() else b'')
                if off in cover:
                    code_wr += 1
                    smc[writer[a]] += 1
                else:
                    data_wr += 1
        failed |= bool(bad)
        print(f'{mod:12} {lo:06X}-{hi:06X} {hi - lo:7} {same:7} {stubbed:7} {code_wr:7} {data_wr:7} '
              f'{sys_wr:6} {beyond:6} {len(bad):6}')
        if bad and (args.verbose or len(bad) <= 8):
            print('  unexplained at', ' '.join(f'{o:05X}' for o in bad[:32]))
    if smc:
        shown = sorted(smc.items()) if args.verbose else sorted(smc.items(), key=lambda kv: -kv[1])[:4]
        print(f'self-modified {M.ROOT} executed bytes: {sum(smc.values())} by {len(smc)} writers, '
              + ', '.join(f'{w} ({n})' for w, n in shown) + ('' if args.verbose or len(smc) <= 4 else ', ...'))
    if regs['pmode'] == '1' or int(regs['gdt_base'], 16):
        layout = R.layout_problems(regs, ram, len(img))
        for p in layout:
            print('layout:', p)
        failed |= bool(layout)
        print(f"layout: {'differs' if layout else 'GDT, IDT and code segment as the model'}")
    print('gate: FAIL' if failed else
          'gate: every byte matches the file + loader model or has a CPU writer')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
