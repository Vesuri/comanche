#!/usr/bin/env python3
"""The result ledger and the bounded runner (port plan F4, F5).

A check's result stands until its inputs change, mechanically. Each check names its
inputs: files and directories (hashed by content, recursively, caches skipped), tool
commands (hashed by their output, e.g. a version line) and its own command line. A pass
writes tmp/results/NAME.ok with that key, the inputs and the time it took. A rerun with
the same key prints the stored result instead of running. A failure records nothing.

Every run is bounded by its own measured cost, in CPU time, never wall-clock time: the
machine's load from other work must not fail a check. The cost is the CPU time of the
run's process group (every process it starts, emulators included), summed over the
processes seen. A run is stuck when it spins or when it waits:
  - spinning: its CPU time passes 2x the last recorded pass's (at least LIMIT_FLOOR CPU
    seconds more), or, with no record, --limit seconds at half the machine's cores;
  - waiting: its CPU time grows by less than one second, and it starts no new process,
    in --idle seconds;
  - silent: its log stops growing for --stall seconds (only where a check asks).
Each stop is a named failure, never a pass. Long runs hold off system sleep through
caffeinate where it exists.

  ledger.py run NAME [--input PATH]... [--tool CMD]... [--limit S] [--idle S] [--stall S] -- CMD...
  ledger.py affected       the recorded checks whose keys changed (what a rerun would run)
  ledger.py forget NAME    drop one record

The log is tmp/test/NAME.log; one status line is printed, as the Makefile's RUN macro.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = Path(os.environ.get('COM_LEDGER_DIR', ROOT / 'tmp/results'))
LOGS = Path(os.environ.get('COM_LEDGER_LOGS', ROOT / 'tmp/test'))
SKIP = {'__pycache__', '.DS_Store'}
LIMIT_FLOOR = 30.0          # CPU seconds
CPU_POLL = 2.0              # seconds between samples of the group's CPU time
HALF = max(1, ((os.cpu_count() or 2) + 1) // 2)   # the most a check may use (AGENTS.md)


def file_digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def tree(path: Path) -> list[Path]:
    if path.is_file():
        return [path]
    if not path.is_dir():
        raise SystemExit(f'LEDGER / INPUT MISSING: {path}')
    return sorted(p for p in path.rglob('*') if p.is_file() and not SKIP & set(p.parts))


def digest(inputs: list[str], tools: list[str], command: list[str], base: Path = ROOT) -> str:
    """The key: every input file's name and content, every tool's output, the command."""
    h = hashlib.sha256()
    for spec in sorted(inputs):
        for p in tree(base / spec):
            h.update(f'file {p.relative_to(base) if p.is_relative_to(base) else p}\0'.encode())
            h.update(file_digest(p).encode())
    for t in sorted(tools):
        out = subprocess.run(t, shell=True, capture_output=True, cwd=base)
        if out.returncode:
            raise SystemExit(f'LEDGER / TOOL FAILED: {t}')
        h.update(f'tool {t}\0'.encode() + out.stdout)
    h.update(('command ' + '\0'.join(command)).encode())
    return h.hexdigest()


def record_path(name: str) -> Path:
    return RESULTS / f'{name}.ok'


def load(name: str) -> dict | None:
    p = record_path(name)
    return json.loads(p.read_text()) if p.exists() else None


def bound(previous: dict | None, limit: float) -> float:
    """The CPU seconds a run may use: from the last pass's CPU time, else --limit seconds of
    wall time at half the cores (also for a record from before CPU time was kept)."""
    if previous and previous.get('cpu'):
        c = previous['cpu']
        return max(2.0 * c, c + LIMIT_FLOOR)
    if previous and previous.get('seconds'):
        s = previous['seconds']
        return max(1.5 * s, s + LIMIT_FLOOR) * HALF
    return limit * HALF


def cpu_seconds(text: str) -> float:
    """ps's TIME, [[H:]M:]S[.ss], in seconds."""
    total = 0.0
    for part in text.split(':'):
        total = total * 60 + float(part)
    return total


def group_cpu(pgid: int, seen: dict[int, float]) -> float:
    """The process group's CPU time: each process's latest TIME, kept after it exits."""
    out = subprocess.run(['ps', '-A', '-o', 'pid=,pgid=,time='], capture_output=True, text=True).stdout
    for line in out.splitlines():
        f = line.split()
        if len(f) == 3 and f[1] == str(pgid):
            try:
                seen[int(f[0])] = max(seen.get(int(f[0]), 0.0), cpu_seconds(f[2]))
            except ValueError:
                pass
    return sum(seen.values())


