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

## The disks (`make inspect`, MEASURED)

`make inspect` (`tools/inspect_disks.py`) reads the images directly and checks every
result against `manifest/dos-disk-files.sha256`, `manifest/dos-archive-files.sha256` and
`manifest/dos-unpacked.sha256`. It writes nothing outside `tmp/dos/inspect`, and
`report.json` there holds every figure below. It takes about 1.5 s.

- **Format.** Each image is FAT12, OEM `MSDOS5.0`, media F0h, volume label `COMANCHE`, no
  subdirectories. 7zz's FAT reader extracts the same files.
- **Disk 1:** `OVERKILL.002` (1,143,969 bytes), `READ.ME`, `LHA.EXE`, `LHA.DOC`, `COPYR.EXE`,
  `INSTALL.BAT`. **Disk 2:** `OVERKILL.001`. **Disk 3:** `OVERKILL.000` (each
  1,457,664 bytes). No file name repeats across the disks.
- **Archive.** `INSTALL.BAT` joins `OVERKILL.000+.001+.002` (4,059,297 bytes) into an LHA
  self-extracting archive. lhasa and 7zz extract the same 92 members (87 `-lh5-`, 5
  `-lh0-`), all dated 1992-11-24. One of them is a `COMANCHE.CFG`.
- **Executables.**
  - `COMANCHE.EXE`, `SOUNDSET.EXE` and `COPYR.EXE` are LZEXE 0.91. `LHA.EXE` is not packed.
  - `tools/unlzexe.py` and the program's own stub, run under Unicorn to the unpacked
    entry, agree on every file. They give the same image bytes, relocations, entry
    CS:IP and SS:SP. The stub wrote every image byte and nothing past it.
    `make test-inspect` plants four defects, and each is caught.
  - `COMANCHE.EXE` unpacks to a 387,591-byte load image with 79 relocations, entry
    0000:09BCh, stack 5EA0:0000h.
  - The rebuilt headers' `min_alloc` is an estimate, so the reference always runs the
    packed originals.
- **Release.** The image names "Comanche Maximum Overkill", "Copyright 1992 NovaLogic,
  Inc." and serial `CMO-1BB-102`.
- **CPU modes (opcode census, recursive descent).** The 16-bit stub decodes to 875
  instructions: 267 need a 386 (66h/67h prefixes, FS/GS, `movzx`, `lgdt`/`lidt`, `mov
  cr0`). The 32-bit protected-mode segment, based at (root, 1800h), decodes to 12,484
  instructions: 570 need a 386 (`movzx`/`movsx`, `setcc`, `shld`, near `jcc`), 221 use an
  index register, 693 have a 66h prefix. There is no x87 code.
- **What the census follows.**
  - Interrupt handlers are installed by two gate setters: (root, 2CE4h) writes 32-bit
    gates and (root, 2D10h) writes 16-bit gates into the stub. Both take the handler in
    EAX.
  - The game proper starts at (root, 6D86h), behind `mov eax, 5586h; jmp eax`.
  - Five routines take an inline string after their call.
  - 22 indirect transfers remain unresolved by the census; the [static map](static-map.md) resolves them with the traces.

## Other copies of this release (INFERRED)

Two other image sets compared outside the repo, not supplied here, held earlier builds of
the same program: 1992-10-29 (serial `CMO-1B7-102`) and 1992-11-03 (`UBI-1B7-102`). This
set is the latest of the three. The later build adds the DMA choice to `SOUNDSET`, changes
mission 0, and lengthens `READ.ME`.

## Requirements, as `READ.ME` states them (INFERRED)

A 386/486 with 4 MB; 500 KB conventional and 3 MB XMS; no EMS emulators; a VGA card;
12 MB free to install. The measured machine is in [feasibility](feasibility.md).
