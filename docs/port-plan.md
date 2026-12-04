# Port plan (proposed)

This is the proposed route from the owner's floppies to an Amiga release, and the rules
that keep it short in calendar time. The approach, the donor, the target and the other
owner decisions are still open ([design](design.md)). Step 5 brings them to the owner in
one round, with the evidence. [Open work](open-work.md) is the queue; this page explains
the order.

The method comes from the shared docs (`~/.local/share/amiga/docs/`):
- the porting playbook (`playbooks/new-port-playbook.md`);
- `reference/dos-reference.md`;
- `reference/x86-real-mode.md`;
- `reference/validation-harness.md`.

Facts about the sibling ports are theirs until re-derived here. They were read at the
commits in `manifest/references.tsv`.

## What Comanche is, at first look

Steps 1–4 measured most of this: the [source inventory](source-inventory.md) has the
disks, unpack and census, and [feasibility](feasibility.md) has the runs. What only the
code or the third-party `READ.ME` suggests stays INFERRED until the image proof of step 7
confirms it. Addresses are `(root, offset)` in the unpacked load image, normalised to load
segment 0.

| Topic | First look | Consequence |
|---|---|---|
| Installer | `INSTALL.BAT` runs `COPYR.EXE` (an LZEXE-packed hard-disk install program). It then joins `OVERKILL.000`–`.002` (disks 3, 2, 1) into an LHA 2.x self-extracting archive, runs it, deletes it and runs `SOUNDSET`. No file name repeats across the disks. | One scripted install. A union A: may need no disk swaps (`dos-reference.md`). |
| Program | 92 files. One executable, `COMANCHE.EXE`, LZEXE 0.91-packed, unpacking to a 387,591-byte image (from about 30000h it is zero-filled). No overlays and no driver files. `SOUNDSET.EXE` writes the 10-byte `COMANCHE.CFG`. | No overlay manager or driver loader to model; the map has one module. |
| CPU mode | A 16-bit real-mode stub at (root, 0000h–17FFh) builds a GDT and a 256-gate IDT, and calls into protected mode through thunks: `lgdt`, `cr0.PE`, far jump, back. Its descriptor builder at (root, 1507h) is called from (root, 0B21h–0B93h). It sets up a 32-bit code selector 20h and flat 4 GB data selectors 08h, 30h and 38h at paragraph 180h, plus a 64 KB window at A0000h. The protected-mode entry at (root, 2D38h) is 32-bit code: it loads the flat selectors and computes linear VGA and text addresses. The interrupt gates at (root, 0070h) are 32-bit (type 8Eh) and lead to a reflector. | **A home-grown DOS extender.** The game proper is 32-bit protected-mode code; real mode does DOS and BIOS through thunks. None of the inherited translators decodes this. |
| Memory | MEASURED: the game allocates all free XMS (3,008 KB on a 4 MB machine) and all free conventional memory; a 3 MB machine exits to DOS. No EMS. | An XMS service (no donor has one) and a flat linear guest memory above 1 MB. |
| Video | `READ.ME`: "100% VGA hardware compatible"; menus show stripes when a fast machine misses I/O commands. | Heavy port I/O in the menus. AGA for 256 colours. The voxel renderer draws by columns. |
| Sound | `SOUNDSET` offers MT-32/LAPC-1, Sound Blaster, AdLib and PC speaker music, Sound Blaster digital audio, and port, IRQ and DMA choices. Speech and effects are `.RLE` files; music is `.MS3`. | AdLib music goes to SWOTL's OPL→Paula re-hoster. Sound Blaster digital goes to WC2's DSP/DMA/IRQ model plus new Paula playback. |
| Detail | `LOW`, `MEDIUM` and `HIGH.DTL`. | A detail setting is a fair lever for slower CPUs, chosen by the owner. |
| Workload | MEASURED: with no input the game loops through the logo, the title and attract flights. A flight frame is 0.79–0.92 M cycles of CPU-bound work, limited only by a retrace wait. | Input-free, deterministic flight milestones and the speed workload. The frame cost decides the CPU (step 5). |

