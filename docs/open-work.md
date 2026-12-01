# Open work

In the order of the [port plan](port-plan.md#steps); the step numbers are the plan's.
Steps 1–12 and 14 are done, and step 15's 0.1 package is built and audited:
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
- P1 (step 7), the reference loop: `make dos-reference` reaches twenty-six milestones from boot
  to flight by guest state, two of them on the joystick, five on gameplay chosen by
  coverage and seven on the menus' other screens. Their RAM, VRAM, DAC and file pins reproduce, and
  every snapshot passes the image proof over the LZEXE unpack and the protected-mode
  layout. `make dos-reference-sabotage` catches 13 planted defects
  ([feasibility](feasibility.md#the-reference-loop-and-the-root-image-gate-1)).
- P2 (step 8), the static and live map ([static map](static-map.md)): `make map`
  decodes the root in its three code modes, agrees with the traces of twenty-six milestones
  (boot to flight, the gameplay and the menus) with no executed byte unclassified, and maps:
  - the extender, both modes' interrupts, the surface, the memory above 1 MB and the
    self-modified code;
  - the frame counter: written, never read, so motion is per frame.
  The sync set is frozen in `manifest/sync-set.txt` (`polls=7a91d7cfed46083e`).
  `make map-sabotage` catches 14 planted defects.
- P3 (step 9), x86 semantics ([translator design](translator-design.md#comanches-front-end-p3)):
  the 386 decoder and IR cover every opcode of the map in its three code modes. The
  decoder matches Capstone on all 34,170 decoded starts (`tests/test_decode386.py`), and
  the differential against Unicorn is clean (`tests/x86_386.py`; real mode on x86-16, 16-
  and 32-bit protected mode on x86-32 under the game's GDT). `tests/x86_386_sabotage.py`
  catches one planted defect per opcode (274) and 17 targeted ones. All three run in
  `make test` and `make test-sabotage`.
- P4 (step 10), the 68020 back end ([translator design](translator-design.md#comanches-back-end-p4)):
  every form of the map lowers to 68020 under the little-endian contract, and gate 3's
  corpora match Unicorn's x86 on Unicorn's 68020 (`tests/m68k_386.py`, 84,853 cases).
  `make gen386` generates the root as one program (5,163 blocks, every executed start
  and every entry of the computed-jump table covered), assembles it and passes its audit (`tests/audit386.csv`). Every generated
  block matches the oracle from random states (`tests/m68k_prog386.py`, 14,928 cases, the
  self-modified fields random).
  The sabotage catches one plant per opcode (274), 22 targeted plants, 10 program plants
  and 6 audit plants.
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
    throttle on port 1 (the `ANALOG` option): only fire button 1 reaches the game in a
    test (the smoke's `JOYAT`). The 1992 release has no mouse support (MEASURED);
  - the sound: the AdLib music against Nuked OPL on four sound references (`make t-fm`),
    the Sound Blaster blocks against the reference's DSP writes in the live host run
    (`make t-live386`) and chained on Paula (`make t-sb-stream`), both in the smoke.

Step 13, P6 the whole game (gate 6, [phases](phases.md)), is in progress:
- done: the lockstep against the host references is clean over all twenty-six milestones,
  m01-boot to m26-credits, each from the entry (`make t-host386`, the longest about 210 s,
  MEASURED), the keyed ones (m07–m26) on the reference's IRQ1s and 60h reads, the
  joystick's (m13, m14) on its 201h reads, m18's roster file equal to the reference's,
  and m19 run on to the game's own exit; the program covers every executed start of
  them, and the audit reports the HLE share: 0 of 30,599 executed starts,
  `annotations/hle.csv` holding only the LZEXE stub (`make gen386`). m12-flight-f2 (F2 in
  flight, the radar display) is the route that crashed the image: its code was untraced
  until it joined the map's corpus;
- done: the gameplay milestones, chosen by coverage (port plan F6, owner 2026-11-29):
  `tools/route_gain.py` measures what a candidate run executes beyond the corpus, and
  each milestone was kept for its gain. m15-weapons (both displays' modes, every weapon
  fired, the target, the HUD toggles), m16-detail-low, m17-large-pixels, m18-abort (Abort
  Mission to the title) and m19-exit (Exit to DOS) took the corpus from 20,739 to 30,453
  executed starts, and the indirect sites reached from 272 of 373 to 376 of 377
  (MEASURED). They found and settled what the image would have stopped on: the
  large-pixel renderer is self-modified (an `annotations/self-modifying.csv` row); a key
  during the abort's DOS call enters a real-mode IRQ1 handler the map had not decoded
  (the sync set re-frozen once for its two mode switches, every host reference
  re-recorded, the fourteen earlier pins equal); the abort rewrites `COMANCHE.NAM` (DOS
  3Ch and 40h in the runtime and on the Amiga); the exit sets text mode 3, prints its
  closing message, frees its XMS block and ends with DOS 4Ch (the runtime's mode 3, XMS
  0Ah, 0Dh and 06h, 4Ch to the platform's hand-back);
- done: the menus' other screens (the owner's report of 2026-11-30: Credits, RAH-66
  Overview, and Detail High and Low applied with Esc stopped the image): m20-overview,
  m21-detail-high, m22-detail-low, m23-about (Game, About Comanche), m24-stats (Your
  Stats, back to the menu), m25-demo and m26-credits. Each loads a file by a call with
  its name inline, and resumes past the name: an executed start no static transfer
  reaches, so no leader until a milestone executed it (the runtime's "a transfer to an
  image offset that is no leader", MEASURED in the host lockstep at (root, 2A8E1h, 27AC5h,
  27AFEh)). The corpus took them to 30,599 executed starts, the program five trace entries
  more (`tests/audit386.csv`); the sync set held (677 points). m16-detail-low, by the
  menu's order (Detail High, Medium, Low, then Clouds and Small Pixels, the cursor on the
  first: m17's four downs are Small Pixels), toggles Clouds (INFERRED; its name kept
  until a snapshot's state confirms it);
- the next gameplay milestones, by the same measure: 3,408 decoded starts and 1 indirect
  site no milestone reaches (`tools/route_gain.py`, MEASURED). The largest runs:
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
  The flight controls are found (DERIVED, the code): the IRQ1 handler (root, 03390h)
  keeps a byte per scan code at 1A80h (held below 80h); E and D step the collective
  (19E15h) by 16; the keypad and arrows set the cyclic (roll 19E58h, pitch 19E5Ch) to
  +-350 while held, self-centring; the pitch attitude (19D58h) reaches its cap in about
  35 frames; 19F60h selects the attract's playback of recorded keys and cyclic (buffer
  2DDF0h) or a recording mode. Scripted flight works: Up held 400M instructions gives
  SPEED 175 a frame after its release (m11's 20M is too short, and the speed is gone by
  200 frames on). Each of these routes adds next to nothing (MEASURED): forward flight
  0 starts; flying at an enemy and firing four Hellfires 0 (combat's code is in the
  attract flights); Detail entries 1, 2, 5 and 6, 12; nose down with the collective
  lowered, a soft landing, 4 (the collective's lower clamp); nose down at full
  collective 0. A hill flown into stopped the image
  at an untraced entry of the renderer's unrolled run (root, 0878Ch; the owner, 2026-11-30):
  every entry of `annotations/computed-jumps.csv` is now a leader. Accepting Operation
  Maximum Overkill's Werewolves on Patrol stopped it at an unexecuted object handler
  (root, 250D0h; the owner, 2026-11-30): the stored code pointers and the resume points
  past inline names are leaders too: 16 unexecuted entries became leaders, the mission's load and
  losing one among them ([translator design](translator-design.md#comanches-back-end-p4)).
  No mission is a milestone yet: each mission's briefing and first flight, the training
  ones and Operation Maximum Overkill's selectable ones, is the next route to record
  (`tools/route_gain.py`); the locked (red) ones load the same `mission.dta` code with
  other object types (INFERRED). Key 2 in flight stopped it at view 2's routine (root,
  9490h; the owner, 2026-11-30): views 2–5 are `annotations/entries.csv` seeds. The keys
  the game handles whose handlers no milestone runs (DERIVED, tmp/map and the program's
  blocks, 2026-11-30): ' ; 2–5 8 KP* F11 F12 I O and the event forms of Q A W S M, and Alt-P (a
  screenshot to SNAP_001.PCX: DOS 3Ch, 40h, 3Eh and the VGA read ports, all in the
  runtime); none reaches an untraced interrupt or port, and every indirect target they
  can reach is a leader. Ctrl-Alt-Del resets the machine (64h FEh), a named stop. A key
  milestone per view and for Alt-P would turn this into MEASURED. Candidates left: a crash itself, being shot down, a
  mission completed and its debrief; a recorder of the owner's play (`make
  dos-record`) is built only if one of them cannot be scripted;
- resume (F2) is not built: with every milestone running from the entry in parallel, the
  longest takes about 210 s (MEASURED). It is built when a milestone makes it pay.

The ledger's idle stop misses short-lived children: `group_cpu` samples `ps` every
`CPU_POLL`, and a child that exits between two samples is never counted, so
`tools/test_ledger.py`'s churn control (twelve `python -c pass` runs) is stopped as
idle (MEASURED twice on 2026-11-29, once on a quiet machine). macOS `ps -S` sums exited
children into their parent (INFERRED fix). `tools/ledger.py` is an input of every
check, so the fix reruns them all: do it with the next full run.

[Upstream](upstream.md) lists what came from the earlier ports and every local change.
The efficiency rules F1–F11
([port plan](port-plan.md#how-this-port-stays-fast)) apply to every item.

Step 15, P9 the 0.1 alpha package ([release](release.md), [whdload](whdload.md)):
- done: the install helper (`make test-install-data`); the WHDLoad slave, running the game
  on the 68030 model and on an 8 MiB Zorro II machine (`make test-whdload`); the
  Installer script in real Installer 43, seven modes and four plants (`make
  test-release-installer`, `t-sab-release-installer`); the direct start from the
  installed `Comanche.info` by Workbench, with its plant (`make test-release-workbench`,
  `t-sab-release-workbench`); a stop's exit code and the Workbench start's requester;
  the package and its independent audit with its plant (`make release`);
- left: the owner's retest of the hill on the 0.1 image; the Amiga joystick's directions,
  pin 9's button, the `ANALOG` pot counters and port 1's throttle reaching the gameport
  in a test (an emulated port 2 with a scripted stick, then the owner's real hardware for
  the analog stick and throttle); the WHDLoad quit key (keypad `(`) and the
  Workbench stop requester are not exercised by a test (no scripted key or requester on
  the model yet).

Step 16, P8 speed (gate 7, [phases](phases.md)), from the demo profile
([feasibility](feasibility.md#the-demo-profile-step-16)): on the cycle-exact 68030 model the
demo flight takes 768 ms a frame, its load 15.3 s, and the title's flight 114 ms a shown
frame (MEASURED). The prices below are MEASURED shares of those windows; what a change
removes is INFERRED until its A/B. Ordered by the flight's gain, the loads' after; a native
twin comes after the translator and runtime changes that compete for its prize and is
priced on what they leave (port plan F9). Every change keeps its fidelity gates (the
differentials, their plants, the lockstep) green. Each step is judged by the meter
([feasibility](feasibility.md#the-meter-step-16a), `tools/perf_meter.py`) against its
parent's image, and priced and confirmed by the profile window (`tools/perf_flight.py
--after-open COMA.RLE --captures 25`). The shares below are of the 0.1 image; after 16b
the demo flight takes 627 ms a frame, after 16c 494 ms and after 16h 346 ms, the title's flight 71 ms a shown frame after 16g and 63 ms after 16h, the load 13.2 s after 16f, 9.9 s after 16j and 7.0 s after 16p, the demo's view switch 3.1 s after 16j and 0.94 s after 16p (the original's 0.1 s), and the pilot selector's cursor 0.49 s after 16p and 0.27 s after 16l's load path (the original's 20 ms) ([feasibility](feasibility.md#the-steps-a-b)). The owner's order (2026-12-01): 16l, 16o, then 16m with 16n.
- 16l, the menus (owner, 2026-12-01): profile the menus (the pilot selector, the main
  menu and the others the keyed milestones reach, m07–m26) and make them faster. The
  measure is a key's response on the test image (`tools/perf_keys.py`, the profile
  `tools/perf_flight.py --keys --after-key`): the pilot selector's cursor down took 24.5
  fields after 16p and 13.5 after the byte load's direct path, against the original's
  20 ms ([feasibility](feasibility.md#the-steps-a-b)). Next: the highlight (root, 27B1Eh)
  as a native twin (its box remapped per plane in `vga_planes`, an `annotations/hle.csv`
  row and its oracle), if the owner wants it; then the other menus' keys by the
  milestones' schedules, each priced the same way.
- 16o, the digital channels on Paula (owner, 2026-12-01, [design](design.md)): no software
  mixing. The game mixes three 8-bit channels, each a 16.16 position and step over its
  samples with a patched shift and offset, into one Sound Blaster block a call from its
  IRQ 7 handler (root, 06AB0h; with an echo ring and an output table, DERIVED from the
  code); today that block is one stream on voice 3 and the music takes voices 0-2. In live
  builds: each channel to a Paula voice at its step's period and its shift's volume, the
  channels' state advanced as the mixer advances it (its ends and the game's refill calls
  at (root, 06A91h, 06BF1h, 06C51h)), and a priority between the music's voices and the
  channels for the four voices: a channel borrows a music voice only while it plays and
  gives it back as soon as it ends (preferred, owner); a simpler first step, if it helps,
  is one voice for the channels, the latest sample cutting off the one before. Until then
  the mixer runs as its native twin (16h, `src/hle386/mixer.s`), still mixing in software;
  16o retires it in live builds. Its measure: the twin's share of the flight gone, and a
  check of what plays against the channels' state.
- 16m, the c2p on the terrain's wide pixels (owner, 2026-12-01): the terrain renderer
  writes wide pixels, wider still with "small pixels" off (INFERRED, the owner's
  observation; to be MEASURED on the shown pages), so a c2p that knows a row's pixel width
  converts a fraction of its pixels. In the 16f image's flight the c2p takes 3.7%
  (MEASURED); first measure how many of the flight's shown rows repeat each pixel, in both
  settings, and price it against that share.
- 16n, no chunky copies before the c2p (owner, 2026-12-01): the game draws the 3D view in
  system memory, one byte a wide pixel, and (root, 0939Fh, 09435h) copy it to the VGA
  window by `rep movsw` under map masks 0011b and 1100b, each byte two screen pixels in two
  planes (DERIVED from the code); the platform then interleaves the four planes into its
  320-wide chunky frame and gives that to the c2p. In the 16f image's flight the VGA model's
  stores take 10.8% (`rt_vga_string_c`, `rt_vga_st8`, `rt_vga_string`), the planes to chunky
  (`amiga386_field`) 5.6% and the c2p 3.7% (MEASURED; the frame copy's own part of the stores
  not yet split). Two routes, to be priced against each other:
  - the c2p from the game's own buffer, the planes kept only as far as the guest and the
    lockstep read them; it covers the 3D view only;
  - the planar c2p: the c2p reading the shown page's four planes itself, without the
    chunky frame. X-Wing's `c2p_vga_030` reads its chunky VGA window in place (Kalms'
    `c2p1x1_8_c5_030_2` with its source reversed); here a long of plane p holds four
    pixels four apart, so a 32-pixel group is two longs of each plane in a fixed order,
    which the swap stages' register pairs absorb as X-Wing's do its reversal (INFERRED).
    The base is Kalms' unmodified `c2p1x1_8_c5_030_2` (AmigaXDev's kalms-c2p; this
    port's guest RAM is not reversed), with X-Wing's run-of-rows wrapper and its
    `tests/test_c2p_vga.py` adapted; the planes 64 KiB apart take an index register or
    a 32-bit displacement in pass 1. Rows wrapping at 64 KiB and the border rows keep
    today's path, the shadow its planes. Its prize: the planes-to-chunky pass (5.6%) and
    the c2p's own read of the frame, on every shown row, not only the view's.
  With 16m on the same rows: a view row with planes 0 and 1 equal and 2 and 3 equal (the
  copy's map masks) is a wide-pixel row, for Kalms' `c2p2x1_8_c5_030`.
- 16j's remainder, the remap pass: the RLE decoder's loop and the nearest-colour search
  are native twins (16j); the remap's image pass (root, 2D48Ah), which maps each byte of
  the loaded picture through the table the searches build (the 16f profile's 26.8% at
  (root, 2D2F0h, 2D419h) holds both), is priced by a load profile of the 16p image
  (`tools/perf_flight.py`) before it is a third row.
- not now: asynchronous IRQ0 (the owner's condition of 2026-11-20: the poll checks cost
  1.8% of the flight, 3.5% of the load, below every item above); the sound (2.2% of the
  flight); the title's retrace wait (17.9%, a wait the game makes); the planar c2p is in 16n.
