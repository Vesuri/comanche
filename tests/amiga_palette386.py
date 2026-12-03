#!/usr/bin/env python3
"""The palette shown with its picture (make t-amiga-palette386): the A1200 test image on
the step 16 profile's machine (tools/perf_flight.py run_fixture) presses Enter in the
attract demo's flight (the Shell argument KEYS, platform386.c test_key; field 1600, as
tools/perf_keys.py), which leaves the demo's night-vision palette for the pilot
selector's picture and palette. The game draws the picture in the hidden page, flips to
it and loads the whole DAC in the retrace it waits for ((root, 17408h), then 2C4B6h), so
a VGA shows the two together. A gdb fixture records each palette the game loads (at the
return sites of its calls of 2C4B6h and 2C4CFh, the DAC loads: the 3C8h writes of every
milestone's port log are theirs and the BIOS's, MEASURED) with the picture of the page
then shown (vga_shown_start, the stride 82, 240 rows), and captures every frame the
display shows from field FROM to field END (at amiga_display_shown: the bitplanes and the
copper's colour table, as tests/amiga_smoke386.py). The run passes when:
- no runtime stop and no hand-back;
- every frame shown has a palette the game loaded whole (none half loaded, its 768
  bytes in one rep outsb at 2C4CCh that the field task may interrupt);
- every frame shown whose pixels are a loaded palette's picture has that palette (none
  the picture with the palette before it);
- the pilot selector's load (its return site (root, 2A7DDh)) was recorded after the key
  and a frame showed its picture with its palette;
- every page change was shown at the first field that found it, unless the DAC was
  being written (platform386.c amiga386_held equal to amiga386_held_dac over the run:
  the fields that left a changed page unshown, and those of them that waited for the
  DAC).
--sabotage builds the image with each plant (build/amiga-plant/<name>, as
tests/amiga_smoke386_sabotage.py) and must fail it. Written for this project.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import amiga_smoke386 as S  # noqa: E402
import perf_flight as F  # noqa: E402

REPO = S.REPO
OUT = REPO / "tmp/amiga-palette386"
KEY_AT, FROM, END = 1600, 1590, 2000    # Enter; captures from FROM; the selector waits by END
PILOTS = 0x2A7DD                        # the pilot selector's load after the key (MEASURED: its only one)
# The return sites of the calls of the DAC loads 2C4B6h and 2C4CFh (the root's E8h calls of
# them, MEASURED by scanning the image)
SITES = (0x06FD2, 0x070CF, 0x07197, 0x07CC8, 0x2A4FB, 0x2A72D, 0x2A7DD, 0x2A89E, 0x2A8F0,
         0x2A9C4, 0x08277)
PLANTS = [("PALETTE_LATE", "the palette shown after its pixels were (platform386.c amiga386_field)",
           "another palette"),
          ("EVERY_OTHER_FIELD", "a page shown at every second field only (platform386.c amiga386_field)",
           "unshown")]


def fixture(out: Path) -> str:
    loads = "".join(f"""break *R_{s:05X}
commands
  silent
  eval "dump binary memory {out}/load-%d-dac.bin %u %u", $p, vga_dac, vga_dac + 768
  eval "dump binary memory {out}/load-%d-planes.bin %u %u", $p, vga_planes, (char *) vga_planes + 0x40000
  printf "COM_PAL_LOAD %d site {s:05X} field %u start %u\\n", $p, amiga_frames, vga_shown_start
  set $p = $p + 1
  continue
end
""" for s in SITES)
    return f"""set pagination off
set confirm off
set width 0
set $k = 0
set $p = 0
break rt_stop
commands
  silent
  printf "COM_PAL_STOP %s\\n", amiga386_log
  x/s *(char **)($sp+4)
  quit 1
end
break Comanche::handBack
commands
  silent
  printf "COM_PAL_EARLY_EXIT %s\\n", amiga386_log
  quit 1
