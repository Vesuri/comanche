SHELL := /bin/bash
.DEFAULT_GOAL := help
ENV := . amiga/env.sh &&

.PHONY: help verify-input dos-disks check inspect test-inspect dos-emulator dos-tree \
	dos-install dos-control dos-configure dos-play dos-shell dos-run dos-reference \
	dos-reference-sabotage map-corpus host-ref map map-sabotage contract-probe \
	dos-oracle gen gen-check gen-fresh gen386 test test-sabotage host host386 t-host386 t-sab-host386 t-load386 host386-live t-live386 t-sab-live386 t-amiga386 t-sab-amiga386 t-amiga-live386 t-sab-amiga-live386 amiga smoke smoke-sabotage install-data test-install-data affected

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
	@echo 'make dos-reference  gate 1: the eleven milestones, image proof and pins; MILESTONES PASS'
	@echo 'make dos-reference-sabotage  every planted defect of dos-reference must be caught'
	@echo 'make map-corpus     gate 2: the milestones kept as traces with the frame-counter read watch'
	@echo 'make map            gate 2: static map, code writes and surface against the corpus; MAP PASS'
	@echo 'make map-sabotage   every planted defect of make map must be caught'
	@echo 'make host-ref       gate 5: the host references m01-m04 (poll points, port reads); pinned'
	@echo 'make contract-probe the memory-contract timing probe on a1200-030 and a1200-060'
	@echo 'make dos-oracle     build the unpatched debug DOSBox-X the boundary corpus checks against'
	@echo 'make gen            translate the modules in scope -> build/gen (none before P2)'
	@echo 'make gen-check      G1: headers, digests and byte-identical regeneration of build/gen'
	@echo 'make test           decoder, x86 and 68020 differentials, blocks, guards, unit tests'
	@echo 'make test-sabotage  every planted defect of make test must be caught'
	@echo 'make host           the generated program and runtime for the host 68020 harness'
	@echo 'make t-load386      the DOS loader: m01-m04 from COMANCHE.EXE, its entry against m01-boot-0'
	@echo 'make t-live386      step 12: the live runtime on the host, from the loader to m04, no replay'
	@echo 'make t-sab-live386  its planted runtimes must each be caught'
	@echo 'make t-amiga386     gate 5 on the 68030 model: the replay to m04-attract-external'
	@echo 'make t-sab-amiga386 its planted runtimes must each be caught (m02-logo)'
	@echo 'make t-amiga-live386 the live image, its CIA clock, on the 68030 model (m02-logo)'
	@echo 'make t-sab-amiga-live386 its planted live runtimes must each be caught'
	@echo 'make amiga          the A1200 image -> amiga/out/Comanche.exe'
	@echo 'make smoke          the image boots on the 68030 model, runs 200 fields, hands back'
	@echo 'make smoke-sabotage a planted early hand-back must fail the smoke'
	@echo 'make install-data   the release install helper, host and 68020 (build/install-data)'
	@echo 'make test-install-data  it reproduces the original install on the host and the 68020'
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
HOST_MILESTONES = m01-boot m02-logo m03-title m04-attract-external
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

dos-oracle:
	@tools/build_dosbox_x_debug.sh

# Checks (copied from X-Wing's Makefile at 7d52e3c and adapted). Each runs through the
# result ledger and bounded runner (tools/ledger.py, port plan F4 and F5): a check whose
# inputs are unchanged since its last pass prints that pass; its log is tmp/test/NAME.log.
# Half the machine, at nice 10 (AGENTS.md): make's jobs and each check's worker pool.
JOBS ?= $(shell echo $$(( ($$(sysctl -n hw.ncpu 2>/dev/null || nproc) + 1) / 2 )))
export COM_WORKERS ?= $(JOBS)
UNICORN_LIB ?= $(or $(AMIGA_UNICORN),$(HOME)/.local/share/amiga/unicorn)/lib/libunicorn.2.dylib
COM_DOSBOX_X_DEBUG_SRC ?= $(HOME)/.local/src/comanche-dosbox-x-debug
LEDGER_IN = --input translator --input tests --input annotations --input tools/comanche_model.py \
	--input tools/ledger.py \
	--tool 'python3 -c "import sys, capstone; print(sys.version, capstone.__version__)"' \
	--tool 'shasum -a 256 "$(UNICORN_LIB)" "$${VASM:-$$HOME/.local/vasmm68k_mot}"'
