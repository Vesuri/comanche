#!/usr/bin/env python3
# Adapted from Wing Commander 2's tools/profile_report.py at 1367440 (itself X-Wing's 0d20bcd, after Secret Weapons of the Luftwaffe's).
"""Report an FS-UAE instruction profile of the A1200 image (tools/perf_flight.py).

Input: the Barto-format captures written by `monitor profile N "" FILE` (the decoder is
Wing Commander 2's, unchanged) and the exact ELF that ran. Several captures (consecutive
100-field ones of one run, tools/perf_flight.py) are reported as one window, their fields
summed; each capture's first and last fields, partial, are left out as for one. Every executed instruction is
one record, so per-PC cycles and execution counts are exact for the window. Shares are
self time.

Attribution: generated code (build/gen/root386.s) to the guest instruction whose label
precedes the PC: `R_xxxxx`, the root's own offset (its suffixed labels are inside the
instruction); guest routines are the generated call targets (`jsr R_xxxxx`). Other .text
goes to its C or assembly symbol, c2p apart; Kickstart, the IRQ marker and PCs outside
the program's code hunks by address class. The program's other code hunks (the c2p's own
`code` section) are mapped to their ELF addresses through the hunk bases the capture
records, the ELF's allocated sections taken as the hunks in order.

--save SUMMARY.npz reduces one capture to its per-field cycles and per-PC sums (the PCs
mapped as above, the ELF's SHA-256 kept) and reports nothing: a 100-field capture of the
flight is about 2 GB, its summary a few MB, so a long window is reduced capture by capture
(tools/perf_flight.py --after-open). Summaries are reported like captures, and only
against the ELF they were reduced with.
"""
import argparse
import bisect
import hashlib
from collections import Counter
from pathlib import Path
import re
import subprocess

import numpy as np

GUEST = re.compile(r"^R_([0-9A-F]{5})(\w*)$")
DEFAULT_GEN = Path(__file__).resolve().parents[1] / "build/gen/root386.s"

IRQ_MARKER = 0x7FFFFFFF
OUTSIDE = 0x7FFFFFFE     # absolute PC below the first hunk (native build)


def hunk_relative(pcs, base, code=()):
    """PCs relative to the first hunk. The x86_64 Barto build records them so;
    the native arm64 build records absolute addresses. Relative PCs stay below
    the code size, under the hunk base, so a field with any program PC at or
    above the base is absolute: those PCs move down by the base, PCs in another
    code hunk (start, size, ELF address) to its ELF address, other program PCs
    become OUTSIDE. ROM, the IRQ marker and NO_PC stay."""
    pcs = np.asarray(pcs, dtype=np.int64)
    prog = (pcs >= 0) & (pcs < 0xF80000)
    above = prog & (pcs >= base)
    if base > 0 and above.any():
        out = np.where(above, pcs - base, np.where(prog, OUTSIDE, pcs))
        for start, size, vma in code:
            out = np.where(prog & (pcs >= start) & (pcs < start + size), pcs - start + vma, out)
        pcs = out
    return pcs
NO_PC = -1      # record without a PC frame: code outside the profiled ranges


