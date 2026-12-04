#!/usr/bin/env python3
"""Planted defects for the program-block differential (tests/m68k_prog386.py): each must be
caught (gate 4). Written for this project after X-Wing's tests/m68k_sabotage.py program
plants.

Block plants change the program generator (translator/prog386.py) or the lowering in the
worker, then run every block from one random state; a plant passes unnoticed if
there is no mismatch. Audit plants change the program and must make its audit
(prog386.audit: tests/audit386.csv, the poll points, the dispatcher sites, the coverage)
fail. The unplanted run and audit must be clean first. Exit 1 if any plant passes.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import m68k_prog386 as T  # noqa: E402
from translator import decode as D, lower386 as L, prog386 as P  # noqa: E402


def unknown_reads_nothing():
    """An unknown successor reads no flag (liveness)."""
    real = P.Program.successors

    def successors(self, b):
        real(self, b)
        b.unknown = False
    P.Program.successors = successors


def first_successor_only():
    """A block's live-out is its first successor's live-in only (liveness)."""
    real = P.Program.successors

    def successors(self, b):
        real(self, b)
        b.succ = b.succ[:1]
    P.Program.successors = successors


def poll_live_dropped():
    """A poll point's own live flags dropped (liveness)."""
    real = P.Program.block_live_in

    def block_live_in(self, b, live_out):
        return set() if b.off in self.polls else real(self, b, live_out)
    P.Program.block_live_in = block_live_in


def chain_inverted():
    """An indirect jump's traced-target compare takes the wrong sense."""
    real = P.ProgramExits.chain

    def chain(self, lw, op):
        return [x.replace("beq ", "bne ") for x in real(self, lw, op)]
    P.ProgramExits.chain = chain


def table_shifted():
    """A computed-jump table's entries one entry off (each the next entry's block)."""
    real = P.Program.table_lines

    def table_lines(self, base):
        out = real(self, base)
        return out[:1] + out[2:] + out[1:2]
    P.Program.table_lines = table_lines


def stack_test_inverted():
    """16-bit code's entry picks the other stack size's version."""
    real = P.Program.entry

    def entry(self, b, stats):
        return [x.replace("\tbne R_", "\tbeq R_") for x in real(self, b, stats)]
    P.Program.entry = entry


def no_guard():
    """32-bit code entered from outside without the stack size guard."""
    real = P.Program.entry

    def entry(self, b, stats):
        out = real(self, b, stats)
        if b.off in self.guarded:
            out = [x for x in out if "G_SSZ" not in x and "_s16" not in x]
        return out
    P.Program.entry = entry


def branch_to_fall_through():
    """A conditional branch taken to the block after it instead of its target."""
    def branch(self, lw, target):
        off = self.p.site(lw.i) + lw.i.size
        return P.label(off) if off in self.p.blocks else None
    P.ProgramExits.branch = branch


def far_target_off_by_one():
    """A static far transfer goes to the leader after its target."""
    real = P.Program.far_target

    def far_target(self, off):
        t = real(self, off)
        if t is None:
            return None
        later = [x for x in sorted(self.blocks) if x > t] if hasattr(self, "blocks") else []
        return later[0] if later else t
    P.Program.far_target = far_target


def fused_flags_not_stored():
    """A setter fused with its branch stores none of its live flags."""
    real = L.Lowering.store_ccr

    def store_ccr(self, flags, defined):
        if self.c.label.startswith("R_") and self.i.op in ("cmp", "test", "sub", "and"):
            return
        real(self, flags, defined)
    L.Lowering.store_ccr = store_ccr


def df_trap_dropped():
    """A POPF or IRET whose image sets DF runs on (the DF-0 contract's trap site)."""
    real = L.Lowering.e

    def e(self, line):
        if line != "btst #10,d7":
            real(self, line)
    L.Lowering.e = e


def vga_stos_backward():
    """A single stos at a VGA site steps EDI backward with DF 0 (Lowering.vga_stos_one, 16p)."""
    real = L.Lowering.step_idx

    def step_idx(self, areg, step, aw):
        if self.c.vga and self.i.op == "stos":
            step = -step
        real(self, areg, step, aw)
    L.Lowering.step_idx = step_idx


def vga_st8_past():
    """A VGA site's inline byte store lands one byte past its address (Lowering.vga_st8, 16x)."""
    real = L.Lowering.e

    def e(self, line):
        if self.c.vga and line.startswith("move.b ") and line.endswith(",(a0,d6.l)"):
            line = line.replace(",(a0,d6.l)", ",(1,a0,d6.l)")
        elif self.c.vga and line.startswith("move.b ") and line.endswith(",(a0,d7.l)"):
            line = line.replace(",(a0,d7.l)", ",(1,a0,d7.l)")
        real(self, line)
    L.Lowering.e = e


PLANTS = [unknown_reads_nothing, first_successor_only, poll_live_dropped, chain_inverted, table_shifted,
          stack_test_inverted, no_guard, branch_to_fall_through, far_target_off_by_one,
          fused_flags_not_stored, df_trap_dropped, vga_stos_backward, vga_st8_past]


# -- the audit's plants (translator/prog386.audit must fail) -------------------------------

def audit_fails(change) -> bool:
    import contextlib
    import io
    prog = P.Program()
    change(prog)
    text, stats = prog.generate()
    with contextlib.redirect_stdout(io.StringIO()):
        return P.audit(prog, stats, text) > 0


