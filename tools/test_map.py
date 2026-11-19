#!/usr/bin/env python3
"""Planted defects for gate 2's checks (tools/sweep.py, code_writes.py, surface.py): each must fail.

Runs the three checks in process on the map corpus (make map-corpus) and requires them
to pass. Then, for each plant, it either edits a hard-linked copy of the corpus (an
edited file is unlinked and rewritten, so the corpus is never changed) or replaces one
annotation or the frozen sync set in process, and requires the named check to print the
expected failure. Outputs go to a temporary directory, not tmp/map. Prints MAP SABOTAGE
PASS and removes its copies.
"""

from __future__ import annotations

import contextlib
import csv
import io
import os
import shutil
import sys
import tempfile
import uuid
from pathlib import Path

import code_writes as C
import comanche_model as M
import surface as U
import sweep as S

CORPUS = 'map'


def rewrite(path: Path, text: str) -> None:
    path.unlink()                    # break the hard link before writing
    path.write_text(text)


def append(path: Path, line: str) -> None:
    rewrite(path, path.read_text() + line + '\n')


def link_corpus(base: str) -> list[Path]:
    runs = [t.parent for t in S.corpus(CORPUS)]
    for r in runs:
        shutil.copytree(r, M.RUNS / f'{base}-{r.name[len(CORPUS) + 1:]}', copy_function=os.link)
    return runs


def run(tool, corpus: str) -> tuple[int, str]:
    out = io.StringIO()
    argv = sys.argv
    sys.argv = [tool.__name__, '--corpus', corpus]
    try:
        with contextlib.redirect_stdout(out):
            status = tool.main()
    except SystemExit as e:
        status, _ = 1, out.write(f'{e}\n')
    finally:
        sys.argv = argv
    return status, out.getvalue()


@contextlib.contextmanager
def patched(obj, name: str, value):
    old = getattr(obj, name)
    setattr(obj, name, value)
    try:
        yield
    finally:
        setattr(obj, name, old)


