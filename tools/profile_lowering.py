#!/usr/bin/env python3
"""Price the generated code of an FS-UAE profile window by lowering pattern (step 16).

  profile_lowering.py CAPTURE|SUMMARY... ELF [--objdump m68k-amiga-elf-objdump]
                      [--gen build/gen/root386.s] [--top 15]

tools/profile_report.py ranks guest routines and blocks; this charges each executed 68k
instruction of the generated code (the `R_` labels of the ELF's code) to the part of the
lowering it belongs to, so a translator change is priced over the whole window before it
is written (port plan F9). The classes, from the disassembly (`objdump -d`) and the
program's own equates (the `G_` offsets off a6 at the head of the generated root):
  poll check      tst.b G_IRQ(a6) and the beq after it, at every poll point
  poll call       the d7 load and jsr rt_poll when an interrupt is pending
  flags image     any access to the flags image (G_FL, G_PF, G_AF, G_DF, G_IF, G_TF,
                  G_FX), move to or from ccr, and the host-stack scratch of the PF and AF
                  computations (-(sp), (sp)+, (sp): generated code keeps no other data
                  on the host stack)
  byte swap       ror.w/rol.w #8 and swap: the little-endian memory contract's longs and
                  words
  branch to next  a bra whose target is the next instruction
  return check    the cmp.l #return,d7 and bne.l rt_ret_mismatch after a guest call
  dispatch chain  a computed call or jump (annotations/computed-jumps.csv) lowered as a
                  chain of cmp.l #target,d7 and bne to the next link, and the bra back to
                  the site after the call: one link a target, walked in order
  dispatch table  a computed transfer through a computed-jump table (prog386 chain): the
                  index from d7 (move.l d7,d6 to the bhi), the lea of the table (CJ_), the
                  entry's load (movea.l (0,a0,d6.l*4),a0), the jsr (a0) or jmp (a0) and the
                  bra back to the site
  host call       jsr/bsr to generated code and rts (the guest's call and ret)
  runtime call    jsr to the runtime (the callee's own time is in the report's
                  runtime/platform class)
  work            the rest: the guest's own operations as lowered
Shares are of the window's total cycle units (all classes of tools/profile_report.py), and
of generated code. --swaps adds the census of step 16d: the byte swaps' cycles by their use,
each swap run (the ror and swap instructions in a row) keyed by the instruction before it
and the one after it in the generated code, registers and numbers generalised (a load then
a swap is the long read from memory; a swap then a store, the write; a swap between two
ALU instructions, a value passed through). Written for this project.
"""
import argparse
import hashlib
from collections import Counter
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import profile_report as P                                   # noqa: E402

SYM = re.compile(r"^([0-9a-f]{8}) <([^>]+)>:$")
TARGET = re.compile(r"^([0-9a-f]+) <([^>]+)>$")
LINK = re.compile(r"^R_[0-9A-F]{5}_\d+_\d+$")       # a chain's next link: R_xxxxx_k_j
FLAG_NAMES = ("G_FL", "G_PF", "G_AF", "G_DF", "G_IF", "G_TF", "G_FX")


def equates(gen):
    out = {}
    for line in Path(gen).read_text().splitlines()[:200]:
        m = re.match(r"^(G_\w+)\s+equ\s+(-?\d+)$", line)
        if m:
            out[m.group(1)] = int(m.group(2))
    missing = [n for n in FLAG_NAMES + ("G_IRQ",) if n not in out]
    if missing:
        raise SystemExit(f"{gen}: no equates for {' '.join(missing)}")
    return out


def disassemble(objdump, elf):
    """addr -> (mnemonic, operands, symbol) for the generated code (R_ labels) of .text."""
    text = subprocess.run([objdump, "-d", "--no-show-raw-insn", "-j", ".text", elf],
                          capture_output=True, text=True, check=True).stdout
    out, sym = {}, None
    insn = re.compile(r"^\s*([0-9a-f]+):\t(\S+)\s*(.*)$")
    for line in text.splitlines():
        m = SYM.match(line)
        if m:
            sym = m.group(2)
            continue
        m = insn.match(line)
        if m and sym and sym.startswith("R_"):
            out[int(m.group(1), 16)] = (m.group(2), m.group(3).strip(), sym)
    if not out:
        raise SystemExit(f"no generated code (R_ labels) in {elf}")
    return out


