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
| `translator/decode.py`, `ir.py`, `sem.py`, `interp.py`, `__init__.py` | copied; the 386 changes below (X-Wing's 186 decoding, lifting and `State` are still in them, unused) |
| `annotations/*.csv` | header line only; every row is derived for Comanche from P2 on |
| `tests/uc.py` | copied; the change below |
| `src/main.cpp`, `src/runtime/platform.h` (now `src/runtime386/platform.h`) | copied |
| `src/platform/host/host.s` | copied |
| `src/platform/amiga/` | copied without `Audio.*`, `fm_paula.*`, `fx_play.*` and `fm_effect_run.s`; `XWing.{cpp,h}` renamed `Comanche.{cpp,h}`; `framework/` as is |
| `amiga/Makefile`, `run.sh`, `debug.sh` | copied; `audio.gdb.in` not imported; `amiga/env.sh` was already here |
| `tools/comanche_model.py` | from X-Wing `tools/xwing_model.py`: the trace readers only |
| `tools/hunk_relocs.py` | copied |
| `tools/reference.py`, `tools/load_image.py`, `tools/snap_png.py` | adapted in P1 (changes below); `reference/milestones.csv` and `tools/root_model.py` written here |
| `tools/surface.py` | adapted in P2 (changes below) |
| `tools/sweep.py`, `tools/code_writes.py` | written in P2 after X-Wing's, whose MS C, overlay and fixup rules do not apply; their byte classes and outputs follow X-Wing's |
| `docs/phases.md`, `docs/translator-design.md` | rewritten from X-Wing's: each gate and decision marked kept or changed |
| `Makefile` | X-Wing's gate targets merged into the existing one, behind `tools/ledger.py` |

Not imported (port plan F10, take less): X-Wing's overlay check, census and seeds tools,
its sound checks and the FM
re-hoster (the sound is imported at `eecf1ba`, below), the release and WHDLoad tools (P9), the
Macintosh tools.

## Retired

X-Wing's back end, runtime and corpora came in with P0 and were removed in step 12, once
the 386 path replaced them and no image linked them: fixes to these in X-Wing no longer
apply here.

- the back end: `translator/` `cfg.py`, `compact.py`, `compute.py`, `emit.py`, `flags.py`,
  `gen.py`, `image.py`, `irq.py`, `lower.py`, `region.py`, `reglive.py`, `reuse.py`,
  `smc.py`, `support.py` and the generated-file check `check.py` (`make gen`, `gen-check`);
  the 386 back end is `lower386.py`, `support386.py` and `prog386.py` (`make gen386`);
- the runtime: `src/runtime/` but `platform.h`, `src/platform/host/host.c` and
  `src/platform/amiga/amiga_platform.c` with `FileDate.h`; the 386 runtime is
  `src/runtime386/`;
- the corpora and harnesses: `tests/x86_diff.py`, `x86_sabotage.py`, `m68k_diff.py`,
  `m68k_blocks.py`, `m68k_assembly.py`, `m68k_sabotage.py`, `cross_flags_cases.py`,
  `test_decode.py`, `test_guards.py`, the boundary oracle's `test_oracle_boundary.py`,
  `test_oracle_exception_writes.py`, `dosbox_retf.py`, `test_dosbox_retf.py` and its
  debug DOSBox-X (`tools/build_dosbox_x_debug.sh`, `make dos-oracle`), `audit.csv`,
  `host_run.py`, `host_resume.py`, `host_cov.c`, `irq_monitor.py`, `rep_replay.py`,
  `amiga_replay.{py,c,s}` and `amiga/milestone.gdb.in`; gates 3 to 5 are `tests/x86_386.py`,
  `m68k_386.py`, `m68k_prog386.py`, `host386.py` and `amiga_replay386.py`, and
  `tests/x86_386.py` keeps `x86_diff.py`'s `port_value`, `store_retry` and `spans`;
- the annotation tables only the old back end read (`align`, `bp-regions`,
  `code-pointers`, `data-tables`, `ems-ds`, `flags`, `irq-*`, `outline`, `ret-jumps`,
  `runtime`, `seg-repeat`, `tables`), all header-only;
- Wing Commander 2's later harness fixes (`e3f0f07`, `dfd3db4`), never applied: they change
  the retired harnesses.

## The shared DOS audio (AmigaXDev)

`src/audio` is AmigaXDev's `share/dos-runtime/audio`, vendored unedited at the commit its
`VENDOR` file names (`python3 -m amigaxdev.dosaudio sync . --commit C --from CHECKOUT`; the
build runs `dosaudio verify`). Changes to it go through AmigaXDev. Comanche's options are
`src/platform/amiga/port_config.h`; its music gate is `tools/fm_gate.py` over AmigaXDev's
`fm-check`. Comanche's tremolo and vibrato at the field's middle went into it as
`FM_FIELD_LFO` (AmigaXDev `069ef0d`); its deep-tremolo pitch rule into `fm-check`
(`a5e065e`).

## Imported at eecf1ba (the sound)

X-Wing's later commit `eecf1ba` (owner, 2026-11-29: the pin moved for its Sound Blaster
player), for the sound on Paula. Its FM re-hoster is Secret Weapons of the Luftwaffe's
(the donor [design](design.md) names) with X-Wing's additive channels. Since 2026-12-11 the
re-hoster and its Paula backend are AmigaXDev's shared DOS audio instead (above).

