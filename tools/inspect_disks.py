#!/usr/bin/env python3
"""Inventory the owner's three floppy images without running them (open work 1).

Reads tmp/dos/disks/disk1-3.img directly (FAT12), cross-checks each against 7zz, joins
OVERKILL.000+.001+.002 the way INSTALL.BAT does and extracts the LHA self-extracting
archive with lhasa, cross-checked with 7zz. Reads every MZ header, unpacks every LZEXE 0.91
executable twice (tools/unlzexe.py, and the packed program's own stub run under Unicorn to
its far jump) and requires both to agree. Then runs a recursive-descent opcode census of
COMANCHE.EXE's 16-bit stub and its 32-bit protected-mode segment.

Everything is written to tmp/dos/inspect (kept with the previous tree moved to .replaced/).
The listings, file hashes and unpacked images are checked against manifest/dos-*.sha256;
--pin writes those manifests instead. Prints INSPECT PASS only when every check holds.
"""
from __future__ import annotations

import argparse
import array
import collections
import json
import shutil
import struct
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import capstone

from pins import ROOT, hashes, keep, manifest_text, pins, sha256
import unlzexe

DISKS = ROOT / 'tmp/dos/disks'
OUT = ROOT / 'tmp/dos/inspect'
IMAGES = ['disk1.img', 'disk2.img', 'disk3.img']
VOLUMES = ['OVERKILL.000', 'OVERKILL.001', 'OVERKILL.002']   # INSTALL.BAT's copy /b order
MANIFESTS = {
    'disk': ROOT / 'manifest/dos-disk-files.sha256',
    'archive': ROOT / 'manifest/dos-archive-files.sha256',
    'unpacked': ROOT / 'manifest/dos-unpacked.sha256',
}
LOAD_SEG = 0x1000          # where the Unicorn run loads a program (PSP at 0FF0h)
GAME = 'COMANCHE.EXE'


class Fail(Exception):
    pass


# ---------------------------------------------------------------- FAT12

def dos_datetime(date, time):
    if not date:
        return '-'
    return '%04d-%02d-%02d %02d:%02d:%02d' % (1980 + (date >> 9), (date >> 5) & 15, date & 31,
                                              time >> 11, (time >> 5) & 63, (time & 31) * 2)


