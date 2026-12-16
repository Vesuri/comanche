SHELL := /bin/bash
.DEFAULT_GOAL := help
ENV := . amiga/env.sh &&

.PHONY: help verify-input dos-disks check inspect test-inspect dos-emulator dos-tree \
	dos-install dos-control dos-configure dos-play dos-shell dos-run dos-reference \
	dos-reference-sabotage map-corpus host-ref map map-sabotage contract-probe \
	gen386 test test-sabotage host386 t-host386 t-sab-host386 t-hle386 t-sab-hle386 t-load386 host386-live t-live386 t-sab-live386 t-amiga386 t-sab-amiga386 t-amiga-live386 t-sab-amiga-live386 amiga smoke smoke-sabotage sound-reference t-fm t-sab-fm t-pcm t-sab-pcm t-gameport t-sab-gameport t-vga386 t-sab-vga386 t-amiga-stop386 t-sab-amiga-stop386 t-amiga-palette386 t-sab-amiga-palette386 t-amiga-pcm386 t-sab-amiga-pcm386 t-file-buffer t-sab-file-buffer install-data test-install-data affected \
	amiga-release whdload test-whdload test-release-installer t-sab-release-installer \
	test-release-workbench t-sab-release-workbench release release-check publish

help:
	@echo 'make verify-input   verify the staged floppy archive (manifest/originals.sha256)'
	@echo 'make dos-disks      extract the three 1.44 MB images into tmp/dos/disks and verify them'
	@echo 'make check          verify the inputs and the shared toolchain'
	@echo 'make inspect        inventory the disks without running them (tmp/dos/inspect); INSPECT PASS'
	@echo 'make test-inspect   planted defects against the two-way LZEXE unpack check'
	@echo 'make dos-emulator   build the patched reference DOSBox-X (~/.local/src/comanche-dosbox-x)'
	@echo 'make dos-tree       check the emulator tree against the pinned tag and tools/patches'
	@echo 'make dos-install    run the original installer; INSTALL PASS; tmp/dos/installed'
	@echo 'make dos-control    the install negative control (a wrong disk 2 must fail)'
	@echo 'make dos-configure  run the original SOUNDSET; CONFIGURE PASS; tmp/dos/configured'
	@echo 'make dos-play       play the configured original in a window (CYCLES=, SOUND=adlib|none)'
	@echo 'make dos-shell      the same machine at a DOS prompt in C:\COMANCHE'
	@echo 'make dos-run RUN=name ARGS="..."   one headless traced run (tools/pc_run.py)'
	@echo 'make dos-reference  gate 1: the twenty-six milestones, image proof and pins; MILESTONES PASS'
	@echo 'make dos-reference-sabotage  every planted defect of dos-reference must be caught'
	@echo 'make map-corpus     gate 2: the milestones kept as traces with the frame-counter read watch'
	@echo 'make map            gate 2: static map, code writes and surface against the corpus; MAP PASS'
	@echo 'make map-sabotage   every planted defect of make map must be caught'
	@echo 'make host-ref       gates 5 and 6: the host references m01-m26 (poll points, port reads); pinned'
	@echo 'make contract-probe the memory-contract timing probe on a1200-030 and a1200-060'
	@echo 'make gen386         translate the root -> build/gen/root386.s, assembled and audited'
	@echo 'make test           decoder, x86 and 68020 differentials, the program, unit tests'
	@echo 'make test-sabotage  every planted defect of make test must be caught'
	@echo 'make t-host386      gates 5 and 6: the lockstep against them, every milestone from the entry'
	@echo 'make t-sab-host386  its planted runtimes and harness plants must each be caught'
	@echo 'make t-hle386       D17: the native twins against the original at their boundaries; t-sab-hle386 its plants'
	@echo 'make t-load386      the DOS loader: m01-m04 from COMANCHE.EXE, its entry against m01-boot-0'
	@echo 'make t-live386      step 12: the live runtime on the host, from the loader to m04 and with keys to m08'
	@echo 'make t-sab-live386  its planted runtimes must each be caught'
	@echo 'make t-amiga386     gate 5 on the 68030 model: the replay to m04-attract-external'
	@echo 'make t-sab-amiga386 its planted runtimes must each be caught (m02-logo)'
	@echo 'make t-amiga-live386 the live image, its CIA clock, on the 68030 model (m02-logo)'
	@echo 'make t-sab-amiga-live386 its planted live runtimes must each be caught'
	@echo 'make amiga          the A1200 image -> amiga/out/Comanche.exe'
	@echo 'make smoke          the image runs the game on the 68030 model; a frame equals the reference logo, a key and the joystick reach it'
	@echo 'make t-amiga-stop386 a runtime stop raised mid-game hands the machine back (STOPAT), a missing COMANCHE.EXE returns to the Shell; t-sab-amiga-stop386 its plant'
	@echo 'make t-amiga-palette386 the pilot selector's palette shown with its picture, none half loaded; t-sab-amiga-palette386'
	@echo 'make t-amiga-pcm386 the sound banks' Chip copies equal their guest bytes at each play; t-sab-amiga-pcm386'
	@echo 'make smoke-sabotage its planted images (stride, palette, exit, keys, sound, sprites, joystick) must each fail it'
	@echo 'make sound-reference milestone runs with the OPL log (ref/dosbox/runs/sound-*)'
	@echo 'make t-fm           the FM re-hoster against Nuked OPL on them; t-sab-fm its plants'
	@echo 'make t-pcm          the digital channels on Paula against the driver and the original; t-sab-pcm'
	@echo 'make t-pcm-battle   P7 battle: at most two sample voices, and the music voice census'
	@echo 'make t-gameport     the gameport model against the joystick references; t-sab-gameport'
	@echo 'make t-file-buffer  the files' read-ahead against dos.library's semantics; t-sab-file-buffer'
	@echo 'make t-vga386       the VGA model: the shown rows over the game mode set; t-sab-vga386'
	@echo 'make install-data   the release install helper, host and 68020 (build/install-data)'
	@echo 'make test-install-data  it reproduces the original install on the host and the 68020'
	@echo 'make amiga-release  the stripped release image -> amiga/out/Comanche-release.exe (docs/release.md)'
	@echo 'make whdload        the WHDLoad slaves -> build/whdload/ (docs/whdload.md)'
	@echo 'make test-whdload   the slave on the 68030 model: smoke, boot, load, the game run'
	@echo 'make test-release-installer  real Installer 43, every mode; t-sab-release-installer its plants'
	@echo 'make test-release-workbench  the installed Comanche.info started by Workbench on the 68030; t-sab-release-workbench its plant'
	@echo 'make release        package and audit dist/Comanche-$$(cat VERSION).lha (clean tree only)'
	@echo 'make release-check  audit the existing archive again, with its plant'
	@echo 'make publish        the GitHub release of the archive (dry run; PUBLISH=1 publishes)'
	@echo 'make affected       the recorded checks whose inputs changed (tools/ledger.py)'

