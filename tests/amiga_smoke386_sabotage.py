#!/usr/bin/env python3
"""The A1200 image's smoke plants: each builds the image (amiga/Makefile, in
build/amiga-plant/<name>, EXTRA_CCFLAGS=-DPLANT_<name>) with one defect and runs
tests/amiga_smoke386.py on it, which must fail carrying the expected words; a pass, a
build failure or another failure is a miss.

Written for this project after the empty image's smoke plant (an early hand-back).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LIMIT = "1800"              # seconds for one model run

# name, what it breaks, words the verdict must carry
PLANTS = [
    ("STRIDE", "the CRTC's line stride ignored (platform386.c amiga386_field)", "pixels"),
    ("ROWS_200", "200 of the 240 rows shown (platform386.c amiga386_field)", "pixels"),
    ("SHADOW_FIRST", "a row whose first 16 pixels are unchanged taken as unchanged (platform386.c amiga386_field)",
     "pixels"),
    ("TRANSPOSE", "the planes' transpose to chunky swaps pixels 8-11 and 12-15 of every 16 (platform386.c amiga386_field)",
     "pixels"),
    ("WINDOW_200", "a 200-line display window (Comanche.cpp's constructor)", "the screen:"),
    ("PALETTE", "the DAC cut to 5 bits in the copper's colours (Comanche.cpp buildPalette)",
     "colours differ"),
    ("EXIT", "the guest returns at once (platform386.c rt_run_guest)", "EARLY_EXIT"),
    ("OPL_KEYON", "the OPL's key-on edges never counted (devices386.c opl_data)", "the sound:"),
    ("FM_FIELD", "the field task never runs the FM re-hoster (Audio.cpp service)", "the sound:"),
    ("KEYON_AT_FIELD", "no tick kept: a key-on's restart at the field, not its tick (Audio.cpp amiga_audio_tick)",
     "the notes:"),
    ("STEP_IRQ", "no copper interrupt at the field's quarters: restarts wait for a tick (Comanche.cpp's constructor)",
     "the notes:"),
    ("PCM_BLOCK", "the digital channels never read at a DSP block (pcm386.c plat_sb_block)", "the sound:"),
    ("SCAN", "the Amiga's keys never reach the keyboard controller (platform386.c amiga386_scan)",
     "the key:"),
    ("IO_SOUND", "the I/O windows' vertical blank server runs no sound (Comanche.cpp ioKeyboardServer)",
     "the sound in I/O windows"),
    ("SPRITE_DMA", "the I/O window leaves the OS's sprite DMA on (Comanche.cpp endIO)", "sprite DMA on"),
    ("SPRITE_PTR", "the copper lists load no sprite pointers (Comanche.cpp's constructor)",
     "off the blank sprite"),
    ("JOYSTICK", "the Amiga's joystick never reaches the gameport (platform386.c amiga386_joystick)",
     "the joystick:"),
    ("GAMEPORT_BUTTONS", "the gameport never reports joystick A's buttons (gameport386.c gameport_read)",
     "the joystick:"),
]


def main() -> int:
    # Names on the command line run only those plants (a change's own); none runs them all.
    only = set(sys.argv[1:])
    unknown = only - {name for name, _, _ in PLANTS}
    if unknown:
        print("unknown plants: " + ", ".join(sorted(unknown)))
        return 2
    plants = [p for p in PLANTS if not only or p[0] in only]
    missed = []
    for name, what, word in plants:
        d = REPO / "build/amiga-plant" / name.lower()
        d.mkdir(parents=True, exist_ok=True)
        link = d / "Makefile"
        if not link.exists():
            link.symlink_to(REPO / "amiga/Makefile")
        b = subprocess.run(["bash", "-c", '. amiga/env.sh >/dev/null && make -s -C "$1" REPO=../../.. '
                            '"EXTRA_CCFLAGS=$2"', "make", str(d), f"-DPLANT_{name}"],
                           cwd=REPO, capture_output=True, text=True)
        if b.returncode:
            print(b.stdout[-2000:] + b.stderr[-2000:])
            print(f"plant {name}: the build failed")
            missed.append(name)
            continue
        r = subprocess.run([sys.executable, str(REPO / "tests/amiga_smoke386.py"), "--image",
                            str(d / "out/Comanche"), "--limit", LIMIT], capture_output=True, text=True)
        last = [x for x in r.stdout.splitlines() if x.startswith("SMOKE386 ")]
        verdict = last[-1] if last else "(no verdict)"
        caught = verdict.startswith("SMOKE386 FAIL") and word in verdict
        print(f"plant {name} ({what}): {'caught' if caught else 'MISSED'}: {verdict[:200]}", flush=True)
        if not caught:
            missed.append(name)
    print(f"smoke386 sabotage: {len(plants) - len(missed)} of {len(plants)} caught")
    if missed:
        print("SABOTAGE FAIL smoke386: missed " + ", ".join(missed))
        return 1
    print("SABOTAGE PASS smoke386")
    return 0


if __name__ == "__main__":
    sys.exit(main())