end
{loads}break amiga_display_shown if amiga_frames >= {FROM}
commands
  silent
  set $b = amiga_bitmap
  eval "dump binary memory {out}/%d-planes.bin %u %u", $k, $b.Planes[0], $b.Planes[0] + {S.WIDTH * S.ROWS}
  eval "dump binary memory {out}/%d-colours.bin %u %u", $k, &amiga_colours, &amiga_colours[770]
  printf "COM_CAPTURE %d field %u bpr %u\\n", $k, amiga_frames, $b.BytesPerRow
  set $k = $k + 1
  continue
end
break Comanche::verticalBlank if amiga_frames >= {END}
commands
  silent
  printf "COM_PAL_HELD %u dac %u\\n", amiga386_held, amiga386_held_dac
  printf "COM_PERF_OK\\n"
  quit 0
end
continue
"""


def picture(planes: bytes, start: int) -> bytes:
    """The page at start as the display shows it: pixel x of row y is plane x & 3's byte at
    start + 82y + x / 4 (the game's unchained 256 colours, tools/snap_png.py's layout)."""
    out = bytearray(S.WIDTH * S.ROWS)
    for y in range(S.ROWS):
        for x in range(S.WIDTH):
            out[y * S.WIDTH + x] = planes[(x & 3) * 0x10000 + ((start + y * S.STRIDE + (x >> 2)) & 0xFFFF)]
    return bytes(out)


def copper(dac: bytes) -> list[tuple[int, int, int]]:
    """The DAC at the copper's 8 bits (Comanche.cpp buildPalette: v * 04104104h, its top byte)."""
    top = [(((v & 0x3F) * 0x04104104) >> 24) & 0xFF for v in dac]
    return [tuple(top[i * 3:i * 3 + 3]) for i in range(256)]


def check(image: Path, timeout: int, OUT: Path = OUT) -> int:
    if OUT.exists():
        subprocess.run(["rm", "-rf", str(OUT)], check=True)
    OUT.mkdir(parents=True)
    a = SimpleNamespace(exe=image.with_suffix(".exe"), elf=image.with_suffix(".elf"), timeout=timeout)
    try:
        lines = F.run_fixture(a, OUT, OUT / "run", fixture(OUT), "", f"KEYS={KEY_AT}:44")
    except SystemExit as e:
        log = (OUT / "gdb.log").read_text() if (OUT / "gdb.log").exists() else ""
        tag = next((x for x in log.splitlines() if x.startswith(("COM_PAL_STOP", "COM_PAL_EARLY_EXIT"))), str(e))
        print(f"PALETTE386 FAIL: {tag}; {OUT / 'gdb.log'}")
        return 1
    return analyse(lines, OUT)


def analyse(lines: list[str], OUT: Path) -> int:
    loads = [(int(m[0]), int(m[1], 16), int(m[2]), int(m[3])) for m in
             (re.match(r"COM_PAL_LOAD (\d+) site (\w+) field (\d+) start (\d+)", x).groups()
              for x in lines if x.startswith("COM_PAL_LOAD "))]
    caps = [(int(m[0]), int(m[1]), int(m[2])) for m in
            (re.match(r"COM_CAPTURE (\d+) field (\d+) bpr (\d+)", x).groups()
             for x in lines if x.startswith("COM_CAPTURE "))]
    palettes = {}
    pictures = []
    for k, site, field, start in loads:
        pal = tuple(copper((OUT / f"load-{k}-dac.bin").read_bytes()))
        palettes.setdefault(pal, (k, site, field))
        if field >= FROM:
            pictures.append((k, site, field, picture((OUT / f"load-{k}-planes.bin").read_bytes(), start), pal))
    print(f"{len(loads)} palette loads ({len(pictures)} from field {FROM}: "
          + ", ".join(f"{s:05X}h at {f}" for _, s, f, _, _ in pictures) + f"), {len(caps)} frames shown")
    problems, matched = [], set()
    held = next((tuple(map(int, re.match(r"COM_PAL_HELD (\d+) dac (\d+)", x).groups()))
                 for x in lines if x.startswith("COM_PAL_HELD ")), None)
    if held is None:
        problems.append("no count of the fields that left a page unshown")
    elif held[0] != held[1]:
        problems.append(f"{held[0] - held[1]} fields left a changed page unshown with the DAC settled "
                        f"({held[0]} unshown, {held[1]} waiting for the DAC)")
    else:
        print(f"every page change shown at its first field ({held[1]} fields waited for the DAC)")
    for k, field, bpr in caps:
        pal = tuple(S.colours((OUT / f"{k}-colours.bin").read_bytes()))
        pixels = S.shown((OUT / f"{k}-planes.bin").read_bytes(), bpr)
        if pal not in palettes:
            problems.append(f"frame {k} (field {field}): a palette the game never loaded whole")
        for j, site, lf, want, want_pal in pictures:
            if pixels == want:
                if pal == want_pal:
                    matched.add(site)
                else:
                    was = palettes.get(pal)
                    problems.append(f"frame {k} (field {field}): load {j}'s picture ({site:05X}h at field "
                                    f"{lf}) with another palette ("
                                    + (f"load {was[0]}'s, {was[1]:05X}h" if was else "never loaded") + ")")
    if not any(s == PILOTS and f > KEY_AT for _, s, f, _, _ in pictures):
        problems.append(f"no pilot selector's palette load ({PILOTS:05X}h) after the key")
    elif PILOTS not in matched:
        problems.append("no frame showed the pilot selector's picture with its palette")
    for p in problems[:12]:
        print(f"  {p}")
    if problems:
        print(f"PALETTE386 FAIL: {len(problems)} problems: {problems[0]}")
        return 1
    print(f"the pilot selector's picture shown with its palette; every frame's palette loaded whole")
    print("PALETTE386 PASS")
    return 0