ORACLE_IN = --tool 'git -C "$(COM_DOSBOX_X_DEBUG_SRC)" rev-parse HEAD' \
	--tool 'shasum -a 256 "$(COM_DOSBOX_X_DEBUG_SRC)/src/dosbox-x"'
INSPECT_IN = --input tools/inspect_disks.py --input tools/unlzexe.py --input tools/pins.py \
	--input tools/test_inspect.py --input manifest --input tmp/dos/disks
# RUN name, command[, extra ledger arguments]
RUN = @$(ENV) nice -n 10 python3 tools/ledger.py run $(1) $(LEDGER_IN) $(3) -- $(2)

# make test: X-Wing's real-mode corpora (synthetic, P0) and the 386 forms of Comanche's
# map (P3; tests/x86_386.py, test_decode386.py) and their 68020 lowering (P4;
# tests/m68k_386.py): they need make map. The boundary corpus
# and the RETF oracle need make dos-oracle.
# The boundary corpus does not shard (its cases are one list): one run, about 10 min.
X86_TESTS = t-decode t-x86-space t-x86-boundary t-oracle-boundary t-oracle-exception-writes \
	t-dosbox-retf t-decode386 t-x86-386
M68K_TESTS = t-m68k-space t-m68k-boundary t-blocks t-guards t-m68k-386 t-gen386 t-m68k-prog386
UNIT_TESTS = t-ledger t-inspect
SAB_TESTS = t-sab-x86 t-sab-x86-386 t-sab-m68k t-sab-m68k-386 t-sab-m68k-prog386 t-sab-oracle-boundary t-sab-oracle-exception-writes \
	t-sab-dosbox-retf t-sab-ledger t-sab-inspect

gen:
	@$(ENV) python3 -m translator.gen > /dev/null
gen-check:
	@$(ENV) python3 -m translator.check gen --regen
gen-fresh:
	@$(ENV) python3 -m translator.check gen
test: gen
	@$(MAKE) -s gen-check
	@$(MAKE) -s -k -j$(JOBS) $(X86_TESTS) $(M68K_TESTS) $(UNIT_TESTS)
test-sabotage: gen
	@$(MAKE) -s -k -j$(JOBS) $(SAB_TESTS)

t-decode:
	$(call RUN,decode,python3 tests/test_decode.py)
t-x86-space:
	$(call RUN,x86-space,python3 tests/x86_diff.py --only space --shard 0/1)
t-x86-boundary:
	$(call RUN,x86-boundary,python3 tests/x86_diff.py --only boundary --shard 0/1,$(ORACLE_IN))
t-oracle-boundary:
	$(call RUN,oracle-boundary,python3 tests/test_oracle_boundary.py)
t-sab-oracle-boundary:
	$(call RUN,sabotage-oracle-boundary,python3 tests/test_oracle_boundary.py --sabotage)
t-oracle-exception-writes:
	$(call RUN,oracle-exception-writes,python3 tests/test_oracle_exception_writes.py)
t-sab-oracle-exception-writes:
	$(call RUN,sabotage-oracle-exception-writes,python3 tests/test_oracle_exception_writes.py --sabotage)
t-dosbox-retf:
	$(call RUN,dosbox-retf,python3 tests/test_dosbox_retf.py,$(ORACLE_IN))
t-sab-dosbox-retf:
	$(call RUN,sabotage-dosbox-retf,python3 tests/test_dosbox_retf.py --sabotage,$(ORACLE_IN))
t-sab-x86:
	$(call RUN,sabotage-x86,python3 tests/x86_sabotage.py,$(ORACLE_IN))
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
	--input tmp/map/code-writes.csv --input tmp/map/poll-points.csv --input tmp/map/vga-sites.csv
gen386:
	@$(ENV) nice -n 10 python3 -m translator.prog386
t-gen386:
	$(call RUN,gen386,python3 -m translator.prog386,$(PROG386_IN))
t-m68k-prog386:
	$(call RUN,m68k-prog386,python3 tests/m68k_prog386.py,$(PROG386_IN))
t-sab-m68k-prog386:
	$(call RUN,sabotage-m68k-prog386,python3 tests/m68k_prog386_sabotage.py,$(PROG386_IN))
t-m68k-space:
	$(call RUN,m68k-space,python3 tests/m68k_diff.py --only space --shard 0/1)