verify-input:
	@shasum -a 256 -c manifest/originals.sha256

dos-disks:
	@tools/dos_disks.sh

check: verify-input
	@$(ENV) m68k-amiga-elf-gcc --version | head -1
	@$(ENV) python3 -c 'import amigaxdev.dos.mz_info' && echo 'amigaxdev: ok'
	@command -v dosbox-x >/dev/null && echo 'dosbox-x: ok'
	@command -v 7zz >/dev/null && echo '7zz: ok'

inspect: dos-disks
	@$(ENV) python3 tools/inspect_disks.py

test-inspect:
	@$(ENV) python3 tools/test_inspect.py

dos-emulator:
	@tools/build_dosbox_x.sh

dos-tree:
	@$(ENV) python3 tools/dosbox_x.py

dos-install: dos-disks
	@$(ENV) python3 tools/dos_reference.py install

dos-control: dos-disks
	@$(ENV) python3 tools/dos_reference.py control

dos-configure:
	@$(ENV) python3 tools/dos_reference.py configure

dos-play:
	@$(ENV) python3 tools/dos_reference.py play

dos-shell:
	@$(ENV) python3 tools/dos_reference.py shell

dos-run:
	@$(ENV) python3 tools/pc_run.py $(RUN) $(ARGS)

# Gate 1 (tools/reference.py): through the ledger on its own inputs, not the translator's.
COM_DOSBOX_X_SRC ?= $(HOME)/.local/src/comanche-dosbox-x
REF_IN = --input tools/reference.py --input tools/load_image.py --input tools/root_model.py \
	--input tools/unlzexe.py --input tools/comanche_model.py --input tools/pc_run.py \
	--input tools/dos_reference.py --input tools/dosbox_x.py --input tools/pins.py \
	--input tools/ledger.py --input reference --input manifest/milestones.sha256 \
	--input tmp/dos/configured \
	--tool 'python3 -c "import sys, capstone; print(sys.version, capstone.__version__)"' \
	--tool 'shasum -a 256 "$(COM_DOSBOX_X_SRC)/src/dosbox-x"' --limit 600 --stall 300
dos-reference:
	@$(ENV) python3 tools/ledger.py run dos-reference $(REF_IN) -- \
		python3 tools/reference.py --jobs $(JOBS)