| Path | Treatment |
|---|---|
| `src/platform/amiga/Audio.{cpp,h}` | adapted: no prerendered effects, effect player or cache (`fx_play.*`, `sfx.c`, `fm_effect_run.s` not imported: the game's effects are digital); the game's digital samples on at most two voices by loudness while they play, taken from the re-hoster by `FM_RESERVE` as X-Wing's effects take them, in place of `sb_play.c`'s voice, their banks in a Chip pool; the runtime's names from `rt386.h` |
| `src/platform/amiga/pcm_paula.{c,h}`, `pcm386.c` | written for this project (open work 16o): the channels from the driver's state at each DSP block, each played from Chip copies of its banks; the voices handed to the re-hoster's commands as X-Wing's `fx_play` hands its effects |
| `tests/test_pcm_paula.py` | written for this project: a synthetic driver and the recorded lockstep calls against a model of Paula's latch |
| `amiga/Makefile` | the audio objects (`Audio.o`, `fm_paula.o` and `paula_out.o` from `src/audio`, `pcm_paula.o`, `pcm386.o`); the root assembled per image with `RT_LIVE` in the live ones |
| `Makefile` | `sound-reference`, `t-fm`, `t-sab-fm` after X-Wing's; `t-pcm`, `t-sab-pcm`; the host's live root assembled with `RT_LIVE` |

## Local changes

| Path | Change | Why |
|---|---|---|
| all imported files | `XWING_` → `COM_`, `XWing` → `Comanche`, `xwing` → `comanche` in identifiers, paths and messages | the mechanical rename |
| `tools/comanche_model.py` | the overlay manager, music drivers and their constants dropped, and the module scope | Comanche has no overlays; the root's image is `tools/root_model.py`'s |
| `Makefile` | `JOBS` half the machine and exported as `COM_WORKERS`; every check at `nice -n 10` | the owner's rule (AGENTS.md) |
| `tests/uc.py` | moved here from `tools/uc.py` (one copy); `tools/inspect_disks.py` imports it from `tests/` | one Unicorn binding |
| `src/runtime386/platform.h` | moved from `src/runtime/`; `plat_sfx_*` removed | the 386 runtime's platform calls |
| `src/platform/amiga/Comanche.cpp` | the Audio calls removed; back at `eecf1ba`'s places, `Audio::service` in the field task after `amiga386_field` | the sound on Paula |
| `amiga/Makefile` | the `Audio::verticalBlank` audit removed; `EXTRA_CCFLAGS` for planted builds | `make smoke-sabotage` |
| `amiga/Makefile` | `replay386`: the 386 runtime's replay image, planted with `O386`, `OUT386` and `PLANT386` | gate 5 on the 68030 model |
| `amiga/Makefile` | `live386`; the main image on the 386 runtime (`platform386.c`, `clock386.c`, `src/runtime386` with `RT_LIVE`, `root386.s`, `COM_386`), the sync and replay variants removed | step 12 |
| `src/platform/amiga/Comanche.cpp`, `Input.cpp` | `COM_386`: the field task calls `amiga386_field`, keys go to `amiga386_scan`; `PLANT_PALETTE` | step 12, `make smoke-sabotage` |
| `src/platform/amiga/file_buffer.c`, `file_buffer.h`, `tests/test_file_buffer.py` | copied from X-Wing at `00183a9`; the header's measured read sizes are Comanche's (8 KiB reads), the test's platform names `platform386.c` | sound through disk I/O |
| `src/platform/amiga/Comanche.cpp`, `Comanche.h`, `Audio.cpp`, `Audio.h`, `platform386.c` | as X-Wing's `00183a9`: no mute in I/O windows, the window's VERTB server runs `Audio::verticalBlank` and causes `Audio::service`; the server counts the fields (`ioFrames` removed); reads and seeks through the read-ahead | sound through disk I/O |
| `src/platform/amiga/file_buffer.c`, `file_buffer.h`, `tests/test_file_buffer.py`, `platform386.c`, `Comanche.cpp` | X-Wing's uncommitted fixes of 2026-12-03 (no commit to pin yet), adapted: a short raw read marks the file's end, reads there need no window (`file_buffer_ended`, five plants); `endIO` takes a caused, undispatched sound interrupt off Exec's queue. X-Wing's size change to 8 KiB not taken: Comanche keeps 32 KiB (owner, 2026-12-03) | reads past a file's end opened a window each; a sound interrupt linked twice |
| `src/platform/amiga/Comanche.cpp` | `setPalette` only sets the next present's palette; a present with no rectangles shows a palette alone | the palette and its picture in one update (`make t-amiga-palette386`) |
| `src/platform/amiga/Audio.cpp` | the voice-sharing comment follows P7's two distinct sample voices, ranked by cached power and driver shift (`pcm386.c`, `pcm_paula.c`, written here); no mixer or driver-state change | the digital samples leave at least two voices for music (owner, 2026-12-16) |
| `Makefile` | `t-pcm-battle`: the field-by-field sample/music voice census and analyser plants (`tools/pcm_battle.py`) | P7's mission/rockets workload |
| `src/platform/amiga/Audio.cpp`, `amiga/Makefile`, `Makefile` | read the completed OPL snapshot, assemble the runtime's live IRQ0 wrapper, and retain the snapshot entry for the host's device check | publish each music update at the guest's IRQ0 return |
| `src/platform/amiga/Audio.{cpp,h}`, `Comanche.{cpp,h}`, `clock386.c`, `live386.c`, `pcm_paula.c`, `tests/test_pcm_paula.py` | AmigaXDev's shared DOS audio in place of the copied re-hoster and its own Paula code: `po_init` (delay 1, steps 0), `po_field` with the digital channels' voices lent, `po_vblank`, `po_tick` from the CIA tick before it posts, `po_step` from three copper interrupts a field (`Comanche.cpp`'s own COPER vector); the voice struct's `steps` | the shared audio (owner, 2026-12-11) |
| `src/platform/amiga/Comanche.cpp` | the sprites blank: `endIO` takes back the sprite DMA the OS turns on, both lists load every `SPRxPT` with a cleared sprite, the takeover disarms through `SPRxCTL` instead of writing over the data registers; `PLANT_SPRITE_DMA`, `PLANT_SPRITE_PTR` | sprite garbage over the screens after the I/O windows |
| `src/platform/amiga/Comanche.cpp`, `Input.cpp`, `amiga/Makefile` | the 386 runtime's paths only: no `COM_386`, `COM_SYNC` or `COM_REPLAY` builds, no `runtime.h`; `Input.cpp`'s grey-key flag is its own `E0` (100h) | X-Wing's runtime retired |
| `src/runtime/input.c` → `src/runtime386/keyboard386.c` | the BIOS's INT 09h words table and `rt_keyboard_irq` adapted as `irq1_handler` on one byte from port 60h (the E0 prefix its own byte); DOSBox-X's INT 09h sequence around it (INT 15h AH=4Fh must be the BIOS's, the EOI); `PLANT_BIOS_KEY` | step 12: a key before the game's keyboard vectors reaches the BIOS |
| `amiga/run.sh` | `INSTANCE`: its own run directory, pidfile and gdb port, as Downwell's `amiga/run.sh` at `dbce8104` | an interactive run stopped the harness's emulator |
| `amiga/run.sh`, `debug.sh` | the game directory is `tmp/dos/configured/COMANCHE` | Comanche's install |
| `amiga/run.sh`, `debug.sh` | `AMIGA_CPU` picks AmigaXDev's shared preset (68030: `a1200-030`), as X-Wing's `74cdaae` and Wing Commander 2's `ee235d4` | a bare `--cpu` emulated no data cache and booted the A600 ROM |
| `tools/reference.py` | Comanche's sites (`entry`, `pm`, `frame`, `keys`); pins of all 4 MB of RAM, VRAM except in text mode, DAC and written files; split into `check` and `compare` for `tools/test_reference.py`; a passing run's directory is removed unless `--keep` | the 32-bit game uses XMS; the sabotage plants |
| `tools/load_image.py` | the root's model is the LZEXE unpack (`tools/root_model.py`): the stub's writes must equal the model, system writers explain bytes, the GDT/IDT layout is checked; no overlays | Comanche has one module behind LZEXE |
| `tools/snap_png.py` | unchained 256-colour pages with an 82-byte stride and 240 rows; `--chain4` for mode 13h | Comanche's display |
| `tools/pc_run.py` | C: is mounted as the relative `c` (cwd is the run); `--read-watch` (`COM_READ_WATCH`) | the absolute host path left a byte in guest RAM, so pins depended on the checkout path; the frame-counter readers (P2) |
| `tools/reference.py` | `--read-watch` passed to every run | the map corpus (P2) |
| `tools/surface.py` | one module in three code modes from `tools/sweep.py`; interrupts with their mode, protected mode included; a software interrupt matched by its return IP | Comanche's extender |
| `translator/decode.py` | the 386 decoder beside X-Wing's (`decode(..., bits)`); `Insn` gains `cpu`, `bits`, `osize`, `asize`, `Mem` gains `asize` and `scale`, all defaulted, so X-Wing's decode is unchanged | gate 3: the forms of Comanche's map |
| `translator/sem.py`, `translator/ir.py` | `lift(i, stack)`: the 386 lifting (`_lift386`), with the ops `base`, `sload`, `loadl`, `storel` and the flags kind `shld`; X-Wing's lifting is `_lift186`, unchanged | gate 3 |
| `translator/interp.py` | `State32` (the 386 machine), `Sparse` memory, `Trap`, and an optional goto budget (`BUDGET`) for the harness; `execute` takes either state; a CS load at CPL 0 needs DPL 0, conforming code too (P4) | gates 3 and 4: Unicorn raises #GP |
| `tools/patches/dosbox-x-com-port-reads.patch` (new in the series) | `COM_PORT_READS=1`: every port read by module code except 3DAh, as runs in order with their service-event index (`trace/port-reads.csv`) | gate 5: the host run and the replay answer device reads with them |
| `tools/pc_run.py` | `--port-reads` | gate 5's host references |
| `tools/reference.py` | `--host`: interrupts only at the frozen poll points, the retrace and port-read logs, `manifest/host-milestones.sha256`, runs kept as `host-<milestone>` | gate 5's host references |
| `tools/build_dosbox_x.sh` | `make` at nice 10 on at most half the cores (`JOBS`) | the owner's rule (AGENTS.md) |
| `tools/patches/dosbox-x-com-map.patch` (new in the series) | executed bytes with their mode, executed bytes outside modules, writes above 1 MB, a read watch, protected-mode interrupt attribution through the IDT and GDT, more key names and held keys | gate 2 |
| `translator/ir.py`, `translator/sem.py` | the flags kind `imul1` (one-operand imul); `REF_KEPT` and `ref_written`: the flags the reference leaves as they were where the 386 leaves them undefined | gate 5: the reference's flag profile ([translator design](translator-design.md#comanches-runtime-p5)) |
| `translator/interp.py` | `status` writes the reference's values of the 386's undefined flags; `noref` (flags neither defines) and `strict` reads; rcl/rcr by a multiple of the width + 1 write nothing; `State32` never sets a descriptor's accessed bit and records the descriptors it read (`accessed`) | gate 5: RAM and the pushed FLAGS images match the reference |
| `tools/surface.py` | `tmp/map/vga-sites.csv`, a VGA site not a decoded instruction fails | gate 5: the VGA sites' lowering |
| `tools/reference.py` | `--opl` passed to every run (`trace/opl.csv`) | the sound references |
| `tools/patches/dosbox-x-com-joystick-b.patch` (new in the series, after `dosbox-x-com-joystick.patch`) | joystick B's axes (`kx`, `ky`) and its two buttons (`jb` masks to 15); both sticks enabled and centred at the arm under `COM_JOYSTICK` | the game's Flightstick w/Throttle reads joystick B's Y (step 14) |
| `tools/reference.py` | a milestone whose keys set the joystick runs with `--joystick` | the joystick milestones (step 14) |
| `src/platform/amiga/Comanche.cpp`, `DisplayQueue.h`, `amiga_platform.h` | the screen 320x240 (`AMIGA_SCREEN_ROWS`), the window centred on PAL and from line 15h on NTSC, the copper's first wait 16 lines above it (`AMIGA_COPPER_LINE`); `PLANT_WINDOW_200` | the game's 240 rows (owner's screenshots, 2026-11-29) |
| `src/platform/amiga/Input.cpp`, `Input.h`, `amiga_platform.h` | the mouse (INT 33h counts, `plat_mouse`, its script calls) replaced by port 2's joystick to the gameport (digital, or analog on the pot counters with port 1's throttle: `amiga_joystick_analog`) and the smoke's held buttons (`amiga_joystick_script`) | Comanche has no mouse support; the joystick (owner, 2026-11-29) |
| `src/platform/amiga/Input.cpp` | Del sends F11 and Help F12 (57h, 58h; the Amiga has neither), no longer the grey Delete | the right display's modes 4 and 5; keypad '.' is the right rudder (owner, 2026-11-30) |
| `src/platform/amiga/Comanche.cpp`, `Comanche.h`, `clock386.c`, `platform386.c` | the hand-back loads the OS's view as it is then (Intuition's, loaded in an I/O window), the takeover's only if the OS loaded none, with bitplane and sprite DMA on for a view loaded since; `restoreStatus` checks those. The test image's `STOPAT` (a runtime stop raised from the guest at a field), `PLANT_HANDBACK_VIEW` (the takeover's view handed back) and `PLANT_HANDBACK_DMA` (the DMA as found) | the grey screen after a stop and after the exit: no view at the takeover when started by `run.sh` (owner, 2026-11-30; `tests/amiga_stop386.py`) |
| `src/runtime386/platform.h`, `src/platform/host/host.s` | `plat_mouse` removed | Comanche has no mouse support |
| `src/platform/amiga/platform386.c` | a Workbench start makes the tool file's parent current (X-Wing's `wb_options`, `eecf1ba`) and reads the project icon's tool types; `amiga_report_stop`, a requester with the stop's line from Workbench; `PLANT_WB_DIR` (the tool's lock as the game's drawer) | the installed `Comanche.info`, default tool `data/Comanche` (step 15) |
| `src/platform/amiga/platform386.c` | the test image's `KEYS` (a list of keys pressed as `KEYAT`'s Enter is, at fields or after the previous make) | 16l's menus: a key's response timed and profiled (`tools/perf_keys.py`, `tools/perf_flight.py --after-key`); the debugger's writes do not reach the models |
| `src/main.cpp`, `src/platform/amiga/Comanche.cpp`, `Comanche.h` | `run` tells a runtime stop from the game's exit (`RT_GUEST_EXIT`); a stop returns 20 and is reported (`amiga_report_stop`); `PLANT_STOP_RESULT` | WHDLoad's "stopped" requester and the Workbench start's reason (step 15) |
| `src/platform/amiga/platform386.c` | the loader (`rt386_load`) runs inside `amiga_guest_call`, before the takeover, so its stop returns to the Shell; `PLANT_LOAD_OUTSIDE` | a missing `COMANCHE.EXE` crashed at startup (owner, 2026-12-03; `tests/amiga_stop386.py`) |
| `amiga/debug.sh` | `COM_DROP`: a file of the game directory left out of the run | `tests/amiga_stop386.py`: no `COMANCHE.EXE` |
| `amiga/debug.sh` | `COM_WORKBENCH`: an installed drawer started by Workbench from its `Comanche.info`, X-Wing's `XWING_WORKBENCH` at `eecf1ba` | `make test-release-workbench` |
| `tools/profile_report.py` | several captures of one run reported as one window; `--save` reduces a capture to its per-field, per-PC sums (`.npz`, with the ELF's SHA-256), read as captures are; the program's other code hunks (the c2p's `code` section) mapped through the hunk bases the capture records, section symbols left out | step 16's long windows (a 100-field capture of the flight is about 2 GB); the c2p's cycles had been filed as outside the first hunk |
| `tools/perf_flight.py` | `--after-open NAME`: consecutive captures from the first flip after the game opens a file (`amiga/perf_window.gdb`), each reduced between captures and reported apart and over the window; a runtime stop inside refuses it; `run_fixture` takes more FS-UAE options and the image's Shell arguments; `--keys LIST --after-key RAW [--fields N]`: the window from a test image's key (KEYS) | step 16's demo profile; the meter's plant (a slower clock, `tools/perf_meter.py`); 16l's menus (`tools/perf_keys.py`) |
| `tools/test_whdload.py` | the MMU presets on the native FS-UAE build (`$FSUAE`, fs-uae on PATH), not `$FSUAE_MMU`: AmigaXDev retired that binary at `c93726b` (every native build carries its 68040/060 MMU and cache fix), as X-Wing's `d563ed0` | `make test-whdload` |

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
unchanged), `tools/perf_flight.py` and `amiga/perf_flight.gdb`, adapted from
Wing Commander 2's at `1367440` (an ancestor of the pinned `cbcc6b6`; itself X-Wing's `0d20bcd`).
`tools/perf_replay.py` (the replay timed in the guest's field counter) is new here, and
step 16's `amiga/perf_window.gdb` (a long window, reduced capture by capture) and
`tools/profile_lowering.py` (the generated code priced by lowering class), and its meter,
`tools/perf_meter.py` with `amiga/perf_meter.gdb`, and 16l's `tools/perf_keys.py` with `amiga/perf_keys.gdb` (a key's response in the menus). Step 14's gameport
(`src/runtime386/gameport386.c`, written after DOSBox-X's `src/hardware/joystick.cpp` as the
reference runs it) and `tests/test_gameport386.py` are new here.
Step 13's coverage measure (`tools/route_gain.py`) is new here; the DOS create and write
in `src/runtime386/dos386.c` and `plat_create`/`plat_write` in
`src/platform/amiga/platform386.c` are adapted from X-Wing's `create_file` and `write_file`
(`src/runtime/dos.c` at `7d52e3c`).
Step 15's install helper (`tools/install-data/`): AmigaXDev's `share/install-data`
vendored unchanged (pinned in its `vendored.sha256`, identical at `b6d666f`), with the
adapter `install.c` written for Comanche's LHA volumes and its `Makefile`, `hashes.py`
and tests adapted from Wing Commander 2's `tools/install-data` at `cbcc6b6`.
Step 15's release ([release](release.md), [whdload](whdload.md)): `whdload/` (the slave
and its Makefile), `tools/test_whdload.py`, `tools/check_release.py`,
`tools/test_release_installer.py`, the two game icons of `release/Install` and
`amiga/workbench.gdb` and `tools/publish_release.py` from X-Wing's at `eecf1ba`, adapted (Comanche's sizes, quit key,
three floppies, the repository and notice, little-endian guest RAM; the MemFree `FASTSIZE` variants as Wing Commander
2's); `release/Install`, `ReadMe`, `release/icons/` and `tools/package_release.py` from
Wing Commander 2's at `cbcc6b6`, adapted (no PC floppy drive branch; WHDLoad told, not
required); `tools/test_release_workbench.sh` is new here, after X-Wing's
`make test-release-workbench`.

## Deferred

Nothing.
