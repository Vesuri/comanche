#!/usr/bin/env python3
"""Create the minimal deterministic Amiga LHA distributions (LH5).
Adapted from Wing Commander 2's tools/package_release.py at cbcc6b6 (docs/upstream.md).

    python3 tools/package_release.py amiga/out/Comanche-release.exe dist

  dist/Comanche-<version>.lha   the release: the executable, the slave, the install
                                helper and the Installer script; no game files

Members are refused when their SHA-256 is an original's: every hash in manifest/
originals.sha256, dos-disks.sha256, dos-disk-files.sha256, dos-archive-files.sha256,
dos-installed.sha256 and dos-unpacked.sha256.
"""
import argparse
from pathlib import Path
import _amigaxdev  # noqa: F401
from amigaxdev import release
from amigaxdev.release import crc16  # noqa: F401  (check_release.py imports it from here)

ROOT = Path(__file__).resolve().parent.parent
ORIGINALS = ('originals', 'dos-disks', 'dos-disk-files', 'dos-archive-files', 'dos-installed', 'dos-unpacked')
ORIGINAL_HASHES = {line.split()[0] for name in ORIGINALS
                   for line in (ROOT / f'manifest/{name}.sha256').read_text().splitlines() if line.strip()}
PREFIX = 'Comanche Install'
STAMP = release.dos_stamp(2026, 12, 11)
ICONS = ROOT / 'release/icons'


def archive_name(version):
    # One archive with the executable: no download link (owner, docs/design.md
    # 2026-11-25), so no whdload.de variant without it, unlike Wing Commander 2's.
    return f'Comanche-{version}.lha'


def installer_icon(game=False):
    # Comanche.inf is distributed as is; Installer copies it to both game icons and
    # configures them (X-Wing's two icons). No synthetic replacement artwork.
    return release.installer_icon(ICONS, 'Comanche', game=game)


def members(executable):
    return {
        'Comanche': executable.read_bytes(),
        'Comanche.slave': (ROOT / 'build/whdload/Comanche.slave').read_bytes(),
        'Comanche.inf': installer_icon(game=True),
        'ComancheInstallData': (ROOT / 'build/install-data/ComancheInstallData.exe').read_bytes(),
        'Install': (ROOT / 'release/Install').read_bytes(),
        'Install.info': installer_icon(),
        'ReadMe': (ROOT / 'release/ReadMe').read_bytes(),
        'ReadMe.info': release.template_icon(ICONS, 'readme.info.b64'),
        'LICENSE.LGPL.txt': (ROOT / 'tools/install-data/COPYING.LIB').read_bytes(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('executable', type=Path)
    parser.add_argument('output_directory', type=Path)
    args = parser.parse_args()
    version = (ROOT / 'VERSION').read_text().strip()
    files = members(args.executable)
    release.refuse_originals(files, ORIGINAL_HASHES)
    archive = release.write(args.output_directory / archive_name(version),
                            release.archive(PREFIX, files, release.template_icon(ICONS, 'drawer.info.b64'), STAMP),
                            refuse_overwrite=True)
    print(f'{archive}: {len(files)} drawer contents plus drawer icon, {archive.stat().st_size} bytes')


if __name__ == '__main__':
    main()
