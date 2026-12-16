# Comanche

Amiga port of Comanche, from the owner's three-floppy DOS
release, translated offline to 68020 assembly with X-Wing's translator, runtime and
harness (`docs/design.md`, `docs/upstream.md`). Current state: steps 1–12 and 14 of the plan
(`docs/port-plan.md`) are done, step 13 is in progress, step 15's 0.1 alpha package
is published (`make release`, `make publish`, `docs/release.md`), and step 16 (speed) has
its profile, plan and meter, 16b's dispatch tables, 16h's and 16j's native twins (the remap's pass included), 16p's view switch, 16l's menu changes (the highlight's twins included), 16o's digital channels on Paula, 16n's display changes (16m's and 16n's c2p routes measured, not kept) 16q's frames shown at the first field, 16r's terrain draws by table, 16s's sound bank copies, 16t's map mask path, 16x's inline byte stores, 16u's sky twin, 16v's depth sort twin and 16w's terrain map index (`docs/feasibility.md`, `docs/open-work.md`). The disks are inventoried (`make inspect`). The patched
reference DOSBox-X builds (`make dos-emulator`), and the original installs, configures and
runs under it (`make dos-install`, `dos-configure`, `dos-play`). The game is 32-bit
protected-mode code behind a home-grown DOS extender (MEASURED by census and trace); the
measurements are in `docs/feasibility.md`. The owner chose little-endian guest RAM and a
68030/AGA/8 MB target. P0 imported X-Wing's translator, runtime and harness; the 386
front end, back end and runtime written after them have replaced X-Wing's, which are
retired. P1's reference loop reaches twenty-six milestones from
boot to flight, gameplay and the menus with reproducing pins and the image proof (`make dos-reference`). P2's
static map agrees with their traces, maps the extender and the surface, and freezes the
sync set (`make map`, `docs/static-map.md`). P3's 386 decoder and IR cover every opcode
of the map, clean against Capstone and Unicorn with a planted defect per opcode
(`make test`, `make test-sabotage`). P4's 68020 back end lowers them under the
little-endian contract and generates the root as one program whose blocks match the
oracle on the host 68k core, with its audit (`make gen386`, `make test`). P5's runtime on
the 386 contract replays the host references from boot to the attract flight, in lockstep
on the host 68k core and on the 68030 model, where RAM and the frame match at
m04-attract-external (`make t-host386`, `make t-amiga386`). Step 12's live runtime runs
the game without the reference, on the host and on the 68030 model (`make t-live386`,
`make t-amiga-live386`); the A1200 image shows it from the takeover, a frame equal to the
reference's logo (`make smoke`). The first target profile is measured, and the VGA model's direct path and the flags at
the poll points cut its costs (`docs/feasibility.md`). The keyboard reaches the game
through port 60h and IRQ1, and the music and Sound Blaster samples play on Paula; at
most two distinct samples borrow voices, ranked by cached loudness and the driver's
shift (step 14).
The joystick reaches the game through the gameport's model, port 201h, from port 2
(digital, or analog with a throttle); the 1992 release has no mouse. Step 13's lockstep is
clean over all twenty-six milestones, the keys, the joystick, the abort's roster file and
the exit to DOS included (`make t-host386`); the screen is the game's 320x240; further gameplay milestones are chosen by coverage
(`tools/route_gain.py`).
Read `docs/open-work.md` first.

## Rules

- Commit directly to `main`, one verified coherent change per commit. Author and
  committer: Vesa Halttunen <vesuri@jormas.com>. Unsigned (`commit.gpgsign` and
  `tag.gpgsign` false, repository-local), `core.hooksPath=/dev/null`, no Co-Authored-By
  or other trailers. Never change global Git settings.
- Never commit original or byte-derived material: the archive, floppy images, installed
  files, executables, drivers, unpacked data, disassembly and listings, generated code or
  tables, captures, traces, saves or emulator state. They live in ignored `tmp/`, `ref/`
  and `build/`. Check `git status --ignored` before adding new files. Commit names and
  hashes only.
- The original DOS execution under the pinned reference emulator is the ground truth.
  Preserve the original's decisions; implement the services it calls. Unknown calls,
  control flow, code writes, ports, device accesses and interrupts are named loud stops,
  never guessed successes. A fallback or a no-op is not evidence that a path is safe.
- Third-party descriptions of the game's formats or engine (fan documentation,
  reimplementations) are hints only: anything taken from them is INFERRED until the
  original's code or the reference confirms it, and no third-party code is copied.
- Correctness needs tests against the original and positive completion signals. A
  timeout or an unreached probe is not a pass; a negative observation needs a control.
  Plant defects in every new gate and see it fail.
- No performance claims without matched-workload measurements.
- Run tests and other long jobs at `nice -n 10`, and use at most half the machine's cores
  (`JOBS`, `COM_WORKERS`): parallelize without hogging the system. The Makefile's checks
  do both.
- Never kill emulators or debuggers by process name (`pkill dosbox-x`, `pkill fs-uae`,
  `pkill gdb`); other projects run them. Kill only this project's recorded PIDs through
  the shared `FSUAE_COMMON` helper. DOSBox-X ignores SIGTERM. Never edit a running shell
  launcher.