def fat12(image: bytes):
    """Boot-sector fields, the volume label and the root directory's files."""
    bps, spc, reserved, nfats, nroot, total, media, spf, spt, heads = struct.unpack_from(
        '<HBHBHHBHHH', image, 11)
    if bps != 512 or image[510:512] != b'\x55\xaa' or total * bps != len(image):
        raise Fail('FAT12 / NOT A 1.44 MB FAT IMAGE')
    fat_off = reserved * bps
    fat = image[fat_off:fat_off + spf * bps]
    if any(image[fat_off + k * spf * bps:fat_off + (k + 1) * spf * bps] != fat for k in range(nfats)):
        raise Fail('FAT12 / FAT COPIES DIFFER')
    root_off = fat_off + nfats * spf * bps
    data_off = root_off + nroot * 32
    clusters = (total - data_off // bps) // spc
    if clusters >= 4085:
        raise Fail('FAT12 / CLUSTER COUNT IS NOT FAT12')

    def entry(n):
        v = fat[n * 3 // 2] | fat[n * 3 // 2 + 1] << 8
        return v >> 4 if n & 1 else v & 0xfff

    boot = {'oem': image[3:11].decode('ascii', 'replace').rstrip(), 'media': '%02X' % media,
            'sectors': total, 'sectors_per_track': spt, 'heads': heads,
            'bpb_label': image[43:54].decode('ascii', 'replace').rstrip() if image[38] == 0x29 else None,
            'serial': '%08X' % struct.unpack_from('<I', image, 39)[0] if image[38] == 0x29 else None}
    label, files, used = None, [], set()
    for k in range(nroot):
        e = image[root_off + 32 * k:root_off + 32 * (k + 1)]
        if e[0] == 0:
            break
        if e[0] == 0xe5 or e[11] == 0x0f:
            continue
        name = e[0:8].decode('ascii').rstrip()
        ext = e[8:11].decode('ascii').rstrip()
        attr = e[11]
        time, date, first, size = struct.unpack_from('<HHHI', e, 22)
        if attr & 0x08:
            label = (name + ext).rstrip()
            continue
        if attr & 0x10:
            raise Fail('FAT12 / SUBDIRECTORY NOT HANDLED: ' + name)
        chain, n = [], first
        while size and 2 <= n < 0xff8:
            if n in used or n - 2 >= clusters:
                raise Fail('FAT12 / CROSS-LINKED OR BAD CHAIN: ' + name)
            used.add(n)
            chain.append(n)
            n = entry(n)
        data = b''.join(image[data_off + (c - 2) * spc * bps:data_off + (c - 1) * spc * bps] for c in chain)
        if len(data) < size or len(data) - size >= spc * bps:
            raise Fail('FAT12 / CHAIN LENGTH DOES NOT MATCH SIZE: ' + name)
        files.append({'name': name + ('.' + ext if ext else ''), 'size': size, 'attr': attr,
                      'date': dos_datetime(date, time), 'data': data[:size]})
    return boot, label, files


# ---------------------------------------------------------------- MZ and LZEXE

def mz(data: bytes):
    if data[:2] not in (b'MZ', b'ZM'):
        return None
    f = struct.unpack_from('<13H', data, 2)
    keys = ['last_page', 'pages', 'relocs', 'header_paras', 'min_alloc', 'max_alloc', 'ss', 'sp',
            'checksum', 'ip', 'cs', 'reloc_table', 'overlay']
    h = dict(zip(keys, f))
    size = h['pages'] * 512 - ((512 - h['last_page']) if h['last_page'] else 0)
    h['load_module'] = size - h['header_paras'] * 16
    h['file_bytes'] = len(data)
    h['trailing'] = len(data) - size
    sig = data[0x1c:0x20]
    h['packer'] = 'LZEXE 0.91' if sig == b'LZ91' else 'LZEXE 0.90' if sig == b'LZ09' else None
    return h


def run_stub(data: bytes):
    """Run an LZEXE program's own stub under Unicorn until it reaches the unpacked entry.

    Returns the load image as it lies in memory with this run's relocations undone (each
    relocated word minus LOAD_SEG), the entry and stack registers, and the bytes the stub wrote.
    """
    import ctypes as C
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'tests'))
    import uc as U
    h = mz(data)
    hdr = h['header_paras'] * 16
    module = data[hdr:hdr + h['load_module']]
    base = LOAD_SEG * 16
    e = U.Engine(U.ARCH_X86, U.MODE_16)
    e.map(0, 0x110000)
    e.write(base, module)
    for k in range(h['relocs']):
        off, seg = struct.unpack_from('<HH', data, h['reloc_table'] + 4 * k)
        a = base + seg * 16 + off
        e.write(a, struct.pack('<H', (struct.unpack('<H', e.read(a, 2))[0] + LOAD_SEG) & 0xffff))
    psp = LOAD_SEG - 0x10
    e.write(psp * 16, b'\xcd\x20' + struct.pack('<H', 0xa000))
    info = struct.unpack_from('<4H', data, hdr + h['cs'] * 16)     # IP CS SP SS of the original
    target = base + info[1] * 16 + info[0]
    written = array.array('H', bytes(2 * 0x110000))
    events = {'ints': [], 'reached': False}

    @U.CODE_CB
    def reached(hh, addr, size, user):
        events['reached'] = True
        U.uc.uc_emu_stop(hh)

    @U.INTR_CB
    def intr(hh, no, user):
        events['ints'].append(no)
        U.uc.uc_emu_stop(hh)

    cs_now, ip_now, writers = C.c_uint64(), C.c_uint64(), {}

    @U.MEM_CB
    def write(hh, kind, addr, size, value, user):
        # The last writing instruction (CS:IP, numbered) of every byte.
        U.uc.uc_reg_read(hh, U.X86['cs'], C.byref(cs_now))
        U.uc.uc_reg_read(hh, U.X86['ip'], C.byref(ip_now))
        k = writers.setdefault((cs_now.value, ip_now.value), len(writers) + 1)
        for a in range(addr, addr + size):
            written[a] = k
        return True

    e.hook_range(U.HOOK_CODE, reached, target, target)
    e.hook(U.HOOK_INTR, intr)
    e.hook(U.HOOK_MEM_WRITE, write)
    for r, v in (('cs', LOAD_SEG + h['cs']), ('ss', LOAD_SEG + h['ss']), ('sp', h['sp']),
                 ('ds', psp), ('es', psp), ('ax', 0), ('bx', 0), ('cx', 0), ('dx', 0),
                 ('si', 0), ('di', 0), ('bp', 0)):
        e.reg_write(U.X86[r], v)
    e.reg_write(U.X86['ip'], h['ip'])
    err = e.start(base + h['cs'] * 16 + h['ip'], 0xFFFFFFFFFFFF, timeout_us=20_000_000)
    if not events['reached']:
        raise Fail(f'UNPACK / STUB DID NOT REACH THE ENTRY (err {err}, ints {events["ints"]})')
    regs = {r: e.reg_read(U.X86[r]) & 0xffff for r in ('cs', 'ip', 'ss', 'sp')}
    mem = e.read(0, 0x110000)
    return mem, regs, written


