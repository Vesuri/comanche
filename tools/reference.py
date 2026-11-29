#!/usr/bin/env python3
# Adapted from X-Wing tools/reference.py at 7d52e3c (itself from Secret Weapons of the Luftwaffe): one module, no bypass.
"""Run the milestones of reference/milestones.csv and check their signals and pins (gate 1).

Each milestone is one tools/pc_run.py run with --services, named <base>-<milestone> under
ref/dosbox/runs, on a fresh copy of the configured install. Its keys are those of the
milestone named in `after` (recursively) followed by its own. Keys and snapshot triggers
are MODULE+HEX[#N] visit counts, each counted from the previous key's release (keys) or
the previous snapshot (snapshots; the first after the last key). The aliases:
- entry: COMANCHE.EXE+009BC, the unpacked entry (the LZEXE stub's jump);
- pm:    COMANCHE.EXE+02D38, the first protected-mode instruction;
- frame: COMANCHE.EXE+17408, the page flip's entry (once per displayed frame);
- keys:  COMANCHE.EXE+1A252, the keyboard poll every menu calls.
A key may instead set the joystick (the patched emulator's names: jx/jy joystick A's axes,
kx/ky joystick B's, in thousandths, jbN the four buttons' mask); a milestone with any runs
with pc_run.py --joystick, a four-axis gameport with both sticks centred at the arm.
Snapshots (space-separated, in order) are named <milestone>-0, -1, ...; the run ends at
the last.

Checks per milestone:
- the run reached its last snapshot (exit status 0);
- the BIOS video mode is as listed at the last;
- consecutive snapshots differ in RAM (the guest advances);
- every snapshot passes the image proof (tools/load_image.py); a snapshot at `entry`
  with --exact: the LZEXE stub's output equals the model byte for byte;
- every software interrupt raised by module code has an svc event, and all but those
  still pending at the end have their svc_ret;
- the last snapshot's RAM (all 4 MB), VRAM (graphics modes only: a text screen holds
  DOSBox-X's own messages, which name the host run directory) and DAC, and each file in
  `files` as the game left it in C:\\COMANCHE, equal their pins in
  manifest/milestones.sha256 (`--print-manifest` prints them instead). Equal pins in
  separate runs prove the runs repeat byte-exactly.

--host records the host references instead (gate 5, tests/host386.py): interrupts only at
the frozen poll points (tmp/map/poll-points.csv), every 3DAh read (retrace.csv) and every
other port read (port-reads.csv) logged, the pins in manifest/host-milestones.sha256, and
the runs kept as ref/dosbox/runs/host-<milestone>.

--opl adds the AdLib register log with emulated ms (trace/opl.csv), the sound references;
the log changes no guest state, so the pins stand.

The instruction count is reported only. A passing milestone's run directory is removed
(about 25 MB each) unless --keep; a failing one stays for diagnosis.
tools/test_reference.py plants defects into these checks.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import subprocess
import sys
import time
import shutil
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import comanche_model as M

REPO = Path(__file__).resolve().parent.parent
TABLE = REPO / 'reference/milestones.csv'
PINS = REPO / 'manifest/milestones.sha256'
HOST_PINS = REPO / 'manifest/host-milestones.sha256'
POLLS = REPO / 'tmp/map/poll-points.csv'
RUNS = REPO / 'ref/dosbox/runs'
SITES = {'entry': 'COMANCHE.EXE+9bc', 'pm': 'COMANCHE.EXE+2d38',
         'frame': 'COMANCHE.EXE+17408', 'keys': 'COMANCHE.EXE+1a252'}
PENDING_MAX = 4
JOYSTICK = re.compile(r'[jk][xy][+-]\d{1,4}|jb\d{1,2}')


def site(token: str) -> str:
    for alias, target in SITES.items():
        if token == alias or token.startswith(alias + '#'):
            return target + token[len(alias):]
    return token


def keys(rows: dict[str, dict], name: str) -> list[str]:
    m = rows[name]
    before = keys(rows, m['after']) if m['after'] else []
    own = []
    for token in m['keys'].split():
        trigger, key = token.rsplit('=', 1)
        own.append(f'{site(trigger)}={key}')
    return before + own


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def service_balance(trace: Path) -> tuple[int, int]:
    counts = subprocess.run(
        f'gzip -dc "{M.events_path(trace)}" | cut -d, -f2 | grep -E "^svc(_ret)?$" | sort | uniq -c',
        shell=True, capture_output=True, text=True, check=True).stdout.split()
    got = dict(zip(counts[1::2], map(int, counts[0::2])))
    return got.get('svc', 0), got.get('svc_ret', 0)


def regs_of(snap: Path) -> dict[str, str]:
    return dict(kv.split('=') for kv in (snap / 'regs.txt').read_text().split())


def check(m: dict, trace: Path) -> tuple[list[str], dict[str, str]]:
    """Problems and pins of one finished milestone run's trace directory."""
    name = m['name']
    tokens = m['snapshots'].split()
    snaps = [trace / f'snap-{name}-{i}' for i in range(len(tokens))]
    problems = []
    last = snaps[-1]
    regs = regs_of(last)
    if m['vga_mode'] and int(regs['vga_mode'], 16) != int(m['vga_mode'], 16):
        problems.append(f"vga mode {regs['vga_mode']}")
    for a, b in zip(snaps, snaps[1:]):
        if (a / 'ram.bin').read_bytes() == (b / 'ram.bin').read_bytes():
            problems.append(f'{b.name} RAM did not advance')
    for token, s in zip(tokens, snaps):
        exact = ['--exact'] if token.split('#')[0] == 'entry' else []
        if subprocess.run([sys.executable, str(REPO / 'tools/load_image.py'), *exact, str(s)],
                          stdout=subprocess.DEVNULL).returncode:
            problems.append(f'{s.name} image proof')
    svc, ret = service_balance(trace)
    if (not svc and int(regs['icount']) > 1) or not 0 <= svc - ret <= PENDING_MAX:
        problems.append(f'services: {svc} svc, {ret} svc_ret')
    actual = {f'{name}/ram': sha((last / 'ram.bin').read_bytes())}
    if int(regs['vga_mode'], 16) != 3:  # text screens hold DOSBox-X's messages with host paths
        actual[f'{name}/vram'] = sha((last / 'vram.bin').read_bytes())
    actual[f'{name}/dac'] = sha((last / 'dac.bin').read_bytes())
    for f in m['files'].split():
        path = trace.parent / 'c/COMANCHE' / f
        actual[f'{name}/{f}'] = sha(path.read_bytes()) if path.exists() else 'missing'
    print(f"{name:22} icount={regs['icount']} svc={svc}", flush=True)
    return problems, actual