def run(name: str, inputs: list[str], tools: list[str], command: list[str], limit: float,
        stall: float, base: Path = ROOT, idle: float = 600.0) -> int:
    key = digest(inputs, tools, command, base)
    previous = load(name)
    if previous and previous.get('key') == key:
        print(f"ok    {name} (ledger: inputs unchanged; passed in {previous['seconds']:.1f} s)")
        return 0
    limit = bound(previous, limit)
    LOGS.mkdir(parents=True, exist_ok=True)
    log = LOGS / f'{name}.log'
    wrap = ['caffeinate', '-i'] if shutil.which('caffeinate') else []
    start = time.monotonic()
    why = None
    with log.open('wb') as out:
        proc = subprocess.Popen(wrap + command, cwd=base, stdout=out, stderr=subprocess.STDOUT,
                                start_new_session=True)
        size, grew = 0, start
        seen: dict[int, float] = {}
        cpu, sampled, busy, busy_cpu = 0.0, start, start, 0.0
        while proc.poll() is None:
            time.sleep(0.2)
            now = time.monotonic()
            n = log.stat().st_size
            if n != size:
                size, grew = n, now
            if now - sampled >= CPU_POLL:
                known = len(seen)
                cpu, sampled = group_cpu(proc.pid, seen), now
                if cpu - busy_cpu >= 1.0 or len(seen) > known:   # work, or a new process
                    busy, busy_cpu = now, cpu
            if cpu > limit:
                why = f'RUN / OVER ITS BOUND {limit:.0f} CPU s'
            elif idle and now - busy > idle:
                why = f'RUN / NO CPU PROGRESS FOR {idle:.0f} s'
            elif stall and now - grew > stall:
                why = f'RUN / NO PROGRESS FOR {stall:.0f} s'
            if why:
                os.killpg(proc.pid, signal.SIGKILL)   # this run's own process group only
                proc.wait()
                break
    seconds = time.monotonic() - start
    cpu = group_cpu(proc.pid, seen) if not why else cpu
    if why or proc.returncode:
        print(f"FAIL  {name} ({why or f'exit {proc.returncode}'}; {log.relative_to(base) if log.is_relative_to(base) else log})")
        sys.stdout.write(''.join(log.read_text(errors='replace').splitlines(True)[-15:]))
        return 1
    RESULTS.mkdir(parents=True, exist_ok=True)
    tail = log.read_text(errors='replace').splitlines()[-3:]
    record_path(name).write_text(json.dumps(dict(
        key=key, seconds=round(seconds, 2), cpu=round(cpu, 1), inputs=sorted(inputs), tools=sorted(tools),
        command=command, when=time.strftime('%Y-%m-%d %H:%M:%S'), tail=tail), indent=1) + '\n')
    print(f'ok    {name} ({seconds:.1f} s, {cpu:.0f} CPU s)')
    return 0


def affected(base: Path = ROOT) -> int:
    for p in sorted(RESULTS.glob('*.ok')):
        r = json.loads(p.read_text())
        try:
            same = digest(r['inputs'], r['tools'], r['command'], base) == r['key']
        except KeyError:
            same = False          # an incomplete record never stands
        except SystemExit as e:
            same = False
            print(f'{p.stem}: {e}')
        if not same:
            print(p.stem)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if '--' in argv:
        k = argv.index('--')
        argv, command = argv[:k], argv[k + 1:]
    else:
        command = []
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('action', choices=['run', 'affected', 'forget'])
    ap.add_argument('name', nargs='?')
    ap.add_argument('--input', action='append', default=[])
    ap.add_argument('--tool', action='append', default=[])
    ap.add_argument('--limit', type=float, default=3600.0,
                    help='bound with no recorded pass: wall seconds at half the cores, in CPU time')
    ap.add_argument('--idle', type=float, default=600.0, help='stop when the CPU time stops growing (s)')
    ap.add_argument('--stall', type=float, default=0.0, help='stop when the log stops growing (s)')
    a = ap.parse_args(argv)
    if a.action == 'affected':
        return affected()
    if not a.name:
        ap.error('NAME needed')
    if a.action == 'forget':
        record_path(a.name).unlink(missing_ok=True)
        return 0
    if not command:
        ap.error('run needs -- CMD')
    return run(a.name, a.input, a.tool, command, a.limit, a.stall, idle=a.idle)


if __name__ == '__main__':
    sys.exit(main())
