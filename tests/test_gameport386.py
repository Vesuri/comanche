#!/usr/bin/env python3
"""The gameport model (src/runtime386/gameport386.c, step 14) against the reference's
recorded gameport: every one-shot the game timed in the joystick milestones.

  python3 tests/test_gameport386.py [--sabotage]

The model is compiled natively. Its reference is each joystick milestone's host run
(`make host-ref`, ref/dosbox/runs/host-<milestone>/trace): joystick.csv holds every 201h
access in order (the patched emulator's COM_JOYSTICK, run-length coded), events.csv the
scripted joystick inputs (`joystick` rows: jx/jy joystick A's axes, kx/ky joystick B's,
jbN the buttons) in the order they took effect.

A write starts a cycle; its reads run to the next write. The game's loop, (root, 1A296h),
reads with interrupts off until the axes it times are clear; later reads are its IRQ0
handler's (the buttons). Within a cycle an axis whose bit clears before the first read
with all four clear was timed in the loop: its count (the reads with the bit set) is
exact. One clear only at that read may have been cut off by the loop's end: its count is
a lower bound. Per axis, every exact count must equal the model's for the axis's current
scripted position or its next (which then becomes current), every lower bound must be
at most the current's, and every position scripted must be reached. The buttons likewise:
each read's button bits are the current scripted mask or the next. With no joystick
connected the model reads FFh, as the reference without one did in every milestone to
m12-flight-f2 (their port-reads.csv).
--sabotage plants faults the check must catch (PLANT_GAMEPORT_*).
"""
from __future__ import annotations

import csv
import ctypes as C
import gzip
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src/runtime386'
RUNS = ROOT / 'ref/dosbox/runs'
MILESTONES = ('m13-joystick', 'm14-flightstick')
EMPTY = 'm12-flight-f2'
PLANTS = {'GAMEPORT_SCALE': 'the axes on the wrong scale',
          'GAMEPORT_BUTTONS': "joystick A's buttons never pressed",
          'GAMEPORT_STICK_B': "joystick B's one-shots never start"}
AXES = {'jx': 0, 'jy': 1, 'kx': 2, 'ky': 3}


def build(tmp: Path, plant: str | None):
    lib = tmp / 'gameport386.so'
    flags = [f'-DPLANT_{plant}'] if plant else []
    subprocess.run(['cc', '-O2', '-std=c99', '-Wall', '-Wextra', '-Werror', '-shared', '-fPIC',
                    *flags, f'-I{SRC}', '-o', str(lib), str(SRC / 'gameport386.c')], check=True)
    lib = C.CDLL(str(lib))
    lib.rt_joystick.argtypes = [C.POINTER(C.c_int16), C.c_uint8]
    lib.gameport_read.restype = C.c_uint8
    lib.gameport_reads.restype = C.c_uint32
    lib.gameport_reads.argtypes = [C.c_int16]
    return lib


def inputs(trace: Path) -> tuple[list[list[int]], list[int]]:
    """The scripted positions per axis and the button masks, in order, each from the
    centre (0) and no buttons."""
    axes, buttons = [[0] for _ in range(4)], [0]
    with gzip.open(trace / 'events.csv.gz', 'rt') as f:
        for row in csv.DictReader(f):
            if row['kind'] != 'joystick':
                continue
            name = row['detail']
            if name.startswith('jb'):
                buttons.append(int(name[2:]))
            else:
                axes[AXES[name[:2]]].append(int(name[2:]))
    return axes, buttons


def cycles(trace: Path) -> list[list[int]]:
    """Each write's reads, in order, as values."""
    out: list[list[int]] = []
    with open(trace / 'joystick.csv') as f:
        for row in csv.DictReader(f):
            if row['write'] == '1':
                out.extend([] for _ in range(int(row['repeat'])))
            elif out:
                out[-1].extend([int(row['value'])] * int(row['repeat']))
    return out


class Track:
    """A scripted sequence that the observations must follow, one step at a time."""

    def __init__(self, what: str, seq: list[int]):
        self.what, self.seq, self.at = what, seq, 0

    def see(self, ok, where: str) -> None:
        if ok(self.seq[self.at]):
            return
        if self.at + 1 < len(self.seq) and ok(self.seq[self.at + 1]):
            self.at += 1
            return
        raise AssertionError(f'{self.what}: {where} matches neither {self.seq[self.at]} '
                             f'nor the next scripted value')

    def done(self) -> None:
        if self.at != len(self.seq) - 1:
            raise AssertionError(f'{self.what}: reached {self.at + 1} of {len(self.seq)} scripted values')


