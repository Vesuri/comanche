# Open work

In the order of the [port plan](port-plan.md#steps); the step numbers are the plan's.
Steps 1–4 are done:
- the disks are inventoried (`make inspect`, [source inventory](source-inventory.md));
- the patched reference DOSBox-X builds and is tree-checked (`make dos-emulator`,
  `make dos-tree`);
- the original installs and configures (`make dos-install`, `make dos-control`,
  `make dos-configure`; `make dos-play` and `make dos-shell` open it);
- step 4's figures are in [feasibility](feasibility.md).

Item 5 brings the owner the evidence for their decisions. The efficiency rules F1–F11
([port plan](port-plan.md#how-this-port-stays-fast)) apply to every item.

5. **The owner decision round** (step 5). Put every open row of `docs/design.md` to the
   owner in one round, each with a recommended default and the evidence from items 1–4:
   - the approach (translation with a 386/32-bit front end), and the donor and its commit;
   - the memory contract ([feasibility](feasibility.md#the-memory-contract-open-work-4e)):
     LE wins by instruction count (DERIVED). The timed probe has no valid time base on
     either FS-UAE machine, so a cycle-unit probe (SWOTL's `amiga/cost_probe.sh`) is the
     timed check if the owner wants one;
   - CPU, chipset, memory and sound: a flight frame is 0.79–0.92 M cycles of work on the
     reference machine ([feasibility](feasibility.md#frame-time-open-work-4a));
   - copy protection;
   - the validation policy F1–F11;
   - the alpha scope.

   **Acceptance:** the owner's choices are in `docs/design.md`.
6. **P0 import** (step 6), one commit.
   - The donor's translator, runtime, harness and tests at its pinned commit, with WC2's
     later fixes where the donor lacks them (port plan F3).
   - The mechanical `COM_` rename, emptied annotation tables, and the overlay, driver,
     EMS and protection modules dropped.
   - The donor's translator rules into `AGENTS.md`.
   - `docs/phases.md` and `docs/translator-design.md` copied, each decision marked kept
     or changed. `docs/upstream.md` started.
   - The result ledger (F4) and the bounded runner (F5).
   - **Acceptance:**
     - `make test` and `make test-sabotage` pass on the synthetic corpora;
     - an empty Amiga build boots and quits under `amiga/run.sh`;
     - a ledger hit skips a rerun, and a changed input does not.
7. **P1, the reference loop** (step 7): gate 1 in the donor's `docs/phases.md`.
   - **Acceptance (before the copy):**
     - one command boots the installed game from a disposable copy;
     - it reaches the title, the menu, the attract flights and the mission start by guest
       state;
     - it writes RAM, VRAM and DAC captures that reproduce;
     - the image proof covers the LZEXE unpack and the protected-mode segment.
8. **P2, the static and live map** (step 8): gate 2.
   - **Acceptance (before the copy):**
     - the extender (thunks, GDT, IDT, reflector), entry points, indirect targets,
       interrupts, ports, VGA use, XMS and A20, and code writes are mapped;
     - interrupts taken in protected mode are attributed: the trace's interrupt hook
       skips protected mode today (`dosbox-x-com-game.patch` is where to extend it);
     - guest memory use above 1 MB is measured: the trace watches writes only below
       C0000h;
     - the readers of the frame counter at [19E74h] are mapped, which says whether the
       game scales motion by its frame rate;
     - the static map and the traces agree, and no executed byte is unclassified;
     - the sync set is derived from the static map and its fingerprint is recorded
       (port plan F1).

Steps 9–16 of the [port plan](port-plan.md#steps) become items here from the donor's
`docs/phases.md` in item 6.