def classify(code, eq):
    flag_ops = {f"{eq[n]}(a6)" for n in FLAG_NAMES}
    irq_op = f"{eq['G_IRQ']}(a6)"
    addrs = sorted(code)
    nxt = {a: b for a, b in zip(addrs, addrs[1:])}
    cls = {}
    for k, a in enumerate(addrs):           # the table dispatches first (prog386 chain)
        mn, ops, _ = code[a]
        # the entry's load (objdump names the table's address by any label it holds)
        if mn == "movea.l" and ops == "(0,a0,d6.l:4),a0" and k and code[addrs[k - 1]][0] == "lea":
            j = k
            while j > 0 and code[addrs[j]][:2] != ("move.l", "d7,d6"):
                j -= 1
            for x in addrs[j:k + 2]:
                cls[x] = "dispatch table"
            after = addrs[k + 2] if k + 2 < len(addrs) else None
            if after is not None and code[after][0].startswith("bra") and "_back>" in code[after][1]:
                cls[after] = "dispatch table"
    for a in addrs:
        mn, ops, _ = code[a]
        b = nxt.get(a)
        after = code.get(b, ("", "", ""))
        tgt = TARGET.match(ops)
        if mn == "tst.b" and ops == irq_op:
            cls[a] = "poll check"
            if b is not None and after[0].startswith("beq"):
                cls[b] = "poll check"
        elif a in cls:
            continue
        elif mn.startswith("jsr") and "<rt_poll>" in ops:
            cls[a] = "poll call"
        elif mn == "move.l" and ops.endswith(",d7") and after[0].startswith("jsr") and "<rt_poll>" in after[1]:
            cls[a] = "poll call"
        elif any(op in ops for op in flag_ops) or "ccr" in ops or "(sp)" in ops or "-(sp)" in ops:
            cls[a] = "flags image"
        elif (mn in ("ror.w", "rol.w") and ops.startswith("#8,")) or mn == "swap":
            cls[a] = "byte swap"
        elif mn.startswith("bra") and tgt and int(tgt.group(1), 16) == b:
            cls[a] = "branch to next"
        elif mn == "cmp.l" and re.match(r"^#-?\d+,d7$", ops) and after[0].startswith("bne") \
                and (TARGET.match(after[1]) and LINK.match(TARGET.match(after[1]).group(2))):
            cls[a] = cls[b] = "dispatch chain"
        elif mn.startswith("bra") and tgt and tgt.group(2).endswith("_back"):
            cls[a] = "dispatch chain"
        elif mn.startswith("bne") and "<rt_ret_mismatch>" in ops:
            cls[a] = "return check"
        elif mn == "cmp.l" and ops.endswith(",d7") and after[0].startswith("bne") and "<rt_ret_mismatch>" in after[1]:
            cls[a] = "return check"
        elif mn in ("rts",) or ((mn.startswith("jsr") or mn.startswith("bsr")) and tgt and tgt.group(2).startswith("R_")):
            cls[a] = "host call"
        elif mn.startswith("jsr") or mn.startswith("bsr"):
            cls[a] = "runtime call"
        else:
            cls[a] = "work"
    return cls


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("capture", type=Path, nargs="+")
    ap.add_argument("elf")
    ap.add_argument("--objdump", default="m68k-amiga-elf-objdump")
    ap.add_argument("--gen", type=Path, default=P.DEFAULT_GEN)
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--swaps", action="store_true", help="the byte swaps' census by use (16d)")
    args = ap.parse_args()
    hunks = P.elf_hunks(args.objdump, args.elf)
    code_hunks = {k: (size, vma) for k, (_, size, vma, c) in enumerate(hunks) if c and k}
    elf_sha = hashlib.sha256(Path(args.elf).read_bytes()).hexdigest()
    cycles, total = Counter(), 0
    for p in args.capture:
        prof = (P.load_summary(p, elf_sha) if p.suffix == ".npz"
                else P.reduce_fields(P.decode(p, code_hunks)))
        for c, _, uniq, cyc, _ in prof["fields"]:
            total += c
            for u, v in zip(uniq.tolist(), cyc.tolist()):
                cycles[u] += v
    code = disassemble(args.objdump, args.elf)
    cls = classify(code, equates(args.gen))
    by_cls, by_block = Counter(), {}
    for pc, c in cycles.items():
        k = cls.get(pc)
        if k is None:
            continue                      # not generated code: the report's other classes
        by_cls[k] += c
        blk = code[pc][2].split("_")[1] if "_" in code[pc][2] else code[pc][2]
        by_block.setdefault(blk, Counter())[k] += c
    gen = sum(by_cls.values())
    if not gen:
        raise SystemExit("no generated code executed in the window")
    print(f"{len(args.capture)} input(s); window {total:,} cycle units; generated code "
          f"{gen:,} ({100 * gen / total:.2f}%)")
    print("\n## Generated code by lowering class (share of the window / of generated code)")
    for k, c in by_cls.most_common():
        print(f"{100 * c / total:6.2f}%  {100 * c / gen:6.2f}%  {k}")
    overhead = ("dispatch chain", "dispatch table", "flags image", "byte swap", "branch to next", "poll check",
                "return check")
    print(f"\n## Blocks by overhead ({', '.join(overhead)}; share of the window; top {args.top})")
    rank = sorted(by_block.items(), key=lambda kv: -sum(kv[1][k] for k in overhead))
    for blk, cnt in rank[:args.top]:
        o = sum(cnt[k] for k in overhead)
        parts = ", ".join(f"{k} {100 * cnt[k] / total:.2f}" for k in overhead if cnt[k])
        print(f"{100 * o / total:6.2f}%  root+{blk}  of {100 * sum(cnt.values()) / total:.2f}%: {parts}")
    if args.swaps:
        census(code, cls, cycles, total, args.top)
    return 0


