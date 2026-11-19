#!/usr/bin/env python3
# Adapted from X-Wing tools/dos_reference.py at 7d52e3c: Comanche's disks, installer and machine.
"""Install, configure and run the original DOS floppy release under the scripted DOSBox-X.

install    run the original INSTALL.BAT from the three images in A: (COPYR, the joined
           self-extracting archive), leave SOUNDSET with Esc, verify C:\\COMANCHE against
           manifest/dos-installed.sha256 and keep it as tmp/dos/installed/COMANCHE
control    the negative control: the same install with disk 1 inserted for disk 2 must fail
configure  run the installed SOUNDSET on the reference machine (Sound Blaster at 220h,
           IRQ 7, DMA 1, AdLib music), verify and keep tmp/dos/configured/COMANCHE
play       a DOSBox-X window on a fresh copy of the configured install (CYCLES=, SOUND=)
shell      the same machine at a DOS prompt in C:\\COMANCHE

Runs never reuse a directory: each gets ref/dosbox/runs/<name>. Inputs come from the
patched DOSBox-X's script (tools/patches), triggered by guest state in emulated time.
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import uuid

from dosbox_x import DOSBOX, verify as verify_emulator
from pins import ROOT, hashes, keep, pins, sha256

DISKS = ROOT / 'tmp/dos/disks'
INSTALLED = ROOT / 'tmp/dos/installed'
CONFIGURED = ROOT / 'tmp/dos/configured'
RUNS = ROOT / 'ref/dosbox/runs'
IMAGES = [f'disk{n}.img' for n in range(1, 4)]
GAME_DIR = 'COMANCHE'
CYCLES = 30000
# The reference machine: a 386 normal core at a fixed 30,000 cycles/ms, 4 MB (READ.ME's
# minimum), XMS on and EMS off (READ.ME: no EMS emulators), a Sound Blaster Pro 2 at
# 220h/IRQ 7/DMA 1 with its OPL at 388h. Turbo removes only the real-time throttle.
MACHINE = ['cpu core=normal', 'cpu cputype=386', f'cpu cycles=fixed {CYCLES}',
           'dosbox memsize=4', 'dos ems=false', 'dos xms=true', 'dosbox quit warning=false',
           'sdl output=surface', 'mixer nosound=true',
           'sblaster sbtype=sbpro2', 'sblaster sbbase=220', 'sblaster irq=7', 'sblaster dma=1']
# make dos-play: DOS sets the RTC too; both then advance in emulated time.
CLOCK = ['date 02-01-1993', 'time 12:00:00']
GAME = ['c:', f'cd \\{GAME_DIR}']


def verify_disks():
    expected = pins(ROOT / 'manifest/dos-disks.sha256')
    actual = {name: sha256(DISKS / name) for name in IMAGES if (DISKS / name).is_file()}
    if actual != expected:
        raise ValueError('DISKS / SHA-256 OR FILE SET MISMATCH; run make dos-disks')


def verify_installed(directory, configured=False):
    actual = hashes(directory)
    expected = pins(ROOT / 'manifest/dos-installed.sha256')
    if configured:
        expected.update(pins(ROOT / 'manifest/dos-configured.sha256'))
    if actual != expected:
        changed = sorted(k for k in actual.keys() | expected.keys() if actual.get(k) != expected.get(k))
        what = 'CONFIGURED' if configured else 'INSTALLED'
        raise ValueError(f'{what} / SHA-256 OR FILE SET MISMATCH: ' + ', '.join(changed[:20]))
    return actual


def new_run(kind, name):
    name = name or f'{kind}-' + time.strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:8]
    if any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in name):
        raise ValueError('RUN / INVALID NAME')
    run = RUNS / name
    if run.exists():
        raise ValueError('RUN / ALREADY EXISTS; choose a new run name')
    (run / 'c').mkdir(parents=True)
    (run / 'capture').mkdir()
    return run


def machine(cycles=None, sound=None):
    settings = list(MACHINE)
    if cycles:
        settings = [f'cpu cycles=fixed {cycles}' if s.startswith('cpu cycles=') else s for s in settings]
    if sound == 'adlib':
        settings = [s for s in settings if not s.startswith('sblaster sb')] + [
            'sblaster sbtype=none', 'sblaster oplmode=opl2']
    elif sound == 'none':
        settings = [s for s in settings if not s.startswith('sblaster sb')] + [
            'sblaster sbtype=none', 'sblaster oplmode=none']
    return settings


def dosbox(run, script, commands, limit_ms, deadline, headless=True, settings=MACHINE):
    """Run the emulator until the script's DONE; anything else is a named failure."""
    settings = list(settings)
    if headless:
        settings += ['cpu turbo=true']
    else:
        settings = [s for s in settings if s != 'mixer nosound=true']
    args = [str(DOSBOX), '-defaultconf', '-nomenu', '-fastlaunch', '-set', f'log logfile={run / "dosbox.log"}',
            '-set', f'dosbox captures={run / "capture"}']
    if headless:
        args += ['-nogui', '-time-limit', str(limit_ms // 1000)]
    for setting in settings:
        args += ['-set', setting]
    args += ['-c', f'mount c "{run / "c"}"']
    for command in commands:
        args += ['-c', command]
    env = dict(os.environ)
    for var in [v for v in env if v.startswith('COM_')]:
        env.pop(var)
    if script:
        env.update(COM_SCRIPT=str(script), COM_SCRIPT_LOG=str(run / 'script.log'),
                   COM_SCREEN_LOG=str(run / 'screen.log'))
    if headless:
        env.update(SDL_VIDEODRIVER='dummy', SDL_AUDIODRIVER='dummy')
    pidfile = run / 'dosbox-x.pid'
    with (run / 'session.log').open('wb') as output:
        process = subprocess.Popen(args, cwd=run, env=env, stdout=output, stderr=subprocess.STDOUT)
        pidfile.write_text(str(process.pid) + '\n')
        if not headless:
            return process
        try:
            process.wait(timeout=deadline)
        except BaseException:
            # DOSBox-X ignores SIGTERM. The shared helper checks the pid's identity and kills it.
            subprocess.run(['/bin/bash', '-c', '. amiga/env.sh; . "$FSUAE_COMMON"; fsuae_kill_recorded "$1" dosbox-x',
                            'reference', str(pidfile)], cwd=ROOT, check=True)
            process.wait()
            raise ValueError(f'RUN / HOST DEADLINE {deadline}s; see {run.relative_to(ROOT)}')
    log = (run / 'script.log').read_text() if (run / 'script.log').exists() else ''
    lines = log.splitlines()
    if not lines or lines[-1].split('\t')[1:] != ['DONE'] or '\tFAIL\t' in log:
        last = next((l for l in reversed(lines) if '\tBEGIN\t' in l), 'no step started')
        raise ValueError(f'RUN / SCRIPT NOT DONE (waiting at: {last.split(chr(9), 2)[-1]}); '
                         f'see {run.relative_to(ROOT)}')
    return int(lines[-1].split('\t')[0])


def floppies():
    return 'imgmount a ' + ' '.join(f'"{DISKS / image}"' for image in IMAGES) + ' -t floppy'


def install_game(name, print_manifest):
    verify_emulator()
    verify_disks()
    run = new_run('install', name)
    # The installer copies about 4 MB at emulated floppy speed: about 310 s emulated.
    done = dosbox(run, ROOT / 'tools/dos/install.script', [floppies(), 'a:', 'install'], 900_000, 600)
    output = run / 'c' / GAME_DIR
    if print_manifest:
        for name, digest in hashes(output).items():
            print(digest + '  ' + name)
        return
    result = verify_installed(output)
    staged = Path(tempfile.mkdtemp(prefix='installed-', dir=ROOT / 'tmp'))
    shutil.copytree(output, staged / GAME_DIR, copy_function=shutil.copy2)
    keep(staged, INSTALLED)
    shutil.rmtree(staged, ignore_errors=True)
    verify_installed(INSTALLED / GAME_DIR)
    print(f'INSTALL PASS: original INSTALL.BAT finished at {done} ms emulated; '
          f'{len(result)} files verified in', INSTALLED.relative_to(ROOT))


def control(name):
    verify_emulator()
    verify_disks()
    run = new_run('control', name)
    try:
        dosbox(run, ROOT / 'tools/dos/missing-disk.script', [floppies(), 'a:', 'install'], 200_000, 300)
    except ValueError as e:
        print(f'CONTROL PASS: the install with a wrong disk 2 failed ({e})')
        return
    raise ValueError('CONTROL / THE INSTALL ACCEPTED DISK 1 AS DISK 2')


def configure_game(name, print_manifest):
    verify_emulator()
    run = new_run('configure', name)
    fresh_game(run)
    dosbox(run, ROOT / 'tools/dos/configure.script', GAME + ['soundset'], 120_000, 300)
    output = run / 'c' / GAME_DIR
    if print_manifest:
        installed = pins(ROOT / 'manifest/dos-installed.sha256')
        for name, digest in hashes(output).items():
            if installed.get(name) != digest or name == 'COMANCHE.CFG':
                print(digest + '  ' + name)
        return
    result = verify_installed(output, configured=True)
    staged = Path(tempfile.mkdtemp(prefix='configured-', dir=ROOT / 'tmp'))
    shutil.copytree(output, staged / GAME_DIR, copy_function=shutil.copy2)
    keep(staged, CONFIGURED)
    shutil.rmtree(staged, ignore_errors=True)
    verify_installed(CONFIGURED / GAME_DIR, configured=True)
    print(f'CONFIGURE PASS: Sound Blaster 220h/IRQ 7/DMA 1 and AdLib music; {len(result)} files verified in',
          CONFIGURED.relative_to(ROOT))


def fresh_game(run, configured=False):
    source = (CONFIGURED if configured else INSTALLED) / GAME_DIR
    verify_installed(source, configured)
    shutil.copytree(source, run / 'c' / GAME_DIR, copy_function=shutil.copy2)
    for path in (run / 'c' / GAME_DIR).rglob('*'):
        path.chmod(0o755 if path.is_dir() else 0o644)


def play(name, shell):
    verify_emulator()
    run = new_run('shell' if shell else 'play', name)
    fresh_game(run, configured=True)
    settings = machine(os.environ.get('CYCLES'), os.environ.get('SOUND'))
    process = dosbox(run, None, CLOCK + GAME + ([] if shell else ['comanche']), 0, 0,
                     headless=False, settings=settings)
    print(f'{"SHELL" if shell else "PLAY"}: DOSBox-X pid {process.pid} on a fresh copy in',
          run.relative_to(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('command', choices=['install', 'control', 'configure', 'play', 'shell'])
    parser.add_argument('--name', help='run directory name under ref/dosbox/runs')
    parser.add_argument('--print-manifest', action='store_true',
                        help='print the output hashes instead of verifying them')
    args = parser.parse_args()
    try:
        if args.command == 'install':
            install_game(args.name, args.print_manifest)
        elif args.command == 'control':
            control(args.name)
        elif args.command == 'configure':
            configure_game(args.name, args.print_manifest)
        else:
            play(args.name, args.command == 'shell')
    except ValueError as e:
        raise SystemExit(f'{args.command.upper()} FAIL: {e}')


if __name__ == '__main__':
    main()
