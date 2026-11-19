SHELL := /bin/bash
.DEFAULT_GOAL := help
ENV := . amiga/env.sh &&

.PHONY: help verify-input dos-disks check inspect test-inspect dos-emulator dos-tree \
	dos-install dos-control dos-configure dos-play dos-shell dos-run contract-probe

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
	@echo 'make contract-probe the memory-contract timing probe on a1200-030 and a1200-060'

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

contract-probe:
	@amiga/contract_probe.sh
