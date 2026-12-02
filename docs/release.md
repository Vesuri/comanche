# Release

The Amiga release ships no game data. The user installs it from their own three
floppies of the 1992 release with `ComancheInstallData` ([its
README](../tools/install-data/README.md)), which writes the 92 files the original
`INSTALL.BAT` unpacks, its shipped `COMANCHE.CFG` (a Sound Blaster) included.

## Pipeline

Copied from X-Wing's at `eecf1ba` (itself from Secret Weapons of the Luftwaffe's) and
adapted ([upstream](upstream.md)). X-Wing's and SWOTL's `docs/release.md` hold the reasons
behind the rules kept here. The slave is in [whdload](whdload.md).

- **Version:** `VERSION` holds `0.3`. The literal version and the date 02.12.2026 appear in
  the game's `$VER` (`src/platform/amiga/version.s`), in the slave's `slv_info` and `$VER`,
  in the helper's `$VER` (`tools/install-data/install_config.h`), in `Install`'s `$VER`
  and in the ReadMe's History. Nothing is stamped at build time, so
  `tools/check_release.py` asserts each of them.
- **Release image:** `make amiga-release` builds `build/amiga-release` with `RELEASE=1`
  (`COM_RELEASE`: no test arguments; `ANALOG` only). It is stripped with `elf2hunk -s` to
  `amiga/out/Comanche-release.exe`, its RELOC32 blocks split where needed
  (`tools/hunk_relocs.py`); `--release-of` checks that no symbol or debug hunk is left and
  every other record equals the unstripped image's.
- **Package:** `tools/package_release.py`, an explicit allowlist under `Comanche Install/`
  with the drawer icon: `Comanche` (the stripped image), `Comanche.slave`, `Comanche.inf`,
  `ComancheInstallData`, `Install`, `Install.info`, `ReadMe`, `ReadMe.info` and
  `LICENSE.LGPL.txt`. AmigaXDev's `amigaxdev.release` packs them: LH5, level-0 headers,
  sorted members, the DOS stamp of 02.12.2026. Any member whose SHA-256 is an original's
  (every manifest that pins original material) is refused, and so is an existing archive.
- **Audit:** `tools/check_release.py` decodes every member with Lhasa and checks the CRCs,
  the exact member set and identity with the build outputs; the HUNK and icon magics and
  the version strings; the ReadMe's sections and its early-alpha notice; the slave header
  (flags, 2 MiB Chip, 6.5 MiB ExpMem, the quit key); original file names; and every
  member against any 64-byte block, forward or byte-reversed, of the original installer's
  tree, the unpacked `COMANCHE.EXE` and the three floppy images. `--plant FILE` puts a
  block of an installed file into the image, which must be caught both ways.
- **Installer:** `release/Install` (Installer 43) shows the ReadMe, checks for WHDLoad and
  a Kickstart image (told, not refused: the direct start needs neither), keeps
  `WHDLInstPath`, and offers Remove/Keep and Use existing/Replace. It installs a
  `Comanche` drawer: `data/` with the game files and the program `data/Comanche`,
  `Comanche.slave`, the ReadMe and two copies of the game icon (a project icon) with a
  16 KiB stack. `Comanche.info` starts the program directly: its default tool is
  `data/Comanche`, and on a Workbench start the program makes the tool file's own drawer
  current and reads the project icon's tool types (`platform386.c`, `options`).
  `Comanche (WHDLoad).info` has WHDLoad as its default tool and the tool types
  `Slave=Comanche.slave` and `PreLoad`. The helper unpacks into `InstallStaging`, copied
  into `data/` only after it succeeds.
- **Installer test:** `tools/test_release_installer.py` drives real Installer 43 in FS-UAE
  on a 68020 with the Amiga helper, in seven modes: `fresh` (images), `files` (the
  OVERKILL volumes), `keep` and `replace` (the roster survives), `remove`, `bad-disks` (a
  refused source leaves the install unchanged) and `no-whdload` (completes, told). The
  installed tree must equal the original installer's, and both icons must have their
  default tools, tool types and stack.
- **Stops:** a runtime stop returns 20 from the program (`src/main.cpp`), so WHDLoad
  shows "Comanche stopped"; started from Workbench, the program shows the stop's reason
  in a requester after the hand-back (`platform386.c`, `amiga_report_stop`); from a
  Shell the reason is the Shell's last line.

## Commands

```sh
make amiga-release    # the stripped release image, amiga/out/Comanche-release.exe
make whdload          # the slaves, build/whdload/
make test-whdload     # the slave's smoke, boot, load and run on the 68030 model
make test-release-installer   # Installer 43, every mode
make release          # dist/Comanche-$(cat VERSION).lha and its .sha256, audited; clean tree only
make release-check    # the audit again, with its plant
make publish          # the GitHub release: a dry run; PUBLISH=1 publishes
```

## Publishing

`make publish PUBLISH=1` (`tools/publish_release.py`, after X-Wing's at eecf1ba) rebuilds
the release image, audits the archive again and checks it against its `.sha256`: the
image must be the one the archive holds. It tags HEAD with the version (HEAD must be on
`main` on GitHub, the tag and release new), creates the GitHub release "Comanche
<version> (<date>)" marked latest, with the early-alpha notice and the ReadMe's history
entry as its notes, uploads the archive and its `.sha256`, and downloads the archive
again to compare. Without `PUBLISH=1` it prints the tag, title and notes only.