def check(lib, milestone: str) -> str:
    trace = RUNS / f'host-{milestone}/trace'
    axes, buttons = inputs(trace)
    reads = lambda p: lib.gameport_reads(p)  # noqa: E731
    tracks = [Track(f'{milestone} axis {k}', axes[k]) for k in range(4)]
    btrack = Track(f'{milestone} buttons', buttons)
    exact = bounds = 0
    cyc = cycles(trace)
    if len(cyc) < 100:
        raise AssertionError(f'{milestone}: {len(cyc)} one-shot cycles recorded')
    for n, vals in enumerate(cyc):
        clear = next((i for i, v in enumerate(vals) if not v & 0x0f), None)
        if clear is None:
            raise AssertionError(f'{milestone}: cycle {n} never clears')
        for k in range(4):
            drop = next(i for i, v in enumerate(vals) if not v >> k & 1)
            if drop < clear:
                tracks[k].see(lambda p, c=drop: reads(p) == c, f'cycle {n}, {drop} reads')
                exact += 1
            else:
                tracks[k].see(lambda p, c=drop: reads(p) >= c, f'cycle {n}, at least {drop} reads')
                bounds += 1
        for v in vals:
            btrack.see(lambda m, b=(~v >> 4) & 0x0f: m == b, f'cycle {n}, buttons {(~v >> 4) & 0x0f}')
    for t in tracks + [btrack]:
        t.done()
    # the model itself, driven the reference's way: each cycle's counts from its positions
    for k in range(4):
        for p in axes[k]:
            pos = (C.c_int16 * 4)(*[p if j == k else 0 for j in range(4)])
            lib.rt_joystick(pos, 0)
            lib.gameport_fire()
            got = 0
            while lib.gameport_read() >> k & 1:
                got += 1
                if got > 2000:
                    raise AssertionError(f'axis {k} at {p}: the one-shot never ends')
            if got != reads(p):
                raise AssertionError(f'axis {k} at {p}: {got} reads, the count says {reads(p)}')
    for b in buttons:
        lib.rt_joystick((C.c_int16 * 4)(), b)
        if (~lib.gameport_read() >> 4) & 0x0f != b:
            raise AssertionError(f'buttons {b}: read back wrong')
    return f'{milestone}: {len(cyc)} cycles, {exact} exact counts and {bounds} bounds'


def empty() -> None:
    """With no joystick connected: FFh, as the reference without one read."""
    with open(RUNS / f'host-{EMPTY}/trace/port-reads.csv') as f:
        vals = {int(r['value'], 16) for r in csv.DictReader(f) if r['port'] == '0x0201'}
    if vals != {0xff}:
        raise AssertionError(f'{EMPTY}: 201h read {sorted(vals)} without a joystick')


def run(plant: str | None) -> list[str]:
    (ROOT / 'tmp').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='gameport-', dir=ROOT / 'tmp') as tmp:
        lib = build(Path(tmp), plant)
        if lib.gameport_read() != 0xff:
            raise AssertionError('the model reads other than FFh with no joystick connected')
        empty()
        return [check(lib, m) for m in MILESTONES]


def main() -> int:
    if '--sabotage' not in sys.argv:
        try:
            for line in run(None):
                print(line)
        except AssertionError as e:
            print(f'GAMEPORT FAIL: {e}')
            return 1
        print('GAMEPORT PASS')
        return 0
    missed = []
    for plant, what in PLANTS.items():
        try:
            run(plant)
            print(f'plant {plant} ({what}): MISSED')
            missed.append(plant)
        except AssertionError as e:
            print(f'plant {plant} ({what}): caught: {str(e)[:110]}')
    print(f'gameport sabotage: {len(PLANTS) - len(missed)} of {len(PLANTS)} caught')
    if missed:
        print('SABOTAGE FAIL gameport: missed ' + ', '.join(missed))
        return 1
    print('SABOTAGE PASS gameport')
    return 0


if __name__ == '__main__':
    sys.exit(main())
