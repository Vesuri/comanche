# Port plan (draft)

Nothing here is decided: the approach, the donor and the target are open owner decisions
([design](design.md)). This page says what the earlier DOS→Amiga ports offer this one and
what to settle about Comanche before choosing. The method and the lessons that hold for any
DOS port are in the shared docs (`~/.local/share/amiga/docs/`): the porting playbook
(`playbooks/new-port-playbook.md`: §2 "Price the target", §6 "Starting from a sibling port",
§7 "x86 translated or recovered"), `reference/dos-reference.md` and
`reference/x86-real-mode.md`. Facts about the other games are theirs until re-derived here;
re-read their sources at the commits pinned in `manifest/references.tsv` before relying on
them.

## What the earlier ports have

| Port | State at the pinned commit | Take from it |
|---|---|---|
| Secret Weapons of the Luftwaffe (SWOTL) | Released (1.2). The root of the translator lineage (8086), host lockstep, asynchronous IRQ0, EMS, cell-walk self-modifying code, the OPL→Paula re-hoster (`fm_paula.c`) and its Nuked OPL checker, prerendered FM effects, WHDLoad and Installer 43 release tooling | release and WHDLoad tooling, the re-hoster, the measured dead ends (`docs/speed-plan.md` §10), the speed method (`docs/perf-method.md`, `tools/cost_meter.py`) |
| Wing Commander 2 (WC2) | Whole game in lockstep (gate 6), Amiga display and input, native installer helper | the feasibility probe (`docs/feasibility.md`, `tools/frame_time.py`), the Sound Blaster DSP/DMA/IRQ 7 model, runtime-loaded driver handling (`docs/drivers.md`), Borland VROOMM overlays (`docs/vroomm.md`) if this game is Borland-built, the import log (`docs/upstream.md`) |
| X-Wing | Whole game in lockstep (gate 6), music and effects on Paula, native installer for the user's floppies | the newest translator (80186/286 forms) and its test ladder, the scripted DOSBox-X with its tree check (`tools/build_dosbox_x.sh`, `tools/dosbox_x.py`, `tools/patches/`), install and configure scripts (`tools/dos_reference.py`, `tools/dos/*.script`), milestones and the image proof (`tools/reference.py`, `tools/load_image.py`), the opcode census (`tools/census.py`), the native installer with a FAT12 reader (`tools/install-data/`), `tools/hunk_relocs.py` |

The donors' late lessons become this port's day-one choices: the final register and memory
contract, asynchronous IRQ0 with a footprint proof, cheap EMS, presenting at the game's
frame boundary, a cost meter before speed work, prerendered FM effects, C lockstep hooks,
the pinned emulator tree and visit-count input. The shared playbook explains each; the
port plan written in open work item 4 lists them in a table with the donor's commit.

## Settle these about this game first

Answer them from the files and the reference, with evidence classes, before copying
anything (open work 1–4).

- **CPU mode, first.** Every inherited decoder is 16-bit real mode (8086, plus 80186 in
  X-Wing and WC2), and the register contract assumes it. Comanche is a 1992 3D game sold
  for 386-class PCs (INFERRED from its period, unverified). If the census
  (`reference/x86-real-mode.md`, "The CPU mode decides the contract") shows 66h/67h
  prefixes, 0Fh opcodes, 32-bit registers or a DOS extender, the donor's translator does
  not fit as it is, and the approach goes back to the owner with that evidence.
- **Packing.** An untracked `tools/unlzexe.py` that another session left here unpacks
  LZEXE 0.91 executables. That hints that an executable on the disks is LZEXE-packed
  (INFERRED, not examined). A packed image is trusted only after the unpacked image and
  entry state from the reference match an independent unpack (playbook §3).
- **Installer and configuration.** What disk 1 holds (an installer and its catalog
  format, or plain files), what the installer writes, and which program writes the sound
  and memory configuration. Pin the configuration separately (`reference/dos-reference.md`,
  "Install and configure with the original installer").
- **Overlays and loaded modules.** None, a linker's overlays, or the game's own loader;
  driver files and how they are loaded (INT 21h AX=4B03 modules are read by the emulator,
  not the guest). Map drivers by their ports and callers, never by name.
- **Memory services.** Conventional, EMS and XMS use and rates. No donor implements XMS.
- **Video.** Chained mode 13h or an unchained layout, page flipping (CRTC 0Ch/0Dh), the
  palette path, and whether the game spins on 3DAh. A voxel renderer draws by columns,
  which matters for dirty tracking and the c2p.
- **Input.** Keyboard, joystick (gameport 201h timing loops) and mouse, and the game's
  calibration.
- **Sound.** Driver files and devices: AdLib OPL (fits SWOTL's re-hoster), Sound Blaster
  digital audio (WC2's DSP model), MT-32 (no donor covers it).
- **Copy protection.** Whether there is any; a bypass is an owner decision.
- **Debug switches** in the argument parser, to shorten deterministic reference routes.
- **Cost.** None of the donor games had a voxel renderer. Its per-column ray casting is
  likely heavy on multiplies and memory reads; measure it on the reference before the
  owner sets the CPU (playbook §2, "Price the target").
