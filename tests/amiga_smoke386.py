#!/usr/bin/env python3
"""The A1200 image's smoke on the 68030 model (make smoke): the image (amiga/Makefile:
Comanche.cpp's takeover, src/platform/amiga/platform386.c, src/runtime386 built live,
build/gen/root386.s) boots from the Shell, takes the machine over and runs the game
with nothing replayed. A gdb fixture captures each frame the display shows (at
amiga_display_shown: the bitplanes and the colour table the copper loads) until
--captures frames or --fields fields. The run passes when:
- the takeover ran at least 100 fields, with no runtime stop and no hand-back (the game
  never exits by itself);
- one shown frame equals the reference's m02-logo frame (the NovaLogic logo): every
  pixel of the snapshot's displayed page (tools/snap_png.py's unchained layout, at the
  start addresses the game's page flips write: 0001h and 7D01h, both pages holding the
  logo there, MEASURED) and every colour of its DAC, at the copper's 8 bits
  (Comanche.cpp buildPalette).
The pixels come from generated code and the VGA model; the comparison is with the
original under the reference emulator. Written for this project after Wing Commander
2's amiga/diag_smoke.gdb and tests/display_audit.py (manifest/references.tsv).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import host386 as H  # noqa: E402

REPO = H.REPO
AMIGA = REPO / "amiga"
IMAGE = AMIGA / "out/Comanche"
OUT = REPO / "tmp/amiga-smoke386"
MILESTONE = "m02-logo"
WIDTH, STRIDE, ROWS = 320, 82, 200


def reference_starts(ref: H.Reference) -> set[int]:
    """The start addresses the game's page flip writes (docs/feasibility.md): CRTC 0Dh's
    value at (root, 1746Ah), 0Ch's at (root, 17476h), from the reference's port log."""
    import csv
    lows, highs = set(), set()
    for r in csv.DictReader((ref.trace / "ports.csv").open()):
        if r["direction"] == "out" and int(r["port"], 16) == 0x3D5:
            {0x1746A: lows, 0x17476: highs}.get(int(r["source_offset"], 16), set()).add(int(r["value"], 16))
    if len(lows) != 1 or not highs:
        raise SystemExit(f"SMOKE386 FAIL: the reference's page flips: low bytes {lows}, high {highs}")
    low = lows.pop()
    return {h << 8 | low for h in highs}


def reference_frame() -> tuple[bytes, list[tuple[int, int, int]]]:
    ref = H.Reference(MILESTONE)
    snap = ref.trace / f"snap-{H.triggers(MILESTONE)[-1][0]}"
    vram, dac = (snap / "vram.bin").read_bytes(), (snap / "dac.bin").read_bytes()
    pages = {bytes(vram[((start + y * STRIDE + (x >> 2)) << 2) | (x & 3)]
                   for y in range(ROWS) for x in range(WIDTH)) for start in reference_starts(ref)}
    if len(pages) != 1:
        raise SystemExit(f"SMOKE386 FAIL: the reference's {MILESTONE} pages differ")
    eight = [((c & 0x3F) * 0x04104104 >> 24) & 0xFF for c in dac]
    return pages.pop(), [tuple(eight[i * 3:i * 3 + 3]) for i in range(256)]


def fixture(out: Path, captures: int, fields: int) -> Path:
    text = f"""set $k = 0
break rt_stop
commands
  silent
  printf "COM_SMOKE_STOP %s\\n", amiga386_log
  x/s *(char **)($sp+4)
  quit 1
end
break Comanche::handBack
commands
  silent
  printf "COM_SMOKE_EARLY_EXIT amiga_frames=%u %s\\n", amiga_frames, amiga386_log
  quit 1
end
break amiga_display_shown
commands
  silent
  set $b = amiga_bitmap
  eval "dump binary memory {out}/%d-planes.bin %u %u", $k, $b.Planes[0], $b.Planes[0] + 64000
  eval "dump binary memory {out}/%d-colours.bin %u %u", $k, &amiga_colours, &amiga_colours[770]
  printf "COM_CAPTURE %d field %u bpr %u planes %08x %08x\\n", $k, amiga_frames, $b.BytesPerRow, $b.Planes[0], $b.Planes[7]
  set $k = $k + 1
  if $k >= {captures}
    printf "COM_SMOKE_END captures amiga_frames=%u converted=%u palettes=%u keys=%u\\n", amiga_frames, amiga386_frames, amiga386_palettes, amiga386_keys
    quit 0
  end
  continue
end
break Comanche::verticalBlank if amiga_frames >= {fields}
commands
  silent
  printf "COM_SMOKE_END fields amiga_frames=%u converted=%u palettes=%u keys=%u\\n", amiga_frames, amiga386_frames, amiga386_palettes, amiga386_keys
  quit 0
