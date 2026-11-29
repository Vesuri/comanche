# Comanche

An Amiga port of Comanche (NovaLogic, 1992), from the DOS release. The evidence phase is
done: the disks are inventoried, and the original installs and runs under a patched,
scripted DOSBox-X. There is no port code yet.

## Inputs

AmigaXDev's `make setup` supplies the shared tools (`~/.local/share/amiga/env.sh`),
including 7zz and DOSBox-X. Supply the original yourself, read-only, at the path below.
Git ignores it; `manifest/originals.sha256` pins its SHA-256.

| Path | What |
|---|---|
| `tmp/originals/002713_comanche.7z` | the DOS release on three 1.44 MB floppy images, 4,103,166 bytes, SHA-256 `a6a13a18…8061c6e0` |

## Commands

```sh
make verify-input   # the archive against manifest/originals.sha256
make dos-disks      # disk1-3.img into tmp/dos/disks, checked; prints DISKS PASS
make check          # the inputs, the m68k toolchain, amigaxdev, dosbox-x and 7zz
make inspect        # inventory the disks without running them; INSPECT PASS
make dos-emulator   # build the patched DOSBox-X in ~/.local/src/comanche-dosbox-x
make dos-install    # the original installer; INSTALL PASS (about 40 s)
make dos-configure  # the original SOUNDSET; CONFIGURE PASS
make dos-play       # play the original in a window (CYCLES=, SOUND=adlib|none)
make dos-shell      # the same machine at a DOS prompt in C:\COMANCHE
make dos-run RUN=name ARGS="--time-limit 60 ..."   # a headless traced run
make dos-reference  # gate 1: eighteen milestones, image proof and pins; MILESTONES PASS (about 70 s)
make dos-reference-sabotage  # every planted defect of dos-reference must be caught
make map-corpus     # gate 2: the milestones kept as traces for the map (about 95 s)
make map           # gate 2: static map, code writes, surface, sync set; MAP PASS
make map-sabotage   # every planted defect of make map must be caught
make host-ref       # gates 5 and 6: the host references m01-m18, interrupts at the poll points, port reads logged; pinned
make t-host386      # gates 5 and 6: the lockstep against them, every milestone in parallel
make test           # decoder, x86 and 68020 differentials, the program, unit tests (they need make map)
make gen386         # gate 4: the root as one 68020 program (build/gen/root386.s) and its audit
make test-sabotage  # every planted defect of make test must be caught
make amiga          # the A1200 image: amiga/out/Comanche.exe
make smoke          # it runs the game on the 68030 model; a shown frame equals the reference logo
make affected       # the recorded checks whose inputs changed since their pass
```

Checks run through the result ledger (`tools/ledger.py`): a check whose inputs are
unchanged since its last pass prints that pass instead of running.

The image runs from the Shell or Workbench in the game's directory (`amiga/run.sh` runs it
on the 68030 model). The keyboard is the PC's; a joystick or CD32 pad in port 2 is the
game's Normal Joystick. An analog stick in port 2 with a throttle on port 1's pot line is
its Flightstick w/Throttle with the `ANALOG` option (a Shell switch or the icon's
tooltype). Choose the type in the game's Control menu (Esc in flight) and calibrate it
there (J).

See the [source inventory](docs/source-inventory.md), [design](docs/design.md),
[feasibility](docs/feasibility.md), [port plan](docs/port-plan.md), [phases](docs/phases.md),
[translator design](docs/translator-design.md), [upstream](docs/upstream.md),
[open work](docs/open-work.md) and the [agent rules](AGENTS.md).
