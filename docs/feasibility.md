# Feasibility

What the original does on the reference machine, measured before the owner decision
round (port plan step 5; the choices are in `docs/design.md`). Each figure names its
workload and instrument. Addresses are `(root, offset)` in COMANCHE.EXE's unpacked load
image (`docs/source-inventory.md`). All runs are under the patched DOSBox-X
(`make dos-tree`) on a fresh copy of the configured install. They live in
`ref/dosbox/runs/` and are not committed.

## The reference machine

`tools/dos_reference.py` `MACHINE`:
- a 386 normal core at a fixed 30,000 cycles/ms ("N");
- 4 MB, XMS on, EMS off;
- a Sound Blaster Pro 2 at 220h/IRQ 7/DMA 1 with its OPL at 388h.

The cycle setting is fixed here for the project, because visit counts do not transfer
across cycle settings. 2N below is 60,000.

| What | Result | Evidence |
|---|---|---|
| Install | The original `INSTALL.BAT` asks for drive C:, then disks 2, 3 and 1, extracts the archive, and starts `SOUNDSET` (left with Esc). It finishes at 203.7 s emulated, about 40 s host. | MEASURED, `make dos-install`: 97 files equal to `manifest/dos-installed.sha256` (the archive's 92 plus disk 1's five). Two independent installs gave identical hashes. `make dos-control` (disk 1 given for disk 2) fails. |
| Configure | `SOUNDSET`: Sound Blaster Compatible, port 220, IRQ 7, DMA 1, Adlib music. It writes a `COMANCHE.CFG` (`0132710000`) equal to the shipped one. Accepting every menu's highlight instead chooses MT-32 music (`0142710000`). | MEASURED, `make dos-configure`, `manifest/dos-configured.sha256` |
| Workloads | With no input, the game loops: the NovaLogic logo, the title, then attract flights in cockpit and external views. The first training mission ("Oil Tank Holiday") starts from the title after 7 key presses (`tools/dos/first-mission.script`). | MEASURED, VGA dumps of input-free and scripted runs |

## Frame time (open work 4a)

**The frame.** The page flip is at (root, 17411h–174A3h). It:
1. waits for the end of vertical retrace ((root, 17411h), polling 3DAh);
2. counts frames in [19E70h], and every 10 frames copies the counter [19E6Ch] to [19E74h];
3. writes the CRTC start address at (root, 17465h) and (root, 17471h);
4. waits for retrace to start ((root, 17482h));
5. toggles the page (7D00h apart).

No game code reads the copy [19E74h] in any milestone, flight included, so the game
does not scale motion by a measured frame rate: motion is per frame (DERIVED;
[static map](static-map.md#the-frame-counter)).

**The display.** Mode 12h timing (60 Hz), unchained 256 colours (sequencer memory mode
06h), an 82-byte line stride (328 pixels, of which 320 are visible) and 240 rows: CRTC
09h = 41h scans each row twice over mode 12h's 480 lines (MEASURED: the CRTC indices the
game writes, the reference's port log; rows 200–239 hold the picture in its snapshots).

**Instrument.** Probes at (root, 17411h), (root, 17479h) and (root, 17487h) log their
emulated ms (`pc_run.py --probes`). Work is the time from one flip's end to the next
frame's first wait. Wait is the time in the retrace poll.

| Workload | At N (30,000) | At 2N (60,000) |
|---|---|---|
| Attract flights, 10 s windows | work 26.8–30.6 ms median, a 33.4 ms frame (30 fps) | work 13.1–14.4 ms, a 16.7 ms frame (60 fps) |
| Mission start, on the ground, no input, 55 s | work 26.2 ms median, p90 29.2, max 34.4; 30 fps | work 13.4 ms median, p90 14.5, max 17.8; 60 fps |

**What the table shows.**
- The work halves when the cycles double, so a flight frame is CPU-bound. The only
  limiter is the retrace wait.
- A flight frame is 0.79–0.92 M cycles of work (MEASURED: work ms × cycles/ms, at both
  settings).
- In DOSBox-X's normal core a non-I/O instruction is about one cycle, so that is about
  0.8–0.9 M x86 instructions per frame (INFERRED).
- The attract timeline shifts with the cycle setting, so its scenes are not
  frame-locked across machines.

**Price on the Amiga (DERIVED, unmeasured for this game).**
- The siblings measured about 50 68030 cycles per translated x86 instruction
  (`docs/port-plan.md`).
- At that rate a flight frame is about 40–45 M cycles: roughly 1 frame/s on a 50 MHz
  68030, before any HLE of the renderer.
- Comanche's code is flat 32-bit, which may lower more cheaply than the siblings'
  segmented code. That is a separate question for step 12's profile.
- The owner set a 68030 minimum against this figure; step 12 measures the target.

## Where the time goes (open work 4a, 4e)

**Instrument.** A sampling profile: every 97th instruction's `(module, offset)`
(`dosbox-x-com-sample.patch`, `pc_run.py --sample`). Two workloads:
- the mission start, 40–100 s: 12.1 M samples;
- the attract loop, 20–150 s: 26.1 M samples.

Samples count instructions, not time.

**The profile is flat.** The top 64-byte regions:

| Region | Share | What |
|---|---|---|
| (root, 08840h–0887Eh) | 6.2–6.3% | an unrolled column fill: `mov [ecx], al; inc ch` (a byte store, then +256 within the 64 KB wrap of bits 8–15) |
| (root, 2642Bh–26441h) | 6.1–6.2% | a selection sort over 130 dword entries (`[ecx*4+1FCBCh]`, `[ebp*4+20AF4h]`) |
| (root, 17480h–174BFh) | 2.5–4.4% | the retrace wait |
| (root, 18B80h–18DBFh) | about 1% per 64 bytes, about 9% over the run | an unrolled column copy: `lodsb; mov [edx], al; dec dh` |
| (root, 0939Fh), (root, 09435h) | 44% of all VGA accesses | the copy of a finished frame from system memory to VGA, two planes at a time (`rep movsw`); c2p replaces it on the Amiga |

The renderer draws into a system-memory buffer of 256-byte columns, stepping with
byte-register arithmetic (`inc ch`, `dec dh`) whose wrap is part of its addressing.

**The memory-access mix**, from the sampled instructions (MEASURED; mission start / attract):

| Form | Share of instructions |
|---|---|
| no memory operand | 57.9% / 57.7% |
| byte load | 17.1% / 16.2% |
| byte store | 9.5% / 8.5% |
| dword load | 9.2% / 9.2% |
| string op | 4.9% / 5.4% |
| port I/O | 1.0% / 1.6% |
| word load or store, read-modify-write | 0.4% / 0.4% |

Addressing: 30.6% base+displacement, 4.3% indexed, 1.3% absolute.

## The target profile (step 12)

**Instrument.** `tools/perf_flight.py` on the A1200 image (`amiga/out/Comanche.exe`), on
the cycle-exact `a1200-030` with its MMU off and the FS-UAE build pinned in
`manifest/perf-tools.sha256`. It runs the attract loop with no input, marks the window
at the first page flip after 1,400 IRQ0 periods, and takes 100-field profiles (FS-UAE's
most per capture, MEASURED), each reported by `tools/profile_report.py` with the flips
((root, 17487h), once a flip) per field. The fields are emulated fields, never wall
time. All figures below are MEASURED on the image of 2026-11-27, before any change for
speed.

**Frames.** The attract scenes run for a fixed PIT time. Each one shows 2 to 3 flight
frames at 1.8–2.9 s a frame (90–146 fields), then loads the next scene for 14–23 s
(706–1,164 fields between flips).

**Scene loads** (six consecutive captures in a load): generated code takes 91–94% of
the cycles, the runtime 2–3%, at 113–245 cycle units (36 units a 68030 cycle) per guest
instruction. The guest's time goes to two loops:
- (root, 17CDBh), 10–91% of the capture: an RLE decoder (run bytes C0h and above) over
  an 8 KB buffer at 2FDF4h–31DF4h, refilled by (root, 17BE5h);
- (root, 2D2F0h) with (root, 2D419h), 15–80%: a nearest-colour search summing the
  squared R, G and B differences through tables.

Both are byte loops of compares and branches. In their generated code each compare
before a branch also materialises PF, AF and the flags image, because every poll point
may take an interrupt, which pushes the whole flags image ([translator
design](translator-design.md) D6, D8), and each `lodsb`/`stosb` tests the
direction flag: the lowering, not the work, sets their cost.

**Flight frames** (the two captures after the first flip following a load, each holding
one flip): the runtime takes 70–76%, generated code 20–26%:

| Function | Capture 0 / 1 |
|---|---|
| `vga_wr` | 38.8% / 9.9% |
| `rt_vga_string_c` | 24.1% / 23.6% |
| `vga_rd` | 0% / 22.5% |
| `window` | 4.9% / 6.9% |
| `rt_vga_string` | 3.7% / below 0.1% |
| `amiga386_field` (the planes to chunky, c2p) | 1.5% / 1.5% |

The VGA model's general path (every write mode, the latches, the map mask and the bit
mask per byte) carries the frame copy to VGA ((root, 0939Fh), (root, 09435h) above).

**The VGA model's direct path** (`src/runtime386/vga386.c`: the window's bounds, and the
game's write modes 0 and 1 and read mode 0 decided once per register write; a forward
string op into the window from outside it as one loop). The live attract loop is no
matched workload: its scenes follow the PIT clock, and tick 1,400 came at fields 1,254,
1,562, 2,087 and 7,581 in four runs. The 68030 replay is one: the same guest
instructions and the reference's interrupts at the same poll visits. `tools/perf_replay.py`
times it in the guest's own field counter (`GfxBase->VBCounter`) from `rt386_start` to
the snapshot, both revisions side by side (MEASURED):

| Replay to | Before | Direct path | Change |
|---|---|---|---|
| m02-logo (twice) | 4,164 / 4,165 fields | 4,050 / 4,054 fields | −2.7% |
| m04-attract-external | 47,298 fields | 34,503 fields | −27.1% |

