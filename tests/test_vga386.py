#!/usr/bin/env python3
"""The VGA model's displayed rows (src/runtime386/vga386.c, built live) against the game's
mode set: the platform shows what vga_view gives, and repaints when vga_shown_changes moves.

  python3 tests/test_vga386.py [--plant NAME] [--sabotage]

The model is compiled natively with RT_LIVE. It is set to BIOS mode 12h (the extender's
INT 10h) and given the port writes of the game's mode set, (root, 174A4h-1753Ah), in the
code's order with the reference's values (MEASURED: its port log, every milestone; the
CRTC words from the table at (root, 17564h): 4109h, 5013h, 0014h, E317h), the
read-modify-writes computed from the model's own reads as the code does. Then:
- vga_view holds the game's display: unchained 256 colours, 82-byte stride, 240 rows
  (CRTC 09h = 41h over mode 12h's 480 lines, the reference's rows 200-239 holding the
  picture), the overscan colour attribute 11h's;
- between the game's 256 colours (174B8h) and its row doubling (174EDh) it shows mode
  12h's 480 rows (the platform shows the first 240);
- a write to each page's row 239 (start 0000h and 7D00h, the game's flips) counts as a
  shown change, a write to row 240 of the shown page does not;
- mode 13h gives 200 rows.
--sabotage plants faults the check must catch (PLANT_SHOWN_ROWS, PLANT_VGA_SCAN), each in
its own process.
"""
from __future__ import annotations

import ctypes as C
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src/runtime386'
GEN = ROOT / 'build/gen'
PLANTS = {'SHOWN_ROWS': 'changes below row 200 never shown (vga386.c shown_update)',
          'VGA_SCAN': 'the rows ignore the maximum scan line (vga386.c shown_rows)'}
STUB = r'''
#include <stdio.h>
#include <stdlib.h>
#include "rt386.h"
struct rt_regs rt_r;
uint8_t *rt_guest;
void rt_stop(const char *why, uint32_t a, uint32_t b)
{
    printf("VGA386 FAIL: the model stopped: %s %x %x\n", why, a, b);
    fflush(stdout);
    exit(1);
}
'''
CRTC_WORDS = (0x4109, 0x5013, 0x0014, 0xE317)     # (root, 17564h)
STRIDE = 82


def build(tmp: Path, plant: str | None):
    (tmp / 'stub.c').write_text(STUB)
    lib = tmp / 'vga386.so'
    flags = [f'-DPLANT_{plant}'] if plant else []
    subprocess.run(['cc', '-O1', '-std=c99', '-shared', '-fPIC', '-DRT_LIVE', '-Wno-pointer-to-int-cast',
                    *flags, f'-I{SRC}', f'-I{GEN}', '-o', str(lib), str(SRC / 'vga386.c'), str(tmp / 'stub.c')],
                   check=True)
    lib = C.CDLL(str(lib))
    lib.vga_port_in.restype = C.c_uint8
    lib.vga_port_in.argtypes = [C.c_uint16]
    lib.vga_port_out.argtypes = [C.c_uint16, C.c_uint8]
    lib.vga_wr.argtypes = [C.c_uint32, C.c_uint8]
    lib.vga_view.argtypes = [C.POINTER(C.c_uint32)] * 3 + [C.POINTER(C.c_uint8)]
    return lib


class Vga:
    def __init__(self, lib):
        self.lib = lib

    def out(self, port: int, v: int) -> None:
        self.lib.vga_port_out(port, v)

    def outw(self, port: int, w: int) -> None:      # out dx, ax: the index, then the data
        self.out(port, w & 0xFF)
        self.out(port + 1, w >> 8)

    def rmw(self, port: int, index: int, f) -> None:
        self.out(port, index)
        self.out(port + 1, f(self.lib.vga_port_in(port + 1)))

    def view(self) -> tuple[int, int, int, int, int]:
        s, st, r, b = C.c_uint32(), C.c_uint32(), C.c_uint32(), C.c_uint8()
        on = self.lib.vga_view(C.byref(s), C.byref(st), C.byref(r), C.byref(b))
        return on, s.value, st.value, r.value, b.value

    def changes(self) -> int:
        return C.c_uint32.in_dll(self.lib, 'vga_shown_changes').value


