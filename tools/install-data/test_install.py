#!/usr/bin/env python3
"""Host test of ComancheInstallData against the original installer's tree.
Adapted from Wing Commander 2 (cbcc6b6) tools/install-data/test_install.py.

    python3 tools/install-data/test_install.py build/install-data/ComancheInstallData

Local inputs (never committed), from make dos-disks, make inspect and make dos-install:
  COM_DISK_IMAGES  disk1.img..disk3.img (tmp/dos/disks)
  COM_DISK_FILES   the disks' files, one drawer per disk (tmp/dos/inspect/disks)
  COM_INSTALLED    the original INSTALL.BAT's tree (tmp/dos/installed/COMANCHE)
Cases: images and the copied OVERKILL volumes install byte-identical to COM_INSTALLED
(every file but disk 1's five, compared byte by byte here, not by the helper's own
hashes); refusals of an existing destination, a damaged volume, a missing volume and a
missing image, each leaving no destination behind. Plants (--sabotage): helpers built
with a planted defect, each of which must fail the install with nothing left behind.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
IMAGES = Path(os.environ.get('COM_DISK_IMAGES', ROOT / 'tmp/dos/disks'))
FILES = Path(os.environ.get('COM_DISK_FILES', ROOT / 'tmp/dos/inspect/disks'))
INSTALLED = Path(os.environ.get('COM_INSTALLED', ROOT / 'tmp/dos/installed/COMANCHE'))
DISK1_ONLY = {'INSTALL.BAT', 'LHA.EXE', 'LHA.DOC', 'COPYR.EXE', 'READ.ME'}
VOLUMES = {'OVERKILL.000': 3, 'OVERKILL.001': 2, 'OVERKILL.002': 1}
# Each plant is a sed over install.c: (name, old, new).
PLANTS = [
    ('LH5_DISTANCE', 'dist++;', 'dist+=2;'),
    ('LH0_SKIP', "if(comp!=size || !bytes(out,size)) goto bad;", "if(comp!=size || !bytes(out,size)) goto bad; out[0]^=1;"),
    ('FAT_CHAIN', 'vol.cluster=d->fat[vol.cluster];', 'vol.cluster=d->fat[vol.cluster]+(vol.got==4096);'),
]


def run(helper, source, dest):
    p = subprocess.run([str(helper), str(source), str(dest)], capture_output=True, text=True, timeout=600)
    return p.returncode, p.stdout


def tree(d):
    return {str(p.relative_to(d)): p for p in sorted(d.rglob('*')) if p.is_file()}


def same_as_installed(dest):
    got, want = tree(dest), {k: v for k, v in tree(INSTALLED).items() if k not in DISK1_ONLY}
    if len(want) != 92:
        return f'{INSTALLED} holds {len(want)} archive files, not 92'
    if set(got) != set(want):
        return f'files differ: {sorted(set(got) ^ set(want))[:5]}'
    for k in want:
        if got[k].read_bytes() != want[k].read_bytes():
            return f'{k} differs'
    return None


def volumes(t, name):
    d = t / name
    d.mkdir()
    for v, n in VOLUMES.items():
        shutil.copyfile(FILES / f'disk{n}' / v, d / v)
    return d


def sabotage(t, case):
    for name, old, new in PLANTS:
        src = (HERE / 'install.c').read_text()
        if src.count(old) != 1:
            case(f'plant {name} applies', 'its text is not in install.c once')
            continue
        build = t / f'plant-{name}'
        build.mkdir()
        for f in HERE.iterdir():
            if f.suffix in ('.c', '.h'):
                shutil.copyfile(f, build / f.name)
        (build / 'install.c').write_text(src.replace(old, new))
        shutil.copyfile(ROOT / 'build/install-data/hashes.h', build / 'hashes.h')
        exe = build / 'helper'
        subprocess.run(['cc', '-O2', '-std=c99', '-w', '-I', str(build), str(build / 'install.c'),
                        str(build / 'sha256.c'), str(build / 'io_unix.c'), '-o', str(exe)], check=True)
        rc, out = run(exe, IMAGES, t / f'out-{name}')
        case(f'plant {name} caught', (rc == 20 and not (t / f'out-{name}').exists()) or f'rc={rc}: {out.strip()[-80:]}')


def main():
    helper = Path(sys.argv[1]).resolve()
    for need in (FILES, IMAGES, INSTALLED):
        if not need.is_dir():
            sys.exit(f'missing local input {need}: run make dos-disks, make inspect and make dos-install')
    fails = 0
    with tempfile.TemporaryDirectory(dir=ROOT / 'tmp') as t:
        t = Path(t)

        def case(name, ok):
            nonlocal fails
            print(f'{"ok  " if ok is True else "FAIL"} {name}' + ('' if ok is True else f': {ok}'))
            fails += ok is not True

        if '--sabotage' in sys.argv:
            sabotage(t, case)
        else:
            files = volumes(t, 'volumes')
            for name, source in (('volumes', files), ('images', IMAGES)):
                dest = t / f'out-{name}'
                rc, out = run(helper, source, dest)
                diff = same_as_installed(dest) if rc == 0 else out
                case(f'install from {name}', diff is None or f'rc={rc} {diff}')
            rc, _ = run(helper, files, t / 'out-volumes')
            case('existing destination refused', rc == 20 and same_as_installed(t / 'out-volumes') is None or f'rc={rc}')

            for v, where in (('OVERKILL.001', 1 << 19), ('OVERKILL.000', 100), ('OVERKILL.002', -1)):
                damaged = volumes(t, f'damaged-{v}')
                b = bytearray((damaged / v).read_bytes())
                b[where] ^= 1
                (damaged / v).write_bytes(b)
                rc, out = run(helper, damaged, t / f'd-{v}')
                case(f'damaged {v} refused', (rc == 20 and not (t / f'd-{v}').exists()) or f'rc={rc}')
            missing = volumes(t, 'missing')
            (missing / 'OVERKILL.002').unlink()
            rc, _ = run(helper, missing, t / 'd-missing')
            case('missing volume refused', (rc == 20 and not (t / 'd-missing').exists()) or f'rc={rc}')

            partial = t / 'partial'
            partial.mkdir()
            for n in (1, 2):
                os.symlink(IMAGES / f'disk{n}.img', partial / f'disk{n}.img')
            rc, _ = run(helper, partial, t / 'd-partial')
            case('missing image refused', (rc == 20 and not (t / 'd-partial').exists()) or f'rc={rc}')
    print(('INSTALL_SABOTAGE_OK' if '--sabotage' in sys.argv else 'INSTALL_TEST_OK') if not fails else f'{fails} failed')
    sys.exit(1 if fails else 0)


if __name__ == '__main__':
    main()