## Consequences for the approach

The design's proposal (X-Wing's translator as it is) holds only for 16-bit code. The
census triggers its fallback: the approach goes back to the owner.

The proposal for step 5 is to keep offline translation, adding a front end for the
386 forms in the real-mode stub and for the 32-bit protected-mode code:
- **No donor translator runs as it is.** Each one raises on 0Fh and on the 66h/67h
  prefixes.
- **Flat 32-bit code may suit a 68020 better than segmented 16-bit code** (DERIVED from
  the instruction sets, unmeasured):
  - 32-bit registers map one-to-one onto data registers;
  - x86 byte and word writes keep the upper bits, as 68k `.b`/`.w` writes to a data
    register do;
  - flat addressing has no segment arithmetic in the hot code.
- **The extender becomes runtime services, keyed by surface item:**
  - the thunks, the GDT and IDT setup, the PM↔RM switches and the interrupt reflector;
  - each with the register and memory state the reference shows after it as its oracle.
- **Unicorn gets easier.** `UC_MODE_32` with a flat GDT is Unicorn's main mode. The 16-bit
  stub keeps the donors' `UC_MODE_16` oracle.
- **The memory contract must be re-decided, not copied.** The donors' byte-reversed RAM
  works for any access width. But a reversed flat address `K − (base + index·scale +
  disp)` does not fit 68k addressing modes. Little-endian RAM needs no swap for byte data
  (the voxel maps are bytes), but costs one `ror.w` per word and three instructions per
  long. Step 5 settles this from a measurement, before mass generation. Changing a
  contract later is the most expensive rework the siblings had (SWOTL days 8–10).

Measured elsewhere, so DERIVED for Comanche:
- translated code is 4–8× slower than a 12,000-cycle DOSBox-X;
- about 50 cycles of a 68030 per x86 instruction;
- the target can be priced only after the frame-limiter probe on this game.

On the 50-cycle figure, a 50 MHz 68030 runs roughly 1 M x86 instructions a second,
several times below the 386 the game asks for. So the CPU decision waits for steps 4 and
12, not a guess: WC2 chose its CPU before measuring and came out 2.2× over budget.

## How this port stays fast

Every sibling lost days to the same few things. Each rule below names that evidence and
the mechanism this port uses from day one. They change how much is run, never what a
check accepts: every selected check, oracle, tolerance and planted defect stays.

