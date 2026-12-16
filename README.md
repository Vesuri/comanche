# Comanche — Amiga

An unofficial Amiga port of the 1992 PC helicopter simulator **Comanche Maximum
Overkill** by NovaLogic. Fly the RAH-66 Comanche low over voxel terrain, from
training missions to the Operation Maximum Overkill campaign.

The port runs the original game code, translated offline from 32-bit x86 to 68020 by
this repository's static translator; there is no x86 emulator. The game runs as the
original's VGA version (320×240, 256 colours) on AGA, set up as on a PC with a Sound
Blaster: its AdLib music is resynthesised on Paula, and its digitized sound effects
play on Paula.

Current Amiga release: **0.6 (16.12.2026), an alpha**.

## What to expect from 0.6

The port flies a mission at about 12 frames per second on a 68030. It is playable; expect
rough edges, and please report what you find.

- **Checked against the original:** the port was run on an emulated A1200 with a 68030
  and compared step by step with the PC original under DOSBox-X. At each of these points
  the screen, the memory and every call the game made matched:
  - the start, the logo, the title and the attract flights;
  - choosing a pilot, the main menu, a mission briefing and its start;
  - flying the mission: forward flight, firing, every weapon, the radar display;
  - calibrating a joystick and a Flightstick with throttle, on the game's side (see
    Joysticks below);
  - the detail levels and large pixels;
  - the RAH-66 overview, the pilot statistics, the demo and the credits;
  - aborting a mission and the exit to DOS.
- **Played:** missions flown on an emulated A1200 with a 68030: flying into a hill,
  being shot down, a damaged cockpit display, failing a mission, chaff and flares, the
  view and display keys and every Detail menu entry, without a stop.
- **Joysticks:** a digital joystick in port 2 (the game's Normal Joystick) has been
  flown: its directions and fire button work, without calibrating. The game's handling
  of a Flightstick with throttle matched the original, with the PC joystick's readings
  fed to it; the second button, the analog mode and the throttle have not been tried on
  the Amiga yet.
- **Speed:** about 12 frames per second in a mission on an emulated A1200 with a 50 MHz
  68030 (counted from a recording of a flight); switching views and loading a scene
  still take a moment. The terrain drawing change in 0.6 cut the time for 15 opening
  cockpit frame intervals from 3.20 to 3.05 s on the same emulated machine. In the
  speed tests' attract demo, 0.5 showed a flight frame in 0.21 s (0.1:
  0.77 s), loaded the demo in 5.3 s (0.1: 15.6 s), showed the title's flight at 41 ms a
  frame (0.1: 116 ms) and switched between the cockpit and the external view in 0.8 s
  (0.1: 3.9 s), about the same as 0.4.