**The generated code's loops** (the fall-through, the DF-0 contract, a poll point's own
live flags; [translator design](translator-design.md#comanches-back-end-p4)). The replay
is no gauge for them: it asks `rt_poll` at every poll visit to count it, which swamps a
loop's own cost (m04-attract-external: 34,384 fields, then 33,736 with the fall-through
and DF-0, then 33,634 with the poll rule; the same build's two runs differ by 0.35%).
`tools/perf_replay.py --live` times the live image instead: the fields of each of the
first calls of the RLE decoder ((root, 17784h) to its return site (root, 17794h)), the
same files in every run (MEASURED, 20 calls, whole fields):

| Revision | Fields | Longest call |
|---|---|---|
| the VGA model's direct path (`065ac9d`) | 105 | 30 |
| with the fall-through and DF-0 (`e46a19b`) | 93 (−11%) | 26 |
| with a poll point's own live flags | 79 (−25% in all) | 21 |

## The demo profile (step 16)

**Instrument.** `tools/perf_flight.py OUT --after-open COMA.RLE --captures 25` on the 0.1
release image (`amiga/out/Comanche-release.exe` with `build/amiga-release/out/Comanche.elf`,
its code unchanged since `f1870cf`), on the machine of step 12's profile (the cycle-exact
`a1200-030`, its MMU off, the FS-UAE build of `manifest/perf-tools.sha256`), with no input:
25 consecutive 100-field profiles from the first page flip after the game opens
`COMA.RLE`, the title's flight (`amiga/perf_window.gdb`). Each capture is reduced to its
summary between captures (a 100-field capture of the flight is about 2 GB, its summary
under 1 MB), and each phase is reported over its summaries by `tools/profile_report.py`
(the c2p's own hunk attributed) and priced by lowering class by `tools/profile_lowering.py`
(its classes checked against the generated root: 437 branches to the next label, 677 poll
checks). Emulated fields; every figure MEASURED, 2026-11-30.

**The window** (the flips at (root, 17487h) and the file opens of each capture):

| Phase | Fields | Frames |
|---|---|---|
| the title's flight | 495–995 (captures 0–4) | 127 flips, 87 shown (that image's field task showed a page at most every other field): 5.7 fields (114 ms) a shown frame |
| the demo's load | 1,066 (the title's last flip; `WIN3.PCX`) to 1,831 (the flight's first): 15.3 s; profiled 1,095–1,795 (captures 6–12) | none; 30 files opened, `DEMO1.SCR` at 1,804 |
| the demo flight's first 20 s | 1,895–2,895 (captures 14–23) | 26, each shown: 38.4 fields (768 ms) a frame |

**The demo flight** (999 fields): generated code 65.2%, the runtime and platform 29.4%, the
c2p 3.0%, interrupt transitions and Kickstart 2.3%.

| Where | Share | A frame |
|---|---|---|
| computed calls dispatched through compare chains (generated) | 16.6% | 128 ms |
| the VGA model: string ops `rt_vga_string_c` 7.4%, byte stores `vga_wr` 5.2% through `rt_vga_st8` 1.2% and `rt_vga_st_c` 2.8%, port writes and the write modes' update (`port_out`, `vga_port_out`, `fast_update`, `rt_out16`, `rt_out_c`) 3.9% | about 20% | about 160 ms |
| byte swaps of the little-endian contract (generated) | 6.4% | 49 ms |
| partial registers through bit fields (`bfextu`, `bfins`; generated) | 4.4% | 34 ms |
| the flags image (generated) | 4.2% | 32 ms |
| the shown page's four planes to chunky (`amiga386_field`) | 3.4% | 26 ms |
| the c2p | 3.0% | 23 ms |
| sound (`fm_field`, `plat_sb_block`, `Audio`, `sb_arm`, `eg_advance`) | 2.2% | 17 ms |
| poll checks (generated) | 1.8% | 14 ms |
| the clock and the retrace (`plat_now`, `vga_status_at`) | 1.4% | 10 ms |

The guest's time is the terrain: (root, 095B5h)–(root, 0F1DFh) 21.8%, its unrolled column
steps, whose computed call into the column fill ((root, 087D0h) on, `annotations/computed-jumps.csv`)
is lowered as a chain of `cmp.l #target` and `bne`, one link a target: 15.7% of the window
(9,424 dispatches a frame, 38.2 links walked and 684 cycle units each); the ray loop
(root, 06AB0h) 16.3% (byte swaps 4.3%, the flags image 1.8%: its variables at
(root, 4206h–422Ch) are memory operands); and (root, 0F1E0h) on, 11.1%, nearly all the
guest's own operations as lowered. 336 computed-target sites are lowered as chains (10,657
links, the longest 53); 94.8% of the window's chain time is in these three.

**The demo's load** (700 fields): generated code 66.6%: the RLE decoder (root, 17CDBh)
34.1% and the nearest-colour search (root, 2D2F0h, 2D419h) 29.3% (above). By lowering class,
the flags image 11.1% (10.3% in the RLE loop's compares at (root, 17CF4h) and (root,
17D26h): PF and AF are materialised there because one successor calls the refill (root,
17BE5h), and every flag is live where a successor is unknown: the call's return check),
branches to the next instruction 4.0%, poll checks 3.5%, byte swaps 3.1%. The runtime
28.2%: VGA string ops 10.8% (65,395), VGA reads 2.7%, and the interrupt poll 9%
(`rt_poll_c` 4.3% in 33,626 calls, 48 a field; `plat_now`'s CIA reads 3.0%; the flags
word 1.3%; the device dues 0.5%): a request held behind one in service raises `G_IRQ` again,
so every poll point asks until the EOI (machine386.c `rt_poll_c`).

**The title's flight** (497 fields): the display 39.9% (the c2p 20.0%, the planes to chunky
19.9%: 87 conversions of the whole screen, the logo's rows with the view's), VGA string ops
11.7%, the game's retrace wait 17.9% (`plat_now` 7.5%, `vga_status_at` 6.6%, the port
reads 3.8%; a wait, not work), generated code 18.7% (the ray loop 15.2%).

The step 12 figures above are of the 2026-11-27 image; these are of the 0.1 image.

## The demo profile after 16q

**Instrument.** `tools/perf_flight.py OUT --after-open DEMO1.SC --captures 8` on the release
image of `6f68ac3` (`amiga/out/Comanche-release.exe` with `build/amiga-release/out/Comanche.elf`),
on the same machine: eight consecutive 100-field profiles from the first page flip after
the game opens `DEMO1.SCR`, fields 1,140–1,940 (794 fields recorded). Shares are of the
window's cycle units (801.0M, about one a 68030 cycle: 1.01M a field), from the
captures' summaries by `tools/profile_report.py` and `tools/profile_lowering.py`; the
splits below sum each summary's per-PC cycles and counts over ranges of the ELF's symbols
and labels, and count the calls at the generated code's `jsr` sites (the method in the
commit). Every figure MEASURED, 2026-12-03.

**The window.** 62 flips: 12.8 fields (256 ms) a frame. Captures 0–3, the cockpit, 6–7
flips each; capture 4 the first view switch (two opens, 4 flips); captures 5–7, the external
view, 10–11 each. The runtime and platform take 66.5% (the native twins included), generated
code 25.1% (its lowering classes: the guest's operations 19.8%, byte swaps 1.7%, the flags
image 1.5%, poll checks 1.3%), the c2p 5.7%, interrupt transitions 2.2%.

| Where | Share | Per unit |
|---|---|---|
| the terrain twin (`hle_terrain`): its column draws besides their rows | 11.3% | 8,500 draws a frame, about 172 units each (the call, the register save, the stub's address by `mulu`, its displacement's byte swap, the pushed return address) |
| its map steps, the left and right halves | 8.6%, 7.6% | 35,000 steps a frame, about 60 units each (the index built in ten instructions, `TR_IDX`) |
| its rows, the slice ends, the set-up | 4.6%, 1.4%, 0.7% | 29,000 rows a frame, about 20 units each |
| the sky, (root, 18AC0h): its column loop (root, 18B03h)–(root, 18E0Dh) | 7.2% | 192 columns a frame, 150 rows each unrolled as `dec ch; lodsb; mov [edx], al`, about 32 units a row (its bit fields 2.0% of the window) |
| the planes to chunky (`amiga386_field`) and the c2p | 6.7%, 5.7% | |
| the depth sort, (root, 26411h)–(root, 2645Ah) | 5.4% | a selection sort of the 130 indices at DS:1FCBCh by the longs at DS:20AF4h, 1.4 sorts a frame: 11,766 compares a frame, each two indexed long loads with their byte swaps (1.0% of the window) and a poll check (0.6%) |
| byte stores into the VGA window (`rt_vga_st8`) | 5.4% | 316 a field at about 172 units, 133 each from the view's copy (root, 0929Bh) and the panel's scaler (root, 171AFh) |
| VGA port writes (`rt_out16`, `rt_out_c`, `port_out`, `vga_port_out`) | 5.0% | 81 `out dx, ax` a field at about 590 units each (78, 46, 173, and 155 twice: the index, then the data), the map mask's at (root, 09377h) and (root, 0940Dh) 26 a field each, (root, 27168h) 9 |
| the flip's retrace wait, (root, 17482h): 3DAh read through `rt_in8`, `port_in`, `vga_port_in`, `vga_status_at`, `plat_now` | about 4% | 283 reads a flip at about 1,500 units: a wait the game makes |
| the sound banks' copy to Chip RAM (`pcm386.c`) | 2.2% | all in captures 0 (459,360 bytes, 15.0% of the capture: about 15 fields) and 5 (74,580 bytes), about 33 units a byte, byte stores into Chip RAM; INFERRED from the sizes, SND1 once and SPEAK1 twice in capture 0 and SND1 after the switch's opens (a bank is copied again at its next play after any file open) |
| VGA string ops and word stores (`rt_vga_string`, `rt_vga_st16`) | 1.7%, 0.9% | 55 and 51 a field |

## Digital samples and music (step 14)

The driver's three digital channels compete for at most two Paula voices (owner,
2026-12-16). Each sample's mean square signed-byte power is cached once at its bank's
Chip copy (`pcm386.c`); the allocator ranks that power times the square of the channel's
volume (32 >> shift), keeping existing voices on ties. Replaying a sample on another
channel takes and restarts its existing voice and suppresses the older instance. A
quieter loop yields while two louder samples play and resumes at its current position;
a displaced one-shot that expired cannot start late. The driver and its mixer state
are untouched.