- No personal paths or paths into other projects in tracked files. Name other projects
  by name. `~/.local` and `~/.local/share/amiga` are the allowed conventions. The repo
  path contains a space: quote every path in recipes and scripts. Trees that cannot
  live under a path with a space (DOSBox-X's autoconf build) go under `~/.local/src/`,
  linked from ignored `tools/vendor/`.
- Pin every input by SHA-256 or commit in `manifest/` and verify it before use.
  Leave the originals untouched. A differing output moves to `.replaced/`, never deleted.
- Before building any tool, emulator patch, runtime service or platform piece, check
  Secret Weapons of the Luftwaffe, Wing Commander 2 and X-Wing for it
  (`docs/port-plan.md`, "What the earlier ports have"). Copy and adapt at a commit pinned
  in `manifest/references.tsv`, with a one-line provenance header in each copied file.
  Once the import starts, keep a row per change to an imported file in `docs/upstream.md`.
- Shell scripts must work with macOS `/bin/bash` 3.2.
- `docs/open-work.md` is the only work queue. Remove completed items in their commit.
  Docs describe the current state; history belongs in Git.
- Names live in `disasm/symbols.csv` once analysis begins. Addresses use the original's
  own numbering, `(module, offset)` relative to the module's load image, never Amiga or
  emulator load addresses. Label evidence MEASURED, DERIVED or INFERRED.
- Owner decisions live in `docs/design.md` and change only with owner authorization. Ask
  at genuine decision points; proceed on documented defaults otherwise.

## Translator rules

Copied from X-Wing's `AGENTS.md` at `7d52e3c` (itself from Secret Weapons of the
Luftwaffe's standing rules) and adapted: the hand-optimised routines the owner planned.

- Guest code reaches the Amiga only as translator output or as a hand-optimised routine
  entered through `annotations/hle.csv`. Never edit generated files and never fix output by
  hand: fix the translator or `annotations/` and regenerate.
- Hand-written code is the runtime and platform layer, named by the surface item it
  implements (DOS service, extender service, port, interrupt, device), never by guest
  address, and the hand-optimised routines. A routine is replaced natively only when the
  target profile prices it (port plan F9), with an `annotations/hle.csv` row giving its
  reason and its oracle: the original's state at the routine's boundary
  (`docs/translator-design.md` D17). A protection bypass, if one is ever needed, is such
  a row too.
- Phase gates in `docs/phases.md` are hard. A milestone counts only if its pixels come
  from generated code or an `hle.csv` routine that passed its oracle.
- Unknown control flow, code writes, ports and interrupts fail loudly.
- Tests settle correctness: x86 semantics against Unicorn, generated 68k on the host 68k
  core, the whole game in lockstep with DOSBox-X. Never compare the port with itself.
- Reusable scripts live in `tools/` and are named in the doc that uses them. The method
  behind every committed number is in a committed tool or its commit message. A script
  stays in `tmp/` only if nothing committed names or relies on it.
- Every expensive check runs through `tools/ledger.py` (the Makefile's `RUN`): a result
  stands until its inputs change, and each run is bounded by its last measured cost.

## Validation scope

- Run only the checks relevant to the changed code and its affected callers, consumers
  and shared contracts. State the selected checks and why before running them.
- Keep every selected check, oracle and tolerance. Scope by dependencies, never by
  whether a test passes. Green results for unchanged inputs stand.
- Translator or shared runtime changes: the affected differential, guard and sabotage
  tests and, once they exist, the relevant original-game host and replay fixtures.
  Broaden when shared memory, flags, control flow, interrupts or other cross-cutting
  contracts change.
- Platform changes: build the Amiga image and run `make smoke`.
- `make affected` lists the recorded checks whose inputs changed.
- Docs-only changes: consistency and diff checks.

## Project docs

| Document | Read when |
|---|---|
| `README.md` | setting up a checkout: the inputs to supply and the commands |
| `docs/open-work.md` | before starting any work |
| `docs/design.md` | choosing an approach, donor or target; the owner decisions |
| `docs/port-plan.md` | before planning a phase: what the earlier DOS ports have, the choices they made late that this port makes first, and what to settle about this game first |
| `docs/source-inventory.md` | anything about the supplied archive, disks and their contents |
| `docs/feasibility.md` | the reference machine, frame cost, profile, memory, devices and the memory-contract probe |
| `docs/static-map.md` | the code map, the extender, the surface, code writes and the frozen sync set |
| `docs/phases.md` | before committing work of a new phase: the hard gates |
| `docs/translator-design.md` | translator, runtime or test contract; each X-Wing decision kept or changed |
| `docs/upstream.md` | the import from X-Wing: what came from where, every local change, what is deferred |
| `docs/release.md` | the release: the image, the package, its audit, the Installer and its tests |
| `docs/whdload.md` | the WHDLoad slave, its memory and its tests |

## Shared guidance

Shared guidance starts at `~/.local/share/amiga/docs/index.md`: read the rows that match
the task. It routes to the playbooks, references and shared tools (`docs/environment.md`,
"Shared tools"); this project follows `docs/playbooks/new-port-playbook.md` there. The
environment comes from AmigaXDev's `make setup`, and `amiga/env.sh` sources
`~/.local/share/amiga/env.sh`. Generic lessons go into AmigaXDev's docs (edit them there and
run `make share`); this repository keeps what is specific to this game.
