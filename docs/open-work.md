# Open work

In the order of the [port plan](port-plan.md#steps); the step numbers are the plan's.
Steps 1–8 are done:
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

Next is P3 (step 9), x86 semantics. [Upstream](upstream.md) lists
what the imported code still models of X-Wing and the phase that adapts it. The efficiency
rules F1–F11 ([port plan](port-plan.md#how-this-port-stays-fast)) apply to every item.

Steps 9–16 of the [port plan](port-plan.md#steps) become items here as each phase starts
([phases](phases.md)).
