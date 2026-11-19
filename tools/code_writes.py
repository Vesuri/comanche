#!/usr/bin/env python3
"""Classify every CPU write into the root's executed code (gate 2, D16 evidence).

Written for this project after X-Wing's tools/code_writes.py at 7d52e3c (from Secret
Weapons of the Luftwaffe); Comanche has no overlay fixups, and the unpack is the LZEXE
stub's (tools/root_model.py).

Writes come from the trace corpus: each snapshot's writes.csv (last writer per byte) and
code-writes.csv (every write into a paragraph that had executed). Executed instructions
are the traced starts (tools/sweep.py corpus), decoded from the last snapshot's RAM in
their traced mode, so a field is the one that ran. A write into an executed
instruction's bytes is:
  unpack         by the LZEXE stub (its writes are what the image proof checks);
  system         by BIOS or DOS code (module "-");
  self-modified  by the game, inside an annotations/self-modifying.csv region;
and any other game write into executed instruction bytes fails. Game writes beside
executed instructions in executed paragraphs are data.

Output: tmp/map/code-writes.csv (per written instruction: offset, mode, instruction as
it ran, written fields, writers) and a summary. --annotations prints candidate
annotations/self-modifying.csv rows (one per region of nearby written instructions and
writer set): kind `operand` when only immediate or displacement bytes are written,
`form` when opcode or ModRM bytes are.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

import capstone

import comanche_model as M
import root_model as R
import sweep as S

GAP = 0x100   # written instructions closer than this share a region in --annotations


def regs_of(snap: Path) -> dict[str, str]:
    return dict(kv.split('=') for kv in (snap / 'regs.txt').read_text().split())


def last_snapshot(traces: list[Path]) -> Path:
    snaps = [s for t in traces for s in t.glob('snap-*') if regs_of(s)['pmode'] == '1']
    return max(snaps, key=lambda s: int(regs_of(s)['icount']))


def writes(traces: list[Path], stub: tuple[int, int]) -> tuple[dict, set, set]:
    """Root offset -> game writers; offsets the stub wrote; offsets system code wrote."""
    game, by_stub, by_system = defaultdict(set), set(), set()
    for t in traces:
        for snap in t.glob('snap-*'):
            load = int(regs_of(snap)['load_seg'], 16) * 16
            with (snap / 'writes.csv').open() as f:
                for r in csv.DictReader(f):
                    lo, hi = int(r['first_linear'], 16) - load, int(r['last_linear'], 16) - load
                    w, off = r['writer_module'], int(r['writer_offset'], 16)
                    for a in range(lo, hi + 1):
                        if w == M.ROOT:
                            game[a].add(off)
                        elif stub[0] <= off < stub[1]:
                            by_stub.add(a)
                        else:
                            by_system.add(a)
        with (t / 'code-writes.csv').open() as f:
            for r in csv.DictReader(f):
                if r['target_module'] != M.ROOT:
                    continue
                a, w = int(r['target_offset'], 16), int(r['writer_offset'], 16)
                for k in range(int(r['width'])):
                    if r['writer_module'] == M.ROOT:
                        game[a + k].add(w)
                    elif stub[0] <= w < stub[1]:
                        by_stub.add(a + k)
                    else:
                        by_system.add(a + k)
    return game, by_stub, by_system


def fields(i, off: int) -> dict[int, str]:
    """Module offset -> field name for each byte of a decoded instruction. Capstone's field
    offsets are used only when they lie inside the instruction (it leaves them unset on
    some forms); a direct far pointer (EA/9A) is an immediate after the opcode."""
    out = {off + k: 'opcode' for k in range(i.size)}
    raw = bytes(i.bytes)
    if i.mnemonic in ('ljmp', 'lcall') and len(i.operands) == 2:
        op = next(k for k, b in enumerate(raw) if b in (0xEA, 0x9A))
        for k in range(op + 1, i.size):
            out[off + k] = 'imm'
        return out
    for start, size, name in ((i.disp_offset, i.disp_size, 'disp'), (i.imm_offset, i.imm_size, 'imm')):
        if 0 < start and start + size <= i.size:
            for k in range(size):
                out[off + start + k] = name
    return out


def classify(traces: list[Path]) -> tuple[list[dict], list[str], dict[str, int]]:
    mp = S.build(traces)
    root = mp['root']
    snap = last_snapshot(traces)
    regs = regs_of(snap)
    load = int(regs['load_seg'], 16)
    ram = (snap / 'ram.bin').read_bytes()
    stub = R.stub(load)
    game, by_stub, by_system = writes(traces, stub)
    md = {m: capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32 if m == S.PM32 else capstone.CS_MODE_16)
          for m in (S.REAL, S.PM16, S.PM32)}
    for d in md.values():
        d.detail = True
    rows, fails = [], []
    counts = defaultdict(int)
    code = set()
    for off, bits in sorted(mp['starts'].items()):
        mode = S.PM32 if bits & S.PM32 else S.PM16 if bits & S.PM16 else S.REAL
        base = R.PM_BASE if mode == S.PM32 else 0
        at = load * 16 + off
        i = next(md[mode].disasm(ram[at:at + 15], off - base), None)
        if i is None:
            fails.append(f'{M.ROOT}+{off:05X}: executed start does not decode in RAM')
            continue
        f = fields(i, off)
        code.update(f)
        hit = {a: n for a, n in f.items() if a in game}
        for a in f:
            if a in by_stub and a not in game:
                counts['unpack'] += 1
            elif a in by_system and a not in game:
                counts['system'] += 1
        if not hit:
            continue
        inside = all(root.in_smc(a) for a in hit)
        counts['self-modified' if inside else 'unannotated'] += len(hit)
        writers = sorted({w for a in hit for w in game[a]})
        rows.append({'offset': off, 'mode': S.MODE_NAME[mode], 'instruction': f'{i.mnemonic} {i.op_str}',
                     'bytes': i.bytes.hex(), 'fields': ' '.join(sorted(set(hit.values()))),
                     'written': ' '.join(f'{a:05X}' for a in sorted(hit)), 'writers': writers,
                     'annotated': inside})
        if not inside:
            fails.append(f'{M.ROOT}+{off:05X} {i.mnemonic} {i.op_str}: {len(hit)} bytes written by '
                         + ' '.join(f'+{w:05X}' for w in writers) + ' outside annotations/self-modifying.csv')
    counts['data'] = sum(1 for a in game if a not in code)
    return rows, fails, counts


def ranges(offsets: list[int], gap: int = 0x80) -> str:
    """Writer offsets as +A-+B (n) runs."""
    out, run = [], []
    for o in sorted(offsets):
        if run and o - run[-1] > gap:
            out.append(run)
            run = []
        run.append(o)
    if run:
        out.append(run)
    return ' '.join(f'+{r[0]:05X}' if len(r) == 1 else f'+{r[0]:05X}-+{r[-1]:05X} ({len(r)})' for r in out)


def regions(rows: list[dict]) -> list[dict]:
    """Group written instructions by kind and proximity."""
    out = []
    for r in sorted(rows, key=lambda r: r['offset']):
        kind = 'operand' if set(r['fields'].split()) <= {'imm', 'disp'} else 'form'
        last = out[-1] if out else None
        end = r['offset'] + len(r['bytes']) // 2 - 1
        if last and r['offset'] - last['last'] <= GAP and last['kind'] == kind:
            last['last'] = end
            last['writers'] |= set(r['writers'])
            last['n'] += 1
            last['examples'].add(r['instruction'].split()[0])
            continue
        out.append({'first': r['offset'], 'last': end, 'kind': kind, 'writers': set(r['writers']), 'n': 1,
                    'examples': {r['instruction'].split()[0]}, 'fields': r['fields']})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--corpus', default='map')
    ap.add_argument('--annotations', action='store_true', help='print candidate self-modifying.csv rows')
    args = ap.parse_args()
    traces = S.corpus(args.corpus)
    rows, fails, counts = classify(traces)
    S.OUT.mkdir(parents=True, exist_ok=True)
    with (S.OUT / 'code-writes.csv').open('w') as f:
        w = csv.writer(f)
        w.writerow(['module', 'offset', 'mode', 'instruction', 'bytes', 'fields', 'written', 'writers', 'annotated'])
        for r in rows:
            w.writerow([M.ROOT, f"{r['offset']:05X}", r['mode'], r['instruction'], r['bytes'], r['fields'],
                        r['written'], ' '.join(f'+{x:05X}' for x in r['writers']), int(r['annotated'])])
    if args.annotations:
        for g in regions(rows):
            print(f"{M.ROOT},0x{g['first']:05x},0x{g['last']:05x},{g['kind']},{ranges(g['writers'])},,"
                  f"\"{g['n']} instructions: {' '.join(sorted(g['examples']))}\"")
    print('written executed-instruction bytes: ' + ', '.join(f'{k} {v}' for k, v in sorted(counts.items())))
    for line in fails[:30]:
        print('FAIL', line)
    if len(fails) > 30:
        print(f'FAIL ... {len(fails) - 30} more')
    print(f"CODE WRITES {'FAIL' if fails else 'PASS'}: {len(rows)} written instructions; tmp/map/code-writes.csv")
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