dos-reference-sabotage:
	@$(ENV) python3 tools/ledger.py run sabotage-reference $(REF_IN) \
		--input tools/test_reference.py -- python3 tools/test_reference.py

# Gate 2 (docs/static-map.md): the map corpus is gate 1's milestones kept, with the read
# watch on the frame counter (DS 19E74h, root 1B674h) and its neighbours; the map checks
# run on it. Only this project's map-* runs are replaced.
MILESTONES := $(shell tail -n +2 reference/milestones.csv | cut -d, -f1)
MAP_RUNS = $(foreach m,$(MILESTONES),--input ref/dosbox/runs/map-$(m))
MAP_IN = --input tools/sweep.py --input tools/code_writes.py --input tools/surface.py \
	--input tools/comanche_model.py --input tools/root_model.py --input tools/unlzexe.py \
	--input tools/ledger.py --input annotations --input manifest/sync-set.txt \
	--input tmp/dos/configured $(MAP_RUNS) \
	--tool 'python3 -c "import sys, capstone; print(sys.version, capstone.__version__)"' --limit 300 --stall 120
map-corpus:
	@$(ENV) python3 tools/ledger.py run map-corpus $(REF_IN) -- bash -c \
		'rm -rf ref/dosbox/runs/map-m[0-9]* && python3 tools/reference.py --name map --keep \
		--jobs $(JOBS) --read-watch COMANCHE.EXE+1b66c:12'
# Gate 5's host references (tools/reference.py --host): m01-m04 with interrupts only at the
# frozen poll points and every port read logged, kept as ref/dosbox/runs/host-m*.
HOST_MILESTONES = m01-boot m02-logo m03-title m04-attract-external m05-attract-cockpit \
	m06-attract-second m07-pilots m08-main-menu m09-briefing m10-mission-start m11-flight m12-flight-f2 \
	m13-joystick m14-flightstick m15-weapons m16-detail-low m17-large-pixels m18-abort m19-exit \
	m20-overview m21-detail-high m22-detail-low m23-about m24-stats m25-demo m26-credits
host-ref:
	@$(ENV) python3 tools/ledger.py run host-ref $(REF_IN) --input manifest/host-milestones.sha256 \
		--input tmp/map/poll-points.csv -- python3 tools/reference.py --host --jobs $(JOBS) \
		$(HOST_MILESTONES)
map:
	@$(ENV) python3 tools/ledger.py run map $(MAP_IN) -- bash -c \
		'python3 tools/sweep.py && python3 tools/code_writes.py && python3 tools/surface.py'
map-sabotage:
	@$(ENV) python3 tools/ledger.py run sabotage-map $(MAP_IN) --input tools/test_map.py -- \
		python3 tools/test_map.py

contract-probe:
	@amiga/contract_probe.sh

# Checks (copied from X-Wing's Makefile at 7d52e3c and adapted). Each runs through the
# result ledger and bounded runner (tools/ledger.py, port plan F4 and F5): a check whose
# inputs are unchanged since its last pass prints that pass; its log is tmp/test/NAME.log.
# Half the machine, at nice 10 (AGENTS.md): make's jobs and each check's worker pool.
JOBS ?= $(shell echo $$(( ($$(sysctl -n hw.ncpu 2>/dev/null || nproc) + 1) / 2 )))
export COM_WORKERS ?= $(JOBS)
UNICORN_LIB ?= $(or $(AMIGA_UNICORN),$(HOME)/.local/share/amiga/unicorn)/lib/libunicorn.2.dylib
LEDGER_IN = --input translator --input tests --input annotations --input tools/comanche_model.py \
	--input tools/ledger.py \
	--tool 'python3 -c "import sys, capstone; print(sys.version, capstone.__version__)"' \
	--tool 'shasum -a 256 "$(UNICORN_LIB)" "$${VASM:-$$HOME/.local/vasmm68k_mot}"'
INSPECT_IN = --input tools/inspect_disks.py --input tools/unlzexe.py --input tools/pins.py \
	--input tools/test_inspect.py --input manifest --input tmp/dos/disks
# RUN name, command[, extra ledger arguments]
RUN = @$(ENV) nice -n 10 python3 tools/ledger.py run $(1) $(LEDGER_IN) $(3) -- $(2)

# make test: the 386 forms of Comanche's map (P3; tests/x86_386.py, test_decode386.py),
# their 68020 lowering (P4; tests/m68k_386.py) and the root's program (gen386,
# m68k_prog386.py): they need make map.
X86_TESTS = t-decode386 t-x86-386
M68K_TESTS = t-m68k-386 t-gen386 t-m68k-prog386
UNIT_TESTS = t-ledger t-inspect
SAB_TESTS = t-sab-x86-386 t-sab-m68k-386 t-sab-m68k-prog386 t-sab-ledger t-sab-inspect

