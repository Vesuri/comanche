#!/usr/bin/env python3
"""A key's response in the menus (open work 16l): the A/B of a speed change on the test image.

  perf_keys.py OUT [--arm NAME EXE ELF]... [--runs 2] [--keys 1600:44,+400:4D] [--measure K,...]
               [--wait 300] [--plant]

Each arm (default: one, the test image amiga/out/Comanche.exe with its ELF) runs RUNS times,
all runs side by side, under amiga/perf_keys.gdb on the machine of the step 16 profile
(tools/perf_flight.py), with the Shell argument KEYS=list (platform386.c test_key: each
key held 5 fields, a +field counted from the previous make). The default list is Enter in
the attract demo's flight (field 1600: the pilot selector) and cursor down 400 fields later.
The keys MEASURE (default: the last) are timed; the others lead to the menu (Enter opens a
screen: its files, a present and flips, in no fixed order). In emulated fields (PAL, 20 ms):
  key-K   from key K's make to the last present with changed rows before the menu waits
          again, with a page flip ((root, 17487h)) between the make and that wait: the
          response shown. The menus flip once their change is drawn, but the pilot
          selector draws it on the page shown, so its present comes before or after the
          flip (MEASURED: the 16l images, one field after to two before, the only present
          after the make)
A run counts only when the menu waits again WAIT fields after each make: the keyboard poll
(root, 1A252h) called 1,000 times or more in one field (some 2,700 while the pilot
selector waits, MEASURED); WAIT must be longer than any response. The noise of a measure
is its largest spread between two runs of one arm, at least one field. The first arm is
the control; another arm's change counts (port plan F9) only at twice the noise or more.
Output OUT/: NAME-K/ per run (gdb.log, fixture.gdb), keys.json.

--plant: also runs the first arm on a 40 MHz 68030 as arm "plant": it must be slower in
every measured key, or the tool exits 1.
Written for this project.
"""
import argparse
import json
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import perf_flight as F                                       # noqa: E402

ROOT = F.ROOT
PLANT = "--uae_cpu_frequency=40000000"
WAITING = 1000                      # key polls in one field: the menu waits


def parse(lines, nkeys, measured):
    """One run's responses from its gdb log, or exits naming what is missing."""
    makes, flips, presents, waits = [], [], [], []
    for x in lines:
        w = x.split()
        if x.startswith("KEY ") and w[6] == "0":
            makes.append(int(w[2]))
        elif x.startswith("FLIP "):
            flips.append(int(w[2]))
        elif x.startswith("PRESENT ") and int(w[4]) > 0:
            presents.append(int(w[2]))
        elif x.startswith("WAIT "):
            waits.append((int(w[2]), int(w[4])))
    if len(makes) != nkeys or len(waits) != nkeys:
        sys.exit(f"perf_keys: {len(makes)} makes and {len(waits)} wait counts for {nkeys} keys")
    out = {}
    for k, (m, (wf, wv)) in enumerate(zip(makes, waits)):
        if wv < WAITING:
            sys.exit(f"perf_keys: key {k}: {wv} key polls at field {wf}, not waiting")
        out[f"key-{k}_make"], out[f"key-{k}_polls"] = m, wv
        if k not in measured:
            continue
        flip = next((f for f in flips if m <= f < wf), None)
        shown = max((p for p in presents if flip is not None and m <= p < wf), default=None)
        if shown is None:
            sys.exit(f"perf_keys: key {k} (make at field {m}): no flip and present before field {wf}")
        out[f"key-{k}"], out[f"key-{k}_flip"] = shown - m, flip
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--arm", nargs=3, action="append", metavar=("NAME", "EXE", "ELF"))
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--keys", default="1600:44,+400:4D", help="KEYS: field:raw items, +field after the last make")
    ap.add_argument("--measure", help="the keys timed, 0-based (default: the last)")
    ap.add_argument("--wait", type=int, default=300, help="fields after each make to the poll count")
    ap.add_argument("--plant", action="store_true")
    ap.add_argument("--timeout", type=int, default=7200)
    args = ap.parse_args()
    arms = args.arm or [["A", str(ROOT / "amiga/out/Comanche.exe"), str(ROOT / "amiga/out/Comanche.elf")]]
    if len({a[0] for a in arms}) < len(arms) or any(a[0] == "plant" for a in arms):
        sys.exit("perf_keys: arm names must be distinct and not 'plant'")
    arms = [a + [""] for a in arms]
    if args.plant:
        arms.append(["plant", arms[0][1], arms[0][2], PLANT])
    if args.runs < 2:
        sys.exit("perf_keys: two runs an arm or more (the noise)")
    nkeys = len(args.keys.split(","))
    measured = sorted({int(x) for x in args.measure.split(",")}) if args.measure else [nkeys - 1]
    if not all(0 <= k < nkeys for k in measured):
        sys.exit(f"perf_keys: --measure outside the {nkeys} keys")
    emulator = F.check_emulator()
    out = args.out.resolve()
    if out.exists():
        sys.exit(f"{out} exists; never overwrite a measurement")
    text = (ROOT / "amiga/perf_keys.gdb").read_text()
    text = text.replace("@KEYS@", str(nkeys)).replace("@WAIT@", str(args.wait))

    def one(job):
        (name, exe, elf, extra), k = job
        d = out / f"{name}-{k}"
        d.mkdir(parents=True)
        a = SimpleNamespace(exe=Path(exe), elf=Path(elf), timeout=args.timeout)
        return F.run_fixture(a, d, d / "run", text, extra, f"KEYS={args.keys}")
    jobs = [(a, k) for a in arms for k in range(args.runs)]
    with ThreadPoolExecutor(len(jobs)) as pool:
        logs = list(pool.map(one, jobs))
    runs = {}
    for (a, _), lines in zip(jobs, logs):
        runs.setdefault(a[0], []).append(parse(lines, nkeys, measured))
    measures = [f"key-{k}" for k in measured]
    noise = {m: max(max(max(r[m] for r in rs) - min(r[m] for r in rs), 1) for rs in runs.values())
             for m in measures}
    names = [a[0] for a in arms]
    res = {"fs-uae": emulator, "keys": args.keys, "measured": measured, "wait": args.wait, "arms": {a[0]: a[1:] for a in arms},
           "runs": runs, "noise": noise, "verdict": {}}
    for m in measures:
        print(f"{m} (fields; noise {noise[m]}):")
        base = statistics.mean(r[m] for r in runs[names[0]])
        for n in names:
            v = [r[m] for r in runs[n]]
            mean = statistics.mean(v)
            line = f"  {n:10} " + " ".join(str(x) for x in v) + f"  mean {mean:.1f} ({mean * 20:.0f} ms)"
            if n != names[0]:
                d = mean - base
                verdict = "within noise" if abs(d) < 2 * noise[m] else "slower" if d > 0 else "faster"
                res["verdict"].setdefault(n, {})[m] = {"change": d, "percent": 100 * d / base, "verdict": verdict}
                line += f"  {100 * d / base:+.1f}% {verdict}"
            print(line)
    (out / "keys.json").write_text(json.dumps(res, indent=1) + "\n")
    print(f"keys: {out / 'keys.json'}")
    if args.plant:
        missed = [m for m in measures if res["verdict"]["plant"][m]["verdict"] != "slower"]
        if missed:
            print(f"PLANT MISSED: the 40 MHz arm not slower in {' '.join(missed)}")
            return 1
        print("plant: the 40 MHz arm slower in every key")
    return 0


if __name__ == "__main__":
    sys.exit(main())