def check_unpack(name: str, data: bytes):
    """Both unpacks of one LZEXE file; returns the rebuilt executable and a summary."""
    out, relocs, info, h = unlzexe.unpack(data)
    rebuilt = unlzexe.build(out, relocs, info, h)
    mem, regs, written = run_stub(data)
    base = LOAD_SEG * 16
    image = bytearray(mem[base:base + len(out)])
    for off, seg in relocs:
        a = seg * 16 + off
        struct.pack_into('<H', image, a, (struct.unpack_from('<H', image, a)[0] - LOAD_SEG) & 0xffff)
    if bytes(image) != bytes(out):
        first = next(k for k in range(len(out)) if image[k] != out[k])
        raise Fail(f'UNPACK / {name}: IMAGES DIFFER FROM OFFSET {first:05X}h')
    # The stub must have written every image byte, and no relocation may be missing:
    # a word the stub relocated that unlzexe did not list would differ above.
    # The stub wrote every image byte. The instructions that wrote them last are its
    # output (and relocation) instructions; none of them wrote the byte after the image.
    # (Bytes beyond are the compressed data the stub moved up, last written by its move loop.)
    unwritten = [k for k in range(len(out)) if not written[base + k]]
    if unwritten:
        raise Fail(f'UNPACK / {name}: {len(unwritten)} IMAGE BYTES NOT WRITTEN BY THE STUB')
    output = set(written[base:base + len(out)])
    want = {'cs': (LOAD_SEG + info[1]) & 0xffff, 'ip': info[0],
            'ss': (LOAD_SEG + info[3]) & 0xffff, 'sp': info[2]}
    if regs != want:
        raise Fail(f'UNPACK / {name}: ENTRY REGISTERS {regs} != {want}')
    if written[base + len(out)] in output:
        end = next(k for k in range(base + len(out), len(written)) if written[k] not in output) - base
        raise Fail(f'UNPACK / {name}: THE STUB WROTE {end} BYTES, THE IMAGE HAS {len(out)}')
    return rebuilt, {'image_bytes': len(out), 'relocs': len(relocs),
                     'entry': '%04X:%04X' % (info[1], info[0]),
                     'stack': '%04X:%04X' % (info[3], info[2])}


# ---------------------------------------------------------------- census

X87 = set(range(0xd8, 0xe0))


