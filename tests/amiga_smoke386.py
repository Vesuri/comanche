#!/usr/bin/env python3
"""The A1200 image's smoke on the 68030 model (make smoke): the image (amiga/Makefile:
Comanche.cpp's takeover, src/platform/amiga/platform386.c, src/runtime386 built live,
build/gen/root386.s) boots from the Shell, takes the machine over and runs the game
with nothing replayed. A gdb fixture captures each frame the display shows (at
amiga_display_shown: the bitplanes and the colour table the copper loads) until
--captures frames or --fields fields (by default 150 after the key; the captures by
default as many as the fields, as the display shows at most one new frame a field, so
the fields end the run). The run passes when:
- the takeover ran at least 100 fields, with no runtime stop and no hand-back (the game
  never exits by itself);
- the screen is the game's 320x240: both copper lists open a 240-line display window
  (DIWSTRT, DIWSTOP and DIWHIGH), the game's 240 rows (CRTC 09h = 41h over mode 12h's
  480 lines, MEASURED in the reference's port log; the logo has 187 pixels of text in
  rows 231-238);
- one shown frame equals the reference's m02-logo frame (the NovaLogic logo): every
  pixel of the 240 rows of the snapshot's displayed page (tools/snap_png.py's unchained layout, at the
  start addresses the game's page flips write: 0001h and 7D01h, both pages holding the
  logo there, MEASURED) and every colour of its DAC, at the copper's 8 bits
  (Comanche.cpp buildPalette);
- a key reaches the game: at field KEY_AT the image presses Enter through Input.cpp's
  path (the Shell argument KEYAT, platform386.c test_key; released 5 fields later; the
  debugger's writes do not reach the model), and by the end both
  events are in the keyboard controller's model (rt_kbd_head, none dropped) and both
  bytes were taken as IRQ1 (rt_irq_taken[1]).
- the joystick reaches the game: at field JOY_AT the image holds joystick A's button 1
  for 5 fields through Input.cpp's joystick (the Shell argument JOYAT, platform386.c
  test_joy), and by the end the platform passed both changes to the gameport's model
  (amiga386_joy_events) and the game's IRQ0 handler, which reads 201h every tick, counted
  the press: its button 1 edge counter (root, 19E82h in the protected-mode segment,
  (root, 03595h)) is 1. The segment's base is the reference snapshot's.
- the sound plays: the game's OPL writes keyed notes on (rt_opl_keyon), the FM re-hoster
  ran on at least 100 fields (Audio.cpp's field task) and restarted Paula voices for
  them, and the digital channels were read at two DSP blocks or more (pcm386.c) and a
  voice started on a channel from its bank's Chip copy (pcm_paula.c; the title's
  rotor). Their latches and voices given back are printed (the order is
  tests/test_pcm_paula.py's).
- the sound plays through the I/O windows (Comanche.cpp beginIO, X-Wing's 00183a9): the
  windows spanned fields, and their vertical blank server ran the sound's field work
  (Audio::service) in at least half of them (each such field runs it, a window's last
  one possibly not; MEASURED: 79 windows, 15 fields, the work in 15).
- the sprites stay blank: at the end sprite DMA is off (DMACONR; the OS turns it on in
  the I/O windows, which run before the end) and both copper lists load all eight sprite
  pointers with Comanche.cpp's blank sprite, whose control words are zero.
The pixels come from generated code and the VGA model; the comparison is with the
original under the reference emulator. Written for this project after Wing Commander
2's amiga/diag_smoke.gdb and tests/display_audit.py (manifest/references.tsv).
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
import host386 as H  # noqa: E402

REPO = H.REPO
AMIGA = REPO / "amiga"
IMAGE = AMIGA / "out/Comanche"
OUT = REPO / "tmp/amiga-smoke386"
MILESTONE = "m02-logo"
KEY_AT = 700                # the field at which Enter is pressed: in the title's flight, its
                            # rotor on a digital channel (the logo matched at 26); it leaves
                            # the title for the menus' still, the channel silenced
JOY_AT = 60                 # the field at which joystick A's button 1 is held, for 5 fields
JOY_EDGES = 0x19E82         # the IRQ0 handler's button 1 edge counter, (root, 03595h)
WIDTH, STRIDE, ROWS = 320, 82, 240
LINES_LATE = 79             # a quarter of a PAL field: the copper's interrupts are that far apart
COPPER_HEAD = 48            # the copper words read back: past the sprite pointers, short of the palette
DMAF_SPRITE = 0x20


def sprite_problems(log: str) -> list[str]:
    """The sprites' verdict from the fixture's COM_SMOKE_SPRITES and COM_SMOKE_COPPER lines."""
    m = re.search(r"^COM_SMOKE_SPRITES dmacon=([0-9a-f]+) null=([0-9a-f]+) words=([0-9a-f]+)", log, re.M)
    lists = re.findall(r"^COM_SMOKE_COPPER (\d) ((?:[0-9a-f]{8} ?)+)", log, re.M)
    if not m or len(lists) != 2:
        return ["the sprites: no read-back"]
    dmacon, null, words = int(m.group(1), 16), int(m.group(2), 16), int(m.group(3), 16)
    problems = []
    if dmacon & DMAF_SPRITE:
        problems.append(f"sprite DMA on (DMACONR {dmacon:04x})")
    if not null or words:
        problems.append(f"the blank sprite at {null:08x} holds {words:032x}")
    for b, text in lists:
        ptr = {}
        for w in (int(x, 16) for x in text.split()):
            reg, val = w >> 16, w & 0xffff
            if not reg & 1 and 0x120 <= reg <= 0x13e:   # a MOVE to SPRxPTH/L
                ptr[reg] = val
        got = [(ptr.get(0x120 + 4 * n, -1) << 16) | ptr.get(0x122 + 4 * n, -1) for n in range(8)]
        bad = [n for n in range(8) if got[n] != null]
        if bad:
            problems.append(f"list {b} leaves sprites {bad} off the blank sprite")
    return ["the sprites: " + ", ".join(problems)] if problems else []


def window_problems(log: str) -> list[str]:
    """The display window's lines in both copper lists (DIWSTRT, DIWSTOP, DIWHIGH's V8-V10)."""
    lists = re.findall(r"^COM_SMOKE_COPPER (\d) ((?:[0-9a-f]{8} ?)+)", log, re.M)
    problems = []
    for b, text in lists:
        regs = {w >> 16: w & 0xffff for w in (int(x, 16) for x in text.split()) if not (w >> 16) & 1}
        if not {0x08E, 0x090, 0x1E4} <= regs.keys():
            problems.append(f"list {b} sets no display window")
            continue
        top = regs[0x08E] >> 8 | (regs[0x1E4] & 7) << 8
        stop = regs[0x090] >> 8 | (regs[0x1E4] >> 8 & 7) << 8
        if stop - top != ROWS:
            problems.append(f"list {b}'s window is {stop - top} lines ({top:03X}h-{stop:03X}h)")
    return ["the screen: " + ", ".join(problems)] if problems else []


def reference_starts(ref: H.Reference) -> set[int]:
    """The start addresses the game's page flip writes (docs/feasibility.md): CRTC 0Dh's
    value at (root, 1746Ah), 0Ch's at (root, 17476h), from the reference's port log."""
    import csv
    lows, highs = set(), set()
    for r in csv.DictReader((ref.trace / "ports.csv").open()):
        if r["direction"] == "out" and int(r["port"], 16) == 0x3D5:
            {0x1746A: lows, 0x17476: highs}.get(int(r["source_offset"], 16), set()).add(int(r["value"], 16))
    if len(lows) != 1 or not highs:
        raise SystemExit(f"SMOKE386 FAIL: the reference's page flips: low bytes {lows}, high {highs}")
    low = lows.pop()
    return {h << 8 | low for h in highs}


def reference_frame() -> tuple[bytes, list[tuple[int, int, int]]]:
    ref = H.Reference(MILESTONE)
    snap = ref.trace / f"snap-{H.triggers(MILESTONE)[-1][0]}"
    vram, dac = (snap / "vram.bin").read_bytes(), (snap / "dac.bin").read_bytes()
    pages = {bytes(vram[((start + y * STRIDE + (x >> 2)) << 2) | (x & 3)]
                   for y in range(ROWS) for x in range(WIDTH)) for start in reference_starts(ref)}
    if len(pages) != 1:
        raise SystemExit(f"SMOKE386 FAIL: the reference's {MILESTONE} pages differ")
    eight = [((c & 0x3F) * 0x04104104 >> 24) & 0xFF for c in dac]
    return pages.pop(), [tuple(eight[i * 3:i * 3 + 3]) for i in range(256)]


def segment_base() -> int:
    """The protected-mode segment's base, the reference snapshot's (regs.txt ds_base)."""
    ref = H.Reference(MILESTONE)
    regs = (ref.trace / f"snap-{H.triggers(MILESTONE)[-1][0]}" / "regs.txt").read_text().split()
    return int(dict(r.split("=") for r in regs)["ds_base"], 16)


KEYONS = " + ".join(f"rt_opl_keyon[{c}]" for c in range(9))   # wrapping bytes; few by the end


def fixture(out: Path, captures: int, fields: int, edges: int) -> Path:
    text = f"""set $k = 0