- **Unsupported paths stop the game:** where the game does something the port does not
  support yet, it stops rather than guessing. Completing a mission and its debriefing
  have not been tried yet.
  - Started with the **Comanche** icon, a requester shows the reason.
  - Under WHDLoad the requester says "Comanche stopped".
  - From a Shell, the reason appears in the Shell.
  - Please [report it](https://github.com/Vesuri/comanche/issues) with that line and
    what you were doing.
- **Saving:** the pilot roster is written as on the PC, but saving has not been tried
  under WHDLoad yet. Keep a copy of `COMANCHE.NAM` if your pilots matter to you.
- **Testing:** on an emulated A1200 with a 50 MHz 68030, and run on a real A1200 with a
  40 MHz 68040 at about the same speed; not yet on a 68060 or with WHDLoad's `MMU` option.
- **Sound:** the AdLib music is resynthesised, so it does not sound exactly like an
  AdLib card.

## Requirements and installation

- An Amiga with AGA, Kickstart 3.0+ and a 68020 or better; **a 68030 or faster, the
  faster the better**. Installer 43+.
- **2 MB Chip RAM and 8 MB Fast RAM**, for either way of starting it.
- To start it with WHDLoad: WHDLoad 17+ and a supported Kickstart 3.1 image with its
  RTB. The slave reserves 6.5 MB, including the Kickstart image.
- The three 1.44 MB PC floppies of the **1992 release, serial CMO-1BB-102** (The Good
  Old Days collection's 002713), as `disk1.img` to `disk3.img`, or as the files
  `OVERKILL.000` to `.002` copied from them. Other releases, including the earlier
  floppy builds 001758 and 001876, are not supported.

Extract `Comanche-0.6.lha`, open its **Comanche Install** drawer and run **Install**.
Select the destination and the drawer with the disks. Every file is checked, and
damaged or other disks are refused. The game is installed as the original installer
sets it up, for a Sound Blaster.

The installed **Comanche** drawer has two icons for the same program:

- **Comanche** starts the game directly, with no WHDLoad or Kickstart image. Quit with
  the game's own exit (Alt-Q).
- **Comanche (WHDLoad)** starts it with WHDLoad: keypad **(** quits at any time and
  Workbench comes back as it was.

No original game code or data, Kickstart image or WHDLoad binary is distributed. See
[the release ReadMe](release/ReadMe) for the supported ROM file names and the full
instructions.

## Controls

The keyboard works as in the PC original, with keys at their US keyboard positions;
see the original manual. The Amiga has no F11, F12 or Insert: **Del** is F11 and
**Help** is F12, and keypad 0 is Insert (keypad . is Delete, the other rudder key).

A joystick or CD32 pad in port 2 is the game's Normal Joystick. An analog stick in
port 2, with a throttle on port 1's pot line, is its Flightstick w/Throttle with the
`ANALOG` tooltype (or Shell switch). Choose the type in the game's Control menu (Esc
in flight). The Normal Joystick works without calibrating; calibrate an analog stick
there (J). The 1992 release has no mouse support.

Alt-A aborts a mission and Alt-Q quits the game. Under WHDLoad the QuitKey (keypad
**(**) quits immediately, without saving: Help and Del are the game's F12 and F11.

## Building

The port uses `m68k-amiga-elf-gcc`, `elf2hunk` and vasm; the WHDLoad slave also needs
the WHDLoad SDK includes. The environment comes from AmigaXDev's `make setup`
(`~/.local/share/amiga/env.sh`).

```sh
make release        # dist/Comanche-$(cat VERSION).lha, audited; clean tree only
make amiga          # the A1200 image: amiga/out/Comanche.exe
make help           # every target: references, translator gates, replays, sound
```

From a Shell, the installed game runs in its `data` drawer as `Comanche`. `amiga/run.sh`
runs the image on the 68030 model.

The tests compare the port with the original running under a scripted DOSBox-X. They
need the original, which you supply yourself, read-only, at the path below. Git ignores
it; `manifest/originals.sha256` pins its SHA-256.

| Path | What |
|---|---|
| `tmp/originals/002713_comanche.7z` | the DOS release on three 1.44 MB floppy images, 4,103,166 bytes, SHA-256 `a6a13a18…8061c6e0` |

```sh
make dos-disks      # disk1-3.img into tmp/dos/disks, checked
make inspect        # inventory the disks without running them
make dos-emulator   # build the patched DOSBox-X in ~/.local/src/comanche-dosbox-x
make dos-install    # the original installer
make dos-play       # play the original in a window (CYCLES=, SOUND=adlib|none)
make dos-reference  # twenty-six milestones from the original, with image proof and pins
make map            # the static map, code writes, surface and sync set
make gen386         # the root as one 68020 program (build/gen/root386.s) and its audit
make test           # decoder, x86 and 68020 differentials, the program, unit tests
make test-sabotage  # every planted defect of make test must be caught
make t-host386      # the whole game in lockstep with the original, every milestone
make smoke          # the image runs the game on the 68030 model
make affected       # the recorded checks whose inputs changed since their pass
```

Checks run through the result ledger (`tools/ledger.py`): a check whose inputs are
unchanged since its last pass prints that pass instead of running.

How the port works, its gates and what comes next are in the [port plan](docs/port-plan.md),
[design](docs/design.md), [phases](docs/phases.md) and the [translator
design](docs/translator-design.md). The release is in [release.md](docs/release.md) and
[whdload.md](docs/whdload.md). Remaining work is in [open-work.md](docs/open-work.md), and
[AGENTS.md](AGENTS.md) indexes the other docs.

## Credits and licensing

Comanche Maximum Overkill and its original assets belong to their respective copyright
holders. This is an unofficial fan port, not affiliated with or endorsed by them. Amiga
port by Vesa Halttunen (Vesuri), assisted by AI. The chunky-to-planar conversion is
Mikael Kalms' (public domain).

The install helper uses the AmigaXDev installer helpers (LGPL-2.1-or-later; see
[its README](tools/install-data/README.md)). That licence applies to the helper only,
not to the original game.
