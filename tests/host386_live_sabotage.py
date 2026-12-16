#!/usr/bin/env python3
"""Step 12's live host run's plants: each builds the live host image (RT_LIVE) with one
defect (`-DPLANT_<name>`, the Makefile's H386 and PLANT386) and runs
tests/host386_live.py on its milestone, which must catch it. A plant counts as caught only
when the run reports LIVE386 FAIL carrying the expected words; a pass, a build failure,
a harness error or another failure is a miss. The limit is a few times the clean run's
(m02-logo 9 s), so a plant that hangs the game is caught by not reaching its snapshot.
The ignored EOI needs m03-title: on m02-logo the first IRQ 7 that would stay in service
comes at service 130, too late to hold back another. The keyboard's plants run the
milestones with keys (m07-pilots, m08-main-menu) and a key in real mode
(m02-logo --boot-key); a key IRQ1 never takes fails at its release, not at the limit. Not planted, since this workload
never exercises them on the host: the PIC's mask (no request is ever masked), IF at a
poll point with an interrupt due (never clear there, as in the sync runs, where it is a
stop) and held IRQ0 periods (the IRQ0 handler's EOI comes first, so none is held at the
deterministic clock); the Amiga's real time exercises the last.

Written for this project after tests/host386_sabotage.py.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LIMIT = "300"               # host seconds for one run (the clean m02-logo run: 9 s)

# name, what it breaks, milestone, words the verdict must carry
PLANTS = [
    ("EOI", "the PIC's non-specific EOI ignored (machine386.c pic_command)", "m03-title", "IRQ 7:"),
    ("PIT0_RATE", "the game's PIT channel 0 divisor never given to the platform (ports386.c)",
     "m02-logo", "PIT channel 0:"),
    ("SB_END", "a Sound Blaster block's end never requests IRQ 7 (machine386.c pic_due)", "m02-logo",
     "IRQ 7"),
    ("RETRACE", "3DAh's vertical retrace bit never set (vga386.c vga_status_at)", "m02-logo",
     "did not reach"),
    ("NO_REARM", "set_flags_word with IF set does not re-arm G_IRQ (machine386.c)", "m02-logo",
     "set_flags_word(0202) from IF 0"),
    ("REARM_SET", "set_flags_word re-arms G_IRQ with IF already set (machine386.c)", "m02-logo",
     "set_flags_word(0202) from IF 1"),
    ("SB_PLATFORM", "the DSP's blocks never reach the platform (devices386.c dsp_play)", "m02-logo",
     "the Sound Blaster blocks"),
    ("KBD_IRQ", "a byte in port 60h never requests IRQ1 (machine386.c pic_due)", "m07-pilots",
     "IRQ1:"),
    ("KBD_E0_CODE", "an E0-prefixed key's code wrong, up as down (keyboard386.c rt_key)",
     "m08-main-menu", "the keys' screen"),
    ("BIOS_KEY", "the BIOS's INT 09h buffers no key (keyboard386.c add_key)", "m02-logo --boot-key enter",
     "the BIOS's buffer"),
    ("OPL_PUBLISH_WRITE", "partial OPL updates become visible (devices386.c opl_data)", "m02-logo",
     "OPL partial IRQ0 update"),
    ("OPL_STALE_STAMP", "OPL key-ons stamped before completion (devices386.c opl_publish)", "m02-logo",
     "OPL chord completion timestamps"),
]


def main() -> int:
    missed = []
    for name, what, ms, word in PLANTS:
        out = REPO / "build/host386-live-plant" / name.lower()
        b = subprocess.run(["make", "-s", f"H386={out}", f"PLANT386=-DRT_LIVE -DPLANT_{name}",
                            f"{out}/comanche386.elf"], cwd=REPO, capture_output=True, text=True)
        if b.returncode:
            print(b.stdout + b.stderr)
            print(f"plant {name}: the build failed")
            missed.append(name)
            continue
        r = subprocess.run([sys.executable, str(REPO / "tests/host386_live.py"), *ms.split(), "--elf",
                            str(out / "comanche386.elf"), "--limit", LIMIT], capture_output=True, text=True)
        last = [x for x in r.stdout.splitlines() if x.startswith("LIVE386 ")]
        verdict = last[-1] if last else "(no verdict)"
        caught = verdict.startswith("LIVE386 FAIL") and "harness error" not in r.stdout and word in verdict
        print(f"plant {name} ({what}) on {ms}: {'caught' if caught else 'MISSED'}: {verdict[:160]}",
              flush=True)
        if not caught:
            missed.append(name)
    print(f"live386 sabotage: {len(PLANTS) - len(missed)} of {len(PLANTS)} caught")
    if missed:
        print("SABOTAGE FAIL live386: missed " + ", ".join(missed))
        return 1
    print("SABOTAGE PASS live386")
    return 0


if __name__ == "__main__":
    sys.exit(main())
