#!/usr/bin/env python3
"""A matched workload for the runtime's cost: the 68030 replay to a milestone's snapshot,
timed in emulated fields, for one or more revisions of src/runtime386 (step 12's profile).

  perf_replay.py OUT [--milestone m04-attract-external] [--rev HEAD] [--rev WORK] ...

The replay (tests/amiga_replay386.py's image: amiga/Makefile replay386) runs the same
guest instructions and takes the reference's interrupts at the same poll visits in every
build, so the fields it takes to reach the snapshot's last visit compare the cost of the
generated program and the runtime alone. Each revision (git's, or WORK: the working tree
and build/gen as they are; make gen386 first) is built into OUT/<rev>/: its translator
generates its program there and its src/runtime386 is compiled with it, and
runs on its own run directory and gdb port, side by side. A gdb fixture reads the guest's
own field counter, GfxBase->VBCounter (graphics.library V39+, found through ExecBase's
library list as AmigaXDev's scripts/test_fsuae_repeat.py does; the stub cannot read the
CIAs), at rt386_start and at the snapshot's last visit; a runtime stop fails the run. The machine is perf_flight.py's:
the cycle-exact a1200-030 without its MMU, the FS-UAE build pinned in
manifest/perf-tools.sha256, with the replay's Zorro III board. Correctness is
tests/amiga_replay386.py's; this only times. Output OUT/<rev>/ (image, fixture.gdb,
gdb.log) and OUT/fields.json.

The replay asks rt_poll at every poll visit (it counts them), which hides the generated
code's own cost in loops. --live CALLS times generated code: the live image
(amiga/Makefile live386, the CIA-B clock, the OS kept), the fields of each of the first
CALLS calls from --enter to --leave (default the RLE decoder's call, (root, 17784h) to its
return site (root, 17794h)): call k decodes the same file in every run, whatever the
timing. Written for this project.
"""
import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tools"))
import host386 as H  # noqa: E402
import perf_flight as P  # noqa: E402

FIND = """  set $node = *(unsigned int *)(*(unsigned int *)4 + 0x17a)
  set $vbc = 0
  while $node != 0 && *(unsigned int *)$node != 0 && $vbc == 0
    set $name = *(unsigned int *)($node + 10)
    if *(unsigned int *)$name == 0x67726170 && *(unsigned int *)($name + 4) == 0x68696373
      set $vbc = $node + 500
    end
    set $node = *(unsigned int *)$node
  end
"""
TOD = """  printf "COM_FIELDS {tag} %u\\n", *(unsigned int *)$vbc
"""

