#!/usr/bin/env python3
"""A runtime stop's hand-back on the 68030 model (make t-amiga-stop386): the A1200 image
(tests/amiga_smoke386.py's build) runs the game from the Shell, and at field STOP_AT a
runtime stop is raised from the guest's own context (the Shell argument STOPAT, not in a
release image: the field task arms it, the next 3DAh read raises it, platform386.c and
clock386.c, as the dispatcher's stops are raised). The stop's log, plat_exit's unwind and
Comanche::handBack then run as a real stop's do. A gdb fixture lets them finish and reads
the state at Comanche's destructor, after the hand-back. The run passes when:
- the stop is the test's (amiga386_log), raised after the game ran at least STOP_AT fields;
- every check of Comanche::restoreStatus holds (amiga_restore_status): the takeover's
  vectors released, the OS's view loaded again (GfxBase->ActiView), Exec's VERTB and
  SOFTINT vectors back, the DMA channels (the display's added if the OS loaded a view
  since) and the interrupts enabled as before, the LED
  filter as before;
- the OS's screen is shown: Intuition has a screen open by then (the boot shell's console
  window, which the stop's log opened in an I/O window: started by run.sh's
  startup-sequence, the OS had no view at the takeover, MEASURED), and the view loaded is
  Intuition's own (GfxBase->ActiView == &IntuitionBase->ViewLord);
- the display's DMA is on for that screen: DMACONR has bitplanes and sprites (with no
  view at the takeover, graphics had both off: 02D0h, MEASURED);
- the program returns to the Shell (start.c's amiga_start_return after the destructor)
  with 20, a failure (src/main.cpp: WHDLoad's slave then says the game stopped).
A second run leaves COMANCHE.EXE out of the game directory (debug.sh's COM_DROP) and passes
when the loader's stop is logged ("COMANCHE.EXE not found"), before any takeover, and the
program returns to the Shell with 20 (the loader runs inside amiga_guest_call, so its
plat_exit has a stack to unwind to).
--sabotage builds the image with each plant and must see it fail: PLANT_HANDBACK_VIEW (the
hand-back loads the takeover's view, none, over the screen Intuition opened since) and
PLANT_HANDBACK_DMA (the DMA channels as found): either left the grey screen a stop and
the exit left; PLANT_STOP_RESULT (a stop taken for the game's own exit, returning 0);
PLANT_LOAD_OUTSIDE (the loader called outside amiga_guest_call, as before: the missing
file's stop unwinds to no saved stack and the program never returns).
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
import amiga_smoke386 as S  # noqa: E402

REPO, AMIGA, IMAGE = S.REPO, S.AMIGA, S.IMAGE
OUT = REPO / "tmp/amiga-stop386"
STOP_AT = 120               # fields: past the logo (shown at about field 45)
# Comanche::restoreStatus's bits: 1 vectors released, 2 the view, 4 Exec's vectors, 8 DMA,
# 16 interrupts, 64 the LED filter (32 is the filter's prior state, not a check)
RESTORED = {1: "the takeover's vectors released", 2: "the OS's view loaded (GfxBase->ActiView)",
            4: "Exec's VERTB and SOFTINT vectors back", 8: "the DMA channels as before",
            16: "the interrupts as before", 64: "the LED filter as before"}
DISPLAY_DMA = 0x0320        # DMACONR: DMAEN, BPLEN, SPREN (the screen and its pointer)
# The plants: the hand-back loads the takeover's view (none), or restores the DMA channels
# as found (bitplanes and sprites off, with no view at the takeover).
PLANTS = {"HANDBACK_VIEW": ("the hand-back loads the takeover's view", "the OS's view"),
          "HANDBACK_DMA": ("the hand-back restores the DMA as found", "the display's DMA"),
          "STOP_RESULT": ("a stop returns as the game's own exit", "returned 0")}
# The missing-file run's plant, and its bound: it stops within the boot's first seconds.
MISSING_PLANTS = {"LOAD_OUTSIDE": ("the loader outside amiga_guest_call", "did not return")}
MISSING_LIMIT = 300.0


def fixture(out: Path) -> Path:
    text = """set width 0
define findlib
  set $node = *(unsigned int *)(*(unsigned int *)4 + 0x17a)
  set $lib = 0
  while $node != 0 && *(unsigned int *)$node != 0 && $lib == 0
    set $name = *(unsigned int *)($node + 10)
    if *(unsigned int *)$name == $arg0 && *(unsigned int *)($name + 4) == $arg1
      set $lib = $node
    end
    set $node = *(unsigned int *)$node
  end
end
break rt_stop
commands
  silent
  printf "COM_STOP_RAISED amiga_frames=%u\\n", amiga_frames
  x/s *(char **)($sp+4)
  continue
