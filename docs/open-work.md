# Open work

In the order of the [port plan](port-plan.md#steps); the step numbers are the plan's.
Steps 1–12 and 14 are done, and step 15's 0.1 package is built and audited: what each
delivered and how it is checked is in `AGENTS.md`, [feasibility](feasibility.md),
[static map](static-map.md), [translator design](translator-design.md),
[release](release.md) and [upstream](upstream.md). The efficiency rules F1–F11
([port plan](port-plan.md#how-this-port-stays-fast)) apply to every item.

Step 13, P6 the whole game (gate 6, [phases](phases.md)), is in progress. The lockstep is
clean over all twenty-six milestones, m01-boot to m26-credits (`make t-host386`). Left:
- the next gameplay milestones, chosen by coverage (port plan F6, `tools/route_gain.py`):
  3,408 decoded starts and 1 indirect site no milestone reaches (MEASURED). The largest runs:
  - (root, 1E347h–1F07Bh), 781 starts: the sky routine entered at 1E1B0h (the attract
    flights draw it) and its plain fill when the sky picture's pointer (19D34h, loaded
    from SKY2.RLE at (root, 080D0h)) is null; the sky routines are picked through a table
    by the Detail settings (18750h in m17, the fill at 18E0Eh in m16, which m16 reaches
    though its snapshots hold the pointer: untraced) (DERIVED);
  - the 16-bit gates and thunks (root, 0E00h–13EDh), 436;
  - (root, 08480h–086CAh), 294: the head of a 255-step unrolled column fill (mov
    [ecx],al; inc ch) that the terrain renderer's `jmp ebx` sites (root, 0C805h ...)
    enter by span height; the corpus reaches spans of 108 rows, the rest needs taller
    ones (terrain filling most of a column) (MEASURED: tmp/map's classes and indirect
    targets).
- the missions: no mission is a milestone yet. Each mission's briefing and first flight,
  the training ones and Operation Maximum Overkill's selectable ones, is the next route
  to record; the locked (red) ones load the same `mission.dta` code with other object
  types (INFERRED).
- the keys the game handles whose handlers no milestone runs (DERIVED, tmp/map and the
  program's blocks, 2026-11-30): ' ; 2–5 8 KP* F11 F12 I O, the event forms of Q A W S
  M, and Alt-P (a screenshot to SNAP_001.PCX: DOS 3Ch, 40h, 3Eh and the VGA read ports,
  all in the runtime). None reaches an untraced interrupt or port, and every indirect
  target they can reach is a leader; a key milestone per view and for Alt-P would make
  this MEASURED. The owner pressed 2–5, 8, F11, F12, ; (chaff) and ' (flares) on the
  image without a stop, and every Detail entry worked (2026-12-04). I and O record and
  save the attract demo (demo1.scr) only behind a developer toggle (root, 278A2h)
  (DERIVED). Ctrl-Alt-Del resets the machine (64h FEh), a named stop.
- other candidates: a crash itself, being shot down, a mission completed and its debrief
  (the owner flew into a hill and was shot down on the image without a stop, a damaged
  cockpit screen included, 2026-12-04; neither is a milestone).
  A recorder of the owner's play (`make dos-record`) is built only if one of them cannot
  be scripted. For scripting them (DERIVED, the code): the IRQ1 handler (root, 03390h)
  keeps a byte per scan code at 1A80h (held below 80h); E and D step the collective
  (19E15h) by 16; the keypad and arrows set the cyclic (roll 19E58h, pitch 19E5Ch) to
  +-350 while held, self-centring; the pitch attitude (19D58h) reaches its cap in about
  35 frames; 19F60h selects the attract's playback of recorded keys and cyclic (buffer
  2DDF0h) or a recording mode. Up held 400M instructions gives SPEED 175 a frame after
  its release. Routes measured to add next to nothing (MEASURED): forward flight 0
  starts; flying at an enemy and firing four Hellfires 0; Detail entries 1, 2, 5 and 6,
  12; a soft landing 4; nose down at full collective 0.
- resume (F2) is not built: with every milestone running from the entry in parallel, the
  longest takes about 210 s (MEASURED). It is built when a milestone makes it pay.

The ledger's idle stop misses short-lived children: `group_cpu` samples `ps` every
`CPU_POLL`, and a child that exits between two samples is never counted, so
`tools/test_ledger.py`'s churn control (twelve `python -c pass` runs) is stopped as
idle (MEASURED twice on 2026-11-29, once on a quiet machine). macOS `ps -S` sums exited
children into their parent (INFERRED fix). `tools/ledger.py` is an input of every
check, so the fix reruns them all: do it with the next full run.

Step 15, P9 the 0.1 alpha package ([release](release.md), [whdload](whdload.md)), left:
the Amiga joystick's directions,
pin 9's button, the `ANALOG` pot counters and port 1's throttle reaching the gameport in
a test (an emulated port 2 with a scripted stick, then the owner's real hardware for the
analog stick and throttle; the owner flew on the digital stick in port 2 on 2026-12-04,
then calibrated; the uncalibrated digital stick on the shipped `COMANCHE.MNU` is checked
through the game's routine, not yet flown by the owner); the WHDLoad quit key (keypad `(`) and the Workbench stop requester
are not exercised by a test (no scripted key or requester on the model yet).

Step 16, P8 speed (gate 7, [phases](phases.md)): on the cycle-exact 68030 model the 0.1
image's demo flight took 768 ms a frame, its load 15.3 s and the title's flight 114 ms a
shown frame ([feasibility](feasibility.md#the-demo-profile-step-16)); after 16w the demo
flight takes 206 ms, the load 5.4 s, the title's flight 41 ms, the demo's view switch
0.94 s (the original's 0.1 s), the pilot selector's cursor 0.08 s (the original's 20 ms)
and the main menu's 0.10–0.12 s (MEASURED, every step's A/B in
[feasibility](feasibility.md#the-steps-a-b)). The owner's plan of 2026-12-03 (16r–16x)
is done. Price each new step from the profile. Consider a native twin after the
translator and runtime paths that compete for the same gain (port plan F9).
Keep its fidelity gates green, catch a new plant, and measure against its parent's image
with the meter (`tools/perf_meter.py`) and the profile window
(`tools/perf_flight.py --after-open DEMO1.SC --captures 8`). The window after 16w
(MEASURED, fields 1,138–1,938, 93 flips): the terrain twin (`hle_terrain`) 36.3%, the
field task (`amiga386_field`) 10.2%, the c2p 8.9%, `rt_vga_string` 4.6%, the sort twin
about 3.6%, the sky twin 2.5%, `plat_now` 2.4%, `vga_status_at` 1.8%, `rt_out16` 1.6%;
generated code 16.9% (the guest's own routines, the largest 2.9%).

**Opening cockpit flight.** MEASURED on `efb55c0`'s A1200 test image and the pinned
cycle-exact 50 MHz 68030. Captures 1 and 2 of `tools/perf_flight.py OUT --after-open
DEMO1.SC --fields 100 --captures 3` cover the steady window at fields 1,254–1,454,
before `CONSOL5S.PCX`. They contain 198 complete fields and 19 display handoffs.
The median gap between handoffs within each capture is 220 ms. Aim first for 200 ms.

1. **Build a cockpit A/B meter.** Extend `tools/perf_meter.py` to time the same guest
   flips in both images, initially flips 10–25 after `DEMO1.SCR`. Verify the window
   is after the banks are ready and before `CONSOL5S.PCX` opens. Count actual display
   handoffs and report the mean and median gaps as well as the time for the matched
   flips. Run two parent and two candidate trials per change on the same preset.
   Prototype a change once its profile price is at least twice the measured noise
   (F9), and keep it only if the matched A/B confirms a gain above that threshold.
2. **Simplify terrain draw setup.** At roughly 8,460 spans per displayed frame,
   draw setup, including stub decoding, takes 11.9% of the steady window and the
   row-writing loops take 2.7%.
   In `src/hle386/terrain.s`'s `TR_DRAW`, price caching the biased row destination
   and column bits in the decoded-stub table. Preserve generation invalidation,
   guest stack writes, row wrap, and poll exits. Run the terrain boundary oracle,
   a row-wrap plant, and the affected cockpit and Detail locksteps.
3. **Measure repeated map cells.** Map stepping, projection, and the horizon
   compare take 11.8%, with roughly 33,000 probes per displayed frame. Count adjacent
   probes of the same cell on each half of the march. If the savings justify a
   guard, try reusing the map height within an uninterrupted slice. Check aliases,
   re-read after a poll exit, and preserve projection and comparison order. Check
   both scan directions, coordinate wrap, and interrupt exits with the terrain oracle.
4. **Convert narrower spans.** The display field task and c2p take 16.9%. Count
   changed 32-pixel groups in successive cockpit frames and track pending changes
   per bitmap. If the skipped conversion pays for the comparisons and extra calls,
   send 32-pixel-aligned spans from `platform386.c` through `DisplayQueue` to the
   existing c2p. Compare all 320×240 pixels and the palette on both bitmaps through
   a view switch, then run `make smoke`.
5. **Narrow the VGA string path.** `rt_vga_string` takes 5.8%. Count copies by guest
   site, length, plane mask, and write mode. If short forward single-plane copies
   dominate, prototype a guarded path in `src/runtime386/entry386.s` that skips
   the generic plane loop and copy setup. Check destination bytes, VGA latches,
   and final guest registers against the current path and DOSBox-X. Reprofile the
   panel scaler at (root, 171AFh) and the view copy at (root, 0929Bh) before deciding
   whether either warrants a native twin.

Reprofile the same cockpit window after each accepted change to price the next item.

- not now (owner, 2026-12-03: the title is fine after 16q's first field,
  [feasibility](feasibility.md#the-steps-a-b)), measured and not built: the logo's
  rise is a CRTC scroll (MEASURED: 152 flips over fields 304–546 alternate the two pages
  at 0001h and 7D01h and move the start two rows, 164 bytes, a flip; line compare off),
  which the field task's shadow by screen row converts as changed rows. A planar copy of
  VGA memory in Chip RAM, shown by bitplane pointers at the start (a copy for each start
  modulo the stride: 1 and 21 here; 733 lines of 82 bytes in use, about 270 KB as 8
  planes of 336 pixels), converts only the lines whose bytes changed: over the title's
  183 shown frames (fields 332–874) 44.2 rows a frame against 85.3 now (the c2p's, both
  bitmaps' changes), the scroll 21.2 against 83.3, the hover 85.0 against 88.9; with
  changed 32-pixel column spans 17.5 row-equivalents a frame (spans in today's path:
  55.5). Both leave the unchanged-row compare (9.3% of the title); marks from the VGA
  model's writes would replace it. Whole-row caching saves no row conversions in
  the flight, where every row changes.
- not now: asynchronous IRQ0 (the owner's condition of 2026-11-20: the poll checks cost
  1.8% of the flight, 3.5% of the load, below the items above); the sound's synthesis
  and channels (2.2% of the 0.1 image's flight); the title's retrace wait (17.9%, a wait
  the game makes) and the flight's at the flip (root, 17482h) (about 4% after 16q, 283
  reads of 3DAh a flip).

Step 17, the update executable (owner, 2026-12-04; [port plan](port-plan.md#step-17-the-update-executable)),
after the 0.4 release: the port rebased on `C1.EXE` from `Cmom3h.zip` for Haze, Reflections
and Top Speed Lock. First its probe (17a) under the reference DOSBox-X; the extender's
approach (17e) goes to the owner after it.
