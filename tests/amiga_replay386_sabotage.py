#!/usr/bin/env python3
"""Gate 5's plants on the 68030 model: each builds the replay image with one runtime
defect (`-DPLANT_<name>`, amiga/Makefile's O386, OUT386 and PLANT386) and runs
tests/amiga_replay386.py on m02-logo, which must catch it. A plant counts as caught only
when the run reports AMIGA386 FAIL carrying the expected kind of problem; a pass, a
build failure, a timeout or another failure is a miss. One plant per channel the gate
compares (the service log, guest RAM, VGA memory, the DAC) and the interrupt replay.

Written for this project (gate 5, docs/phases.md), after tests/host386_sabotage.py.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MS = "m02-logo"
LIMIT = "900"                 # seconds for one model run (the clean m02 run: 88 s)

# name, what it breaks, words of which the failure must carry one
PLANTS = [
    ("INT21_SAVE", "DOS's INT 21h register save below SP (dos386.c save_registers)", ("RAM",)),
    ("CLOSE_COUNT", "the close's AL, the SFT reference count (dos386.c close_inherited)",
     ("service hash", "ax ")),
    ("IRQ_LATE", "an interrupt one poll visit late (replay386.c replay_irq)", ("",)),
    ("MAP_MASK", "the sequencer's map mask ignored (vga386.c vga_wr)", ("VRAM",)),
    ("DAC", "a DAC entry cut to 5 bits (vga386.c)", ("DAC",)),
]


def main() -> int:
    missed = []
    build = subprocess.run(["bash", "-c", ". amiga/env.sh >/dev/null && make -s gen386"],
                           cwd=REPO, capture_output=True, text=True)
    if build.returncode:
        print(build.stdout + build.stderr)
        print("SABOTAGE FAIL amiga386: make gen386 failed")
        return 1
    for name, what, words in PLANTS:
        low = name.lower()
        image = f"out/plant-{low}/Comanche386"
        b = subprocess.run(["bash", "-c", ". ./env.sh >/dev/null && make -s replay386 "
                            f"O386=obj/386-plant-{low} OUT386={image} PLANT386=-DPLANT_{name}"],
                           cwd=REPO / "amiga", capture_output=True, text=True)
        if b.returncode:
            print(b.stdout[-2000:] + b.stderr[-2000:])
            print(f"plant {name}: the build failed")
            missed.append(name)
            continue
        r = subprocess.run([sys.executable, str(REPO / "tests/amiga_replay386.py"), MS,
                            "--image", str(REPO / "amiga" / image), "--limit", LIMIT],
                           capture_output=True, text=True)
        last = [x for x in r.stdout.splitlines() if x.startswith("AMIGA386 ")]
        verdict = last[-1] if last else "(no verdict)"
        caught = verdict.startswith("AMIGA386 FAIL") and "no result in" not in verdict and \
            "the build failed" not in verdict and any(w in verdict for w in words)
        print(f"plant {name} ({what}) on {MS}: {'caught' if caught else 'MISSED'}: "
              f"{verdict[:200]}", flush=True)
        if not caught:
            missed.append(name)
    print(f"amiga386 sabotage: {len(PLANTS) - len(missed)} of {len(PLANTS)} caught")
    if missed:
        print("SABOTAGE FAIL amiga386: missed " + ", ".join(missed))
        return 1
    print("SABOTAGE PASS amiga386")
    return 0


if __name__ == "__main__":
    sys.exit(main())