end
continue
"""
    path = out / "smoke.gdb"
    path.write_text(text)
    return path


def shown(planes: bytes, bpr: int) -> bytes:
    """Chunky pixels from 8 consecutive bitplanes (Comanche.cpp: plane k at k * 8000)."""
    size = bpr * ROWS
    out = bytearray(WIDTH * ROWS)
    for y in range(ROWS):
        for xb in range(WIDTH // 8):
            bits = [planes[k * size + y * bpr + xb] for k in range(8)]
            for b in range(8):
                out[y * WIDTH + xb * 8 + b] = sum(((bits[k] >> (7 - b)) & 1) << k for k in range(8))
    return bytes(out)


def colours(table: bytes) -> list[tuple[int, int, int]]:
    words = [int.from_bytes(table[i:i + 4], "big") for i in range(0, len(table), 4)]
    if words[0] >> 16 != 256:
        raise SystemExit("SMOKE386 FAIL: the colour table is not 256 entries")
    top = [w >> 24 for w in words[1:1 + 768]]
    return [tuple(top[i * 3:i * 3 + 3]) for i in range(256)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--captures", type=int, default=60, help="shown frames to capture")
    ap.add_argument("--fields", type=int, default=50 * 600, help="fields before the run ends")
    ap.add_argument("--limit", type=float, default=3600, help="seconds for the model run")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--image", type=Path, default=IMAGE,
                    help="the image's path without .elf/.exe (a planted one: no build)")
    args = ap.parse_args()
    elf, exe = args.image.with_suffix(".elf"), args.image.with_suffix(".exe")
    if not args.no_build and args.image == IMAGE:
        r = subprocess.run(["bash", "-c", ". amiga/env.sh >/dev/null && make -s gen386 && "
                            "make -s -C amiga"], cwd=REPO, capture_output=True, text=True)
        if r.returncode:
            print(r.stdout[-2000:] + r.stderr[-2000:])
            print("SMOKE386 FAIL: the build failed")
            return 1
    want_pixels, want_colours = reference_frame()
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    gdb = fixture(OUT, args.captures, args.fields)
    env = dict(os.environ)
    env.update(AMIGA_CPU="68030", COM_ELF=str(elf))
    for k in ("AMIGA_SETUP", "FAST_KB", "FAST_MEMORY", "EXTRA_ARGS"):
        env.pop(k, None)
    t0 = time.monotonic()
    p = subprocess.Popen(["bash", str(AMIGA / "debug.sh"), "", str(gdb), str(exe)], cwd=AMIGA,
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, env=env)
    try:
        log, _ = p.communicate(timeout=args.limit)
        timed_out = False
    except subprocess.TimeoutExpired:
        # stop this project's recorded emulator (FSUAE_COMMON); gdb then loses its target
        subprocess.run(["bash", "-c", '. ./env.sh >/dev/null && . "$FSUAE_COMMON" && '
                        'fsuae_stop_previous'], cwd=AMIGA)
        log, _ = p.communicate()
        timed_out = True
    dt = time.monotonic() - t0
    (OUT / "run.log").write_text(log)
    for tag in ("COM_SMOKE_STOP", "COM_SMOKE_EARLY_EXIT"):
        m = re.search(rf"^{tag}.*$", log, re.M)
        if m:
            print(f"SMOKE386 FAIL: {m.group(0)}; {OUT / 'run.log'}")
            return 1
    end = re.search(r"^COM_SMOKE_END (\w+) amiga_frames=(\d+) converted=(\d+) palettes=(\d+) keys=(\d+)",
                    log, re.M)
    if timed_out or not end:
        print(f"SMOKE386 FAIL: no result in {dt:.0f} s; {OUT / 'run.log'}")
        return 1
    fields = int(end.group(2))
    caps = re.findall(r"^COM_CAPTURE (\d+) field (\d+) bpr (\d+)", log, re.M)
    print(f"68030 model run: {dt:.0f} s, {fields} fields, {len(caps)} frames shown "
          f"({end.group(3)} converted, {end.group(4)} palettes), ended by {end.group(1)}")
    match = None
    closest = None
    for k, field, bpr in caps:
        got = shown((OUT / f"{k}-planes.bin").read_bytes(), int(bpr))
        pal = colours((OUT / f"{k}-colours.bin").read_bytes())
        pixels = sum(a != b for a, b in zip(got, want_pixels))
        cols = sum(a != b for a, b in zip(pal, want_colours))
        if closest is None or (pixels, cols) < closest[1:]:
            closest = (k, pixels, cols, field)
        if not pixels and not cols:
            match = (k, field)
            break
    problems = []
    if fields < 100:
        problems.append(f"the takeover ran {fields} fields")
    if not match:
        c = (f"closest: capture {closest[0]} at field {closest[3]}, {closest[1]} pixels and "
             f"{closest[2]} colours differ" if closest else "no frame shown")
        problems.append(f"no shown frame equals the reference's {MILESTONE} frame ({c})")
    if problems:
        print("SMOKE386 FAIL: " + "; ".join(problems))
        return 1
    print(f"shown frame {match[0]} at field {match[1]} equals the reference's {MILESTONE} frame")
    print("SMOKE386 PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