def drop_poll(prog):
    """A poll point without its check."""
    prog.polls = set(prog.polls)
    prog.polls.discard(min(prog.polls))


def extra_spill(prog):
    """One more stack temporary than recorded."""
    real = P.Program.lower_block

    def lower_block(self, b, ver, stats):
        lines, cold = real(self, b, ver, stats)
        if b.off == min(self.blocks) and ver in ("", "w"):
            lines = [lines[0], "\tmove.l d0,-(a7)", "\tmove.l (a7)+,d0"] + lines[1:]
        return lines, cold
    prog.lower_block = lower_block.__get__(prog)


def narrow_push_sites_lost(prog):
    """The narrowed rets without their push calls' return sites (step 16f)."""
    pushed = set(prog.push_calls.values())
    for r in prog.ret_sites:
        prog.ret_sites[r] = [x for x in prog.ret_sites[r] if x not in pushed]


def lose_trace_entry(prog):
    """An executed start left outside the program."""
    x = min(prog.trace_entries)
    prog.entries.discard(x)
    prog.trace_entries.discard(x)
    prog.build_blocks()
    prog.liveness()


def stray_dispatch(prog):
    """A dispatcher exit at a site the map does not hold as indirect."""
    site = min(o for o, i in prog.insn.items() if i.op == "jmp" and o not in prog.indirect
               and o in {b.offs[-1] for b in prog.blocks.values()})
    i = prog.insn[site]
    prog.insn[site] = type(i)(**{**i.__dict__, "operands": (D.Reg("eax" if i.bits == 32 else "ax"),)})
    prog.build_blocks()
    prog.liveness()


def twin_poll_kept(prog):
    """A native twin's row without one of its region's poll points among its exits (16h)."""
    r = prog.twins[0]
    first, last = int(r["first"], 16), int(r["last"], 16)
    x = min(p for p in prog.polls if first <= p <= last)
    prog.twins[0] = {**r, "exits": " ".join(e for e in r["exits"].split() if int(e, 16) != x)}


def twin_entry_outside(prog):
    """A native twin's entry at a leader outside its region (16h)."""
    r = prog.twins[0]
    x = min(b for b in prog.blocks if b > int(r["last"], 16) and prog.blocks[b].mode == "pm32")
    prog.twins[0] = {**r, "entries": r["entries"] + f" {x:05X}"}


def lose_table_entry(prog):
    """An untraced entry of the renderer's computed-jump table left without a block."""
    x = min(prog.table_entries - prog.executed)
    prog.table_entries = prog.table_entries - {x}
    prog.build_blocks()
    prog.liveness()


def lose_resume(prog):
    """An unexecuted resume point past an inline name (a mission's load) left without a block."""
    x = min(prog.resumes - prog.executed)
    prog.resumes = prog.resumes - {x}
    prog.build_blocks()
    prog.liveness()


def lose_stored_pointer(prog):
    """An unexecuted object handler stored as an immediate left without a block."""
    # one that is a leader only by its store (1E360h is one for other reasons too)
    for x in sorted(prog.stored - prog.executed):
        prog.stored = prog.stored - {x}
        prog.build_blocks()
        if x not in prog.blocks:
            break
        prog.stored = prog.stored | {x}
    prog.liveness()


def lose_register_constant(prog):
    """An unexecuted constant of an indirect call (a damaged cockpit screen's routine, (root, 8F00h)) left without a block."""
    x = min(prog.consts - prog.executed)
    prog.consts = prog.consts - {x}
    prog.build_blocks()
    prog.liveness()


AUDIT_PLANTS = [narrow_push_sites_lost, drop_poll, extra_spill, lose_trace_entry, stray_dispatch, twin_poll_kept, twin_entry_outside,
                lose_table_entry,
                lose_resume, lose_stored_pointer, lose_register_constant]


def main() -> int:
    total, bad, *_ = T.run(1, 1)
    if bad or not total:
        print(f"SABOTAGE-PROG386 FAIL: the unplanted run has {len(bad)} mismatches of {total} cases")
        return 1
    missed = []
    for plant in PLANTS:
        n, bad, *_ = T.run(1, 1, plant)
        print(f"{'caught' if bad else 'MISSED'}: {plant.__doc__} ({len(bad)} of {n} cases)", flush=True)
        if not bad:
            missed.append(plant.__name__)
    import contextlib
    import io
    clean = P.Program()
    text, stats = clean.generate()
    with contextlib.redirect_stdout(io.StringIO()):
        if P.audit(clean, stats, text):
            print("SABOTAGE-PROG386 FAIL: the unplanted audit fails")
            return 1
    for plant in AUDIT_PLANTS:
        failed = audit_fails(plant)
        print(f"{'caught' if failed else 'MISSED'}: audit: {plant.__doc__}", flush=True)
        if not failed:
            missed.append(plant.__name__)
    if missed:
        print("SABOTAGE-PROG386 FAIL: not caught:", ", ".join(missed))
        return 1
    print(f"SABOTAGE-PROG386 PASS: {len(PLANTS)} block plants ({total} cases per run) and "
          f"{len(AUDIT_PLANTS)} audit plants caught")
    return 0


if __name__ == "__main__":
    sys.exit(main())
