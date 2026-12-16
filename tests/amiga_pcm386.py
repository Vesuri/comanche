#!/usr/bin/env python3
"""The sound banks' Chip copies (make t-amiga-pcm386; src/platform/amiga/pcm386.c, open
work 16s): the A1200 image built with PCM386_CHECK (build/amiga-plant/pcm-check), on the
step 16 profile's machine (tools/perf_flight.py run_fixture), with no input runs the logo,
the title and the attract demo's start. At each play the check build compares the
sample's Chip bytes with its guest bytes, each byte's top bit flipped, and stops loudly on
a difference. A gdb fixture logs each file open and each bank copied; at the open of
CONSOL5S (the demo's view switch, after its banks are loaded) the check build flips the
first byte of every sample of every bank copied in guest RAM, as a load into the bank
would change it (the game's own loads decode a bank's file into it after the open,
MEASURED; the debugger's writes do not reach the model), and the run ends FIELDS fields
later. The run passes when:
- no runtime stop (the check's included) and no hand-back;
- a bank whose copy the tables no longer point to was dropped to make room (the title's
  SND1 when the demo loads its own, MEASURED) and the pool was never dropped whole;
- no bank was copied twice with no file opened between (a copy dropped with the pool);
- after the flip a flipped bank was copied again at its play, and plays were checked
  after it.
--sabotage builds the check image with each plant (build/amiga-plant/<name>, as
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
OUT = REPO / "tmp/amiga-pcm386"
CAP, FIELDS = 4000, 150         # the run's last field without the flip; fields after it
CHECK = "-DPCM386_CHECK"
PLANTS = [("PCM_CONVERT", "a byte of every long left unconverted (pcm386.c convert)", "Chip bytes"),
          ("PCM_BANK_POWER", "a sample's cached mean square changed (pcm386.c copy)", "power not its guest bytes"),
          ("PCM_BANK_END", "a sample's cached cutoff changed (pcm386.c copy)", "cutoff not its guest bytes"),
          ("PCM_OPEN", "a file open leaves the copies (pcm386.c pcm386_opened)", "Chip bytes"),
          ("PCM_GAP", "a bank placed over the copies there (pcm386.c gap)", "Chip bytes"),
          ("PCM_EVICT", "every copy taken as one the tables point to (pcm386.c evict)", "no stale copy dropped")]


def fixture() -> str:
    return f"""set pagination off
set confirm off
set $end = {CAP}
set $flipped = 0
break *rt_stop
commands
  silent
  printf "COM_PCM_STOP\\n"
  x/s *(char **)($sp+4)
  quit 1
end
break Comanche::handBack
commands
  silent
  printf "COM_PCM_EARLY_EXIT %s\\n", amiga386_log
  quit 1
end
break plat_open
commands
  silent
  set $n = *(char **)($sp+4)
  printf "COM_PCM_OPEN %u checked %u %s\\n", amiga_frames, pcm386_checked, $n
  if !$flipped && *(unsigned *)$n == 0x434f4e53 && *(unsigned *)($n+4) == 0x4f4c3553
    set $flipped = 1
    printf "COM_PCM_FLIP %u\\n", amiga_frames
    set $end = amiga_frames + {FIELDS}
  end
  continue
end
break *copy
commands
  silent
  set $b = *(struct bank **)($sp+4)
  printf "COM_PCM_COPY %u table %u count %u bytes %u checked %u\\n", amiga_frames, $b->table, $b->count, $b->size, pcm386_checked
  continue
end
break Comanche::verticalBlank if amiga_frames >= $end
commands
  silent
  printf "COM_PCM_END %u flipped %u copies %u copied %u evicted %u drops %u checked %u\\n", amiga_frames, pcm386_flipped, pcm386_copies, pcm386_copied, pcm386_evicted, pcm386_drops, pcm386_checked
  printf "COM_PERF_OK\\n"
  quit 0
