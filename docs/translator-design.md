# Translator design

Copied from X-Wing `docs/translator-design.md` at `7d52e3c`, which holds Secret Weapons of
the Luftwaffe's (SWOTL) contract at `658fc60` and X-Wing's adaptation of it.

The decision table below is Comanche's: each X-Wing decision is marked kept or changed.
The imported code (P0, port plan step 6) is X-Wing's as built,
with the overlay, music-driver, EMS, effect-capture and protection modules left out of the
runtime and the Amiga platform (`docs/upstream.md`). The sections after the table describe
that imported contract. Each becomes Comanche's in the phase that adapts its code (P3 the
front end, P4 the back end, P5 the runtime), rewritten in that commit. Until then the
X-Wing- and SWOTL-specific values in them (`LOADSEG`, `DRVSEG`, `ADLIB.IMS`, the overlay
manager, the EMS model, guest offsets) do not describe Comanche, and links in the copied
text name the siblings' docs.

## Decisions for Comanche

D1–D16 are SWOTL's numbering. "X-Wing" is the form at the pinned commit; "Comanche" says
what this port keeps or changes. Changes the owner decided are in [design](design.md).

| # | Decision | X-Wing | Comanche |
|---|---|---|---|
| D1 | Calls and returns | Guest stack byte-exact; guest call is `jsr`, return checks the popped IP or CS:IP against the return site | Kept (P4): a call is the guest push and `jsr`; ret, retf and iret pop into d7 and `rts`; the return site compares EIP, and CS after a far call, and leaves through `rt_ret_mismatch` when they differ. 32-bit near calls push a 4-byte EIP. P5: `push imm32; jmp` with a code address pushed is a call (331 sites, the renderer's unrolled entries among them); a call followed by inline data dispatches the popped EIP (73); a mismatch whose EIP an enclosing translated call expects unwinds to it (`pop r; ret`, an early exit to the caller's caller), any other stops ([below](#comanches-runtime-p5)) |
| D2 | Overlays | X-Wing's own overlay manager runs translated; dispatch rows follow its residency | Changed: none. One load image, a 16-bit stub and a 32-bit protected-mode segment ([source inventory](source-inventory.md)); a dispatch row naming an overlay stops (`machine.c`) |
| D3 | Segments | All computed: ES/SS/DS bases in a1–a3, biased, rebuilt on every segment write | Changed (P2–P4): the stub keeps real-mode segments; the 32-bit segment runs on protected-mode selectors whose bases come from the extender's GDT (MEASURED: selector 20h based at image offset 1800h). Flat code needs no per-access base where the selector's base is constant |
| D4 | Registers | Fixed program-wide mapping; SP/BP mirrored as offset ^ 7FFFh; upper words undefined | Changed (P4): EAX, ECX, EDX, EBX, ESP, EBP in d0–d5 and ESI, EDI in a4, a5, held whole; no mirror; high bytes through bit fields ([below](#comanches-back-end-p4)) |
| D5 | Byte order | Byte-reversed guest RAM, no swaps | Changed: little-endian guest RAM (owner, 2026-11-19; [feasibility](feasibility.md#the-memory-contract-open-work-4e)). P4's back end is little-endian (words and dwords swapped in registers); the imported lowering and runtime (`rd8` is `rt_guest - a`) stay byte-reversed until P5 moves the runtime |
| D6 | Flags | Demand-driven stores; CCR fused with the next reader | Kept |
| D7 | Indirect transfers | Compare chains over known targets; dispatch table; unknown stops | Kept; the seeds come from Comanche's static map (P2), the gate setters' handlers and the inline-string callees included. P4: chains over each site's traced targets, then the dispatcher (`rt_dispatch_*`, audited) and the leader table |
| D8 | Interrupts | Asynchronous IRQ0 at the CIA-B tick when IF is set, proved disjoint by `translator/irq.py`; sync points in sync builds only | Changed (owner, 2026-11-20): every build takes interrupts at the frozen poll points only, as the reference is recorded; the CIA tick posts IRQ0. The handlers are the protected-mode IDT gates and the real-mode reflector mapped in P2. Asynchronous delivery is step 16's, if priced ([below](#comanches-runtime-p5)) |
| D9 | Display | The code that writes A000h and the per-frame call found in P2; Kalms c2p into two Chip bitmaps | Changed: the frame boundary is the page flip at (root, 17411h–174A3h) (MEASURED); the game copies a finished system-memory frame to unchained VGA at (root, 0939Fh) and (root, 09435h), which c2p replaces ([feasibility](feasibility.md#where-the-time-goes-open-work-4a-4e)). Settled in P2 |
| D10 | Sound | `ADLIB.IMS` translated for music and FM effects; additive channels re-hosted; Sound Blaster PCM through a DSP/DMA/IRQ model | Changed: the game's own OPL code (388h) re-hosted to Paula with SWOTL's re-hoster (X-Wing's copy at `eecf1ba`, with the chip's tremolo and vibrato), and Sound Blaster digital sound through Wing Commander 2's DSP/DMA/IRQ 7 model as one stream on Paula (owner, 2026-11-19; [below](#comanches-runtime-p5)). No prerendered effects: the game's effects are digital |
| D11 | Strings | IR loops; REP fast paths when DF and range are provable | Kept; the IR's count and index registers follow the address size (CX or ECX, SI/DI or ESI/EDI; P3), the fast paths wait for the performance phase (step 16). Program mode (step 12): DF is 0 (MEASURED: no `std` in the program), so string ops run forward with no DF test; a `std` fails the build, a POPF or IRET image with DF set is a trap site and the runtime stops on any other (`translator/prog386.py`) |
| D12 | Translator language | Python | Kept |
| D13 | Decoder | Own, cross-checked with Capstone; the 80186 forms decoded, 186+ others raise | Changed (P3): a 386 decoder beside X-Wing's, by code size (16 or 32): 66h/67h, FS/GS, SIB and the 0Fh forms the map holds; the 386 forms the map does not hold raise ([below](#comanches-front-end-p3)) |
| D14 | 68k oracle | Unicorn 68020 | Kept |
| D15 | Memory | 68030 minimum, 68040 recommended, 8 MB Fast | Changed: 68030 minimum, AGA, 8 MB Fast RAM (owner, 2026-11-19); guest memory is 1 MB plus HMA plus the extender's XMS block (3,008 KB on the reference), sized in P5 |
| D16 | Self-modified code | Regions found in the map; run-time cell walk with an exact cell cache; everything else stops | Kept as a mechanism; Comanche's code writes come from its P2 map. P5: no cell walk. Each of the 433 self-modified instructions has exactly one written field (`code-writes.csv`: a disp32, an imm8, a far jump's offset), which the lowering reads live from the code bytes in guest RAM (`live operand`); the build fails on any other write |
| D17 | Hand-optimised routines | Native routines only through `annotations/hle.csv` with a reason and an oracle | Changed: planned (owner, 2026-11-19). The generated code is the baseline; a routine the target profile prices (F9) may be replaced by hand-written 68k, entered through `annotations/hle.csv` with its reason and validated against the original's state at the routine's boundary. The translator and runtime keep routine boundaries replaceable from P0 |

## Comanche's front end (P3)

Gate 3 ([phases](phases.md)). X-Wing's real-mode decoder, lifting and interpreter stay as
they are for the imported back end, which P4 rewrites; the 386 forms run beside them.

- `translator/decode.py`: `decode(code, ip, pos, bits)` with the code segment's size.
  It decodes X-Wing's 8086/80186 set at either size plus what the P2 map holds: the
  operand- and address-size prefixes, FS and GS, ModRM with SIB and 32-bit
  displacements, jcc rel16/32, setcc, movzx, movsx, shld (32-bit), push/pop FS/GS, outs,
  cwde/cdq, pushfd/popfd/iretd, sgdt/sidt/lgdt/lidt, clts and mov to and from CR0. Other
  386 forms (enter, pusha/popa, bound, arpl, ins, lss/lfs/lgs, bt*, bs*, shrd,
  `imul r, r/m`, other control registers, x87, LOCK) raise.
- `translator/sem.py`, `ir.py`: the 386 IR names registers at their width, reads segment
  bases through `base`, loads segment registers through `sload` and addresses memory
  linearly (`loadl`, `storel`). The stack segment's size (SS's B bit) is an argument of
  `lift`, not part of the instruction: the extender runs 16-bit code on both 16- and
  32-bit stacks (selectors 18h and 08h, [static map](static-map.md)). Where the 386, the
  reference's normal core and Unicorn differ, the IR follows the reference (the
  `sem.py` docstring lists them).
- `translator/interp.py`: `State32`, the 386 machine. Segment registers keep a cached base
  and size bit; with CR0.PE set a load reads the descriptor from the GDT in guest memory,
  leaves its accessed bit as it is (the 386 sets it, the reference never does: DOSBox-X's
  `src/cpu/cpu.cpp` has no such write), and traps on a selector the GDT does not define as a present
  segment of the right type at CPL 0. Segment limits are not checked, as in both
  emulators. Paging, task returns, virtual-8086 mode, privilege changes, LDT selectors
  and null-selector accesses are traps: loud stops the game never reaches.
- `tests/test_decode386.py`: every decoded start of the map (33,606: 649 real-mode, 469
  16-bit and 32,488 32-bit protected-mode) and the opcode space at both sizes match
  Capstone. Capstone's own deviations are named in the test.
- `tests/x86_386.py`: the differential against Unicorn's x86-16 engine (real mode) and its
  x86-32 engine (16- and 32-bit protected mode under Comanche's GDT). Its corpora are the
  map's 666 instruction forms, random encodings in each mode, boundary cases and blocks of
  2–8 map instructions. Memory outside a case's patches is an address-dependent
  background, so a load from a wrong address reads another byte. Unicorn's deviations
  from the 386 and DOSBox-X are counted, not compared (`oracle_deviation`).
- `tests/x86_386_sabotage.py`: one plant per opcode the map holds (274 by code size: that
  opcode's result perturbed in the IR) and 17 targeted plants in the decoder, the
  semantics and the machine model. Each must be caught.

## Comanche's back end (P4)

Gate 4 ([phases](phases.md)). A new back end beside X-Wing's (`lower.py`, `emit.py`,
`gen.py`, which still serve X-Wing's synthetic corpora); `make gen386` and the checks
below are Comanche's.

- `translator/lower386.py`: one 386 instruction at a time to 68020 under the
  little-endian contract (its docstring has the register and state-block contract).
  Guest linear L is at a6 + L; the ES, SS and DS bases are in a1–a3 and every segment
  base, selector and size bit is in the state block below a6. Flags are the CCR image in
  G_FL (C, V, Z, N), PF as the result byte (G_PF), AF as bit 4 of G_AF, DF, IF and TF
  bytes. Each instruction stores only the flags live after it, and a setter followed by
  jcc or setcc leaves them in the CCR. X stands for CF only after an instruction that
  wrote CF through X on every path. A runtime exit inside an instruction (a divide
  fault, a trap) has every flag live. The forms the map does not hold raise.
- `translator/support386.py`: the segment load (`__sload`, the 386 at CPL 0: real-mode
  base, or the GDT descriptor's present, type and DPL checks, no accessed-bit write; a
  null DS, ES, FS or GS stops at the load, where the CPU would stop at the access) and
  the FLAGS image (`__flags_word`, `__set_flags_word`).
- `translator/prog386.py` (`make gen386`): the root as one program, from the P2 map at
  load segment 0824h (MEASURED, the reference's), into `build/gen/root386.s`. Its
  docstring has the rules for leaders, blocks, labels, D1, the dispatcher and the poll
  points. 16-bit code runs in two versions (16- and 32-bit stack), chosen at the
  leader's entry. 32-bit code entered from outside stops on a 16-bit stack. Flags
  liveness runs over the blocks, with every flag live at an unknown successor. A poll
  point needs only its own live flags (X-Wing's rule, step 12): an interrupt taken there
  pushes stale values in the dead ones (`__poll_dead`), which its handler's `iret`
  restores dead. Sync builds record each such FLAGS image, and the int a handler starts
  with ((root, 3098h)'s `int 40h`), in `rt_flag_masks`; the snapshot comparison
  (`tests/host386.py`, `tests/amiga_replay386.py`) lets only those bits of those images
  differ (MEASURED: one byte at m04-attract-external-0 without them). No handler reads
  its frame (read with Capstone over the root image and the m04 snapshot's IDT,
  MEASURED): (root, 3530h) with its callee (root, 2D6C2h), (root, 3390h) and (root, 38A0h)
  only push, pop and `iretd`; the real-mode handlers (root, 1620h) and (root, 16B0h)
  write every status flag (`or eax, 1`) before their `pushfd`, gate 40h (root, 0DA0h)
  (`and eax`) before its real-mode `int 8`; the default entry (root, 2CA1h) is the
  game's unexpected-interrupt report, which the PIC model never reaches. The only push
  before a write is (root, 3098h)'s `int 40h`, the early IRQ0 gate's first instruction.
  Any other would show as a RAM difference, never a silent pass. A block whose last line branches to the next block's entry falls
  through. DF is 0 under the DF-0 contract (D11): `tests/m68k_prog386.py` starts every
  case with DF 0 and requires the trap where the oracle's POPF or IRET sets it. The audit (`tests/audit386.csv`, X-Wing's rule: a count above its
  expectation fails) counts spills by guest operation, full-flag materializations,
  dispatcher exits, live operands, VGA sites and trace entries. Its exact checks: a poll
  check at each frozen poll point and nowhere else, dispatcher exits only at the map's
  indirect and non-static far sites, and every executed start of the map in a block.
- `tests/m68k_386.py`: gate 3's corpora (`tests/x86_386.py`: the map's forms, random
  encodings, boundary cases, blocks), lowered in test mode and run on Unicorn's 68020
  against Unicorn's x86. The port's deviations are counted, not compared (a null
  selector load stops). `tests/m68k_386_sabotage.py`: one plant per opcode of the map
  in the lowered code and targeted plants in the lowering and the support routines.
- `tests/m68k_prog386.py`: every block of the generated program, as generated, from
  random states, against the oracle. Flags are compared where the leader reached reads
  them, by the test's own liveness. `tests/m68k_prog386_sabotage.py`: plants in the
  program's liveness, control flow, stack-size selection and fusion, and in its audit.

The root's numbers (`make gen386`, MEASURED): 4,613 blocks of 33,115 instructions, 666
poll checks, 381 dispatcher exits, 435 live operands (the self-modified fields), 331 push
calls, 73 returns past inline data, 165 VGA sites (86 accesses, 79 string operations) and
55 trace entries (executed starts nothing static reaches: handlers the game installs at
run time, targets of self-modified branches). Most spills are AF's operand byte while AF
is live.

## Comanche's runtime (P5)

Gate 5 ([phases](phases.md)). `src/runtime386/` is the runtime behind the generated
program's `rt_*` names, on the 386 contract (D5: little-endian guest RAM at a6), with
`src/platform/host/host386.c` for the host core. It implements the reference's services,
not the 386's undefined behaviour: where they differ, the reference (DOSBox-X's normal
core, `cputype 386`, its default S3 Trio) is the ground truth.

- Flags: the IR follows the reference's flag profile where the 386 leaves a flag
  undefined (`ir.REF_KEPT`, `ref_written`; `interp.status` has the values: logic AF 0;
  shifts AF 1; shl and shld OF from the operand's and result's top bits at any count; shr
  OF only at count 1; mul ZF and PF of the product; div and idiv CF, ZF and PF from the
  remainder and quotient). The lowering writes the same values. Flags neither defines (the
  BCD forms') still raise when read (`State.noref`).
- Descriptors: no accessed-bit write, as in the reference. Unicorn's write is excused only
  at the descriptor a load read (`tests/x86_386.py`; sabotage plants in both machines).
- DOS (`dos386.c`): INT 21h saves the caller's registers below SP and the PSP's SS:SP as
  DOSBox-X does, and returns through a frame at SP−6 holding the final flags; a close
  returns the SFT reference count before it (the game closes handle 2 once, MEASURED AL
  06h); names lose spaces and quotes (DOS_MakeName without LFN); INT 10h sets mode 12h
  only, with the reference's BDA and INT 43h.
- VGA (`vga386.c`): the 165 VGA sites of the map (`tmp/map/vga-sites.csv`, `tools/surface.py`)
  lower to `rt_vga_ld*`, `rt_vga_st*` and `rt_vga_string`; generated code never touches the
  window (the host run fails on any access). Unchained planes, latches, write modes 0–3,
  read modes 0–1, the DAC, and the S3's index decoding (sequencer index & 3Fh, extension
  registers locked unless seq 08h = 06h). A VGA register read is checked against the
  model.
- Interrupts and ports are replayed in host runs (`replay386.c`): each reference
  interrupt at its poll point, service count and visit; each port read with its value.
- The devices (`devices386.c`, step 12): live models of the ports the game reads
  besides the VGA's: PIT channel 2 in mode 3 with port 61h, the gameport (no joystick),
  the Sound Blaster Pro 2 DSP (reset, 40h, 14h, D0h, D1h, D3h, D4h) with DMA channel 1
  and its IRQ 7, and the OPL's timer status; the PIC mask is `ports386.c`'s (F8h at the
  entry, MEASURED). Each answer names the bits that depend on the time: PIT channel 2's
  count, port 61h's refresh bit and OUT2 with the gate on, 22Ch's busy bit (DOSBox-X's
  write and DMA busy timing; the model is never busy) and 22Eh's ready bit during the
  reset's 20 µs. In sync builds every port read is checked against its model outside
  those bits, and PIT channel 2's latched pairs as mode-3 counts of the reload; each
  reference IRQ 7 needs a block playing in the model. All of m01-boot to
  m04-attract-external pass (MEASURED, 2,333 port-read runs and 271 IRQ 7). Their clock
  is the platform's (PIT ticks; a sync build passes 0).
- Live builds (`RT_LIVE`, step 12): nothing is replayed. Every port read is the models'
  answer at the platform's clock (`plat_now`), 3DAh the platform's (`plat_vga_status_at`:
  the beam on the Amiga; on the host the CRTC's timing, `vga386.c vga_status_at`, giving
  04h, 05h and 0Dh as the reference reads them). The platform posts IRQ0 per PIT channel 0
  period at the divisor the game programs (47B4h, 65.0 Hz, MEASURED) and the alarm for a
  Sound Blaster block's end, whose DMA halt and continue move it; the next poll point
  takes them (D8) through the PIC model (`machine386.c`): IRR, ISR, the mask, fixed
  priority, non-specific and specific EOI (the IRQ0 handler sends 60h first, the IRQ 7
  handler 20h; MEASURED). IRQ0 periods that end while one is held are counted, one delivery
  each (X-Wing `2029582`). The BIOS's IRQ0 sends its EOI. With IF clear a poll point asks
  nothing (`rt_poll_c` returns before reading the clock and leaves `G_IRQ` down), and
  STI (`op_sti`), POPF and IRET (`__set_flags_word`) and `set_flags_word` raise `G_IRQ`
  when they set IF, as the PIC raises a held request then (X-Wing's re-arm; checked in
  `tests/m68k_386.py` and `tests/host386_live.py rearm_problems`, with plants). Asking
  at every poll point of a CLI stretch cost a CIA read each: the AdLib write routine's
  delay loop at (root, 2DCB2h), counted from the game's own calibration [1C9Eh] and run
  from the IRQ0 handler with IF clear, then outlasted the PIT period, the held IRQ0
  periods grew without end and starved IRQ 7, and the A1200 image froze in the attract
  flight (MEASURED on the 68030 model at `0559e06`).
- The keyboard (`keyboard386.c`, live builds): the platform posts set 1 scan codes
  (`rt_key`, from its interrupt: a make, its break, an E0-prefixed key as two bytes) into
  a ring; the controller's output buffer holds one byte, the next comes in once port 60h
  has been read, and each byte requests IRQ1 through the PIC model (`pic_due`), held while
  IRQ1 is in service. The game's handler at (root, 3390h) reads 60h once, pulses port 61h
  bit 7 and sends a non-specific EOI; port 64h reads 1Ch with the buffer's bit, and its
  Ctrl-Alt-Del reset (64h FEh) is a named stop (MEASURED in the m07–m11 traces: no other
  keyboard port). Until the game installs its vectors at (root, 30FDh), IRQ1 reaches the
  early IDT's stub at (root, 309Ch), `int 41h; iretd`, whose gate (root, 0E00h) reflects
  it to real mode's `int 09h`: the BIOS's INT 09h (`bios_int09`: DOSBox-X's sequence, its
  IRQ1_Handler from X-Wing's `src/runtime/input.c` into the BDA's flags and buffer, the
  EOI). No trace runs the stub, so `annotations/entries.csv` seeds it in the map and the
  program; it is no gate, and the sync set is unchanged. Keys posted while the game
  starts wait in the ring for the first protected-mode poll point with IF set (the
  real-mode start passes one poll point, with IF clear). Sync builds stop at a 60h read:
  milestones with keys are P6's.
- `tests/host386_live.py` (`make t-live386`): the live runtime on the host core from the
  loader, with a deterministic clock (`src/platform/host/host386.c`): 2/3 of a PIT tick at
  each poll visit and port read, the reference's rate over m01–m04 (18,301 poll visits and
  9,122 port reads per IRQ0 period of 18,356 ticks, MEASURED on the lockstep). It passes at
  the milestone's last snapshot site visit with no stop, every IRQ0 period and IRQ 7
  request taken but those held at the end, no other IRQ, and the reference's PIT channel 0
  divisor. To m04-attract-external (MEASURED): 1,309 IRQ0 and 94 IRQ 7; at m02-logo
  the VRAM and the DAC equal the reference's and 16–22 bytes of RAM differ (the BIOS tick,
  the sound driver's tables, the calibrated delay); by m04 the attract flight has diverged
  (52–67 KiB of VRAM), which the run reports and does not fail. A milestone with keys
  (m07-pilots to m09-briefing) presses them as `tools/reference.py` does: each make at
  its site visit count from the previous release, its break 7 IRQ0 periods later (the
  reference's 600,000-instruction hold at m07's 83,619 instructions per period,
  DERIVED), posted by the host platform (`host_keys`, `rt_key`); its reference is the map
  corpus's run of the milestone, whose menu screens are static. It also needs every
  scan-code byte posted taken as IRQ1 (a key not taken by its release fails there), and
  the last snapshot's two display pages (VGA bytes 0 and 7D00h, 200 lines of 82) and DAC
  equal to the reference's: the keys took the menus to the reference's screen. At
  m07-pilots 94 off-screen VGA bytes keep the attract flight's divergence and are
  reported. `make t-live386` runs m04-attract-external, m08-main-menu (enter, up, up,
  enter: the main menu of the pilot two up the list, 12 bytes as IRQ1; MEASURED) and
  m02-logo with `--boot-key enter`, a key posted at the entry: it reaches the BIOS's INT
  09h through the stub and the reflector, and the BDA's buffer must then hold its word
  alone (1C0Dh).
  `tests/host386_live_sabotage.py` (`make t-sab-live386`) catches nine plants: the IRQ 7
  handler's EOI ignored (m03-title), the divisor never given to the platform, a block's
  end never requesting IRQ 7, the DSP's blocks never reaching the platform, the retrace bit never set, `set_flags_word` not re-arming
  `G_IRQ`, a byte in port 60h never requesting IRQ1 (m07-pilots), an E0-prefixed key's
  code wrong (m08-main-menu: up as down) and the BIOS's INT 09h buffering no key. The PIC's mask, IF at a poll
  point with an interrupt due and held IRQ0 periods are not exercised on the host and
  have no plant there.
- `tests/amiga_live386.py` (`make t-amiga-live386`): the live image on the 68030 model
  (`amiga/Makefile` `live386`, `src/platform/amiga/live386.c`, a Shell program without a
  display). PIT channel 0 runs on CIA-B timer A, continuous, at the game's divisor scaled
  to the E-clock (X-Wing's `cia_load`), each period posted with `rt_irq_tick`; a block's
  end on timer B as a one-shot (Wing Commander 2's `sb_arm`), posted with
  `rt_irq_alarm`; `plat_now` from the periods counted and the CIA counter, never
  backwards; 3DAh from `vga_status_at` at that time, since the image has no beam to stand
  in. The runtime takes an IRQ0 period with one `subq.l` on the count the interrupt adds
  to. The checks are the host run's, and the CIA's posted periods equal to those the
  runtime counted. It stops at the milestone's snapshot site once the runtime has taken
  the reference's IRQ0 and IRQ 7 counts there (142 and 10 at m02-logo): the site's Nth
  visit came at a different moment of the game under the real-time clock (790 to 5,553
  periods in two runs), and the IRQ0 count alone before the first block's end (the 68030
  loads in more PIT time; MEASURED). The state's differences there are reported.
  `tests/amiga_live386_sabotage.py` (`make t-sab-amiga-live386`) catches five plants on
  m02-logo: the host's four (the ignored EOI and the missing retrace hang the game there)
  and held IRQ0 periods collapsed into one, which real time exercises (367 periods lost
  by m02-logo).
- The A1200 image (`amiga/Makefile`, `make smoke`): Comanche.cpp's takeover with
  `src/platform/amiga/platform386.c` and the runtime built live. The clock is
  `clock386.c` (the live image's, shared). The field task shows the VGA model's displayed
  page (`vga_view`: the CRTC start and stride) when its pixels, start or stride changed
  (`vga_shown_changes`, live builds only) or the DAC did, at most every second field: the
  four planes interleave to a chunky frame that `Comanche::present` converts (c2p) and
  queues. The game's flips write start 0001h or 7D01h (MEASURED). `tests/amiga_smoke386.py`
  captures each shown frame and passes on 100 live fields with no stop or exit and one
  frame equal to the reference's m02-logo frame, every pixel and colour (MEASURED: frames
  1–9 of the first run, from field 61). The Amiga's keys go from `Input.cpp` (raw key to
  set 1 scan code at the vertical blank, PC typematic repeat) to `rt_key`
  (`amiga386_scan`). The smoke presses Enter at field 100 through that path (the Shell
  argument `KEYAT`, not in a release image; the debugger's writes do not reach the model)
  and needs both events in the controller and both bytes taken as IRQ1 (MEASURED: the
  game leaves the logo for a still). It also needs the sound below to play. `tests/amiga_smoke386_sabotage.py` plants the
  stride ignored, the DAC cut to 5 bits, the guest returning at once, the keys never
  reaching the controller, and three sound faults (below).
- The sound on Paula (D10; the A1200 image, `src/platform/amiga/Audio.cpp`, after
  X-Wing's at `eecf1ba`). The game writes its AdLib music to the OPL at 388h/389h from
  (root, 2DCA7h): melodic channels 0–7, no rhythm mode, waveforms 0 and 1, BDh always
  C0h, deep tremolo and vibrato (MEASURED over the four sound references,
  `make sound-reference`: `tools/reference.py --opl` of m02-logo, m04-attract-external,
  m06-attract-second and m11-flight). Its Sound Blaster sound is one stream: every DSP
  block is 2,048 bytes at time constant A6h (about 11,111 Hz) from two buffers in turn
  (linear 0BBBAh and 0C3BAh, DMA mode 49h), each started by the IRQ 7 handler at
  (root, 38A0h) as the one before ends (MEASURED in the map corpus's port logs; D0h only
  to stop, no D4h).
  - The runtime keeps the OPL's register file and each channel's key-on edges
    (`devices386.c` `rt_opl`, `rt_opl_keyon`) and the DSP's speaker (`rt_sb_speaker`). In
    live builds each DSP 14h hands its block to the platform (`plat_sb_block`: the DMA
    address, the length, the time constant's rate), and D0h or a reset on a playing block
    halts it (`plat_sb_halt`); a block whose length is not DMA channel 1's count stops.
    The host's live run counts the blocks: each ends (IRQ 7), is halted or still plays,
    all 2,048 bytes at 11,111 Hz (`tests/host386_live.py`; at m02-logo 12 blocks, 10
    ends, 1 halt; MEASURED); its plant drops them.
  - The music: the FM re-hoster (`src/platform/amiga/fm_paula.c`, Secret Weapons of the
    Luftwaffe's through X-Wing's copy, which re-hosts additive channels) turns the
    register file into commands for voices 0–2 once a field in the field task; the
    vertical blank stages them. Changed for Comanche: the chip's LFOs at the field's
    middle, the tremolo (210 steps every 64 chip samples, depth BDh bit 7) on the level of
    an operator with AM, and the vibrato (8 steps every 1,024, depth bit 6) on the
    carrier's pitch, from the chip samples since `fm_init`. `make t-fm` runs it on the
    sound references against Nuked OPL (`tools/fm_check.cpp`, X-Wing's with two changes:
    deep tremolo no longer excludes a channel from the pitch measure, deep vibrato still
    does, as the window spans several of its steps; a channel with no autocorrelation
    peak of 0.9 at any lag is aperiodic there and not measured). MEASURED (level; pitch;
    aperiodic): m02 95.4%, 29 of 29; m04 97.8%, 164 of 164, 12; m06 98.8%, 771 of 771, 15;
    m11 98.1%, 132 of 132, 2. The donor's re-hoster fails m02's level (94.7%).
    `make t-sab-fm` plants a pitch and a level fault.
  - The digital stream (`src/platform/amiga/sb_stream.c`, after X-Wing's speech player
    `sb_play.c`) owns voice 3 for the whole takeover. A DSP block is converted to signed
    into one of four Chip slots and queued (a block over a slot or under three fields
    stops; with every slot held it is dropped and counted). At the top of each vertical
    blank the stream writes the voice's registers: a block that starts from silence waits
    three fields (with two, one block of three came too late in a 68030 run) and is written over the 4-byte silent loop, so it starts within four
    samples; once it plays, the registers take the next block or the silence, which
    Paula takes at its end, with no restart. The end is counted from the samples a field
    at the period, with a quarter field's margin. The period alternates between the two
    about the rate (319 and 320 PAL, 0.3%) to hold the lead: below it when the next block
    arrives with more than the lead and a field to spare, above it once it arrives with
    less. An I/O window flushes the stream (its voice silent, the next start after Paula
    has played out what it held). `make t-sb-stream` runs it on the host against a model
    of Paula's latch, with blocks arriving as the game sends them: 400 blocks chained with
    one start and no gap, 8 kHz, a pause, the end, the speaker off, a halt, an I/O window
    mid-block and the slots (PAL and NTSC); `make t-sab-sb-stream` catches nine plants.
  - On the 68030 model `make smoke` needs OPL key-ons, at least 100 re-hoster fields and
    FM restarts, and at least two blocks queued and one started, none dropped; the
    chained blocks and underruns are reported, as the logo's I/O windows flush the stream
    and the model's speed sets when blocks come (MEASURED, 250 fields: 27 key-ons, 241
    fields, 22 restarts; 4 blocks, 2 started, 2 chained, no underrun). A counter the
    linker dropped (a planted image's dead code) reads as 0. Its plants: the key-ons
    never counted, the field task never running the re-hoster, the blocks never
    queued. The sound is not compared
    with the reference's output on the Amiga.
- Returns: `rt_enter` pushes `rt_lost_return` under the guest; `rt_ret_mismatch` unwinds
  only over host frames that are translated call sites (their `cmp.l #ret,d7`, within
  `__code`–`__code_end`) to the one expecting the popped EIP; a CS mismatch, a poll
  return mismatch or any other frame stops (`rt_ret_stop`).
- IRQ0 (D8): the game's handler at (root, 3530h) is installed by service 30 of m01–m04;
  before it, IRQ0 reflects to the BIOS tick through (root, 3098h). `tests/irq_footprint386.py`
  measures its footprint over a milestone's lockstep (the handler interpreted from each
  entry state; the main code's accesses to the bytes it touched), into `tmp/irq/`. Over
  m04-attract-external (MEASURED, 1,479 runs): outside the interrupted stack it writes the
  shared variables at 19E48h, 19E6Ch, 19E7Ch and 19E82h–19E85h and the sound driver's
  tables (linear 361B0h–36E3Eh), and reads song data; 69 main-code instructions meet it
  (the sound driver's API, the song loads, the page flip's tick read and reset, a few
  read-modify-writes of the shared bytes). Delivery at the poll points keeps every one of
  them on the reference's side of each tick.
- `tests/host386.py`: the lockstep from m01-boot's entry snapshot against the host
  references (`make host-ref`): every service event's registers, and at each snapshot
  the registers, 4 MiB of RAM, the VGA planes and the DAC. `make t-host386` runs m01-boot
  to m04-attract-external; `tests/host386_sabotage.py` (`make t-sab-host386`) builds six
  planted runtimes, the loader's four and the device models' five, and plants the
  loader's read watch once, and needs each caught on its milestone.
- The DOS loader (`load386.c`, step 12): DOSBox-X's EXEC of COMANCHE.EXE from its shell
  (the environment with the reference's `BLASTER=`, DOSBox-X's MCB chain from 0450h to the
  program, the PSP, the module at 0824h), then the LZEXE 0.91 stub's work natively
  (`annotations/hle.csv`, owner 2026-11-25): its copy of itself, the packed data moved up,
  the unpack, the relocations, its registers (BP the bit buffer, DX the relocation walk's
  segment), its three stack words and the bytes left above the image. The stub's code is
  checked by its hash; another packer stops. `tests/host386.py --boot` checks the state at
  the loader's end against m01-boot-0: the registers, the state block and all 4 MiB but
  DOSBox-X's own areas (its DOS kernel and shell, the VGA window, the ROMs, the HMA),
  which the loader leaves zero. A read watch then fails on any read of those areas'
  bytes the run has not written: none through m01-boot to m04-attract-external
  (MEASURED; `make t-load386`). The memory services start DOSBox-X's chain at its first
  MCB, 0450h (MEASURED). Four loader plants and a planted mask (the BIOS data area) are
  caught (`tests/host386_sabotage.py`). The 68030 replay starts from the loader too.
- `tests/amiga_replay386.py`: the same replay on the 68030 model (FS-UAE, AmigaXDev's
  `a1200-030` preset: 50 MHz 68030, both caches, cycle-exact, 2 MB Chip and 8 MB Fast,
  with a Zorro III board for the replay blob alone, as X-Wing's replay; `amiga/Makefile`
  `replay386`, the platform `src/platform/amiga/replay386.c`, a Shell program that keeps
  the OS). The image starts from the DOS loader, with the replay blob written by the
  harness; a gdb fixture stops at
  the milestone's last snapshot and dumps RAM, the state block, the planes and the DAC,
  with the live registers and the service count and hash (`rt_service_hash`, FNV-1a over
  every service event's registers). They are compared with `tests/host386.py`'s snapshot
  check and the reference's service log; DOSBox-X's own areas only where the run wrote
  them. A runtime stop, no dump or no result within the
  limit fails. `make t-amiga386` runs m04-attract-external, gate 5's named point (MEASURED
  578 s of harness time on the preset, from the loader; m02-logo 57 s). `tests/amiga_replay386_sabotage.py`
  (`make t-sab-amiga386`) builds five planted images, one per compared channel (the
  service log, RAM, VRAM, the DAC) and the interrupt replay, and needs each caught on
  m02-logo.

## X-Wing's adaptation at 7d52e3c

What X-Wing changed in SWOTL's translator, as its doc records it. These are the
X-Wing-specific parts of the imported code that Comanche's phases replace.

P3 copied `translator/` whole and adapted the front end: `image.py`, `decode.py`,
`sem.py` and `cfg.py` (rows below). P4 adapted the back end to X-Wing:
- `lower.py`: the 80186 forms; relocated words add their module's load segment
  (`LOADSEG` 0822h for the root and overlays, `DRVSEG` 522Ah for `ADLIB.IMS`, its
  INT 21h AX=4B03h segment in every reference run); no manager return skip.
- `emit.py`: module tags; CS expressions per module; dispatch rows tagged with the
  overlay segment's descriptor index + 1 (root and driver 0); D9 store marking in
  `FRONTEND` and `FLIGHT` (`VRAM_MODULES`); the INT 00h handler from `entries.csv`; a
  CS store reaches only cell caches of its own overlay file; an undecoded return site
  that ends in a stop has no live flag.
- `smc.py`: X-Wing's region lies above 64 KiB, so the segment check is a window, a low
  segment and a limit (`smc_seg_lo`, `smc_seg_limit`).
- `reglive.py`, `flags.py`: three-operand `imul` writes no DX; a shift count masked to 0
  sets no flag.
- `gen.py`, `check.py`: `xwing-gen 1` headers over `tools/xwing_model.py`.

P5 adapted the rest to the first vertical slice:
- `irq.py`: the footprint proof over `ADLIB.IMS`'s INT 08h handlers (`make gen` runs it,
  `build/gen/irq-footprint.csv`). G is the driver's DS (DRVSEG:0911, paragraph 04D0h);
  the game's DGROUP is root paragraph 3A07. Song data (S) is huge: a segment, or a
  word loaded from memory, plus a carry stays its type, typed by `SEGMENT_WORDS`
  (class, displacement) or, where the displacement is shared, `SEGMENT_LOADS` (site).
  A null far pointer's segment joins as `NULL`. Proved switch tables are followed,
  equality and unsigned branches after `cmp r16,imm` narrow the register, flags of
  interrupted state are tainted rather than fatal until read, and a byte write keeps
  the other byte of a word slot. An unwritten word of the handler's own stack area is
  interrupted state; `DEAD_READS` names one whose value is unused. No such word and no
  stack address may be stored outside the stack. A register half keeps a known low byte
  under an unknown high byte (`mov al,[bp+7]; cbw` after a segment in AX), so a
  request's code stays constant through the driver entry. `CONST_TABLES` are driver
  tables the image initialises and no code writes (the API and voice function tables
  and the voice switch): a load at a known index gives the image's word and a call
  through it keeps that one target of its `irq-hooks.csv` row; `tests/irq_monitor.py`
  fails any write into them. The relocated paragraph 04D0h of the driver's DS is G.
  A byte variable at a constant address shifted by an immediate lowers to a load and a
  `cas.b` that retries if the byte changed, so the CIA tick cannot split the x86
  read-modify-write (the driver's random generator at G:0300); the check accepts that
  form as one commit.
  `annotations/irq-hooks.csv` lists the indirect calls the handler reaches; each
  follows its traced targets and its generated call stops on any other.
  `annotations/irq-stops.csv` lists calls on a deferred interrupt-level path: the
  generated call stops and the proof ends the path (none: the driver's flight callback
  FLIGHT.OVL +19424 and its re-entries into the driver are hooks, `docs/design.md`). An `annotations/irq-sync.csv` row also covers an access the proof
  cannot type, such as a string instruction's implicit operand or an unreached site.
  The rows cover two root clears that run before the driver is loaded and the driver's
  pointer-argument routines that its requests call on the handler's data. The monitor
  lists each uncovered site with its class and span.
- `lower.py`: a `les`/`lds` from a constant address is one `move.l`, because the
  handler writes some far pointers (`check_atomic`). A video-memory store marks its
  segment's signed distance from A000h (the lower half is drawn through ES above A000h).
  `ret` at an `annotations/ret-jumps.csv` site, a pushed continuation, checks the
  popped IP and jumps to it.
- `emit.py`: one section per module (`.text.<module>`) so vasm's branch optimisation
  converges; dispatch rows sorted by absolute CS.
- `cfg.py`: a ret-jump RET seeds its target; any other non-plain RET raises.
- `tests/m68k_blocks.py`, `m68k_diff.py`: `rt_vram_mark` returns (the host lockstep
  checks the marks); a ret-jump RET that pops another IP must stop at `rt_ret_mismatch`.
  The cell-cache cases address a region through each store site's own CS (its
  `code_regions` delta), plant RETs only at cell starts inside the region (X-Wing's runs
  of mov cells continue past its last cell start) and hold the control segments above the
  segment window. Every target of each proved switch table (`indirect.csv`) runs to its
  own label. `tests/m68k_sabotage.py` names four plants inert while the program has no
  outlined ranges or guarded copies (P8 fills those annotations); each run checks that
  they leave the program unchanged, and one that changes it must be caught.

`flags`, `support`, `compute`, `region`, `reuse` and
`compact` are otherwise SWOTL's. The speed annotations (`align`, `outline`,
`seg-repeat`, `bp-regions`) are empty until P8 measures them.

## SWOTL contract as built

The translator, runtime and test contract as built. Decisions D1–D16 are
settled where this file states them (D1 memory and calls, D2 overlays, D4
registers, D6 flags, D7 indirect transfers, D8 interrupts, D9 display, D11
strings, D15 memory, D16 self-modified code, D10 sound at the end); speed-plan
§8's decisions are cited as "speed-plan Dn". Speed forms are indexed in
speed-plan.md (SWOTL `docs/speed-plan.md`) §7. Overview and guardrails:
architecture.md (SWOTL `docs/architecture.md`).

### Fixed

#### Components

| Module | Role |
|---|---|
| `translator/image.py` | root, overlay and driver images (`tools/xwing_model.py`), annotations, run-time bytes of self-modified regions |
| `translator/decode.py` | own table-driven decoder: 8086 plus the 80186 forms X-Wing uses (`push imm`, three-operand `imul`, shifts by an immediate, `enter`, `leave`); the other 186+ and FPU opcodes raise |
| `translator/cfg.py` | recursive descent from `annotations/` seeds over the root, overlay segment and driver ranges; CS along flow; thunks resolved by descriptor index, other far targets by the parent chain (a far immediate whose segment word is not relocated is an absolute address and lowers to its named stop); self-modified regions recorded, not decoded |
| `translator/ir.py`, `sem.py` | IR ops; lifting of every decoded instruction |
| `translator/interp.py` | host IR interpreter (the semantics under test) |
| `translator/gen.py` | `make gen`: `build/gen/<module>.ir` and `.s` with hash header; audit against `tests/audit.csv`; coverage report (G6); sizes the R8 alignment pads by assembling the program (vasm) |
| `translator/check.py` | G1 header/digest/regeneration check, G2 lint |
| `translator/lower.py` | one decoded instruction -> 68020 text under the register contract (templates per op family, the 80186 forms included; the IR stays the semantic reference) |
| `translator/flags.py` | flag demand: per-instruction store set and CCR fusion with the next reader, or one past plain instructions |
| `translator/region.py` | BP-stable components, their direct-access range and guards (speed-plan R6) |
| `translator/reuse.py`, `compact.py`, `reglive.py` | run-local rewrites: repeated index/base formations (R13), folded displacements (R14f), native BP (R25), push/pop runs (R31); word-mask compaction within an instruction (R4); DX liveness within a block (word MUL/DIV store DX only where live) |
| `translator/smc.py` | self-modified region as a run-time cell walk with cell cache (D16, below); the segment check is a window |
| `translator/compute.py` | admission and emission of `kind=compute` HLE rows (native-compute.md (SWOTL `docs/native-compute.md`)) |
| `translator/emit.py` | program mode: global flag liveness, per-function return sets, leaders, labels, transfers, `build/gen/<module>.s`, `program.s` (assembly root, dispatch table) |
| `translator/support.py` | state-block equates, flag/BCD helpers (`build/gen/support.s`) |
| `src/runtime/` | runtime (C + `rt_entry.s`): machine model of the reference (PSP, environment, MCBs, IVT values), EXEC of `SWOTL.EXE`, INT 21h/10h/16h/33h/67h services, `rt_*` entries, dispatch lookup with PLINK residency; platform interface `platform.h` |
| `src/platform/host/`, `src/platform/amiga/` | `platform.h` for Unicorn (harness-served stubs) and AmigaOS (dos.library, private native stack) |
| `tests/` | `host_run.py` (generated program + runtime on Unicorn 68020 to a milestone vs the reference; `--amiga` capture; `--sabotage`), `test_decode.py` (Capstone), `x86_diff.py` + `x86_sabotage.py` (Unicorn x86-16), `m68k_diff.py` (instructions/short blocks, test mode) + `m68k_blocks.py` (generated program, traced blocks; `cross_flags_cases.py`, `m68k_assembly.py`) + `m68k_sabotage.py` (Unicorn 68020), `test_guards.py` (G1/G2 plants), `audit.csv` (audit expectations), `uc.py` (ctypes binding) |

Language: Python 3.11 (sibling tooling, Capstone binding present). Offline,
so translator speed is irrelevant.

#### IR

Specification in `translator/ir.py`. Per instruction: an op list over
width-typed temporaries with local labels (REP loops, CL-count guards,
divide checks), explicit stack traffic, and one exit (`jump`, `call`,
`ret`, far forms, `int`, `fault`) or fall-through. Flags: `flags kind w a b
r` defines the status flags of `kind` and marks the undefined ones
(`FLAG_KINDS`; count-dependent for shifts/rotates); reading an undefined
flag is an error, never a value. Guest registers 16-bit with explicit
8-bit halves; segment registers separate; FLAGS bits 12–15 as `flagsx`.
Listings in `build/gen` carry `(module, offset, CS:IP)` per instruction.

#### Generated code contract

Registers (D4, fixed program-wide; spill audit 0):

| 68k | Guest | Rule |
|---|---|---|
| d0 d1 d2 d3 d4 d5 | AX CX DX BX SP BP | low word; upper word undefined (speed-plan R4); SP and BP mirrored: offset ^ 7FFFh |
| a4 a5 | SI DI | same (not mirrored); `movea.w` loads, dead-flag add/sub/inc/dec in place |
| a1 a2 a3 | ES SS DS base | a6 − seg*16 − 7FFFh, recomputed on every segment write |
| a6 | guest RAM | TOP = linear 0, byte-exact and reversed (linear L at TOP − L); state block above |
| d6 d7 a0 | scratch | a0 also CS base (`lea (-cs*16-7FFFh,a6)`); CS is static per instruction |
| a7 | native stack | `jsr`/`rts` only |

State block (`G_*` equates at a6+1..a6+16): `G_FL` low byte = CCR image of
CF (C), OF (V), ZF (Z), SF (N), X not guest state; PF = even parity of
`G_PF`; AF = bit 4 of `G_AF`; `G_DF`/`G_IF`/`G_TF` bytes; `G_FX` = FLAGS
bits 12–15; `G_ES`/`G_SS`/`G_DS` segment values. Run-time CS =
`LOADSEG+link`, `LOADSEG` = 0822h (the reference load segment, so guest RAM
diffs directly); relocated words in instructions are emitted as
`LOADSEG+value`.

- Upper words (speed-plan R4): a lowering that reads a guest register's 32
  bits zero-extends it first (`read_zx`: segment loads, the cell walk's entry
  IP from an indirect call); the REP fast path converts SI/DI from their low
  words; the runtime masks what it takes.
- Segment loads in `annotations/seg-repeat.csv` (R30) compare the new value
  with `G_xS` first; only a change stores it, checks the cell caches and
  rebuilds the base, out of line (`lower.putseg_repeat`).
- Memory (D1, speed-plan R1): a little-endian word at linear L is the native
  word at TOP − L − 1 (68020 allows odd addresses), no byte swaps. The byte
  at offset o is `(7FFFh−o,aS)`, the word `(7FFEh−o,aS)`; a computed offset
  is mirrored into d7 (`move.w #7FFFh−disp` / `sub.w Rn`, or from a mirrored
  register `move.w Rn` / `sub.w #disp`) and indexes as `(0,aS,d7.w)` /
  `(−1,aS,d7.w)`, keeping the 16-bit wrap; SP/BP alone index directly. A word
  at offset FFFFh is two consecutive linear bytes. Push is `addq.w #2,d4` +
  `move.w v,(−1,a2,d4.w)`. A run of four or more pushes (pops) with no leader
  between steps SP once in its first instruction, `bvs` (only that step can
  overflow d4.w: the run wraps SS:0) to the exact lines out of line; the rest
  address from the final SP (`reuse.stack_runs`, R31; R29 for CALLF's long
  push). SP/BP as values convert with `eori.w #$7fff`
  (dead-flag add/sub/inc/dec, NOT and `or/and/test r,r` stay in place).
  Byte and word memory operands fold into the 68k op (source, read-modify-
  write destination, INC/DEC/NEG/NOT, CMP with an immediate) where AF and
  PF are dead.
- BP regions (speed-plan D2 and R6, `region.py`): a BP-stable component (the
  code after a BP write up to the next, calls continuing at their return
  site) chosen in `annotations/bp-regions.csv` (`tools/bp_regions.py`, from
  a meter run) gets a guarded copy (`<label>_bp`) in which `[bp+d]` and far
  pointers at `[bp+d]` are `(−d,aS,d5.w)` / `(−d−1,aS,d5.w)`: d5.w
  sign-extends to 32767 − BP, so this is exact while 0 ≤ BP + d ≤ FFFFh.
  One range check on d5.w covers every displacement of the component: at
  its entry after the BP write (`<S>_bpg`) and after each call or software
  interrupt in it (`<S>_bpr`); a failure continues in the exact code, as do
  exits, BP writes, poll stubs and divide-error retries. Entries, those
  return points and where a copy run falls into the exact code are leaders (a
  guard clobbers the CCR; the run passes start afresh there). Tools that hook an
  instruction's label (host run) hook its copy too.
- Flags (D6): a setter stores the defined flags live after it (`flags.py`,
  global liveness in `emit.py`). The next instruction reads the CCR directly
  when it is not a leader, reads only flags the setter's 68k op holds with
  x86 meaning (`CCR_OK`), and the setter's tail leaves the CCR intact; else
  readers load `G_FL`. Plain instructions (no flags, no transfer) may stand
  between the two (speed-plan R3b). Their 68k lines keep the CCR, or the
  last one that changes it moves the setter's result register at its width
  (unchanged since), which leaves N and Z equal to SF and ZF. PF/AF are
  stored as result / `a^b^r` bytes only when live. adc/sbb/rcl/rcr take CF
  from X when the instruction before (not across a leader: add, sub, adc,
  sbb, neg, shifts) leaves X = CF, else from `G_FL`; an adc/sbb operand
  setup that changes X keeps it in d6 (`subx.b d6,d6` first, `add.b d6,d6`
  before the setup's load into d6, R28). Z is preset for `addx`/`subx`.
- Strings (D11): per-element loops, one body per DF; the backward body is
  out of line and rejoins the forward body's continuation (R21). REP with DF = 0,
  CX ≠ 0 and SI/DI + size × CX < 10000h takes a fast path with host pointers
  descending: `move -(a4),-(a5)`, `move d,-(a5)`, `move -(a4),d6` + `cmp
  -(a5),d6` or `cmp -(a5),d` with `db<cc>`, the last pair's flags
  recomputed. REP STOSW and REPE CMPSW move or compare two words per
  `move.l`/`cmp.l` (speed-plan R12: an odd element alone, a mismatching
  long's guest-first word first), eight longs per pass (R24: STOSW stores
  a first word to long-align; R26). Checked by the boundary corpus (guard and
  stop edges, overlap) and sabotage plants.
- Calls (D1): the guest stack stays byte-exact; a guest call is `jsr` and
  returns with `rts`. Near returns carry IP in d7.w; RETF and IRET carry
  CS:IP in d7.l (R33). RETF pops one long after a word SP step guarded by
  overflow; a wrap pops the two words out of line, wrapping SP between
  them. IRET pops flags and words separately, then packs the pair.
  Return sites compare the near word or far long and branch to a module-local
  `<tag>_rm<n>` trampoline after a run that cannot fall through. Far failure
  normalizes CS into d6 before the fail-loud diagnostic. A PLINK
  manager call's return site is 2 bytes later (the manager advances the IP).
- Indirect transfers (D7): compare chain over the known targets
  (`annotations/indirect.csv`); a proved switch table falls back to
  `rt_stop_unknown`, other sites to `rt_dispatch_near`/`rt_dispatch_far`
  (target in d7, CS in d6). The first walk call falls through to its return
  check; its remaining targets and fallback are out of line, with both walk
  range checks retained (R22). Table rows (`program.s`): the cfg seeds (MZ
  entry, PLINK thunks, `runtime.csv`, `indirect.csv` targets) as (CS, IP,
  overlay id, far, label); overlays sharing an area share CS:IP, so the row whose
  overlay is resident (PLINK record bit 15) wins; anything else stops. A far
  target CS:IP that two overlays share stays out of the compare chain and goes to
  `rt_dispatch_far` (`FRONTEND.OVL+0A6D2`, 3273:1738 and one more); on a site with a
  complete target set it is a generation error.
  `far` = 0 for a row seeded only as a target of indirect near `jmp`/`call`
  sites: `rt_dispatch_far` (and interrupt delivery, the guest entry) stops
  there (R14e).
- Layout: runs in offset order, stubs (poll, cold paths) after a run that
  cannot fall through. A forward jcc listed in `annotations/outline.csv`
  (R27) branches, inverted, to its fall-through range, which goes first among
  the stubs after the next closing transfer and ends with `bra` to the target
  unless it ends in a transfer; every instruction keeps its lowering.
  `build/gen/outline-sites.csv` lists every eligible site and where its range
  would go.
- Runtime entries (`jsr`, contract in registers): `rt_int` (d7 next IP, d6
  CS << 16 | vector; the runtime writes the CPU's IRET frame below SS:SP;
  services read no guest flags and leave undefined-by-them flags in the
  state block; a vector pointing into the program's memory runs the guest
  handler on that frame), `rt_fault` (same d6/d7; returns to re-execute),
  `rt_in8/16`, `rt_out8/16` (d7 port, d6 value), `rt_halt`,
  `rt_stop_unknown` (prints and halts; never resumes).
- EMS model (Wing Commander 2's lazy frame pages, `ems.c`): a map copies no page
  in; a frame page holds its mapped page's bytes only while it is live. Before
  every instruction that accesses memory through ES, `cmp.w #$d001,G_ES(a6)` and,
  at or above, `rt_ems_es` out of line (d7 the lowest offset, d6 the bytes from
  it; a string passes the range of its operands in ES, ES:DI and an ES-overridden
  [SI], its size times CX plus their distance, or 0 with DF set: the whole
  window). A range within one frame page, or across frame pages that map
  consecutive store pages, whose pages have no live copy runs on the store (a1
  displaced onto it; store slots are reversed as guest memory is, so consecutive
  pages share one displacement); anything else copies its pages in and runs on
  the frame with the plain base. So a1 is the plain ES base only below D001h, and
  every access at or above runs right after its guard. DS and SS accesses are
  not guarded, so a DS or SS load of D001h or above calls `rt_ems_seg` and the
  pages their window meets are copied in, as at service returns. Listed code
  (`annotations/ems-ds.csv` guard, owner decision in [design](design.md)) guards
  its DS accesses the same way (`rt_ems_ds`, a3), its DS loads copy nothing, and
  a far exit with DS still at D001h or above copies the pages in
  (`rt_ems_ds_leave`, counted): before a RETF, IRET, INT, INTO, far call or far
  jump not aimed at listed code, and after a range's last instruction when it
  falls through; a RETF listed as keep has none, as its far function writes no
  DS and only listed code calls it (`emit.py check_ems_keep` refuses the row
  otherwise, or when the function is a dispatch row; controls in
  `tests/ems_keep_check.py`). `translator/emit.py` refuses a near call into a range from
  outside, a direct transfer leaving one and an indirect transfer inside one, so
  a near RET stays inside; jumps into a range are allowed, as unlisted code
  has DS below the frame or its pages copied in, which the guards also handle. A POP DS listed as a
  restore (the music driver's INT 08h handler) reloads the interrupted DS without
  a check: its pages are live or guarded, as the handler maps no EMS page
  (`rt_int67` stops at interrupt level). The runtime's accessors report frame
  bytes (`rt_frame`). A live page is written back when its frame page is
  remapped. Live copies of a page mapped at two frame pages equal the store when
  the second is made and are merged at the next map call; a byte written
  differently through two is a stop. Checked by the 68020 differential's `ems`
  and `emsds` cases at the D001h edges and their sabotage plants (the guards, the
  exit check, a string's count), by `tests/host_run.py`'s routing check on the
  run's own image (`ems_guard_problems`: a range within a page, across
  consecutive and across other store pages), and by the host lockstep; host
  captures and Amiga dumps show non-live pages from the store.
- Returns: a `ret` continues at the return sites of the calls whose targets
  reach it without entering a call (the divide-error edge is not flow);
  calls through the dispatcher return from any `ret` a table row reaches
  (far calls: a far row, R14e).
- Generated files: `build/gen/<module>.s`, `support.s` and `program.s`
  (equates, runtime xrefs, includes, dispatch table, `load_segment`,
  `overlay_table`), header = SHA-256 of translator sources, annotations and
  input image (`make gen-fresh`; `make gen-check` also regenerates and requires
  byte-identical output). One assembly unit (`vasm -Felf`), linked with the
  runtime: `make host` (`build/host/xwing.elf`), `make amiga`; both check only
  `gen-fresh`. After `elf2hunk`, `tools/hunk_relocs.py` splits any RELOC32 block
  of more than 65535 offsets: Kickstart 3.1's LoadSeg counts them in 16 bits and
  refuses the file as not executable (the code hunk relocates itself at 65839).
- Overlays (D2 = a): every translated module resident in native code; the
  guest's own PLINK manager runs translated and loads the overlay bytes into
  guest RAM (data, CS-relative reads, RAM equal to the reference).
- Memory (D15 = b): Fast RAM required (1.36 MB code at R34 + 1.06 MiB guest RAM);
  the A1200 model runs with 8 MiB Fast; development runs set `--cpu=68030`
  (`AMIGA_CPU`, ~3× the 68020: logo at 80 vs 252 frames); timing runs
  leave it unset (68020).

#### Annotations (`annotations/`, CSV)

`entries.csv`, `indirect.csv` (site -> targets; written by `make map`),
`tables.csv` (cs: word tables sized by evidence other than an MS C bounds
check, read by the sweep), `data-tables.csv` (near call sites whose target comes from a
word table in a data segment, through a memory operand or a register loaded from it: the
table's module offset, entries and evidence; the sweep reads the words from the file into
the site's proved targets), `code-pointers.csv`
(far functions found statically by `make map`: far pointer constants `mov r,offset;
mov r,seg`, stored as two words `mov [m],offset; mov [m+2],seg` (a FRONTEND method slot) or
pushed as `push seg; push offset`, with the segment relocated and the target a function
start: a prologue, or the byte after a decoded RETF and up to three NOPs (a FRONTEND
object's empty method is a lone RETF, `FRONTEND.OVL+68236`); and prologues right after a decoded RETF and up to three NOPs, whose CS is the highest
known code segment at or below them (the module's own, not the previous one's); cfg seeds
them, so they are far dispatch rows), `runtime.csv` (MS C runtime entries: name,
class, evidence), `self-modifying.csv` (D16 regions and cell forms),
`flags.csv` (PUSHF/POPF pairs that only save and restore FLAGS),
`noreturn.csv` (X-Wing: calls with no fall-through, read by cfg and the sweep; the
return of one stops), `hle.csv` (guest range, service, reason, oracle; below), `align.csv`
(R8 pads; `tools/align_targets.py`), `bp-regions.csv` (BP writes whose
component gets a guarded copy; a profile choice, `tools/bp_regions.py`),
`outline.csv` (forward jcc whose fall-through range goes out of line, R27;
a profile choice, `tools/outline_sites.py` from `build/gen/outline-sites.csv`),
`seg-repeat.csv` (segment loads that compare first, R30; a profile choice,
`tools/seg_repeat.py`), `irq-bounds.csv` (value bounds of variables that index
the IRQ0 handler's accesses, and class extents, I2), `irq-ds.csv` (entries that return the
caller's DS where the I2 analysis cannot see it; host runs check, I3) and `irq-sync.csv`
(monitored accesses the I3 monitor found meeting the footprint, or writing song bytes the
handler reads: sync for the declared span).

#### Tests

- Instruction differential (`make test-m68k`): the x86 corpora (forms,
  space, boundary, blocks) lowered in test mode (every exit through a stub,
  all flags live at the end), Unicorn x86-16 vs Unicorn 68020 on the same
  guest-memory layout; registers, segments, CS:IP, defined flags, FLAGS
  12–14, memory, OUT sequence, interrupt/fault. A case with a direct
  `[bp+d]` form also runs behind a region guard (copy, exact fallback).
- Block differential (`make test-blocks`): the generated program as emitted,
  run from executed leaders to the first transfer with random states. Every
  branch to an instruction's label targets a leader (copy exits, divide-error
  retries: `lower.exit_fault` re-executes the instruction), except exact code
  branching to its own fall-through (R27). Guest CFG
  exits remain stopping boundaries when a zero-code jump aliases its target;
  direct zero-code entries stop without executing the target. Each outlined
  jcc (R27) runs from the leader that falls into it, and its fall-through
  range as paths from there (registers and the words a path loads at edge
  values or its immediates; cases taking a jump on the way are skipped). Flags
  compared where live at the successor reached (at a cell walk: live at the
  transfer; the walk reads no flags); calls also run the return protocol
  (right IP/CS reaches the return site, wrong IP or CS reaches the mismatch
  handler; near IP’s upper word random, far CS:IP packed). Register calls and jumps that
  can enter a self-modified region also run with the target in each region.
  Every executed block of a guarded copy runs with BP at both ends of the
  range its guard admits and inside it; every guard runs just inside and
  outside that range. Every `annotations/tables.csv` row also runs from
  its call site to the target read from the original table, then every
  reachable block runs against x86, including untraced targets.
- File dates (`tests/test_file_dates.py`): live DOSBox-X find-first/next
  over synthetic files verifies Amiga DateStamp conversion and runtime
  DTA time/date, including leap centuries, pre-1980 wrapping and odd seconds.
- Host run (`make test-host`, gate 5): `build/host/swotl.elf` on Unicorn
  68020 from the MZ entry to milestones m1–m3 (`make test-host-all`: m1–m7,
  the Makefile's `HOST_COVERAGE` scenarios and `t-hle-music-skip`; files the
  guest writes are kept in memory); every software
  INT's registers at entry and return vs the tracer's service log (a register
  byte loaded from masked dead stack may differ: [design](design.md)); registers
  and RAM (environment MCB to A0000h) vs the snapshot (a byte last stored from a
  dead-stack read may differ: [design](design.md)), dead stack masked
  (below SS:SP at a service or hardware interrupt; at an IRQ0 delivery to the
  guest handler, which the reference runs on the interrupted stack, its frame and
  the depth `irq-footprint.csv` proves; and the FLAGS image of an `annotations/flags.csv`
  PUSHF, until the guest rewrites it); at m1b-logo the A0000h window and the
  DAC; machine bytes the guest read hold reference values; every guest
  access against the IRQ0 footprint (`tests/irq_monitor.py`, irq-plan I3:
  handler accesses inside it, main accesses meeting it only from sync
  instructions, IF clear or services; a main write of a song byte the handler reads
  before and after with no main-code driver request on either side is a race, a
  buffer reloaded around requests is reuse; record `tmp/test/irq-monitor-<run>.json`).
  `make test-amiga` (`tests/amiga_replay.py`): the same per milestone on the 68030 model
  (A1200 chipset, FS-UAE, `amiga/milestone.gdb.in`) from a diagnostic replay image,
  in the host run's modes (m00–m02 plain; `--screen` for m03, m03c, m03p and m03q,
  where `XWING_REPLAY_SCREEN` makes the copy-protection hook decline; `--bypass` past
  the screen against the `hostb-` references; key releases at their recorded visits;
  at a label other than the mouse poll, m03p's and m03q's screen return, the shown
  pixels the guest stored since the last present are not compared, as D9 shows them
  only at the next poll),
  plus the shown screen (bitplanes, colour table) decoded against the reference
  framebuffer and DAC. The image (`XWING_REPLAY`, sync mode, built in
  `tmp/amiga-replay/`) adds `rt_replay_point` hooks at the reference's interrupt,
  snapshot and REP points and the service hooks in `rt_entry.s`; it posts each recorded
  interrupt at its poll point and visit count, answers 3DAh with the recorded reads of
  the same service interval, takes the recorded calendar and file clock, checks the
  service history by a cumulative FNV hash (every 256 events and the last; `--exempt`
  takes `tests/host_run.py --exempt-out` of the same milestone and reference and leaves
  out of both sides' hash the register bytes the host's service log exempts as loaded
  from dead stack, m10's INT 21h AH=47h; every entry must be met) and holds
  at `rt_replay_done` when the last snapshot is reached with every service, interrupt,
  REP slice and VGA read consumed. `make test-amiga-live`: the production image to the
  m01 label in real time, not compared.
- Resume (`tests/host_resume.py`; `make t-resume-<milestone>`, `t-resume-plants`,
  `t-sab-resume`): host lockstep to a flight milestone from a save at the flight's
  start (`POINTS`: FLIGHT.OVL+2856C, the flight's first instruction, before its sound
  loader and the effect capture). `host_run.py --save` makes it in a boot run where the
  point is reached in main code with no service, interrupt handler, REP slice or
  capture in progress, and keeps it (`tmp/resume/`) only once that run passes its
  milestone. A save holds the guest RAM, state block and EMS store; the runtime's
  fields (`src/runtime/snapshot.c`: each module names its fields in a versioned
  record, loaded only by a runtime whose fields agree in name, order and size; caches
  stay empty and pointers the new image's; an open directory search, a pending
  interrupt-level stop or a running handler or capture refuses the save); the
  generated code's registers; the open guest calls, each 68k return address read as
  its return site (`cmp #ip,d7` or `#cs:ip`, the guest label after it, its mismatch
  stop); the harness's cursors and checks (services, interrupts, VGA reads, REP
  slices, keys, files and positions, dead-stack and machine-read sets, OPL writes,
  the I3 monitor); and the fingerprints of what ran before it, recorded by a C block
  hook (`tests/host_cov.c`): each guest label region's assembly text, the program
  header and the dispatch rows per CS:IP, each runtime input section's bytes and
  relocations by name (host objects are built one section per function and object,
  linked with a map) and the harness source that decides guest-visible behaviour.
  `--resume` boots the current image to its guest entry, restores the save, returns
  each open call through a stub that repeats its site's compare and jumps to its label
  in this image, and enters at the point's label; the lockstep and the milestone
  checks then run as from boot, reading the reference from the save's line on. Any
  fingerprint that differs runs from boot and saves anew. `--resume-plants` changes,
  on the save, a label and a runtime section that ran, a dispatch row and the harness
  (each refused) and a label and a section that did not (each may resume);
  `--resume-plant ems|file` resumes with the handles' EMS page tables (`ems.page_of`)
  or the open files' SFT entries (`dos.file_of_sft`) left out of the record, and
  `t-sab-resume` requires a lockstep divergence, not the timeout alone (MEASURED, m12:
  a lost reference interrupt after 4,152 services; a seek returning invalid handle
  after 2,819). An open file's position is not a control at this point: the only file
  open is FLIGHT.OVL, and the overlay manager seeks it absolutely before each of its
  11 reads after the save line (MEASURED, m12 reference trace), so a resume with it
  rewound passes. MEASURED (host runs sharing the machine with other projects' runs,
  not a matched workload): to m12 5,288 s from boot, 125 s resumed; to m14 11,787 s
  from boot, 2,355 s resumed (13,449 of its 58,737 interrupts after the save); every
  check of the resumed runs equal to their boot runs'.
- Display (D9 slice): only the graphics driver (`emit.GRAPHICS_DRIVER`,
  RTSVGA) writes video memory. Before each of its memory stores the
  lowering checks the segment for A000h and calls `rt_vram_mark` (offset,
  bytes; `rep stos/movs` once for the whole run), which widens per-row
  changed columns; a store with no driver call in progress stops. The `jmp
  far` of each PLINK thunk into the driver is a `jsr` counted in
  `rt_vdrv_depth`; the outermost return publishes the frame
  (`rt_vdrv_return`). The game's mouse poll (INT 33h AX=3, after all of a
  frame's drawing) ends a frame (`rt_video_frame`): its changed rows go to
  `plat_present` as 32-pixel-aligned rectangles there if a vertical blank is
  due, otherwise at the next one (`rt_present_due`; Amiga: the field task,
  host: always due) while no driver call and no main-thread present or video
  BIOS call runs; publications between polls are not presented, so an erase
  and its redraw (PANEL gauges) are never shown apart (user 2026-10-28).
  Before the first poll, or after one second of IRQ0 deliveries without one,
  each publication presents as before. Frame cap (production Amiga,
  `rt_frame_cap`; user 2026-10-29): a poll returns at most once per field
  (`rt_fields`), waiting with the service's tick hold lifted so IRQ0 runs; the
  game's loop never reads the retrace, so on a fast CPU it would outpace the
  display, and each frame takes at least a field of mouse motion (AX=0Bh, the
  flight stick). Sync builds and the host leave it off. Flight mouse scaling
  (production Amiga, `rt_mouse_scale`; user 2026-10-29): AX=0Bh returns the
  motion times `MOUSE_FRAME_MS` (input.c, 300 ms, the tweakable sensitivity)
  over the game-clock time since the last AX=0Bh, remainders carried, so the
  stick's deflection follows mouse speed alone at any frame rate; off while the
  guest's pointer was shown at the last present or within 25 fields (menus,
  film room). Vertical mickeys (`rt_mickeys_y`): 2 per count as DOSBox-X
  (host pixels), 1 on the production Amiga, as a real PC mouse's equal counts
  per inch (user 2026-10-29). Mode set marks the whole
  frame; DAC block sets go to `plat_palette` at once. No frame is read to
  find changes. Amiga (machine taken over, `Swotl.cpp`): an 8-plane copper
  display (framework `CopperList`/`Bitmap`), Kalms `c2p1x1_8_c5_bm` per
  rectangle (one call per full-width band, per row otherwise) into the
  inactive bitmap. Both bitmaps retain dirty rows since their own last
  conversion. A pending frame is withdrawn before reuse; updates can
  coalesce without waiting. Each bitmap has a complete
  copper list and palette. VERTB switches lists before input, only at beam
  lines below 8; a late VBI defers the handoff. `amiga_bitmap` and
  `amiga_colours` describe the handed-off frame. Checked by the host run
  (every guest A0000h store lies in the next present's rectangles; sabotage
  `vram`), `tests/test_display_queue.py` (inheritance and queue races; production
  `video.c` with the field task interrupting driver calls, presents and video BIOS
  calls, the cap's once-per-field return and lifted hold, plants), and
  `amiga/display_audit.sh` (40 handoffs against published guest snapshots
  and DAC, no conversion into the shown bitmap, zero late handoffs).
- Interrupts (D8; irq-plan (SWOTL `docs/irq-plan.md`)): poll points (`build/gen/poll-points.csv`,
  `module,offset,kind`, all block leaders, so live flags are in the state block) are the
  I8 sync points (`irq.Proof.sync_points`: `access` footprint accesses and `int` sites
  with IF possibly set, `clear` CLI/POPF/IRET, `if` the instruction after an IF 0→1) and
  the loop heads (`loop`, targets of backward branches outside native rows; user
  2026-10-26: they keep the reference on the original's timing). A native row is atomic
  to the interrupt (irq-plan RC5): loop heads in its body, callees and re-entries
  included, are not in the set. Only sync builds
  (`XWING_SYNC`: host runs, replays, `make amiga-sync` for the bench) test at `access`,
  `int`, `clear` and `loop` points; every build tests at `if` points and at the
  `annotations/irq-polls.csv` points (ADLIB.IMS's calibration loops: their handler reads
  the interrupted CX and DX, so its ticks are taken there with the registers live). Production takes
  IRQ0 at the CIA-B tick (below). A test is `tst.b G_IRQ(a6)`
  and `bne` to the poll's stub `X_irq`, placed after the next run that cannot
  fall through: d6 = CS << 16, d7 = IP, `jsr rt_irq`, back past the test to
  `X_np` (the tools fold `X_np` into `X`; the block differential also runs
  every poll block with an interrupt posted). The platform raises `G_IRQ` and
  `rt_irq_pending` together (`RT_RAISE_IRQ`); with IF clear `rt_irq` clears
  `G_IRQ` only, and `sti`, `__set_flags` (POPF, IRET) and
  `rt_set_flags_word` re-arm it from `rt_irq_pending` when they set IF
  (checked in the 68020 differential and `host_run.py rearm_problems`;
  sabotage plants). With guest IF set posted interrupts run in order: IRQ0's guest
  handler (`annotations/entries.csv`) through `rt_irq_async` on the private guest
  stack `B000:8000` down (frame with the sentinel CS:IP `B000:8000` its IRET must pop;
  68k registers, state block and `rt_r` restored after it; nothing posted is taken
  until it returns, the PIC's in-service IRQ0, irq-plan I4; on the Amiga the CIA-B
  tick runs it at once through `rt_irq_interrupt`, which hands the handler `rt_r`, not
  the interrupted registers, only for the handler the footprint proof covers
  (`irq0_async_handler`, `entries.csv`) and when `rt_irq0_ready`: IF set, none
  running, no runtime service (`rt_irq_mask`) or main-thread OPL index/data pair
  (`rt_opl_pair`), nothing posted, not `BENCH`; a stop raised in it unwinds through
  `rt_irq_abort` and is raised at the next poll; a tick posted while it could not run
  is taken by the next CIA tick before its own, `rt_irq0_take`; with IVT 08h the
  BIOS's, the CIA tick counts the tick at once under the same conditions, the posted
  ones first, `rt_irq0_bios_tick`, so no backlog reaches a handler installed later; host runs inject recorded ticks
  the same way with `host_run.py --stress SEED`, `tests/irq_stress.py`, I6), another
  guest handler on a pushed frame, else the BIOS one (INT 08h ticks; INT 09h, posted in
  sync builds only, takes the next `rt_key_ring` event; production drains the ring at
  service entry with IF set, `rt_keyboard_drain`: a set 1 scan code with break bit and E0 flag, as
  DOSBox-X's IRQ1 handler does: its scan-code table, shift and lock flags,
  words like `48E0`/`xxF0` in the buffer, which DOS AH=08h converts as its
  CON device over INT 16h AH=10h);
  a guest handler's `jmp far` to F000:FEA5 is the BIOS tick plus IRET
  (`rt_bios_int08`). INT 33h is DOSBox-X's driver with the mouse captured
  (8/16 mickeys per 8 pixels, 640x200, mode 13h X even) over `plat_mouse`
  counts, the Amiga's JOY0DAT deltas taken at each vertical blank. Recorded
  IRQ12 (74h) at the exact DOSBox-X external vector F000:D020 drains no
  guest callback: the supported INT 33h surface installs none and never
  shows the DOS driver cursor. Guest-installed vectors still dispatch;
  other external targets stop. `c9-mouse-menu` checks motion, buttons and
  these recorded interrupts; `test_mouse_irq.py` checks the IVT/IF edges.
  The platform posts vectors to `rt_irq_ring` (08h tick,
  09h/89h key make/break in sync builds): Amiga a CIA-B timer per PIT period
  (`plat_timer_rate`) and the CIA-A keyboard read at the vertical blank (`Input.cpp`: raw
  key -> scan code, PC typematic repeat from the vertical blank; diagnostic
  argument `KEYS=when:key,...` feeds keys, `lmb`/`rmb` and `mx±N`/`my±N`
  into the same paths at a frame or `pN`, N
  guest mouse reads after the previous step (host load moves frame
  timings), and `shot`/`quit` call `amiga_script_mark` for a gdb fixture;
  `XWING_ARGS` in `amiga/debug.sh`); host run the reference's `irq` events, replayed at the
  same visit of the same sync point after the same service event, one of a
  same-visit group per return of the guest handler to that point (the
  reference takes interrupts only at sync points, `build/gen/poll-points.csv`, IRQ0
  edges only the gate held raised again in order, `dosbox-x-xwing-irq0-backlog.patch`;
  a key at a blocking read's poll point waits there for its IRQ1, `dosbox-x-xwing-key-wait.patch`;
  references are re-recorded when the sync set changes, irq-plan RC3).
- IRQ0 footprint (irq-plan I2, `translator/irq.py`, run by `make gen`): the guest
  handler's memory, ports, IF changes, hooks and runtime calls, register
  transparency proved over the lifted IR; every main-code access classified
  masked, disjoint, sync (may meet the footprint) or monitored, with segment
  registers per (entry, DS, SS) context. A sync access to a handler-written
  byte lowers to one memory-touching 68k instruction, no compute row holds a
  sync access, bounded G variables keep their bound, else generation fails.
  Output `build/gen/irq-footprint.csv`; `t-irq-footprint` and its sabotage.
- HLE (`annotations/hle.csv`, G3): at a range's first instruction
  `jsr rt_hle_<service>`; NE skips to the instruction after `last`, EQ runs
  the guest code. X-Wing's entries are `copy_protection` ([port plan](port-plan.md),
  P6) and the effects' `sfx_prerender` and `sfx_start` (Sound); the SWOTL entries below
  are not used. `args`: up to two guest word registers (not SP, BP), in d7
  and d6. Both ends are leaders, the first's live-in includes the
  resume's, and a hook where the CCR holds live flags fails `make gen`. The
  block differential runs the guest path. Entries: `sfx_start` (observe
  only: SPAZ's effect start, BX = slot·6, DI = id·4 → `rt_sfx_id`,
  `rt_sfx_starts`; oracle `check_sfx` in every host run: each report equals
  the guest's store of DI after the hook; sabotage `sfx_start` on c6);
  `pointer_tracked` (observe only: the pointer tracker's exit, DS = DGROUP →
  `rt_pointer_ds`; oracle `check_pointer` in every host run, sabotage
  `pointer-ds` on c9; pointer-plan.md (SWOTL `docs/pointer-plan.md`));
  `music_skip` (SPAZ song
  start, sound-plan.md (SWOTL `docs/sound-plan.md`)): `rt_music_skip`, 0 by default
  (music enabled, user 2026-10-15; 1 skips) and 0 with the argument
  `MUSIC`; `amiga/debug.sh` passes `MUSIC` and host runs
  clear it, since the references hold the music. Oracle `make
  t-hle-music-skip` (in `test-host-all`): m2 with the skip on; the interrupt
  the reference took in the song code is posted at the next sync point;
  services and interrupts equal the reference, RAM too outside SPAZ's state
  (its data segment, its effect counts at DS:6564, dead stack below SP).
  Optional `kind=compute` uses the complete generated register ABI and a d7.l
  handled result; admission proves the reachable flow (`compute.validate`: loops,
  callees, several returns, continuation `exits`, re-entry hooks `entries`). It
  leaves the guest return and check generated. A row is atomic to the interrupt
  (irq-plan RC5): its body's loop heads leave the sync set in both arms. U8: REP,
  the divide-fault edge as a decline edge, every root return a resume
  (d7 dispatch), `end` for code past the return. Contract, oracle and the
  enabled rows: native-compute.md (SWOTL `docs/native-compute.md`).
- Self-modified code (D16, `translator/smc.py`): the root block
  `+6A4D..+8E2C` is one generated cell walk (the whole template block: the
  [2581]=0 variant fills it at 190 cells per run). The setup (+E50E) writes opcodes
  as well as operands, and the shape (cell counts [2587]/[2591], reload position) varies,
  so cells are matched at run time against the forms the writers produce
  (`annotations/self-modifying.csv` kind `form`: `mov [bx+w],al`, the
  `bx`/`ds` reload, the planted `ret`), each checked against the decoder,
  operand words read from guest RAM; anything else stops. Mov cells run
  counted (R7): the cells that fit before the bound are counted once, each
  still matched when it runs (one long read: opcode and operand). That
  exact walk (`_walk_x`) serves a cell cache (speed-plan D3, R20): a cell is
  matched once, when a walk first reaches it, and its bytes are covered; a
  mov cell records its operand and the end of its run of consecutive
  destinations, which the walk stores AL to a long at a time (under 8 bytes
  one by one, offsets wrapping at 16 bits one by one). Every store that may
  change a covered byte is seen: a CS store that may reach a region calls its
  hook after storing (`lower.code_store`; byte `mov`s plant or restore inline):
  a RET at a covered cell start is the walk's stop (one at a time), its first
  byte back ends it, anything else drops the cache. A DS, ES or SS value whose
  window reaches a region drops every cache where it is loaded
  (`lower.putseg`, the reload cells, the runtime's `load_regs`; reloading the
  value a segment holds changes nothing, R30), and so does a
  runtime store into a region (`rt_wrote`; bounds and segment limit from the
  program). A dropped cache is cleared at the next walk with no segment
  reaching a region; until then walks are exact, and so is the rest of a walk
  whose reload loads such a DS. Bytes not covered are read when reached: a
  RET returns, other cells are decoded or walked exactly. Unresolved
  near indirect transfers range-check every walk in their module and CS,
  regardless of traced targets; proved tables retain their closed target set.
  The graph includes the walk edge. If every decoded cell instruction preserves
  arithmetic flags, a call propagates its return site's live flags through the
  walk; otherwise all flags are live. Return checks remain in place. The EGA/Tandy and/or variant ([2581]=0) is out
  of scope. Checked by `make test-blocks` (walks over every snapshot image
  vs x86, through a dropped cache and exactly; per entry, mov cells to the
  bound and past it, a RET at the bound, unknown cells; warm walks between
  RET plants, restores and operand patches made by the hooks or by the
  lowered stores, and cells rewritten after a lowered segment load or
  `smc_expose`; RETs inside and at the ends of runs, 16-bit wraps, a DS
  reaching the region at the entry and from a reload, entries inside a cached
  cell) and `make t-cell-cache` (the runtime's notifications).
- Trap flag: the game never sets TF (its four POPF/IRET sites pop PUSHF or
  interrupt-frame images; no INT 1 and no TF in any reference). A popped
  image with TF set stops (IR exit `trap`, `rt_trap`; `rt_set_flags_word`
  likewise); no single-step delivery. Checked by the TF cases of
  `flag_extract_cases` (x86, 68k) and `flag_helper_entries` (POPF, IRET).
- Audits (`make gen`): spills, full-flag materializations, PF/AF stores,
  dispatcher exits, `stop_unknown` sites against `tests/audit.csv` (above
  expected fails), plus flag stores/merges/loads and return checks; HLE count.

### Sound (D10)

`ADLIB.IMS` runs translated; its OPL2 writes reach `rt_out8` (the register file `rt_opl`
and the key-on edges `rt_opl_keyon` in `src/runtime/ports.c`), and `check_opl` holds them
to the reference's writes in every host run. The FM re-hoster
(`src/platform/amiga/fm_paula.c`, Secret Weapons of the Luftwaffe's, its
`docs/sound-plan.md`) turns them into four Paula voices once a field: the field task runs
it from `plat_service`, and the vertical blank stages its commands
(`src/platform/amiga/Audio.cpp`, Secret Weapons of the Luftwaffe's without its TFH
samples). Voices 0 and 3 play left, 1 and 2 right; an effect takes the voice the effect
player gives it.

Changed for `ADLIB.IMS`:
- Additive channels (C0 bit 0): the music uses them (271 of its 1,905 C0 writes over the
  sound references, mostly feedback 3) and Secret Weapons of the Luftwaffe's effects
  never did. Its loop held the carrier at 0 dB and the modulator at its own level, halved,
  at the louder operator's volume: 7–9 dB too quiet on 2,787 of 2,884 additive fields (MEASURED: `fm_check`). A loop
  key's high word now holds each operator's level relative to the louder (`ADD_MOD`,
  `ADD_CAR`), the modulator's feedback still runs at its own level, and the volume takes
  back the halved sum's 6 dB. FM patches keep a zero high word and their loops.
- `tools/fm_check.cpp` measures pitch on patches with shallow vibrato or tremolo (on most
  of the music's; at most 6.8 cents), not on a note released or one whose registers
  changed within the measured field (its header states the evidence).

Checks (`make gates-audio`): `t-fm` runs the re-hoster on the OPL logs of four milestone
runs (`make sound-reference`: `tools/reference.py --opl`, `ref/dosbox/runs/sound-*`)
against Nuked OPL per channel, level within 3 dB on 95% of fields and pitch within 10
cents on 99% of the measured ones. MEASURED (level; pitch): m01 99.4%, 100% of 94; m02
99.7%, 100% of 167; m06 98.1%, 100% of 342; m13 97.7%, 99.8% of 2,807. Secret Weapons of
the Luftwaffe's unchanged re-hoster fails the same check at 78.0% (m01) and 92.0% (m13)
level. `t-sab-fm` plants a pitch and a level fault. The render, phase, envelope,
allocation, cache and quality gates and their plants are Secret Weapons of the
Luftwaffe's; the render gate's reference model also renders the additive levels, and
its additive cases at 0 dB carrier keep their samples. On the Amiga, `make test-amiga-audio` runs the production
image on the 68030 model to m01's label and 500 fields past it, and requires OPL key-ons,
re-hoster renders and Paula restarts (MEASURED: 16, 91, 8; at the label itself, 107
fields after the start, all 0).

Effects are prerendered (owner decision 2026-11-15), as Secret Weapons of the Luftwaffe's
(its `docs/sound-plan.md`). In place:
- Capture (`src/runtime/sfx.c`, HLE `sfx_prerender`, observe only): at the return of
  FLIGHT's sound loader (`FLIGHT.OVL+19977`, AX the effects registered from id 4), the
  runtime saves the driver's 7760h bytes, holds the tick, and per effect runs the
  driver's own commands and timer handler as `tools/sfx_capture.py` describes. Its
  writes go to `rt_sfx_capture` (`rt_out8` while `rt_sfx_capturing`), not the chip;
  then the driver's memory and the OPL index are restored. MEASURED (the m13 reference
  snapshot under Unicorn): 34 effects, ids 4–37, from 13 to 696 writes; 32 end within
  0.07–2.8 s, ids 31 and 32 loop until stopped.
- Render (`fm_effect`, `src/platform/amiga/fm_paula.c`; its inner loop
  `fm_effect_run.s` on the Amiga): changed from Secret Weapons of the Luftwaffe's for
  `ADLIB.IMS`: writes at its 291.3 Hz tick (512/9 samples); each channel's output shifted
  so nine fit the 16-bit mix; the envelope at each tick's middle, slow rates (below
  12) stepped at Nuked's envelope-timer values with the render split at each step;
  the modulator's feedback at the chip's rate; the chip's tremolo and vibrato (11
  effects set AM and VIB); and the 8-bit scaling rounded (its floor put a quiet tail
  half a step low). Each fixed a miss of the check below; MEASURED before them, 29 of
  the 32 one-shot effects passed.
- Checks: `make t-fm-effect` renders each one-shot effect against Nuked OPL from the
  same registers (`tools/fm_effect_check.cpp`, Secret Weapons of the Luftwaffe's
  thresholds: level within 3 dB on 90% of 20 ms windows and none past 6 dB, pitch within
  10 cents on 99% of tonal windows, the end and fade); MEASURED: all 32 pass, 548,551
  bytes (33.1 s at 16,572 Hz). `t-sab-fm-effect` plants pitch, level, end and fade
  faults. `make t-fm-effect-asm` runs `fm_effect` with the assembly loop on the Unicorn
  68020 core against the C loop on every capture and 12 synthetic variants (feedback,
  connection, shift): every byte equal; its plants alter the phase mask, the feedback,
  its history, the shift and the chip-rate steps. `make t-sfx-capture` runs the host
  lockstep to m12 with the capture on and compares every capture with
  `tools/sfx_capture.py` run from the guest RAM at the hook, and the guest's RAM (the
  private stack aside), state block, registers and OPL index at the capture's return
  equal to the hook's; the run ends there. The harness's own replays (interrupts,
  polls, REP slices, ports, EMS stores) are suspended while the capture runs. The
  capture is saved, and `t-sab-sfx-capture` plants a tick, a value, an end and a guest
  byte left changed on it, without a host run. MEASURED: 34 ids, 6,394 writes, ids 31
  and 32 without an end, all equal; a run with the capture on to m12 matched the
  reference (40,066,706 services, 31,703 interrupts and 20,651 OPL writes equal).

Play (`src/platform/amiga/fx_play.c`, the effect half of Secret Weapons of the
Luftwaffe's `tfh_paula.c`, its fixed slots replaced by the driver's players):
- The capture now runs every flight; `Audio.cpp` renders the one-shot effects (ids with
  an end; 31 and 32 stay on FM) at the capture's end, game time still paused, keeps them
  when the next capture's key is the same, and caches them in the game drawer
  (`sfx.cache`, keyed by `fm_effect`'s version, PAL/NTSC and the captures). An effect
  that does not fit in Chip stays on FM.
- Once a field, under the masked tick, `rt_sfx_read` (`sfx.c`) reads the driver's 8
  players and 9 voices (X-Wing's `docs/external-surface.md`, "Music driver interface"),
  and HLE `sfx_start` (observe only, `FLIGHT.OVL+18A53` after FLIGHT's start call) counts
  each start the driver took (AX 0) in `rt_sfx_starts`. A player that newly plays an
  effect with a sample, or whose id gained a start no new player shows (a stop and start
  within the field), starts a play: the sample on a Paula voice from its first sample,
  at the sample's level scaled by the player's volume (`((4k + 1.5) / 127)^1.75` for
  volume 4k..4k+3; MEASURED by `tools/sfx_capture.py --volume`: within 1.05 dB of the
  driver's carrier levels for volume 16 up). The OPL channels of a player playing an
  effect with a sample are muted from the re-hoster, and the play's voice reserved
  (`fm_field`'s `FM_RESERVE`). A stop more than two fields before the driver's end fades
  over three fields, a later one plays out; at most three play, the oldest giving way,
  so the music keeps a voice. The pan is not used: the AdLib is mono.
- Checks: `make t-fx-play` (in `make gates-audio`) runs the player on synthetic driver
  states (masks, chunks and their latch, volume, two instances of an id, the restart
  seen in the counts, fade, tail, the voice cap, PAL and NTSC); `t-sab-fx-play` plants
  ten faults. `t-fm-allocation` checks the reserved voices; its plant drops them.
  `make t-amiga-sfx` runs the Amiga replay to m12 (`--screen`) with the capture, render
  and player on and no host check: the replay must consume the reference's service
  history, interrupts and REP slices (the guest undisturbed), every start of an effect
  with a sample must become a play, and each effect a driver player plays at the end
  must have a counted start and its channels muted. The replay's points and REP slices
  ignore the capture (`tests/amiga_replay.c`), as the host run's. Whether a play holds
  a voice at the end is not checked: the replay runs the driver on the reference's game
  time, slower here than the fields the sample plays in. MEASURED: the capture 332
  fields, the render and cache write 1,007 fields (549,044 Chip bytes), 8 starts of id
  17 and 8 plays, at the end id 17 on OPL channels 1–7, all muted.
