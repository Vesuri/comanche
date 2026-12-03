#!/usr/bin/env python3
"""Gate 5's, the DOS loader's and the device models' plants: each builds the host image with one runtime
defect (`-DPLANT_<name>`, the Makefile's H386 and PLANT386) and runs tests/host386.py on
the milestone that must catch it (with --boot for the loader's). A plant in lower case
plants the harness instead: own_bda treats the BIOS data area as DOSBox-X's own, and the
read watch must catch the game reading it. A plant counts as caught only when the run reports HOST386 FAIL with the
expected kind of problem; a pass, a harness error or another failure is a miss.

Written for this project (gate 5, docs/phases.md).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# name, what it breaks, milestone, a word the failure must carry, harness arguments;
# a name in lower case is a harness plant (no build)
BOOT = ["--boot"]
PLANTS = [
    ("INT21_SAVE", "DOS's INT 21h register save below SP (dos386.c save_registers)", "m01-boot", "RAM", []),
    ("CLOSE_COUNT", "the close's AL, the SFT reference count (dos386.c close_inherited)", "m02-logo", "ax ", []),
    ("IRQ_LATE", "an interrupt one poll visit late (replay386.c replay_irq)", "m02-logo", "", []),
    ("MAP_MASK", "the sequencer's map mask ignored (vga386.c vga_wr)", "m02-logo", "VRAM", []),
    ("OUT_MASK", "a map mask write lost on rt_out16's own direct path (entry386.s rt_out16)", "m02-logo",
     "VRAM", []),
    ("DAC", "a DAC entry cut to 5 bits (vga386.c)", "m02-logo", "DAC", []),
    ("NO_FLAG_MASK", "no stale FLAGS bits recorded (machine386.c flag_mask)", "m04-attract-external",
     "RAM", []),
    ("LIVE_FLAG_PUSHED", "a live status flag inverted in a delivered frame (machine386.c rt_poll_c)",
     "m04-attract-external", "", []),
    # m02-logo's single stosw takes rt_vga_st16's own path since 16p, and every movs at a
    # VGA site rt_vga_string's since 16n: string_fast's plain form (a stos) is first reached,
    # and its EDI step first read, in the pilot selector
    ("FAST_PLAIN", "plane 3 dropped by the direct write in mode 0 (vga386.c fast_wr, string_fast)", "m07-pilots",
     "VRAM", []),
    # write mode 1 outside a movs from the window (fast_wr's and string_fast's latch form)
    # is reached by no milestone since 16n's string_from_vga (MEASURED: a stop in both, the
    # 26 milestones pass), so it has no plant: the latched copy's is FROM_VGA_LATCH
    ("FAST_STRING", "EDI one element short after a direct string op (vga386.c string_fast)",
     "m07-pilots", "", []),
    # a byte store into one plane is inline since 16x (translator/lower386.py vga_st8):
    # rt_vga_st8's direct path (several planes) is first reached, of the milestones, in the
    # pilot selector, and the inline path with several planes (ST_ONE) in the attract
    # cockpit (MEASURED: both pass m02-m04)
    ("VGA_ST8", "plane 3 dropped by a byte store's own direct path (entry386.s rt_vga_st8)",
     "m07-pilots", "m07-pilots-0", []),
    ("ST_ONE", "several planes enabled taken as the lowest one by the inline byte store (vga386.c vga_st_tab)",
     "m05-attract-cockpit", "m05-attract-cockpit-0", []),
    ("VGA_ST16", "plane 3 dropped by a word store's own direct path (entry386.s rt_vga_st16)",
     "m04-attract-external", "m04-attract-external-0", []),
    ("VGA_STRING", "plane 3 dropped by a movs's own direct path (entry386.s rt_vga_string)",
     "m03-title", "VRAM", []),
    ("VGA_STRING_EDI", "EDI one byte short after a movs's own direct path (entry386.s rt_vga_string)",
     "m05-attract-cockpit", "", []),
    # the title's end and the demo's load: the console's latched copy between pages, and
    # its planes read into memory by movsd
    ("FROM_VGA_LATCH", "the latched copy one byte on in its source (vga386.c string_from_vga)",
     "m04-attract-external", "m04-attract-external-0", []),
    ("FROM_VGA", "the next plane's bytes from a movs out of the window (vga386.c string_from_vga)",
     "m04-attract-external", "m04-attract-external-0", []),
    # the highlight's byte loads are its twins' since 16l (src/hle386/highlight0.s): the
    # direct path's first reads a snapshot shows are the about screen's (MEASURED: missed on
    # m07-pilots, m08-main-menu and m09-briefing, caught on m23-about)
    ("VGA_LD8", "plane 0's byte for every read map from a byte load's own direct path (entry386.s rt_vga_ld8)",
     "m23-about", "m23-about", []),
    ("UNWIND", "no unwind of a dropped return address (entry386.s rt_ret_mismatch)", "m04-attract-external",
     "rt_ret_mismatch", []),
    ("INT_DEAD", "an int's dead status flags not masked in its frame and records (machine386.c rt_int_c)",
     "m02-logo", "svc 21", []),
    ("NARROW_ENTRY", "the dispatcher enters a narrowed ret's region (machine386.c leader)", "m02-logo",
     "entered a narrowed region", []),
    ("UNWIND_FLAGS", "the unwinding past a narrowed ret not checked (entry386.s rt_ret_mismatch)",
     "m02-logo", "not checked", []),
    ("LOAD_BP", "the stub's bit buffer left one bit off (load386.c unpack)", "m01-boot", "ebp", BOOT),
    ("LOAD_RELOC", "the first relocation not applied (load386.c exec_root)", "m01-boot", "RAM", BOOT),
    ("LOAD_STACK", "the stub's return offset not pushed (load386.c exec_root)", "m01-boot", "RAM", BOOT),
    ("LOAD_MCB", "the shell's second MCB not written (load386.c rt386_load)", "m01-boot", "RAM", BOOT),
    ("PIT_BYTES", "the reference's PIT channel 2 pair read hi first (devices386.c dev_pit2_reference)",
     "m02-logo", "mode-3 count", []),
    ("P61_GATE", "port 61h's gate bit not kept (devices386.c dev_out)", "m02-logo", "timed bits", []),
    ("DSP_RESET", "00h for the AAh after the DSP's reset (devices386.c dev_out)", "m02-logo", "timed bits", []),
    ("SB_BLOCK", "the DSP's 14h block never started (devices386.c dsp_play)", "m02-logo", "IRQ 7", []),
    ("OPL_TIMER", "the OPL's timer 1 never runs out (devices386.c opl_data)", "m02-logo", "timed bits", []),
    ("own_bda", "the BIOS data area treated as DOSBox-X's own (the --boot read watch)", "m01-boot",
     "own byte", BOOT + ["--own-extra", "400-4FF"]),
    ("KBD_BREAK", "every port 60h byte of the reference read as a break (ports386.c port_in)",
     "m07-pilots", "", []),
    ("GAMEPORT_AXIS", "joystick A's X one-shot in every 201h byte of the reference ended (ports386.c port_in)",
     "m13-joystick", "", []),
    ("WRITE_SHORT", "a file write one byte short, its count still reported (dos386.c dos_write)",
     "m18-abort", "COMANCHE.NAM: 1449 bytes", []),
    ("EXIT_CODE", "the game's exit to DOS taken for a runtime stop (dos386.c dos_int21 4Ch)",
     "m19-exit", "not the game's exit", []),
    ("PRINT_FRAME", "DOS's console leaves no INT 10h frame on the caller's stack (dos386.c dos_int21 09h)",
     "m19-exit", "m19-exit-0", []),
    ("TEXT_ROWS", "mode 3's BIOS data keeps mode 12h's 30 rows (dos386.c bios_int10)",
     "m19-exit", "m19-exit-0", []),
    ("XMS_A20", "the XMS local enable count lost, so the exit's local disable fails (dos386.c xms_call 06h)",
     "m19-exit", "bx 0082", []),
    ("anchor", "the first snapshot after the keys counted from the last key's make code",
     "m08-main-menu", "m08-main-menu-1", ["--plant-anchor"]),
]


def main() -> int:
    only = set(sys.argv[1:])                # names: run only these plants (a probe, not the gate)
    missed, ran = [], 0
    for name, what, ms, word, extra in PLANTS:
        if only and name not in only:
            continue
        ran += 1
        out = REPO / "build/host386-plant" / name.lower()
        if name.isupper():
            b = subprocess.run(["make", "-s", f"H386={out}", f"PLANT386=-DPLANT_{name}",
                                f"{out}/comanche386.elf"], cwd=REPO, capture_output=True, text=True)
            if b.returncode:
                print(b.stdout + b.stderr)
                print(f"plant {name}: the build failed")
                missed.append(name)
                continue
        else:
            out = REPO / "build/host386"         # the clean image, a planted harness
        r = subprocess.run([sys.executable, str(REPO / "tests/host386.py"), ms, "--elf",
                            str(out / "comanche386.elf"), *extra], capture_output=True, text=True)
        last = [x for x in r.stdout.splitlines() if x.startswith("HOST386 ")]
        verdict = last[-1] if last else "(no verdict)"
        caught = verdict.startswith("HOST386 FAIL") and "harness error" not in verdict and \
            word in r.stdout
        print(f"plant {name} ({what}) on {ms}: {'caught' if caught else 'MISSED'}: {verdict[:160]}",
              flush=True)
        if not caught:
            missed.append(name)
    print(f"host386 sabotage: {ran - len(missed)} of {ran} caught")
    if missed:
        print("SABOTAGE FAIL host386: missed " + ", ".join(missed))
        return 1
    print("SABOTAGE PASS host386")
    return 0


if __name__ == "__main__":
    sys.exit(main())
