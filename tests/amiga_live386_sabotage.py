#!/usr/bin/env python3
"""Step 12's 68030 live run's plants: each builds the live image (amiga/Makefile live386,
under its own O386L and OUT386L) with one defect (`-DPLANT_<name>`, PLANT386) and runs
tests/amiga_live386.py on m02-logo, which must catch it. A plant counts as caught only
when the run reports AMIGA-LIVE386 FAIL carrying the expected words; a pass, a build
failure or another failure is a miss. The limit is a few times the clean run's (m02-logo
155 s), so a plant that hangs the game is caught by not reaching its snapshot.

The plants of tests/host386_live_sabotage.py, and the one the host's deterministic clock
cannot exercise: IRQ0 periods held while one is in service, collapsed into one. At the
model's speed the ignored EOI and the missing retrace hang the game (the first IRQ 7
stays in service, so no later block ends and the game waits for its sound; the retrace
wait never ends): both are caught by not reaching the snapshot, MEASURED.

Written for this project after tests/host386_live_sabotage.py.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LIMIT = "600"               # seconds for one model run (the clean m02-logo run: 155 s)
MILESTONE = "m02-logo"

# name, what it breaks, words the verdict must carry
PLANTS = [
    ("EOI", "the PIC's non-specific EOI ignored (machine386.c pic_command)", "no result"),
    ("PIT0_RATE", "the game's PIT channel 0 divisor never given to the platform (ports386.c)",
     "PIT channel 0:"),
    ("SB_END", "a Sound Blaster block's end never requests IRQ 7 (machine386.c pic_due)", "IRQ 7"),
    ("RETRACE", "3DAh's vertical retrace bit never set (vga386.c vga_status_at)", "no result"),
    ("TICK_LOST", "IRQ0 periods held while one is in service collapsed (machine386.c rt_irq_tick)",
     "IRQ0:"),
]


def main() -> int:
    missed = []
    for name, what, word in PLANTS:
        obj, out = f"obj/386live-plant-{name.lower()}", f"out/plant/Comanche386-live-{name.lower()}"
        b = subprocess.run(["bash", "-c", '. ./env.sh >/dev/null && make -s live386 "$@"', "make",
                            f"O386L={obj}", f"OUT386L={out}", f"PLANT386=-DPLANT_{name}"],
                           cwd=REPO / "amiga", capture_output=True, text=True)
        if b.returncode:
            print(b.stdout[-2000:] + b.stderr[-2000:])
            print(f"plant {name}: the build failed")
            missed.append(name)
            continue
        r = subprocess.run([sys.executable, str(REPO / "tests/amiga_live386.py"), MILESTONE,
                            "--image", str(REPO / "amiga" / out), "--limit", LIMIT],
                           capture_output=True, text=True)
        last = [x for x in r.stdout.splitlines() if x.startswith("AMIGA-LIVE386 ")]
        verdict = last[-1] if last else "(no verdict)"
        caught = verdict.startswith("AMIGA-LIVE386 FAIL") and word in verdict
        print(f"plant {name} ({what}) on {MILESTONE}: {'caught' if caught else 'MISSED'}: "
              f"{verdict[:160]}", flush=True)
        if not caught:
            missed.append(name)
    print(f"amiga-live386 sabotage: {len(PLANTS) - len(missed)} of {len(PLANTS)} caught")
    if missed:
        print("SABOTAGE FAIL amiga-live386: missed " + ", ".join(missed))
        return 1
    print("SABOTAGE PASS amiga-live386")
    return 0


if __name__ == "__main__":
    sys.exit(main())