test:
	@$(MAKE) -s -k -j$(JOBS) $(X86_TESTS) $(M68K_TESTS) $(UNIT_TESTS)
test-sabotage:
	@$(MAKE) -s -k -j$(JOBS) $(SAB_TESTS)

# The 386 forms: the map's decoded code (make map) and the root's bytes.
MAP386_IN = --input tmp/map/COMANCHE.EXE.cls --input tmp/map/modes.bin --input tmp/map/stub.cls \
	--input tools/sweep.py --input tools/root_model.py --input tools/unlzexe.py
t-decode386:
	$(call RUN,decode386,python3 tests/test_decode386.py,$(MAP386_IN))
t-x86-386:
	$(call RUN,x86-386,python3 tests/x86_386.py,$(MAP386_IN))
t-sab-x86-386:
	$(call RUN,sabotage-x86-386,python3 tests/x86_386_sabotage.py,$(MAP386_IN))
# The 68020 lowering of the same corpora on the host 68k core (P4).
t-m68k-386:
	$(call RUN,m68k-386,python3 tests/m68k_386.py,$(MAP386_IN))
t-sab-m68k-386:
	$(call RUN,sabotage-m68k-386,python3 tests/m68k_386_sabotage.py,$(MAP386_IN))
# The root as one 68020 program (P4, translator/prog386.py): make gen386 writes
# build/gen/root386.s, assembles it and runs its audit (tests/audit386.csv); its blocks
# against the oracle and their plants.
PROG386_IN = $(MAP386_IN) --input tmp/map/indirect.csv --input tmp/map/far-refs.csv \
	--input tmp/map/code-writes.csv --input tmp/map/poll-points.csv --input tmp/map/vga-sites.csv \
	--input src/hle386
gen386:
	@$(ENV) nice -n 10 python3 -m translator.prog386
t-gen386:
	$(call RUN,gen386,python3 -m translator.prog386,$(PROG386_IN))
t-m68k-prog386:
	$(call RUN,m68k-prog386,python3 tests/m68k_prog386.py,$(PROG386_IN))
t-sab-m68k-prog386:
	$(call RUN,sabotage-m68k-prog386,python3 tests/m68k_prog386_sabotage.py,$(PROG386_IN))
t-ledger:
	$(call RUN,ledger,python3 tools/test_ledger.py)
t-sab-ledger:
	$(call RUN,sabotage-ledger,python3 tools/test_ledger.py --sabotage)
t-inspect: dos-disks
	$(call RUN,inspect,python3 tools/inspect_disks.py,$(INSPECT_IN))
t-sab-inspect: dos-disks
	$(call RUN,sabotage-inspect,python3 tools/test_inspect.py,$(INSPECT_IN))

affected:
	@$(ENV) python3 tools/ledger.py affected

CROSS     = $${AMIGA_TOOLCHAIN}/bin/m68k-amiga-elf-
VASMELF   = $${VASM} -quiet -m68020 -Felf -x -nowarn=62

