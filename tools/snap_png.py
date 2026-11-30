#!/usr/bin/env python3
# Adapted from X-Wing tools/snap_png.py at 7d52e3c: Comanche's unchained display (docs/feasibility.md).
"""Render a snapshot's frame (vram.bin + dac.bin) as PNG.

The game shows unchained 256-colour pages (sequencer memory mode 06h) with an 82-byte
line stride and 240 rows (CRTC 09h = 41h over mode 12h's 480 lines), two pages 7D00h
apart. DOSBox-X keeps plane p of VGA byte a at
vram[a * 4 + p], so pixel (x, y) of the page at START is
vram[(START + y * STRIDE + x // 4) * 4 + x % 4]. --chain4 reads mode 13h instead.
"""

from __future__ import annotations

import argparse
import struct
import zlib
from pathlib import Path

WIDTH, STRIDE, ROWS = 320, 82, 240


def write_png(path: Path, width: int, height: int, rgb: bytes) -> None:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack('>I', len(data)) + kind + data +
                struct.pack('>I', zlib.crc32(kind + data) & 0xFFFFFFFF))
    rows = b''.join(b'\0' + rgb[y * width * 3:(y + 1) * width * 3] for y in range(height))
    path.write_bytes(b'\x89PNG\r\n\x1a\n' +
                     chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)) +
                     chunk(b'IDAT', zlib.compress(rows, 9)) + chunk(b'IEND', b''))


def unchained(planes: bytes, start: int, stride: int = STRIDE, rows: int = ROWS) -> bytes:
    return bytes(planes[((start + y * stride + (x >> 2)) << 2) | (x & 3)]
                 for y in range(rows) for x in range(WIDTH))


def chain4(planes: bytes) -> bytes:
    return bytes(planes[((a & ~3) << 2) | (a & 3)] for a in range(64000))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('snapshot', type=Path, help='snap-<name> directory')
    parser.add_argument('-o', '--output', type=Path)
    parser.add_argument('--start', type=lambda s: int(s, 0), default=0, help='page start (VGA byte)')
    parser.add_argument('--stride', type=int, default=STRIDE)
    parser.add_argument('--rows', type=int, default=ROWS)
    parser.add_argument('--chain4', action='store_true')
    args = parser.parse_args()
    planes = (args.snapshot / 'vram.bin').read_bytes()
    pixels = chain4(planes) if args.chain4 else unchained(planes, args.start, args.stride, args.rows)
    rows = 200 if args.chain4 else args.rows
    dac = (args.snapshot / 'dac.bin').read_bytes()
    palette = [bytes(min(255, c * 255 // 63) for c in dac[i * 3:i * 3 + 3]) for i in range(256)]
    write_png(args.output or args.snapshot / 'frame.png', WIDTH, rows, b''.join(palette[p] for p in pixels))


if __name__ == '__main__':
    main()