set width 0
define io
  printf "COM_SMOKE_IO windows=%u fields=%u sound=%u\\n", amiga_io_windows, amiga_io_frames, amiga_audio_io_fields
end
define joystick
  printf "COM_SMOKE_JOYSTICK events=%u edges=%u\\n", amiga386_joy_events, *(unsigned char *)(amiga386_guest + {edges})
end
define sprites
  printf "COM_SMOKE_SPRITES dmacon=%04x null=%08x words=%08x%08x%08x%08x\\n", *(unsigned short *)0xdff002, amiga_null_sprite, amiga_null_sprite[0], amiga_null_sprite[1], amiga_null_sprite[2], amiga_null_sprite[3]
  set $b = 0
  while $b < 2
    set $c = Comanche::application->display->copper[$b]
    set $i = 0
    printf "COM_SMOKE_COPPER %d", $b
    while $i < {COPPER_HEAD}
      printf " %08x", $c[$i]
      set $i = $i + 1
    end
    printf "\\n"
    set $b = $b + 1
  end
end
break rt_stop
commands
  silent
  printf "COM_SMOKE_STOP %s\\n", amiga386_log
  x/s *(char **)($sp+4)
  quit 1
end
break Comanche::handBack
commands
  silent
  printf "COM_SMOKE_EARLY_EXIT amiga_frames=%u %s\\n", amiga_frames, amiga386_log
  quit 1
