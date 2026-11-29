# Upstream: X-Wing

Where the translator, runtime, Amiga layer, tests and contract docs came from, and every
local change since, so fixes can move between the ports (port plan step 6, F3). Source:
X-Wing at `7d52e3c` (`manifest/references.tsv`), which holds Secret Weapons of the
Luftwaffe's translator at `658fc60` through X-Wing's own P3–P6. Paths are the same in both
repositories unless a row says otherwise. Each copied file carries a one-line provenance
header; "adapted" in it points here.

## Imported at 7d52e3c

| Path | Treatment |
|---|---|
| `translator/*.py` | copied; the empty-scope changes below |
| `annotations/*.csv` | header line only; every row is derived for Comanche from P2 on |
| `tests/` translator harnesses, oracles and unit tests: `uc.py`, `x86_diff.py`, `x86_sabotage.py`, `cross_flags_cases.py`, `test_decode.py`, `test_oracle_boundary.py`, `test_oracle_exception_writes.py`, `dosbox_retf.py`, `test_dosbox_retf.py`, `m68k_diff.py`, `m68k_blocks.py`, `m68k_assembly.py`, `m68k_sabotage.py`, `test_guards.py` | copied; the empty-scope changes below |
| `tests/` lockstep and replay harnesses: `host_run.py`, `host_resume.py`, `host_cov.c`, `irq_monitor.py`, `rep_replay.py`, `amiga_replay.{py,c,s}` | renamed only. They still model X-Wing's EMS, overlays, effect capture and protection screen; P5 adapts them when it first runs them (see Deferred) |
| `tests/audit.csv` | header line only |
| `src/main.cpp`, `src/runtime/{dos,input,machine,ports,snapshot,video}.c`, `rt_entry.s`, `runtime.h`, `platform.h` | copied; `ems.c`, `sfx.c` and `protection.c` not imported (changes below) |
| `src/platform/host/` | copied |
| `src/platform/amiga/` | copied without `Audio.*`, `fm_paula.*`, `fx_play.*` and `fm_effect_run.s`; `XWing.{cpp,h}` renamed `Comanche.{cpp,h}`; `framework/` as is |
| `amiga/Makefile`, `run.sh`, `debug.sh`, `milestone.gdb.in` | copied; `audio.gdb.in` not imported; `amiga/env.sh` was already here |
| `tools/comanche_model.py` | from X-Wing `tools/xwing_model.py`: the trace readers only |
| `tools/hunk_relocs.py`, `tools/build_dosbox_x_debug.sh` | copied |
| `tools/reference.py`, `tools/load_image.py`, `tools/snap_png.py` | adapted in P1 (changes below); `reference/milestones.csv` and `tools/root_model.py` written here |
| `translator/emit.py` | an `annotations/hle.csv` row for a module that is not a translated unit is skipped | step 12: the LZEXE stub's loader row |
| `tools/surface.py` | adapted in P2 (changes below) |
| `tools/sweep.py`, `tools/code_writes.py` | written in P2 after X-Wing's, whose MS C, overlay and fixup rules do not apply; their byte classes and outputs follow X-Wing's |
| `docs/phases.md`, `docs/translator-design.md` | rewritten from X-Wing's: each gate and decision marked kept or changed |
| `Makefile` | X-Wing's gate targets merged into the existing one, behind `tools/ledger.py` |

Not imported (port plan F10, take less): X-Wing's overlay check, census and seeds tools,
its sound checks and the FM
re-hoster (the sound is imported at `eecf1ba`, below), the release and WHDLoad tools (P9), the
Macintosh tools.

## Imported at eecf1ba (the sound)

X-Wing's later commit `eecf1ba` (owner, 2026-11-29: the pin moved for its Sound Blaster
player), for the sound on Paula. Its FM re-hoster is Secret Weapons of the Luftwaffe's
(the donor [design](design.md) names) with X-Wing's additive channels; `fm_paula.c` is
unchanged between `7d52e3c` and `eecf1ba`.

