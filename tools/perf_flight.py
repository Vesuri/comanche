#!/usr/bin/env python3
# Adapted from Wing Commander 2's tools/perf_flight.py at 1367440 (itself X-Wing's perf_film.py, 0d20bcd).
"""The attract flight's frame time and profile on the A1200 image (step 12's profile).

  perf_flight.py OUT [--mark 1400] [--frames 1] [--gap 500] [--captures 2] [--exe amiga/out/Comanche.exe]
                 [--elf amiga/out/Comanche.elf] [--no-profile]
  perf_flight.py OUT --after-open NAME --captures N [--exe ...] [--elf ...]

The image needs no input: from the takeover it runs the logo, the title and the attract
flights. amiga/perf_flight.gdb marks the window at the first page flip once MARK IRQ0
periods have been taken (the attract scenes follow the PIT clock, so that is the same
scene in every build; the reference's m04-attract-external, in the external-view flight,
comes at 1,327 on the host live run), takes the field and the periods at each of the
next FRAMES flips and on to the first flip after a scene load (a gap of more than GAP
fields), then CAPTURES consecutive 100-field profiles (FS-UAE's most), each
reported by tools/profile_report.py with its flips and then deleted. Output OUT/: gdb.log, fixture.gdb, frames.json (fields and IRQ0
periods per frame, the frame-interval median and spread in ms), profile-K.txt.

On the 0.1 image tick 1,400 falls in the demo's load (field 1,120, MEASURED): its interval
is the load, not a flight frame; --after-open marks a window by the game's own files.

--after-open NAME: a long window instead (amiga/perf_window.gdb): N consecutive 100-field
profiles from the first page flip after the game opens a file whose name starts with NAME
(four or eight characters: COMA.RLE, the title's flight; DEMO, the attract demo's script), each
reduced to its summary between captures and its capture deleted. Output OUT/: gdb.log,
fixture.gdb, window.json (each capture's fields and IRQ0 periods), profile-K.npz and
profile-K.txt per capture, profile-all.txt over the window; one line per capture: its
flips, file opens and class shares. A runtime stop inside the window refuses it.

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


def run_fixture(args, out, run, text, extra=""):
    """The image under the fixture on its own run directory and gdb port: the gdb log's lines.
    EXTRA: more FS-UAE options (tools/perf_meter.py's plant: a slower clock)."""
    (out / "fixture.gdb").write_text(text)
    with socket.socket() as s:      # its own gdb stub port: fixtures may run side by side
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = dict(os.environ, DEBUG_PORT=str(port), FSUAE_PORT_PINNED="1",
               FSUAE_RUN=os.path.relpath(run, ROOT / "amiga"), FSUAE_CLAIM_STRICT="1",
               AMIGA_CPU="68030", AMIGA_SETUP="a1200-030", COM_ELF=str(args.elf.resolve()),
               EXTRA_ARGS=f"--uae_mmu_model=0 {extra}".strip())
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
    return lines


def window(args, out, run, text, emulator, od) -> int:
    """--after-open: the captures' summaries, reported one by one and over the window."""
    lines = run_fixture(args, out, run, text)
    mark = next(x.split() for x in lines if x.startswith("WINDOW_MARK "))
    caps = [[int(v) for v in x.split()[1::2]] for x in lines if x.startswith("PROFILE_START ")]
    ends = [[int(v) for v in x.split()[1::2]] for x in lines if x.startswith("PROFILE_END ")]
    res = {"exe": str(args.exe), "fs-uae": emulator, "after_open": args.after_open,
           "mark_field": int(mark[2]), "mark_ticks": int(mark[4]),
           "captures": [{"start_field": a[1], "start_ticks": a[2], "end_field": b[1], "end_ticks": b[2]}
                        for a, b in zip(caps, ends)]}
    (out / "window.json").write_text(json.dumps(res, indent=1) + "\n")
    parts = [out / f"profile-{k}.npz" for k in range(args.captures)]
    missing = [p.name for p in parts if not p.exists()]
    if missing:
        sys.exit(f"perf_flight: summaries missing: {' '.join(missing)}")
    report = [sys.executable, str(ROOT / "tools/profile_report.py")]
    counts = ["--count", "R_17487", "--count", "plat_open", "--count", "rt_stop"]
    for k, part in enumerate(parts):
        rep = subprocess.run(report + [str(part), str(args.elf), "--objdump", od] + counts,
                             capture_output=True, text=True)
        (out / f"profile-{k}.txt").write_text(rep.stdout + rep.stderr)
        if rep.returncode:
            sys.exit(f"profile_report failed on summary {k}: {rep.stderr[-2000:]}")
        got = {x.split()[0]: int(x.split()[-1]) for x in rep.stdout.splitlines()
               if " executions per field: " in x}
        if got.get("rt_stop"):
            sys.exit(f"perf_flight: a runtime stop inside capture {k}; see {out / f'profile-{k}.txt'}")
        shares = [x.strip() for x in rep.stdout.split("## Class")[1].split("##")[0].splitlines() if x.strip()]
        c = res["captures"][k]
        print(f"capture {k}: fields {c['start_field']}-{c['end_field']}, flips {got['R_17487']}, "
              f"opens {got['plat_open']}; " + "; ".join(shares[:4]))
    rep = subprocess.run(report + [str(p) for p in parts] + [str(args.elf), "--objdump", od,
                                                             "--top", "40"] + counts,
                         capture_output=True, text=True)
    (out / "profile-all.txt").write_text(rep.stdout + rep.stderr)
    if rep.returncode:
        sys.exit(f"profile_report failed on the window: {rep.stderr[-2000:]}")
    print(f"window: {out / 'profile-all.txt'}")
    return 0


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
    ap.add_argument("--after-open", metavar="NAME", help="a long window from this file's open (four or eight characters)")
    args = ap.parse_args()
    emulator = check_emulator()
    out = args.out.resolve()
    if (out / "gdb.log").exists():
        sys.exit(f"{out} already measured; never overwrite a measurement")
    run = out / "run"
    run.mkdir(parents=True, exist_ok=True)
    capture = out / "profile.bin"
    od = shutil.which("m68k-amiga-elf-objdump") or str(Path.home() / ".local/opt/bin/m68k-amiga-elf-objdump")
    if args.after_open:
        name = args.after_open
        if len(name) not in (4, 8) or not name.isascii():
            sys.exit("--after-open takes the first four or eight characters of a file name")
        path = "*(char **)($sp+4)"
        cond = " && ".join(f"*(unsigned int *)({path} + {i}) == 0x{name[i:i + 4].encode().hex().upper()}"
                           for i in range(0, len(name), 4))
        stem = capture.with_suffix("")
        reduce = (f"nice -n 10 {sys.executable} '{ROOT / 'tools/profile_report.py'}' --save "
                  f"'{stem}-%d.npz' '{stem}-%d.bin' '{args.elf.resolve()}' --objdump '{od}' && "
                  f"rm -f '{stem}-%d.bin'")
        text = (ROOT / "amiga/perf_window.gdb").read_text()
        text = text.replace("@NAME@", name).replace("@COND@", cond)
        text = text.replace("@CAPTURES@", str(args.captures)).replace("@REDUCE@", reduce)
        text = text.replace("@OUT@", str(stem))
        return window(args, out, run, text, emulator, od)
    text = (ROOT / "amiga/perf_flight.gdb").read_text()
    text = text.replace("@FRAMES@", str(args.frames)).replace("@MARK@", str(args.mark))
    text = text.replace("@GAP@", str(args.gap))
    text = text.replace("@CAPTURES@", "0" if args.no_profile else str(args.captures))
    text = text.replace("@OUT@", os.path.relpath(capture.with_suffix(""), ROOT / "amiga"))
    lines = run_fixture(args, out, run, text)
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