end
break Comanche::~Comanche
commands
  silent
  printf "COM_STOP_HANDED_BACK status=%u frames=%u log=%s\\n", amiga_restore_status, amiga_frames, amiga386_log
  findlib 0x67726170 0x68696373
  set $gfx = $lib
  findlib 0x696e7475 0x6974696f
  printf "COM_STOP_VIEW actiview=%u viewlord=%u firstscreen=%u dmaconr=%u\\n", *(unsigned int *)($gfx + 0x22), $lib + 0x22, *(unsigned int *)($lib + 0x3c), *(unsigned short *)0xdff002
  continue
end
break amiga_start_return
commands
  silent
  printf "COM_STOP_EXIT result=%d\\n", result
  quit 0
end
continue
"""
    p = out / "stop.gdb"
    p.write_text(text)
    return p


def run(image: Path, limit: float) -> tuple[int, str]:
    elf, exe = image.with_suffix(".elf"), image.with_suffix(".exe")
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    gdb = fixture(OUT)
    env = dict(os.environ)
    env.update(AMIGA_CPU="68030", COM_ELF=str(elf), COM_ARGS=f"STOPAT={STOP_AT}")
    for k in ("AMIGA_SETUP", "FAST_KB", "FAST_MEMORY", "EXTRA_ARGS"):
        env.pop(k, None)
    t0 = time.monotonic()
    p = subprocess.Popen(["bash", str(AMIGA / "debug.sh"), "", str(gdb), str(exe)], cwd=AMIGA,
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, env=env)
    try:
        log, _ = p.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        # stop this project's recorded emulator (FSUAE_COMMON); gdb then loses its target
        subprocess.run(["bash", "-c", '. ./env.sh >/dev/null && . "$FSUAE_COMMON" && '
                        'fsuae_stop_previous'], cwd=AMIGA)
        log, _ = p.communicate()
        (OUT / "run.log").write_text(log)
        return 1, f"no result in {time.monotonic() - t0:.0f} s; {OUT / 'run.log'}"
    (OUT / "run.log").write_text(log)
    raised = re.search(r"^COM_STOP_RAISED amiga_frames=(\d+)", log, re.M)
    back = re.search(r"^COM_STOP_HANDED_BACK status=(\d+) frames=(\d+) log=(.*)$", log, re.M)
    if not raised:
        return 1, f"no runtime stop raised; {OUT / 'run.log'}"
    if not back:
        return 1, f"the stop never handed back (no destructor after it); {OUT / 'run.log'}"
    frames, status, line = int(raised.group(1)), int(back.group(1)), back.group(3)
    if "the test's stop (STOPAT)" not in line:
        return 1, f"the stop logged is not the test's: {line!r}"
    if frames < STOP_AT:
        return 1, f"the stop came at field {frames}, before STOPAT={STOP_AT}"
    bad = [what for bit, what in RESTORED.items() if not status & bit]
    if bad:
        return 1, f"the hand-back after the stop: not restored: {'; '.join(bad)} (status {status:#x})"
    # GfxBase->ActiView (+22h); IntuitionBase's ViewLord (+22h) and FirstScreen (+3Ch)
    view = re.search(r"^COM_STOP_VIEW actiview=(\d+) viewlord=(\d+) firstscreen=(\d+) dmaconr=(\d+)",
                     log, re.M)
    if not view:
        return 1, f"no view read after the hand-back; {OUT / 'run.log'}"
    acti, lord, first, dma = (int(g) for g in view.groups())
    if not first:
        return 1, "no Intuition screen after the stop's log: the view check has nothing to see"
    if acti != lord:
        return 1, (f"the hand-back after the stop: not restored: the OS's view: GfxBase->ActiView "
                   f"{acti:#x}, Intuition's {lord:#x} (its screen {first:#x} not shown)")
    if dma & DISPLAY_DMA != DISPLAY_DMA:
        return 1, (f"the hand-back after the stop: not restored: the display's DMA: DMACONR "
                   f"{dma:#06x}, bitplanes and sprites must be on for Intuition's screen")
    result = re.search(r"^COM_STOP_EXIT result=(-?\d+)", log, re.M)
    if not result:
        return 1, f"the program did not return to the Shell after the hand-back; {OUT / 'run.log'}"
    if int(result.group(1)) != 20:
        return 1, f"the program returned {result.group(1)} after the stop, not 20 (a failure)"
    print(f"68030 model run: {time.monotonic() - t0:.0f} s; the stop at field {frames}: {line}")
    print(f"the hand-back after it: status {status:#x}, every check restored, Intuition's view "
          f"shown ({acti:#x}); back to the Shell with 20")
    return 0, ""


def run_missing(image: Path, limit: float) -> tuple[int, str]:
    elf, exe = image.with_suffix(".elf"), image.with_suffix(".exe")
    out = OUT.with_name("amiga-missing386")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    gdb = out / "missing.gdb"
    gdb.write_text("""set width 0
