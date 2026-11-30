#!/usr/bin/env python3
"""Run release/Install in real Installer 43 under FS-UAE with scripted answers.

    python3 tools/test_release_installer.py [mode ...] [--archive LHA] [--keep DIR]

Copied from X-Wing's at eecf1ba (docs/upstream.md), itself from Secret Weapons of the
Luftwaffe's, and adapted: three floppies or their OVERKILL volumes, no upgrade from an
earlier version, the WHDLoad-less install. The installation files are the package
members (tools/package_release.py from the current build), or with --archive those
decoded from a release archive. --keep copies the last mode's installed Comanche
drawer to DIR (it holds game data: local only).

Modes: fresh (images), files (the OVERKILL volumes), keep (Use existing), replace
(images over a damaged install), remove, bad-disks (Replace with a corrupted image),
no-whdload (fresh with no WHDLoad in the path: the install completes, told so).
ComancheInstallData runs on the emulated 68020; the installed game files must equal
the original installer's tree (disk 1's installer files aside), the roster must
survive Keep and Replace, and a refused source must leave the install as it was. Inputs
are local: the floppy images, the disks' files and the original installer's tree (as
tools/install-data/test_install.py), Installer 43, WHDLoad, Kickstart 3.1, the
Workbench floppy. Each emulator is stopped by its own PID.
--sabotage runs each plant of PLANTS (a changed Install) in its mode and must see the
check fail.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools/install-data'))
from test_install import DISK1_ONLY, FILES, IMAGES, INSTALLED, VOLUMES  # noqa: E402
from test_install import tree as host_tree  # noqa: E402
from package_release import PREFIX, members  # noqa: E402

AMIGA = Path.home() / '.local/share/amiga'
WORKBENCH = Path(os.environ.get('WORKBENCH_ADF', AMIGA / 'Workbenchv2.04rev37.67Workbench.adf'))
INSTALLER = Path(os.environ.get('INSTALLER43', AMIGA / 'Installer43/Installer'))
SETPATCH = Path(os.environ.get('SETPATCH', AMIGA / 'SetPatch'))
WHDLOAD = Path(os.environ.get('WHDLOAD', AMIGA / 'WHDLoad')) / 'C/WHDLoad'
KICK = Path(os.environ.get('KICKSTART_A1200', AMIGA / 'Kickstarts/kick40068.A1200'))
SCRIPT = os.environ.get('INSTALL_SCRIPT')  # sabotage override of the package's Install
PACKAGE = {}
MODES = ('fresh', 'files', 'keep', 'replace', 'remove', 'bad-disks', 'no-whdload')
ROSTER = 'COMANCHE.NAM'
SAVED = b'roster written by the game'
DAMAGED = 'BACK.DTA'
# The plants: (name, mode, Install text, its replacement).
PLANTS = [
    ('direct-tool', 'fresh', '(setdefaulttool "data/Comanche")', '(setdefaulttool "Comanche")'),
    ('no-slave-tooltype', 'fresh', '(settooltype "Slave" "Comanche.slave") ', ''),
    ('staging-kept', 'fresh', '   (delete #staging (all) (optional "force") (help @delete-help))))',
     '   ))'),
    ('data-lost-on-refusal', 'bad-disks', '; Extract into a private staging drawer; data/ changes only after success.\n',
     '(if (exists #data) (delete #data (all) (optional "force") (help @delete-help)))\n'),
]


def tree(base):
    # FS-UAE keeps Amiga protection bits and dates in .uaem sidecar files.
    return {k: p for k, p in host_tree(base).items() if not k.endswith('.uaem')}


def replace_form(text, start, replacement):
    a = text.index(start)
    depth, quoted, i = 0, False, a
    while i < len(text):
        c = text[i]
        if quoted and c == '\\':
            i += 2
            continue
        if c == '"':
            quoted = not quoted
        elif not quoted:
            if c == '(':
                depth += 1
            elif c == ')':
                depth -= 1
                if depth == 0:
                    return text[:a] + replacement + text[i + 1:]
        i += 1
    raise ValueError('unbalanced Installer form: ' + start)


def mark(name, then=''):
    return f'((textfile (dest "DH2:{name}") (append "yes")) {then})'


def script(mode):
    s = (Path(SCRIPT).read_bytes() if SCRIPT else PACKAGE['Install']).decode('latin-1')
    s = replace_form(s, '(welcome)', '(if 0 (welcome))')
    s = replace_form(s, '(set #source', '(set #source "DH0:")')
    s = s.replace('SYS:Utilities/MultiView', 'Execute DH0:multiview').replace('SYS:Utilities/More', 'Execute DH0:more')
    s = replace_form(s, '(message "WHDLoad was not found', mark('no-whdload-told'))
    s = replace_form(s, '(set #parent', mark('parent-asked', '(set #parent "DH2:out")'))
    s = replace_form(s, '(set #remove-existing', mark('remove-asked', f'(set #remove-existing {int(mode == "remove")})'))
    s = replace_form(s, '(set #install-data\n', mark('reuse-asked', f'(set #install-data {int(mode in ("replace", "bad-disks"))})'))
    disks = 'DH2:files' if mode == 'files' else 'DH2:disks'
    s = replace_form(s, '(set #disks', mark('disks-asked', f'(set #disks "{disks}")'))
    s = replace_form(s, '(abort "The Comanche disks', mark('disks-refused', '(exit (quiet))'))
    s = replace_form(s, '(exit)', '(exit (quiet))')
    return s.encode('latin-1')


def fixture(mode, base):
    boot, out = base / 'boot', base / 'out'
    for p in (boot / 's', boot / 'env', boot / 'devs/Kickstarts', out, base / 'state'):
        p.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(INSTALLER, boot / 'Installer')
    if mode != 'no-whdload':
        shutil.copyfile(WHDLOAD, boot / 'WHDLoad')
    for name, data in PACKAGE.items():
        (boot / name).write_bytes(data)
    (boot / 'Install').write_bytes(script(mode))
    (boot / 'devs/Kickstarts/kick40068.A1200').touch()
    (boot / 'devs/Kickstarts/kick40068.A1200.RTB').touch()
    for viewer, rc in (('multiview', 20 if mode == 'fresh' else 0), ('more', 0)):
        (boot / viewer).write_text(f'.key FILE/A\nEcho "<FILE>" >DH2:{viewer}-readme\nQuit {rc}\n')
    (boot / 'env/WHDLInstPath').write_text('DH2:previous parent')
    (base / 'disks').mkdir()
    for n in (1, 2, 3):
        data = bytearray((IMAGES / f'disk{n}.img').read_bytes())
        if mode == 'bad-disks' and n == 2:
            data[900000] ^= 1
        (base / f'disks/disk{n}.img').write_bytes(data)
    if mode == 'files':
        (base / 'files').mkdir()
        for v, n in VOLUMES.items():
            shutil.copyfile(FILES / f'disk{n}' / v, base / 'files' / v)
    data = out / 'Comanche/data'
    if mode in ('keep', 'replace', 'remove', 'bad-disks'):
        data.mkdir(parents=True)
        for name, path in REFERENCE_FILES.items():
            shutil.copyfile(path, data / name)
        (data / ROSTER).write_bytes(SAVED)
        if mode in ('keep', 'replace'):
            (data / DAMAGED).write_bytes(b'damaged')
        (data.parent / 'old-marker').touch()
    (out / 'unrelated').write_text('keep')
    (boot / 'c').mkdir(exist_ok=True)
    shutil.copyfile(SETPATCH, boot / 'c/SetPatch')
    # Path DH0: ADD puts WHDLoad in the command path; without it in DH0: it is not found.
    (boot / 's/startup-sequence').write_text(
        'DH0:c/SetPatch QUIET\nCD DH0:\nStack 16384\nDF0:C/Assign C: DF0:C\nDF0:C/Assign LIBS: DF0:Libs\n'
        'DF0:C/Assign DEVS: DH0:devs\nDF0:C/Assign ENV: RAM:\nDF0:C/Assign ENVARC: DH0:env\n'
        'Copy ENVARC:WHDLInstPath ENV:WHDLInstPath\nDF0:C/Assign T: RAM:\nPath DH0: ADD\nC:LoadWB\n'
        'Installer SCRIPT DH0:Install APPNAME Comanche MINUSER NOVICE DEFUSER NOVICE '
        'LOGFILE DH2:installer.log NOPRETEND >DH2:console.log\nEcho done >DH2:finished\n')


def emulate(base, seconds):
    with (base / 'emulator.log').open('w') as log:
        emu = subprocess.Popen([os.environ.get('FSUAE', 'fs-uae'), '--amiga_model=A1200', '--cpu=68020',
            '--uae_cpu_model=68020', '--jit_compiler=0', '--chip_memory=2048', '--fast_memory=8192',
            '--kickstart_file=' + str(KICK), '--hard_drive_0=' + str(base / 'boot'), '--hard_drive_0_priority=10',
            '--hard_drive_2=' + str(base), '--floppy_drive_0=' + str(WORKBENCH), '--audio_driver=dummy',
            '--warp_mode=1', '--fullscreen=0', '--automatic_input_grab=0',
            '--base_dir=' + str(base / 'fsuae'), '--state_dir=' + str(base / 'state')],
            stdout=log, stderr=log, env=dict(os.environ, SDL_AUDIODRIVER='dummy'))
        try:
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline and not (base / 'finished').exists():
                if emu.poll() is not None:
                    raise SystemExit(f'FAIL: emulator exited ({base})')
                time.sleep(.25)
            time.sleep(1)
        finally:
            emu.terminate()
            try:
                emu.wait(timeout=5)
            except subprocess.TimeoutExpired:
                emu.kill()
                emu.wait()
    assert (base / 'finished').exists(), f'Installer did not finish: {base}'


def check(mode, base):
    asked = lambda name: (base / name).exists()
    dest = base / 'out/Comanche'
    data = dest / 'data'
    assert (base / 'multiview-readme').read_text().strip() == 'DH0:ReadMe'
    assert asked('more-readme') == (mode == 'fresh')
    assert (base / 'boot/env/WHDLInstPath').read_text().strip() == 'DH2:out'
    assert (base / 'out/unrelated').read_text() == 'keep'
    assert not (dest / 'InstallStaging').exists(), 'staging drawer left behind'
    assert asked('no-whdload-told') == (mode == 'no-whdload'), 'the WHDLoad message'
    existing = mode in ('keep', 'replace', 'remove', 'bad-disks')
    assert asked('remove-asked') == existing
    assert asked('reuse-asked') == (mode in ('keep', 'replace', 'bad-disks'))
    if mode == 'bad-disks':
        # Refused before anything was copied: the earlier install is unchanged.
        assert asked('disks-refused')
        assert not (data / 'Comanche').exists() and not (dest / 'Comanche.slave').exists()
        files = {k: p for k, p in tree(data).items() if k != ROSTER}
        assert files.keys() == {k for k in REFERENCE_FILES if k != ROSTER}
        assert (data / ROSTER).read_bytes() == SAVED
        return
    assert asked('disks-asked') == (mode != 'keep')
    files = tree(data)
    assert files.pop('Comanche') and (data / 'Comanche').read_bytes() == PACKAGE['Comanche']
    kept = mode in ('keep', 'replace')
    assert files.keys() == REFERENCE_FILES.keys(), sorted(files.keys() ^ REFERENCE_FILES.keys())[:8]
    for name, path in REFERENCE_FILES.items():
        if name == ROSTER and mode == 'keep':
            expected = SAVED                    # Use existing keeps the game's own files
        elif name == DAMAGED and mode == 'keep':
            expected = b'damaged'
        else:
            expected = path.read_bytes()
        assert files[name].read_bytes() == expected, name
    assert (dest / 'Comanche.slave').read_bytes() == PACKAGE['Comanche.slave']
    assert (dest / 'ReadMe').exists() and (dest / 'ReadMe.info').exists()
    assert (dest / 'old-marker').exists() == kept
    # Comanche.info starts the program directly, Comanche (WHDLoad).info through the
    # slave; both are the package's game icon (a project icon, do_Type 4), 16 KiB stack.
    direct, whdload = (dest / 'Comanche.info').read_bytes(), (dest / 'Comanche (WHDLoad).info').read_bytes()
    for icon in (direct, whdload):
        assert icon[:4] == b'\xe3\x10\0\1' and icon[48] == 4 and icon[74:78] == (16384).to_bytes(4, 'big')
    assert b'data/Comanche\0' in direct and b'WHDLoad' not in direct and b'Slave' not in direct
    assert b'WHDLoad\0' in whdload
    whdload = whdload.lower()
    assert b'slave=comanche.slave\0' in whdload and b'preload\0' in whdload


REFERENCE_FILES = {}


def sabotage():
    global SCRIPT
    missed = []
    for name, mode, old, new in PLANTS:
        text = PACKAGE['Install'].decode('latin-1')
        assert text.count(old) == 1, f'plant {name}: its text is not in Install once'
        base = Path(tempfile.mkdtemp(prefix=f'installer-plant-{name}-', dir=ROOT / 'tmp'))
        planted = base / 'Install.planted'
        planted.write_text(text.replace(old, new), encoding='latin-1')
        SCRIPT = str(planted)
        try:
            fixture(mode, base)
            emulate(base, 1800)
            check(mode, base)
            caught = False
        except (AssertionError, SystemExit) as e:
            caught, why = True, str(e)[:120]
        print(f'plant {name} ({mode}): ' + (f'caught: {why}' if caught else 'MISSED'), flush=True)
        if caught:
            shutil.rmtree(base)
        else:
            missed.append(name)
    SCRIPT = None
    print('SABOTAGE FAIL installer: missed ' + ', '.join(missed) if missed else 'SABOTAGE PASS installer')
    return 1 if missed else 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('modes', nargs='*', default=MODES)
    p.add_argument('--archive', type=Path)
    p.add_argument('--keep', type=Path)
    p.add_argument('--sabotage', action='store_true')
    args = p.parse_args()
    assert set(args.modes) <= set(MODES), args.modes
    if args.archive:
        names = subprocess.run(['lha', 'lq', str(args.archive)], check=True, capture_output=True, text=True).stdout
        for line in names.splitlines():
            m = re.search(r' \d\d:\d\d (.+)$', line)  # lha lq: ... Nov 30 00:00 NAME
            name = m[1] if m else ''
            if name.startswith(PREFIX + '/'):
                PACKAGE[name[len(PREFIX) + 1:]] = subprocess.run(['lha', 'pq', str(args.archive), name],
                                                                 check=True, capture_output=True).stdout
        assert {'Install', 'Comanche', 'Comanche.slave', 'ComancheInstallData'} <= PACKAGE.keys(), sorted(PACKAGE)
    else:
        PACKAGE.update(members(Path(os.environ.get('COM_RELEASE_EXE', ROOT / 'amiga/out/Comanche-release.exe'))))
    REFERENCE_FILES.update({k: v for k, v in host_tree(INSTALLED).items() if k not in DISK1_ONLY})
    assert len(REFERENCE_FILES) == 92, len(REFERENCE_FILES)
    (ROOT / 'tmp').mkdir(exist_ok=True)
    if args.sabotage:
        return sabotage()
    for mode in args.modes:
        base = Path(tempfile.mkdtemp(prefix=f'installer-{mode}-', dir=ROOT / 'tmp'))
        print(base, flush=True)
        fixture(mode, base)
        emulate(base, 1800)
        check(mode, base)
        print(f'PASS: Installer {mode}', flush=True)
        if args.keep and mode == args.modes[-1]:
            shutil.rmtree(args.keep, ignore_errors=True)
            shutil.copytree(base / 'out/Comanche', args.keep, ignore=shutil.ignore_patterns('*.uaem'))
            shutil.copyfile(base / 'out/Comanche.info', args.keep.with_name(args.keep.name + '.info'))
            print('Installed drawer:', args.keep)
        shutil.rmtree(base)


if __name__ == '__main__':
    sys.exit(main())
