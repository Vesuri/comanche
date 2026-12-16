#!/usr/bin/env python3
"""The step 16 meter: the A/B of a speed change on the A1200 image, without profiling.

  perf_meter.py OUT [--arm NAME EXE ELF]... [--runs 2] [--flight 1000 | --cockpit] [--plant]

Each arm (default: one, the release image amiga/out/Comanche-release.exe with
build/amiga-release/out/Comanche.elf) runs RUNS times, all runs side by side, under
amiga/perf_meter.gdb on the machine of the step 16 profile (tools/perf_flight.py: the
cycle-exact a1200-030 without its MMU, the FS-UAE build of manifest/perf-tools.sha256),
with no input. From each run's flips and file opens, in emulated fields (PAL, 20 ms):
  title   fields per shown frame over the title's flight: its first flip after the open of
          COMA.RLE to its last flip before the open of WIN3.PCX (the picture after it), over
          the frames shown (amiga386_frames) between them
  load    the demo's load: the title's last flip to the demo flight's first (after the
          open of DEMO1.SCR), the picture's few flips included
  flight  fields per frame over the demo flight's first FLIGHT fields: from its first flip,
          the flips before FLIGHT fields have passed, up to the first pause (an interval over
          four times the median, the first interval never: it follows the load's last
          picture, 44-53 fields, MEASURED): the demo pauses its flight for some 220 fields after its
          29th frame (MEASURED, the images of 16b and 16c), so the same 29 frames in a build
          fast enough to reach the pause inside the window
  switch  the demo's first view switch (the pause): the first open of CONSOL5S.PCX after
          the demo's, to the next flip; the game reloads the console at each switch between
          the cockpit and the external view, which the original makes in 100-150 ms on the
          reference machine (MEASURED, probe-n's flips) and the 16j image in some 160 fields

--cockpit: time guest flips 10–25 after DEMO1.SCR using amiga/perf_cockpit.gdb. Require
the startup bank copies before flip 10, no copies in the measured window, and the first
CONSOL5S.PCX open after it. Report the elapsed time for the 15 flip intervals and the
count, mean gap and median gap of actual display handoffs between the two flips.

The noise of a measure is its largest spread between two runs of one arm, at least its
quantum (one field for an elapsed time or median, one field over the span for a mean).
The first arm is the
control (the parent); each other arm's change in a measure counts (port plan F9) only at
twice the noise or more: "faster", "slower" or "within noise". Output OUT/: NAME-K/ per
run (gdb.log, fixture.gdb), meter.json.

--plant: also runs the first arm on a 40 MHz 68030 (--uae_cpu_frequency) as arm "plant".
The meter must call it slower in every measure, or it exits 1.
Written for this project.
"""
import argparse
import json
import os
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import perf_flight as F                                       # noqa: E402

ROOT = F.ROOT
TITLE, DEMO = "COMA.RLE", "DEMO1.SC"         # long compares: four or eight characters
TITLE_END = "WIN3.PCX"                       # the picture after the title's flight
SWITCH = "CONSOL5S"                          # the console, reloaded at each view switch
PLANT = "--uae_cpu_frequency=40000000"
MEASURES = ("title", "load", "flight", "switch")
FIRST_FLIP, LAST_FLIP = 10, 25
COCKPIT_MEASURES = ("cockpit_elapsed", "cockpit_mean", "cockpit_median")


def cond(name):
    path = "*(char **)($sp+4)"
    return "(" + " && ".join(f"*(unsigned int *)({path} + {i}) == 0x{name[i:i + 4].encode().hex().upper()}"
                             for i in range(0, len(name), 4)) + ")"