def classify(insn, mode16: bool):
    """Which CPU generation an instruction needs, from its encoding."""
    b = bytes(insn.bytes)
    k = 0
    prefixes = set()
    while k < len(b) and b[k] in (0x26, 0x2e, 0x36, 0x3e, 0x64, 0x65, 0x66, 0x67, 0xf0, 0xf2, 0xf3):
        prefixes.add(b[k])
        k += 1
    op = b[k] if k < len(b) else None
    if op in X87 or (op == 0x9b):
        return 'x87'
    if prefixes & {0x64, 0x65, 0x66, 0x67} and mode16:
        return '386'
    if op == 0x0f:
        op2 = b[k + 1]
        if op2 in (0x00, 0x01, 0x02, 0x03, 0x06):
            return '286'
        return '386'
    if op in (0x60, 0x61, 0x62, 0x68, 0x69, 0x6a, 0x6b, 0x6c, 0x6d, 0x6e, 0x6f, 0xc0, 0xc1, 0xc8, 0xc9):
        return '186'
    if op in (0x63,):
        return '286'
    return '8086'


class Census:
    """Recursive descent from seeds; 16-bit code is (segment paragraph, IP), 32-bit code is
    an offset in the protected-mode segment whose base is pm_base in the image."""

    def __init__(self, image: bytes, relocs, pm_base: int, pm_sel: int, rm_sel: int,
                 installers=(), inline_strings=()):
        self.image = image
        # Routines that pop their return address, read a NUL-terminated string there and
        # return past it: the bytes after a call to one are data.
        self.inline_strings = set(inline_strings)
        self.pop_cache = {}
        # Routines that take a handler address in EAX (the extender's gate setters), with the
        # mode of the gate each one writes: {address: 16 or 32}.
        self.installers = dict(installers)
        self.const = {}
        self.reloc_at = {seg * 16 + off for off, seg in relocs}
        self.pm_base, self.pm_sel, self.rm_sel = pm_base, pm_sel, rm_sel
        self.md = {16: capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_16),
                   32: capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)}
        for m in self.md.values():
            m.detail = True
        self.insns = {16: {}, 32: {}}      # image offset -> insn
        self.owner = {}                    # image byte -> (mode, insn start)
        self.conflicts = []
        self.unresolved = collections.Counter()
        self.resolved = collections.Counter()
        self.bad = []

    def run(self, seeds):
        work = list(seeds)
        while work:
            mode, seg, ip = work.pop()
            self.const = {}   # registers holding a known immediate on this straight-line walk
            while True:
                off = (self.pm_base + ip) if mode == 32 else seg * 16 + ip
                if off in self.insns[mode]:
                    break
                if not 0 <= off < len(self.image):
                    self.unresolved[f'{mode}-bit target outside the image'] += 1
                    break
                insn = next(self.md[mode].disasm(self.image[off:off + 16], ip, 1), None)
                if insn is None:
                    self.bad.append((mode, off))
                    break
                clash = [a for a in range(off, off + insn.size)
                         if a in self.owner and self.owner[a] != (mode, off)]
                if clash:
                    self.conflicts.append((mode, off, self.owner[clash[0]]))
                    break
                for a in range(off, off + insn.size):
                    self.owner[a] = (mode, off)
                self.insns[mode][off] = insn
                nxt = self.flow(mode, seg, ip, off, insn, work)
                if nxt is None:
                    break
                ip = nxt

    def pops_return(self, mode, target):
        """Whether a callee pops its return address within its first three instructions
        (before any push or call): it then takes data from the bytes after the call."""
        if mode != 32:
            return False
        if target not in self.pop_cache:
            found = False
            start = self.pm_base + target
            for i in self.md[32].disasm(self.image[start:start + 24], target, 3):
                if i.mnemonic == 'pop':
                    found = True
                    break
                if i.mnemonic in ('push', 'call') or i.groups and capstone.CS_GRP_JUMP in i.groups:
                    break
            self.pop_cache[target] = found
        return self.pop_cache[target]

    def flow(self, mode, seg, ip, off, insn, work):
        """Queue the targets; return the fall-through IP or None."""
        groups = set(insn.groups)
        name = insn.mnemonic
        ops = insn.operands
        end = ip + insn.size
        mask = 0xffff if mode == 16 else 0xffffffff
        if name in ('ljmp', 'lcall'):
            if len(ops) == 2 and ops[0].type == capstone.x86.X86_OP_IMM:
                sel, target = ops[0].imm & 0xffff, ops[1].imm & mask
                seg_field = off + insn.size - 2
                if mode == 16 and seg_field in self.reloc_at:
                    work.append((16, sel, target))
                elif sel == self.pm_sel:
                    work.append((32, 0, target))
                elif sel == self.rm_sel:
                    work.append((16, 0, target))
                else:
                    self.unresolved[f'{mode}-bit far {name} to selector {sel:02X}h'] += 1
            else:
                self.unresolved[f'{mode}-bit indirect far {name}'] += 1
            return end if name == 'lcall' else None
        if capstone.CS_GRP_JUMP in groups or capstone.CS_GRP_CALL in groups:
            if ops and ops[0].type == capstone.x86.X86_OP_IMM:
                target = ops[0].imm & mask
                work.append((mode, seg, target))
                if name == 'call' and target in self.installers and 'eax' in self.const:
                    gate = self.installers[target]
                    work.append((gate, 0, self.const['eax'] & (0xffff if gate == 16 else mask)))
                    self.resolved['handler passed to a gate setter'] += 1
            elif ops and ops[0].type == capstone.x86.X86_OP_REG and \
                    insn.reg_name(ops[0].reg) in self.const:
                work.append((mode, seg, self.const[insn.reg_name(ops[0].reg)] & mask))
                self.resolved[f'{name} through a register loaded with an immediate'] += 1
            else:
                self.unresolved[f'{mode}-bit indirect {name}'] += 1
            if name == 'call':
                self.const = {}
                if ops and ops[0].type == capstone.x86.X86_OP_IMM and self.pops_return(mode, ops[0].imm & mask):
                    start = off + insn.size
                    nul = self.image.index(b'\0', start)
                    text = self.image[start:nul]
                    if not text or any(b < 0x20 or b > 0x7e for b in text):
                        self.unresolved[f'{mode}-bit call to {ops[0].imm & mask:X}h not followed by a string'] += 1
                        return None
                    self.resolved['inline string after a call'] += 1
                    self.inline_strings.add(ops[0].imm & mask)
                    return (end + nul + 1 - start) & mask
            if name == 'jmp':
                return None
            return end & mask
        if name == 'mov' and len(ops) == 2 and ops[0].type == capstone.x86.X86_OP_REG and \
                ops[1].type == capstone.x86.X86_OP_IMM:
            self.const[insn.reg_name(ops[0].reg)] = ops[1].imm
        elif ops and ops[0].type == capstone.x86.X86_OP_REG:
            self.const = {}
        if capstone.CS_GRP_RET in groups or capstone.CS_GRP_IRET in groups:
            return None
        if name in ('hlt',):
            return end & mask
        return end & mask

    def report(self):
        out = {}
        for mode in (16, 32):
            insns = self.insns[mode].values()
            gen = collections.Counter(classify(i, mode == 16) for i in insns)
            mn = collections.Counter(i.mnemonic for i in insns)
            above = collections.Counter(i.mnemonic for i in insns
                                        if classify(i, mode == 16) in ('186', '286', '386', 'x87'))
            extra = collections.Counter()
            for i in insns:
                b = bytes(i.bytes)
                if 0x66 in b[:4]:
                    extra['66h operand-size prefix'] += 1
                if 0x67 in b[:4]:
                    extra['67h address-size prefix'] += 1
                if 0x64 in b[:4] or 0x65 in b[:4] or i.mnemonic in ('push', 'pop') and \
                        any(r in i.op_str for r in ('fs', 'gs')):
                    extra['FS/GS'] += 1
                if any(o.type == capstone.x86.X86_OP_MEM and o.mem.index != 0 and mode == 32
                       for o in i.operands):
                    extra['SIB (index register)'] += 1
                if i.mnemonic.startswith('rep') or i.mnemonic in ('movsb', 'movsw', 'movsd', 'stosb',
                                                                   'stosw', 'stosd', 'lodsb', 'scasb'):
                    extra['string op'] += 1
            out[mode] = {'instructions': len(self.insns[mode]),
                         'bytes': sum(i.size for i in insns),
                         'generation': dict(sorted(gen.items())),
                         'above_8086': dict(above.most_common()),
                         'forms': dict(sorted(extra.items())),
                         'mnemonics': dict(mn.most_common())}
        out['unresolved'] = dict(self.unresolved.most_common())
        out['resolved'] = dict(self.resolved.most_common())
        out['inline_string_callees'] = ['%Xh' % t for t in sorted(self.inline_strings)]
        out['decode_failures'] = len(self.bad)
        out['overlaps'] = len(self.conflicts)
        return out


