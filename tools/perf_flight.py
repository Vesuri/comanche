#!/usr/bin/env python3
# Adapted from Wing Commander 2's tools/perf_flight.py at 1367440 (itself X-Wing's perf_film.py, 0d20bcd).
"""The attract flight's frame time and profile on the A1200 image (step 12's profile).

  perf_flight.py OUT [--mark 1400] [--frames 1] [--gap 500] [--captures 2] [--exe amiga/out/Comanche.exe]
                 [--elf amiga/out/Comanche.elf] [--no-profile]

The image needs no input: from the takeover it runs the logo, the title and the attract
flights. amiga/perf_flight.gdb marks the window at the first page flip once MARK IRQ0
periods have been taken (the attract scenes follow the PIT clock, so that is the same
scene in every build; the reference's m04-attract-external, in the external-view flight,
comes at 1,327 on the host live run), takes the field and the periods at each of the
next FRAMES flips and on to the first flip after a scene load (a gap of more than GAP
fields), then CAPTURES consecutive 100-field profiles (FS-UAE's most), each
reported by tools/profile_report.py with its flips and then deleted. Output OUT/: gdb.log, fixture.gdb, frames.json (fields and IRQ0
periods per frame, the frame-interval median and spread in ms), profile-K.txt.

Emulated fields, never wall time. The machine: AmigaXDev's cycle-exact preset a1200-030
(50 MHz 68030, data cache) without its MMU (--uae_mmu_model=0): FS-UAE's profiler records
nothing on the MMU core (X-Wing, MEASURED); the game uses no MMU. The emulator is the
build pinned in manifest/perf-tools.sha256. Its own run directory and gdb port, so it
runs beside the harnesses and an interactive run.sh.
"""
import argparse
import hashlib
import json
import os
import shutil
import socket
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check_emulator() -> str:
    """The FS-UAE build every figure comes from (manifest/perf-tools.sha256, relative to
    ~/.local/share/amiga): the fs-uae on PATH must be it."""
    share = Path(os.environ.get("AMIGA_SHARE") or Path.home() / ".local/share/amiga")
    digest, name = (ROOT / "manifest/perf-tools.sha256").read_text().split()
    found = shutil.which(os.environ.get("FSUAE") or "fs-uae")
    if not found or Path(found).resolve() != (share / name).resolve():
        sys.exit(f"fs-uae on PATH is {found}, not {share / name} (source amiga/env.sh)")
    if hashlib.sha256(Path(found).read_bytes()).hexdigest() != digest:
        sys.exit(f"{found} differs from manifest/perf-tools.sha256")
    return digest


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--mark", type=int, default=1400, help="IRQ0 periods before the window")
    ap.add_argument("--frames", type=int, default=1)
    ap.add_argument("--captures", type=int, default=2, help="consecutive 100-field profiles")
    ap.add_argument("--gap", type=int, default=500, help="fields between flips that make a scene load")
    ap.add_argument("--exe", type=Path, default=ROOT / "amiga/out/Comanche.exe")
    ap.add_argument("--elf", type=Path, default=ROOT / "amiga/out/Comanche.elf")
    ap.add_argument("--no-profile", action="store_true")
    ap.add_argument("--keep-capture", action="store_true")
    ap.add_argument("--timeout", type=int, default=7200)
    args = ap.parse_args()
    emulator = check_emulator()
    out = args.out.resolve()
    if (out / "gdb.log").exists():
        sys.exit(f"{out} already measured; never overwrite a measurement")
    run = out / "run"
    run.mkdir(parents=True, exist_ok=True)
    capture = out / "profile.bin"
    text = (ROOT / "amiga/perf_flight.gdb").read_text()
    text = text.replace("@FRAMES@", str(args.frames)).replace("@MARK@", str(args.mark))
    text = text.replace("@GAP@", str(args.gap))
    text = text.replace("@CAPTURES@", "0" if args.no_profile else str(args.captures))
    text = text.replace("@OUT@", os.path.relpath(capture.with_suffix(""), ROOT / "amiga"))
    (out / "fixture.gdb").write_text(text)
    with socket.socket() as s:      # its own gdb stub port: fixtures may run side by side
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = dict(os.environ, DEBUG_PORT=str(port), FSUAE_PORT_PINNED="1",
               FSUAE_RUN=os.path.relpath(run, ROOT / "amiga"), FSUAE_CLAIM_STRICT="1",
               AMIGA_CPU="68030", AMIGA_SETUP="a1200-030", COM_ELF=str(args.elf.resolve()),
               EXTRA_ARGS="--uae_mmu_model=0")
    for k in ("CPU", "FAST_KB", "FAST_MEMORY"):
        env.pop(k, None)
    with (out / "gdb.log").open("w") as log:
        r = subprocess.run(["nice", "-n", "10", "bash", str(ROOT / "amiga/debug.sh"), "",
                            str(out / "fixture.gdb"), str(args.exe.resolve())], env=env, stdout=log,
                           stderr=subprocess.STDOUT, timeout=args.timeout, cwd=ROOT / "amiga",
                           stdin=subprocess.DEVNULL)
    lines = (out / "gdb.log").read_text().splitlines()
    shutil.rmtree(run, ignore_errors=True)
    if r.returncode or "COM_PERF_OK" not in lines:
        print("\n".join(lines[-15:]))
        sys.exit(f"perf_flight: no window (exit {r.returncode}); see {out / 'gdb.log'}")
    frames = [x.split() for x in lines if x.startswith("FRAME ")]
    fields, ticks = [int(f[3]) for f in frames], [int(f[5]) for f in frames]
    mark = next(x.split() for x in lines if x.startswith("WINDOW_MARK "))
    iv = [b - a for a, b in zip(fields, fields[1:])]
    tv = [b - a for a, b in zip(ticks, ticks[1:])]
    field_ms = 20                   # PAL fields (the preset)
    res = {"exe": str(args.exe), "fs-uae": emulator, "mark_ticks": args.mark,
           "mark_field": int(mark[2]), "frames": args.frames, "fields": fields, "ticks": ticks,
           "intervals": iv, "tick_intervals": tv, "median_ms": statistics.median(iv) * field_ms,
           "mean_ms": round(sum(iv) / len(iv) * field_ms, 1), "min_ms": min(iv) * field_ms,
           "max_ms": max(iv) * field_ms, "window_fields": fields[-1] - fields[0]}
    (out / "frames.json").write_text(json.dumps(res, indent=1) + "\n")
    print(f"attract flight: {len(iv)} frame intervals from tick {args.mark}: median "
          f"{res['median_ms']} ms, mean {res['mean_ms']} ms, {res['min_ms']}-{res['max_ms']} ms; "
          f"IRQ0 periods a frame {min(tv)}-{max(tv)}")
    od = shutil.which("m68k-amiga-elf-objdump") or str(Path.home() / ".local/opt/bin/m68k-amiga-elf-objdump")
    for k in range(0 if args.no_profile else args.captures):
        part = capture.with_name(f"{capture.stem}-{k}.bin")
        if not part.exists():
            sys.exit(f"perf_flight: capture {k} missing")
        rep = subprocess.run([sys.executable, str(ROOT / "tools/profile_report.py"), str(part),
                              str(args.elf), "--objdump", od, "--count", "R_17487"],
                             capture_output=True, text=True)
        (out / f"profile-{k}.txt").write_text(rep.stdout + rep.stderr)
        if rep.returncode:
            print(rep.stderr[-2000:])
            sys.exit(f"profile_report failed on capture {k} (kept)")
        if not args.keep_capture:
            part.unlink()
        flips = next((x for x in rep.stdout.splitlines() if x.startswith("R_17487 executions")), "")
        print(f"profile {k}: {out / f'profile-{k}.txt'}; {flips.split(':')[-1].strip()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