def sabotage(timeout: int) -> int:
    missed = []
    for name, what, word in PLANTS:
        d = REPO / "build/amiga-plant" / name.lower()
        d.mkdir(parents=True, exist_ok=True)
        if not (d / "Makefile").exists():
            (d / "Makefile").symlink_to(REPO / "amiga/Makefile")
        b = subprocess.run(["bash", "-c", '. amiga/env.sh >/dev/null && make -s -C "$1" REPO=../../.. '
                            '"EXTRA_CCFLAGS=$2"', "make", str(d), f"-DPLANT_{name}"],
                           cwd=REPO, capture_output=True, text=True)
        if b.returncode:
            print(b.stdout[-2000:] + b.stderr[-2000:])
            print(f"plant {name}: the build failed")
            missed.append(name)
            continue
        r = subprocess.run([sys.executable, __file__, "--image", str(d / "out/Comanche"),
                            "--timeout", str(timeout)], capture_output=True, text=True)
        last = [x for x in r.stdout.splitlines() if x.startswith("PALETTE386 ")]
        verdict = last[-1] if last else "(no verdict)"
        caught = verdict.startswith("PALETTE386 FAIL") and word in verdict
        print(f"plant {name} ({what}): {'caught' if caught else 'MISSED'}: {verdict[:200]}", flush=True)
        if not caught:
            missed.append(name)
    print(f"palette386 sabotage: {len(PLANTS) - len(missed)} of {len(PLANTS)} caught")
    if missed:
        print("SABOTAGE FAIL palette386: missed " + ", ".join(missed))
        return 1
    print("SABOTAGE PASS palette386")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", type=Path, help="the image without .elf/.exe (default: the test image, built)")
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--sabotage", action="store_true")
    ap.add_argument("--out", type=Path, default=OUT, help="the captures' directory (replaced)")
    ap.add_argument("--again", action="store_true", help="judge the captures in --out again, no run")
    args = ap.parse_args()
    F.check_emulator()
    if args.sabotage:
        return sabotage(args.timeout)
    if args.again:
        out = args.out.resolve()
        return analyse((out / "gdb.log").read_text().splitlines(), out)
    image = args.image
    if image is None:
        image = S.IMAGE
        r = subprocess.run(["bash", "-c", ". amiga/env.sh >/dev/null && make -s gen386 && make -s -C amiga"],
                           cwd=REPO, capture_output=True, text=True)
        if r.returncode:
            print(r.stdout[-2000:] + r.stderr[-2000:])
            print("PALETTE386 FAIL: the build failed")
            return 1
    return check(image, args.timeout, args.out.resolve())


if __name__ == "__main__":
    sys.exit(main())
