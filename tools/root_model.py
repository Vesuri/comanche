"""The root's loader model: how COMANCHE.EXE's bytes and protected-mode layout come to be.

Written for this project (gate 1, docs/phases.md). tools/load_image.py checks every
milestone snapshot against it; P2 moves it into tools/comanche_model.py with the root in
the translator's scope. Addresses are (root, offset) in the unpacked load image.

MEASURED in P1 (docs/feasibility.md, "The reference loop and the root image"):
- COMANCHE.EXE is LZEXE 0.91. Its stub copies itself and the packed data up to paragraph
  load + CS + inc (the packed header's CS, the stub's inc word), unpacks the load image
  (tools/unlzexe.py) up from the load segment, adds the load segment to each relocation
  word, and jumps to the unpacked entry, ENTRY.
- The real-mode code builds a GDT at (root, GDT) and an IDT at (root, IDT), and enters
  protected mode at (root, PM_ENTRY) with CS = 20h. DESCRIPTORS gives each selector's
  base, limit, access byte and size bits. A base is relative to the load segment's linear
  address, absolute, or the linear address of the XMS block the stub locked, which it
  keeps at (root, XMS_BASE).
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import comanche_model as M  # noqa: E402
import unlzexe  # noqa: E402

ENTRY = (0x0000, 0x09BC)             # the unpacked CS:IP, CS relative to the load segment
PM_ENTRY = 0x2D38                    # the first protected-mode instruction
PM_BASE = 0x1800                     # base of selectors 08h, 18h and 20h in the image
GDT, GDT_LIMIT = 0x0000, 0x003F      # 8 descriptors
IDT, IDT_LIMIT = 0x0070, 0x07FF      # 256 gates
XMS_BASE = 0x0048                    # dword: the locked XMS block's linear address
# selector: (base, limit in granularity units, access byte, G, D). A base is
# ('load', delta), ('linear', address) or ('xms', 0). The access byte's accessed bit
# (bit 0) belongs to the CPU and is not compared.
DESCRIPTORS = {
    0x08: (('load', PM_BASE), 0xFFFFF, 0x92, 1, 1),   # 32-bit data: the segment
    0x10: (('load', 0), 0xFFFF, 0x9A, 0, 0),          # 16-bit code: the real-mode image
    0x18: (('load', PM_BASE), 0xFFFF, 0x92, 0, 0),    # 16-bit data: the segment
    0x20: (('load', PM_BASE), 0xFFFFF, 0x9A, 1, 1),   # 32-bit code: the segment
    0x28: (('linear', 0xA0000), 0xFFFF, 0x92, 0, 0),  # the VGA window
    0x30: (('linear', 0), 0xFFFFF, 0x92, 1, 1),       # flat 4 GB
    0x38: (('xms', 0), 0xFFFFF, 0x92, 1, 1),          # the XMS block
}
# (selector, type byte) of every IDT gate: 32-bit interrupt gates into 20h and, once the
# game installs them, 16-bit interrupt gates into 10h.
GATE_KINDS = {(0x20, 0x8E), (0x10, 0x86)}


def root(ref: Path = M.REF) -> M.Module:
    """The unpacked root: tools/unlzexe.py's load image and its relocation words."""
    image, relocs, _, _ = unlzexe.unpack((ref / M.ROOT).read_bytes())
    return M.Module(M.ROOT, bytes(image), sorted(seg * 16 + off for off, seg in relocs))


def stub(load: int, ref: Path = M.REF) -> tuple[int, int]:
    """Linear [first, end) of the LZEXE stub's relocated copy for a load segment."""
    data = (ref / M.ROOT).read_bytes()
    hdr = struct.unpack_from('<H', data, 8)[0] * 16
    cs = struct.unpack_from('<H', data, 0x16)[0]
    inc = struct.unpack_from('<H', data, hdr + cs * 16 + 10)[0]
    first = (load + cs + inc) * 16
    return first, first + len(data) - (hdr + cs * 16)


def descriptor(raw: bytes) -> tuple[int, int, int, int, int]:
    """(base, limit, access, G, D) of an 8-byte segment descriptor."""
    lo, hi = struct.unpack('<II', raw)
    base = (lo >> 16) | ((hi & 0xFF) << 16) | (hi & 0xFF000000)
    return base, (lo & 0xFFFF) | (hi & 0xF0000), (hi >> 8) & 0xFF, (hi >> 23) & 1, (hi >> 22) & 1


def gate(raw: bytes) -> tuple[int, int, int]:
    """(selector, type byte, offset) of an 8-byte IDT gate."""
    lo, hi = struct.unpack('<II', raw)
    return lo >> 16, (hi >> 8) & 0xFF, (lo & 0xFFFF) | (hi & 0xFFFF0000)


def layout_problems(regs: dict[str, str], ram: bytes, image_bytes: int) -> list[str]:
    """Differences between a protected-mode snapshot and the model's layout."""
    load = int(regs['load_seg'], 16) * 16
    out = []
    if int(regs['gdt_base'], 16) != load + GDT or int(regs['gdt_limit'], 16) != GDT_LIMIT:
        out.append(f"GDTR {regs['gdt_base']}/{regs['gdt_limit']}, model {load + GDT:08x}/{GDT_LIMIT:04x}")
    if int(regs['idt_base'], 16) != load + IDT or int(regs['idt_limit'], 16) != IDT_LIMIT:
        out.append(f"IDTR {regs['idt_base']}/{regs['idt_limit']}, model {load + IDT:08x}/{IDT_LIMIT:04x}")
    xms = struct.unpack_from('<I', ram, load + XMS_BASE)[0]
    if xms < 0x110000:
        out.append(f'XMS base {xms:08x} below the HMA end')
    for sel, ((kind, value), limit, access, g, d) in DESCRIPTORS.items():
        want = load + value if kind == 'load' else xms if kind == 'xms' else value
        got = descriptor(ram[load + GDT + sel:load + GDT + sel + 8])
        if (got[0], got[1], got[2] & 0xFE, got[3], got[4]) != (want, limit, access, g, d):
            out.append(f'selector {sel:02x}: base {got[0]:08x} limit {got[1]:05x} access {got[2]:02x} '
                       f'G{got[3]} D{got[4]}, model base {want:08x} limit {limit:05x} access {access:02x} G{g} D{d}')
    for v in range(256):
        sel, kind, offset = gate(ram[load + IDT + v * 8:load + IDT + v * 8 + 8])
        target = offset + (PM_BASE if sel == 0x20 else 0)
        if (sel, kind) not in GATE_KINDS or not 0 <= target < image_bytes:
            out.append(f'gate {v:02x}: selector {sel:02x} type {kind:02x} offset {offset:08x}')
    if regs['pmode'] == '1' and regs['code_big'] == '1':
        if int(regs['cs'], 16) != 0x20 or int(regs['cs_base'], 16) != load + PM_BASE:
            out.append(f"32-bit code CS {regs['cs']} base {regs['cs_base']}, model 20 base {load + PM_BASE:08x}")
    return out
