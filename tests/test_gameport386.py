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

The digital stick (gameport_digital, the Amiga's port 2 as the game's Normal Joystick)
against the original's own code: its joystick routine (root, 1A296h: the read loop, the
range it widens, the clamp and the cyclic, roll 19E58h and pitch 19E5Ch) run by
translator/interp.py on the root image as loaded, its calibration the installed
COMANCHE.MNU's (pinned by manifest/dos-installed.sha256; the game reads its 35 bytes over
the calibration at (root, 06F10h)), the control type Normal Joystick ('2': X and Y timed,
as (root, 27A18h) sets), each frame the cyclic zeroed first as (root, 1A5BCh) does, the
model answering 201h. Without calibrating, the cyclic must be 0 at rest from the first
frame, and each direction full (+-512) on its axis and 0 on the other, before and after
the diagonals that widen the range.
--sabotage plants faults the check must catch (PLANT_GAMEPORT_*).
"""
from __future__ import annotations

import csv
import ctypes as C
import gzip
import hashlib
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
          'GAMEPORT_STICK_B': "joystick B's one-shots never start",
          'GAMEPORT_DIGITAL_REST': "the digital stick at rest at the reference's centre",
          'GAMEPORT_DIGITAL_HIGH': "the digital stick's right and down short of the range"}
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
    lib.gameport_digital.restype = C.c_int16
    lib.gameport_digital.argtypes = [C.c_int, C.c_int, C.c_int]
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


def digital(lib) -> str:
    """The digital stick through the original's joystick routine (the docstring)."""
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / 'tools'))
    import comanche_model as CM
    import root_model as RM
    from translator import interp as I
    from translator.prog386 import LOAD, PM_BASE
    image = bytes(CM.relocated(RM.root(), LOAD))
    mem = bytearray(0x200000)
    lin = LOAD * 16
    mem[lin:lin + len(image)] = image
    base = lin + PM_BASE
    rd = lambda a, n: int.from_bytes(mem[base + a:base + a + n], 'little')  # noqa: E731
    mnu = ROOT / 'tmp/dos/installed/COMANCHE/COMANCHE.MNU'
    pins = dict(reversed(line.split()) for line in
                (ROOT / 'manifest/dos-installed.sha256').read_text().splitlines() if line.strip())
    data = mnu.read_bytes()
    if hashlib.sha256(data).hexdigest() != pins['COMANCHE.MNU'] or len(data) != 35:
        raise AssertionError(f'{mnu} is not the pinned COMANCHE.MNU')
    mem[base + 0x25E4C:base + 0x25E4C + 35] = data  # as (root, 06F10h) reads it
    cal = tuple(rd(0x25E4C + 2 * k, 2) for k in range(6))
    if cal != (195, 495, 242, 663, 455, 430):
        raise AssertionError(f'the shipped calibration {cal} is not the one the digital stick assumes')
    mem[base + 0x25E63] = 3                 # Normal Joystick: X and Y timed ((root, 27A18h))
    sentinel, top = 0xDEAD0, 0x7FFF0
    if lin + len(image) >= base + top - 16:
        raise AssertionError("the image overlaps the check's stack")

    def frame(axes: tuple[int, int]) -> tuple[int, int]:
        lib.rt_joystick((C.c_int16 * 4)(axes[0], axes[1], 0, 0), 0)
        for a in (0x19E58, 0x19E5C):        # the cyclic zeroed first, as (root, 1A5BCh)
            mem[base + a:base + a + 4] = bytes(4)
        regs = {r: 0 for r in I.R32}
        regs.update(es=0x28, cs=0x20, ss=0x28, ds=0x28, fs=0x28, gs=0x28, cr0=1, gdtb=0,
                    gdtl=0, idtb=0, idtl=0, flagsx=0x0202)
        regs['esp'] = top - 4
        mem[base + top - 4:base + top] = sentinel.to_bytes(4, 'little')
        flags = {f: 0 for f in ('CF', 'OF', 'ZF', 'SF', 'PF', 'AF', 'DF', 'TF')} | {'IF': 1}
        cache = {r: (base, True) for r in I.SREGS}
        s = I.State32(regs, flags, mem, cache, 0x1A296 - PM_BASE, strict=False)
        s.port_in = lambda port, w: lib.gameport_read() if port == 0x201 else 0xFF
        for _ in range(100000):
            if s.ip == sentinel:
                break
            I.step(s)
            for port, _v, _w in s.outs:
                if port == 0x201:
                    lib.gameport_fire()
            s.outs.clear()
        else:
            raise AssertionError('the joystick routine did not return')
        sx = lambda v: v - (1 << 32) if v >> 31 else v  # noqa: E731
        return sx(rd(0x19E58, 4)), sx(rd(0x19E5C, 4))

    d = lib.gameport_digital
    rest = (d(0, 0, 0), d(1, 0, 0))
    left, right, up, down = (d(0, 1, 0), rest[1]), (d(0, 0, 1), rest[1]), (rest[0], d(1, 1, 0)), (rest[0], d(1, 0, 1))
    steps = [('at rest, the first frame', rest, (0, 0)),
             ('right', right, (512, 0)), ('at rest', rest, (0, 0)),
             ('up', up, (0, -512)), ('left', left, (-512, 0)), ('down', down, (0, 512)),
             ('at rest', rest, (0, 0)),
             ('up and left', (left[0], up[1]), (-512, -512)), ('at rest', rest, (0, 0)),
             ('left after it', left, (-512, 0)), ('up after it', up, (0, -512)),
             ('down and right', (right[0], down[1]), (512, 512)), ('at rest', rest, (0, 0)),
             ('right after it', right, (512, 0)), ('down after it', down, (0, 512)),
             ('at rest', rest, (0, 0))]
    for what, axes, want in steps:
        got = frame(axes)
        if got != want:
            raise AssertionError(f'the digital stick {what}: the cyclic {got}, not {want}')
    return f'digital stick: {len(steps)} frames through (root, 1A296h), centred at rest and every direction full without calibrating'


def run(plant: str | None) -> list[str]:
    (ROOT / 'tmp').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='gameport-', dir=ROOT / 'tmp') as tmp:
        lib = build(Path(tmp), plant)
        if lib.gameport_read() != 0xff:
            raise AssertionError('the model reads other than FFh with no joystick connected')
        empty()
        return [check(lib, m) for m in MILESTONES] + [digital(lib)]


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