def census(rebuilt: bytes):
    h = mz(rebuilt)
    hdr = h['header_paras'] * 16
    image = rebuilt[hdr:hdr + h['load_module']]
    relocs = [struct.unpack_from('<HH', rebuilt, h['reloc_table'] + 4 * k)[::-1][::-1]
              for k in range(h['relocs'])]
    seeds = [(16, h['cs'], h['ip'])]
    # The protected-mode segment and its selectors, as the first look found them (INFERRED);
    # the census checks them: the IDT's gates must name the code selector.
    pm_base, pm_sel, rm_sel, idt = 0x1800, 0x20, 0x10, 0x70
    gates = collections.Counter()
    for k in range(256):
        lo, sel, _, typ, hi = struct.unpack_from('<HHBBH', image, idt + 8 * k)
        gates[(sel, typ)] += 1
        if sel == pm_sel and typ == 0x8e:
            seeds.append((32, 0, hi << 16 | lo))
    c = Census(image, relocs, pm_base, pm_sel, rm_sel, installers={0x14e4: 32, 0x1510: 16})
    c.run(seeds)
    r = c.report()
    r['idt_gates'] = {f'selector {s:02X}h type {t:02X}h': n for (s, t), n in sorted(gates.items())}
    r['seeds'] = len(seeds)
    return r, c


