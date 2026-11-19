"""Static model of Comanche's files and the reference traces.

Adapted from X-Wing tools/xwing_model.py at 7d52e3c: the trace readers only. X-Wing's
overlay manager, music drivers and their constants are dropped; Comanche has neither
(docs/source-inventory.md). The scope is empty until P2 models COMANCHE.EXE's unpacked
image, the 16-bit stub and the 32-bit protected-mode segment (docs/open-work.md).

Module address = module offset: (root, offset) in COMANCHE.EXE's unpacked load image.
"""

from __future__ import annotations

import csv
import gzip
import struct
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
REF = REPO / 'tmp/dos/configured/COMANCHE'
RUNS = REPO / 'ref/dosbox/runs'
ROOT = 'COMANCHE.EXE'
SCOPE: tuple[str, ...] = ()          # modules the translator takes: none before P2
OUT_OF_SCOPE: tuple[str, ...] = ()


@dataclass
class Module:
    name: str
    data: bytes                 # load image, unrelocated
    fixups: list[int] = field(default_factory=list)  # module offsets of segment words


def mz(path: Path) -> tuple[bytes, list[tuple[int, int]], tuple[int, int]]:
    data = path.read_bytes()
    last, pages, nrel, hdr = struct.unpack_from('<HHHH', data, 2)
    size = pages * 512 - (512 - last if last else 0) - hdr * 16
    ip, cs = struct.unpack_from('<HH', data, 0x14)
    relo = struct.unpack_from('<H', data, 0x18)[0]
    rels = [struct.unpack_from('<HH', data, relo + 4 * i) for i in range(nrel)]
    return data[hdr * 16: hdr * 16 + size], rels, (cs, ip)


def load_modules(ref: Path = REF) -> dict[str, Module]:
    """The modules in SCOPE. COMANCHE.EXE on disk is LZEXE-packed; its unpacked image
    (tools/unlzexe.py, checked by make inspect) becomes the root in P2."""
    if SCOPE:
        raise NotImplementedError('MODEL / NO LOADER FOR A NON-EMPTY SCOPE YET (P2)')
    return {}


def relocated(m: Module, load: int) -> bytearray:
    """Module bytes with every fixup word += load (segment)."""
    out = bytearray(m.data)
    for a in m.fixups:
        struct.pack_into('<H', out, a, (struct.unpack_from('<H', out, a)[0] + load) & 0xFFFF)
    return out


def events_path(trace: Path) -> Path:
    return trace / 'events.csv.gz'


def events(trace: Path, kinds: tuple[str, ...] = ()):
    """Rows of events.csv.gz as lists [icount, kind, module, offset, detail]. With `kinds`,
    lines are filtered by grep first: the log can hold tens of millions of service lines."""
    path = events_path(trace)
    if not kinds:
        with gzip.open(path, 'rt', errors='replace') as f:
            next(f)
            for line in f:
                yield line.rstrip('\n').split(',', 4)
        return
    pattern = '|'.join(f',{k},' for k in kinds)
    proc = subprocess.Popen(f'gzip -dc "{path}" | grep -E "{pattern}"', shell=True,
                            stdout=subprocess.PIPE, text=True, errors='replace')
    for line in proc.stdout:
        row = line.rstrip('\n').split(',', 4)
        if len(row) == 5 and row[1] in kinds:
            yield row
    if proc.wait() not in (0, 1):
        raise ValueError(f'{path}: cannot read')


def runs(pattern: str = 'latest') -> list[Path]:
    """Traces of the runs matching a glob. 'latest' is the newest milestone set of
    tools/reference.py (P1): the base name of the most recent `*-m00-entry` run, host
    references (`host-*`, `--polls`: m00 and m01 only) excluded."""
    if pattern == 'latest':
        entries = sorted((p for p in RUNS.glob('*-m00-entry') if not p.name.startswith('host-')),
                         key=lambda p: p.stat().st_mtime)
        if not entries:
            return []
        pattern = entries[-1].name[:-len('m00-entry')] + '*'
    return sorted(p / 'trace' for p in RUNS.glob(pattern) if (p / 'trace/summary.txt').exists())