end
break amiga_display_shown
commands
  silent
  set $b = amiga_bitmap
  eval "dump binary memory {out}/%d-planes.bin %u %u", $k, $b.Planes[0], $b.Planes[0] + {WIDTH * ROWS}
  eval "dump binary memory {out}/%d-colours.bin %u %u", $k, &amiga_colours, &amiga_colours[770]
  printf "COM_CAPTURE %d field %u bpr %u planes %08x %08x\\n", $k, amiga_frames, $b.BytesPerRow, $b.Planes[0], $b.Planes[7]
  set $k = $k + 1
  if $k >= {captures}
    printf "COM_SMOKE_END captures amiga_frames=%u converted=%u palettes=%u keys=%u\\n", amiga_frames, amiga386_frames, amiga386_palettes, amiga386_keys
    printf "COM_SMOKE_KEYBOARD head=%u dropped=%u irq1=%u\\n", rt_kbd_head, rt_kbd_dropped, rt_irq_taken[1]
    printf "COM_SMOKE_AUDIO keyons=%u fields=%u restarts=%u blocks=%u starts=%u latches=%u releases=%u copies=%u\\n", {KEYONS}, amiga_audio_fields, po_stats.restarts, pcm_blocks, pcm_starts, pcm_latches, pcm_releases, pcm386_copies
    printf "COM_SMOKE_NOTES timed=%u late=%u untimed=%u lines=%u stale=%u scans=%u step_irqs=%u\\n", po_stats.timed, po_stats.late, po_stats.untimed, po_stats.lines_max, po_stats.stale, po_stats.scans, amiga_audio_step_irqs
    sprites
    joystick
    io
    quit 0
  end
  continue