end
continue
"""


def check(image: Path, timeout: int, out: Path = OUT) -> int:
    if out.exists():
        subprocess.run(["rm", "-rf", str(out)], check=True)
    out.mkdir(parents=True)
    a = SimpleNamespace(exe=image.with_suffix(".exe"), elf=image.with_suffix(".elf"), timeout=timeout)
    try:
        lines = F.run_fixture(a, out, out / "run", fixture())
    except SystemExit as e:
        log = (out / "gdb.log").read_text().splitlines() if (out / "gdb.log").exists() else []
        k = next((i for i, x in enumerate(log) if x.startswith(("COM_PCM_STOP", "COM_PCM_EARLY_EXIT"))), None)
        tag = " ".join(log[k:k + 2]) if k is not None else str(e)
        print(f"PCM386 FAIL: {tag}; {out / 'gdb.log'}")
        return 1
    return analyse(lines)


def analyse(lines: list[str]) -> int:
    end = next((x.split() for x in lines if x.startswith("COM_PCM_END ")), None)
    if not end:
        print("PCM386 FAIL: no end")
        return 1
    v = {end[i]: int(end[i + 1]) for i in range(2, len(end) - 1, 2)}
    field = int(end[1])
    events = []
    for x in lines:
        if x.startswith("COM_PCM_OPEN "):
            events.append(("open", int(x.split()[1]), x.split()[-1], int(x.split()[3])))
        elif x.startswith("COM_PCM_COPY "):
            f = x.split()
            events.append(("copy", int(f[1]), int(f[3]), int(f[9]), int(f[7])))
        elif x.startswith("COM_PCM_FLIP "):
            events.append(("flip", int(x.split()[1])))
    problems = []
    copies = [e for e in events if e[0] == "copy"]
    print(f"run: {field} fields, {len(copies)} banks copied ({v['copied']} bytes), {v['evicted']} stale "
          f"copies dropped, the pool dropped whole {v['drops']} times, {v['checked']} plays checked")
    for e in copies:
        print(f"  copy at field {e[1]}: bank {e[2]:05X}h, {e[4]} bytes")
    if not v["flipped"]:
        problems.append("no sample flipped at a CONSOL5S open")
    if not v["evicted"]:
        problems.append("no stale copy dropped to make room")
    if v["drops"]:
        problems.append(f"the pool dropped whole {v['drops']} times")
    last = {}           # a bank's table: opens counted at its last copy
    opens = 0
    flipped, after = set(), None
    for e in events:
        if e[0] == "open":
            opens += 1
        elif e[0] == "flip":
            flipped = set(last)         # the check build flips every bank copied
        elif e[0] == "copy":
            if last.get(e[2]) == opens:
                problems.append(f"bank {e[2]:05X}h copied again at field {e[1]} with no file opened")
            last[e[2]] = opens
            if after is None and e[2] in flipped:
                after = e
    if flipped and after is None:
        problems.append("no flipped bank copied again after the flip")
    elif after is not None and v["checked"] <= after[3]:
        problems.append("no play checked after the flipped bank's copy")
    for p in problems[:12]:
        print(f"  {p}")
    if problems:
        print(f"PCM386 FAIL: {len(problems)} problems: {problems[0]}")
        return 1
    print(f"every play's Chip bytes its guest bytes; the flipped bank copied again at field {after[1]}")
    print("PCM386 PASS")
    return 0


def build(name: str, flags: str) -> Path | None:
    d = REPO / "build/amiga-plant" / name
    d.mkdir(parents=True, exist_ok=True)
    if not (d / "Makefile").exists():
        (d / "Makefile").symlink_to(REPO / "amiga/Makefile")
    b = subprocess.run(["bash", "-c", '. amiga/env.sh >/dev/null && make -s gen386 && make -s -C "$1" '
                        'REPO=../../.. "EXTRA_CCFLAGS=$2"', "make", str(d), flags],
                       cwd=REPO, capture_output=True, text=True)
    if b.returncode:
        print(b.stdout[-2000:] + b.stderr[-2000:])
        return None
    return d / "out/Comanche"


def sabotage(timeout: int) -> int:
    missed = []
    for name, what, word in PLANTS:
        image = build(name.lower(), f"{CHECK} -DPLANT_{name}")
        if image is None:
            print(f"plant {name}: the build failed")
            missed.append(name)
            continue
        r = subprocess.run([sys.executable, __file__, "--image", str(image), "--timeout", str(timeout),
                            "--out", str(OUT.with_name(OUT.name + "-" + name.lower()))],
                           capture_output=True, text=True)
        last = [x for x in r.stdout.splitlines() if x.startswith("PCM386 ")]
        verdict = last[-1] if last else "(no verdict)"
        caught = verdict.startswith("PCM386 FAIL") and word in verdict
        print(f"plant {name} ({what}): {'caught' if caught else 'MISSED'}: {verdict[:200]}", flush=True)
        if not caught:
            missed.append(name)
    print(f"pcm386 sabotage: {len(PLANTS) - len(missed)} of {len(PLANTS)} caught")
    if missed:
        print("SABOTAGE FAIL pcm386: missed " + ", ".join(missed))
        return 1
    print("SABOTAGE PASS pcm386")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", type=Path, help="the image without .elf/.exe (default: the check image, built)")
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--sabotage", action="store_true")
    ap.add_argument("--out", type=Path, default=OUT, help="the run's directory (replaced)")
    args = ap.parse_args()
    F.check_emulator()
    if args.sabotage:
        return sabotage(args.timeout)
    image = args.image or build("pcm-check", CHECK)
    if image is None:
        print("PCM386 FAIL: the build failed")
        return 1
    return check(image, args.timeout, args.out.resolve())


if __name__ == "__main__":
    sys.exit(main())