# ---------------------------------------------------------------- main

def run_tool(args, cwd):
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if p.returncode:
        raise Fail(f'{args[0]} FAILED: {p.stderr.strip() or p.stdout.strip()}')
    return p.stdout


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--pin', action='store_true', help='write manifest/dos-*.sha256 instead of checking')
    args = ap.parse_args()
    expect = pins(ROOT / 'manifest/dos-disks.sha256')
    for img in IMAGES:
        if sha256(DISKS / img) != expect[img]:
            raise Fail('DISKS / SHA-256 MISMATCH; run make dos-disks')
    (ROOT / 'tmp').mkdir(exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix='inspect-', dir=ROOT / 'tmp'))
    try:
        new = scratch / 'inspect'
        report = {'disks': {}, 'archive': {}, 'mz': {}, 'unpack': {}}
        found = {}
        for img in IMAGES:
            disk = img[:-4]
            boot, label, files = fat12((DISKS / img).read_bytes())
            d = new / 'disks' / disk
            d.mkdir(parents=True)
            for f in files:
                (d / f['name']).write_bytes(f['data'])
                found[f['name']] = f['data']
            report['disks'][disk] = {'boot': boot, 'label': label,
                                     'files': [{k: f[k] for k in ('name', 'size', 'date')} for f in files]}
            # Cross-check with 7zz's own FAT reader.
            other = scratch / ('7z-' + disk)
            run_tool(['7zz', 'x', '-y', f'-o{other}', str(DISKS / img)], scratch)
            if hashes(other) != hashes(d):
                raise Fail(f'FAT12 / {disk}: 7ZZ EXTRACTS DIFFERENT FILES')
        if len(found) != sum(len(v['files']) for v in report['disks'].values()):
            raise Fail('DISKS / A FILE NAME REPEATS ACROSS THE DISKS')
        joined = new / 'overkill.exe'
        joined.write_bytes(b''.join(found[v] for v in VOLUMES))
        arch = new / 'archive'
        arch.mkdir()
        run_tool(['lha', 'xqf', str(joined)], arch)
        # lhasa writes the members' stored lower-case names; DOS and 7zz use upper case.
        for p in list(arch.iterdir()):
            p.rename(arch / p.name.upper())
        listing = run_tool(['lha', 'v', str(joined)], scratch)
        other = scratch / '7z-archive'
        run_tool(['7zz', 'x', '-y', f'-o{other}', str(joined)], scratch)
        if hashes(other) != hashes(arch):
            raise Fail('ARCHIVE / 7ZZ EXTRACTS DIFFERENT FILES')
        methods = collections.Counter(next(w for w in l.split() if w.startswith('-lh')) for l in listing.splitlines() if ' -lh' in l)
        report['archive'] = {'joined_bytes': joined.stat().st_size, 'files': len(hashes(arch)),
                             'methods': dict(methods)}
        # Every MZ file on the disks and in the archive.
        unp = new / 'unpacked'
        unp.mkdir()
        sources = {**{f'disks/{p.parent.name}/{p.name}': p for p in (new / 'disks').rglob('*')},
                   **{f'archive/{p.name}': p for p in arch.iterdir()}, 'overkill.exe': joined}
        for where, p in sorted(sources.items()):
            if not p.is_file():
                continue
            data = p.read_bytes()
            h = mz(data)
            if not h:
                continue
            report['mz'][where] = h
            if h['packer'] == 'LZEXE 0.91':
                rebuilt, summary = check_unpack(where, data)
                (unp / p.name).write_bytes(rebuilt)
                report['unpack'][where] = summary
                report['mz'][where + ' (unpacked)'] = mz(rebuilt)
            elif h['packer']:
                raise Fail(f'UNPACK / {where}: {h["packer"]} NOT HANDLED')
        r, _ = census((unp / GAME).read_bytes())
        report['census'] = r
        (new / 'report.json').write_text(json.dumps(report, indent=1, default=str) + '\n')
        (new / 'lha-listing.txt').write_text(listing)

        got = {'disk': hashes(new / 'disks'), 'archive': hashes(arch), 'unpacked': hashes(unp)}
        for key, path in MANIFESTS.items():
            if args.pin:
                path.write_text(manifest_text(got[key]))
            elif not path.exists() or pins(path) != got[key]:
                have = pins(path) if path.exists() else {}
                diff = sorted(k for k in have.keys() | got[key].keys() if have.get(k) != got[key].get(k))
                raise Fail(f'INSPECT / {path.name} MISMATCH: ' + ', '.join(diff[:10]))
        keep(new, OUT)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    summarize(report)
    print('INSPECT PINNED' if args.pin else 'INSPECT PASS', '— details in', (OUT / 'report.json').relative_to(ROOT))