**Method.** `make t-pcm-battle` (`tools/pcm_battle.py`) runs on the cycle-exact 50 MHz
68030 of the profile, with the emulator verified against `manifest/perf-tools.sha256`.
The test image's `KEYS` follows the m07–m10 menu route: Enter at field 1600, Up at 1900
and 2000, Enter at 2100, 2500, 2900, 3300 and 3900; X at 4900 selects rockets; Space
every 50 fields from 4950 to 5900, twenty times. Two debugger taps on every field
4900–6200 count the reservations passed to `fm_field` and the nonzero, unreserved
music commands passed to `po_field`. The masks must agree. The tool requires every
field, all keys and releases, the mission's file opens and an explicit end. Its
self-test plants missing events and completion, a third sample voice and lost music.
The first through last Space inclusive is the firing window (951 fields); the next
300 fields are the after window. This counts commanded voices, not music quality or
frame speed.

MEASURED 2026-12-16, the same route on the preserved pre-change test image (0364501's
source) and the new allocator; the measured image hashes are pinned in
`manifest/pcm-battle.tsv`, also recorded with the emulator hash in each run's ignored
`voices.json`. The original census reported 2.39 sample voices
on average, three in half the fields, 1.4 music voices while firing and 1 afterward.

| Voice count | Pre-change image | Two sample voices |
|---|---:|---:|
| Sample voices, mean | 2.406 | 1.887 |
| Sample voices, maximum | 3 | 2 |
| Fields with three sample voices | 671 | 0 |
| Music voices while firing, mean | 1.652 | 2.102 |
| Music voices after firing, mean | 1.177 | 2.000 |

The quiet tail of a one-shot that queues silence now returns its voice early
(owner, 2026-12-16). At bank copy, 256-byte windows price the waveform after removing
DC. The cached endpoint is the end of the last window within 30 dB of the peak, about
23 ms a window at the nominal DSP rate. The deadline rounds the endpoint up to a field
at the actual playback period and adds one field for DMA timing. The sample's full
length still times transitions to a later queued sound. In the battle the delayed
rocket impacts keep sending fresh one-shots after the last Space press.

MEASURED 2026-12-16 on the same 1,301 fields, against `1dd828d`'s two-voice image.
`make t-pcm-battle` saw 20 quiet tails return reserved voices. Mean sample reservations
went from 1.887 to 1.875, with the maximum still two. Mean commanded music voices
while firing went from 2.102 to 2.118 and stayed at 2.000 in the 300 fields after
the final Space press. The measured image is the `quiet-tail` row of
`manifest/pcm-battle.tsv`. The battle gate requires an early release and rejects a
planted zero count.

`make t-pcm` checks byte playback, periods, shifts and queues against a Paula model on
PAL and NTSC, the allocation and tail rules, and the original driver's recorded calls
in the m04 and m05 locksteps. `make t-sab-pcm` catches 15 plants. `make t-amiga-pcm386`
checks every resolved sample's cached power and cutoff against its unsigned guest
bytes, alongside its Chip bytes. `make t-sab-amiga-pcm386` catches six plants.
`make smoke` checks the live image, keyboard, joystick, sound and reference logo.
`make t-fm` keeps the FM fidelity bars.

## The meter (step 16a)

**Instrument.** `tools/perf_meter.py OUT --arm NAME EXE ELF ...` runs each arm twice side by
side under `amiga/perf_meter.gdb`, on the profile's machine, with no input and no profile:
a gdb stop at every page flip and file open (no emulated time passes in one) records the
field, the frames shown and the IRQ0 periods. Four measures a run, in emulated fields:
the title's flight in fields a shown frame (the open of `COMA.RLE` to that of `WIN3.PCX`),
the demo's load (the title's last flip to the demo flight's first), and the demo flight's
first 1,000 fields in fields a frame, up to its pause: the demo stops its flight for about
220 fields after its 29th frame (MEASURED, the images of 16b and 16c), which a build fast
enough reaches inside the 1,000 fields (16c's), so the flight is the same 29 frames in
every build that does. The pause is the demo's first view switch, the fourth measure:
the game reloads the console (`CONSOL5S.PCX`, `.DTA`) at every switch between the cockpit
and the external view, from that open to the next flip (the run lasts until it is
reached). The original switches in 100–150 ms on the reference machine (MEASURED, the
gaps between the flips of `probe-n`); the 16j image took 156 fields (3.1 s) in both
directions. The first arm is the control: a step's parent,
built and kept before the change. Another arm's change in a measure counts only at
twice the noise or more (port plan F9), the noise being the largest spread of two runs
of one arm in that session. Four runs take 90 s.

**The noise** (the 0.1 release image, eight runs over three sessions, MEASURED
2026-11-30). The runs diverge from the boot's first file loads (by a field at the open
of `6.MIS`), so two runs of one build are not the same run:

| Measure | Eight runs | Spread |
|---|---|---|
| the title | 5.63–6.02 fields (113–120 ms) a shown frame | 6.7% |
| the load | 758–763 fields (15.2 s) | 0.7% |
| the flight | 38.2–39.0 fields (764–780 ms) a frame | 2.1% |

So a step shows in the flight at about 4% or more, in the load at about 1.5%, and in the
title only at about 13%. These agree with the profile window, which was measured
independently (5.7 fields a shown frame, a load of 765 fields, 38.4 fields a frame).
**Its plants:** `--plant` runs the control's image on a 40 MHz 68030 as an extra arm. The
meter called it slower in all three: +27.3% for the title, +25.3% for the load and +31.4%
for the flight. One build entered as both arms came out within noise in all three (+1.4%,
+0.1%, +0.8%). The switch (16p): the 40 MHz arm of the 16j image +24.1% slower (noise 8).

### Opening cockpit benchmark

```sh
. amiga/env.sh
nice -n 10 python3 tools/perf_meter.py tmp/meter-cockpit --cockpit \
  --arm parent parent.exe parent.elf --arm candidate candidate.exe candidate.elf
```

Use each image with its matching ELF. The meter runs two trials per arm on the pinned
cycle-exact 50 MHz 68030. It measures the elapsed PAL fields from guest flip 10 to 25
after `DEMO1.SCR` opens. The sound bank copy count must rise before flip 10 and
hold through flip 25, which must precede the first `CONSOL5S.PCX` open. The fixture
ends at that open. It counts actual display handoffs at `amiga_display_shown` between
the two guest flips and cross-checks the count against `amiga_display_count`.
The report gives the elapsed time for the 15 guest flip intervals, the handoff
count, and the mean and median of the complete gaps between those handoffs.

The elapsed time for matched guest flips is the primary A/B measure. The handoff
count and gaps show whether a gain reaches the display. The meter applies F9
to each timing measure, with a floor of one PAL field for elapsed time and the
median, and one field divided by the number of handoff gaps for the mean.
`python3 tools/test_perf_meter.py` exercises the window and plants rejected traces.
`--plant` runs the parent image at 40 MHz as an extra arm.

**MEASURED 2026-12-16.** Two 50 MHz arms of the same `efb55c0` A1200 test image
landed within noise on all measures. Across four trials, 15 guest flip intervals
took 155–162 PAL fields (3.10–3.24 s), with 15 display handoffs per trial. The mean
handoff gap was 207–216 ms and the median was 200–220 ms. Two sound banks had
been copied after the demo open by flip 10, with no more copies through flip 25.
The session's elapsed-time noise was four fields, giving an eight-field F9 threshold.
The 40 MHz plant took 4.05 s on average (+25.4% against the parent arm), with a
260 ms median handoff gap, and was judged slower on all three timing measures.

#### Terrain draw setup

The terrain twin indexes its decoded stubs in the order of the march countdown.
Each entry caches the column and the biased roll in the same word. The row writer
adds the old horizon to its high byte and advances that byte for each row. The
16-bit index keeps wrap within the slice's 64 KiB row buffer. Stub generation
checks, the guest return-address push and the poll exits still apply.

**MEASURED 2026-12-16.** In the cockpit meter against `2c0a2ae`'s A1200 test
image, two trials per arm, the 15 guest flip intervals took 160.0 → 152.5 PAL
fields (3.20 → 3.05 s, 4.7% less time). The difference of 7.5 fields cleared the
four-field F9 threshold. Both arms showed 15 handoffs per trial. Mean gap fell
from 213 to 203 ms, and the median went from 215 to 200 ms within noise.

In the same steady cockpit profile window (`tools/perf_flight.py OUT --after-open
DEMO1.SC --fields 100 --captures 3`, captures 1 and 2), draw setup including stub
decoding fell from 11.9% to 10.3% of captured cycles, or from about 148 to 124
profiler cycle units per span. The row-writing loops accounted for 2.7% on both
builds. The candidate reached the same cockpit window on the a1200-060 model.

#### Repeated terrain map cells

**MEASURED 2026-12-16.** On `6e12267`'s image and the pinned 50 MHz 68030, two
steady cockpit captures covered 196 interior PAL fields and 19 display handoffs.
A repeat requires the next probe in the same half of the slice, with the same map
base and 20-bit cell index. The count resets at each terrain twin entry and each
capture boundary. Both captures recorded zero file opens and runtime stops.

| Scan half | Probes | Adjacent repeats | Share of probes |
|---|---:|---:|---:|
| Left | 328,320 | 78,765 | 24.0% |
| Right | 328,320 | 78,785 | 24.0% |

**DERIVED.** Removing the entire height-load instruction on every repeat, including
its fused add, would save at most 0.36% of captured cycles. Removing all four
map-index instructions on those repeats as well raises the ceiling to 1.52%.
Both ceilings are below the 2.62% F9 threshold from the terrain draw A/B
(four fields over the current 152.5-field cockpit window), before the cache guard,
updates or alias checks. The proposed repeat cache fails the pricing gate.

#### Narrower cockpit display spans

**MEASURED 2026-12-16.** Across 15 cockpit updates, 18,474 of the 36,000
32-pixel groups differed from the preceding source frame. Accumulating those
changes separately for the two Chip bitmaps left 19,479 groups to convert,
or 22,212 groups when using one bounding span per row.