# Comanche's host image for tests/host386.py (P5): the root program (make gen386), the
# runtime on the 386 contract (src/runtime386) and the host platform. tests/host386_sabotage.py
# builds planted images with H386 (the directory) and PLANT386 (-DPLANT_...).
H386        ?= build/host386
PLANT386    ?=
RT386_C      = $(wildcard src/runtime386/*.c)
RT386_CFLAGS = -m68020 -O2 -ffreestanding -nostdlib -fomit-frame-pointer \
	-fno-tree-loop-distribute-patterns -Wall -Wextra -Werror -Isrc/runtime386 \
	-Ibuild/gen -ffunction-sections -fdata-sections
HOST386_OBJ  = $(H386)/host_s.o $(H386)/host386.o $(H386)/entry386.o \
	$(patsubst src/runtime386/%.c,$(H386)/%.o,$(RT386_C)) $(H386)/root386.o
# The root assembled per image: RT_LIVE gives the live builds their twins' live paths
# (src/hle386/mixer.s).
$(H386)/root386.o: build/gen/root386.s
	@mkdir -p $(dir $@)
	@$(ENV) $(VASMELF) $(PLANT386) -o $@ $<
$(H386)/entry386.o: src/runtime386/entry386.s build/gen/state386.inc
	@mkdir -p $(dir $@)
	@$(ENV) $(VASMELF) $(PLANT386) -Ibuild/gen -o $@ $<
$(H386)/host_s.o: src/platform/host/host.s
	@mkdir -p $(dir $@)
	@$(ENV) $(VASMELF) -o $@ $<
$(H386)/host386.o: src/platform/host/host386.c src/runtime386/rt386.h build/gen/state386.h
	@mkdir -p $(dir $@)
	@$(ENV) $(CROSS)gcc $(RT386_CFLAGS) $(PLANT386) -c -o $@ $<
$(H386)/%.o: src/runtime386/%.c src/runtime386/rt386.h src/runtime386/platform.h build/gen/state386.h
	@mkdir -p $(dir $@)
	@$(ENV) $(CROSS)gcc $(RT386_CFLAGS) $(PLANT386) -c -o $@ $<
# Keep the live OPL snapshot entry reachable for tests/host386_live.py's device check.
$(H386)/comanche386.elf: $(HOST386_OBJ) Makefile
	@$(ENV) $(CROSS)ld -Ttext=0x10000 -e _start --gc-sections \
		$(if $(findstring -DRT_LIVE,$(PLANT386)),-u dev_opl_snapshot) \
		-Map=$(@:.elf=.map) -o $@ $(HOST386_OBJ)
host386: gen386
	@$(MAKE) -s $(H386)/comanche386.elf
# Gates 5 and 6, the host lockstep (tests/host386.py) over every milestone, each from the
# entry, JOBS at a time; and its plants.
HOST386_IN = $(PROG386_IN) --input src/runtime386 --input src/platform/host \
	--input tests/host386.py --input tests/uc.py --input reference/milestones.csv \
	$(foreach m,$(HOST_MILESTONES),--input ref/dosbox/runs/host-$(m))
t-host386: host386
	$(call RUN,host386,env JOBS=$(JOBS) python3 tests/host386.py --all,$(HOST386_IN))
t-sab-host386: host386
	$(call RUN,sabotage-host386,python3 tests/host386_sabotage.py,$(HOST386_IN) --input tests/host386_sabotage.py)
# D17, the native twins (annotations/hle.csv's root rows, src/hle386) against the original
# at their routines' boundaries (tests/hle386.py), their live paths too (--live), and one
# plant in each.
t-hle386: host386
	$(call RUN,hle386,sh -c 'python3 tests/hle386.py && python3 tests/hle386.py --live',$(HOST386_IN) --input tests/hle386.py)
t-sab-hle386: host386
	$(call RUN,sabotage-hle386,python3 tests/hle386_sabotage.py,$(HOST386_IN) --input tests/hle386.py --input tests/hle386_sabotage.py)
# Step 12's DOS loader (src/runtime386/load386.c): m01-boot to m04-attract-external from
# the loader, its state checked against m01-boot-0 and DOSBox-X's own bytes watched.
t-load386: host386
	$(call RUN,load386,sh -c 'for m in m01-boot m02-logo m03-title m04-attract-external; do python3 tests/host386.py $$m --boot || exit 1; done',$(HOST386_IN))
# Step 12's live runtime on the host (tests/host386_live.py): RT_LIVE, nothing replayed,
# the deterministic clock of src/platform/host/host386.c; from the loader to
# m04-attract-external, to m08-main-menu with the reference's keys through port 60h and
# IRQ1 against the map corpus's run, and to m02-logo with a key in real mode (the BIOS's
# INT 09h); and its plants (tests/host386_live_sabotage.py).
host386-live: gen386
	@$(MAKE) -s H386=build/host386-live PLANT386=-DRT_LIVE build/host386-live/comanche386.elf
LIVE386_IN = $(HOST386_IN) --input tests/host386_live.py --input reference/milestones.csv \
	$(foreach m,m07-pilots m08-main-menu,--input ref/dosbox/runs/map-$(m))
t-live386: host386-live
	$(call RUN,live386,sh -c 'for m in m04-attract-external m08-main-menu "m02-logo --boot-key enter"; do python3 tests/host386_live.py $$m || exit 1; done',$(LIVE386_IN))
t-sab-live386: host386-live
	$(call RUN,sabotage-live386,python3 tests/host386_live_sabotage.py,$(LIVE386_IN) --input tests/host386_live_sabotage.py)
# Gate 5 on the 68030 model (tests/amiga_replay386.py): the replay image to
# m04-attract-external, and its plants on m02-logo. One emulator run at a time.
AMIGA386_IN = $(HOST386_IN) --input src/platform/amiga/replay386.c --input amiga/Makefile \
	--input amiga/debug.sh --input tests/amiga_replay386.py
t-amiga386: gen386
	$(call RUN,amiga386,python3 tests/amiga_replay386.py m04-attract-external,$(AMIGA386_IN))
t-sab-amiga386: gen386
	$(call RUN,sabotage-amiga386,python3 tests/amiga_replay386_sabotage.py,$(AMIGA386_IN) --input tests/amiga_replay386_sabotage.py)
# Step 12 on the 68030 model (tests/amiga_live386.py): the live image, its CIA clock, to
# m02-logo, and its plants. One emulator run at a time.
AMIGA_LIVE386_IN = $(HOST386_IN) --input src/platform/amiga/live386.c --input amiga/Makefile \
	--input amiga/debug.sh --input tests/amiga_live386.py --input tests/amiga_replay386.py \
	--input tests/host386_live.py
t-amiga-live386: gen386
	$(call RUN,amiga-live386,python3 tests/amiga_live386.py m02-logo,$(AMIGA_LIVE386_IN))
t-sab-amiga-live386: gen386
	$(call RUN,sabotage-amiga-live386,python3 tests/amiga_live386_sabotage.py,$(AMIGA_LIVE386_IN) --input tests/amiga_live386_sabotage.py)

# The A1200 image (amiga/Makefile: the game on the 386 runtime, live) and its smoke on
# the 68030 model (tests/amiga_smoke386.py): the takeover live, no stop or exit, and a
# shown frame equal to the reference's m02-logo frame; and its plants. One emulator run
# at a time.
amiga: gen386
	@$(ENV) $(MAKE) -s -C amiga > /dev/null
SMOKE386_IN = $(HOST386_IN) --input src/platform/amiga --input src/audio --input src/main.cpp --input amiga/Makefile \
	--input amiga/debug.sh --input tests/amiga_smoke386.py
smoke: gen386
	$(call RUN,smoke386,python3 tests/amiga_smoke386.py,$(SMOKE386_IN))
smoke-sabotage: gen386
	$(call RUN,sabotage-smoke386,python3 tests/amiga_smoke386_sabotage.py,$(SMOKE386_IN) --input tests/amiga_smoke386_sabotage.py)
# A runtime stop's hand-back on the 68030 model (STOPAT: a stop raised from the guest).
STOP386_IN = $(SMOKE386_IN) --input tests/amiga_stop386.py
t-amiga-stop386: gen386
	$(call RUN,amiga-stop386,python3 tests/amiga_stop386.py,$(STOP386_IN))
t-sab-amiga-stop386: gen386
	$(call RUN,sabotage-amiga-stop386,python3 tests/amiga_stop386.py --sabotage,$(STOP386_IN))
# The read-ahead for the game's files (src/platform/amiga/file_buffer.c) against a
# memory file with dos.library's semantics.
FILE_BUFFER_IN = --input src/platform/amiga/file_buffer.c --input src/platform/amiga/file_buffer.h \
	--input tests/test_file_buffer.py
t-file-buffer:
	$(call RUN,file-buffer,python3 tests/test_file_buffer.py,$(FILE_BUFFER_IN))
t-sab-file-buffer:
	$(call RUN,sabotage-file-buffer,python3 tests/test_file_buffer.py --sabotage,$(FILE_BUFFER_IN))
# The palette shown with its picture on the step 16 machine (the demo to the pilot selector).
PALETTE386_IN = $(SMOKE386_IN) --input tests/amiga_palette386.py --input tools/perf_flight.py
t-amiga-palette386: gen386
	$(call RUN,amiga-palette386,python3 tests/amiga_palette386.py,$(PALETTE386_IN))
t-sab-amiga-palette386: gen386
	$(call RUN,sabotage-amiga-palette386,python3 tests/amiga_palette386.py --sabotage,$(PALETTE386_IN))
PCM386_IN = $(SMOKE386_IN) --input tests/amiga_pcm386.py --input tools/perf_flight.py
t-amiga-pcm386: gen386
	$(call RUN,amiga-pcm386,python3 tests/amiga_pcm386.py,$(PCM386_IN))
t-sab-amiga-pcm386: gen386
	$(call RUN,sabotage-amiga-pcm386,python3 tests/amiga_pcm386.py --sabotage,$(PCM386_IN))

# The sound on Paula (docs/translator-design.md, Sound). The FM re-hoster
# (src/audio/fm_paula.c, the shared audio) on the OPL logs of four milestone runs (make
# sound-reference: tools/reference.py --opl, ref/dosbox/runs/sound-*) against Nuked OPL
# from the reference emulator's tree (tools/fm_gate.py, AmigaXDev's fm-check), and its
# planted pitch and level faults; the digital channels' player (src/platform/amiga/pcm_paula.c) against a model of
# the driver and of Paula's latch, and against the original's channels, plays and queues
# recorded from the host lockstep (tests/test_pcm_paula.py), and its plants.
NUKED = $(COM_DOSBOX_X_SRC)/src/hardware
FM_RUNS = m02-logo m04-attract-external m06-attract-second m11-flight
FM_OPL = ref/dosbox/runs/sound-$(1)/trace/opl.csv
sound-reference:
	@$(ENV) python3 tools/reference.py --opl --keep --name sound --jobs 4 $(FM_RUNS)
# tools/fm_gate.py: AmigaXDev's shared FM checker (fm-check, installed with the shared tools)
# with Comanche's bars, two references known exceptions (owner, 2026-12-11).
FM_CHECK_DIR = $(HOME)/.local/share/amiga/dos-runtime/tools
FM_IN = --input tools/fm_gate.py --input src/audio --input src/platform/amiga/port_config.h \
	--input "$(FM_CHECK_DIR)/fm-check" --input "$(FM_CHECK_DIR)/fm_check.cpp" \
	$(foreach m,$(FM_RUNS),--input $(call FM_OPL,$(m))) \
	--tool 'shasum -a 256 "$(NUKED)/nukedopl.cpp" "$(NUKED)/nukedopl.h"'
t-fm:
	$(call RUN,fm-paula,python3 tools/fm_gate.py,$(FM_IN))
t-sab-fm:
	$(call RUN,sabotage-fm-paula,sh -c 'for s in pitch level; do python3 tools/fm_gate.py --sabotage $$s || exit 1; done',$(FM_IN))
PCM_IN = $(HOST386_IN) --input src/platform/amiga/pcm_paula.c --input src/platform/amiga/pcm_paula.h \
	--input src/audio/fm_paula.h --input src/platform/amiga/port_config.h --input tests/test_pcm_paula.py
t-pcm: host386
	$(call RUN,pcm-paula,python3 tests/test_pcm_paula.py,$(PCM_IN))
t-sab-pcm: host386
	$(call RUN,sabotage-pcm-paula,python3 tests/test_pcm_paula.py --sabotage,$(PCM_IN))
# P7's battle route: sample reservations and the music voices on every field.
.PHONY: t-pcm-battle
BATTLE_IN = $(SMOKE386_IN) --input tools/pcm_battle.py --input tools/perf_flight.py \
	--input manifest/perf-tools.sha256
t-pcm-battle: amiga
	$(call RUN,pcm-battle,sh -c 'python3 tools/pcm_battle.py --self-test && python3 tools/pcm_battle.py tmp/pcm-battle',$(BATTLE_IN))
# The gameport (step 14): the model against the joystick milestones' recorded 201h (make host-ref).
GAMEPORT_IN = --input src/runtime386/gameport386.c --input src/runtime386/gameport386.h \
	--input ref/dosbox/runs/host-m13-joystick --input ref/dosbox/runs/host-m14-flightstick \
	--input ref/dosbox/runs/host-m12-flight-f2/trace/port-reads.csv \
	--input tools/root_model.py --input tools/unlzexe.py \
	--input manifest/dos-installed.sha256 --input tmp/dos/installed/COMANCHE/COMANCHE.MNU
t-gameport:
	$(call RUN,gameport,python3 tests/test_gameport386.py,$(GAMEPORT_IN))
t-sab-gameport:
	$(call RUN,sabotage-gameport,python3 tests/test_gameport386.py --sabotage,$(GAMEPORT_IN))
# The VGA model's displayed rows (the live builds' vga_view and vga_shown_changes) over the
# game's mode set (tests/test_vga386.py): 240 rows, row 239 of each page shown.
VGA386_IN = --input src/runtime386/vga386.c --input src/runtime386/rt386.h \
	--input src/runtime386/platform.h --input build/gen/state386.h
t-vga386: gen386
	$(call RUN,vga386,python3 tests/test_vga386.py,$(VGA386_IN))
t-sab-vga386: gen386
	$(call RUN,sabotage-vga386,python3 tests/test_vga386.py --sabotage,$(VGA386_IN))

# The release's install helper (tools/install-data/README.md): the user's three floppies
# (images or the OVERKILL volumes) to the game files, checked against the original
# installer's tree on the host, with its plants, and on the 68020 in FS-UAE.
INSTALL_DATA_IN = --input tools/install-data --input manifest/dos-disk-files.sha256 \
	--input manifest/dos-archive-files.sha256 --input tools/ledger.py --input tmp/dos/disks \
	--input tmp/dos/installed --tool 'cc --version' --tool 'm68k-amiga-elf-gcc --version' --limit 900
install-data:
	@$(ENV) $(MAKE) -s -C tools/install-data all amiga
test-install-data: install-data
	@$(ENV) nice -n 10 python3 tools/ledger.py run install-data $(INSTALL_DATA_IN) -- sh -c \
		'python3 tools/install-data/test_install.py build/install-data/ComancheInstallData && \
		python3 tools/install-data/test_install.py build/install-data/ComancheInstallData --sabotage && \
		python3 tools/install-data/test_amiga.py build/install-data/ComancheInstallData.exe'

# Release (docs/release.md, docs/whdload.md), after X-Wing's at eecf1ba. The release image
# is built in build/amiga-release with RELEASE=1 (COM_RELEASE: no test arguments) and
# stripped to amiga/out/Comanche-release.exe: WHDLoad's LoadSeg of the symbol hunks never
# returns (X-Wing).
amiga-release: gen386
	@mkdir -p build/amiga-release && ln -sf ../../amiga/Makefile build/amiga-release/Makefile
	@$(ENV) $(MAKE) -s -C build/amiga-release REPO=../.. RELEASE=1 > /dev/null
	@$(ENV) elf2hunk build/amiga-release/out/Comanche.elf amiga/out/Comanche-release.exe -s
	python3 tools/hunk_relocs.py amiga/out/Comanche-release.exe
	python3 tools/hunk_relocs.py --release-of build/amiga-release/out/Comanche.exe amiga/out/Comanche-release.exe
whdload:
	@$(ENV) $(MAKE) -s -C whdload all test smoke boot-test load-test memfree > /dev/null
RELEASE_IN = $(SMOKE386_IN) --input whdload --input release --input tools/install-data \
	--input tools/package_release.py --input tools/test_whdload.py \
	--input tools/test_release_installer.py --input amiga/workbench.gdb --input VERSION \
	--input tmp/dos/disks --input tmp/dos/installed --tool 'm68k-amiga-elf-gcc --version'
test-whdload: amiga-release whdload
	$(call RUN,whdload,sh -c 'for m in smoke boot load run; do python3 tools/test_whdload.py --mode $$m || exit 1; done',$(RELEASE_IN) --limit 1800)
test-release-installer: amiga-release whdload install-data
	$(call RUN,release-installer,python3 tools/test_release_installer.py,$(RELEASE_IN) --limit 3600)
t-sab-release-installer: amiga-release whdload install-data
	$(call RUN,sabotage-release-installer,python3 tools/test_release_installer.py --sabotage,$(RELEASE_IN) --limit 3600)
# The direct start: Installer installs the package (fresh, --keep) and Workbench starts its
# Comanche.info (default tool data/Comanche) on the 68030 model with 8 MiB Fast; the
# release image must run the game 600 fields (amiga/workbench.gdb).
test-release-workbench: amiga-release whdload install-data
	$(call RUN,release-workbench,sh tools/test_release_workbench.sh,$(RELEASE_IN) --input tools/test_release_workbench.sh --limit 1800)
t-sab-release-workbench: amiga-release whdload install-data
	$(call RUN,sabotage-release-workbench,sh tools/test_release_workbench.sh --sabotage,$(RELEASE_IN) --input tools/test_release_workbench.sh --limit 1800)
# Release from committed sources only; never a diagnostic build.
RELEASE_ARCHIVE = dist/Comanche-$$(cat VERSION).lha
release:
	@git diff --quiet HEAD || { echo "release needs a clean tree: commit or stash first"; exit 1; }
	$(MAKE) amiga-release whdload install-data
	mkdir -p dist
	python3 tools/package_release.py amiga/out/Comanche-release.exe dist
	python3 tools/check_release.py $(RELEASE_ARCHIVE)
	python3 tools/check_release.py $(RELEASE_ARCHIVE) --plant BACK.DTA
	cd dist && shasum -a 256 Comanche-$$(cat ../VERSION).lha > Comanche-$$(cat ../VERSION).lha.sha256
release-check:
	python3 tools/check_release.py $(RELEASE_ARCHIVE)
	python3 tools/check_release.py $(RELEASE_ARCHIVE) --plant BACK.DTA
# GitHub release of the archive make release built (docs/release.md, "Publishing"):
# a dry run unless PUBLISH=1. After X-Wing's at eecf1ba.
publish:
	@git diff --quiet HEAD || { echo "publish needs a clean tree: commit or stash first"; exit 1; }
	$(MAKE) amiga-release whdload install-data
	python3 tools/check_release.py $(RELEASE_ARCHIVE)
	cd dist && shasum -a 256 -c Comanche-$$(cat ../VERSION).lha.sha256
	PUBLISH=$(PUBLISH) python3 tools/publish_release.py
