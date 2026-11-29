#!/usr/bin/env python3
"""What a candidate route adds to the map's corpus (step 13, docs/open-work.md): the
measure that chooses the gameplay milestones.

  python3 tools/route_gain.py                 the corpus's coverage (after make map)
  python3 tools/route_gain.py RUN [RUN...]    what the runs execute beyond it

The corpus is tmp/map's classes (make map): decoded instruction starts, executed or
static only, and tmp/map/indirect.csv's indirect sites. The coverage line counts the
decoded starts no milestone executes (the translated code the lockstep never checks) and
the indirect sites none reaches (their run-time targets unknown: a target outside the
decoded code stops the image). A run is ref/dosbox/runs/RUN (tools/pc_run.py, any run
with its trace): its executed root starts not executed in the corpus, in clusters
(starts closer than GAP bytes), with the indirect sites it newly executes and the starts
it executes that the map never decoded (each needs the map to grow before it can
translate). Read only: run it on any trace."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MAP = REPO / 'tmp/map'
RUNS = REPO / 'ref/dosbox/runs'
ROOT = 'COMANCHE.EXE'
START, XSTART = 1, 3        # tmp/map/*.cls: a static instruction start, an executed one
GAP = 64


def clusters(offs: list[int]) -> list[tuple[int, int, int]]:
    out: list[list[int]] = []
    for o in offs:
        if out and o - out[-1][1] <= GAP:
            out[-1][1] = o
            out[-1][2] += 1
        else:
            out.append([o, o, 1])
    return [tuple(c) for c in out]


def main() -> int:
    cls = (MAP / f'{ROOT}.cls').read_bytes()
    with (MAP / 'indirect.csv').open() as f:
        sites = {int(r['offset'], 16): r for r in csv.DictReader(f) if r['module'] == ROOT}
    static = sum(1 for c in cls if c == START)
    executed = sum(1 for c in cls if c == XSTART)
    unreached = [o for o, r in sites.items() if r['executed'] != '1']
    print(f'corpus: {executed} executed starts, {static} decoded starts never executed; '
          f'{len(sites) - len(unreached)} of {len(sites)} indirect sites reached')
    if len(sys.argv) < 2:
        return 0
    seen: dict[int, int] = {}
    for run in sys.argv[1:]:
        bm = RUNS / run / 'trace' / f'executed-{ROOT}.bin'
        if not bm.exists():
            print(f'{run}: no {bm.name}')
            return 1
        for off, bits in enumerate(bm.read_bytes()):
            if bits:
                seen[off] = seen.get(off, 0) | bits
    new = sorted(o for o in seen if o < len(cls) and cls[o] == START)
    undecoded = sorted(o for o in seen if o >= len(cls) or cls[o] not in (START, XSTART))
    hit = sorted(o for o in unreached if o in seen)
    print(f'{" ".join(sys.argv[1:])}: {len(new)} new starts, {len(hit)} new indirect sites, '
          f'{len(undecoded)} executed bytes not decoded starts (instruction bodies of '
          f'self-modified code, or new code the map must decode)')
    for lo, hi, n in clusters(new):
        print(f'  {lo:05X}-{hi:05X}  {n:5} starts')
    for o in hit:
        print(f'  site {o:05X} {sites[o]["instruction"]}')
    for lo, hi, n in clusters(undecoded)[:20]:
        print(f'  undecoded {lo:05X}-{hi:05X}  {n:5}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