end
break Comanche::verticalBlank if amiga_frames >= {fields}
commands
  silent
  printf "COM_SMOKE_END fields amiga_frames=%u converted=%u palettes=%u keys=%u\\n", amiga_frames, amiga386_frames, amiga386_palettes, amiga386_keys
  printf "COM_SMOKE_KEYBOARD head=%u dropped=%u irq1=%u\\n", rt_kbd_head, rt_kbd_dropped, rt_irq_taken[1]
  printf "COM_SMOKE_AUDIO keyons=%u fields=%u restarts=%u blocks=%u starts=%u latches=%u releases=%u copies=%u\\n", {KEYONS}, amiga_audio_fields, po_stats.restarts, pcm_blocks, pcm_starts, pcm_latches, pcm_releases, pcm386_copies
  printf "COM_SMOKE_NOTES timed=%u late=%u untimed=%u lines=%u stale=%u scans=%u step_irqs=%u\\n", po_stats.timed, po_stats.late, po_stats.untimed, po_stats.lines_max, po_stats.stale, po_stats.scans, amiga_audio_step_irqs
  sprites
  joystick
  io
  quit 0
end
continue
"""
    path = out / "smoke.gdb"
    path.write_text(text)
    return path


def linked(elf: Path) -> set[str]:
    """The image's symbols (the toolchain's objdump)."""
    out = subprocess.run(["bash", "-c", '. amiga/env.sh >/dev/null && m68k-amiga-elf-objdump -t "$1"', "x",
                          str(elf)], cwd=REPO, capture_output=True, text=True, check=True).stdout
    return {f[-1] for f in (line.split() for line in out.splitlines()) if len(f) >= 5 and f[0][:1] in "0123456789abcdef"}


def shown(planes: bytes, bpr: int) -> bytes:
    """Chunky pixels from 8 consecutive bitplanes (Comanche.cpp: plane k at k * 9600)."""
    size = bpr * ROWS
    out = bytearray(WIDTH * ROWS)
    for y in range(ROWS):
        for xb in range(WIDTH // 8):
            bits = [planes[k * size + y * bpr + xb] for k in range(8)]
            for b in range(8):
                out[y * WIDTH + xb * 8 + b] = sum(((bits[k] >> (7 - b)) & 1) << k for k in range(8))
    return bytes(out)


def colours(table: bytes) -> list[tuple[int, int, int]]:
    words = [int.from_bytes(table[i:i + 4], "big") for i in range(0, len(table), 4)]
    if words[0] >> 16 != 256:
        raise SystemExit("SMOKE386 FAIL: the colour table is not 256 entries")
    top = [w >> 24 for w in words[1:1 + 768]]
    return [tuple(top[i * 3:i * 3 + 3]) for i in range(256)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--captures", type=int, help="shown frames to capture (default: --fields)")
    ap.add_argument("--fields", type=int, default=KEY_AT + 150, help="fields before the run ends")
    ap.add_argument("--limit", type=float, default=3600, help="seconds for the model run")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--image", type=Path, default=IMAGE,
                    help="the image's path without .elf/.exe (a planted one: no build)")
    args = ap.parse_args()
    elf, exe = args.image.with_suffix(".elf"), args.image.with_suffix(".exe")
    if not args.no_build and args.image == IMAGE:
        r = subprocess.run(["bash", "-c", ". amiga/env.sh >/dev/null && make -s gen386 && "
                            "make -s -C amiga"], cwd=REPO, capture_output=True, text=True)
        if r.returncode:
            print(r.stdout[-2000:] + r.stderr[-2000:])
            print("SMOKE386 FAIL: the build failed")
            return 1
    want_pixels, want_colours = reference_frame()
    edges = segment_base() + JOY_EDGES
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    gdb = fixture(OUT, args.captures or args.fields, args.fields, edges)
    env = dict(os.environ)
    env.update(AMIGA_CPU="68030", COM_ELF=str(elf), COM_ARGS=f"KEYAT={KEY_AT} JOYAT={JOY_AT}")
    for k in ("AMIGA_SETUP", "FAST_KB", "FAST_MEMORY", "EXTRA_ARGS"):
        env.pop(k, None)
    t0 = time.monotonic()
    p = subprocess.Popen(["bash", str(AMIGA / "debug.sh"), "", str(gdb), str(exe)], cwd=AMIGA,
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, env=env)
    try:
        log, _ = p.communicate(timeout=args.limit)
        timed_out = False
    except subprocess.TimeoutExpired:
        # stop this project's recorded emulator (FSUAE_COMMON); gdb then loses its target
        subprocess.run(["bash", "-c", '. ./env.sh >/dev/null && . "$FSUAE_COMMON" && '
                        'fsuae_stop_previous'], cwd=AMIGA)
        log, _ = p.communicate()
        timed_out = True
    dt = time.monotonic() - t0
    (OUT / "run.log").write_text(log)
    for tag in ("COM_SMOKE_STOP", "COM_SMOKE_EARLY_EXIT"):
        m = re.search(rf"^{tag}.*$", log, re.M)
        if m:
            print(f"SMOKE386 FAIL: {m.group(0)}; {OUT / 'run.log'}")
            return 1
    end = re.search(r"^COM_SMOKE_END (\w+) amiga_frames=(\d+) converted=(\d+) palettes=(\d+) keys=(\d+)",
                    log, re.M)
    if timed_out or not end:
        print(f"SMOKE386 FAIL: no result in {dt:.0f} s; {OUT / 'run.log'}")
        return 1
    fields = int(end.group(2))
    caps = re.findall(r"^COM_CAPTURE (\d+) field (\d+) bpr (\d+)", log, re.M)
    print(f"68030 model run: {dt:.0f} s, {fields} fields, {len(caps)} frames shown "
          f"({end.group(3)} converted, {end.group(4)} palettes), ended by {end.group(1)}")
    match = None
    closest = None
    for k, field, bpr in caps:
        got = shown((OUT / f"{k}-planes.bin").read_bytes(), int(bpr))
        pal = colours((OUT / f"{k}-colours.bin").read_bytes())
        pixels = sum(a != b for a, b in zip(got, want_pixels))
        cols = sum(a != b for a, b in zip(pal, want_colours))
        if closest is None or (pixels, cols) < closest[1:]:
            closest = (k, pixels, cols, field)
        if not pixels and not cols:
            match = (k, field)
            break
    problems = []
    kb = re.search(r"^COM_SMOKE_KEYBOARD head=(\d+) dropped=(\d+) irq1=(\d+)", log, re.M)
    keys = int(end.group(5))
    print(f"keyboard: {keys} key events, {kb.group(1) if kb else '?'} bytes in the controller "
          f"({kb.group(2) if kb else '?'} dropped), {kb.group(3) if kb else '?'} IRQ1 taken")
    if fields <= KEY_AT + 5 or not kb or (keys, *map(int, kb.groups())) != (2, 2, 0, 2):
        problems.append(f"the key: {keys} events, controller {kb.groups() if kb else None} "
                        f"(want 2 events, 2 bytes, 0 dropped, 2 IRQ1)")
    au = re.search(r"^COM_SMOKE_AUDIO keyons=(\d+) fields=(\d+) restarts=(\d+) blocks=(\d+) starts=(\d+) "
                   r"latches=(\d+) releases=(\d+) copies=(\d+)", log, re.M)
    if au:
        # gdb prints a symbol the linker dropped (a planted image's dead counter) as garbage:
        # such a counter is 0
        names = ["rt_opl_keyon", "amiga_audio_fields", "po_stats", "pcm_blocks", "pcm_starts",
                 "pcm_latches", "pcm_releases", "pcm386_copies"]
        have = linked(elf)
        keyons, fm_fields, restarts, blocks, starts, latches, releases, copies = (
            int(v) if n in have else 0 for n, v in zip(names, au.groups()))
        print(f"sound: {keyons} OPL key-ons, the re-hoster {fm_fields} fields and {restarts} restarts; "
              f"the digital channels read at {blocks} DSP blocks: {starts} voice starts, {latches} latches, "
              f"{releases} voices given back, {copies} banks copied to Chip")
    if not au or not (keyons and fm_fields >= 100 and restarts and blocks >= 2 and starts and copies):
        problems.append(f"the sound: {au.groups() if au else None} (want key-ons, 100 re-hoster fields, "
                        f"restarts, the channels read at 2 blocks, a voice started from a bank's copy)")
    # The Paula backend (src/audio/paula_out.c po_stats): key-on restarts on their tick's time,
    # none late, each within a quarter field of it (LINES_LATE), from the copper's quarter-field
    # interrupts (Comanche.cpp) between the ticks.
    notes = re.search(r"^COM_SMOKE_NOTES timed=(\d+) late=(\d+) untimed=(\d+) lines=(\d+) stale=(\d+) "
                      r"scans=(\d+) step_irqs=(\d+)", log, re.M)
    timed, late, untimed, lines, stale, scans, step_irqs = map(int, notes.groups()) if notes else (0,) * 7
    if "amiga_audio_step_irqs" not in linked(elf):
        step_irqs = 0
    print(f"notes: {timed} key-on restarts on their time, {late} late, {untimed} untimed (the latest "
          f"{lines} lines after its time); {step_irqs} quarter-field interrupts, {stale} fields late, "
          f"{scans} backend scans")
    if not notes or not timed or late or lines > LINES_LATE or step_irqs < 2 * fm_fields:
        problems.append(f"the notes: {notes.groups() if notes else None} (want key-on restarts on their "
                        f"time, none late, the latest within {LINES_LATE} lines, and two quarter-field "
                        f"interrupts a field or more)")
    joy = re.search(r"^COM_SMOKE_JOYSTICK events=(\d+) edges=(\d+)", log, re.M)
    print(f"joystick: {joy.group(1) if joy else '?'} changes to the gameport, the game counted "
          f"{joy.group(2) if joy else '?'} button 1 presses")
    if fields <= JOY_AT + 5 or not joy or tuple(map(int, joy.groups())) != (2, 1):
        problems.append(f"the joystick: {joy.groups() if joy else None} (want 2 changes, 1 press counted)")
    io = re.search(r"^COM_SMOKE_IO windows=(\d+) fields=(\d+) sound=(\d+)", log, re.M)
    windows, io_fields, io_sound = map(int, io.groups()) if io else (0, 0, 0)
    if "amiga_audio_io_fields" not in linked(elf):
        io_sound = 0                    # dropped by the linker (a planted image): gdb reads garbage
    print(f"I/O windows: {windows}, {io_fields} fields in them, the sound's field work in {io_sound}")
    if not io or not io_fields or 2 * io_sound < io_fields:
        problems.append(f"the sound in I/O windows: {windows} windows, {io_fields} fields, the sound's "
                        f"field work in {io_sound} (want fields, and the work in half of them or more)")
    if fields < 100:
        problems.append(f"the takeover ran {fields} fields")
    problems += sprite_problems(log)
    problems += window_problems(log)
    if not match:
        c = (f"closest: capture {closest[0]} at field {closest[3]}, {closest[1]} pixels and "
             f"{closest[2]} colours differ" if closest else "no frame shown")
        problems.append(f"no shown frame equals the reference's {MILESTONE} frame ({c})")
    if problems:
        print("SMOKE386 FAIL: " + "; ".join(problems))
        return 1
    print(f"shown frame {match[0]} at field {match[1]} equals the reference's {MILESTONE} frame")
    print("SMOKE386 PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
