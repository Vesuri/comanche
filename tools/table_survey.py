#!/usr/bin/env python3
"""The map's table-fed indirect sites (docs/static-map.md, Coverage): each protected-mode
`call reg` or `jmp reg` of tmp/map/indirect.csv whose register is loaded, a few decoded
instructions before, by `mov reg, [index*4 + table]`, with the table's dwords read as
code pointers while they point into the root, and those entries the map has not decoded.
Entry 0 may be unused (an index from 1). A candidate needs its index range derived from the code before it becomes an
annotations/entries.csv row; dwords past the real table (data, zeros) are listed too.
Run after make map."""

from __future__ import annotations

import csv
import re
import struct
import sys
from pathlib import Path

import capstone

sys.path.insert(0, str(Path(__file__).resolve().parent))
import root_model as R  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
MAP = REPO / "tmp/map"
PM_BASE = 0x1800            # (root, EIP + 1800h) in 32-bit code
DECODED = (1, 3)            # tmp/map/*.cls: executed and static-only instruction starts
PM32 = 4                    # tmp/map/modes.bin


def main() -> int:
    img = bytes(R.root().data)
    cls = (MAP / "COMANCHE.EXE.cls").read_bytes()
    modes = (MAP / "modes.bin").read_bytes()
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)

    def text(off: int) -> str | None:
        for i in md.disasm(img[off:off + 16], off - PM_BASE, 1):
            return f"{i.mnemonic} {i.op_str}"
        return None
    starts = [o for o, c in enumerate(cls) if c in DECODED and modes[o] == PM32]
    index = {o: k for k, o in enumerate(starts)}
    with (MAP / "indirect.csv").open() as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        off = int(r["offset"], 16)
        if not r["instruction"].startswith("pm32") or off not in index:
            continue
        reg = r["instruction"].split()[-1]
        table = None
        for j in range(index[off] - 1, max(index[off] - 12, -1), -1):
            t = text(starts[j])
            if t is None:
                break
            m = re.match(rf"mov {reg}, dword ptr \[(\w+)\*4 \+ (0x[0-9a-f]+)\]", t)
            if m:
                table = int(m.group(2), 16) + PM_BASE
                break
            if t.split()[0] in ("ret", "jmp", "call"):
                break
        if table is None:
            continue
        entries = []
        for e in range(64):
            v = struct.unpack_from("<I", img, table + 4 * e)[0] + PM_BASE
            if not PM_BASE <= v < len(img):
                if e == 0:          # a table indexed from 1: the view table at (root 9459h)
                    continue
                break
            entries.append(v)
        missing = [v for v in entries if cls[v] not in DECODED]
        print(f"site {off:05X} {r['instruction']:18} table {table:05X} entries {len(entries):2} "
              f"traced {r['traced_targets'] or '-':30} undecoded {' '.join(f'{v:05X}' for v in missing) or '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