# The boundary shard records its x86 side for the 68020 plants.
t-m68k-boundary:
	$(call RUN,m68k-boundary,python3 tests/m68k_diff.py --only boundary --shard 0/1 \
		--record tmp/test/x86-side-boundary.pkl,$(ORACLE_IN))
t-blocks:
	$(call RUN,blocks,python3 tests/m68k_blocks.py)
t-guards:
	$(call RUN,guards,python3 tests/test_guards.py)
t-sab-m68k: t-m68k-boundary
	$(call RUN,sabotage-m68k,python3 tests/m68k_sabotage.py,$(ORACLE_IN) --input tmp/test/x86-side-boundary.pkl)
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

# The host image for tests/host_run.py (copied from X-Wing's; its harness runs in P5).
CROSS     = $${AMIGA_TOOLCHAIN}/bin/m68k-amiga-elf-
VASMELF   = $${VASM} -quiet -m68020 -Felf -x -nowarn=62
RT_CFLAGS = -m68020 -O2 -ffreestanding -nostdlib -fomit-frame-pointer \
	-fno-tree-loop-distribute-patterns -Wall -Wextra -Werror -Isrc/runtime -DCOM_SYNC \
	-DCOM_RESUME -ffunction-sections -fdata-sections
RUNTIME_C = $(wildcard src/runtime/*.c)
HOST_OBJ  = build/host/host_s.o build/host/host.o build/host/rt_entry.o \
	$(patsubst src/runtime/%.c,build/host/%.o,$(RUNTIME_C)) build/host/program.o
build/host/program.o: build/gen/program.s $(wildcard build/gen/*.s)
	@mkdir -p $(dir $@)
	@$(ENV) cd build/gen && $(VASMELF) -DCOM_SYNC=1 -o ../host/program.o program.s
build/host/rt_entry.o: src/runtime/rt_entry.s
	@mkdir -p $(dir $@)
	@$(ENV) $(VASMELF) -Isrc/runtime -o $@ $<
build/host/host_s.o: src/platform/host/host.s
	@mkdir -p $(dir $@)
	@$(ENV) $(VASMELF) -o $@ $<
build/host/host.o: src/platform/host/host.c src/runtime/runtime.h src/runtime/platform.h
	@mkdir -p $(dir $@)
	@$(ENV) $(CROSS)gcc $(RT_CFLAGS) -c -o $@ $<
build/host/%.o: src/runtime/%.c src/runtime/runtime.h src/runtime/platform.h
	@mkdir -p $(dir $@)
	@$(ENV) $(CROSS)gcc $(RT_CFLAGS) -c -o $@ $<
build/host/comanche.elf: $(HOST_OBJ)
	@$(ENV) $(CROSS)ld -Ttext=0x10000 -e _start -Map=$(@:.elf=.map) -o $@ $(HOST_OBJ)
host: gen-fresh build/host/comanche.elf

# Comanche's host image for tests/host386.py (P5): the root program (make gen386), the
# runtime on the 386 contract (src/runtime386) and the host platform. tests/host386_sabotage.py
# builds planted images with H386 (the directory) and PLANT386 (-DPLANT_...).
H386        ?= build/host386
PLANT386    ?=
RT386_C      = $(wildcard src/runtime386/*.c)
RT386_CFLAGS = -m68020 -O2 -ffreestanding -nostdlib -fomit-frame-pointer \
	-fno-tree-loop-distribute-patterns -Wall -Wextra -Werror -Isrc/runtime386 -Isrc/runtime \
	-Ibuild/gen -ffunction-sections -fdata-sections
HOST386_OBJ  = $(H386)/host_s.o $(H386)/host386.o $(H386)/entry386.o \
	$(patsubst src/runtime386/%.c,$(H386)/%.o,$(RT386_C)) build/gen/root386.o
$(H386)/entry386.o: src/runtime386/entry386.s build/gen/state386.inc
	@mkdir -p $(dir $@)
	@$(ENV) $(VASMELF) $(PLANT386) -Ibuild/gen -o $@ $<
$(H386)/host_s.o: src/platform/host/host.s
	@mkdir -p $(dir $@)
	@$(ENV) $(VASMELF) -o $@ $<
$(H386)/host386.o: src/platform/host/host386.c src/runtime386/rt386.h build/gen/state386.h
	@mkdir -p $(dir $@)
	@$(ENV) $(CROSS)gcc $(RT386_CFLAGS) $(PLANT386) -c -o $@ $<
$(H386)/%.o: src/runtime386/%.c src/runtime386/rt386.h src/runtime/platform.h build/gen/state386.h
	@mkdir -p $(dir $@)
	@$(ENV) $(CROSS)gcc $(RT386_CFLAGS) $(PLANT386) -c -o $@ $<
$(H386)/comanche386.elf: $(HOST386_OBJ)
	@$(ENV) $(CROSS)ld -Ttext=0x10000 -e _start --gc-sections -Map=$(@:.elf=.map) -o $@ $(HOST386_OBJ)
host386: gen386
	@$(MAKE) -s $(H386)/comanche386.elf
# Gate 5's host lockstep (tests/host386.py) to m04-attract-external, and its plants.
HOST386_IN = $(PROG386_IN) --input src/runtime386 --input src/platform/host --input src/runtime/platform.h \
	--input tests/host386.py --input tests/uc.py \
	$(foreach m,m01-boot m02-logo m03-title m04-attract-external,--input ref/dosbox/runs/host-$(m))
t-host386: host386
	$(call RUN,host386,sh -c 'for m in m01-boot m02-logo m03-title m04-attract-external; do python3 tests/host386.py $$m || exit 1; done',$(HOST386_IN))
t-sab-host386: host386
	$(call RUN,sabotage-host386,python3 tests/host386_sabotage.py,$(HOST386_IN) --input tests/host386_sabotage.py)
# Step 12's DOS loader (src/runtime386/load386.c): m01-boot to m04-attract-external from
# the loader, its state checked against m01-boot-0 and DOSBox-X's own bytes watched.
t-load386: host386
	$(call RUN,load386,sh -c 'for m in m01-boot m02-logo m03-title m04-attract-external; do python3 tests/host386.py $$m --boot || exit 1; done',$(HOST386_IN))
# Step 12's live runtime on the host (tests/host386_live.py): RT_LIVE, nothing replayed,
# the deterministic clock of src/platform/host/host386.c; from the loader to
# m04-attract-external, and its plants (tests/host386_live_sabotage.py).
host386-live: gen386
	@$(MAKE) -s H386=build/host386-live PLANT386=-DRT_LIVE build/host386-live/comanche386.elf
LIVE386_IN = $(HOST386_IN) --input tests/host386_live.py
t-live386: host386-live
	$(call RUN,live386,python3 tests/host386_live.py m04-attract-external,$(LIVE386_IN))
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

# The A1200 image (amiga/Makefile) and its smoke on the 68030 model (amiga/smoke.gdb):
# COM_SMOKE_OK only at a hand-back after 100 live fields. The plant hands back after 50.
amiga: gen-fresh
	@$(ENV) $(MAKE) -s -C amiga > /dev/null
smoke: amiga
	@mkdir -p tmp/test
	@$(ENV) AMIGA_CPU=68030 amiga/debug.sh "" "$$PWD/amiga/smoke.gdb" > tmp/test/smoke.log 2>&1; \
	if grep -q '^COM_SMOKE_OK' tmp/test/smoke.log; then \
		echo "ok    smoke: $$(grep '^COM_SMOKE_OK' tmp/test/smoke.log)"; \
	else echo "FAIL  smoke (tmp/test/smoke.log)"; tail -n 5 tmp/test/smoke.log; exit 1; fi
smoke-sabotage: gen-fresh
	@mkdir -p build/amiga-plant tmp/test
	@ln -sf ../../amiga/Makefile build/amiga-plant/Makefile
	@$(ENV) $(MAKE) -s -C build/amiga-plant REPO=../.. EXTRA_CCFLAGS=-DEMPTY_FIELDS=50 > /dev/null
	@$(ENV) AMIGA_CPU=68030 COM_ELF="$$PWD/build/amiga-plant/out/Comanche.elf" amiga/debug.sh "" \
		"$$PWD/amiga/smoke.gdb" "$$PWD/build/amiga-plant/out/Comanche.exe" > tmp/test/smoke-plant.log 2>&1; \
	if grep -q '^COM_SMOKE_EARLY_EXIT' tmp/test/smoke-plant.log; then \
		echo "ok    smoke plant caught: $$(grep '^COM_SMOKE_EARLY_EXIT' tmp/test/smoke-plant.log)"; \
	else echo "FAIL  smoke plant not caught (tmp/test/smoke-plant.log)"; tail -n 5 tmp/test/smoke-plant.log; exit 1; fi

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