break rt_stop
commands
  silent
  printf "COM_MISSING_STOP %s\\n", *(char **)($sp+4)
  continue
end
break Comanche::takeOver
commands
  silent
  printf "COM_MISSING_TAKEOVER\\n"
  continue
end
break amiga_start_return
commands
  silent
  printf "COM_MISSING_EXIT result=%d\\n", result
  quit 0
end
continue
""")
    env = dict(os.environ)
    env.update(AMIGA_CPU="68030", COM_ELF=str(elf), COM_DROP="COMANCHE.EXE")
    for k in ("AMIGA_SETUP", "FAST_KB", "FAST_MEMORY", "EXTRA_ARGS", "COM_ARGS"):
        env.pop(k, None)
    t0 = time.monotonic()
    p = subprocess.Popen(["bash", str(AMIGA / "debug.sh"), "", str(gdb), str(exe)], cwd=AMIGA,
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, env=env)
    try:
        log, _ = p.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        subprocess.run(["bash", "-c", '. ./env.sh >/dev/null && . "$FSUAE_COMMON" && '
                        'fsuae_stop_previous'], cwd=AMIGA)
        log, _ = p.communicate()
    (out / "run.log").write_text(log)
    stop = re.search(r'^COM_MISSING_STOP (.*)$', log, re.M)
    result = re.search(r"^COM_MISSING_EXIT result=(-?\d+)", log, re.M)
    if not stop or "COMANCHE.EXE not found" not in stop.group(1):
        return 1, f"no stop for the missing COMANCHE.EXE; {out / 'run.log'}"
    if not result:
        return 1, (f"the program did not return to the Shell after the missing file's stop "
                   f"in {time.monotonic() - t0:.0f} s; {out / 'run.log'}")
    if "COM_MISSING_TAKEOVER" in log:
        return 1, "the display was taken over before the missing file's stop"
    if int(result.group(1)) != 20:
        return 1, f"the program returned {result.group(1)} after the missing file, not 20"
    print(f"68030 model run: {time.monotonic() - t0:.0f} s; no COMANCHE.EXE: "
          f"{stop.group(1)!r}, no takeover, back to the Shell with 20")
    return 0, ""


def build(d: Path | None, flags: str) -> str | None:
    if d is None:
        cmd = ". amiga/env.sh >/dev/null && make -s gen386 && make -s -C amiga"
        args: list[str] = []
    else:
        d.mkdir(parents=True, exist_ok=True)
        if not (d / "Makefile").exists():
            (d / "Makefile").symlink_to(REPO / "amiga/Makefile")
        cmd = '. amiga/env.sh >/dev/null && make -s -C "$1" REPO=../../.. "EXTRA_CCFLAGS=$2"'
        args = ["make", str(d), flags]
    r = subprocess.run(["bash", "-c", cmd, *args], cwd=REPO, capture_output=True, text=True)
    return None if r.returncode == 0 else (r.stdout[-2000:] + r.stderr[-2000:])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=float, default=1800, help="seconds for the model run")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--sabotage", action="store_true")
    args = ap.parse_args()
    if args.sabotage:
        missed = []
        for name, (what, expect) in PLANTS.items():
            d = REPO / "build/amiga-plant" / name.lower()
            err = build(d, f"-DPLANT_{name}")
            if err:
                print(err)
                print(f"plant {name}: the planted build failed")
                missed.append(name)
                continue
            code, why = run(d / "out/Comanche", args.limit)
            caught = code != 0 and expect in why
            print(f"plant {name} ({what}): {'caught' if caught else 'MISSED'}: {why[:200]}")
            if not caught:
                missed.append(name)
        for name, (what, expect) in MISSING_PLANTS.items():
            d = REPO / "build/amiga-plant" / name.lower()
            err = build(d, f"-DPLANT_{name}")
            if err:
                print(err)
                print(f"plant {name}: the planted build failed")
                missed.append(name)
                continue
            code, why = run_missing(d / "out/Comanche", MISSING_LIMIT)
            caught = code != 0 and expect in why
            print(f"plant {name} ({what}): {'caught' if caught else 'MISSED'}: {why[:200]}")
            if not caught:
                missed.append(name)
        print("SABOTAGE FAIL stop386: missed " + ", ".join(missed) if missed else "SABOTAGE PASS stop386")
        return 1 if missed else 0
    if not args.no_build:
        err = build(None, "")
        if err:
            print(err)
            print("STOP386 FAIL: the build failed")
            return 1
    code, why = run(IMAGE, args.limit)
    if not code:
        code, why = run_missing(IMAGE, MISSING_LIMIT)
    print(f"STOP386 FAIL: {why}" if code else "STOP386 PASS")
    return code


if __name__ == "__main__":
    sys.exit(main())
