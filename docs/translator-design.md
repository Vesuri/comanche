# Translator design

Started from X-Wing `docs/translator-design.md` at `7d52e3c`, which holds Secret Weapons
of the Luftwaffe's (SWOTL) contract at `658fc60` and X-Wing's adaptation of it.

The decision table below is Comanche's: each X-Wing decision is marked kept or changed.
The sections after it describe Comanche's front end (P3), back end (P4) and runtime (P5),
written after X-Wing's, whose back end, runtime and corpora are retired
([upstream](upstream.md#retired)). The front end's modules (`decode.py`, `sem.py`,
`ir.py`, `interp.py`) still hold X-Wing's 186 forms beside the 386's, unused.

## Decisions for Comanche

D1–D16 are SWOTL's numbering. "X-Wing" is the form at the pinned commit; "Comanche" says
what this port keeps or changes. Changes the owner decided are in [design](design.md).

| # | Decision | X-Wing | Comanche |
|---|---|---|---|
| D1 | Calls and returns | Guest stack byte-exact; guest call is `jsr`, return checks the popped IP or CS:IP against the return site | Kept (P4): a call is the guest push and `jsr`; ret, retf and iret pop into d7 and `rts`; the return site compares EIP, and CS after a far call, and leaves through `rt_ret_mismatch` when they differ. 32-bit near calls push a 4-byte EIP. P5: `push imm32; jmp` with a code address pushed is a call (331 sites, the renderer's unrolled entries among them); a call followed by inline data dispatches the popped EIP (73); a mismatch whose EIP an enclosing translated call expects unwinds to it (`pop r; ret`, an early exit to the caller's caller), any other stops ([below](#comanches-runtime-p5)) |
| D2 | Overlays | X-Wing's own overlay manager runs translated; dispatch rows follow its residency | Changed: none. One load image, a 16-bit stub and a 32-bit protected-mode segment ([source inventory](source-inventory.md)); a dispatch row naming an overlay stops (`machine.c`) |
| D3 | Segments | All computed: ES/SS/DS bases in a1–a3, biased, rebuilt on every segment write | Changed (P2–P4): the stub keeps real-mode segments; the 32-bit segment runs on protected-mode selectors whose bases come from the extender's GDT (MEASURED: selector 20h based at image offset 1800h). Flat code needs no per-access base where the selector's base is constant |
| D4 | Registers | Fixed program-wide mapping; SP/BP mirrored as offset ^ 7FFFh; upper words undefined | Changed (P4): EAX, ECX, EDX, EBX, ESP, EBP in d0–d5 and ESI, EDI in a4, a5, held whole; no mirror; high bytes through bit fields ([below](#comanches-back-end-p4)) |
| D5 | Byte order | Byte-reversed guest RAM, no swaps | Changed: little-endian guest RAM (owner, 2026-11-19; [feasibility](feasibility.md#the-memory-contract-open-work-4e)). P4's back end and P5's runtime are little-endian (words and dwords swapped in registers) |
| D6 | Flags | Demand-driven stores; CCR fused with the next reader | Kept |
| D7 | Indirect transfers | Compare chains over known targets; dispatch table; unknown stops | Kept; the seeds come from Comanche's static map (P2), the gate setters' handlers and the inline-string callees included. P4: chains over each site's traced targets, then the dispatcher (`rt_dispatch_*`, audited) and the leader table. Step 16b: a site with eight or more traced targets in an `annotations/computed-jumps.csv` table indexes it first (`CJ_` labels, one table shared by the renderer's 234 column steps; the index is bounded by a rotate by the stride and an unsigned compare, so a target below the base, between entries or past the end falls to the chain), and its other targets are chained |
| D8 | Interrupts | Asynchronous IRQ0 at the CIA-B tick when IF is set, proved disjoint by `translator/irq.py`; sync points in sync builds only | Changed (owner, 2026-11-20): every build takes interrupts at the frozen poll points only, as the reference is recorded; the CIA tick posts IRQ0. The handlers are the protected-mode IDT gates and the real-mode reflector mapped in P2. Asynchronous delivery is step 16's, if priced ([below](#comanches-runtime-p5)) |
| D9 | Display | The code that writes A000h and the per-frame call found in P2; Kalms c2p into two Chip bitmaps | Changed: the frame boundary is the page flip at (root, 17411h–174A3h) (MEASURED); the game copies a finished system-memory frame to unchained VGA at (root, 0939Fh) and (root, 09435h), which c2p replaces ([feasibility](feasibility.md#where-the-time-goes-open-work-4a-4e)). Settled in P2 |
| D10 | Sound | `ADLIB.IMS` translated for music and FM effects; additive channels re-hosted; Sound Blaster PCM through a DSP/DMA/IRQ model | Changed: the game's own OPL code (388h) re-hosted to Paula with SWOTL's re-hoster (X-Wing's copy at `eecf1ba`, with the chip's tremolo and vibrato), and Sound Blaster digital sound through Wing Commander 2's DSP/DMA/IRQ 7 model (owner, 2026-11-19), its three channels each on a Paula voice from Chip copies of the samples (owner, 2026-12-01; [below](#comanches-runtime-p5)). No prerendered effects: the game's effects are digital |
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
  and null-selector accesses are traps: loud stops the game never reaches. An IRETD
  enters virtual-8086 mode only in protected mode; in real mode it keeps VM (Intel's
  real-address-mode IRET), so there the VM bit of its image is ignored, not trapped.
- `tests/test_decode386.py`: every decoded start of the map (34,170: 677 real-mode, 490
  16-bit and 33,003 32-bit protected-mode) and the opcode space at both sizes match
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

Gate 4 ([phases](phases.md)). Written after X-Wing's back end (`lower.py`, `emit.py`,
`gen.py`, retired); `make gen386` and the checks below.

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
  Any other would show as a RAM difference, never a silent pass. Since step 16f an
  `int` continues at its next instruction for the liveness, so the flags dead after it
  are stale in the frame it pushes and in its service records: the runtime masks them
  (`rt_flag_masks`, `rt_service_regs[13]`, the FLAGS word hashed without them) and the
  replay masks the reference's by site (`build/gen/int-dead.csv`); the handlers above
  read no frame. A near `ret` whose routine is entered only by direct calls and push
  calls keeps only the live flags of those calls' return sites (`narrow_rets`, 133 of
  288); the dispatcher stops at any block of such a routine (the leader table's bit 3),
  the unwinding past such a `ret` (its kept flags in d6) stops where the site needs one it
  did not keep, and the audit checks every call reaching it returns to one of its sites
  (plants NARROW_ENTRY, UNWIND_FLAGS, INT_DEAD and the audit's). A block whose last line branches to the next block's entry falls
  through. DF is 0 under the DF-0 contract (D11): `tests/m68k_prog386.py` starts every
  case with DF 0 and requires the trap where the oracle's POPF or IRET sets it. The audit (`tests/audit386.csv`, X-Wing's rule: a count above its
  expectation fails) counts spills by guest operation, full-flag materializations,
  dispatcher exits, live operands, VGA sites and trace entries. Its exact checks: a poll
  check at each frozen poll point and nowhere else, dispatcher exits only at the map's
  indirect and non-static far sites, every executed start of the map in a block, every
  computed-jump entry, resume point past an inline name, stored code pointer and
  constant of an indirect call or jump in a
  block (below), every `annotations/hle.csv` row in the stub or a root twin (below), and
  each twin's checks.
- The root's native twins (D17; `annotations/hle.csv` kind `twin`, `src/hle386/<service>.s`,
  inlined after the generated code). A row names its region, its entries (leaders, in the
  order of the index the twin is entered with in d7) and its exits (leaders, in the order
  of the generated table `hle_<service>_exits`; a twin may also jump to an exit's
  `R_` label). At each entry leader, after its poll check and stack guard, the program
  jumps to `hle_<service>`; an optional `end` (a near ret inside the region) is lowered
  alone as `hle_<service>_end`, keeping its narrowed return. The poll rule: every poll
  point the original's flow reaches from an entry inside the region before an exit (a
  call continuing past itself, a ret ending its path: `twin_reach`) is an exit, and the
  twin leaves through it when `G_IRQ` is set, to that point's generated poll check, which
  enters the twin again at the entry after it; an exit that is also an entry is such a
  point. A poll point only code outside the region reaches (the RLE decoder's (root,
  17D1Ch), entered from the palette's loop) is not the twin's. A twin's assumption that fails (an
  aliasing, a segment base) stops loudly (`rt_twin_stop`). Sync builds keep `G_IRQ` set,
  so in the lockstep a twin hands back at every poll point: the terrain's draws, between
  poll points, run there in generated code and only the boundary oracle tests their twin.
- `tests/hle386.py`, the boundary oracle: the row's entry states captured in the host
  lockstep (the milestone, and the visits of each entry in its plan), the original run
  from each by `translator/interp.py` to the routine's return, the twin from it on
  Unicorn's 68020 twice (with `G_IRQ` 0, and with it 1 and the poll a return), and the 4
  MiB, the registers, the return EIP and the flags the return keeps (all six, or a
  narrowed ret's: its return sites' live flags) compared, every exit taken over the
  captures. A twin that keeps a table across its entries starts its runs from a stale one,
  as guest code between entries would leave it (the terrain's decoded stubs, `tr_tab`:
  every entry of the capture's generation, its roll one more), since the lockstep never
  fills it. A routine that leaves through a service the runs cannot make (the RLE
  decoder's refill, a DOS read) has a stop-at-exit plan: both run to the first exit that
  is no entry, compared there, the exit standing for the return EIP; its entries after
  the service are captured themselves. `tests/hle386_sabotage.py`: one plant per twin,
  caught by a twin run's comparison, on visits that reach it before a plant leaves the
  lockstep.
- `tests/m68k_386.py`: gate 3's corpora (`tests/x86_386.py`: the map's forms, random
  encodings, boundary cases, blocks), lowered in test mode and run on Unicorn's 68020
  against Unicorn's x86. The port's deviations are counted, not compared (a null
  selector load stops). `tests/m68k_386_sabotage.py`: one plant per opcode of the map
  in the lowered code and targeted plants in the lowering and the support routines.
- `tests/m68k_prog386.py`: every block of the generated program, as generated, from
  random states, against the oracle. Flags are compared where the leader reached reads
  them, by the test's own liveness. `tests/m68k_prog386_sabotage.py`: plants in the
  program's liveness, control flow, stack-size selection and fusion, and in its audit.

The root's numbers (`make gen386`, MEASURED): 5,183 blocks of 34,017 instructions, 677
poll checks, 389 dispatcher exits, 629 live operands (the self-modified fields), 331 push
calls, 77 returns past inline data, 177 VGA sites (90 accesses, 87 string operations) and
4 trace entries (executed starts nothing static reaches: the handlers the game installs
at run time, (root, 01590h, 01620h, 016B0h, 03098h)). A start that no static transfer
names and no milestone executes is no leader, and the runtime stops on reaching it, so
three classes of derived entry are leaders, traced or not, each checked by the audit:
- every entry of an `annotations/computed-jumps.csv` table: the renderer enters its
  unrolled run at a span's height, and the traces reach 109 of its 256 entries (a hill
  flown into reached (root, 0878Ch), the owner's crash of 2026-11-30);
- the resume point past the name of every direct call to an `annotations/inline-args.csv`
  callee (77; the loads in the abort, the Detail menu, the credits and the overview were
  the owner's crashes at m20–m22 and m26; 15 are unexecuted, among them the mission's
  `mission.dta` at (root, 07CB9h), `lose4.dta` at 2A4CBh and the consoles at 1B017h–1B193h);
- every code pointer stored as an immediate into a slot or table that an indirect call
  or jump reads (32, the map's `pointer_stores` rule): the object handlers the type
  routines (root, 24B27h–24D1Bh) assign, called through [202D4h EIP] (an object of
  type 4 in Operation Maximum Overkill's Werewolves on Patrol reached the unexecuted
  (root, 250D0h), the owner's crash of 2026-11-30; type 9's 253E0h is the other).
The indirect sites' other sources are bounded (DERIVED, 2026-11-30): the 328 `jmp reg`
after `lea reg,[reg*4+6C80h]` are the renderer's table; the call tables' static entries
are leaders; the command dispatcher at (root, 2D49Fh), whose `call [ebx+2C8B9h EIP]` (2D4BAh) is
indexed by AH, is passed only 30h–80h (its entries 3–6 and 8), the stores to its command
word (19E80h) being 40h and 50h; the view table's undecoded entries are `annotations/entries.csv` rows ([static map](static-map.md)). Most spills are AF's operand byte while AF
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
  06h); names lose spaces and quotes (DOS_MakeName without LFN); INT 10h sets mode 12h,
  and mode 3 on the way out, each with the reference's BDA and INT 43h. A print (09h)
  leaves DOSBox-X's console frame where its BIOS calls ran, on the caller's stack: IP
  DA62h, CS F000h and the caller's FLAGS at SP−12 (MEASURED, m19-exit). Create (3Ch) and write (40h) serve the
  roster a mission's end rewrites, `COMANCHE.NAM` (m18-abort): the host harness keeps
  what the run writes beside the install and, at the run's end, compares each file of the
  milestone's `files` with the reference run's copy (`tests/host386.py`); the Amiga
  writes it in the game's directory. The exit to DOS (m19-exit) frees the XMS block
  (0Dh unlock, 0Ah free, 06h local disable A20, as DOSBox-X's `xms.cpp` returns them;
  the guest RAM stays flat) and ends with 4Ch: `plat_exit(RT_GUEST_EXIT | AL)`, the
  Amiga's hand-back, the closing message already in the Shell. The reference stops at its
  last snapshot, just short of the 4Ch, so the host harness takes the exit from the
  snapshot's own bytes (sti; mov ax, 4Cxxh; int 21h at its CS:IP), runs on, and passes
  only on that code with the console ending in the reference's last 09h string. After
  mode 3 the VGA model maps no window and stops on any port or memory access: it has no
  text mode, and the game touches neither before it exits (MEASURED).
- VGA (`vga386.c`): the 177 VGA sites of the map (`tmp/map/vga-sites.csv`, `tools/surface.py`)
  lower to `rt_vga_ld*`, `rt_vga_st*` and `rt_vga_string`; generated code never touches the
  window (the host run fails on any access). Unchained planes, latches, write modes 0–3,
  read modes 0–1, the DAC, and the S3's index decoding (sequencer index & 3Fh, extension
  registers locked unless seq 08h = 06h). A VGA register read is checked against the
  model. The direct paths (step 16c): a byte store in write mode 0's plain form goes to the
  enabled planes in `entry386.s` itself (`rt_vga_st8`, from `vga_st_plain`, the window's
  bounds and the shown page's), a forward string op into the window writes each enabled
  plane whole by longs, and a map-mask write updates only the mask
  (`tests/host386_sabotage.py`: `VGA_ST8`, `FAST_PLAIN`, `FAST_STRING`; write mode 1's
  latch form there is reached by no milestone since the movs from the window, so it has none).
  An `out dx, ax` of the map mask (3C4h, index 2; 99% of the VGA port writes in flight,
  MEASURED in the reference's port logs) sets the sequencer's index and mask, `w_mask`
  and `vga_st_plain` in `entry386.s` itself (`rt_out16`, 16t, plant `OUT_MASK`; `MAP_MASK`
  applies there too); every other port write takes `port_out`.
  A byte store at a VGA site runs inline (`lower386.py vga_st8`, 16x): its window offset
  below `vga_st_size` (the window up to one plane's 64K while write mode 0's plain form
  has a single plane enabled, 0 otherwise; `vga386.c st_update` and `rt_out16` keep it
  with `vga_st_one`, that plane's bytes) is one `move.b` there and the shown page's count
  as `rt_vga_st8` keeps it; any other store calls `rt_vga_st8` from a cold path (plants
  `ST_ONE` in `tests/host386_sabotage.py`, `vga_st8_past` in
  `tests/m68k_prog386_sabotage.py`, whose stubs split the plain window between the two
  paths).
  A word store takes the same direct path (`rt_vga_st16`, plant `VGA_ST16`), and a single
  `stos` at a VGA site lowers as a VGA store and EDI's step, not a string op
  (`lower386.py vga_stos_one`, 16p; plant `vga_stos_backward` in
  `tests/m68k_prog386_sabotage.py`). A byte load in read mode 0 unchained loads the
  latches and returns the read map's byte in `entry386.s` itself (`rt_vga_ld8`, from
  `vga_ld_plain`: the read map + 1, 0 for any other form; 16l, plant `VGA_LD8`). A movs
  forward with 32-bit addresses (every VGA string site's) in write mode 0's plain form,
  inside the window and one plane run, its source outside the VGA's addresses, copies
  to the enabled planes in `entry386.s` itself, before any C (`rt_vga_string`, 16n,
  plants `VGA_STRING` and `VGA_STRING_EDI`; `FAST_PLAIN` and `FAST_STRING`, the C path's,
  now reached in the pilot selector): the flight's string ops are short, so the C call was most of
  their cost. A movs forward whose source is in the window, unchained, takes the C path's
  own direct form (`vga386.c string_from_vga`, 16n): into memory in read mode 0 the read
  map's bytes, into the window in write mode 1 bytes apart each enabled plane's bytes
  copied (the VGA's latched copy), the latches as the last byte read leaves them (plants
  `FROM_VGA`, `FROM_VGA_LATCH`).
- Interrupts and ports are replayed in host runs (`replay386.c`): each reference
  interrupt at its poll point, service count and visit; each port read with its value.
- The gameport (`gameport386.c`, step 14): two joysticks on 201h, the four one-shots in
  bits 0–3, the buttons in bits 4–7; FFh until the platform connects a joystick
  (`rt_joystick`), as the reference without one read. The reference's DOSBox-X times the
  one-shots in emulated time, and the game counts its reads in a loop with interrupts
  off, (root, 1A296h), so a position reaches the game as a count of reads: the model
  counts reads, 17 + (p + 1000) × 942 / 2000 at position p in thousandths, the
  reference's counts at any Amiga speed (MEASURED: 17 at −1000, 488 at 0, 959 at +1000).
  Sync builds take 201h from the reference, like 60h. `tests/test_gameport386.py` (`make
  t-gameport`) checks every one-shot the joystick milestones recorded against the model at
  the positions they scripted (the patched emulator's `joystick.csv`), and catches three
  plants. The game reads the axes its joystick type uses (mask at (root, 25E63h): 03h for
  Normal Joystick, 0Bh with the throttle, joystick B's Y, for ThrustMaster and
  Flightstick w/Throttle, 04h more with Rotor Control's pedals) and every button at each
  IRQ0, (root, 03560h). The 1992 release has no mouse support (MEASURED: no `int 33h`,
  serial or PS/2 access; its Control menu offers joysticks and the keyboard only).
- The devices (`devices386.c`, step 12): live models of the ports the game reads
  besides the VGA's: PIT channel 2 in mode 3 with port 61h, the gameport (`gameport386.c`,
  below),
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
  `tests/m68k_386.py` and `tests/host386_live.py rearm_problems`, with plants). POPF, IRET
  and `set_flags_word` raise it only when IF was clear: with IF already set nothing was
  held by it, and the console's `pushf ... popf` loop made every poll point ask (16p;
  `rearm_problems` checks both, plant `REARM_SET`). Asking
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
  real-mode start passes one poll point, with IF clear). Sync builds take 60h and 64h
  from the reference as input (every bit timed): the keys of gate 6's milestones.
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
  the last snapshot's two display pages (VGA bytes 0 and 7D00h, 240 lines of 82) and DAC
  equal to the reference's: the keys took the menus to the reference's screen. At
  m07-pilots 94 off-screen VGA bytes keep the attract flight's divergence and are
  reported. `make t-live386` runs m04-attract-external, m08-main-menu (enter, up, up,
  enter: the main menu of the pilot two up the list, 12 bytes as IRQ1; MEASURED) and
  m02-logo with `--boot-key enter`, a key posted at the entry: it reaches the BIOS's INT
  09h through the stub and the reflector, and the BDA's buffer must then hold its word
  alone (1C0Dh).
  `tests/host386_live_sabotage.py` (`make t-sab-live386`) catches ten plants: the IRQ 7
  handler's EOI ignored (m03-title), the divisor never given to the platform, a block's
  end never requesting IRQ 7, the DSP's blocks never reaching the platform, the retrace bit never set, `set_flags_word` not re-arming
  `G_IRQ` or re-arming it with IF already set, a byte in port 60h never requesting IRQ1 (m07-pilots), an E0-prefixed key's
  code wrong (m08-main-menu: up as down) and the BIOS's INT 09h buffering no key. The PIC's mask, IF at a poll
  point with an interrupt due and held IRQ0 periods are not exercised on the host and
  have no plant there.
- `tests/amiga_stop386.py` (`make t-amiga-stop386`): a runtime stop's hand-back on the
  68030 model. The test image's Shell argument `STOPAT` arms a stop at that field, which
  the next 3DAh read raises from the guest's context (`clock386.c`), as the dispatcher's
  stops are; the stop's log, `plat_exit`'s unwind and `Comanche::handBack` then run in
  full, and at the destructor every check of `restoreStatus` must hold (the vectors, the
  OS's view, Exec's vectors, DMA, interrupts, the LED filter), and the view shown must be
  Intuition's own while Intuition has a screen open, before the program returns to the
  Shell. Started by `amiga/run.sh`'s startup-sequence, the OS shows no view at the
  takeover; the boot shell's console window opens when the game's first output is written
  in an I/O window, and Intuition loads its view then (MEASURED). The hand-back loads the
  view the OS has at that point, not the takeover's, and with a view loaded since it turns
  bitplane and sprite DMA on, which graphics had off with no view (DMACONR 02D0h after
  the hand-back, MEASURED): either alone left copinit's grey background, the screen every
  stop and the exit left (owner, 2026-11-30). The test reads Intuition's view and DMACONR
  after the hand-back; `make t-sab-amiga-stop386` plants the takeover's view
  (`PLANT_HANDBACK_VIEW`) and the DMA as found (`PLANT_HANDBACK_DMA`) and must see each
  fail. A second run leaves `COMANCHE.EXE` out of the game directory (`debug.sh`'s
  `COM_DROP`): the loader's stop must be logged before any takeover and the program
  return 20 to the Shell. The loader runs inside `amiga_guest_call`, so its `plat_exit`
  has the private stack to unwind to; called before it (`PLANT_LOAD_OUTSIDE`), the stop
  unwound to no saved stack and crashed the machine (MEASURED: no return to the Shell).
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
  page (`vga_view`: the CRTC start, stride and rows) when its pixels, start, stride or
  rows changed (`vga_shown_changes`, live builds only) or the DAC did, at the first
  field that finds the change: the four planes interleave to a 320x240 chunky frame that
  `Comanche::present` converts (c2p) and queues, the DAC with it in the same update
  (`plat_palette` only sets the next present's palette). The page and the palette appear
  together, as on a VGA: the game draws the picture in the hidden page, writes the start
  and loads the whole DAC in the retrace it then waits for ((root, 17408h), 2C4B6h;
  the start written nowhere else, MEASURED in every milestone's port log), and a VGA
  latches the start at that retrace. The model latches it at the guest's 3DAh read of
  the retrace and at a mode set (`vga_status_at`), so a field between the start's write
  and the palette's load still shows the old page with the old palette. The game loads
  the DAC in one `rep outsb` that the field task may interrupt: a field that finds the
  DAC written since the field before waits a field (`vga_dac_settled`; after two such
  fields it shows anyway, so a palette that keeps changing is still shown).
  `tests/amiga_palette386.py` (`make t-amiga-palette386`) presses Enter in the attract
  demo's flight on the step 16 machine and records each palette the game loads (at the
  return sites of its DAC loads) with the page then shown, and each frame displayed from
  just before the key to the waiting pilot selector: every frame's palette must be one
  the game loaded whole, every frame showing a loaded palette's picture must have that
  palette, and the pilot selector's must be shown with it; every page change must be
  shown at the first field that finds it unless the DAC is being written (the fields
  that leave a changed page unshown, `amiga386_held`, all waiting for the DAC,
  `amiga386_held_dac`). `make t-sab-amiga-palette386` plants the palette shown after
  its pixels were (`PLANT_PALETTE_LATE`) and a page shown at every second field only
  (`PLANT_EVERY_OTHER_FIELD`). At most one new frame reaches the display a field:
  `Comanche::verticalBlank` shows one queued update, and a present replaces one still
  queued. Only the rows whose four plane spans
  differ from a shadow of the rows last shown are interleaved and converted, consecutive
  ones as one rectangle (step 16g); a row that wraps the 64K planes, the border rows past
  the picture when their colour changes, and every row after the guest opens are always
  converted (the SHADOW_FIRST plant, `make smoke-sabotage`). A row interleaves by longs,
  a 4x4 byte transpose of a long of each plane in registers (step 16n; its plant,
  TRANSPOSE, swaps two of the four chunky longs). The game's flips write start 0001h or
  7D01h (MEASURED). The screen is the game's 240 rows: its code writes CRTC 09h = 41h
  (each row scanned twice) over BIOS mode 12h's 480 lines and none of 06h, 07h, 10h or
  12h (MEASURED: the reference's port log), and the pages hold the picture in rows
  200–239 (the title's text, the terrain, the cockpit; MEASURED in the snapshots). The
  rows are the CRTC's (the vertical display end over the scan doubling); for a few
  instructions between the game's 256 colours, (root, 174B8h), and its row doubling,
  174EDh, they are mode 12h's 480, of which the screen shows the first 240, and rows a
  mode does not have show the overscan colour (attribute 11h). `tests/test_vga386.py`
  (`make t-vga386`) builds the model natively and gives it the game's mode set in the
  code's order with the reference's values: 480 rows after its 256 colours, then 240 at
  the 82-byte stride, a write to row 239 of either page a shown change and one to row 240
  not, mode 13h 200 rows, a flip shown at the next 3DAh read of the retrace and not at
  the start's write, the DAC settled a field after its last write or after two fields of
  writes; `make t-sab-vga386` plants changes below row 200 lost, the maximum scan line
  ignored, the start shown at its write and the DAC always settled. The window is PAL lines
  34h–123h, centred in the standard 256; NTSC lines 15h–104h, the first after the
  vertical blank to the field's last (INFERRED: the smoke runs PAL). The copper's first
  wait is 16 lines above it, so its moves (about 576, some 10 lines, DERIVED) load the
  palette before the first row. `tests/amiga_smoke386.py`
  captures each shown frame and passes on 100 live fields with no stop or exit, both
  copper lists opening a 240-line window, and one
  frame equal to the reference's m02-logo frame, every pixel of its 240 rows and every
  colour (MEASURED: the logo has 187 pixels of text in rows 231–238). The Amiga's keys go from `Input.cpp` (raw key to
  set 1 scan code at the vertical blank, PC typematic repeat) to `rt_key`
  (`amiga386_scan`). The Amiga has no F11, F12 or Insert: Del sends F11 and Help F12 (the
  right display's modes 4 and 5, (root, 1AEC5h)), and keypad '.' and 0 are the rudder, as
  the PC's keypad (the game drops Delete's E0 prefix: one key to it; owner 2026-11-30). The smoke presses Enter at field 100 through that path (the Shell
  argument `KEYAT`, not in a release image; the debugger's writes do not reach the model)
  and needs both events in the controller and both bytes taken as IRQ1 (MEASURED: the
  game leaves the logo for a still). It holds joystick A's button 1 for 5 fields from
  field 60 through `Input.cpp`'s joystick (`JOYAT`) and needs both changes passed to the
  gameport and the game's IRQ0 handler to count the press (its edge counter at (root,
  19E82h) is 1; MEASURED). It also needs the sound below to play, and the
  sprites blank: the game draws its own pointer, so sprite DMA stays off, but the OS turns
  it on in the I/O windows (DMACONR 038F before one, 03FF after, MEASURED), and pointers
  left where the OS had them showed moving garbage. `endIO` takes sprite DMA back and both
  copper lists load all eight `SPRxPT` with a cleared Chip RAM sprite ahead of the palette;
  at the end the smoke reads DMACONR and the lists back. `tests/amiga_smoke386_sabotage.py`
  plants the stride ignored, 200 rows shown, a 200-line window, the DAC cut to 5 bits, the guest returning at once, the keys
  never reaching the controller, three sound faults (below), sprite DMA left on, the
  sprite pointers left out, the joystick never reaching the gameport and the gameport's
  buttons lost.
- The Amiga's joystick (`Input.cpp`, step 14; [design](design.md), Input): port 2 at each
  vertical blank, digital by default (a joystick or a CD32 pad: fire button 1, pin 9
  button 2: the game's Normal Joystick; at rest each axis reads the centre of the shipped
  `COMANCHE.MNU`'s calibration, which the game loads at (root, 06F10h), and each direction
  the axis's end, full deflection through the game's clamp, so it flies without
  calibrating: `gameport386.c gameport_digital`, `tests/test_gameport386.py`), or analog with
  the `ANALOG` option (a Shell switch or the icon's tooltype): port 2's pot counters as
  joystick A's axes and port 1's Y counter as the throttle, for Flightstick w/Throttle;
  the game's own calibration (Control, Calibrate Joystick "J") takes the stick's range.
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
  - The music: AmigaXDev's shared DOS audio, vendored unedited in `src/audio`
    (`python3 -m amigaxdev.dosaudio sync`, checked by `dosaudio verify` in the build; its
    options in `src/platform/amiga/port_config.h`; owner's switch, 2026-12-11). Its
    re-hoster (`fm_paula.c`) turns the register file into commands for Paula's voices once
    a field in the field task: unison groups (one instrument on one note, its layers' power
    summed on one voice), feedback rendered at the chip's rate where it shows, the chip's
    tremolo and vibrato at the field's middle (`FM_FIELD_LFO`: the game sets BDh C0h, deep
    both, throughout; MEASURED over the four sound references), the loops 6 dB low
    (`FM_LEVEL_SHIFT` 6; owner, 2026-12-02). Its Paula backend (`paula_out.c`) plays every
    command one field after the field that made it (delay 1) and a key-on's restart at its
    published tick's time plus 2.5 fields. The driver keys notes on in the game's IRQ0
    (65.0 Hz, independent of the field). The live IRQ0 wrapper publishes the register
    file and key-on counters when the handler returns (`entry386.s rt_opl_irq0`,
    `devices386.c dev_opl_irq0_end`). Key-ons in that update share the posted PIT period
    at publication, and `Audio::service` reads the completed buffer. Writes outside
    IRQ0 publish directly, including initialization and stops. The live-host check
    (`tests/host386_live.py opl_problems`) verifies the partial, complete and stopped
    states and the common timestamp. On the 68040 model every write of the opening
    chord belonged to one IRQ0 callback, whose first key-on through the last retune
    took 67 ms in the traced run (MEASURED). In two 68040 runs after the change, Paula's
    first music start enabled all four voices together at the completed pitches, and
    the opening tune's eleven paired key-ons were each seen in one snapshot (MEASURED).
    The CIA tick calls
    `po_tick` before posting (`clock386.c`, `Audio.cpp
    amiga_audio_tick`); the vertical blank `po_vblank`; three copper interrupts a field, at
    its quarters, `po_step` (`Comanche.cpp`), without which a restart came up to 180 lines
    after its time (the 65 Hz tick is slower than a quarter field). Delay 0 left one restart
    in smoke late, 1 none (MEASURED). No quarter-field steps (owner, 2026-12-11): on the
    68030 model they cost about 4% of the demo flight and 13% of the title, against about
    2.5% and none without them (`tools/perf_meter.py`, four runs an arm, AmigaXDev
    `b69a0f3`). `make t-fm` (`tools/fm_gate.py`) runs AmigaXDev's `fm-check` on the sound
    references against Nuked OPL, a voice against the channels it plays: pitch within 10
    cents on 99% of checks, level within 3 dB on 95% of fields, but for two known exceptions
    (owner, 2026-12-11) with floors under their measured levels: m02 89.0% (the game retunes
    channel 6 from block 7 to 2 within a field, which a renderer of each field's end state
    cannot reproduce) and m04 91.0% (a unison pair on a feedback-7 patch, whose chaotic
    feedback the chip plays 1.6–4 dB apart). MEASURED at `b7e3412` (level; pitch): m02
    89.5%, 27 of 27; m04 91.4%, 158 of 158; m06 96.8%, 794 of 794; m11 95.6%, 141 of 141.
    `make t-sab-fm` plants a pitch and a level fault. The re-hoster's own unit tests run in
    AmigaXDev's checks.
  - The digital channels (open work 16o; owner, 2026-12-01, [design](design.md)): no
    software mixing. The game's driver mixes three channels (root, 06AB0h), each a
    sample's base and end, a 16.16 position and step, a patched shift and a queued next
    sample (its play at (root, 0673Ah), its queue at (root, 06806h), its ends at
    (root, 06A50h, 06BB0h, 06C10h); DERIVED from the code). Its samples live in three
    banks (the dwords at DS:19F28h, 19F2Ch, 19F30h; MEASURED in the reference snapshots:
    in flight SND1, SPEAK1 and SPEAK0, 287,113 bytes). `src/platform/amiga/pcm386.c`
    copies a bank to a 320 KiB Chip pool at the first play from it, each sample signed
    from a long-aligned address a longword at a time. The copy caches each sample's
    mean square signed-byte power and audible length from the guest bytes in Fast RAM.
    The length ends at the last 256-byte window within 30 dB of the loudest window in
    the sample after removing DC. A partial final window is normalized by its length.
    The bank goes into the pool's first gap that holds it (when none does, the copies of banks the tables no longer point to are
    dropped first, and the whole pool only when that is not enough), and copies it again
    at its next play after a file opens (the game decodes a bank's file into it with its
    own code after the open, never by a DOS read into it, MEASURED, open work 16s); a
    sample in no bank stops. `tests/amiga_pcm386.py` (`make t-amiga-pcm386`) checks the copies at each play
    through the demo's start, on a build that compares every played sample's Chip bytes
    with its guest bytes. At each DSP block (`plat_sb_block`, before the handler calls
    the mixer) it reads the channels, and `src/platform/amiga/pcm_paula.c` compares them
    with the state the mixer's last call left, advanced by a block's samples: a channel
    that plays otherwise (a play) restarts its voice from the sample's copy at the
    position, at the period of its step and the volume of its shift (32 >> shift); a
    changed queued sample is latched as the voice's loop, which Paula takes at the
    sample's end (a direct change of the next step counts, the rotor's pitch at
    (root, 1A892h)); a silent channel gives its voice back. Once a field the voices the
    channels hold are fm_voice commands, at most two distinct samples, preferring voices
    3 and 2 (`FM_RESERVE`, as X-Wing's effects). Rank by the cached mean square times
    the square of the channel's Paula volume (32 >> shift); keep existing voices on a
    tie. A newer instance of the same sample takes and restarts its existing voice,
    suppressing the older instance until its next play or a different queued sample.
    A displaced channel's segment and queue still advance: the rotor yields to louder
    samples and returns at its current position; an expired one-shot cannot return.
    When a one-shot queues silence, its Paula reservation ends at the cached audible
    length rounded up by its playback period to a field, plus one field for DMA timing.
    If a play starts partway into a sample, the cutoff is relative to that position.
    The driver and the virtual segment retain the full duration. A successor queued
    before the cutoff latches as usual. A successor queued after the cutoff takes a
    voice at the full end of the original segment, rounded up to the next field.
    Replays use their own cutoff and loops keep their normal timing
    (owner's allocation rules, 2026-12-16).
    The speaker off silences them; the hand-back clears them. A
    departure from the original's output: no echo ring or output table, each channel at
    the mix's half scale. In live builds the mixer's twin no longer mixes: it skips to
    the samples in which a channel ends and mixes only those, the channels' state leaving
    as the original's (`src/hle386/mixer.s` `mx_skip`; `tests/hle386.py --live`, all of
    its exits, the output half and the ring excepted; its plant leaves the ring count
    behind). `make t-pcm` runs the channels' logic on the host: on a synthetic driver
    against a model of Paula and the field task (a loop, a one-shot, a queue, a replay,
    three channels competing by loudness and shift for two voices, the rotor yielding
    and returning, repeated samples sharing and restarting one voice, a clear; PAL and
    NTSC), and on the driver's calls recorded in the host
    lockstep of m04-attract-external and m05-attract-cockpit (111 and 198 blocks: each
    play a start, each queue a latch). The host cases also check quiet-tail release,
    later bursts, partial starts and successor timing. `make t-sab-pcm` plants 15
    faults. The Chip check compares cached power and cutoff with the guest bytes
    and plants a wrong value for each. `make t-pcm-battle` counts the sample
    reservations and music voices field by field on the mission/rockets route and
    requires a quiet tail to give back a voice early
    ([feasibility](feasibility.md#digital-samples-and-music-step-14)).
  - Sound during disk I/O (after X-Wing's 00183a9): each dos.library call runs in an I/O
    window, which hands the VERTB and SOFTINT vectors back to Exec (`Comanche.cpp`
    beginIO). The window's vertical blank server counts the field, runs
    `Audio::verticalBlank` and causes a software interrupt for `Audio::service`, so Paula
    gets each field's commands as outside a window: no mute, and no latched loop (a
    channel's sample, a note's attack) repeated to the window's end. The game stands still
    in the window (its IRQ0 and IRQ 7 wait for its next poll point), so the OPL registers
    and the channels' blocks do too. Windows are fewer because reads go through a 32 KiB
    read-ahead per handle (`src/platform/amiga/file_buffer.c`, X-Wing's): the game reads
    8 KiB at a time (MEASURED: 253 of the 291 DOS reads to m10-mission-start in its map
    run are 2000h bytes; 11 are 64,000, read straight into the guest's memory), so a load
    opens a window every fourth read. The size is the knee of X-Wing's read-ahead sweep over
    the map runs' own file calls (MEASURED, I/O windows for reads to m10-mission-start:
    291 unbuffered, 270 at 8 KiB, 148 at 16, 89 at 32, 60 at 64; owner, 2026-12-03; X-Wing
    chose 8 KiB for its 512-byte reads). A read or seek inside the buffered span runs with
    no window, and so does a read at the file's end once a raw read came back short; a
    seek outside the span, the roster's creation and its writes drop the buffers and that
    mark, so DOS's results stay those of the unbuffered calls. A window that closes with
    its sound interrupt caused but not dispatched takes it off Exec's queue (`endIO`), or
    the next window's `Cause` would link it twice. `make t-file-buffer` checks the
    read-ahead against a memory file with dos.library's semantics (a 512-byte stream in 4
    raw reads, not 196; reads past the end after a buffered and a direct read, with no raw
    call; seeks at the buffer's edges and past the file's ends; large reads; writes; a
    file grown through another handle; a failed refill; 20,000 random operations), and
    `make t-sab-file-buffer` plants sixteen faults.
  - On the 68030 model `make smoke` needs OPL key-ons, at least 100 re-hoster fields and
    FM restarts, and at least two DSP blocks read, a channel's voice started and a bank
    copied (MEASURED, Enter at field 700 in the title's flight: 127 key-ons, 842 re-hoster
    fields, 74 restarts; 69 blocks, 1 voice start, 1 voice given back, 1 bank copied), and
    the backend's key-on restarts on their time, none late, the latest within a quarter
    field, and two quarter-field interrupts a field or more (`po_stats`; MEASURED: 63 on
    their time, 0 late, the latest 0 lines after it, 2,536 interrupts in 850 fields). A
    counter the linker dropped (a planted image's dead code) reads as 0. Its plants: the
    key-ons never counted, the field task never running the re-hoster, no tick kept (each
    restart at the vertical blank), no copper interrupts, the channels never read at a
    block.
    `tests/amiga_smoke386_sabotage.py NAME...` runs only the named plants. The sound is not compared with the reference's output on the Amiga.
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
  the registers, 4 MiB of RAM, the VGA planes and the DAC. `make t-host386` runs every
  milestone, m01-boot to m26-credits, each from the entry, `JOBS` at a time (gates 5
  and 6; the longest, m06-attract-second and m15-weapons, about 210 s each, MEASURED). In
  the keyed milestones (m07–m26) the keys are the reference's IRQ1s and 60h reads, and in
  m13-joystick and m14-flightstick the joystick is its 201h reads. The reference counts the
  first snapshot after the keys from the last key's release, which the replay cannot see:
  the run counts from the release's IRQ1 (`replay386.c`'s interrupt cursor) and compares
  at each of the last 9 counts; the later snapshots count exactly from the first.
  `tests/host386_sabotage.py` (`make t-sab-host386`) builds 27 planted runtimes (among
  them the loader's four, the device models' five, every 60h byte read as a break, joystick A's X one-shot
  ended in every 201h byte, and a file write a byte short with its count still reported,
  which only the file comparison sees, and on the exit to DOS: the 4Ch taken for a stop,
  the print's console frame left out, mode 3's rows left at 12h's, the XMS local enable
  lost) and
  plants the harness twice (the loader's read watch, a key count from the make code), and
  needs each caught on its milestone.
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

