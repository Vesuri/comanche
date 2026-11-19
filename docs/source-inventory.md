# Source inventory

What the owner supplied, as received. Git ignores every file named here; `manifest/` pins
their SHA-256 and `make verify-input` / `make dos-disks` check them before use.

## The installation source

| Path | Bytes | SHA-256 | What |
|---|---:|---|---|
| `tmp/originals/002713_comanche.7z` | 4,103,166 | `a6a13a1829e8b3bf1a049230257a49ddc6a9a93f7c72fbc7dbd9beae8061c6e0` | 7-Zip (LZMA2, solid) holding one folder `002713_comanche/` with three floppy images, dated 2018-08-10 inside the archive |

`make dos-disks` extracts the images, read-only, into `tmp/dos/disks/`:

| Image | Bytes | SHA-256 |
|---|---:|---|
| `disk1.img` | 1,474,560 | `517af4f29451bb204640e7d504d6f8ef20ca67c9d13cc255b67217c41458b9a9` |
| `disk2.img` | 1,474,560 | `97ce4f261aa1ec09b18d7124fd614d7ea872ca1a0888054e3eb15c20679fcef8` |
| `disk3.img` | 1,474,560 | `39a423604909e263be2b4113265aa572e511d95455efc6a8451690eb274345b6` |

Each image is 1,474,560 bytes, the size of a raw 1.44 MB (80 × 2 × 18 × 512) floppy
(MEASURED by size only).

## First look (INFERRED)

A scratch scan outside the repo found the points below; open work 1 re-derives them
reproducibly with `make inspect`. Until then they are INFERRED.

- **Installer.** Disk 1 holds `INSTALL.BAT`, `COPYR.EXE` (the hard-disk install program),
  `LHA.EXE`, `LHA.DOC`, `READ.ME` and `OVERKILL.002`. Disks 2 and 3 hold `OVERKILL.001`
  and `OVERKILL.000`. The batch joins the three into an LHA 2.x self-extracting archive of
  92 files, runs it, and then runs `SOUNDSET`.
- **Release.** The executable's strings name "Comanche Maximum Overkill", "Copyright 1992
  NovaLogic, Inc." and serial `CMO-1BB-102`. The archive's members are dated 1992-11-24.
- **Other copies of this release.** Two other image sets compared outside the repo, not
  supplied here, held earlier builds of the same program: 1992-10-29 (serial
  `CMO-1B7-102`) and 1992-11-03 (`UBI-1B7-102`). This set is the latest of the three.
  The later build adds the DMA choice to `SOUNDSET`, changes mission 0, and lengthens
  `READ.ME`.
- **Executables.** `COMANCHE.EXE` and `SOUNDSET.EXE` are LZEXE 0.91-packed. The game is
  a 16-bit real-mode stub with its own DOS extender, running 32-bit protected-mode code
  over flat 4 GB selectors, with XMS for memory above 1 MB
  ([port plan](port-plan.md#what-comanche-is-at-first-look)).
- **Requirements, as `READ.ME` states them.** A 386/486 with 4 MB; 500 KB conventional and
  3 MB XMS; no EMS emulators; a VGA card; 12 MB free to install.
