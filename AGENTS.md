# Comanche

Amiga port of Comanche, from the owner's three-floppy DOS
release. Current state: the evidence phase and the owner decision round of the plan
(`docs/port-plan.md`, steps 1–5) are done. The disks are inventoried (`make inspect`). The patched reference DOSBox-X builds
(`make dos-emulator`), and the original installs, configures and runs under it
(`make dos-install`, `dos-configure`, `dos-play`). The game is 32-bit protected-mode
code behind a home-grown DOS extender (MEASURED by census and trace). The measurements
are in `docs/feasibility.md`. The owner chose offline translation with X-Wing as the donor,
little-endian guest RAM, and a 68030/AGA/8 MB target (`docs/design.md`). Next is the P0
import. Read `docs/open-work.md` first.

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

The donor's translator rules and phase gates are copied into this file and
`docs/phases.md` in P0 (open work 6).

## Validation scope

- Run only the checks relevant to the changed code and its affected callers, consumers
  and shared contracts. State the selected checks and why before running them.
- Keep every selected check, oracle and tolerance. Scope by dependencies, never by
  whether a test passes. Green results for unchanged inputs stand.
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

## Shared guidance

Shared guidance starts at `~/.local/share/amiga/docs/index.md`: read the rows that match
the task. It routes to the playbooks, references and shared tools (`docs/environment.md`,
"Shared tools"); this project follows `docs/playbooks/new-port-playbook.md` there. The
environment comes from AmigaXDev's `make setup`, and `amiga/env.sh` sources
`~/.local/share/amiga/env.sh`. Generic lessons go into AmigaXDev's docs (edit them there and
run `make share`); this repository keeps what is specific to this game.
