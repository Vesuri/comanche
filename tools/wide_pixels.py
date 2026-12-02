#!/usr/bin/env python3
"""The terrain's wide pixels on the shown pages (open work 16m): how many of a snapshot's
pixels repeat, horizontally and vertically, in the 3D view.

  wide_pixels.py SNAP...

Each SNAP is a reference snapshot directory (vram.bin, as tools/snap_png.py reads it); its
page at VGA byte 0 is measured. Over the view (rows 12-165, columns 40-279: inside the
cockpit's struts, MEASURED on m11-flight's frame) each aligned group of four pixels counts
as "paired" when pixels 0=1 and 2=3, "one colour" when all four are equal; over rows 0-165
each even row counts as "doubled" when the row below equals it. Written for this project.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from snap_png import WIDTH, unchained                        # noqa: E402

ROWS = (12, 166)
COLS = (40, 280)


def measure(px):
    row = lambda y: px[y * WIDTH:(y + 1) * WIDTH]          # noqa: E731
    paired = one = groups = 0
    for y in range(*ROWS):
        r = row(y)
        for x in range(COLS[0], COLS[1], 4):
            groups += 1
            paired += r[x] == r[x + 1] and r[x + 2] == r[x + 3]
            one += r[x] == r[x + 1] == r[x + 2] == r[x + 3]
    doubled = sum(row(y) == row(y + 1) for y in range(0, ROWS[1], 2))
    return 100 * paired / groups, 100 * one / groups, doubled, ROWS[1] // 2


def main() -> int:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    for snap in sys.argv[1:]:
        p, o, d, n = measure(unchained(Path(snap, "vram.bin").read_bytes(), 0))
        print(f"{Path(snap).name}: paired {p:.1f}%, one colour {o:.1f}%, rows doubled {d} of {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
