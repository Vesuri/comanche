# Open work

In the order of the [port plan](port-plan.md#steps); the step numbers are the plan's.
Steps 1–11 are done:
- the disks are inventoried (`make inspect`, [source inventory](source-inventory.md));
- the patched reference DOSBox-X builds and is tree-checked (`make dos-emulator`,
  `make dos-tree`);
- the original installs and configures (`make dos-install`, `make dos-control`,
  `make dos-configure`; `make dos-play` and `make dos-shell` open it);
- step 4's figures are in [feasibility](feasibility.md);
- the owner's choices from the decision round are in [design](design.md);
- P0 (step 6) imported X-Wing's translator, runtime, Amiga layer and harness with an
  empty scope ([upstream](upstream.md)): `make test` and `make test-sabotage` pass on the
  synthetic corpora, `make smoke` boots the empty image on the 68030 model, and every
  check runs through the result ledger (`make affected`);
- P1 (step 7), the reference loop: `make dos-reference` reaches eleven milestones from boot
  to flight by guest state. Their RAM, VRAM, DAC and file pins reproduce, and
  every snapshot passes the image proof over the LZEXE unpack and the protected-mode
  layout. `make dos-reference-sabotage` catches 13 planted defects
  ([feasibility](feasibility.md#the-reference-loop-and-the-root-image-gate-1)).
- P2 (step 8), the static and live map ([static map](static-map.md)): `make map`
  decodes the root in its three code modes, agrees with the traces of eleven milestones
  (boot to flight) with no executed byte unclassified, and maps:
  - the extender, both modes' interrupts, the surface, the memory above 1 MB and the
    self-modified code;
  - the frame counter: written, never read, so motion is per frame.
  The sync set is frozen in `manifest/sync-set.txt` (`polls=6aa834ccb816802d`).
  `make map-sabotage` catches 14 planted defects.
- P3 (step 9), x86 semantics ([translator design](translator-design.md#comanches-front-end-p3)):
  the 386 decoder and IR cover every opcode of the map in its three code modes. The
  decoder matches Capstone on all 33,606 decoded starts (`tests/test_decode386.py`), and
  the differential against Unicorn is clean (`tests/x86_386.py`; real mode on x86-16, 16-
  and 32-bit protected mode on x86-32 under the game's GDT). `tests/x86_386_sabotage.py`
  catches one planted defect per opcode (274) and 17 targeted ones. All three run in
  `make test` and `make test-sabotage`.
- P4 (step 10), the 68020 back end ([translator design](translator-design.md#comanches-back-end-p4)):
  every form of the map lowers to 68020 under the little-endian contract, and gate 3's
  corpora match Unicorn's x86 on Unicorn's 68020 (`tests/m68k_386.py`, 84,771 cases).
  `make gen386` generates the root as one program (4,613 blocks, every executed start
  covered), assembles it and passes its audit (`tests/audit386.csv`). Every generated
  block matches the oracle from random states (`tests/m68k_prog386.py`, 13,838 cases, the
  self-modified fields random).
  The sabotage catches one plant per opcode (274), 20 targeted plants, 9 program plants
  and 4 audit plants.
- P5 (step 11), the first vertical slice ([translator
  design](translator-design.md#comanches-runtime-p5)): the host references (`make
  host-ref`, [feasibility](feasibility.md#the-host-references-gate-5)); the runtime on the
  386 contract and the host lockstep from m01-boot to m04-attract-external (`make
  t-host386`, `t-sab-host386`); the same replay on the 68030 model to
  m04-attract-external, gate 5's named point (`make t-amiga386`, `t-sab-amiga386`); IRQ0
  at the poll points and the handler's measured footprint (`tests/irq_footprint386.py`).

Step 12, the first target profile and CPU check, is next. It needs an image that runs
the game without the reference (owner, 2026-11-21). The DOS loader and the device models
are in place, checked against the reference in the host lockstep (`make t-load386`,
`make t-host386`), and the live runtime runs from the loader with nothing replayed: on
the host to m04-attract-external (`make t-live386`), and on the 68030 model to m02-logo
on CIA-B's timers (`make t-amiga-live386`), and the A1200 image (`amiga/out/Comanche.exe`,
`./run.sh`) shows the game from the takeover, a frame equal to the reference's m02-logo
frame (`make smoke`, [translator design](translator-design.md#comanches-runtime-p5));
next:
- the VGA model's fast path, first (owner, 2026-11-27; [feasibility](feasibility.md#the-target-profile-step-12)):
  the attract flight's frames spend 70–76% in `vga_wr`, `vga_rd`, `rt_vga_string_c` and
  `window`, the general path per byte. The game writes only the map mask, the read map,
  the mode (40h, 41h for its latch copies) and the window, over the BIOS's mode 12h
  (MEASURED, the m04 reference's port log): its write modes 0 and 1 with no set/reset,
  rotate, ALU or bit mask take a direct path, the same semantics, guarded on each, with
  plants and t-host386, t-live386, the 68030 checks and the smoke; then the profile again
  on the same window (`tools/perf_flight.py`, the first flip after a scene load);
- then the flags at the poll points (owner, 2026-11-27): the scene loads spend 91–94% in
  generated code, whose compares before a branch materialise PF, AF and the flags image
  because any poll point may take an interrupt that pushes FLAGS, and whose `lodsb` and
  `stosb` test DF. A translator contract change: the evidence that no handler reads the
  pushed flags beyond IF and what `iret` restores, DF known after `cld`, with the
  differential and sabotage tests and the host and replay fixtures;
- the A1200 image's keyboard: port 60h and IRQ1 through the PIC model, the Amiga's keys
  (Input.cpp's scan codes, now counted and dropped by `platform386.c`), checked against
  a scripted reference (`tools/dos/first-mission.script`); then the sound on Paula;
- X-Wing's back end, runtime and corpora retired ([upstream](upstream.md#deferred)): no
  image links them now (`src/platform/amiga/amiga_platform.c` neither);

[Upstream](upstream.md) lists what the imported code still models of X-Wing and the phase
that adapts it. The efficiency rules F1–F11
([port plan](port-plan.md#how-this-port-stays-fast)) apply to every item.

Steps 10–16 of the [port plan](port-plan.md#steps) become items here as each phase starts
([phases](phases.md)).
