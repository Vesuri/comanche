#!/usr/bin/env python3
"""The music gate (make t-fm, t-sab-fm): AmigaXDev's shared FM checker (fm-check, the shared
re-hoster against Nuked OPL, a voice against the channels it plays) on the four sound
references, with Comanche's bars: pitch within 10 cents on 99% of checks everywhere, level
within 3 dB on 95% of fields except two known exceptions (owner, 2026-12-11), each with a floor
just under its measured level so a further loss fails:
- m02-logo, 89.0% (89.5% MEASURED at AmigaXDev b7e3412): the game keys channel 6 on at block 7
  and retunes it to block 2 3 ms later, within a field (B6h 3Fh); the chip plays the note about
  5 dB louder for a while, which a renderer of each field's end state cannot reproduce;
- m04-attract-external, 91.0% (91.4%): channels 3 and 4 are a unison pair on one feedback-7
  patch, whose chaotic feedback the chip plays 1.6-4 dB apart; one loop's state sits about 3 dB
  under the chip's mean (AmigaXDev's measurement, 2026-12-11).

  fm_gate.py [--sabotage pitch|level]

--sabotage passes the checker's planted fault on m11-flight, which must then fail the bar.
Written for this project.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = Path.home() / ".local/share/amiga/dos-runtime/tools/fm-check"
NUKED = Path.home() / ".local/src/comanche-dosbox-x/src/hardware"
LEVEL = {"m02-logo": 89.0, "m04-attract-external": 91.0, "m06-attract-second": 95.0, "m11-flight": 95.0}
PITCH = 99.0
SUMMARY = re.compile(r"level (\d+)/(\d+) \(([\d.]+)%\); pitch (\d+)/(\d+) \(([\d.]+)%")


def run(run_name: str, sabotage: str | None) -> tuple[float, float, str]:
    out = ROOT / "tmp/sound" / f"{run_name}-paula.wav"
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["bash", str(CHECK), "-c", str(ROOT / "src/platform/amiga"), "-a", str(ROOT / "src/audio"),
           "-k", str(NUKED), str(ROOT / f"ref/dosbox/runs/sound-{run_name}/trace/opl.csv"), str(out)]
    if sabotage:
        cmd += ["--sabotage", sabotage]
    r = subprocess.run(cmd, capture_output=True, text=True)
    m = SUMMARY.search(r.stdout + r.stderr)
    if not m:
        raise SystemExit(f"{run_name}: no summary from fm-check\n{(r.stdout + r.stderr)[-2000:]}")
    level, pitch = float(m.group(3)), float(m.group(6)) if int(m.group(5)) else 0.0
    return level, pitch, m.group(0)


def main() -> int:
    sabotage = sys.argv[2] if len(sys.argv) == 3 and sys.argv[1] == "--sabotage" else None
    runs = ["m11-flight"] if sabotage else list(LEVEL)
    failed = []
    for name in runs:
        level, pitch, summary = run(name, sabotage)
        ok = level >= LEVEL[name] and pitch >= PITCH
        print(f"{name}: {summary} (bars: level {LEVEL[name]}%, pitch {PITCH}%) {'ok' if ok else 'FAIL'}")
        if not ok:
            failed.append(name)
    if sabotage:
        if failed:
            print(f"SABOTAGE PASS fm: the {sabotage} fault fails the bar")
            return 0
        print(f"SABOTAGE FAIL fm: the {sabotage} fault passed")
        return 1
    if failed:
        print("FM FAIL: " + ", ".join(failed))
        return 1
    print("FM PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