def compare(actual: dict[str, str], pins: dict[str, str]) -> list[str]:
    return [f'{key.split("/", 1)[1]} differs from its pin'
            for key, digest in actual.items() if pins.get(key) != digest]


def read_pins(path: Path) -> dict[str, str]:
    pins = {}
    if path.exists():
        for line in path.read_text().splitlines():
            digest, key = line.split(None, 1)
            pins[key] = digest
    return pins


def run(base: str, rows: dict[str, dict], name: str, extra: list[str] = ()) -> tuple[list[str], dict[str, str]]:
    m = rows[name]
    tokens = m['snapshots'].split()
    names = [f'{name}-{i}' for i in range(len(tokens))]
    run_name = f'{base}-{name}'
    cmd = [sys.executable, str(REPO / 'tools/pc_run.py'), run_name, '--services',
           '--time-limit', m['time_limit'],
           '--snapshots', ','.join(f'{n}@{site(t)}' for n, t in zip(names, tokens)),
           '--exit-after', names[-1], '--keys', ','.join(keys(rows, name)), *extra]
    if any(JOYSTICK.fullmatch(k.rsplit('=', 1)[1]) for k in keys(rows, name)):
        cmd.append('--joystick')
    status = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT).returncode
    if status != 0:
        return [f'run status {status}'], {}
    return check(m, RUNS / run_name / 'trace')


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('only', nargs='*', help='milestones to run (default: all)')
    ap.add_argument('--name', help='run name base (default: ms-<time>-<id>)')
    ap.add_argument('--jobs', type=int, default=6)
    ap.add_argument('--print-manifest', action='store_true')
    ap.add_argument('--keep', action='store_true', help='keep the run directories of passing milestones')
    ap.add_argument('--pins', type=Path, default=PINS, help='the pin file to compare with')
    ap.add_argument('--read-watch', help='pc_run.py --read-watch for every run (make map-corpus)')
    ap.add_argument('--host', action='store_true', help='the host references (gate 5)')
    ap.add_argument('--opl', action='store_true', help='also log the AdLib writes (pc_run.py --opl, trace/opl.csv)')
    args = ap.parse_args()
    if args.host:
        args.name, args.keep = args.name or 'host', True
        if args.pins == PINS:
            args.pins = HOST_PINS
    with TABLE.open() as f:
        rows = {r['name']: r for r in csv.DictReader(f)}
    names = args.only or list(rows)
    unknown = [n for n in names if n not in rows]
    if unknown:
        ap.error(f"unknown milestones: {' '.join(unknown)}")
    extra = ['--read-watch', args.read_watch] if args.read_watch else []
    if args.opl:
        extra += ['--opl']
    if args.host:
        extra += ['--polls', str(POLLS), '--retrace', '--port-reads']
        for n in names:
            if (RUNS / f'{args.name}-{n}').exists():
                shutil.rmtree(RUNS / f'{args.name}-{n}')
    base = args.name or 'ms-' + time.strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:6]
    with ThreadPoolExecutor(args.jobs) as ex:
        results = dict(zip(names, ex.map(lambda n: run(base, rows, n, extra), names)))
    pins = read_pins(args.pins)
    failed = False
    lines = []
    for name in names:
        problems, actual = results[name]
        lines += [f'{digest}  {key}' for key, digest in actual.items()]
        if not args.print_manifest:
            problems += compare(actual, pins)
        failed |= bool(problems)
        print(f"{name:22} {'FAIL ' + '; '.join(problems) if problems else 'ok'}", flush=True)
        if not problems and not args.keep:
            shutil.rmtree(RUNS / f'{base}-{name}')
    if args.print_manifest:
        print('\n'.join(lines))
    kept = 'kept' if args.keep else 'failed kept, passed removed'
    print(f"MILESTONES {'FAIL' if failed else 'PASS'}: {len(names)}, runs ref/dosbox/runs/{base}-* ({kept})")
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