def sources(rev: str, dest: Path) -> tuple[Path, Path]:
    """src/runtime386 and the generated program at rev (WORK: the working tree and
    build/gen as they are): rev's translator generates it in dest/tree, beside links to
    the repository's tools, tmp (the map) and ref."""
    if rev == "WORK":
        return ROOT / "src/runtime386", ROOT / "build/gen"
    tree = dest / "tree"
    if tree.exists():
        shutil.rmtree(tree)
    tree.mkdir(parents=True)
    data = subprocess.run(["git", "archive", rev, "src/runtime386", "translator", "annotations",
                           "tests/audit386.csv"], cwd=ROOT, check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        t.extractall(tree, filter="data")
    for name in ("tools", "tmp", "ref"):
        (tree / name).symlink_to(ROOT / name)
    r = subprocess.run([sys.executable, "-m", "translator.prog386"], cwd=tree, capture_output=True,
                       text=True)
    if r.returncode or not (tree / "build/gen/root386.s").exists():
        sys.exit(r.stdout[-2000:] + r.stderr[-2000:] + f"\nperf_replay: {rev}: no program")
    return tree / "src/runtime386", tree / "build/gen"


def build(rev: str, dest: Path, live: bool) -> Path:
    rt, gen = sources(rev, dest)
    rel = lambda p: os.path.relpath(p, ROOT / "amiga")  # noqa: E731
    img = dest / "Comanche386"
    target, o, out = ("live386", "O386L", "OUT386L") if live else ("replay386", "O386", "OUT386")
    r = subprocess.run(["bash", "-c", f'. ./env.sh >/dev/null && make -s {target} '
                        f'"RT386=$1" "{o}=$2" "{out}=$3" "GEN=$4"', "make", rel(rt), rel(dest / "obj"),
                        rel(img), rel(gen)], cwd=ROOT / "amiga", capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stdout[-2000:] + r.stderr[-2000:] + f"\nperf_replay: {rev}: the build failed")
    return img


def fixture(ms: str, dest: Path) -> Path:
    trig = H.triggers(ms)
    if len({t[1] for t in trig}) != 1:
        sys.exit(f"perf_replay: {ms}: snapshots at more than one site")
    visits = sum(t[2] for t in trig)
    text = f"""break replay386_done
commands
  silent
  printf "COM_REPLAY_STOP %d %s\\n", *(int *)($sp + 4), replay386_log
  quit 1
end
break rt386_start
commands
  silent
{FIND}{TOD.format(tag="start")}  continue
end
break *R_{trig[-1][1]:05X}
ignore 3 {visits - 1}
commands
  silent
{TOD.format(tag="end")}  printf "COM_PERF_OK\\n"
  quit 0
end
continue
"""
    path = dest / "fixture.gdb"
    path.write_text(text)
    return path


def fixture_live(dest: Path, enter: str, leave: str, calls: int) -> Path:
    """The live image: the field counter at each of the first `calls` entries to `enter`
    and returns at `leave` (a call's block and its return site)."""
    text = f"""set $n = 0
break live386_done
commands
  silent
  printf "COM_REPLAY_STOP %d %s\\n", *(int *)($sp + 4), live386_log
  quit 1
end
break rt386_start
commands
  silent
{FIND}{TOD.format(tag="start")}  continue
end
break *{enter}
commands
  silent
{TOD.format(tag="enter")}  continue
end
break *{leave}
commands
  silent
{TOD.format(tag="leave")}  set $n = $n + 1
  if $n >= {calls}
    printf "COM_PERF_OK\\n"
    quit 0
  end
  continue
end
continue
"""
    path = dest / "fixture.gdb"
    path.write_text(text)
    return path


def start(ms: str, rev: str, dest: Path, img: Path, blob: bytes | None, live=None) -> subprocess.Popen:
    run = dest / "run"
    if run.exists():
        shutil.rmtree(run)
    (run / "dh0/replay").mkdir(parents=True)
    if blob is not None:
        (run / "dh0/replay/replay.bin").write_bytes(blob)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = dict(os.environ, DEBUG_PORT=str(port), FSUAE_PORT_PINNED="1",
               FSUAE_RUN=os.path.relpath(run, ROOT / "amiga"), FSUAE_CLAIM_STRICT="1",
               AMIGA_CPU="68030", AMIGA_SETUP="a1200-030", COM_ELF=str(img.with_suffix(".elf")),
               EXTRA_ARGS="--uae_mmu_model=0" + ("" if live else " --zorro_iii_memory=65536"))
    for k in ("CPU", "FAST_KB", "FAST_MEMORY"):
        env.pop(k, None)
    log = (dest / "gdb.log").open("w")
    return subprocess.Popen(["nice", "-n", "10", "bash", str(ROOT / "amiga/debug.sh"), "",
                             str(fixture_live(dest, *live) if live else fixture(ms, dest)),
                             str(img.with_suffix(".exe"))], env=env,
                            stdout=log, stderr=subprocess.STDOUT, cwd=ROOT / "amiga",
                            stdin=subprocess.DEVNULL)


def stop(dest: Path) -> None:
    """This run's emulator, by its recorded PID (FSUAE_COMMON)."""
    subprocess.run(["bash", "-c", '. ./env.sh >/dev/null && . "$FSUAE_COMMON" && fsuae_stop_previous'],
                   cwd=ROOT / "amiga", env=dict(os.environ,
                                                FSUAE_RUN=os.path.relpath(dest / "run", ROOT / "amiga")))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--milestone", default="m04-attract-external")
    ap.add_argument("--rev", action="append", required=True, help="a git revision, or WORK")
    ap.add_argument("--timeout", type=int, default=7200)
    ap.add_argument("--live", type=int, metavar="CALLS",
                    help="the live image instead: the fields of each of the first CALLS calls "
                         "from --enter to --leave")
    ap.add_argument("--enter", default="R_17784", help="the call's block (the RLE decoder's caller)")
    ap.add_argument("--leave", default="R_17794", help="its return site")
    args = ap.parse_args()
    emulator = P.check_emulator()
    out = args.out.resolve()
    if (out / "fields.json").exists():
        sys.exit(f"{out} already measured; never overwrite a measurement")
    live = (args.enter, args.leave, args.live) if args.live else None
    blob = None if live else H.Host(H.Reference(args.milestone), False).replay_blob()
    runs = {}
    for rev in args.rev:
        dest = out / re.sub(r"[^\w.-]", "_", rev)
        dest.mkdir(parents=True, exist_ok=True)
        runs[rev] = (dest, start(args.milestone, rev, dest, build(rev, dest, bool(live)), blob, live))
    res = {"milestone": None if live else args.milestone, "live": live, "fs-uae": emulator,
           "fields": {}, "calls": {}}
    failed = []
    for rev, (dest, p) in runs.items():
        try:
            p.wait(timeout=args.timeout)
        except subprocess.TimeoutExpired:
            stop(dest)
            p.wait()
        log = (dest / "gdb.log").read_text()
        rows = re.findall(r"^COM_FIELDS (\w+) (\d+)$", log, re.M)
        tod = dict(rows)
        if "COM_PERF_OK" not in log or not ({"start", "end"} <= set(tod) or live and "leave" in tod):
            stop(dest)
            failed.append(rev)
            print(f"{rev}: no result; {dest / 'gdb.log'}")
            continue
        shutil.rmtree(dest / "run", ignore_errors=True)
        if live:
            enters = [int(v) for t, v in rows if t == "enter"]
            leaves = [int(v) for t, v in rows if t == "leave"]
            calls = [b - a for a, b in zip(enters, leaves)]
            res["calls"][rev] = calls
            res["fields"][rev] = sum(calls)
            print(f"{rev}: {sum(calls)} fields in the first {len(calls)} calls {args.enter} to "
                  f"{args.leave}: {calls}")
            continue
        fields = (int(tod["end"]) - int(tod["start"])) & 0xffffffff
        res["fields"][rev] = fields
        print(f"{rev}: {fields} fields from rt386_start to {args.milestone}'s snapshot")
    (out / "fields.json").write_text(json.dumps(res, indent=1) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