| # | Rule | Sibling evidence | Mechanism here |
|---|---|---|---|
| F1 | **Freeze what forces re-recording before recording.** No host reference is recorded until the sync set is final. | X-Wing re-recorded its host references 7 times, each time because the poll points changed (last at `746afde`). WC2 did 5 re-records in 6 days while its sync set grew 140→385. SWOTL re-recorded all 94 references 3 times in two days (irq-plan I8–I10). | The sync set comes from the static map: every loop head of classified code, plus the mode-switch and reflector sites, so traces found later do not change it. It is frozen at the P2 exit and fingerprinted (`polls=`). A deliberate change is batched with others and re-records once. |
| F2 | **Resume, don't replay.** | X-Wing `a570445`: m12 took 5,288 s from boot and 125 s resumed. "The replay of the menus is the cost." | Resumable lockstep from saved states is imported in P0. Each milestone resumes from its predecessor's verified state; a change reruns from the first affected milestone. |
| F3 | **Import the newest harness fixes, not the oldest copy.** | WC2 `e3f0f07`: memory hooks in C halved lockstep time (Python hooks were 70% of it). X-Wing `1d947ed` (gen-fresh): image checks went from minutes to 0.6 s. WC2 `dfd3db4`: replay rows as streams after 130 MB overflowed a 32 MB board. | P0 takes X-Wing at its pinned HEAD and checks WC2's later fixes into the import, logged in `docs/upstream.md`. |
| F4 | **A result stands until its inputs change, mechanically.** | The rule existed ("green results for unchanged inputs stand"), but was applied by hand. X-Wing's effect capture plants took 4,505–4,802 s each until moved to a saved result. | A result ledger: every expensive check and its sabotage twin writes `tmp/results/NAME.ok` with the SHA-256 of all its inputs (generator, annotations, runtime, reference, emulator tree, tool versions). A rerun with the same key prints the stored result. `make affected` lists the checks whose keys changed. Generalised from X-Wing's resume fingerprints (`tests/host_resume.py`). |
| F5 | **Fail fast and bound every run by its measured cost.** | WC2's failing runs ran to their limits: 14,000–40,000 s against a 20,000 s ceiling; one smoke ran 9 h. X-Wing's m14 timed out under thermal sleep and was killed for memory (6 GB of REP slices). | Each run's limit is 2× the CPU time of its last recorded pass from the ledger, and a run whose CPU time stops growing is stopped: wall-clock time never fails a check, since the machine's load is not the check's cost (owner, 2026-11-25; `tools/ledger.py`). A progress watchdog stops a run whose guest instruction count stalls. Lockstep stops at the first difference. Long jobs run under `caffeinate -i`, with a memory cap. The cheapest selected check runs first. |
| F6 | **Input-free workloads first, then scripted routes keyed to the game's own counters, chosen by coverage.** | WC2's scripted menu input took Create in 7 of 12 runs (open-work 23). X-Wing's 15k and 60k cycle runs never reached the flight: visit counts do not transfer. | The attract demos are the first flight milestones and the speed workload. Input is keyed to visit counts of the game's frame counter and keyboard poll, which reproduce exactly (MEASURED: eighteen milestones, menus, keys, joystick and gameplay in flight, pins equal across runs). Gameplay milestones are scripted where the map's coverage (`tools/route_gain.py`) shows code no milestone runs: each is kept for the starts and indirect sites it adds. A recorder of the owner's play (`make dos-record`) is built only if a path cannot be scripted (owner, 2026-11-29). The cycle setting is chosen once in step 3. |
| F7 | **Measure, then decide, in one owner round.** | WC2 set a 68030 minimum before any probe; the target profile then estimated 148 ms per flight frame on a 68030/50, 2.2× over. | Step 4 measures the frame split, memory, devices and protection. Step 5 puts every decision to the owner at once, each with a recommended default, so one reply settles them. |
| F8 | **Whole-game gates at phase exits, releases and whole-program contract changes only.** | SWOTL took 65–85 min per `make gates` and reported 58 full gate runs before it scoped them on day 20 (`d4d254e`). WC2's `make test` took 20 m 34 s, `test-sabotage` 1 h 06 m, m6 lockstep 6,462 s. | AGENTS.md "Validation scope" from day one. Per-commit checks are the dependency-scoped ones the ledger selects. Whole-game runs go in the background, at most one per phase exit unless a memory, flag, control-flow or interrupt contract changes. |
| F9 | **Speed work only from a profile, priced above noise first.** | SWOTL spent 42% of its commits on speed. Its first round (T1–T15) was mostly rejected: the steps were priced at 0.0007–0.07% of a frame, under ±0.7% layout noise. | The cost meter comes with the first slice. A speed step is written only if its profile price is at least 2× the measured noise. The worst scene and the worst sound effect are priced before any step. |
| F10 | **Don't build what a sibling has; take less than a sibling has.** | DOS INT 21h AH=2Fh was built twice (X-Wing `002ff01`, WC2 `737004c`). WC2 imported 45,031 lines in one hour. | Check the three siblings (and their newer commits) before building any piece. Leave out what Comanche lacks: the VROOMM and overlay models, driver mapping, EMS and the protection screens unless step 4 finds them. |
| F11 | **Use the calendar in parallel.** | X-Wing ran 6 references at a time. WC2's G1–G3 landed within 3 h because the work was batched. | The emulator builds while the disks are inventoried. Generation, references and whole-game runs go to the background while the next item proceeds. Independent long verifications are batched into one run (SWOTL's ECS plan). |

## Steps

Calendar estimates come from the siblings: X-Wing went from P0 to whole-game lockstep in
11 days and to an alpha in 24; SWOTL reached 1.0 on day 32. They are INFERRED and are
corrected at each phase exit. A step is done when its acceptance check passes, not when
its estimate runs out.

