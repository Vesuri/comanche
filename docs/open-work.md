# Open work

In the order of the [port plan](port-plan.md#steps); the step numbers are the plan's.
Steps 1–10 are done:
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
  block matches the oracle from random states (`tests/m68k_prog386.py`, 12,546 cases).
  The sabotage catches one plant per opcode (274), 20 targeted plants, 9 program plants
  and 4 audit plants.

P5 (step 11), the first vertical slice, is in progress. Done: the host references
(`make host-ref`, [feasibility](feasibility.md#the-host-references-gate-5)). Left, with
what P4 leaves:
- the runtime behind the generated program's names (`rt_int`, `rt_fault`, `rt_halt`,
  `rt_poll`, `rt_dispatch_*` over `__leaders`, `rt_ret_mismatch`, `rt_unmapped`,
  `rt_trap`, the ports), on the 386 contract (D5);
- the 433 self-modified instructions, now loud stops (`rt_smc`, D16);
- the LZEXE stub, outside the program;
- X-Wing's back end and its corpora ([upstream](upstream.md#deferred));
- the VGA model (unchained planes, latches, the DAC) behind the VGA sites;
- the host lockstep against the host references to m04-attract-external;
- the asynchronous IRQ0 and its footprint proof;
- the replay on the 68030 model: RAM and the shown frame at the named point.

[Upstream](upstream.md) lists what the imported code still models of X-Wing and the phase
that adapts it. The efficiency rules F1–F11
([port plan](port-plan.md#how-this-port-stays-fast)) apply to every item.

Steps 10–16 of the [port plan](port-plan.md#steps) become items here as each phase starts
([phases](phases.md)).
