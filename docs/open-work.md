# Open work

In the order of the [port plan](port-plan.md#steps); the step numbers are the plan's.
Steps 1–12 and 14 are done:
- the disks are inventoried (`make inspect`, [source inventory](source-inventory.md));
- the patched reference DOSBox-X builds and is tree-checked (`make dos-emulator`,
  `make dos-tree`);
- the original installs and configures (`make dos-install`, `make dos-control`,
  `make dos-configure`; `make dos-play` and `make dos-shell` open it);
- step 4's figures are in [feasibility](feasibility.md);
- the owner's choices from the decision round are in [design](design.md);
- P0 (step 6) imported X-Wing's translator, runtime, Amiga layer and harness
  ([upstream](upstream.md)), and every check runs through the result ledger (`make
  affected`). The 386 front end, back end, runtime and harnesses below replace X-Wing's,
  which are retired: `make test` and `make test-sabotage` are the 386 corpora;
- P1 (step 7), the reference loop: `make dos-reference` reaches eighteen milestones from boot
  to flight by guest state, two of them on the joystick and four on gameplay chosen by
  coverage. Their RAM, VRAM, DAC and file pins reproduce, and
  every snapshot passes the image proof over the LZEXE unpack and the protected-mode
  layout. `make dos-reference-sabotage` catches 13 planted defects
  ([feasibility](feasibility.md#the-reference-loop-and-the-root-image-gate-1)).
- P2 (step 8), the static and live map ([static map](static-map.md)): `make map`
  decodes the root in its three code modes, agrees with the traces of eighteen milestones
  (boot to flight and the gameplay) with no executed byte unclassified, and maps:
  - the extender, both modes' interrupts, the surface, the memory above 1 MB and the
    self-modified code;
  - the frame counter: written, never read, so motion is per frame.
  The sync set is frozen in `manifest/sync-set.txt` (`polls=7a91d7cfed46083e`).
  `make map-sabotage` catches 14 planted defects.
- P3 (step 9), x86 semantics ([translator design](translator-design.md#comanches-front-end-p3)):
  the 386 decoder and IR cover every opcode of the map in its three code modes. The
  decoder matches Capstone on all 34,161 decoded starts (`tests/test_decode386.py`), and
  the differential against Unicorn is clean (`tests/x86_386.py`; real mode on x86-16, 16-
  and 32-bit protected mode on x86-32 under the game's GDT). `tests/x86_386_sabotage.py`
  catches one planted defect per opcode (274) and 17 targeted ones. All three run in
  `make test` and `make test-sabotage`.
- P4 (step 10), the 68020 back end ([translator design](translator-design.md#comanches-back-end-p4)):
  every form of the map lowers to 68020 under the little-endian contract, and gate 3's
  corpora match Unicorn's x86 on Unicorn's 68020 (`tests/m68k_386.py`, 84,853 cases).
  `make gen386` generates the root as one program (4,973 blocks, every executed start
  covered), assembles it and passes its audit (`tests/audit386.csv`). Every generated
  block matches the oracle from random states (`tests/m68k_prog386.py`, 14,928 cases, the
  self-modified fields random).
  The sabotage catches one plant per opcode (274), 22 targeted plants, 10 program plants
  and 5 audit plants.
- P5 (step 11), the first vertical slice ([translator
  design](translator-design.md#comanches-runtime-p5)): the host references (`make
  host-ref`, [feasibility](feasibility.md#the-host-references-gate-5)); the runtime on the
  386 contract and the host lockstep from m01-boot to m04-attract-external (`make
  t-host386`, `t-sab-host386`); the same replay on the 68030 model to
  m04-attract-external, gate 5's named point (`make t-amiga386`, `t-sab-amiga386`); IRQ0
  at the poll points and the handler's measured footprint (`tests/irq_footprint386.py`).
- Step 12, the first target profile and CPU check: the live runtime runs from the DOS
  loader with nothing replayed, on the host (`make t-load386`, `make t-live386`) and on
  the 68030 model on CIA-B's timers (`make t-amiga-live386`). The A1200 image
  (`amiga/out/Comanche.exe`, `./run.sh`) shows the game from the takeover, a frame equal to
  the reference's m02-logo frame, takes a key and plays the sound, with the sprites blank
  (`make smoke`, [translator design](translator-design.md#comanches-runtime-p5)). The
  keys reach the game through the keyboard controller's model, port 60h and IRQ1; the
  AdLib music plays through the FM re-hoster (`make t-fm`) and the Sound Blaster stream on
  one Paula voice (`make t-sb-stream`). The target profile is in
  [feasibility](feasibility.md#the-target-profile-step-12).
- Step 14, P7 the platform ([translator design](translator-design.md#comanches-runtime-p5)),
  each surface checked against the reference:
  - the display: the field task shows the page the game's flip makes current; frames
    equal the reference's on the image (m02-logo, `make smoke`), in the live host run's
    menus (`make t-live386`) and at every milestone of the lockstep (`make t-host386`);
  - the keyboard: port 60h and IRQ1 (step 12), in the lockstep of m07–m18 and the smoke;
  - the joystick ([design](design.md), Input): the gameport's model (`gameport386.c`)
    against every one-shot of the joystick milestones m13-joystick (Normal Joystick) and
    m14-flightstick (Flightstick w/Throttle), recorded on the patched reference with
    their calibration and flight (`make t-gameport`); the game's handling of it in the
    lockstep of both; port 2's joystick on the image, digital or analog with the
    throttle on port 1 (the `ANALOG` option), reaching the game in the smoke. The 1992
    release has no mouse support (MEASURED);
  - the sound: the AdLib music against Nuked OPL on four sound references (`make t-fm`),
    the Sound Blaster blocks against the reference's DSP writes in the live host run
    (`make t-live386`) and chained on Paula (`make t-sb-stream`), both in the smoke.

Step 13, P6 the whole game (gate 6, [phases](phases.md)), is in progress:
- done: the lockstep against the host references is clean over all eighteen milestones,
  m01-boot to m18-abort, each from the entry (`make t-host386`, the longest about 210 s,
  MEASURED), the keyed ones (m07–m18) on the reference's IRQ1s and 60h reads, the
  joystick's (m13, m14) on its 201h reads, and m18's roster file equal to the reference's;
  the program covers every executed start of them, and the audit reports the HLE share:
  0 of 30,328 executed starts, `annotations/hle.csv` holding only the LZEXE stub (`make
  gen386`). m12-flight-f2 (F2 in flight, the radar display) is the route that crashed the
  image: its code was untraced until it joined the map's corpus;
- done: the first gameplay milestones, chosen by coverage (port plan F6, owner
  2026-11-29): `tools/route_gain.py` measures what a candidate run executes beyond the
  corpus, and each milestone was kept for its gain. m15-weapons (both displays' modes,
  every weapon fired, the target, the HUD toggles), m16-detail-low, m17-large-pixels and
  m18-abort (Abort Mission to the title) took the corpus from 20,739 to 30,328 executed
  starts, and the indirect sites reached from 272 of 373 to 371 of 374 (MEASURED). They
  found and settled three things the image would have stopped on: the large-pixel
  renderer is self-modified (an `annotations/self-modifying.csv` row); a key during the
  abort's DOS call enters a real-mode IRQ1 handler the map had not decoded (the sync set
  re-frozen once for its two mode switches, every host reference re-recorded, the
  fourteen earlier pins equal); the abort rewrites `COMANCHE.NAM` (DOS 3Ch and 40h in the
  runtime and on the Amiga);
- the next gameplay milestones, by the same measure: 3,670 decoded starts and 3 indirect
  sites no milestone reaches (`tools/route_gain.py`, MEASURED). The largest runs are
  (root, 1E347h–1F07Bh), 781 starts beside the second unrolled renderer; the 16-bit gates
  and thunks (root, 0C06h–1574h), 524; and the object routines around (root, 081D5h),
  325, whose types 4, 5, 8 and 9 no milestone meets. Candidates: combat (a target hit
  and destroyed), being shot down and crashing, a mission completed and its debrief,
  other missions, the remaining menu items (sound and music off, Detail High, Save Menu
  Settings, which writes a file) and Exit to DOS, whose exploratory run executed
  real-mode bytes at (root, 0CC0h–0CDFh) the map does not decode yet (MEASURED). A
  recorder of the owner's play (`make dos-record`) is built only if one of them cannot
  be scripted;
- resume (F2) is not built: with every milestone running from the entry in parallel, the
  longest takes about 210 s (MEASURED). It is built when a milestone makes it pay.

The display shows 200 of the game's 240 rows (the owner's screenshots, 2026-11-29: the
title's logo and the attract flight cut off at the bottom). The game's mode is BIOS mode
12h's 480-line timing with its CRTC table at (root, 174DDh) written over it: 09h = 41h
(each row scanned twice), 13h = 50h, then 29h, 14h = 00h, 17h = E3h; 06h, 07h, 10h and
12h stay mode 12h's, so 240 rows of 320 (DERIVED from the code; the reference's CRTC
state to be MEASURED). `vga386.c` (`SHOWN_LINES 200u`) and the Amiga display
(`platform386.c`'s 320x200 chunky frame, `DisplayQueue.h`, `Comanche.cpp`'s
`SCREEN_HEIGHT`) assume 200, so the bottom 40 rows never reach the screen. The
lockstep compares all 256 KiB of VRAM and missed it; the smoke's frame check compares
the shown rows. The fix: the shown height from the CRTC (vertical display end over the
scan doubling), a 320x240 AGA screen, and a smoke frame check over all 240 rows against
the reference's, with a plant that shows 200.

The ledger's idle stop misses short-lived children: `group_cpu` samples `ps` every
`CPU_POLL`, and a child that exits between two samples is never counted, so
`tools/test_ledger.py`'s churn control (twelve `python -c pass` runs) is stopped as
idle (MEASURED twice on 2026-11-29, once on a quiet machine). macOS `ps -S` sums exited
children into their parent (INFERRED fix). `tools/ledger.py` is an input of every
check, so the fix reruns them all: do it with the next full run.

[Upstream](upstream.md) lists what came from the earlier ports and every local change.
The efficiency rules F1–F11
([port plan](port-plan.md#how-this-port-stays-fast)) apply to every item.

Steps 15–16 of the [port plan](port-plan.md#steps) become items here as each phase starts
([phases](phases.md)).