def shape(insn):
    mn, ops, _ = insn
    ops = re.sub(r"\b[0-9a-f]+ <[^>]+>", "L", ops)
    ops = re.sub(r"#-?(\$)?[0-9a-fA-F]+", "#n", ops)
    ops = re.sub(r"-?\b\d+\(", "n(", ops)
    ops = re.sub(r"\bd[0-7]\b", "d", ops)
    ops = re.sub(r"\ba[0-6]\b", "a", ops)
    return f"{mn} {ops}".strip()


def census(code, cls, cycles, total, top):
    """Byte-swap cycles by (the instruction before the run, the one after it)."""
    addrs = sorted(code)
    by_use, runs, site = Counter(), Counter(), {}
    k = 0
    while k < len(addrs):
        if cls.get(addrs[k]) != "byte swap":
            k += 1
            continue
        j = k
        while j < len(addrs) and cls.get(addrs[j]) == "byte swap" and code[addrs[j]][2] == code[addrs[k]][2]:
            j += 1
        c = sum(cycles.get(a, 0) for a in addrs[k:j])
        if c:
            before = shape(code[addrs[k - 1]]) if k else ""
            after = shape(code[addrs[j]]) if j < len(addrs) else ""
            by_use[(before, after)] += c
            runs[(before, after)] += 1
            if c > site.get((before, after), ("", 0))[1]:
                site[(before, after)] = (code[addrs[k]][2], c)
        k = j
    swap = sum(by_use.values())
    print(f"\n## Byte swaps by use (16d; {100 * swap / total:.2f}% of the window; top {top}: "
          f"share of the window, sites executed, before | after, the costliest site)")
    for (b, a), c in by_use.most_common(top):
        print(f"{100 * c / total:6.2f}%  {runs[(b, a)]:5}  {b}  |  {a}  {site[(b, a)][0]}")


if __name__ == "__main__":
    sys.exit(main())