def decode(path, code_hunks=None):
    """Per field: (cycles, idle, pcs array, cost array) with pcs hunk-relative.
    code_hunks: {hunk index: (size, ELF address)} of the code hunks after the first."""
    raw = np.memmap(path, dtype=np.uint8, mode="r")
    pos = 0

    def words(n):
        nonlocal pos
        v = np.frombuffer(raw, dtype="<u4", count=n, offset=pos)
        pos += 4 * n
        return v

    word = lambda: int(words(1)[0])

    def skip(n):
        nonlocal pos
        pos += n

    fields = word()
    sections = [word() for _ in range(word())]
    skip(16)                                # stack bounds
    for _ in range(3):                      # ROM, chip RAM, bogo RAM
        skip(word())
    clock, unit = word(), word()
    out = []
    for f in range(fields):
        skip(word())                        # custom registers
        skip(word())                        # AGA
        for _ in range(2):                  # DMA and graphics-resource records
            size, count = word(), word()
            skip(size * count)
        cycles, idle, count = word(), word(), word()
        trace = words(count).tolist()
        pcs, cost = [], []
        i, pc = 0, NO_PC
        while i < count:            # [PC frames...] cost marker, 17 registers
            v = trace[i]
            if v < 0xFFFF0000:
                if pc == NO_PC:
                    pc = v
                i += 1
            else:
                pcs.append(pc)
                cost.append(0xFFFFFFFF - v)
                pc = NO_PC
                i += 1 + 17
        if i != count or pc != NO_PC:
            raise ValueError(f"field {f}: invalid record boundary")
        code = [(sections[k], size, vma) for k, (size, vma) in (code_hunks or {}).items()]
        pcs, cost = hunk_relative(pcs, sections[0] if sections else 0, code), np.array(cost, dtype=np.int64)
        # the first and last fields can be partial: left out. Within a field the
        # records can miss up to 2% (Chip bus or blitter waits booked to no
        # instruction): reported as unattributed; more is an invalid capture.
        miss = cycles - int(cost.sum())
        edge = abs(miss) > max(100, cycles // 1000) and f in (0, fields - 1)
        if abs(miss) > max(100, cycles // 1000) and not edge and not 0 < miss <= cycles // 50:
            raise ValueError(f"field {f}: accounted {cost.sum()} vs {cycles}")
        if not edge:
            out.append((cycles, idle, pcs, cost))
        size = word()
        word()                              # screenshot kind
        skip(size)
    if pos != len(raw):
        raise ValueError("trailing data")
    return dict(fields=out, sections=sections, clock=clock, unit=unit)

def reduce_fields(prof):
    """Per field: (cycles, idle, unique PCs, their cycles, their executions)."""
    out = []
    for cycles, idle, pcs, cost in prof["fields"]:
        uniq, inv = np.unique(pcs, return_inverse=True)
        out.append((cycles, idle, uniq, np.bincount(inv, weights=cost).astype(np.int64),
                    np.bincount(inv).astype(np.int64)))
    return dict(prof, fields=out)


def save_summary(path, prof, elf_sha):
    f = prof["fields"]
    np.savez_compressed(path, f_cycles=np.array([x[0] for x in f], dtype=np.int64),
                        f_idle=np.array([x[1] for x in f], dtype=np.int64),
                        f_len=np.array([len(x[2]) for x in f], dtype=np.int64),
                        pcs=np.concatenate([x[2] for x in f]) if f else np.zeros(0, np.int64),
                        cyc=np.concatenate([x[3] for x in f]) if f else np.zeros(0, np.int64),
                        cnt=np.concatenate([x[4] for x in f]) if f else np.zeros(0, np.int64),
                        clock=prof["clock"], unit=prof["unit"],
                        sections=np.array(prof["sections"], dtype=np.int64), elf=elf_sha)


def load_summary(path, elf_sha):
    z = np.load(path)
    if str(z["elf"]) != elf_sha:
        raise SystemExit(f"{path} was reduced with another ELF")
    ends = np.cumsum(z["f_len"])
    starts = ends - z["f_len"]
    fields = [(int(c), int(i), z["pcs"][a:b], z["cyc"][a:b], z["cnt"][a:b])
              for c, i, a, b in zip(z["f_cycles"], z["f_idle"], starts, ends)]
    return dict(fields=fields, clock=int(z["clock"]), unit=int(z["unit"]),
                sections=[int(x) for x in z["sections"]])


def elf_hunks(objdump, elf):
    """The ELF's allocated sections in order, as elf2hunk makes them hunks: (name, size,
    address, code)."""
    text = subprocess.run([objdump, "-h", elf], capture_output=True, text=True, check=True).stdout
    lines, out = text.splitlines(), []
    for head, flags in zip(lines, lines[1:]):
        parts = head.split()
        if len(parts) >= 7 and parts[0].isdigit() and "ALLOC" in flags:
            out.append((parts[1], int(parts[2], 16), int(parts[3], 16), "CODE" in flags))
    return out


def symbols(objdump, elf, code_sections=(".text",)):
    text = subprocess.run([objdump, "-t", elf], capture_output=True, text=True, check=True).stdout
    syms = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[-3] in code_sections and "d" not in parts[1:-3]:
            syms.append((int(parts[0], 16), parts[-1]))
    syms.sort()
    return syms


def routine_entries(gen):
    """The root's generated direct call targets; never silently an empty map."""
    entries = set()
    for line in Path(gen).read_text().splitlines():
        m = re.match(r"^\s*(?:jsr|bsr)(?:\.[swl])?\s+R_([0-9A-F]{5})\s*(?:;.*)?$", line)
        if m:
            entries.add(int(m.group(1), 16))
    if not entries:
        raise ValueError(f"no generated guest call targets in {gen}")
    return sorted(entries)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("capture", type=Path, nargs="+", help="one or more captures of one run")
    ap.add_argument("elf")
    ap.add_argument("--objdump", default="m68k-amiga-elf-objdump")
    ap.add_argument("--gen", type=Path, default=DEFAULT_GEN, help="the generated root (call targets)")
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--count", action="append", default=[],
                    help="label whose executions to report per field (e.g. the page flip)")
    ap.add_argument("--save", type=Path, help="reduce the one capture to this summary (.npz)")
    args = ap.parse_args()

    hunks = elf_hunks(args.objdump, args.elf)
    code_hunks = {k: (size, vma) for k, (_, size, vma, code) in enumerate(hunks) if code and k}
    elf_sha = hashlib.sha256(Path(args.elf).read_bytes()).hexdigest()
    if args.save:
        if len(args.capture) != 1:
            raise SystemExit("--save reduces one capture")
        prof = decode(args.capture[0], code_hunks)
        if len(prof["sections"]) != len(hunks):
            raise SystemExit(f"the capture's hunks are not the ELF's {len(hunks)} allocated sections")
        save_summary(args.save, reduce_fields(prof), elf_sha)
        return
    profs = [load_summary(p, elf_sha) if p.suffix == ".npz" else reduce_fields(decode(p, code_hunks))
             for p in args.capture]
    if any(len(p["sections"]) != len(hunks) for p in profs):
        raise SystemExit(f"the captures' hunks are not the ELF's {len(hunks)} allocated sections")
    if len({(p["clock"], p["unit"], tuple(p["sections"][:1])) for p in profs}) != 1:
        raise SystemExit("captures of different machines or loads: report them apart")
    prof = dict(profs[0], fields=[f for p in profs for f in p["fields"]])
    syms = symbols(args.objdump, args.elf, {name for name, _, _, code in hunks if code})
    addrs = [a for a, _ in syms]
    by_name = {n: a for a, n in syms}
    entries = routine_entries(args.gen)

    pc_cycles, pc_count = Counter(), Counter()
    field_cycles = []
    counted = {lab: [] for lab in args.count}
    for cycles, idle, uniq, cyc, cnt in prof["fields"]:
        field_cycles.append((cycles, idle))
        for u, c, n in zip(uniq.tolist(), cyc.tolist(), cnt.tolist()):
            pc_cycles[u] += int(c)
            pc_count[u] += n
        for lab in args.count:
            counted[lab].append(int(cnt[uniq == by_name[lab]].sum()))

    unattributed = sum(c for c, _ in field_cycles) - sum(pc_cycles.values())
    if unattributed > 0:
        pc_cycles["unattributed"] = unattributed
    total = sum(pc_cycles.values())
    window = sum(c for c, _ in field_cycles)
    if unattributed > window // 100:
        raise SystemExit(f"capture refused: {100 * unattributed / window:.2f}% of the window unrecorded")
    cls, routine, instr, func = Counter(), Counter(), Counter(), Counter()
    routine_calls, executed = Counter(), 0
    for pc, c in pc_cycles.items():
        if pc == "unattributed":
            cls["unattributed (field cycles no record carries)"] += c
            continue
        if pc == NO_PC:
            cls["no PC (outside the executable and ROM)"] += c
            continue
        if pc == IRQ_MARKER:
            cls["IRQ transition"] += c
            continue
        if 0xF80000 <= pc < 0x1000000:
            cls["Kickstart"] += c
            continue
        if pc > addrs[-1] + 0x10000:
            cls["outside first hunk"] += c
            continue
        i = bisect.bisect_right(addrs, pc) - 1
        name = syms[i][1] if i >= 0 else "?"
        g = GUEST.match(name)
        if g:
            off = int(g.group(1), 16)
            cls["generated guest code"] += c
            instr[off] += c
            j = bisect.bisect_right(entries, off) - 1
            routine[entries[j] if j >= 0 else 0] += c
            if pc == syms[i][0] and not g.group(2):
                executed += pc_count[pc]
                if j >= 0 and off == entries[j]:
                    routine_calls[off] += pc_count[pc]
        else:
            cls["c2p" if name.startswith("c2p") else "runtime/platform"] += c
            func[name] += c

    pct = lambda c: f"{100 * c / total:6.2f}%"
    gen = cls["generated guest code"]
    if len(profs) > 1:
        print(f"{len(profs)} captures summed")
    print(f"{len(field_cycles)} fields, {total:,} cycle units (clock {prof['clock']}, unit "
          f"{prof['unit']}); idle per field {sum(i for _, i in field_cycles) / len(field_cycles):,.0f}")
    print(f"guest instructions executed {executed:,}; generated code {gen / max(executed, 1):.1f} "
          f"cycle units per guest instruction")
    print("\n## Class")
    for k, c in cls.most_common():
        print(f"{pct(c)}  {k}")
    print(f"\n## Runtime/platform functions (top {args.top})")
    for k, c in func.most_common(args.top):
        print(f"{pct(c)}  {k}")
    print(f"\n## Guest routines (self, entry = generated call target; top {args.top})")
    for off, c in routine.most_common(args.top):
        print(f"{pct(c)}  root+{off:05X}  calls {routine_calls.get(off, 0)}")
    print(f"\n## Guest instructions (top {args.top})")
    for off, c in instr.most_common(args.top):
        print(f"{pct(c)}  root+{off:05X}")
    for lab, per in counted.items():
        print(f"\n{lab} executions per field: {per}  total {sum(per)}")


if __name__ == "__main__":
    main()
