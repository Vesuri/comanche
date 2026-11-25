#!/usr/bin/env python3
"""Checks of tools/ledger.py, each with a control, and planted defects that must fail them.

In a scratch directory, a check that counts its own runs:
  hit        a second run with the same inputs does not run (the count stays 1)
  input      an input file's content changed: it runs again (2)
  tool       a tool's output changed: it runs again (3)
  failure    a failing command records nothing, and reruns (exit 1 twice, no .ok)
  bound      with a recorded pass of 0.1 CPU s, a run spinning past its CPU bound is
             stopped as a named failure (RUN / OVER ITS BOUND), and records nothing;
             control: a quick run passes
  wall       a run that waits (sleeps) for longer than that bound passes: the bound
             is CPU time, so the machine's load cannot fail a check
  idle       a run whose CPU time stops growing is stopped (RUN / NO CPU PROGRESS);
             control: one that keeps starting short processes is not
  stall      a run whose log stops growing is stopped (RUN / NO PROGRESS)
  affected   `affected` lists exactly the checks whose inputs changed

--sabotage plants each defect in turn and requires the checks to fail:
  names-only (the key hashes file names, not content), no-tools (tool output ignored),
  record-failures (a failing run is recorded), no-bound (the limit is never enforced),
  wall-bound (the group's CPU time counted as wall time), no-idle (idle never enforced).
"""
from __future__ import annotations

import argparse
import contextlib
import io
import os
import itertools
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ledger as L  # noqa: E402

REAL = dict(file_digest=L.file_digest, digest=L.digest, run=L.run, bound=L.bound, group_cpu=L.group_cpu)


