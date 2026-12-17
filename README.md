# Comanche — Amiga

An unofficial Amiga port of NovaLogic’s 1992 PC helicopter simulator **Comanche Maximum Overkill**.

[Download Comanche 0.6 (16.12.2026)](https://github.com/Vesuri/comanche/releases/tag/0.6)

## What to expect from 0.6

This is an alpha. Expect about 12 frames per second in a mission on an emulated
50 MHz 68030. The game can stop on unsupported paths. Mission completion and
debriefing are still untested. If it stops, include any error message and what you
were doing. [Report an issue](https://github.com/Vesuri/comanche/issues)

## Requirements

- An AGA Amiga with Kickstart 3.0 or later, a 68020 or better (68030+ recommended),
  2 MB Chip RAM and 8 MB Fast RAM.
- Installer 43 or later and 16 MB of free disk space during installation.
- Your own three 1.44 MB PC floppies from the **1992 release, serial CMO-1BB-102**
  (disk set 002713). Use `disk1.img` through `disk3.img` or `OVERKILL.000` through
  `OVERKILL.002` copied from the disks. The download contains the port and installer.

## Install and play

1. Extract `Comanche-0.6.lha`, open **Comanche Install** and run **Install**.
2. Choose the installation destination and the drawer containing your disk files.
3. Open the installed **Comanche** drawer. Use **Comanche** to play directly. For
   **Comanche (WHDLoad)**, you’ll need WHDLoad 17 or later and a supported Kickstart
   3.1 image with its RTB. [Full installation instructions](release/ReadMe)

## Controls

- Use the original PC controls at their US keyboard positions. **Del** is F11,
  **Help** is F12, keypad **0** is Insert, and keypad **.** is Delete.
- For a joystick or CD32 pad in port 2, choose **Normal Joystick** in the game’s
  Control menu. The ReadMe also covers analog sticks and throttles. [Full controls](release/ReadMe)
- Press **Alt-A** to abort a mission or **Alt-Q** to quit the game. In WHDLoad,
  keypad `(` quits immediately without saving.

## Source and credits

The original game and assets belong to their respective copyright holders.
Amiga port by Vesa Halttunen (Vesuri), assisted by AI. Chunky-to-planar conversion
by Mikael Kalms (public domain). The install helper uses AmigaXDev’s LGPL-2.1-or-later
installer code. [Helper licence details](tools/install-data/README.md)

[Build and packaging](docs/release.md) · [Port design](docs/port-plan.md) · [Developer docs](AGENTS.md)
