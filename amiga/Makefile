# Comanche — Amiga cross-build (m68k-amiga-elf-gcc), A1200 68020/AGA. Copied from X-Wing
# amiga/Makefile at 7d52e3c (itself from Secret Weapons of the Luftwaffe); audio left out.
#
#   . ./env.sh && make   — build out/Comanche.exe (SYNC=1: the sync image)
#   make clean           — remove obj/ and out/
#   ./run.sh             — boot in FS-UAE (A1200, Kickstart 3.1)
#   ./debug.sh [ROM] [fixture.gdb] — source-level debug via the FS-UAE GDB stub
#
# Code lives under $(REPO)/src; this directory holds only build infrastructure.

OUT      = out/Comanche
CC       = m68k-amiga-elf-gcc
AS       = m68k-amiga-elf-as
VASM     = vasmm68k_mot
OBJDUMP  = m68k-amiga-elf-objdump
PYTHON   = python3
SDKDIR   = $(abspath $(dir $(shell which $(CC)))../m68k-amiga-elf/sys-include)
SUPPORT  = $(abspath $(dir $(shell which $(CC)))../../support)
REPO      = ..
AMIGA_PYLIB ?= $(HOME)/.local/share/amiga/pylib
AMIGA_SRC = $(REPO)/src/platform/amiga
FRAMEWORK = $(AMIGA_SRC)/framework
RUNTIME   = $(REPO)/src/runtime
GEN       = $(REPO)/build/gen

CCFLAGS  = -g -MP -MMD -m68020 -msoft-float -O2 -nostdlib \
	-fomit-frame-pointer -fno-tree-loop-distribution \
	-ffunction-sections -fdata-sections -Wall -Wextra -Werror \
	-Wno-volatile-register-var
CPPFLAGS = $(CCFLAGS) -fno-rtti -fno-exceptions -fno-use-cxa-atexit -fcheck-new \
	-std=gnu++17 -fpermissive -Wno-write-strings -Wno-pointer-arith \
	-Wno-ignored-qualifiers -Wno-sign-compare \
	-Wno-parentheses -Wno-unused-parameter \
	-include "$(FRAMEWORK)/SASCCompat.h" \
	-I"$(FRAMEWORK)" -I"$(FRAMEWORK)/compat-include" -I"$(AMIGA_SRC)" -I"$(RUNTIME)"
ASFLAGS  = -mcpu=68020 -g --register-prefix-optional -I"$(SDKDIR)"
VASMFLAGS = -m68020 -Felf -quiet -x -no-opt -nowarn=62 -I"$(SDKDIR)" -Iobj
# Generated code: vasm picks branch sizes (translator/emit.py output, never edited).
VASMGEN  = -m68020 -Felf -quiet -x -nowarn=62
# EXTRA_CCFLAGS: a planted build (make smoke-sabotage), never a release.
CCFLAGS += $(EXTRA_CCFLAGS)
LDFLAGS  = -Wl,--emit-relocs,--gc-sections,-Ttext=0,-Map=$(OUT).map