def quiet(fn, *args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = fn(*args)
    return rc, out.getvalue()


def checks() -> list[str]:
    fails = []
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        L.RESULTS, L.LOGS = base / 'results', base / 'logs'
        (base / 'in').mkdir()
        (base / 'in/a.txt').write_text('one\n')
        (base / 'tool.txt').write_text('v1\n')
        count = base / 'count'
        count.write_text('0')
        cmd = [sys.executable, '-c', f"p='{count}'; n=int(open(p).read())+1; open(p,'w').write(str(n)); print('ran', n)"]

        def go(name='c', command=cmd, limit=60.0, stall=0.0, idle=0.0):
            return quiet(L.run, name, ['in'], [f'cat "{base / "tool.txt"}"'], command, limit, stall, base, idle)

        go()
        go()
        if count.read_text() != '1':
            fails.append(f'hit: ran {count.read_text()} times for unchanged inputs')
        (base / 'in/a.txt').write_text('two\n')
        go()
        if count.read_text() != '2':
            fails.append('input: a changed input did not rerun')
        go()
        if count.read_text() != '2':
            fails.append('input control: unchanged after the change, yet it reran')
        (base / 'tool.txt').write_text('v2\n')
        go()
        if count.read_text() != '3':
            fails.append('tool: a changed tool output did not rerun')

        bad = [sys.executable, '-c', 'import sys; print("no"); sys.exit(3)']
        r1, _ = go('f', bad)
        r2, _ = go('f', bad)
        if (r1, r2) != (1, 1) or (L.RESULTS / 'f.ok').exists():
            fails.append(f'failure: exits {r1},{r2}; recorded={(L.RESULTS / "f.ok").exists()}')

        L.LIMIT_FLOOR, L.CPU_POLL = 1.0, 0.2
        spin = 'import time; print("x", flush=True)\nt = time.time()\nwhile time.time() - t < 8: pass'
        (L.RESULTS / 'slow.ok').write_text('{"key": "old", "cpu": 0.1}\n')
        rc, out = go('slow', [sys.executable, '-c', spin])
        if rc != 1 or 'OVER ITS BOUND' not in out or L.load('slow')['key'] != 'old':
            fails.append(f'bound: rc={rc}, {out.strip()[:80]}')
        rc, out = go('quick', [sys.executable, '-c', 'import time; print("x", flush=True); time.sleep(0.3)'])
        if rc != 0:
            fails.append(f'bound control: a run within its bound failed: {out.strip()[:80]}')
        (L.RESULTS / 'waits.ok').write_text('{"key": "old", "cpu": 0.1}\n')
        rc, out = go('waits', [sys.executable, '-c', 'import time; print("x", flush=True); time.sleep(3)'])
        if rc != 0:
            fails.append(f'wall: a run that only waited past its CPU bound failed: {out.strip()[:80]}')
        rc, out = go('idle', [sys.executable, '-c', 'import time; print("x", flush=True); time.sleep(5)'],
                     idle=1.0)
        if rc != 1 or 'NO CPU PROGRESS' not in out:
            fails.append(f'idle: rc={rc}, {out.strip()[:80]}')
        churn = ('import subprocess, sys, time\nfor _ in range(12):\n'
                 '    subprocess.run([sys.executable, "-c", "pass"]); time.sleep(0.25)')
        rc, out = go('churn', [sys.executable, '-c', churn], idle=1.5)
        if rc != 0:
            fails.append(f'idle control: a run starting short processes was stopped: {out.strip()[:80]}')
        rc, out = go('stall', [sys.executable, '-c', 'import time; print("x", flush=True); time.sleep(5)'],
                     stall=1.0)
        if rc != 1 or 'NO PROGRESS' not in out:
            fails.append(f'stall: rc={rc}, {out.strip()[:80]}')
        L.LIMIT_FLOOR, L.CPU_POLL = 30.0, 2.0

        (base / 'in/a.txt').write_text('three\n')
        _, out = quiet(L.affected, base)
        listed = set(out.split())
        if listed != {'c', 'quick', 'slow', 'waits', 'churn'}:   # slow: an incomplete record never stands
            fails.append(f'affected: listed {sorted(listed)}, expected c, quick, slow, waits and churn')
    return fails


PLANTS = {
    'names-only': lambda: setattr(L, 'file_digest', lambda p: 'same'),
    'no-tools': lambda: setattr(L, 'digest', lambda i, t, c, b=L.ROOT: REAL['digest'](i, [], c, b)),
    'record-failures': lambda: setattr(L, 'run', _record_always),
    'no-bound': lambda: setattr(L, 'bound', lambda prev, lim: 1e9),
    'wall-bound': lambda: setattr(L, 'group_cpu', _wall_clock()),
    'no-idle': lambda: setattr(L, 'run', lambda *a: REAL['run'](*a[:7], 0.0)),
}


def _wall_clock():
    """A CPU measure that counts elapsed time: one poll interval per sample."""
    ticks = itertools.count(1)
    return lambda pgid, seen: next(ticks) * L.CPU_POLL


def _record_always(name, inputs, tools, command, limit, stall, base, idle=600.0):
    rc = REAL['run'](name, inputs, tools, command, limit, stall, base, idle)
    if rc:
        L.RESULTS.mkdir(parents=True, exist_ok=True)
        L.record_path(name).write_text('{"key": "x", "seconds": 1}\n')
    return rc


def restore():
    for k, v in REAL.items():
        setattr(L, k, v)
    L.LIMIT_FLOOR, L.CPU_POLL = 30.0, 2.0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--sabotage', action='store_true')
    a = ap.parse_args()
    if not a.sabotage:
        fails = checks()
        for f in fails:
            print('FAIL', f)
        print('LEDGER PASS' if not fails else f'LEDGER FAIL: {len(fails)}')
        return 1 if fails else 0
    missed = []
    for name, plant in PLANTS.items():
        plant()
        try:
            fails = checks()
        finally:
            restore()
        print(f'{name:16} caught: {fails[0] if fails else "NOT CAUGHT"}')
        if not fails:
            missed.append(name)
    print('LEDGER SABOTAGE PASS' if not missed else 'LEDGER SABOTAGE FAIL: ' + ', '.join(missed))
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
