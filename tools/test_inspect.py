#!/usr/bin/env python3
"""Planted defects for tools/inspect_disks.py's unpack check: each must make check_unpack fail.

Runs on disk 1's COPYR.EXE from tmp/dos/inspect (run make inspect first). Prints
INSPECT SABOTAGE PASS when the clean unpack passes and every plant is caught.
"""
import sys

import inspect_disks as I
import unlzexe

SOURCE = I.OUT / 'disks/disk1/COPYR.EXE'


def plants():
    real = unlzexe.unpack

    def byte(data):
        out, relocs, info, h = real(data)
        out[len(out) // 2] ^= 1
        return out, relocs, info, h

    def reloc(data):
        out, relocs, info, h = real(data)
        return out, relocs[1:], info, h

    def short(data):
        out, relocs, info, h = real(data)
        return out[:-1], relocs, info, h

    def entry(data):
        out, relocs, info, h = real(data)
        return out, relocs, (info[0] + 1,) + info[1:], h

    return {'one image byte flipped': byte, 'a relocation dropped': reloc,
            'the last image byte dropped': short, 'the entry IP off by one': entry}


def main():
    data = SOURCE.read_bytes()
    I.check_unpack('clean', data)
    real = unlzexe.unpack
    missed = []
    for name, plant in plants().items():
        unlzexe.unpack = plant
        try:
            I.check_unpack(name, data)
            missed.append(name)
        except I.Fail as e:
            print(f'caught: {name}: {e}')
        finally:
            unlzexe.unpack = real
    if missed:
        print('INSPECT SABOTAGE FAIL: not caught: ' + ', '.join(missed), file=sys.stderr)
        sys.exit(1)
    print('INSPECT SABOTAGE PASS')


if __name__ == '__main__':
    main()