def executed(traces: list[Path]) -> dict[str, set[int]]:
    """Union of executed instruction starts per module."""
    out: dict[str, set[int]] = {}
    for t in traces:
        for f in t.glob('executed-*.bin'):
            name = f.name[len('executed-'):-len('.bin')]
            out.setdefault(name, set()).update(i for i, b in enumerate(f.read_bytes()) if b)
    return out


def edges(traces: list[Path]) -> set[tuple[str, int, str, int]]:
    out = set()
    for t in traces:
        with (t / 'edges.csv').open() as f:
            for r in csv.DictReader(f):
                out.add((r['from_module'], int(r['from_offset'], 16),
                         r['to_module'], int(r['to_offset'], 16)))
    return out


def csv_rows(traces: list[Path], name: str) -> list[dict]:
    rows = []
    for t in traces:
        p = t / name
        if p.exists():
            with p.open() as f:
                for r in csv.DictReader(f):
                    r['_run'] = t.parent.name
                    rows.append(r)
    return rows


def residency(path: Path) -> list[tuple[int, int, str, int]]:
    """(first linear, end linear, module, module offset of first) rows."""
    with path.open() as f:
        return [(int(r['first_para'], 16) * 16, (int(r['last_para'], 16) + 1) * 16, r['module'],
                 int(r['module_offset'], 16)) for r in csv.DictReader(f)]


def locate(rows: list[tuple[int, int, str, int]], linear: int) -> tuple[str, int] | None:
    for lo, hi, mod, off in rows:
        if lo <= linear < hi:
            return mod, off + linear - lo
    return None


def cpu_writes(traces: list[Path], skip: tuple[str, ...] = ()) -> dict[str, dict[int, set[str]]]:
    """Module offset -> writer sites, from snapshot writes.csv (last writer since load,
    mapped by the snapshot's residency) and code-writes.csv (writes into executed
    paragraphs, with their target module and offset at the time of the write). Writers
    in `skip` are left out."""
    out: dict[str, dict[int, set[str]]] = {}

    def add(rows, lo, hi, writer):
        if writer in skip:
            return
        for a in range(lo, hi + 1):
            hit = locate(rows, a)
            if hit:
                out.setdefault(hit[0], {}).setdefault(hit[1], set()).add(writer)

    for t in traces:
        for snap in t.glob('snap-*'):
            rows = residency(snap / 'residency.csv')
            if (snap / 'writes.csv').exists():
                with (snap / 'writes.csv').open() as f:
                    for r in csv.DictReader(f):
                        add(rows, int(r['first_linear'], 16), int(r['last_linear'], 16),
                            f"{r['writer_module']}+{int(r['writer_offset'], 16):05X}")
        with (t / 'code-writes.csv').open() as f:
            for r in csv.DictReader(f):
                writer = f"{r['writer_module']}+{int(r['writer_offset'], 16):05X}"
                if writer in skip or r['target_module'] == '-':
                    continue
                off = int(r['target_offset'], 16)
                for k in range(int(r['width'])):
                    out.setdefault(r['target_module'], {}).setdefault(off + k, set()).add(writer)
    return out


def writes_by(traces: list[Path], writer: str) -> list[tuple[Path, int, int]]:
    """(trace, load segment, linear) of every byte a writer wrote (both write logs)."""
    out = []
    for t in traces:
        load = int(dict(l.split('=') for l in (t / 'summary.txt').read_text().split())['load_seg'], 16)
        mod, off = writer.split('+')
        for snap in t.glob('snap-*'):
            if (snap / 'writes.csv').exists():
                with (snap / 'writes.csv').open() as f:
                    for r in csv.DictReader(f):
                        if r['writer_module'] == mod and int(r['writer_offset'], 16) == int(off, 16):
                            out += [(t, load, a) for a in range(int(r['first_linear'], 16),
                                                                int(r['last_linear'], 16) + 1)]
        with (t / 'code-writes.csv').open() as f:
            for r in csv.DictReader(f):
                if r['writer_module'] == mod and int(r['writer_offset'], 16) == int(off, 16):
                    a = int(r['target_linear'], 16)
                    out += [(t, load, a + k) for k in range(int(r['width']))]
    return out