def plants(mp: dict) -> dict:
    """name -> (check module, trace mutation or None, in-process patch or None, expected text)."""
    root = mp['root']
    starts = mp['starts']
    plain = sorted(o for o, (mode, base, i) in root.insn.items()
                   if o in starts and i.size >= 3 and not root.in_smc(o) and root.kind.get(o) is None
                   and o + 1 not in starts and i.mnemonic.startswith('mov'))
    mid = plain[len(plain) // 2]
    mode = root.insn[mid][0]
    ports = {o for o, (_, _, i) in root.insn.items() if i.mnemonic.split()[-1] in U.PORT_INSNS}
    no_port = next(o for o in plain if o not in ports)
    smc_first = 0x0c7e2                                  # the column renderer's operand region
    smc_target = next(o for o in sorted(starts) if smc_first <= o and root.in_smc(o))
    entries = S.interrupt_targets(S.corpus(CORPUS))
    far = next(o for o in plain[::-1] if o not in entries and abs(o - mid) > 0x1000)

    def first(runs: list[Path]) -> Path:
        return runs[0] / 'trace'

    def mid_start(t):
        p = first(t) / f'executed-{M.ROOT}.bin'
        data = bytearray(p.read_bytes())
        data.extend(bytes(max(0, mid + 2 - len(data))))   # the bitmap ends at the run's last start
        data[mid + 1] |= mode
        p.unlink()
        p.write_bytes(data)

    def conventional(t):
        append(first(t) / 'executed-other.csv', '0x050000,0x050003,4')

    def edge(t):
        append(first(t) / 'edges.csv', f'{M.ROOT},0x{mid:05x},{M.ROOT},0x{far:05x}')

    def port(t):
        append(first(t) / 'ports.csv', f'out,1,0x0060,0x0000,{M.ROOT},0x{no_port:05x},1')

    def vector(t):
        p = first(t) / 'interrupts.csv'
        lines = p.read_text().splitlines()
        k = next(k for k, line in enumerate(lines[1:], 1)
                 if line.split(',')[3] == M.ROOT and int(line.split(',')[1]) & 1)   # software, from the game
        f = lines[k].split(',')
        f[0] = f'0x{(int(f[0], 16) ^ 0x40):02x}'
        lines[k] = ','.join(f)
        rewrite(p, '\n'.join(lines) + '\n')

    def code_write(t):
        p = first(t) / 'code-writes.csv'
        append(p, f'{M.ROOT},0x{mid - 0x10:05x},0x{mid:05x},1,1,{M.ROOT},0x{mid:05x}')

    def watch_missing(t):
        (first(t) / 'watched-reads.csv').unlink()

    def no_control(t):
        for run in t:
            p = run / 'trace/watched-reads.csv'
            if p.exists():
                rows = p.read_text().splitlines()
                keep = [rows[0]] + [r for r in rows[1:] if not (r.startswith(M.ROOT + ',')
                                    and not S.FRAME <= int(r.split(',')[2], 16) < S.FRAME + 4)]
                rewrite(p, '\n'.join(keep) + '\n')

    inline = S.inline_args()
    smc = S.smc_regions()
    tables = S.computed_jumps()
    sync_points = S.sync_points

    def grown(mp):
        return sorted(sync_points(mp) + [(far, 'loop')])

    return {
        'a traced start inside a decoded instruction': (S, mid_start, None, 'traced start not decoded'),
        'executed bytes in conventional memory outside the root and stub':
            (S, conventional, None, 'executed outside the root'),
        'a traced edge with no static reason': (S, edge, None, 'no static reason'),
        'an inline-argument callee dropped (annotations/inline-args.csv)':
            (S, None, (S, 'inline_args', lambda: inline - {0x1756c}), 'MAP FAIL'),
        'the renderer\'s computed-jump table moved by one entry (annotations/computed-jumps.csv)':
            (S, None, (S, 'computed_jumps', lambda: {(d + sc, sc): n for (d, sc), n in tables.items()}),
             'matches no decoded'),
        'an inline-argument row naming no callee': (S, None, (S, 'inline_args', lambda: inline | {mid}),
                                                    'not a decoded call target'),
        'the renderer\'s self-modified region dropped (annotations/self-modifying.csv)':
            (C, None, (S, 'smc_regions', lambda: [r for r in smc if r[0] != smc_first]),
             'outside annotations/self-modifying.csv'),
        'a game write into an executed opcode byte': (C, code_write, None, 'outside annotations/self-modifying.csv'),
        'a traced port at no decoded in/out': (U, port, None, 'at no decoded in/out'),
        'a traced software INT with another vector': (U, vector, None, ', static int '),
        'a run without the read watch': (S, watch_missing, None, 'no watched-reads.csv'),
        'the read watch without its control reads': (S, no_control, None, 'no control'),
        'the sync set grown by one loop head': (S, None, (S, 'sync_points', grown), 'differs from manifest/sync-set.txt'),
        'a different frozen fingerprint': (S, None, ('sync', None, None), 'differs from manifest/sync-set.txt'),
    }, smc_target, tables


def main() -> int:
    with tempfile.TemporaryDirectory(dir=M.REPO / 'tmp') as tmp, patched(S, 'OUT', Path(tmp) / 'map'):
        S.OUT.mkdir()
        for tool in (S, C, U):
            status, out = run(tool, CORPUS)
            if status:
                print(out[-2000:])
                print(f'MAP SABOTAGE FAIL: the clean corpus does not pass {tool.__name__}', file=sys.stderr)
                return 1
        mp = S.build(S.corpus(CORPUS))
        table, smc_target, tables = plants(mp)
        if not tables:
            print('MAP SABOTAGE FAIL: no computed-jump table to drop', file=sys.stderr)
            return 1
        missed = []
        for name, (tool, mutate, patch, expect) in table.items():
            base = 'sabmap-' + uuid.uuid4().hex[:8]
            corpus = CORPUS
            try:
                with contextlib.ExitStack() as stack:
                    if mutate:
                        runs = link_corpus(base)
                        corpus = base
                        mutate([M.RUNS / f'{base}-{r.name[len(CORPUS) + 1:]}' for r in runs])
                    if patch and patch[0] == 'sync':
                        frozen = Path(tmp) / 'sync-set.txt'
                        head, rest = S.SYNC.read_text().split('\n', 1)
                        frozen.write_text(head[:-1] + ('0' if head[-1] != '0' else '1') + '\n' + rest)
                        stack.enter_context(patched(S, 'SYNC', frozen))
                    elif patch:
                        stack.enter_context(patched(*patch))
                    status, out = run(tool, corpus)
            finally:
                for r in M.RUNS.glob(base + '-*'):
                    shutil.rmtree(r)
            lines = [line for line in out.splitlines() if expect in line]
            if status and lines:
                print(f'caught: {name}: {lines[0][:160]}')
            else:
                missed.append(f'{name} (status {status}; {out.splitlines()[-1] if out else "no output"})')
        if missed:
            print('MAP SABOTAGE FAIL: not caught: ' + '; '.join(missed), file=sys.stderr)
            return 1
        print(f'MAP SABOTAGE PASS: {len(table)} plants caught')
        return 0


if __name__ == '__main__':
    sys.exit(main())
