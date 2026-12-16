#!/usr/bin/env python3
"""The plants of tests/hle386.py: one defect in each native twin (src/hle386, assembled
with -DPLANT_<name>), each of which its row's check must fail.

Written for this project (open work 16h).
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
# (plant, the twin it is in, the visits its check runs, what the defect is, whether its
# check is the live one, tests/hle386.py --live): visits that
# exercise the plant's path (MEASURED: the mixer's visits 1-10 are silence, whose sums never
# carry out of shr; the columns' visit 1 has no bank, so no column takes the carry path;
# the terrain's table plant, a visit after its first entry made a generation; the RLE and
# search plants, early visits: a later one is never captured, the planted
# picture or palette leaving the lockstep first; the search's visit 1 prices one entry)
PLANTS = [
    ("TWIN_MIXER", "mixer", "1,40", "rcl's carry lost (src/hle386/mixer.s)"),
    ("LIVE_MIXER", "mixer", "1,40", "the live skip leaves the ring count behind (src/hle386/mixer.s mx_skip)", True),
    ("TWIN_TERRAIN", "terrain", "1", "a drawn run one row short (src/hle386/terrain.s)"),
    ("TWIN_TERRAIN_WRAP", "terrain", "1", "the row index carries out of the 64 KiB buffer (src/hle386/terrain.s)"),
    ("TWIN_TERRAIN_IDX", "terrain", "1", "the map index's two positions swapped (src/hle386/terrain.s TR_IDX)"),
    ("TWIN_TERRAIN_TABLE", "terrain", "2", "no new generation after the first entry: the stale table read (src/hle386/terrain.s tr_gen)"),
    ("TWIN_COLUMNS", "columns", "1,2", "a column's carry added twice (src/hle386/columns.s)"),
    ("TWIN_RLE", "rle", "1", "a count's run one byte short (src/hle386/rle.s)"),
    ("TWIN_NEAREST", "nearest", "2", "the third byte priced against the second (src/hle386/nearest.s)"),
    ("TWIN_REMAP", "remap", "1", "each word's second byte mapped through its next entry (src/hle386/remap.s)"),
    ("TWIN_SKY", "sky", "1", "a row of each ten in a column's run not written (src/hle386/sky.s sky_rows)"),
    ("TWIN_SORT", "sort", "1", "of equal keys the first found kept as the largest (src/hle386/sort.s)"),
    ("TWIN_HIGHLIGHT", "highlight2", "1", "each word's second byte mapped through its next entry (src/hle386/highlight0.s)"),
]


def main() -> int:
    missed = []
    for plant, svc, visits, what, *live in PLANTS:
        r = subprocess.run([sys.executable, "tests/hle386.py", svc, "--visits", visits, "--plant", plant]
                           + (["--live"] if live else []),
                           cwd=REPO, capture_output=True, text=True)
        out = r.stdout + r.stderr
        # caught by the comparison: a twin run that differs from the original (not a
        # capture short, a stop or a platform call)
        caught = r.returncode != 0 and f"HLE386 FAIL {svc}" in out and \
            re.search(r"twin, [a-z ]+: FAIL (?!reached|the host stack|68k error)", out) is not None
        print(f"plant {plant} ({what}): {'caught' if caught else 'MISSED'}", flush=True)
        if not caught:
            print(out[-1500:])
            missed.append(plant)
    print(f"hle386 sabotage: {len(PLANTS) - len(missed)} of {len(PLANTS)} caught")
    if missed:
        print(f"SABOTAGE FAIL hle386: missed {', '.join(missed)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
