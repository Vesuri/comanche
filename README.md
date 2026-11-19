# Comanche

An Amiga port of Comanche (NovaLogic, 1992), from the DOS release. Only the project setup
exists: the owner's floppy images are pinned and extracted. Nothing has been installed, run
or analysed, and there is no port code yet.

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
```

See the [source inventory](docs/source-inventory.md), [design](docs/design.md),
[port plan](docs/port-plan.md), [open work](docs/open-work.md) and the
[agent rules](AGENTS.md).
