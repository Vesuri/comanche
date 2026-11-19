# Open work

In the order of the [port plan](port-plan.md#steps); the step numbers are the plan's.
Steps 1–7 are done:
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
- P1 (step 7), the reference loop: `make dos-reference` reaches ten milestones from boot
  to the mission start by guest state. Their RAM, VRAM, DAC and file pins reproduce, and
  every snapshot passes the image proof over the LZEXE unpack and the protected-mode
  layout. `make dos-reference-sabotage` catches 13 planted defects
  ([feasibility](feasibility.md#the-reference-loop-and-the-root-image-gate-1)).

The owner's scope is items 7 (done) and 8, reported at the P2 exit. [Upstream](upstream.md) lists
what the imported code still models of X-Wing and the phase that adapts it. The efficiency
rules F1–F11 ([port plan](port-plan.md#how-this-port-stays-fast)) apply to every item.

8. **P2, the static and live map** (step 8): gate 2 in [phases](phases.md).
   - **Acceptance (before the copy):**
     - the extender (thunks, GDT, IDT, reflector), entry points, indirect targets,
       interrupts, ports, VGA use, XMS and A20, and code writes are mapped
       (`tools/root_model.py` has the GDT, IDT and segment layout gate 1 measured; P2
       moves it into `tools/comanche_model.py` with the root in scope);
     - interrupts taken in protected mode are attributed: the trace's interrupt hook
       skips protected mode today (`dosbox-x-com-game.patch` is where to extend it);
     - guest memory use above 1 MB is measured: the trace watches writes only below
       C0000h;
     - the readers of the frame counter at [19E74h] are mapped, which says whether the
       game scales motion by its frame rate;
     - the static map and the traces agree, and no executed byte is unclassified;
     - the sync set is derived from the static map and its fingerprint is recorded
       (port plan F1).

Steps 9–16 of the [port plan](port-plan.md#steps) become items here as each phase starts
([phases](phases.md)).