def parse(lines, flight):
    """One run's measures from its gdb log."""
    flips, opens = [], []
    for x in lines:
        w = x.split()
        if x.startswith("FLIP "):
            flips.append((int(w[2]), int(w[4])))
        elif x.startswith("OPEN "):
            opens.append((int(w[2]), int(w[4]), w[8] if len(w) > 8 else ""))
    title = next((o for o in opens if o[2].upper().startswith(TITLE)), None)
    end = next((o for o in opens if title and o[0] >= title[0] and o[2].upper() == TITLE_END), None)
    demo = next((o for o in opens if end and o[0] >= end[0] and o[2].upper().startswith(DEMO)), None)
    if not demo:
        sys.exit(f"perf_meter: no open of {TITLE}, then {TITLE_END}, then {DEMO}")
    tflips = [f for f in flips if title[0] <= f[0] <= end[0]]
    fflips = [f for f in flips if f[0] > demo[0]]
    sw = next((o for o in opens if o[0] >= demo[0] and o[2].upper().startswith(SWITCH)), None)
    swflip = next((f for f in flips if sw and f[0] >= sw[0]), None)
    if not swflip:
        sys.exit(f"perf_meter: no open of {SWITCH} after {DEMO}, or no flip after it")
    if len(tflips) < 2 or len(fflips) < 2:
        sys.exit("perf_meter: too few flips in the title or the flight")
    t0, t1, f0 = tflips[0], tflips[-1], fflips[0]
    fl = [f for f in fflips if f[0] < f0[0] + flight]
    if fflips[-1][0] < f0[0] + flight:
        sys.exit("perf_meter: the run ended before the flight window did")
    gaps = [b[0] - a[0] for a, b in zip(fl, fl[1:])]
    # the first interval, from the load's last picture, is never the pause
    cut = next((k for k, g in enumerate(gaps) if k and g > 4 * statistics.median(gaps)), None)
    if cut is not None:
        fl = fl[:cut + 1]                   # the flips before the pause
    if len(fl) < 10:
        sys.exit("perf_meter: fewer than ten flight frames before the pause")
    shown = t1[1] - t0[1]
    return {"title_open": title[0], "title_end_open": end[0], "demo_open": demo[0], "title_first_flip": t0[0],
            "title_last_flip": t1[0], "title_shown": shown, "title_flips": len(tflips),
            "flight_first_flip": f0[0], "flight_frames": len(fl) - 1, "flight_pause": fl[-1][0] if cut is not None else None,
            "title": (t1[0] - t0[0]) / shown, "title_q": 1 / shown,
            "load": f0[0] - t1[0], "load_q": 1,
            "flight": (fl[-1][0] - f0[0]) / (len(fl) - 1), "flight_q": 1 / (len(fl) - 1),
            "switch_open": sw[0], "switch": swflip[0] - sw[0], "switch_q": 1}


def parse_cockpit(lines):
    """Measure a fixed guest-flip window and its physical handoffs in log order."""
    demo = switch = None
    flips, handoffs = [], []
    for line in lines:
        if line.startswith("DEMO "):
            demo = tuple(map(int, line.split()[1:]))
        elif demo is not None and line.startswith("FLIP "):
            field, shown, copies = map(int, line.split()[1:])
            flips.append((field, shown, copies, len(handoffs)))
        elif demo is not None and line.startswith("SHOWN "):
            handoffs.append(int(line.split()[1]))
        elif demo is not None and line.startswith("SWITCH "):
            switch = int(line.split()[1])
            break
    if demo is None or switch is None or len(flips) < LAST_FLIP:
        raise ValueError(f"guest flips {FIRST_FLIP}–{LAST_FLIP} must be reached between "
                         "DEMO1.SCR and the first CONSOL5S.PCX open")
    start, shown_start, copies_start, tap_start = flips[FIRST_FLIP - 1]
    end, shown_end, copies_end, tap_end = flips[LAST_FLIP - 1]
    if copies_start <= demo[1] or copies_end != copies_start:
        raise ValueError(f"bank copies at demo open, flip {FIRST_FLIP} and flip {LAST_FLIP}: "
                         f"{demo[1]}, {copies_start}, {copies_end}")
    fields = handoffs[tap_start:tap_end]
    gaps = [b - a for a, b in zip(fields, fields[1:])]
    if (len(fields) != shown_end - shown_start or not gaps or min(gaps) <= 0
            or not demo[0] <= start <= fields[0] <= fields[-1] <= end <= switch):
        raise ValueError("incomplete or out-of-order cockpit display handoffs")
    return {"demo_open": demo[0], "switch_open": switch, "first_flip_field": start,
            "last_flip_field": end, "bank_copies_at_open": demo[1],
            "bank_copies_in_window": copies_end - copies_start, "bank_copies_at_first_flip": copies_start,
            "cockpit_elapsed": end - start, "cockpit_elapsed_q": 1,
            "handoffs": len(fields), "handoff_fields": fields,
            "cockpit_mean": statistics.mean(gaps), "cockpit_mean_q": 1 / len(gaps),
            "cockpit_median": statistics.median(gaps), "cockpit_median_q": 1}