| # | Step | Copies from | Acceptance | Estimate |
|---|---|---|---|---|
| 1 | **Inventory without running.** FAT12 listing and per-file SHA-256 of the three images. Join the volumes and extract the LHA archive (`lhasa`, cross-checked with `7zz`); hash the 92 files. MZ headers. An independent LZEXE unpack (the decompressor stub run under Unicorn to its far `jmp`) against `tools/unlzexe.py`. Recursive-descent opcode census of the stub (16-bit) and the protected-mode segment (32-bit), seeded from the entry, the thunk targets and the IDT gates. | X-Wing `tools/census.py`, `tools/sweep.py` | `make inspect` reproduces all of it. `docs/source-inventory.md` records it with evidence classes. | 1 day; overlaps step 2 |
| 2 | **Scripted reference DOSBox-X**, built in the background. Its trace and snapshot normalisation must handle protected mode: map a linear EIP through the GDT base to `(module, offset)`. | X-Wing `tools/build_dosbox_x.sh`, `tools/dosbox_x.py`, its 16 generic patches (not `game`, not `bypass`), renamed `COM_` | `make dos-emulator` builds it. The tree check fails on a planted source edit and on a stale binary. A protected-mode trace of the entry maps to `(root, 2D38h)`. | 1 day; build in background |
| 3 | **Install, configure, play.** The original `INSTALL.BAT` and `COPYR` from fresh copies, then `SOUNDSET` as a separate configure step, on the reference machine: 386 normal core at one fixed cycle setting, XMS on, EMS off, SB at 220h/IRQ 7/DMA 1 with AdLib. The cycle setting is fixed here for the rest of the project. | X-Wing `tools/dos_reference.py`, `tools/dos/*.script` | `make dos-install` prints INSTALL PASS from a positive marker. The tree equals `manifest/dos-installed.sha256` twice over; `COMANCHE.CFG` is pinned in `manifest/dos-configured.sha256`; the negative control fails. `make dos-play` opens the game. | 1 day |
| 4 | **Measure.** The frame-limiter probe on an attract flight and on the first mission, at N and 2N cycles. The XMS calls (`svc`) and conventional memory. The devices actually driven. Any copy-protection screen. The argument parser's switches. Then a contract experiment: one representative hot loop from the census, lowered both ways (reversed and little-endian RAM), timed on the 68030 and 68060 models. It is a throwaway measurement in `tmp/`, never shipped. | WC2 `tools/frame_time.py`; SWOTL `docs/perf-method.md` | `docs/feasibility.md` holds the split, the memory figures, the device list and the contract timings, with evidence classes. | 1 day |
| 5 | **Owner decision round.** Approach (offline translation with a 386/32-bit front end), donor and commit, memory contract, CPU minimum and recommendation, chipset, memory, sound devices, copy-protection handling, validation policy (F1–F11), alpha scope. | — | The owner's choices are in `docs/design.md`. | owner's reply |
| 6 | **P0 import**, as one commit. Translator, runtime, harness and tests at the donor's pinned commit, plus WC2's later fixes (F3). Mechanical `COM_` rename. Empty annotation tables. Drop the overlay, driver, EMS and protection modules. Translator rules into AGENTS.md. `docs/phases.md` and `docs/translator-design.md` with each decision marked kept or changed. `docs/upstream.md` started. The result ledger (F4) and the bounded runner (F5). | X-Wing at its pinned HEAD; WC2 `e3f0f07`, `dfd3db4`, `d8c9860` where X-Wing lacks them | `make test` and `make test-sabotage` pass on the synthetic corpora. An empty Amiga build boots and quits under `amiga/run.sh`. A ledger hit skips a rerun; a changed input does not. | 1 day |
| 7 | **P1 reference loop.** Boot → title → menu → attract flights → mission start, each a named milestone by guest state. The image proof covers the LZEXE unpack and the protected-mode segment. | X-Wing `tools/reference.py`, `tools/load_image.py` | Gate 1 of `docs/phases.md`: two invocations give identical RAM, VRAM and DAC pins; the image proof holds. | 1 day |
| 8 | **P2 static and live map.** The stub, the 32-bit segment, the thunks and reflector, the IDT handlers (timer, keyboard, SB IRQ), ports (VGA, PIT, PIC, keyboard, gameport, OPL, SB), XMS and A20, code writes (the gate stubs look self-patched). The sync set is derived and frozen (F1). | X-Wing `tools/sweep.py`, `surface.py`, `code_writes.py`, `seeds.py` | Gate 2: static map and traces agree, 0 unclassified executed bytes. The sync-set fingerprint is recorded. | 2 days |
| 9 | **P3 x86 semantics** for the opcodes the census found: 66h/67h, 0Fh forms, FS/GS, SIB, 32-bit operand forms, 32-bit default mode. | X-Wing `translator/decode.py`, `sem.py`, `tests/x86_diff` | Gate 3: every opcode present is clean in the Unicorn differential (`UC_MODE_16` for the stub, `UC_MODE_32` for the segment), each with planted defects. | 2–3 days |
| 10 | **P4 68020 backend** under the step 5 contract. Flat addressing, 32-bit registers, virtual flags. | X-Wing `translator/lower.py`, `emit.py`, `tests/m68k_*` | Gate 4: blocks match on the host 68k core; the audits pass. | 2–3 days |
| 11 | **P5 vertical slice.** An attract-flight frame from generated code on the target model, replaying the reference. IRQ0 taken at the poll points (owner, 2026-11-20; [design](design.md)). The extender services. | X-Wing `tests/host_run.py`, `amiga_replay`, `irq_monitor` | Gate 5: RAM and frame match the reference at the named point. | 2–3 days |
| 12 | **First target profile and CPU check.** First an image that runs without the reference (owner, 2026-11-21): a DOS loader checked against the unpacked entry, live port models, IRQ0 from the CIA tick at the poll points, the A1200 image and smoke on the 386 runtime, X-Wing's back end retired. Then split runtime, generated code, c2p and interrupts with the cost meter. | SWOTL `tools/cost_meter.py`; WC2 `amiga/perf_slice.gdb` | `docs/feasibility.md` gets the measured target figure. If it contradicts step 5, the CPU row goes back to the owner now, not after the whole game. | 3–5 days (the live image), ½ day (the profile) |
| 13 | **P6 whole game** over all milestones, including the gameplay milestones chosen by coverage (F6), resumable (F2) once a milestone's run makes it pay. | the imported harness | Gate 6: lockstep clean, 0 unclassified. | 5–7 days |
| 14 | **P7 platform** (alongside 13). AGA display presented at the game's frame boundary. Keyboard, joystick with throttle, mouse if used. AdLib music on the OPL→Paula re-hoster with effects prerendered. SB digital speech and effects on Paula. | SWOTL `fm_paula.c` (or AmigaXDev's shared copy once it exists) and the Nuked OPL checker; WC2 SB model | Per-surface checks against reference events (`docs/sfx-events.md`); frames equal at milestones. | 4–5 days, parallel |
| 15 | **P9 package for an alpha.** KickEmu slave, Installer 43 script, and a native helper that reads the user's three images (FAT12), joins the volumes and extracts the lh5 members, then validates the hashes. Release audits. | X-Wing and SWOTL release tools; X-Wing `tools/install-data/` and `tools/hunk_relocs.py` | The native-port release checks: extraction hashes, real Installer run, WHDLoad run, independent archive audit. | 2 days |
| 16 | **P8 speed**, budgeted by the owner after the alpha unless step 12 shows the game unplayable on the chosen CPU. Asynchronous IRQ0 at x86 instruction boundaries belongs here, only if step 12 prices the poll checks (owner, 2026-11-20). The voxel column loop is the expected first item: a generator improvement, or a native twin in the HLE table with its oracle, chosen from the profile. | SWOTL `docs/speed-plan.md` (§10 dead ends), `docs/perf-method.md` | Matched-workload A/B on the attract flights and one mission, with the worst frame, per F9. | owner-set |
| 17 | **The update executable**, after 0.4 (owner, 2026-12-04; [design](design.md)): the port rebased on `C1.EXE` from `Cmom3h.zip` over the 1992 data, [below](#step-17-the-update-executable). | this port's own steps 1–16 | The 1992 build's gates again on the new build, with milestones for Haze, Reflections and Top Speed Lock. | 4–7 weeks (INFERRED) |

The critical path is 1 → 3 → 4 → 5 → 6 → … → 13 → 15, about three weeks to an alpha
after the owner's step 5 reply (INFERRED). The owner's reply time is the one wait no
rule removes: step 5 is designed to need one reply.

## Step 17: the update executable

What `Cmom3h.zip` holds (MEASURED, 2026-12-04, the archive's members and `C1.EXE` decrypted
by its own stub's loop, whose stored checksum matched):
- `C1.EXE` is the game: a later build (serial `CMO-M3H-104`, (c) 1994; the member is dated
  1996-12-10), its 32-bit program encrypted behind Doug Huffman's DOS extender (DPMI, VCPI
  or XMS, with virtual memory), not the 1992 build's own extender. Its menus add Haze,
  Reflections and Top Speed Lock (Detail) and the ThrustMaster WCS Mark I and rotor pedals
  (Control). The archive's `COMANCHE.EXE` and `C.EXE` are a Windows launcher.
- `COMANCHE.MNU` is version 1004 (44 bytes; the 1992 one is 1003, 35 bytes). `SOUNDSET.EXE`
  is new, and the update's notes ask for it to be run first. `TANIM.SND` is new.
- `C1.EXE` names `HANGER.DTA`, `TITLE.KDV`, `HANGER.KDV`, `TANIM.KDV`, `M_CANYON.RLE` and
  `COMANCHE.CDR`, which the floppies do not hold.
- Top Speed Lock (DERIVED, the decrypted code): the IRQ0 handler counts ticks (65.0 Hz,
  divisor 47B4h, as in the 1992 build); with the lock on (the menu's default mark), the
  flight loop waits whole retraces until 4 ticks have passed since the last flip, then
  flips and clears the count: at most 16.25 frames a second. Motion stays per frame: the
  ticks-per-frame copy the flip keeps is never read. It needs no port code: the IRQ0 and
  the retrace are the runtime's models already.

The steps, each with the 1992 build's acceptance checks:
- **a. Probe**, under the pinned DOSBox-X, before any port code: the floppies installed,
  the update over them, its `SOUNDSET`, then `C1.EXE` to flight and a mission. It records
  the files opened (and what the game does without the CD files), the extender's mode
  (raw/XMS, VCPI or DPMI; paging or not), the interrupts, ports and extender calls, and
  the frame's work with Haze and Reflections on and off. If it cannot run from the floppy
  data, the step stops and goes back to the owner.
- **b. Inputs:** `C1.EXE`, `COMANCHE.MNU` and `TANIM.SND` pinned by SHA-256 in `manifest/`
  (the archive is a later repackaging; other copies may come in other containers); a
  decryptor (`tools/`) beside `unlzexe.py`, checked against the stub run under Unicorn;
  the [source inventory](source-inventory.md) extended.
- **c. Reference:** `dos-install` and `dos-configure` with the update; the DOSBox-X patches'
  executable names; m01–m26 recorded again (the menu routes change with the new entries)
  and milestones added for Haze, Reflections and Top Speed Lock.
- **d. Map:** the static map, sync set, annotations and symbols derived again for the new
  image; the extender mapped.
- **e. The extender**, an owner decision after the probe: the runtime as the extender
  (the loader decrypting natively as an `annotations/hle.csv` row, like the LZEXE stub,
  with the reference's memory after the decryption as its oracle; the extender's services
  the game calls implemented; DOS services as now) is recommended over translating the
  stub (paging and VCPI, which the runtime does not model).
- **f. Translator and runtime:** the opcode census and coverage on the new code; the device
  models' tests again; the new joystick types and any sound driver change.
- **g. Native twins:** the `annotations/hle.csv` routines found again in the new code, in
  profile order (F9). Haze and Reflections likely change the terrain and sky renderers
  (INFERRED), so the terrain twin is the largest risk to speed.
- **h. Whole game and speed:** the lockstep, the live runs and smoke on the new milestones;
  step 16's translator, runtime and display gains carry over, its address-bound ones
  (the twins, 16p, 16r-16w) are redone, and the meter takes a new baseline.
- **i. Install and release:** `ComancheInstallData` takes the update as well (its archive
  or the extracted files; deflate if the archive), installs `C1.EXE`, the 1004
  `COMANCHE.MNU`, `TANIM.SND` and a configuration in the new format, and skips the Windows
  files; the image loads `C1.EXE`; the release audit adds `C1.EXE` and its decrypted image;
  the slave's memory is checked again; README, ReadMe and `Install` updated.

Unchanged: the DOSBox-X build, the decoder and its Unicorn tests, the 68020 back end, the
ledger, the meter and profiler, the Amiga display, sound and input, the release and
publish tools and the slave's frame.

## Running the original

The siblings' conveniences, available from step 3 on:

| Command | Does |
|---|---|
| `make dos-play` | A window on a fresh copy of the configured install: sound on, the reference machine, the pinned DOS date. `CYCLES=` and `SOUND=adlib\|sb\|none` override. |
| `make dos-shell` | The same machine at a DOS prompt in `C:\COMANCHE`, to run `SOUNDSET` or the game with switches by hand. |
| `make dos-run RUN=… ARGS=…` | One headless, traced run with snapshots. |
| `make dos-reference` | All milestones, in parallel, against their pins. |

## What the earlier ports have

Read at the commits in `manifest/references.tsv`.

| Port | State | Take from it |
|---|---|---|
| X-Wing | Whole-game lockstep over 20 milestones (`746afde`), music and effects on Paula, 0.1 alpha packaged 24 days after its first commit | Translator (9,431 lines; 8086 and 80186), runtime, harness (`tests/`, 11,502 lines), resumable lockstep, gen-fresh, the scripted DOSBox-X with tree check and 16 generic patches, install scripts, milestones and image proof, census and sweep, release tools, `tools/hunk_relocs.py` |
| Wing Commander 2 | Whole-game lockstep m1–m6 (`d6c908d`), alpha packaging in progress, silent on the Amiga | C memory hooks (`e3f0f07`), stream replay rows (`dfd3db4`), the Sound Blaster DSP/DMA/IRQ 7 model (`d8c9860`), the feasibility probe and target profile (`03922b2`), the import log format (`docs/upstream.md`) |
| Secret Weapons of the Luftwaffe | Released 1.2 (OCS/ECS added in 1.1); in-game flight 255 ms a frame on a 68020 | The OPL→Paula re-hoster and its Nuked OPL checkers, prerendered FM effects, WHDLoad and Installer 43 release tooling, the cost meter, the speed method and its measured dead ends, the dependency-scoped validation rule (`d4d254e`) |

## Risks, each with its earliest test

| Risk | Earliest test |
|---|---|
| The extender does more than switch modes: page tables, V86, or its own interrupt chain | Step 8's map of every `cr0`, `lgdt` and `lidt` site and the reflector |
| The trace patch cannot attribute protected-mode execution | Step 2's acceptance |
| Unicorn's real mode ignores or enforces segment limits differently from DOSBox-X in the stub's flat accesses | Step 9: differential cases on both sides of 64 KB, with the heavy-debug DOSBox-X as tie-breaker |
| The memory contract choice is wrong for this code | Step 4's experiment, confirmed at step 12 |
| The voxel renderer is too slow on any affordable CPU | Step 4's probe priced with the 4–8× ratio, then step 12 |
| Interrupts arrive in protected mode, so the reflector's saved state reaches guest RAM | Step 8 (reflector footprint), step 11 (footprint proof) |
| A copy-protection question in the game | Step 4 |
