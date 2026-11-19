# Open work

In the order of the [port plan](port-plan.md#steps); the step numbers are the plan's. Only
the project setup is done: the archive and the three floppy images are pinned (`make
dos-disks`). Items 1–4 need no owner decision. Item 5 brings the owner the evidence for
theirs. The efficiency rules F1–F11 ([port plan](port-plan.md#how-this-port-stays-fast))
apply to every item.

1. **Inventory the disks without running them** (step 1).
   - **Disks and archive:** read the three images directly; FAT12 is expected and still to
     confirm (X-Wing's and WC2's installer helpers have FAT12 readers). Record the boot
     sectors, volume labels, file lists, sizes and dates. Join `OVERKILL.000`–`.002` and
     extract the LHA 2.x self-extracting archive with `lhasa`, cross-checked with `7zz`.
   - **Executables:** read them with `python3 -m amigaxdev.dos.mz_info`, and find the
     packers and the release strings.
   - **The untracked `tools/unlzexe.py`:** check it against an independent unpack (the
     LZEXE stub run under Unicorn to its far `jmp`) before committing it, or replace it.
   - **Opcode census:** recursive descent over the 16-bit stub and the 32-bit
     protected-mode segment, seeded from the entry, the thunk far jumps and the IDT gates.
     Census each mode separately ([port plan](port-plan.md#what-comanche-is-at-first-look)).
     Nothing is written outside `tmp/`, and nothing is mounted.
   - **Acceptance:** `make inspect` reproduces from the local images:
     - the labels;
     - the per-disk and per-archive file lists with SHA-256 (`manifest/dos-disk-files.sha256`,
       `manifest/dos-archive-files.sha256`);
     - the headers;
     - the two unpacks' agreement;
     - the census per CPU mode.

     `docs/source-inventory.md` records the findings with evidence classes, including
     which 386 and protected-mode forms the game uses.
2. **Build the scripted reference DOSBox-X** (step 2), in the background while item 1 runs.
   - Copy X-Wing's `tools/build_dosbox_x.sh`, `tools/dosbox_x.py` and the 16 generic
     patches in `tools/patches/` (not `game` or `bypass`) at its pinned commit, renamed
     to `COM_`.
   - Build outside the repo path. Pin DOSBox-X by commit in `manifest/references.tsv`.
   - Check that the trace and snapshot patches attribute protected-mode execution
     (linear EIP through the GDT base) to `(module, offset)`. Extend them only if they
     do not.
   - **Acceptance:**
     - `make dos-emulator` builds it;
     - the tree check passes before every run, and fails on a planted edit to a patched
       source file and on a stale binary;
     - a trace of the protected-mode entry maps to `(root, 2D38h)`, or the corrected
       address from item 1.
3. **Install, configure and play** (step 3).
   - Run `INSTALL.BAT` (`COPYR`, the joined self-extracting archive) and then `SOUNDSET`
     as a separate configure step. Script both on emulated time and screen state, from
     fresh copies of the images (shared `reference/dos-reference.md`, "Install and
     configure with the original installer").
   - The machine: 386 normal core at one fixed cycle setting (chosen here, for the whole
     project), XMS on, EMS off, Sound Blaster at 220h/IRQ 7/DMA 1 plus AdLib.
   - **Acceptance:**
     - `make dos-install` prints INSTALL PASS only from a positive DONE marker;
     - the installed tree equals `manifest/dos-installed.sha256`, and two independent
       installs are identical;
     - `COMANCHE.CFG` is pinned in `manifest/dos-configured.sha256`;
     - a negative control fails;
     - `make dos-play` and `make dos-shell` open a window on a fresh copy.
4. **Measure** (step 4).
   - The frame-limiter probe on an attract flight and on the first mission, at N and 2N
     cycles (shared playbook §2, "Price the target").
   - XMS calls and sizes, conventional memory, the devices the game drives, any
     copy-protection question, and the argument parser's switches.
   - The memory-contract experiment: one hot loop from the census, lowered with
     byte-reversed and with little-endian guest RAM, timed on the 68030 and 68060 models.
     It is a scratch measurement in `tmp/`, never committed as port code.
   - **Acceptance:** `docs/feasibility.md` records each figure with its evidence class,
     its workload and its instrument.
5. **The owner decision round** (step 5). Put every open row of `docs/design.md` to the
   owner in one round, each with a recommended default and the evidence from items 1–4:
   - the approach (translation with a 386/32-bit front end), and the donor and its commit;
   - the memory contract;
   - CPU, chipset, memory and sound;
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
     - the static map and the traces agree, and no executed byte is unclassified;
     - the sync set is derived from the static map and its fingerprint is recorded
       (port plan F1).

Steps 9–16 of the [port plan](port-plan.md#steps) become items here from the donor's
`docs/phases.md` in item 6.