def summarize(r):
    for disk, d in r['disks'].items():
        b = d['boot']
        print(f"{disk}: label {d['label']!r} OEM {b['oem']!r} serial {b['serial']} media {b['media']}, "
              f"{len(d['files'])} files: " + ', '.join(f"{f['name']} {f['size']} {f['date']}" for f in d['files']))
    a = r['archive']
    print(f"archive: {a['joined_bytes']} bytes joined, {a['files']} members, methods {a['methods']}")
    for where, u in r['unpack'].items():
        print(f"unpack {where}: both unpacks agree: image {u['image_bytes']} bytes, {u['relocs']} relocations, "
              f"entry {u['entry']}, stack {u['stack']}")
    c = r['census']
    for mode in (16, 32):
        m = c[mode]
        print(f"census {mode}-bit: {m['instructions']} instructions, {m['bytes']} bytes; "
              f"generation {m['generation']}; forms {m['forms']}")
        print(f"  above 8086: {m['above_8086']}")
    print(f"census: {c['seeds']} seeds; IDT {c['idt_gates']}; resolved {c['resolved']}; unresolved {c['unresolved']}; "
          f"decode failures {c['decode_failures']}; overlaps {c['overlaps']}")


if __name__ == '__main__':
    try:
        main()
    except Fail as e:
        print('INSPECT FAIL:', e, file=sys.stderr)
        sys.exit(1)