Two prototypes trimmed unchanged left and right edges to 32-pixel boundaries.
The second also batched adjacent rows with matching bounds by passing the source
pitch to the existing c2p. The conversion counts below come from replaying the
captured rectangles and bitmap assignments. Timings are the mean of two paced
trials per arm on the pinned 50 MHz 68030, at guest flips 10–25.

| Path | 32-pixel groups (DERIVED) | c2p calls (DERIVED) | Matched flip time (MEASURED) |
|---|---:|---:|---:|
| Full rows | 28,040 | 53 | 3.08 s |
| Cropped rows | 22,276 | 1,561 | 3.08 s |
| Batched cropped rows | 22,296 | 295 | 3.06 s |

Each arm presented 15 display handoffs per trial. The batched version saved one PAL
field, below the two-field F9 threshold. In steady profiles with 200 fields and
19 handoffs on each image, the display field task and c2p took 17.60% of cycles
for full rows, 16.42% for cropped rows and 15.97% for batches. The complete
320×240 picture and palette matched the VGA source on both bitmaps through the
first view switch, and `make smoke` passed for both prototypes.

#### Short cockpit VGA copies

**MEASURED 2026-12-16.** In 196 steady cockpit fields on the pinned 50 MHz 68030,
the trace completed 19,836 VGA strings. The assembly path handled 19,152
forward copies of 1–82 bytes in plain write mode 0. Of those, 13,662 used the
paired masks `03h` and `0Ch` and 5,490 used one plane. The two view-copy
`rep movsw` sites (root, 0939Fh) and (root, 09435h) accounted for 8,532 calls.

The first prototype skipped the four-plane loop for short copies. It used the
cached pointer for one enabled plane and reused each source load for the paired
masks. The second gave ordinary `movsb` its own path without saving guest
registers, and used word moves for two-byte tails. Both variants passed 305
copy comparisons against the parent for destination bytes, latches, shown-page
change counts, guest registers and flags. The differential caught the planted
missing second-plane write.
The title, both attract views and mission flight passed their DOSBox-X
locksteps, and the Amiga palette check passed on both builds.

Across two paced cockpit A/B trials per arm, the first variant took 153 PAL
fields for flips 10–25 and the second took 154. The parent took 154 in both
sessions. Each trial showed 15 handoffs. The two-field F9 threshold ruled out
both prototypes. The steady profiles each covered 19 handoffs. The share for
`rt_vga_string` fell from 6.19% to 5.15% in the first variant and to 4.56% in
the second.

On the parent profile, the inline view copy (root, 0929Bh) took 3.01% of
captured cycles, with 2.31% in per-byte VGA address setup and shown-page
accounting. The panel scaler (root, 171AFh) took 4.85%, with 2.25% in those
checks. Each block uses 20 inline byte stores.

#### Inline VGA checks in the view copy

The translator prototype checked the full 20-byte destination span after
the poll at (root, 0929Bh). It resolved the single enabled VGA plane once,
copied the source bytes in guest order, and published the shown-page count
after writing. Spans that crossed the window, plane or shown-page boundaries
and other VGA write forms took the ordinary lowering.
The block differential, both attract locksteps, mission flight lockstep and
Amiga palette check passed. The boundary fixture caught the shortened bounds
guard and the missing shown change.

**MEASURED 2026-12-16.** Both builds completed 3,344 spans across 200 steady
PAL fields and 19 display handoffs on the pinned 50 MHz 68030. Every span
used the guarded path on the prototype. The block fell from 1,817 to 224
profiler cycle units per span (3.01% → 0.37% of captured cycles).
The guest's retrace loop (root, 17482h) made 4,274 → 5,728 reads of port 3DAh
over the same 19 flips.

With deterministic I/O, two paced trials per arm took 154 → 153 PAL fields
for guest flips 10–25. Each trial had 15 display handoffs and a 200 ms median
gap. A run with ordinary I/O took 153 → 154.5 fields on average, within its
four-field threshold. The deterministic result fell below its two-field F9
threshold, so the experiment was reverted.

**DERIVED.** A native twin of the same block would have at most the guarded
path's remaining 0.37% of the window to save beyond the translator attempt.
The deterministic F9 threshold is 1.30% of the matched flip time. The VGA
span experiment ends with the view copy.

## The steps' A/B

Each step's image against its parent's, both release images, measured by the meter (two
runs an arm) and priced by the profile window over the demo flight's captures 14–21
(fields 1,903–2,703, `tools/profile_lowering.py`). MEASURED 2026-12-01.