def check(lib) -> list[str]:
    v = Vga(lib)
    lib.vga_reset(0x12)
    lib.vga_port_in(0x3DA)                          # 174AE: the attribute flip-flop
    v.out(0x3C0, 0x30)
    v.out(0x3C0, 0x41)                              # 174B8: 256 colours
    on, _, _, rows, _ = v.view()
    if not on or rows != 480:
        raise AssertionError(f'after the 256 colours: view {on}, {rows} rows (want mode 12h\'s 480)')
    v.outw(0x3C4, 0x025C)
    v.outw(0x3CE, 0x4005)
    v.rmw(0x3D4, 0x11, lambda x: x & 0x7F)          # 174D3: the CRTC unprotected
    for w in CRTC_WORDS:                            # 174ED
        v.outw(0x3D4, w)
    v.rmw(0x3C4, 0x04, lambda x: (x & 0xF7) | 4)    # unchained
    v.rmw(0x3CE, 0x05, lambda x: x & 0xEF)
    v.rmw(0x3CE, 0x06, lambda x: x & 0xFD)
    v.out(0x3D4, 0x13)
    v.out(0x3D5, 0x29)                              # 1751F: the 82-byte stride
    v.rmw(0x3D4, 0x14, lambda x: x & 0xBF)
    v.rmw(0x3D4, 0x17, lambda x: x | 0x40)          # 1753A: byte addressing
    on, start, stride, rows, border = v.view()
    if (on, start, stride, rows) != (1, 0, STRIDE, 240):
        raise AssertionError(f'the game\'s display: view {on}, start {start:04X}h, stride {stride}, '
                             f'{rows} rows (want 1, 0000h, {STRIDE}, 240)')
    if border != 0:
        raise AssertionError(f'the overscan colour {border} (mode 12h\'s attribute 11h is 0)')
    out = []
    for page in (0x0000, 0x7D00):
        v.out(0x3D4, 0x0C)
        v.out(0x3D5, page >> 8)
        v.out(0x3D4, 0x0D)
        v.out(0x3D5, page & 0xFF)
        for row, shown in ((0, True), (239, True), (240, False)):
            n = v.changes()
            lib.vga_wr(0xA0000 + page + row * STRIDE + 40, 0x55)
            if (v.changes() != n) != shown:
                raise AssertionError(f'page {page:04X}h: a write to row {row} '
                                     f'{"not counted as" if shown else "counted as"} a shown change')
        out.append(f'page {page:04X}h: rows 0 and 239 shown, row 240 not')
    lib.vga_reset(0x13)
    _, _, _, rows, _ = v.view()
    if rows != 200:
        raise AssertionError(f'mode 13h: {rows} rows (want 200)')
    return out


def run(plant: str | None) -> int:
    (ROOT / 'tmp').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='vga386-', dir=ROOT / 'tmp') as tmp:
        lib = build(Path(tmp), plant)
        try:
            for line in check(lib):
                print(line)
        except AssertionError as e:
            print(f'VGA386 FAIL: {e}')
            return 1
    print('the game\'s mode set: 480 rows between its 256 colours and its row doubling, then 240; mode 13h 200')
    print('VGA386 PASS')
    return 0


def main() -> int:
    if '--plant' in sys.argv:
        return run(sys.argv[sys.argv.index('--plant') + 1])
    if '--sabotage' not in sys.argv:
        return run(None)
    missed = []
    for plant, what in PLANTS.items():
        r = subprocess.run([sys.executable, __file__, '--plant', plant], capture_output=True, text=True)
        verdict = next((ln for ln in r.stdout.splitlines() if 'FAIL' in ln), r.stdout.strip()[-120:])
        caught = r.returncode != 0 and 'VGA386 FAIL' in r.stdout
        print(f'plant {plant} ({what}): {"caught" if caught else "MISSED"}: {verdict[:140]}')
        if not caught:
            missed.append(plant)
    print(f'vga sabotage: {len(PLANTS) - len(missed)} of {len(PLANTS)} caught')
    if missed:
        print('SABOTAGE FAIL vga: missed ' + ', '.join(missed))
        return 1
    print('SABOTAGE PASS vga')
    return 0


if __name__ == '__main__':
    sys.exit(main())
