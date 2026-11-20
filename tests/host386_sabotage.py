#!/usr/bin/env python3
"""Gate 5's plants: each builds the host image with one runtime defect (`-DPLANT_<name>`,
the Makefile's H386 and PLANT386) and runs tests/host386.py on the milestone that must
catch it. A plant counts as caught only when the run reports HOST386 FAIL with the
expected kind of problem; a pass, a harness error or another failure is a miss.

Written for this project (gate 5, docs/phases.md).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# name, what it breaks, milestone, a word the failure must carry
PLANTS = [
    ("INT21_SAVE", "DOS's INT 21h register save below SP (dos386.c save_registers)", "m01-boot", "RAM"),
    ("CLOSE_COUNT", "the close's AL, the SFT reference count (dos386.c close_inherited)", "m02-logo", "ax "),
    ("IRQ_LATE", "an interrupt one poll visit late (replay386.c replay_irq)", "m02-logo", ""),
    ("MAP_MASK", "the sequencer's map mask ignored (vga386.c vga_wr)", "m02-logo", "VRAM"),
    ("DAC", "a DAC entry cut to 5 bits (vga386.c)", "m02-logo", "DAC"),
    ("UNWIND", "no unwind of a dropped return address (entry386.s rt_ret_mismatch)", "m04-attract-external",
     "rt_ret_mismatch"),
]


def main() -> int:
    missed = []
    for name, what, ms, word in PLANTS:
        out = REPO / "build/host386-plant" / name.lower()
        b = subprocess.run(["make", "-s", f"H386={out}", f"PLANT386=-DPLANT_{name}",
                            f"{out}/comanche386.elf"], cwd=REPO, capture_output=True, text=True)
        if b.returncode:
            print(b.stdout + b.stderr)
            print(f"plant {name}: the build failed")
            missed.append(name)
            continue
        r = subprocess.run([sys.executable, str(REPO / "tests/host386.py"), ms, "--elf",
                            str(out / "comanche386.elf")], capture_output=True, text=True)
        last = [x for x in r.stdout.splitlines() if x.startswith("HOST386 ")]
        verdict = last[-1] if last else "(no verdict)"
        caught = verdict.startswith("HOST386 FAIL") and "harness error" not in verdict and \
            word in r.stdout
        print(f"plant {name} ({what}) on {ms}: {'caught' if caught else 'MISSED'}: {verdict[:160]}",
              flush=True)
        if not caught:
            missed.append(name)
    print(f"host386 sabotage: {len(PLANTS) - len(missed)} of {len(PLANTS)} caught")
    if missed:
        print("SABOTAGE FAIL host386: missed " + ", ".join(missed))
        return 1
    print("SABOTAGE PASS host386")
    return 0


if __name__ == "__main__":
    sys.exit(main())