| Step | Title (fields a shown frame) | Load (fields) | Flight (fields a frame) | Priced |
|---|---|---|---|---|
| 16b, computed calls by table | 5.81 → 5.78, within noise | 760 → 758, within noise | 38.80 → 31.33 (776 → 627 ms), −19.3% | dispatch 16.45% of the window (chains) → 1.80% (the table) and 0.01% (chains); 21 → 27 flips |
| 16c, the VGA model's paths | 5.93 → 5.13 (119 → 103 ms), −13.5% | 798 → 806, within noise (9) | 31.21 → 24.72 (624 → 494 ms), −20.8% | the VGA model 7.76M → 3.44M cycle units a flip (26.1% → 11.9% of the window) |
| 16g, the rows unchanged not converted | 5.22 → 3.56 (104 → 71 ms), −31.9% | 770 → 767, within noise (3) | 24.95 → 24.95, within noise | not profiled: a title measure, outside the flight's captures |
| 16k, no branch to the next instruction | within noise | 766.5 → 737.5 (14.7 s), −3.8% (noise 5) | within noise | the string ops' 437 branches to the next instruction, 4.0% of the 0.1 image's load: none in the 16f profile's load |
| 16f, flags through calls | within noise | 737.5 → 661 (13.2 s), −10.4% (noise 5) | within noise | the flags image 11.1% of the 0.1 image's load (10.3% in the RLE loop's compares), 2.8% of the 16f image's; the RLE loop's compares keep CF only |
| 16h, the flight's native twins | 3.62 → 3.15 (72 → 63 ms), −13.0% (noise 0.10) | 688 → 688.5, within noise (11) | 24.52 → 17.31 (490 → 346 ms), −29.4% (noise 0.21) | in the 16f image's flight (captures 13–18): the terrain march (root, 0F1E0h) 17.4%, the Sound Blaster mixer (root, 06AB0h) 16.4%, the column setup (root, 095B5h) 11.3% |
| 16j, the loads' native twins | within noise | 700.5 → 495.5 (14.0 → 9.9 s), −29.3% (noise 1) | within noise | in the 16f image's load (captures 6–12): the RLE decoder (root, 17CDBh) 22.6%, the nearest-colour search with its remap (root, 2D2F0h, 2D419h) 26.8% |
| 16p, the view switch | within noise | 495.5 → 349.5 (9.9 → 7.0 s), −29.5% (noise 3) | within noise | the switch 156.5 → 47 fields (3.1 → 0.94 s), −70.0% (noise 4); in the 16j image's switch: the interrupt poll and the flags image 60% of its first 100 fields, the VGA model's string ops 61% of the next |
| 16o, the digital channels on Paula (MEASURED 2026-12-02, against 0.2's image) | 3.14 → 3.01, within noise (0.09) | 366.5 → 360, within noise (8) | 17.41 → 17.02 (348 → 340 ms), −2.3% (noise 0.07) | not profiled; the switch 48.5 → 42.5 fields, within noise (4). The mixer's twin mixes only the samples in which a channel ends, the voices play from Chip by DMA |
| 16n's transpose, the planes to chunky by longs (MEASURED 2026-12-02, against 16o's image) | 2.99 → 2.89, within noise (0.07) | 406 → 406, within noise (17) | 16.85 → 16.31 (337 → 326 ms), −3.2% (noise 0.17) | in the 16o image's demo flight (captures 9–13): the planes to chunky (`amiga386_field`) 7.8%, built a byte at a time; the switch 43 → 43 |
| 16n's string path, a movs's own direct path (MEASURED 2026-12-02, against the transpose's image) | 2.89 → 2.75 (58 → 55 ms), −4.8% (noise 0.05) | 328.5 → 329, within noise (2) | 16.31 → 15.59 (326 → 312 ms), −4.4% (noise 0.21) | in the transpose image's demo flight (captures 9–13): `rt_vga_string_c` 10.3%, 65 calls a field at about 1,600 cycle units each, some 24 bytes a plane a call (the profile's per-PC counts); the switch 43 → 43 |
| 16j's remainder, the remap's image pass as a twin (MEASURED 2026-12-02, against the string path's image) | within noise | 330 → 310.5 (6.6 → 6.2 s), −5.9% (noise 1) | within noise | in the string path's image's load (captures 6–8): the remap's pass (root, 2D48Ah) 31.1% of capture 7 and 6.9% of capture 8 |
| 16n's movs from the window (MEASURED 2026-12-02, against the remap twin's image) | within noise | 321 → 269.5 (6.4 → 5.4 s), −16.0% (noise 2) | 15.31 → 14.78 (306 → 296 ms), −3.5% (noise 0.10) | each `rt_vga_string_c` call from the title's end on (the remap twin's image, the method in the commit): a latched copy of 23,780 bytes (`rep movsb`, write mode 1) in the load and one of 19,680 at the title's end, four `rep movsd` of 5,022 longs out of the window into memory between them, and in the flight 36 `rep movsb` of 3 bytes a frame out of the window, each byte through the C path's two calls; the switch within noise |
| 16q, a page shown at the first field that finds it (MEASURED 2026-12-03, against `cbf8f11`'s image) | 2.73 → 2.21 (55 → 44 ms), −18.8% (noise 0.07) | 271 → 272, within noise (2) | 14.81 → 14.83, within noise (0.03) | the field task showed a page at every second field only, so a frame the guest finished in the field between waited two (72 of the title's 160 gaps between shown frames were 4 fields, in the parent's image: a gdb stop at each `plat_present` and flip, fields 400–874); the guest flips every 1.87 fields there, the profile window's captures 0–4 (fields 301–801): the field task 19.7% (its unchanged-row compare 9.3%), the c2p 12.3%, the game's retrace wait about 31%; the switch 41.5 → 41, within noise (1) |
| 16r, the terrain twin's draws by a table of its stubs (MEASURED 2026-12-03, against `4a5ea13`'s image) | 2.20 → 2.22, within noise (0.02) | 269 → 266.5 (5.4 → 5.3 s), −0.9% (noise 1) | 14.85 → 13.90 (297 → 278 ms), −6.4% (noise 0.03) | in the demo profile after 16q, the twin's draws 11.3% of the window at about 172 cycle units each (each stub decoded at its draw, through `mulu`, `movem` and `bsr`); after, in the same window on the 16r image (`tools/perf_flight.py --after-open DEMO1.SC --captures 8`, fields 1,143–1,943, 69 flips against 62): 8,345 draws a frame, inline, at about 111 units (7.9%), the stubs decoded at their first draw in each of the twin's entries (`tr_gen`) 0.8%, the rows 2.6%, the twin 34.1% → 29.9% of the window; the switch 42.5 → 41, within noise (1) |
| 16s, the sound banks' copies to Chip RAM by longwords, stale banks dropped first (MEASURED 2026-12-03, against `d2e12ab`'s image) | 2.23 → 2.19, within noise (0.03) | 268.5 → 269, within noise (1) | 13.95 → 13.47 (279 → 269 ms), −3.5% (noise 0.10) | in the demo profile after 16r, the copies 2.2% of the window at about 33 cycle units a byte. A gdb log of each `plat_open`, `plat_read` and `copy` from boot to field 2,100 on the parent's image: the game reads SND1.RLE and SPEAK1.RLE through its own buffer and decodes them into the banks, so no DOS read lands in a bank, and the open (not a read) is what may change one (16s2's and 16s3's premise not met). The demo's start copied SPEAK1 (192,390 bytes), its own SND1 (74,580), which overflowed the 320 KiB pool still holding the title's SND1 and dropped every copy, then SPEAK1 again; SND1 again after CONSOL5S opens. After: the title's stale copy dropped alone, so SPEAK1 is copied once (266,970 bytes at the start, against 459,360), and every copy by longwords to long-aligned Chip bytes; in the same window on the 16s image (`tools/perf_flight.py --after-open DEMO1.SC --captures 8`, fields 1,144–1,944, 70 flips against 69): the copies 0.36% of the window, about 8.5 units a byte (capture 0: 15% → 2.3%); the switch 41.5 → 41, within noise (1) |
| 16t, the map mask's `out dx, ax` on `rt_out16`'s own direct path (MEASURED 2026-12-03, against `1aec48d`'s image) | 2.19 → 2.03 (44 → 41 ms), −7.2% (noise 0.01) | 267 → 265, within noise (2) | 13.52 → 12.62 (270 → 252 ms), −6.6% (noise 0.21) | in the demo profile after 16s, the port path (`vga_port_out`, `port_out`, `rt_out16`, `rt_out_c`) 5.39% of the window. The reference's port logs (`ref/dosbox/runs/host-*/trace/ports.csv`, the VGA ports' writes by width, port and index): the map mask, a word to 3C4h with index 2, is 550,294 of m11-flight's 563,359 (99.2%) and 824,317 of m05-attract-cockpit's 839,143 (99.4%); the read map (3CEh, index 4) 0.8% and 0.6%, the CRTC's and the DAC's bytes the rest, so the direct path takes the map mask alone (16t1's other registers keep the C path). After, in the same window on the 16t image (`tools/perf_flight.py --after-open DEMO1.SC --captures 8`, fields 1,135–1,935, 75 flips against 70): 73,296 `rt_out16` calls (profile_report `--count`) at about 98 units each, 0.89% of the window, against about 590; `port_out` 0.13%; the switch 41.5 → 40, within noise (1) |
| 16x, a VGA site's byte store inline (MEASURED 2026-12-03, against `c3f1743`'s image) | 2.01 → 2.02, within noise (0.03) | 266 → 264.5, within noise (2) | 12.71 → 12.02 (254 → 240 ms), −5.4% (noise 0.17) | in the demo profile after 16t, `rt_vga_st8` 4.75% of the window, 255,237 calls (profile_report `--count`) at about 150 units each, from the view's copy (root, 09280h) and the panel's scaler (root, 171AAh), each a store into one plane. After, in the same window on the 16x image (`tools/perf_flight.py --after-open DEMO1.SC --captures 8`, fields 1,139–1,939, 75 flips as before): `rt_vga_st8` 0.09%, 4,665 calls (the stores with several planes enabled); the two routines' own shares 0.38% → 1.19% and 1.12% → 1.91%, their inline stores (INFERRED: about 50 units a store, if the rise is theirs alone; the window ran 11% more guest instructions, 1.77 against 1.59 million); the switch 40.5 → 40.5, within noise (1) |
| 16u, the sky's column loop as a native twin (MEASURED 2026-12-04, against `b228f71`'s image) | 2.01 → 2.02, within noise (0.06) | 263.5 → 262.5, within noise (3) | 11.98 → 11.26 (240 → 225 ms), −6.0% (noise 0.10) | in the demo profile after 16x, the sky (root, 18AC0h) 9.19% of the window: 192 columns a frame of 150 rows, each row `dec dh; lodsb; mov [edx], al`. The twin (`src/hle386/sky.s`, (root, 18B03h)–(root, 18E0Ch)) writes each column's rows down the 64K buffer 100h bytes apart, in two runs where DH wraps through 0, bytes in the original's order; `tests/hle386.py` passes five captures in m04-attract-external, each also taking the source's wrap at EBP (DERIVED: the original's 88,131 instructions for 192 columns of 459, its ret and the wrap's two), plant `TWIN_SKY`. After, in the same window on the 16u image (`tools/perf_flight.py --after-open DEMO1.SC --captures 8`, 85 flips against 75): the twin 2.28% (`sky_rows` 1.99%, `hle_sky` 0.29%); the switch 40 → 38.5, within noise (1) |
| 16v, the depth sort as a native twin (MEASURED 2026-12-04, against `6987c48`'s image, four runs an arm) | 2.03 → 2.04, within noise (0.08) | 261.75 → 264 (5.24 → 5.28 s), +0.9%, within noise (3; every 16v run 263–265, the parent's 260–263) | 11.35 → 10.86 (227 → 217 ms), −4.3% (noise 0.14) | in the demo profile after 16u, the routine (root, 263A7h) 7.37% of the window, its selection sort (root, 26411h)–(root, 2645Ah) of 130 indices by little-endian long keys, two indexed loads with their byte swaps a compare. The twin (`src/hle386/sort.s`) copies each position's key into a native array at its entry and compares from it (an index outside 1–130, an EDX outside them or an interrupt pending at the entry: the keys from guest memory, as the lockstep always runs it), its swaps made in both; `tests/hle386.py` passes five captures in m04-attract-external and eight each of visits 1–30 and 40–500 of m05-attract-cockpit, both paths, plant `TWIN_SORT`. The lockstep caught a first version that entered at (root, 26411h) without the check of the poll point the original passes next (26416h): m05, m06, m13 and m15 failed, the boundary oracle (its poll a return) passed. After, in the same window on the 16v image (`tools/perf_flight.py --after-open DEMO1.SC --captures 8`, 88 flips against 85): the routine 0.31%, the twin about 3.4% (`so_f_inner1` 1.60%, `so_f_inner` 0.97%, `so_f_skip` 0.59%, the rest under 0.3%); the switch 39 → 39.5, within noise (1) |
| 16w, the terrain twin's map index by bit fields (MEASURED 2026-12-04, against `3933c6e`'s image, four runs an arm) | 2.01 → 2.01, within noise (0.05) | 264.75 → 265, within noise (2) | 10.87 → 10.28 (217 → 206 ms), −5.5% (noise 0.07) | in the demo profile after 16q, the terrain twin's map steps 16.2% of the window, 35,000 a frame at about 60 units, ten of a step's instructions its map index (`TR_IDX`: swaps, shifts and masks). Now four: EDX's top 20 bits extracted (`bfextu`), EDI's top ten extracted and inserted as the low ten (`bfextu`, `bfins`; 16e measured each bit-field op at about 4–5 units). EDI stays in a5, so one move remains. `tests/hle386.py` terrain passes its five captures; plant `TWIN_TERRAIN_IDX` (the two positions swapped). After, in the same window on the 16w image (`tools/perf_flight.py --after-open DEMO1.SC --captures 8`, 93 flips against 88): `hle_terrain` 38.11% → 36.33%; the switch 39.25 → 39.75, within noise (1) |

The releases, the same way (the 0.1 archive's image against 0.2's, `tools/perf_meter.py`,
two runs an arm, MEASURED 2026-12-01): the title 5.81 → 3.22 fields a shown frame (116 →
64 ms), −44.5% (noise 0.22); the load 782 → 355 fields (15.6 → 7.1 s), −54.6% (noise 8);
the flight 38.52 → 17.33 fields a frame (770 → 347 ms), −55.0% (noise 0.73); the switch
196 → 45.5 fields (3.9 → 0.91 s), −76.8% (noise 1). The 0.2 ReadMe's history entry
quotes them, and 16l's cursor on the test image (below).

0.2's archive image against 0.3's (`tools/perf_meter.py`, two runs an arm, MEASURED
2026-12-02): the title 3.11 → 2.74 fields a shown frame (62 → 55 ms), −11.8% (noise
0.10); the load 343.5 → 266.5 fields (6.9 → 5.3 s), −22.4% (noise 5); the flight 17.36 →
14.78 fields a frame (347 → 296 ms), −14.9% (noise 0.03); the switch 46.5 → 42.5, within
noise (3). The 0.3 ReadMe's history entry quotes them, and 16l's cursor after the
highlight's twins on the test image (below).

0.3's archive image against 0.4's (`tools/perf_meter.py`, two runs an arm, MEASURED
2026-12-04; the 0.4 image built at `a8e5a2f`, which differs from the release only in its
version strings): the title 2.79 → 2.09 fields a shown frame (56 → 42 ms), −25.3% (noise
0.03); the load 259.5 → 265.5 fields (5.19 → 5.31 s), +2.3% (noise 1); the flight 14.93
→ 10.16 fields a frame (299 → 203 ms), −32.0% (noise 0.03); the switch 42 → 38.5 fields
(0.84 → 0.77 s), −8.3% (noise 1). The 0.4 ReadMe's history entry quotes them. The load
is the one figure that grew; sound now plays through disk I/O (`0ea8a7d`), the likely
cost (INFERRED).

