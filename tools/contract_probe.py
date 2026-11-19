#!/usr/bin/env python3
# Generator adapted from Secret Weapons of the Luftwaffe tools/m68k_cost_probe.py at b6fbf17;
# timed by the CIA-A time-of-day counter instead of the profiler.
"""The memory-contract probe (open work 4): guest memory accesses lowered two ways.

Generates a standalone Amiga program (no game code or data) that times each x86 access
form the sampled profile found hot, lowered for little-endian guest RAM (LE: a guest byte
at x is host byte base+x; words and longs need swapping) and for byte-reversed guest RAM
(REV: host byte K-x; multi-byte values read as big-endian at K-x-(size-1), but every
address is a subtraction). Each kernel repeats one access with the same address stepping
in both forms, 16 times unrolled; a baseline with only the stepping is subtracted.
amiga/contract_probe.sh assembles it, runs it on a named machine and reads the results.

  contract_probe.py DIR                 write DIR/probe.s and DIR/manifest.json
  contract_probe.py DIR --report FILE   FILE: the gdb dump of results; prints ns per access
"""
import argparse
import json
from pathlib import Path

import os
UNROLL, INNER = 16, 4096
OUTER = int(os.environ.get('PROBE_OUTER', '64'))   # 1M accesses per case per unit
# A planted defect: PROBE_FILL=<hex> fills the guest RAM with another value; the report must fail.
FILL = os.environ.get('PROBE_FILL', 'a5a5a5a5')
STEP_W = 'add.w #$100,d1'      # inc ch: the column step (bits 8-15 of ECX, wrapping)
STEP_B = 'addq.w #1,d6'        # inc esi
STEP_L = 'addq.w #4,d6'
STEP_X = 'addq.b #1,d1'        # a small table index

CASES = [
    # name, family, setup-free body (one guest access plus its stepping)
    ('base_column', 'column', [STEP_W]),
    ('byte_store_le', 'column', ['move.b d0,(a5,d1.l)', STEP_W]),
    ('byte_store_rev', 'column', ['move.l a4,a1', 'suba.l d1,a1', 'move.b d0,(a1)', STEP_W]),
    ('base_byte', 'byte', [STEP_B]),
    ('byte_load_le', 'byte', ['move.b (a5,d6.l),d0', STEP_B]),
    ('byte_load_rev', 'byte', ['move.l a4,a1', 'suba.l d6,a1', 'move.b (a1),d0', STEP_B]),
    ('base_long', 'long', [STEP_L]),
    ('dword_load_le', 'long', ['move.l (a5,d6.l),d0', 'ror.w #8,d0', 'swap d0', 'ror.w #8,d0', STEP_L]),
    ('dword_load_rev', 'long', ['move.l a4,a1', 'suba.l d6,a1', 'move.l -3(a1),d0', STEP_L]),
    ('base_index', 'index', [STEP_X]),
    ('dword_index_le', 'index', ['move.l ($1000,a5,d1.l*4),d0', 'ror.w #8,d0', 'swap d0', 'ror.w #8,d0', STEP_X]),
    ('dword_index_rev', 'index', ['move.l d1,d7', 'neg.l d7', 'move.l (-$1003,a4,d7.l*4),d0', STEP_X]),
]


def generate(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    asm = [' section .text,code', ' xdef _start,probe_done,results', '_start:',
           ' movem.l d2-d7/a2-a6,-(sp)',
           # Fill the guest RAM with A5h, so every load form returns A5A5A5A5h.
           ' lea probe_ram,a0', ' move.l #(RAM/4)-1,d2', '.fill:', f' move.l #${FILL},(a0)+',
           ' subq.l #1,d2', ' bpl.s .fill',
           ' lea probe_ram,a5', ' lea probe_ram+RAM-1,a4', ' lea results,a3',
           ' move.l 4.w,a6', ' jsr -132(a6)']           # Forbid(): no task switches while timing
    manifest = []
    for k, (name, family, body) in enumerate(CASES):
        asm += [f'; {name}', ' moveq #0,d0', ' moveq #0,d1', ' moveq #0,d6', ' bsr read_tod',
                ' move.l d4,d5', f' move.w #{OUTER - 1},d3', f'outer_{name}:', f' move.w #{INNER - 1},d2',
                ' cnop 0,4', f'loop_{name}:']
        for _ in range(UNROLL):
            asm += [' ' + line for line in body]
        asm += [f' dbra d2,loop_{name}', f' dbra d3,outer_{name}', ' bsr read_tod', ' sub.l d5,d4',
                ' andi.l #$ffffff,d4', ' move.l d4,(a3)+', ' move.l d0,(a3)+']
        manifest.append(dict(name=name, family=family, body=body, index=k))
    asm += [' move.l 4.w,a6', ' jsr -138(a6)',              # Permit()
            'probe_done:', ' nop', ' movem.l (sp)+,d2-d7/a2-a6', ' moveq #0,d0', ' rts',
            # CIA-A time of day: reading the high byte latches until the low byte is read.
            'read_tod:', ' moveq #0,d4', ' move.b $bfea01,d4', ' lsl.l #8,d4', ' move.b $bfe901,d4',
            ' lsl.l #8,d4', ' move.b $bfe801,d4', ' rts',
            ' section .data,data', ' cnop 0,4', f'results: ds.l {2 * len(CASES)}',
            ' section .bss,bss', ' cnop 0,4', 'probe_ram: ds.b RAM']
    asm.insert(0, 'RAM equ 131072')
    (root / 'probe.s').write_text('\n'.join(asm) + '\n')
    (root / 'manifest.json').write_text(json.dumps(dict(unroll=UNROLL, inner=INNER, outer=OUTER,
                                                         cases=manifest), indent=2) + '\n')


def report(root: Path, dump: Path, machine: str, hz: float):
    manifest = json.loads((root / 'manifest.json').read_text())
    words = [int(w, 16) for line in dump.read_text().splitlines() if ':' in line
             for w in line.split(':', 1)[1].split()]
    n = manifest['unroll'] * manifest['inner'] * manifest['outer']
    rows, base = [], {}
    for case in manifest['cases']:
        ticks, value = words[2 * case['index']], words[2 * case['index'] + 1]
        if case['name'].startswith('base_'):
            base[case['family']] = ticks
        elif ('load' in case['name'] or 'index' in case['name']) and \
                value != (0xa5 if case['name'].startswith('byte') else 0xa5a5a5a5):
            raise SystemExit(f"PROBE FAIL: {case['name']} loaded {value:08x}")
        rows.append((case, ticks))
    out = []
    for case, ticks in rows:
        if case['name'].startswith('base_'):
            continue
        ns = (ticks - base[case['family']]) / hz / n * 1e9
        out.append(dict(name=case['name'], ticks=ticks, base=base[case['family']], ns_per_access=ns))
    print(f'{machine}: {n} accesses per case, CIA-A TOD at {hz} Hz')
    for r in out:
        print(f"  {r['name']:16} {r['ns_per_access']:7.2f} ns/access  ({r['ticks']} ticks, baseline {r['base']})")
    (root / f'result-{machine}.json').write_text(json.dumps(out, indent=2) + '\n')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('root', type=Path)
    ap.add_argument('--report', type=Path)
    ap.add_argument('--machine', default='')
    ap.add_argument('--hz', type=float, default=50.0)
    a = ap.parse_args()
    if a.report:
        report(a.root, a.report, a.machine, a.hz)
    else:
        generate(a.root)