# start.o first: DOS enters the first hunk at offset 0, and the link check below
# holds _start there.
OBJECTS = obj/start.o obj/main.o obj/Comanche.o obj/Input.o obj/GCCRuntime.o \
	obj/framework_amiga_hardware.o obj/framework_bitmap.o \
	obj/framework_copper_list.o obj/framework_palette24.o \
	obj/gcc8_c_support.o obj/gcc8_a_support.o obj/memory.o obj/version.o \
	obj/amiga_platform.o obj/amiga_run.o obj/c2p1x1_8_c5_bm.o obj/rt_entry.o \
	$(patsubst $(RUNTIME)/%.c,obj/rt_%.o,$(wildcard $(RUNTIME)/*.c)) obj/program.o

# Sync image (Secret Weapons of the Luftwaffe's docs/irq-plan.md I8): the
# generated sync-point checks and the runtime's sync mode (no tick at the CIA
# interrupt, keys as IRQ1), for make amiga-sync and every replay image.
# Production has neither.
ifneq ($(SYNC)$(REPLAY),)
CCFLAGS += -DCOM_SYNC
VASMGEN += -DCOM_SYNC=1
VASMFLAGS += -DCOM_SYNC=1
endif

# Diagnostic replay image (tests/amiga_replay.py), built in its own working
# directory from the reference's recorded inputs in $(REPLAY); never a release.
ifneq ($(REPLAY),)
CCFLAGS += -DCOM_REPLAY -I"$(REPLAY)"
VASMFLAGS += -DCOM_REPLAY=1
# --screen: the copy-protection hook declines, so the translated screen runs
ifneq ($(REPLAY_SCREEN),)
VASMFLAGS += -DCOM_REPLAY_SCREEN=1
endif
OBJECTS += obj/replay_c.o obj/replay_s.o
obj/replay_c.o: $(REPO)/tests/amiga_replay.c $(REPLAY)/replay_data.h | obj
	$(CC) $(CCFLAGS) -ffreestanding -I"$(RUNTIME)" -c -o $@ $<
obj/replay_s.o: $(REPO)/tests/amiga_replay.s | obj
	$(VASM) $(VASMFLAGS) -o $@ $<
endif

# Release image: no diagnostic arguments or tool types (amiga_platform.c), and no
# disassembly listing.
LISTING = 1
ifneq ($(RELEASE),)
CCFLAGS += -DCOM_RELEASE
LISTING =
endif

.DEFAULT_GOAL := all
.PHONY: all clean verify-runtime
# Never leave a truncated executable that looks up to date after elf2hunk fails.
.DELETE_ON_ERROR:

all: $(OUT).exe

obj out:
	mkdir -p $@

verify-runtime: obj/gcc8_c_support.o
	PYTHONPATH='$(AMIGA_PYLIB)' $(PYTHON) -m amigaxdev.dos.verify_amiga_runtime $(OBJDUMP) $<

obj/start.o: $(AMIGA_SRC)/start.c | obj
	$(CC) $(CCFLAGS) -ffreestanding -c -o $@ $<

obj/main.o: $(REPO)/src/main.cpp | obj
	$(CC) $(CPPFLAGS) -c -o $@ $<

obj/Comanche.o: $(AMIGA_SRC)/Comanche.cpp | obj
	$(CC) $(CPPFLAGS) -c -o $@ $<

obj/Input.o: $(AMIGA_SRC)/Input.cpp | obj
	$(CC) $(CPPFLAGS) -c -o $@ $<

obj/GCCRuntime.o: $(AMIGA_SRC)/GCCRuntime.cpp | obj
	$(CC) $(CPPFLAGS) -c -o $@ $<

obj/framework_amiga_hardware.o: $(FRAMEWORK)/AmigaHardware.cpp | obj
	$(CC) $(CPPFLAGS) -c -o $@ $<

obj/framework_bitmap.o: $(FRAMEWORK)/Bitmap.cpp | obj
	$(CC) $(CPPFLAGS) -c -o $@ $<

obj/framework_copper_list.o: $(FRAMEWORK)/CopperList.cpp | obj
	$(CC) $(CPPFLAGS) -c -o $@ $<

obj/framework_palette24.o: $(FRAMEWORK)/Palette24Bit.cpp | obj
	$(CC) $(CPPFLAGS) -c -o $@ $<

obj/gcc8_c_support.o: $(SUPPORT)/gcc8_c_support.c Makefile | obj
	# Runtime implementations must not be folded into calls to themselves.
	# Its _start loses main's result and the Workbench message: start.c's runs.
	$(CC) $(CCFLAGS) -fno-builtin -Dmemcpy=comanche_support_memcpy -Dmemset=comanche_support_memset \
		-D_start=comanche_unused_shared_start -c -o $@ $<

obj/gcc8_a_support.o: $(SUPPORT)/gcc8_a_support.s | obj
	$(AS) $(ASFLAGS) -o $@ $<

obj/memory.o: $(AMIGA_SRC)/memory.s | obj
	$(VASM) $(VASMFLAGS) -o $@ $<

obj/amiga_platform.o: $(AMIGA_SRC)/amiga_platform.c | obj
	$(CC) $(CCFLAGS) -ffreestanding -I"$(RUNTIME)" -I"$(AMIGA_SRC)" -c -o $@ $<

obj/amiga_run.o: $(AMIGA_SRC)/amiga_run.s | obj
	$(VASM) $(VASMFLAGS) -o $@ $<

obj/c2p1x1_8_c5_bm.o: $(AMIGA_SRC)/c2p1x1_8_c5_bm.s | obj
	$(VASM) $(VASMFLAGS) -o $@ $<

obj/rt_%.o: $(RUNTIME)/%.c | obj
	$(CC) $(CCFLAGS) -ffreestanding -I"$(RUNTIME)" -c -o $@ $<

obj/rt_entry.o: $(RUNTIME)/rt_entry.s | obj
	$(VASM) $(VASMFLAGS) -I"$(RUNTIME)" -o $@ $<

obj/program.o: $(GEN)/program.s $(wildcard $(GEN)/*.s) | obj
	$(VASM) $(VASMGEN) -I"$(GEN)" -o $@ $<

obj/version.o: $(AMIGA_SRC)/version.s | obj
	$(AS) $(ASFLAGS) -o $@ $<

$(OUT).elf: $(OBJECTS) | out verify-runtime
	$(CC) $(CCFLAGS) $(LDFLAGS) $(OBJECTS) -o $@
	@test "$$($(OBJDUMP) -t $@ | awk '$$NF == "_start" && $$4 == ".text" { print $$1 }')" = 00000000 || \
		{ echo "_start is not at the hunk start" >&2; rm -f $@; exit 1; }
	$(if $(LISTING),$(OBJDUMP) --disassemble --no-show-raw-ins -S $@ > $(OUT).s 2>/dev/null || true)

# Kickstart 3.1's LoadSeg reads at most 65535 offsets per RELOC32 block (tools/hunk_relocs.py).
$(OUT).exe: $(OUT).elf
	elf2hunk $< $@
	$(PYTHON) $(REPO)/tools/hunk_relocs.py $@

# The 68030 replay image for the 386 runtime (P5, tests/amiga_replay386.py): the root
# program (make gen386), src/runtime386 and src/platform/amiga/replay386.c; no display,
# the OS kept. A diagnostic image, never a release. tests/amiga_replay386_sabotage.py
# builds planted images with O386 and OUT386 (under obj/ and out/) and PLANT386
# (-DPLANT_...).
RT386    = $(REPO)/src/runtime386
O386    ?= obj/386
OUT386  ?= out/Comanche386
PLANT386 ?=
OBJ386   = obj/start.o obj/GCCRuntime.o obj/gcc8_c_support.o obj/gcc8_a_support.o \
	$(O386)/replay386.o $(O386)/entry386.o \
	$(patsubst $(RT386)/%.c,$(O386)/rt386_%.o,$(wildcard $(RT386)/*.c)) $(O386)/root386.o
CC386    = $(CC) $(CCFLAGS) -ffreestanding $(PLANT386) -I"$(RT386)" -I"$(RUNTIME)" -I"$(GEN)"
.PHONY: replay386
replay386: $(OUT386).exe
$(O386):
	mkdir -p $@ $(dir $(OUT386))
$(O386)/replay386.o: $(AMIGA_SRC)/replay386.c $(RT386)/rt386.h $(GEN)/state386.h | $(O386)
	$(CC386) -c -o $@ $<
$(O386)/rt386_%.o: $(RT386)/%.c $(RT386)/rt386.h $(GEN)/state386.h | $(O386)
	$(CC386) -c -o $@ $<
$(O386)/entry386.o: $(RT386)/entry386.s $(GEN)/state386.inc | $(O386)
	$(VASM) $(VASMGEN) $(PLANT386) -I"$(GEN)" -o $@ $<
$(O386)/root386.o: $(GEN)/root386.s | $(O386)
	$(VASM) $(VASMGEN) -o $@ $<
$(OUT386).elf: $(OBJ386) | out verify-runtime
	$(CC) $(CCFLAGS) -Wl,--emit-relocs,--gc-sections,-Ttext=0,-Map=$(OUT386).map $(OBJ386) -o $@
	@test "$$($(OBJDUMP) -t $@ | awk '$$NF == "_start" && $$4 == ".text" { print $$1 }')" = 00000000 || \
		{ echo "_start is not at the hunk start" >&2; rm -f $@; exit 1; }
$(OUT386).exe: $(OUT386).elf
	elf2hunk $< $@
	$(PYTHON) $(REPO)/tools/hunk_relocs.py $@

# The 68030 live image (step 12, tests/amiga_live386.py): the runtime built with RT_LIVE
# and src/platform/amiga/live386.c's CIA clock in place of the replay. A diagnostic image.
O386L    ?= obj/386live
OUT386L  ?= out/Comanche386-live
OBJ386L  = obj/start.o obj/GCCRuntime.o obj/gcc8_c_support.o obj/gcc8_a_support.o \
	$(O386L)/live386.o $(O386L)/entry386.o \
	$(patsubst $(RT386)/%.c,$(O386L)/rt386_%.o,$(wildcard $(RT386)/*.c)) $(O386L)/root386.o
CC386L   = $(CC386) -DRT_LIVE
.PHONY: live386
live386: $(OUT386L).exe
$(O386L):
	mkdir -p $@ $(dir $(OUT386L))
$(O386L)/live386.o: $(AMIGA_SRC)/live386.c $(RT386)/rt386.h $(GEN)/state386.h | $(O386L)
	$(CC386L) -c -o $@ $<
$(O386L)/rt386_%.o: $(RT386)/%.c $(RT386)/rt386.h $(GEN)/state386.h | $(O386L)
	$(CC386L) -c -o $@ $<
$(O386L)/entry386.o: $(RT386)/entry386.s $(GEN)/state386.inc | $(O386L)
	$(VASM) $(VASMGEN) $(PLANT386) -I"$(GEN)" -o $@ $<
$(O386L)/root386.o: $(GEN)/root386.s | $(O386L)
	$(VASM) $(VASMGEN) -o $@ $<
$(OUT386L).elf: $(OBJ386L) | out verify-runtime
	$(CC) $(CCFLAGS) -Wl,--emit-relocs,--gc-sections,-Ttext=0,-Map=$(OUT386L).map $(OBJ386L) -o $@
	@test "$$($(OBJDUMP) -t $@ | awk '$$NF == "_start" && $$4 == ".text" { print $$1 }')" = 00000000 || \
		{ echo "_start is not at the hunk start" >&2; rm -f $@; exit 1; }
$(OUT386L).exe: $(OUT386L).elf
	elf2hunk $< $@
	$(PYTHON) $(REPO)/tools/hunk_relocs.py $@

clean:
	$(RM) -r obj out

-include obj/*.d