| Path | Treatment |
|---|---|
| `src/platform/amiga/fm_paula.{c,h}` | copied; the change below |
| `tools/fm_check.cpp` | copied; the changes below |
| `src/platform/amiga/Audio.{cpp,h}` | adapted: no prerendered effects, effect player or cache (`fx_play.*`, `sfx.c`, `fm_effect_run.s` not imported: the game's effects are digital); the Sound Blaster stream on voice 3 for the whole takeover in place of `sb_play.c`'s voice; the runtime's names from `rt386.h` |
| `src/platform/amiga/sb_stream.{c,h}` | written after `sb_play.{c,h}`: its field accounting, silent loop and Chip blocks; the chunks and restarts replaced by Paula's latch for back-to-back blocks |
| `tests/test_sb_stream.py` | written after `tests/test_sb_play.py`, with a model of Paula's latch |
| `amiga/Makefile` | the audio objects (`Audio.o`, `fm_paula.o`, `sb_stream.o`) |
| `Makefile` | `sound-reference`, `t-fm`, `t-sab-fm` after X-Wing's; `t-sb-stream`, `t-sab-sb-stream` |

## Local changes

| Path | Change | Why |
|---|---|---|
| all imported files | `XWING_` → `COM_`, `XWing` → `Comanche`, `xwing` → `comanche` in identifiers, paths and messages | the mechanical rename |
| `tools/comanche_model.py` | the overlay manager, music drivers and their constants dropped; `SCOPE` and `OUT_OF_SCOPE` empty; `load_modules` returns no module and refuses a non-empty scope | Comanche has no overlays; the root is modelled in P2 |
| `translator/image.py` | `SCOPE` from the model | the empty scope |
| `translator/cfg.py` | `build` and `seeds` return nothing with no module in scope | as Wing Commander 2's P0 (`14e2623`) |
| `translator/gen.py` | no footprint proof with no units; `comanche-gen 1` headers over `tools/comanche_model.py` | as Wing Commander 2's P0 |
| `translator/check.py` | the root's name stands in for the guest-name check while the scope is empty; `comanche-gen` headers | as Wing Commander 2's P0 |
| `translator/emit.py` | with no units, the INT 08h handler row is `0,0` and the overlay table 0 | no program to name a handler for; `machine.c` never matches 0:0 |
| `tests/test_decode.py` | with no module, the opcode space is the whole check | as Wing Commander 2's P0 |
| `tests/test_guards.py` | two `.s` files when there is no IR listing; planted names use `COMANCHE` | as Wing Commander 2's P0 |
| `tests/x86_sabotage.py` | the forms-only plants (sub OF = CF, disp8 sign) also run on boundary | the forms corpus is empty before P3; as Wing Commander 2's P0 |
| `tests/m68k_sabotage.py` | the RMW-word plant also on boundary; program and walk plants printed as deferred and never counted caught while no module is in scope | as Wing Commander 2's P0 |
| `tests/m68k_sabotage.py`, `tests/x86_sabotage.py` | worker pools of half the machine (`COM_WORKERS`) | the owner's rule (AGENTS.md) |
| `Makefile` | `JOBS` half the machine and exported as `COM_WORKERS`; every check at `nice -n 10` | the owner's rule (AGENTS.md) |
| `tests/audit.csv` | header only | X-Wing's counts describe X-Wing's program |
| `tests/uc.py` | moved here from `tools/uc.py` (one copy); `tools/inspect_disks.py` imports it from `tests/` | one Unicorn binding |
| `src/runtime/runtime.h` | the EMS store, frame hooks (`rt_frame`, `rt_ems_*`), `driver_segment`, `overlay_table`, `rt_int67` and the effect capture (`rt_sfx_*`) removed; the guest block is RT_STATE_BYTES + RT_GUEST_BYTES | modules not imported |
| `src/runtime/machine.c` | no EMMXXXX0 device name, INT 67h or EMS segment hook; a dispatch row naming an overlay stops instead of reading residency | no EMS, no overlays |
| `src/runtime/dos.c` | the EMMXXXX0 device and the AX=4B03h driver load removed; any EXEC is a named stop | no EMS, no driver |
| `src/runtime/rt_entry.s` | the EMS guards, the effect-capture and effect-start HLE entries, the copy-protection HLE entry and the OPL capture path removed | modules not imported |
| `src/runtime/snapshot.c`, `platform.h` | the EMS and effect fields and `plat_sfx_*` removed | modules not imported |
| `src/platform/amiga/Comanche.cpp` | the Audio calls removed; back at `eecf1ba`'s places, `Audio::service` in the field task after `amiga386_field` | the sound on Paula |
| `src/platform/amiga/amiga_platform.c` | the effect capture removed; the guest block without the EMS store; the empty image: with no dispatch row the takeover stays live `EMPTY_FIELDS` (200) fields and hands back; no image links it since step 12's A1200 image | as Wing Commander 2's P0 empty-image smoke |
| `src/platform/host/host.{c,s}` | `plat_sfx_*` stubs removed; no EMS store | modules not imported |
| `amiga/Makefile` | the `Audio::verticalBlank` audit removed; `EXTRA_CCFLAGS` for planted builds | `make smoke-sabotage` |
| `amiga/Makefile` | `replay386`: the 386 runtime's replay image, planted with `O386`, `OUT386` and `PLANT386` | gate 5 on the 68030 model |
| `amiga/Makefile` | `live386`; the main image on the 386 runtime (`platform386.c`, `clock386.c`, `src/runtime386` with `RT_LIVE`, `root386.s`, `COM_386`), the sync and replay variants removed | step 12 |
| `src/platform/amiga/Comanche.cpp`, `Input.cpp` | `COM_386`: the field task calls `amiga386_field`, keys go to `amiga386_scan`; `PLANT_PALETTE` | step 12, `make smoke-sabotage` |
| `src/runtime/input.c` → `src/runtime386/keyboard386.c` | the BIOS's INT 09h words table and `rt_keyboard_irq` adapted as `irq1_handler` on one byte from port 60h (the E0 prefix its own byte); DOSBox-X's INT 09h sequence around it (INT 15h AH=4Fh must be the BIOS's, the EOI); `PLANT_BIOS_KEY` | step 12: a key before the game's keyboard vectors reaches the BIOS |
| `amiga/run.sh` | `INSTANCE`: its own run directory, pidfile and gdb port, as Downwell's `amiga/run.sh` at `dbce8104` | an interactive run stopped the harness's emulator |
| `amiga/run.sh`, `debug.sh` | the game directory is `tmp/dos/configured/COMANCHE` | Comanche's install |
| `amiga/run.sh`, `debug.sh` | `AMIGA_CPU` picks AmigaXDev's shared preset (68030: `a1200-030`), as X-Wing's `74cdaae` and Wing Commander 2's `ee235d4` | a bare `--cpu` emulated no data cache and booted the A600 ROM |
| `tools/build_dosbox_x_debug.sh` | `COM_DOSBOX_X_*` and `~/.local/src/comanche-dosbox-x*` | the rename |
| `tools/reference.py` | Comanche's sites (`entry`, `pm`, `frame`, `keys`); pins of all 4 MB of RAM, VRAM except in text mode, DAC and written files; split into `check` and `compare` for `tools/test_reference.py`; a passing run's directory is removed unless `--keep` | the 32-bit game uses XMS; the sabotage plants |
| `tools/load_image.py` | the root's model is the LZEXE unpack (`tools/root_model.py`): the stub's writes must equal the model, system writers explain bytes, the GDT/IDT layout is checked; no overlays | Comanche has one module behind LZEXE |
| `tools/snap_png.py` | unchained 256-colour pages with an 82-byte stride; `--chain4` for mode 13h | Comanche's display |
| `tools/pc_run.py` | C: is mounted as the relative `c` (cwd is the run); `--read-watch` (`COM_READ_WATCH`) | the absolute host path left a byte in guest RAM, so pins depended on the checkout path; the frame-counter readers (P2) |
| `tools/reference.py` | `--read-watch` passed to every run | the map corpus (P2) |
| `tools/surface.py` | one module in three code modes from `tools/sweep.py`; interrupts with their mode, protected mode included; a software interrupt matched by its return IP | Comanche's extender |
| `translator/decode.py` | the 386 decoder beside X-Wing's (`decode(..., bits)`); `Insn` gains `cpu`, `bits`, `osize`, `asize`, `Mem` gains `asize` and `scale`, all defaulted, so X-Wing's decode is unchanged | gate 3: the forms of Comanche's map |
| `translator/sem.py`, `translator/ir.py` | `lift(i, stack)`: the 386 lifting (`_lift386`), with the ops `base`, `sload`, `loadl`, `storel` and the flags kind `shld`; X-Wing's lifting is `_lift186`, unchanged | gate 3 |
| `translator/interp.py` | `State32` (the 386 machine), `Sparse` memory, `Trap`, and an optional goto budget (`BUDGET`) for the harness; `execute` takes either state; a CS load at CPL 0 needs DPL 0, conforming code too (P4) | gates 3 and 4: Unicorn raises #GP |
| `tools/patches/dosbox-x-com-port-reads.patch` (new in the series) | `COM_PORT_READS=1`: every port read by module code except 3DAh, as runs in order with their service-event index (`trace/port-reads.csv`) | gate 5: the host run and the replay answer device reads with them |
| `tools/pc_run.py` | `--port-reads` | gate 5's host references |
| `tools/reference.py` | `--host`: interrupts only at the frozen poll points, the retrace and port-read logs, `manifest/host-milestones.sha256`, runs kept as `host-<milestone>` | gate 5's host references |
| `tools/build_dosbox_x.sh`, `tools/build_dosbox_x_debug.sh` | `make` at nice 10 on at most half the cores (`JOBS`) | the owner's rule (AGENTS.md) |
| `tools/patches/dosbox-x-com-map.patch` (new in the series) | executed bytes with their mode, executed bytes outside modules, writes above 1 MB, a read watch, protected-mode interrupt attribution through the IDT and GDT, more key names and held keys | gate 2 |
| `translator/ir.py`, `translator/sem.py` | the flags kind `imul1` (one-operand imul); `REF_KEPT` and `ref_written`: the flags the reference leaves as they were where the 386 leaves them undefined | gate 5: the reference's flag profile ([translator design](translator-design.md#comanches-runtime-p5)) |
| `translator/interp.py` | `status` writes the reference's values of the 386's undefined flags; `noref` (flags neither defines) and `strict` reads; rcl/rcr by a multiple of the width + 1 write nothing; `State32` never sets a descriptor's accessed bit and records the descriptors it read (`accessed`) | gate 5: RAM and the pushed FLAGS images match the reference |
| `translator/irq.py` | a flags op marks only `ref_written` flags unknown | the IR's new flag sets |
| `translator/check.py`, `tests/test_guards.py` | files with the `comanche-gen386` header (`root386.s`) are left out of the generated-file check and its plants | gen386 writes into the same `build/gen`; its hash header and audit check it |
| `tools/surface.py` | `tmp/map/vga-sites.csv`, a VGA site not a decoded instruction fails | gate 5: the VGA sites' lowering |
| `src/platform/amiga/fm_paula.c` (`eecf1ba`) | the chip's tremolo on the level of an operator with AM and its vibrato on the carrier's pitch, at the field's middle from the chip samples since `fm_init` | the game sets deep tremolo and vibrato (BDh C0h); the level missed 95% at m02-logo without them |
| `tools/fm_check.cpp` (`eecf1ba`) | deep tremolo no longer excludes a channel from the pitch measure (deep vibrato still does); a channel with no autocorrelation peak of 0.9 at any lag is aperiodic, not measured; a run with no measured pitch passes on its level | the re-hoster follows the tremolo; Comanche's low percussive notes are not periodic within three periods |
| `tools/reference.py` | `--opl` passed to every run (`trace/opl.csv`) | the sound references |

New here, not from X-Wing: `tools/ledger.py` and `tools/test_ledger.py` (the result ledger
and bounded runner, port plan F4 and F5), `tests/amiga_smoke386.py` (after Wing Commander 2's
`amiga/diag_smoke.gdb` and `tests/display_audit.py`), and gate 3's `tests/test_decode386.py`,
`tests/x86_386.py` and `tests/x86_386_sabotage.py`, written after X-Wing's
`test_decode.py`, `x86_diff.py` and `x86_sabotage.py`; gate 4's
`translator/lower386.py`, `support386.py` and `prog386.py`, `tests/m68k_386.py`,
`tests/m68k_386_sabotage.py`, `tests/m68k_prog386.py`, `tests/m68k_prog386_sabotage.py` and
`tests/audit386.csv`, written after X-Wing's `lower.py`, `support.py`, `cfg.py`, `emit.py`,
`m68k_diff.py`, `m68k_blocks.py` and `m68k_sabotage.py`. Gate 5's runtime on the 386 contract
(`src/runtime386/`, `src/platform/host/host386.c`), `tests/host386.py` and
`tests/host386_sabotage.py`, written after X-Wing's `src/runtime/`, `rt_entry.s` and
`tests/host_run.py`; its 68030 replay (`src/platform/amiga/replay386.c`,
`tests/amiga_replay386.py`, `tests/amiga_replay386_sabotage.py`), written after X-Wing's
`src/platform/amiga/amiga_platform.c` and `tests/amiga_replay.py`; step 12's DOS loader
(`src/runtime386/load386.c`), written after X-Wing's `src/runtime/machine.c`; step 12's
device models (`src/runtime386/devices386.c`), written after Wing Commander 2's
`src/runtime/ports.c` (the Sound Blaster model's donor) and X-Wing's OPL timer status;
step 12's keyboard controller (`src/runtime386/keyboard386.c`), new here, its BIOS INT 09h
adapted from X-Wing's `src/runtime/input.c` (above);
step 12's live runtime (`RT_LIVE` in `src/runtime386/`) with `tests/host386_live.py` and
`tests/host386_live_sabotage.py`, written after X-Wing's `src/runtime/machine.c` interrupt
ring (`2029582`) and `tests/host386.py`; its 68030 images' clock
(`src/platform/amiga/clock386.c`), adapted from X-Wing's `cia_tick` and `cia_load` and Wing
Commander 2's `sb_load` and `sb_arm` (`amiga_platform.c` at `cbcc6b6`), with
`tests/amiga_live386.py` and `tests/amiga_live386_sabotage.py`, written after
`tests/amiga_replay386.py`. Step 12's profile tools: `tools/profile_report.py` (its decoder
and hunk attribution unchanged), `tools/perf_flight.py` and `amiga/perf_flight.gdb`, adapted from
Wing Commander 2's at `1367440` (an ancestor of the pinned `cbcc6b6`; itself X-Wing's `0d20bcd`).
`tools/perf_replay.py` (the replay timed in the guest's field counter) is new here.
Step 15's install helper (`tools/install-data/`): AmigaXDev's `share/install-data`
vendored unchanged (pinned in its `vendored.sha256`, identical at `b6d666f`), with the
adapter `install.c` written for Comanche's LHA volumes and its `Makefile`, `hashes.py`
and tests adapted from Wing Commander 2's `tools/install-data` at `cbcc6b6`.

## Deferred

| What | Until | Why |
|---|---|---|
| The lockstep and replay harnesses' EMS, overlay, effect-capture and protection parts (`tests/host_run.py` and its helpers) | step 12, retired with X-Wing's back end | gate 5's harnesses are new (`tests/host386.py`, `amiga_replay386.py`); these still serve the old smoke image |
| X-Wing's back end (`lower.py`, `emit.py`, `gen.py`, `cfg.py`, `smc.py`: the EMS lowering, `DRVSEG`, the byte-reversed contract) | step 12, retired when the A1200 image and `make smoke` move onto the 386 runtime | the 386 back end translates the real-mode and 16-bit parts too (`prog386.py`); X-Wing's still builds the smoke image and runs its synthetic corpora in `make test` |
| Wing Commander 2's later harness fixes: C memory hooks and the stop at the first problem (`e3f0f07`), stream replay rows (`dfd3db4`) | step 12, retired with the harnesses they change | both edit `tests/host_run.py` and `tests/amiga_replay.*`, which gate 5 replaced |
| X-Wing's forms and blocks corpora (`tests/x86_diff.py`, `m68k_diff.py`, `m68k_blocks.py`), the program and walk sabotage plants | step 12, with X-Wing's back end above | they lower through X-Wing's back end; gates 3 and 4 are `tests/x86_386.py`, `m68k_386.py` and `m68k_prog386.py` |