0.4's archive image against 0.5's (`tools/perf_meter.py`, four runs an arm, MEASURED
2026-12-11; the 0.5 image built from the release commit's tree): the title 2.010 → 2.058
fields a shown frame (40 → 41 ms), +2.4% (noise 0.09); the load 264.5 → 265.25 fields,
+0.3% (noise 4); the flight 10.147 → 10.319 fields a frame (203 → 206 ms), +1.7% (noise
0.14), every 0.5 run above every 0.4 run; the switch 38.5 → 38.25 fields, −0.6% (noise 1).
The shared DOS audio (`3ad2648` to `39f6ed7`) is the change between them; its title
profiles are in those commits' messages. The republished 0.5 adds `89b8f00` (AmigaXDev
`01dcf2b`), within the meter's noise of `39f6ed7` on every figure (its commit message).

0.5's code against 0.6's (`tools/perf_meter.py`, four runs an arm, MEASURED 2026-12-15;
both built as `amiga/out/Comanche.exe`, 0.5 from its tag in a worktree, under a load
average of about 33): the title 2.053 → 2.096 fields a shown frame (41 → 42 ms), +2.1%
(noise 0.10); the load 283.75 → 287.25 fields, +1.2% (noise 11); the flight 10.405 →
10.500 fields a frame (208 → 210 ms), +0.9% (noise 0.31); the switch 40.0 → 39.5 fields,
−1.2% (noise 3); every difference within noise. The shared DOS audio (`6791086` to
`9227d3b`) is the change between them.

**16b.** The 234 column steps whose traced targets lie in the renderer's unrolled run
(`annotations/computed-jumps.csv`, 256 entries) now index one shared table of the
run's entries (`translator/prog386.py`, `chain`). A target outside the table is still
compared with the site's other traced targets, and an unknown one still goes to the
dispatcher. The gain is 149 ms a frame, more than the chains' 128 ms. The profile does not
say where the other 21 ms comes from; INFERRED: the instruction cache, which a chain's
links had filled at every step.