def run_one(out, arm, k, exe, elf, extra, text, timeout):
    d = out / f"{arm}-{k}"
    d.mkdir(parents=True)
    a = SimpleNamespace(exe=Path(exe), elf=Path(elf), timeout=timeout)
    return F.run_fixture(a, d, d / "run", text, extra)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--arm", nargs=3, action="append", metavar=("NAME", "EXE", "ELF"))
    ap.add_argument("--runs", type=int, default=2)
    window = ap.add_mutually_exclusive_group()
    window.add_argument("--flight", type=int, default=1000, help="fields of the demo flight measured")
    window.add_argument("--cockpit", action="store_true", help="time only the opening cockpit")
    ap.add_argument("--plant", action="store_true")
    ap.add_argument("--timeout", type=int, default=7200)
    args = ap.parse_args()
    arms = args.arm or [["A", str(ROOT / "amiga/out/Comanche-release.exe"),
                         str(ROOT / "build/amiga-release/out/Comanche.elf")]]
    if len({a[0] for a in arms}) < len(arms) or any(a[0] == "plant" for a in arms):
        sys.exit("perf_meter: arm names must be distinct and not 'plant'")
    arms = [a + [""] for a in arms]
    if args.plant:
        arms.append(["plant", arms[0][1], arms[0][2], PLANT])
    if args.runs < 2:
        sys.exit("perf_meter: two runs an arm or more (the noise)")
    emulator = F.check_emulator()
    out = args.out.resolve()
    if out.exists():
        sys.exit(f"{out} exists; never overwrite a measurement")
    fixture = "perf_cockpit.gdb" if args.cockpit else "perf_meter.gdb"
    text = (ROOT / "amiga" / fixture).read_text()
    text = text.replace("@DEMO_COND@", cond(DEMO)).replace("@SWITCH_COND@", cond(SWITCH))
    text = text.replace("@TITLE@", TITLE).replace("@DEMO@", DEMO).replace("@FLIGHT@", str(args.flight))
    text = text.replace("@TITLE_COND@", cond(TITLE)).replace("@SWITCH@", SWITCH)
    jobs = [(a, k) for a in arms for k in range(args.runs)]
    half_cores = max(1, (os.cpu_count() or 1) // 2)
    workers = min(len(jobs), half_cores, int(os.environ.get("COM_WORKERS", half_cores)))
    with ThreadPoolExecutor(workers) as pool:
        logs = list(pool.map(lambda j: run_one(out, j[0][0], j[1], j[0][1], j[0][2], j[0][3], text,
                                               args.timeout), jobs))
    runs = {}
    for (a, k), lines in zip(jobs, logs):
        try:
            result = parse_cockpit(lines) if args.cockpit else parse(lines, args.flight)
        except ValueError as exc:
            sys.exit(f"perf_meter: {exc}; see {out / f'{a[0]}-{k}' / 'gdb.log'}")
        runs.setdefault(a[0], []).append(result)
    measures = COCKPIT_MEASURES if args.cockpit else MEASURES
    noise = {m: max(max(max(r[m] for r in rs) - min(r[m] for r in rs), max(r[m + "_q"] for r in rs))
                    for rs in runs.values()) for m in measures}
    names = [a[0] for a in arms]
    res = {"fs-uae": emulator, "arms": {a[0]: a[1:] for a in arms},
           "runs": runs, "noise": noise, "verdict": {}}
    unit = {"title": "fields a shown frame", "load": "fields", "flight": "fields a frame", "switch": "fields",
            "cockpit_elapsed": "fields for matched flips", "cockpit_mean": "fields between handoffs",
            "cockpit_median": "fields between handoffs"}
    if args.cockpit:
        res["cockpit_flips"] = [FIRST_FLIP, LAST_FLIP]
        print(f"Cockpit guest flips {FIRST_FLIP}–{LAST_FLIP}, display handoffs per trial:")
        for n in names:
            print(f"  {n:10} " + " ".join(str(r["handoffs"]) for r in runs[n]))
    else:
        res["flight_fields"] = args.flight
    for m in measures:
        print(f"{m} ({unit[m]}; noise {noise[m]:.3f}):")
        base = statistics.mean(r[m] for r in runs[names[0]])
        for n in names:
            v = [r[m] for r in runs[n]]
            mean = statistics.mean(v)
            line = f"  {n:10} " + " ".join(f"{x:.3f}" for x in v) + f"  mean {mean:.3f} ({mean * 20:.0f} ms)"
            if n != names[0]:
                d = mean - base
                verdict = ("within noise" if abs(d) < 2 * noise[m] else "slower" if d > 0 else "faster")
                res["verdict"].setdefault(n, {})[m] = {"change": d, "percent": 100 * d / base, "verdict": verdict}
                line += f"  {100 * d / base:+.1f}% {verdict}"
            print(line)
    (out / "meter.json").write_text(json.dumps(res, indent=1) + "\n")
    print(f"meter: {out / 'meter.json'}")
    if args.plant:
        missed = [m for m in measures if res["verdict"]["plant"][m]["verdict"] != "slower"]
        if missed:
            print(f"PLANT MISSED: the 40 MHz arm not slower in {' '.join(missed)}")
            return 1
        print(f"plant: the 40 MHz arm slower in all {len(measures)} measures")
    return 0


if __name__ == "__main__":
    sys.exit(main())
