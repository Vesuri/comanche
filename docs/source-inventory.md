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

## Not yet known

Nothing past the sizes and hashes has been examined here. Another session compared
versions of the Comanche disk images and left an untracked LZEXE 0.91 unpacker in
`tools/unlzexe.py`; its findings are not recorded and are INFERRED until re-derived. Open
work item 1 records, with evidence classes: the volume labels and file systems, the file
list of each disk, the installer and any archive format, the release (title, version, date,
language), the executables and their packers, the drivers, and what the installer writes.