**16c.** A byte store into the VGA window from generated code (7,900 a frame, 440 cycle
units each through four calls) takes `rt_vga_st8`'s own path in `entry386.s` while the
write form is write mode 0's plain one: about 130 units. A string op's direct path writes
each enabled plane whole, by longs (about 1,270 units an op, from 2,600), and marks one
shown change for the run. A map-mask write updates only the mask, and a graphics
controller write of an unchanged value nothing (`fast_update` 37,260 calls in the window,
then 864); an index and data word to a VGA port goes to the model without its byte
split. The model's saving prices about 86 ms of the 130 ms a frame; INFERRED again: the
instruction and data caches. The load's string ops are short (65,395 in 700 fields), so
their call overhead stays, and the load is within noise. 16c's session read the parent's
load at 793–802 fields where 16b's read 757–760: the load's level moves between sessions
(the emulated file system's reads, INFERRED), its two arms within one session agree.

**16g.** The field task keeps a shadow of the four plane spans of each row it last
showed and converts only the rows that differ, consecutive ones as one rectangle of the
c2p (`src/platform/amiga/platform386.c`). The title's logo is still while its view
moves, so most of its rows stay; in the flight every row changes and the gain is nil
(MEASURED, the meter against 16c's image in one session).

**16i** (measured, not taken). With a request held behind one in service no longer
raising `G_IRQ` at every poll point (the EOI, a mask change, STI, POPF and IRET, each IRQ0
period, the clock's alarm and a key byte's read raising it instead), the meter read the
load at 809.5 → 817.5 fields against 16g (+1.0%, eight times the session's noise of 1),
the title and the flight within noise (MEASURED 2026-12-01, two runs an arm). Why it is
slower was not measured (a profile of that image would say whether the poll's calls fell
and what took their place). The change is not in the tree; its harness check of the
release paths and its plants went with it.

**16k.** A single string op whose DF is not known at translation lowers to a forward
and a backward loop; the forward one ends by branching past the other, but the last one
emitted (the backward one, or the only one under the DF-0 contract) branched to the
instruction after it, and no longer does (`translator/lower386.py` string; the
plant "a single string op runs both loops" drops the forward loop's branch, `tests/m68k_386_sabotage.py`).
Measured against 16g in the session of 16f (16i is not in the tree).

**16f.** The RLE loop's PF and AF were live because its refill (root, 17BE5h), entered by
push calls from the loop, starts with the DOS read's `int 21h`, an unknown successor, and
returns by a `ret`, another. An `int` now continues at its next instruction for the
liveness, and a near `ret` whose routine is entered only by direct calls and push calls
keeps only its return sites' live flags (133 of the 288; `translator/prog386.py`
`narrow_rets`, `docs/translator-design.md`). The flags an `int` leaves dead are stale in
its frame and its service records, masked by the comparisons. Measured against 16k in
the session of 16k.

**16h.** Three native twins (`annotations/hle.csv`, `src/hle386`, D17), each passing the
boundary oracle over its captures in m04-attract-external (`tests/hle386.py`): the
terrain's march and draw (root, 0C7E0h-10BA7h), its 192 column stubs entered and left as
exits and continuations; the column setup (root, 0963Dh-0C7DEh), one straight run; and
the Sound Blaster mixer (root, 06AB0h-06BA9h), which in live builds skips the mixing
since 16o (the channels on Paula). The terrain twin reads each stub's patched displacement, column and roll from
guest memory and draws a run's rows by one stride from the middle of the 64K, where the
original runs the unrolled stub. Measured against 16f in one session.

**16j.** Two more twins: the RLE decoder's loop (root, 17CF4h-17D38h), left at its
refill's DOS reads and entered again where they return, and the nearest-colour search
(root, 2D2F0h-2D36Ch), which the remap and eleven other palette loaders call. Each passes
the boundary oracle in m04-attract-external (`tests/hle386.py`: the decoder on a
stop-at-exit plan, 10 captures over its three entries; the search on 6). Measured against
16h in one session. Its remainder, the remap's image pass (root, 2D48Ah-2D495h), a third
twin since: priced by the 16n image's load profile (31.1% of capture 7, 6.9% of capture 8,
one generated block), it maps a word a poll visit as the original does, without the word
store's byte swap (`tests/hle386.py`, a stop-at-exit plan, 5 captures; plant `TWIN_REMAP`).

**16p.** Two changes, each measured on its own against 16j in one session (two runs an
arm), then together. The console's fill at (root, 088D7h-08A62h) runs `cmp ax,[edi];
pushf; add edi,4; popf; loopz` per element: the POPF re-armed `G_IRQ` with IF already
set, so the next poll point called `rt_poll_c` and read the CIA clock each time, with
nothing pending. A POPF or IRET now re-arms only when it sets IF from clear (nothing was
held by IF otherwise; every request raises `G_IRQ` itself): the switch 156.5 → 91.5 fields
(−41.5%), the load −11.1%. The console's chunky-to-planar blit (root, 18440h) is an
unrolled `stosw` per word, one plane at a time (40,516 in the switch, MEASURED with a gdb
count): a single `stos` at a VGA site now lowers as a VGA store and EDI's step
(`lower386.py vga_stos_one`), and `rt_vga_st16` has `rt_vga_st8`'s direct path: the switch
91.5 → 47 fields. What remains in the switch window (the 16p image, MEASURED): the other
string ops 11%, the VGA model's byte paths 10%, the fill's flags images 8%; the 0.94 s
switch is 7 times the original's, a flight frame 10 times.

**16l, the menus.** A key's response on the test image (`amiga/out/Comanche.exe`, its
Shell argument `KEYS`: platform386.c test_key), timed by `tools/perf_keys.py` (the cursor key: from its
make to the first present from the field before the next flip, the menu waiting again
300 fields on) and
profiled by `tools/perf_flight.py --keys 1600:44,+400:4D --after-key 4D --fields 25`: Enter
in the demo's flight opens the pilot selector, cursor down 400 fields later moves its
highlight. The original moves it within 20 ms on the reference machine: in the m08
reference run its up key's release, 600,000 instructions after the make, finds it back
in the keyboard poll (root, 1A259h) (DERIVED at 30,000 cycles/ms). The 16p image takes 23
fields to the flip (0.46 s; 29–30 at 40 MHz: CPU-bound), 24–25 to the present. The highlight
(root, 27B1Eh) remaps its box through a 256-byte table at 5D100h, a byte read and half a
word store per byte in each plane: 31,633 VGA byte reads and 15,817 word stores in 20
fields (MEASURED, the profile's counts), the VGA model 69% of the response's 25 fields
(the reads' C path 53%, about 650 cycle units a byte all told). A byte load in read mode
0 now takes its own direct path in `entry386.s` (`rt_vga_ld8`): the response 24.5 → 13.5
fields to the present (0.49 → 0.27 s), −45% (noise 1; `tools/perf_keys.py`, two runs an
arm, the 16p test image the control; 30.5 at 40 MHz, its plant). What remains of it (MEASURED, the same window):
the highlight's own generated code, `rt_vga_ld8` 14.8% and `rt_vga_st16` 10.9%. The
highlight's four plane passes (root, 27BDBh, 27C11h, 27C47h, 27C7Ch) are now native twins
(`src/hle386/highlight0.s`: each word's two bytes of the read map's plane remapped in
`vga_planes` in place, the latches and the shown page's change as the original's reads
and writes leave them; `tests/hle386.py` runs the original on a model of the VGA's read
mode 0 and write mode 0, six captures a pass, plant `TWIN_HIGHLIGHT`). Priced by the 16n
image's first 25 fields from the key (MEASURED, `tools/perf_flight.py --keys
1600:44,+400:4D --after-key 4D --fields 25`): the routine's generated code 7.5%,
`rt_vga_ld8` 14.7%, `rt_vga_st16` 11.7%; with the twins `hle_highlight_pass` 1.7% and the
routine's other code 0.4%. The response 13 → 4 fields to the present (0.26 → 0.08 s),
−69.2% (noise 1; `tools/perf_keys.py`, two runs an arm, the 16n test image the control;
17 at 40 MHz, its plant), against the original's 20 ms. The meter now times the last
present with changed rows before the menu waits again: at 40 MHz the cursor's present
came two fields before the flip, outside the field before it that the meter accepted.
The main menu after 16q (MEASURED 2026-12-03, `tools/perf_keys.py --keys
1600:44,+300:4C,+300:4C,+300:44,+400:4D,+300:4D,+300:4C --measure 1,4,5,6 --wait 250`, two
runs, the 16q test image: m08's Up, Up, Enter from the pilot selector, then down, down,
up in the main menu): its cursor 5–6, 5–6 and 5 fields to the present (100–120 ms), the
pilot selector's up 4–5 in the same runs. The owner closed 16l on these (2026-12-03): the
other menus' changes came with the pilot selector's (the VGA model's byte load, the
highlight's twins).

**16d** (closed without a change). The byte swaps by use (`tools/profile_lowering.py
--swaps`, the 16c image, MEASURED): 6.5% of the flight's window, each costly run a long
read from memory and used as a number. An indexed load then a bit-field extract of its top
ten bits, 1.14% (232 sites, the costliest at (root, 0FEDDh)); the ray loop's variables at
(root, 4206h–422Ch) loaded for an add, a compare or a move (0.92%, 0.52%, 0.48%: three to
twelve sites each) and stored after an add (0.40%, 0.27%); the table loads at (root,
2642Bh), 0.30% twice. The load's swaps are 1.2% of its window, the nearest-colour search's
three table loads at (root, 2D330h) 0.32% each. None is an and, or, xor, test or equality
compare with an immediate, nor a long only copied between memory and memory: the forms the
step named do not occur, and a value used as a number needs its swap under the
little-endian contract.

**16e** (closed without a change). The bit fields over the 16c image's flight captures
14–21 (MEASURED: each instruction's cycle units over its executions, from the profile's
counts): an insert into a byte's high half (`bfins` at 16,8: AH, BH, CH, DH written) 2.46%
of the window, 3.63M executions at about 5.0 units; an extract from it (`bfextu` at 16,8)
1.06% alone and 0.95% in a read-modify-write pair with an insert, 1.84M and 1.92M
executions at about 4.3; the top ten bits of a long (`bfextu` at 0,10, a shift, not a
partial register) 1.58%. The forms without bit fields cost more or about the same: an
insert as `ror.w #8`, `move.b`, `ror.w #8` about 8.8 units (3.1, 2.6 and 3.1 measured the
same way), an extract as `move.w` and `lsr.w #8` about 4. Only the pairs would gain, by
rotating once around the operation, about 3 units each: 0.7% of the window, under the
flight's 4.2% threshold.

**16m and 16n's planar c2p** (measured, not kept). The c2p read the shown page's four
planes itself, without the chunky frame: a 32-pixel group is two longs of each plane,
loaded as the bytes 0 1 4 5 and 2 3 6 7 of the group's pixels, then a swap of 8 and a
nibble merge put them in Kalms' `c2p1x1_8_c5_030_2` order for its swaps of 2 and 1
(its rows equal the VGA model's, 195 of them, four plants caught). Each variant against its
parent, two runs an arm (`tools/perf_meter.py`, MEASURED 2026-12-02): reading the planes,
the flight +3.9% (310 → 322 ms) and the title +6.1%; reading the field task's shadow
instead, the flight +3.1%; its scratch in BSS, aligned, +2.2%; recomputing each group
from the planes against the movs-from-window image, the flight +3.9% and the title +7.5%.
The profile says why (`tools/perf_flight.py`, captures 8-12, `tools/profile_report.py`):
the planar c2p took 9.15% of the flight against the chunky c2p's 4.90%, while the planes
to chunky (`amiga386_field`) fell only 4.87% → 2.32%. The chunky c2p is paced by its
Chip stores (eight a group at about 31 cycle units each, its ALU work between them 0.1-2
units: the 68030 runs it under the stores' wait), and the planar network's extra
instructions (about 190 a group against 150) come before its first store, in the open.
The view's pixels are wide on the shown pages (`tools/wide_pixels.py` over the reference's
snapshots, MEASURED: in rows 12-165, columns 40-279, 96% of the 4-pixel groups are two
pairs in m05, m11 and m17; the menus' pictures 38-41%; the HUD's one-pixel lines break
them), but a pair c2p on them (16m, Kalms' `c2p2x1_8_c5_030`) saves only ALU work under
the same stores, so it was not built; the c2p from the game's own buffer would save
at most the planes-to-chunky transpose's 2.3% (DERIVED) and needs a check per row that the
guest's copy left the planes as its buffer.

## Memory (open work 4b)

| What | Result | Evidence |
|---|---|---|
| XMS | The stub enables A20 (AH=05h), asks for the largest free block (AH=08h), allocates all of it (AH=09h) and locks it for its linear base (AH=0Ch). The size is kept at [180h:14E0h]. 3,008 KB on the 4 MB machine, 7,104 KB at 8 MB. | MEASURED: a snapshot at (root, 0CA6h); stub code at (root, 0C69h–0CBFh) |
| Minimum | A 3 MB machine (1,984 KB XMS) exits to DOS at (root, 0C67h) before protected mode. The 4 MB machine runs. | MEASURED, `memsize=3/4/8` |
| Conventional | The game shrinks its block to 5EB0h paragraphs (388,864 bytes: PSP, image and stack), then allocates the largest free block: 393Ah paragraphs (234,400 bytes) on this machine. | MEASURED, `--services` |
| Use above 1 MB | Up to 3DF2E0h (2.8 MB of the block) in the attract flights, 3CA14Dh in flight, all written by the game's 32-bit code. | MEASURED, [static map](static-map.md#memory-above-1-mb) |

## Devices and interrupts (open work 4c)

**Instrument.** `ports.csv`, over 60 s of attract and the mission run (MEASURED). Every
access below comes from COMANCHE.EXE's own code:

| Device | Ports |
|---|---|
| VGA | sequencer, CRTC, DAC, attribute, graphics, input status |
| AdLib OPL | 388h/389h |
| Sound Blaster DSP | 226h, 22Ah, 22Ch, 22Eh |
| 8237 DMA, channel 1 | 02h, 03h, 0Ah–0Ch, page 83h |
| PIT | channels 0 and 2 (40h, 42h, 43h) |
| port 61h | (speaker gate) |
| PIC | 20h/21h |
| keyboard | 60h (in the mission run) |
| gameport | 201h, polled every frame |

The MPU-401 is never touched with this configuration.

**DOS services from protected mode.** These reach real mode through one site,
(root, 01432h): DOS file I/O there in 64,000-byte reads (AH=3Fh, CX=FA00h).

**Interrupts.** The [static map](static-map.md#the-extender) attributes both modes: the
protected-mode IRQ0, IRQ1 and IRQ7 handlers, and the reflector from INT 21h through
its 16-bit gate to DOS.

## Copy protection and switches (open work 4d)

- **Copy protection.** None on the route from the title to the first training mission:
  the pilot list, Main Operations Menu, "Comanche Training", "Oil Tank Holiday" and the
  briefing (MEASURED). The "Operation Maximum Overkill" campaign is not yet visited.
- **Switches.** None. Any command tail makes the game print "Please type SOUNDSET to
  configure program" and exit (MEASURED with `comanche x`; the parser at (root, 6D9Fh)
  tests only the tail's length).
- **Other messages.** The executable holds "Please run Comanche from its directory"
  (MEASURED, a string; the path that prints it is not visited). The string `SNAP_001.PCX`
  suggests a screenshot key (INFERRED).

## The memory contract (open work 4e)

**Instrument.** `make contract-probe` (`tools/contract_probe.py`, `amiga/contract_probe.sh`).
It is a standalone Amiga program, with no game code or data. It times each hot access form
lowered two ways:
- **little-endian guest RAM (LE):** a byte at x is host base+x; words and longs are
  swapped with `ror.w`/`swap`;
- **byte-reversed guest RAM (REV):** a byte at x is host K−x; multi-byte values read as
  big-endian, but every address is a subtraction.

Each kernel steps its address the same way in both forms, and a baseline with only the
stepping is subtracted. It runs on the shared `a1200-030` (50 MHz, configured cycle-exact) and
`a1200-060` (50 MHz, approximate timing) machines and is timed by the CIA-A
time-of-day counter.

**The instrument is invalid on both machines (MEASURED).** Each case runs 26,214,400
accesses (`PROBE_OUTER=400`), so 1 tick (20 ms) is 0.76 ns per access.
- **a1200-030.** The stepping-only baseline takes 3 ticks: 2.3 ns per `add`, under one
  20 ns cycle of a 50 MHz 68030. The emulated CPU is not running at the modelled speed
  against the TOD clock. Every LE and REV pair agrees to within one tick (12–58 ns), which
  rules out any comparison.
- **a1200-060.** The baseline takes 98–99 ticks (75 ns per `add`), several times a
  one-cycle `add`. The machine's timing is approximate by design.
- **The 060 figures, for the record only:**
  - byte store or load: LE 70–71 ns, REV 211–213 ns;
  - dword load, linear or indexed: LE 282 ns, REV 212 ns.

  Their ordering follows the instruction counts below, but the instrument has no valid
  time base, so they are not evidence.

Every case checks its loaded value (A5h or A5A5A5A5h), so the kernels ran as written. A
planted wrong fill (`PROBE_FILL=5a5a5a5a`) fails with
`PROBE FAIL: byte_load_le loaded 0000005a`.

**What stands is DERIVED, from the generated code.** The instructions per guest access,
excluding the shared stepping:

| Form | LE | REV |
|---|---:|---:|
| byte load or store | 1 (`(a5,dn.l)`) | 3 (`move.l a4,a1`, `suba.l`, access) |
| dword load | 4 (load, `ror.w`, `swap`, `ror.w`) | 3 |
| dword indexed load | 4 | 3 (`move.l`, `neg.l`, scaled access) |

Weighted by the measured mix (byte 24.7–26.6%, dword 9.2%), the access lowering costs about
61–63 instructions per 100 x86 instructions for LE and about 102–107 for REV. LE is the
cheaper contract by instruction count (DERIVED, no cycle cost). A timed comparison needs
a cycle-unit instrument such as SWOTL's profiler-based `amiga/cost_probe.sh`. The owner
chose LE on these counts.

## The reference loop and the root image (gate 1)

`make dos-reference` (`tools/reference.py`, `reference/milestones.csv`) runs twenty-six
milestones, each a `pc_run.py --services` run on a fresh copy of the configured install.
Keys and snapshots fire on visit counts of the game's own code, never on emulated time:
- `frame` (root, 17408h), the page flip, runs once per displayed frame;
- `keys` (root, 1A252h) is the keyboard poll every menu calls (the menus do not flip
  pages through 17408h).

The checks:
- each run ends at its last snapshot;
- consecutive snapshots differ;
- every snapshot passes the image proof;
- the last snapshot's RAM (all 4 MB), VRAM, DAC and any written file equal
  `manifest/milestones.sha256`.

A passing run is deleted. `make dos-reference-sabotage` (`tools/test_reference.py`) plants
13 defects into copies of real runs and requires each to be caught. The whole set takes
69 s with jobs on half the cores (MEASURED, its ledger record).

| Milestone | Reached by | Scene (VRAM rendered with `tools/snap_png.py`) |
|---|---|---|
| m01-boot | the unpacked entry, then the protected-mode entry | text mode |
| m02-logo | 120 frames | the NovaLogic logo |
| m03-title | 580 frames | the title helicopter |
| m04-attract-external | 1,030 frames | attract flight 1, external view |
| m05-attract-cockpit | 1,480 frames | attract flight 1, cockpit |
| m06-attract-second | 2,380 frames | attract flight 2 |
| m07-pilots | Enter at frame 685 | the pilot roster |
| m08-main-menu | Up, Up, Enter (pilot Samuel Stinger) | the main menu |
| m09-briefing | Enter ×3: Begin Mission, Comanche Training, Oil Tank Holiday | the briefing |
| m10-mission-start | Enter ("I accept"), 90 frames | on the pad in the cockpit; `COMANCHE.NAM` pinned, as installed |
| m11-flight | `e` (collective up) ×12, Up held, Space (fire) twice | in flight at about 320 ft |
| m12-flight-f2 | F2, 60 frames after m11's keys | the left display switched from the camera to the radar |
| m13-joystick | after m11's keys: Esc, Control, Normal Joystick; J and the calibration (centre, Space, the stick to each extreme, Space); the stick right (+600), button 1, F1 | in flight on the joystick: its type '2', calibrated 18–960 with the centre at 489, the stick reading 771 |
| m14-flightstick | as m13 with Flightstick w/Throttle, the throttle (joystick B's Y) swirled too; the throttle down (−1000), the stick forward (−400), button 1, F1 | in flight on the throttle: type '1', axis mask 0Bh, the throttle reading 18, the stick 300 |
| m15-weapons | after m11's keys: F3–F10 (both displays' modes), Z, X, C, V, B, N (each weapon) each fired with Space, Tab twice (the target), keypad 5 (fire), then Options' three toggles (horizon, HUD indicators, compass) | in flight with the HUD off; both weapon routines no milestone had run (0 and 5) and the F4–F6 displays run |
| m16-detail-low | after m11's keys: Esc, Detail, the third item (Clouds, by the menu's order: INFERRED; the name is older) | in flight with no clouds |
| m17-large-pixels | after m11's keys: Esc, Detail, the fourth item | in flight at half resolution (the large-pixel renderer, self-modified: [static map](static-map.md)) |
| m18-abort | after m11's keys: Alt-A (Abort Mission) | back at the title; the roster `COMANCHE.NAM` rewritten (1,450 bytes, pinned) |
| m19-exit | after m11's keys: Alt-Q (Exit to DOS), held 50,000 instructions (the game is gone 170,000 after the press, before the default hold's release, which arms the snapshots) | in real mode on the way out: at (root, 0C06h), the switch back from protected mode, and at (root, 0C63h), just short of the INT 21h 4Ch; text mode 3, the closing message printed |
| m20-overview | after m08's keys: down ×3, Enter (RAH-66 Overview) | the overview's first page: its picture loaded by a call with the name inline |
| m21-detail-high | after m11's keys: Esc, Detail, Detail High, Esc | in flight at high detail, applied on leaving the menu |
| m22-detail-low | after m11's keys: Esc, Detail, down ×2 (Detail Low), Enter, Esc | in flight at low detail, applied on leaving the menu |
| m23-about | after m11's keys: Esc, Enter (Game, About Comanche) | the about box over the flight |
| m24-stats | after m08's keys: down, Enter (Your Stats), then Esc at its key wait (root, 2A6D6h) | back at the main menu after the pilot's record (the stats screen's wait changes no RAM, so its snapshots cannot advance) |
| m25-demo | after m08's keys: down ×4, Enter (Demo) | the demo flight from the menu |
| m26-credits | after m08's keys: down ×5, Enter (Credits) | the credits page at its key wait (root, 2A8AFh): no frame or menu poll runs there |

m13 and m14 run with a joystick (`pc_run.py --joystick`, the owner's choice of
2026-11-29): a four-axis gameport, both sticks centred at the arm, its axes and buttons set
by visit count like the keys (`tools/patches/dosbox-x-com-joystick.patch` and
`dosbox-x-com-joystick-b.patch`), every 201h access logged (`trace/joystick.csv`). DOSBox-X
times the one-shots in emulated time (its default). The other milestones have none: 201h
reads FFh.

With no input the attract loop is: the logo (frames 100–200), the title helicopter
(300–800), flight 1 (900–1600), the RAH-66 info screen (1700–1900), flight 2 (2000–2800),
then again (MEASURED, frames counted at the flip).

The gameplay milestones m15–m19 were chosen by coverage (port plan F6): each runs code no
earlier milestone ran (`tools/route_gain.py`, [open work](open-work.md)). m20–m26 are the
menus' other screens, after the owner's report that several stopped the image.

**Reproduction.** Two invocations with different run names give all 78 pins equal
(MEASURED). The run's C: is mounted by the relative path `c` from the run directory. With
the absolute path, one byte of shell residue below the game, at 66FA8h, varied with the
host path (MEASURED by diffing RAM across run names). So pins taken in a checkout at
another path would not have matched.

**The image proof** (`tools/load_image.py`, the model in `tools/root_model.py`). All
MEASURED:
- The loader is LZEXE 0.91 (`tools/unlzexe.py`), loaded at segment 0824h. Its stub
  copies itself to paragraph load + CS + inc, here linear 66D70h–66F24h. From there it
  unpacks the image up from the load segment, adds the load segment to each relocation
  word, and jumps to the unpacked entry, (root, 09BCh).
- At that entry, all 387,584 image bytes equal the model, and the stub wrote every one.
- At every later snapshot, each byte that differs from the model has a CPU writer:
  - the game's code (data, or self-modified executed bytes: 580 by 195 writers in
    m10-mission-start);
  - system code (BIOS, DOS and interrupt frames on the game's stack);
  - or the traced DOS read that put it there.

  A byte the stub wrote last must equal the model.

The real-mode code builds a GDT at (root, 0), limit 3Fh, and an IDT at (root, 70h), limit
7FFh. It enters protected mode at (root, 2D38h) with CS = 20h. The descriptors, which
every snapshot after that must match:

| Selector | Base | Limit | Kind |
|---|---|---|---|
| 08h | load + 1800h | FFFFFh pages | 32-bit data |
| 10h | load | FFFFh | 16-bit code (the real-mode image) |
| 18h | load + 1800h | FFFFh | 16-bit data |
| 20h | load + 1800h | FFFFFh pages | 32-bit code |
| 28h | A0000h | FFFFh | data (the VGA window) |
| 30h | 0 | FFFFFh pages | flat data |
| 38h | the locked XMS block (its linear address kept at (root, 48h)) | FFFFFh pages | data |

So a 32-bit offset is (root, EIP + 1800h). Every IDT gate is a 32-bit interrupt gate into
20h or, once the game installs them, a 16-bit interrupt gate into 10h, and each targets the
image.

## The host references (gate 5)

`make host-ref` (`tools/reference.py --host`) records every milestone, m01-boot to
m26-credits, as the generated program's references, kept as `ref/dosbox/runs/host-<milestone>`:
- hardware interrupts only at the frozen poll points (`COM_POLLS`), each logged as an
  `irq` event with its service-event index and the poll point's visits since that event;
- every 3DAh read (`retrace.csv`) and every other port read by module code
  (`port-reads.csv`, `tools/patches/dosbox-x-com-port-reads.patch`), as runs in order;
- the service log (`svc`, `svc_ret`) and the file reads, as in gate 1.

Their RAM, VRAM and DAC pins are `manifest/host-milestones.sha256`; two recordings gave
all 78 pins equal (MEASURED, under different names). The game runs with interrupts gated
this way. In m04-attract-external (MEASURED): 3,813 interrupts at poll points (3,542
IRQ0, 271 IRQ7), 849 service events each way, 2,333 port-read runs (PIT channel 2, port
61h, the gameport, the PIC mask, the Sound Blaster DSP, the OPL status and VGA register
reads) and 892,218 retrace runs (21.9 M reads).

Up to m04 the game calls, in real mode: INT 21h functions 09h, 25h, 35h, 3Dh, 3Eh, 3Fh,
48h and 4Ah, INT 2Fh 4300h and 4310h (XMS), INT 10h 00h, and INT 08h twice (MEASURED,
the service log). Aborting a mission (m18-abort) adds INT 21h 3Ch and 40h: the roster
`COMANCHE.NAM` created and written whole, 1,450 bytes, then closed (MEASURED). The exit
to DOS (m19-exit) adds INT 10h 00h with mode 3 (its BIOS data: mode 03h, page size
1000h, 25 rows, INT 43h at C000:01E9h; MEASURED), INT 21h 09h's closing message (a
thank-you and the publisher's copyright and trademark lines, 144 bytes, at (root,
083EBh)), INT 21h 2524h, the XMS driver's 0Dh, 0Ah and 06h through its far entry (root,
0CC0h), and INT 21h 4C00h at (root, 0C67h). The reference stops at its last snapshot,
two instructions (sti, mov ax, 4C00h) short of the 4Ch.
