#!/usr/bin/env python3
"""Unpack LZEXE 0.91 compressed DOS executables. usage: unlzexe.py in.exe out.exe

Written for this project. tools/inspect.py checks every unpack against the packed program's
own stub run under Unicorn. The rebuilt header's min_alloc is an estimate (as in UNLZEXE):
the stub does not record the original value.
"""
import struct, sys

def unpack(data):
    h = struct.unpack_from('<14H', data, 0)
    hdr_size = h[4] * 16
    cs, ip = h[11], h[10]
    base = hdr_size + cs * 16
    if data[0x1C:0x20] != b'LZ91':
        raise SystemExit('not LZ91')
    inf = struct.unpack_from('<8H', data, base)  # IP CS SP SS cpar inc dsize csum
    pos = hdr_size   # the compressed stream starts the load module
    out = bytearray()
    def word():
        nonlocal pos
        w = data[pos] | data[pos + 1] << 8; pos += 2; return w
    def byte():
        nonlocal pos
        b = data[pos]; pos += 1; return b
    buf, cnt = word(), 16
    def bit():
        nonlocal buf, cnt
        b = buf & 1; cnt -= 1
        if cnt == 0: buf, cnt = word(), 16
        else: buf >>= 1
        return b
    while True:
        if bit():
            out.append(byte()); continue
        if not bit():
            ln = (bit() << 1 | bit()) + 2
            span = byte() | 0xFF00
        else:
            span = byte(); ln = byte()
            span |= ((ln & 0xF8) << 5) | 0xE000
            ln = (ln & 7) + 2
            if ln == 2:
                ln = byte()
                if ln == 0: break
                if ln == 1: continue
                ln += 1
        span -= 0x10000
        for _ in range(ln):
            out.append(out[span])
    # relocations (0.91 table at CS:0x158)
    rp = base + 0x158
    relocs, off, seg = [], 0, 0
    while True:
        span = data[rp]; rp += 1
        if span == 0:
            span = data[rp] | data[rp + 1] << 8; rp += 2
            if span == 0: seg += 0x0FFF; continue
            if span == 1: break
        off += span
        seg += (off & ~0xF) >> 4
        off &= 0xF
        relocs.append((off, seg))
    return out, relocs, inf, h

def build(out, relocs, inf, h):
    nrel = len(relocs)
    hsz = (0x1C + nrel * 4 + 511) // 512 * 512
    hpar = hsz // 16
    total = hsz + len(out)
    minalloc = max(0, h[5] - (inf[5] + ((inf[6] + 15) >> 4) + 9))
    hdr = struct.pack('<14H', 0x5A4D, total % 512, (total + 511) // 512, nrel, hpar,
                      minalloc, h[6], inf[3], inf[2], 0, inf[0], inf[1], 0x1C, 0)
    rel = b''.join(struct.pack('<HH', o, s) for o, s in relocs)
    return (hdr + rel).ljust(hsz, b'\0') + bytes(out)

if __name__ == '__main__':
    d = open(sys.argv[1], 'rb').read()
    out, relocs, inf, h = unpack(d)
    open(sys.argv[2], 'wb').write(build(out, relocs, inf, h))
    print(f'{sys.argv[1]}: image {len(out)} bytes, {len(relocs)} relocs, CS:IP={inf[1]:04X}:{inf[0]:04X} SS:SP={inf[3]:04X}:{inf[2]:04X}')
