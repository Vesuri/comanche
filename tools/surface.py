#!/usr/bin/env python3
"""External surface: interrupts in both modes, ports and VGA, static against traced (gate 2).

Adapted from X-Wing tools/surface.py at 7d52e3c (itself from Secret Weapons of the
Luftwaffe): one module in three code modes (tools/sweep.py), and interrupts taken in
protected mode (interrupts.csv `mode`, dosbox-x-com-map.patch).

Static: every `int`/`in`/`out`/`ins`/`outs` among the sweep's decoded instructions, with its
mode and, for an immediate port, the port. Traced: interrupts.csv, ports.csv and vga.csv of
the corpus (a software interrupt's source is its return IP, after the `int`). Writes tmp/map/surface.csv (one row per site: kind, number or port, mode,
static, traced count) and tmp/map/vga-sites.csv (the root's VGA memory sites, with their
traced reads and writes) and prints the summary tables of docs/static-map.md. Exit 1 if a
traced root site is not a decoded instruction of the right kind, or a traced software
interrupt's vector differs from its static `int` immediate.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict

from capstone import x86

import comanche_model as M
import sweep as S

PORT_INSNS = ('in', 'out', 'insb', 'insw', 'insd', 'outsb', 'outsw', 'outsd')
DEVICES = [  # (first, last, name)
    (0x20, 0x21, 'PIC'), (0x40, 0x43, 'PIT'), (0x60, 0x60, 'keyboard'), (0x61, 0x61, 'port 61h'),
    (0x00, 0x0F, 'DMA'), (0x80, 0x8F, 'DMA page'), (0x201, 0x201, 'gameport'),
    (0x220, 0x22F, 'Sound Blaster'), (0x388, 0x389, 'AdLib OPL'), (0x3C0, 0x3DF, 'VGA'),
    (0x330, 0x331, 'MPU-401'),
]


def device(port: int) -> str:
    return next((n for lo, hi, n in DEVICES if lo <= port <= hi), f'{port:X}h')


def static_sites(root: S.Unit) -> dict[int, tuple[str, int | None, int]]:
    """Offset -> (kind, vector or immediate port or None, mode)."""
    out = {}
    for off, (mode, base, i) in root.insn.items():
        if i.mnemonic == 'int':
            out[off] = ('int', i.operands[0].imm & 0xFF, mode)
        elif i.mnemonic.split()[-1] in PORT_INSNS:   # rep/repne prefixes
            port = next((op.imm for op in i.operands if op.type == x86.X86_OP_IMM), None)
            out[off] = ('port', port, mode)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--corpus', default='map')
    args = ap.parse_args()
    traces = S.corpus(args.corpus)
    mp = S.build(traces)
    root = mp['root']
    static = static_sites(root)
    fails = []
    ints = defaultdict(int)          # (vector, mode, hardware, source site or '-') -> count
    handlers = defaultdict(set)      # (vector, mode) -> target
    int_sites = set()
    for r in M.csv_rows(traces, 'interrupts.csv'):
        v, mode, n = int(r['vector'], 16), int(r['mode']), int(r['count'])
        src = int(r['source_offset'], 16) if r['source_module'] == M.ROOT else None
        hw = not int(r['type']) & 1                 # CPU_INT_SOFTWARE: source is the return IP
        if src is not None and not hw:
            at = next((src - k for k in (2, 1) if static.get(src - k, ('',))[0] == 'int'), None)
            if at is None:
                fails.append(f'{M.ROOT}+{src:05X}: traced software INT {v:02X}h after no decoded int')
            elif static[at][1] != v:
                fails.append(f'{M.ROOT}+{at:05X}: traced INT {v:02X}h, static int {static[at][1]:02X}h')
            else:
                int_sites.add(at)
        ints[(v, mode, hw)] += n
        tgt = f"{r['target_module']}+{int(r['target_offset'], 16):05X}" if r['target_module'] != '-' \
            else f"{int(r['target_offset'], 16):05X}"
        handlers[(v, mode)].add(tgt)
    ports = defaultdict(lambda: defaultdict(int))   # device -> (port, direction) -> count
    port_sites = set()
    for r in M.csv_rows(traces, 'ports.csv'):
        if r['source_module'] != M.ROOT:
            continue
        src, port = int(r['source_offset'], 16), int(r['port'], 16)
        port_sites.add(src)
        if src not in static or static[src][0] != 'port':
            fails.append(f'{M.ROOT}+{src:05X}: traced port {port:X}h at no decoded in/out')
        elif static[src][1] is not None and static[src][1] != port:
            fails.append(f'{M.ROOT}+{src:05X}: traced port {port:X}h, static {static[src][1]:X}h')
        ports[device(port)][(port, r['direction'])] += int(r['count'])
    vga = defaultdict(int)
    for r in M.csv_rows(traces, 'vga.csv'):
        if r['source_module'] == M.ROOT:
            vga[(r['direction'], int(r['source_offset'], 16))] += int(r['count'])
    traced_int_sites = int_sites
    # the VGA memory sites (P5 lowers their accesses through the runtime's VGA model)
    with (S.OUT / 'vga-sites.csv').open('w') as f:
        w = csv.writer(f)
        w.writerow(['module', 'offset', 'reads', 'writes'])
        for off in sorted({o for _, o in vga}):
            if off not in root.insn:
                fails.append(f'{M.ROOT}+{off:05X}: traced VGA access at no decoded instruction')
            w.writerow([M.ROOT, f'{off:05X}', vga.get(('read', off), 0), vga.get(('write', off), 0)])
    with (S.OUT / 'surface.csv').open('w') as f:
        w = csv.writer(f)
        w.writerow(['module', 'offset', 'kind', 'number', 'mode', 'executed'])
        for off, (kind, num, mode) in sorted(static.items()):
            ran = off in (traced_int_sites if kind == 'int' else port_sites)
            w.writerow([M.ROOT, f'{off:05X}', kind, '' if num is None else f'{num:X}', S.MODE_NAME[mode], int(ran)])
    print('| Vector | Mode | Kind | Count | Handler |\n|---|---|---|---|---|')
    for (v, mode, hw), n in sorted(ints.items()):
        print(f"| {v:02X}h | {S.MODE_NAME.get(mode, mode)} | {'hardware' if hw else 'INT'} | {n} | "
              f"{' '.join(sorted(handlers[(v, mode)]))[:60]} |")
    print('\n| Device | Ports (direction: count) |\n|---|---|')
    for dev, d in sorted(ports.items()):
        print(f"| {dev} | {', '.join(f'{p:X}h {dr} {n}' for (p, dr), n in sorted(d.items()))[:200]} |")
    print(f"\nVGA memory: {len({o for _, o in vga})} sites, "
          f"{sum(n for (dr, _), n in vga.items() if dr == 'write')} writes, "
          f"{sum(n for (dr, _), n in vga.items() if dr == 'read')} reads")
    st_int = [o for o, (k, *_) in static.items() if k == 'int']
    st_port = [o for o, (k, *_) in static.items() if k == 'port']
    print(f"static int sites {len(st_int)} ({sum(1 for o in st_int if o in traced_int_sites)} traced), "
          f"port sites {len(st_port)} ({sum(1 for o in st_port if o in port_sites)} traced)")
    fails = list(dict.fromkeys(fails))
    for line in fails[:30]:
        print('FAIL', line)
    print(f"SURFACE {'FAIL' if fails else 'PASS'}: {len(fails)} failures; tmp/map/surface.csv, vga-sites.csv")
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
