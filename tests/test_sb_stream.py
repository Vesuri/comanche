#!/usr/bin/env python3
"""The Sound Blaster stream on Paula (src/platform/amiga/sb_stream.c) against a model of
Paula's latch, with synthetic blocks, no game bytes.

  python3 tests/test_sb_stream.py [--sabotage]

The model: a voice plays a loop of AUDxLEN words from AUDxLC, one sample per AUDxPER
colour clocks, and takes the registers again at the loop's end. The vertical blank calls
sb_stream_field once a field, up to half a millisecond late, and writes what it returns.
Blocks arrive as the game sends them: the next when the DSP model's block ends (its
length at the time constant's rate), up to 3 ms late (the poll point and the IRQ 7
handler), Comanche's 2,048 bytes at A6h (MEASURED). Every block's bytes are tagged; the
heard samples (volume above 0) must be the blocks' in order, each once, and a slot must
never be refilled while Paula holds it. Cases, PAL and NTSC:
- a stream of 400 blocks: one start from silence, 399 chained, no gap, no underrun, the
  periods only the two about the rate, the lead within its bounds throughout;
- arrivals 3 ms late at random, and a rate the clock divides less evenly (8 kHz);
- the stream stops: it plays out and the voice goes silent, nothing repeated;
- a pause in the blocks (300 ms): one gap, then a new start after the lead;
- the speaker off (D3h) and a halt (D0h): silent;
- an I/O window (sb_stream_flush, then fields missed): nothing heard twice after it;
- a fifth block while four are held: dropped and counted, no slot overwritten.
--sabotage plants faults the cases must catch.
"""
import ctypes as C
import random
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src/platform/amiga'
CLOCK = {0: 3546895, 1: 3579545}
FIELD_CC = {0: 313 * 227, 1: 263 * 227.5}       # colour clocks a field
SLOTS, SLOT_BYTES = 4, 4096


class Paula(C.Structure):
    _fields_ = [('lc', C.c_void_p), ('words', C.c_uint16), ('period', C.c_uint16),
                ('volume', C.c_uint8), ('write', C.c_uint8)]


class Rig:
    def __init__(self, lib, mode, seed=1):
        self.lib, self.mode = lib, mode
        lib.sb_stream_init.argtypes = [C.c_void_p, C.c_void_p, C.c_uint8]
        lib.sb_stream_free.restype = C.c_int
        lib.sb_stream_block.argtypes = [C.c_int, C.c_uint32, C.c_uint32]
        lib.sb_stream_halt.argtypes = [C.c_uint8]
        lib.sb_stream_field.argtypes = [C.c_uint32, C.c_uint8, C.POINTER(Paula)]
        self.silence = (C.c_int8 * 4)()
        self.slots = [(C.c_int8 * SLOT_BYTES)() for _ in range(SLOTS)]
        self.ptrs = (C.c_void_p * SLOTS)(*[C.addressof(s) for s in self.slots])
        self.addr = {C.addressof(s): k for k, s in enumerate(self.slots)}
        lib.sb_stream_init(self.silence, self.ptrs, mode)
        self.rng = random.Random(seed)
        self.tag = [None] * SLOTS               # per slot: the block it holds
        self.out = Paula()
        # Paula: registers, the loop playing (slot or None, its block, words), position
        self.reg = (None, 2)
        self.loop = (None, None, 2)
        self.at = 0
        self.period, self.volume = 124, 0
        self.next_sample = 0.0
        self.heard = []                         # (block, sample)
        self.periods = set()
        self.t = 0.0                            # colour clocks
        self.next_field = FIELD_CC[mode]
        self.speaker = 1
        self.io, self.missed = False, 0

    def playing(self, s):
        return self.loop[0] == s or self.addr.get(self.reg[0]) == s

    def take(self):
        lc, words = self.reg
        s = self.addr.get(lc)
        self.loop = (s, self.tag[s] if s is not None else None, words)
        self.at = 0

    def advance(self, until):
        """Paula plays to colour clock `until`, the vertical blanks on the way."""
        while True:
            if min(self.next_sample, self.next_field) > until:
                self.t = until
                return
            if self.next_field <= self.next_sample:
                self.t = self.next_field
                self.next_field += FIELD_CC[self.mode]
                self.vblank()
                continue
            self.t = self.next_sample
            s, blk, words = self.loop
            if s is not None and self.volume:
                self.heard.append((blk, self.at))
            self.at += 1
            if self.at >= 2 * words:
                self.take()
            self.next_sample += self.period

    def vblank(self):
        """The stream's call, up to half a millisecond late; in an I/O window none (the
        vertical blank is Exec's), and the fields missed go with the next."""
        if self.io:
            self.missed += 1
            return
        self.lib.sb_stream_field(self.missed + 1, self.speaker, C.byref(self.out))
        self.missed = 0
        o = self.out
        late = self.rng.uniform(0, 0.0005) * CLOCK[self.mode]
        if o.write:
            # a write lands after the vertical blank's lateness: Paula may take the old
            # registers at a loop end in between
            if self.next_sample < self.t + late and self.at + 1 >= 2 * self.loop[2]:
                self.advance_one()
            self.reg = (o.lc, o.words)
        self.period, self.volume = o.period, o.volume
        self.periods.add(o.period)

    def advance_one(self):
        s, blk, words = self.loop
        if s is not None and self.volume:
            self.heard.append((blk, self.at))
        self.at += 1
        if self.at >= 2 * words:
            self.take()
        self.next_sample += self.period

    def io_window(self, fields):
        """beginIO: the stream flushed, the voice silent and muted; endIO after `fields`."""
        self.lib.sb_stream_flush()
        self.reg = (C.addressof(self.silence), 2)
        self.volume = 0
        self.io = True
        self.advance(self.t + fields * FIELD_CC[self.mode])
        self.io = False

    def block(self, n, bytes_=2048):
        s = self.lib.sb_stream_free()
        if s < 0:
            return False
        assert not self.playing(s), f'block {n}: slot {s} refilled while Paula holds it'
        self.tag[s] = n
        self.lib.sb_stream_block(s, bytes_, self.rate)
        return True

    def stream(self, blocks, tc=0xa6, jitter=0.003, pause_at=None, pause=0.3, io_at=None, io_fields=3):
        """Blocks from 0, each when the one before ends on the DSP model's clock; a pause
        in them, or an I/O window (the guest stopped in it, so the blocks after come later)."""
        self.rate = 1000000 // (256 - tc)
        seconds = 2048 * (256 - tc) / 1e6
        when = self.t + 0.01 * CLOCK[self.mode]
        for n in range(blocks):
            if n == pause_at:
                when += pause * CLOCK[self.mode]
            if n == io_at:
                self.advance(when - seconds * CLOCK[self.mode] * 0.6)
                self.io_window(io_fields)
                when = self.t
            self.advance(when + self.rng.uniform(0, jitter) * CLOCK[self.mode])
            assert self.block(n), f'block {n} dropped'
            when += seconds * CLOCK[self.mode]
        self.advance(when + 0.5 * CLOCK[self.mode])

    def counts(self):
        return {k: C.c_uint32.in_dll(self.lib, 'sb_' + k).value
                for k in ('queued', 'started', 'chained', 'dropped', 'underruns')}


def in_order(heard, blocks, label):
    want = [(b, k) for b in blocks for k in range(2048)]
    assert heard == want, f'{label}: heard {len(heard)} samples, wanted {len(want)}; first difference at ' \
        f'{next((i for i, (a, b) in enumerate(zip(heard, want)) if a != b), min(len(heard), len(want)))}'


def checks(lib):
    for mode in (0, 1):
        tag = 'NTSC' if mode else 'PAL'
        r = Rig(lib, mode)
        r.stream(400)
        in_order(r.heard, range(400), f'{tag} stream')
        c = r.counts()
        assert (c['started'], c['chained'], c['underruns'], c['dropped']) == (1, 399, 0, 0), f'{tag} stream {c}'
        p = CLOCK[mode] // 11111
        assert r.periods <= {124, p, p + 1}, f'{tag} periods {sorted(r.periods)}'
        # 8 kHz, later arrivals
        r = Rig(lib, mode, seed=7)
        r.stream(150, tc=0x83, jitter=0.003)
        in_order(r.heard, range(150), f'{tag} 8 kHz')
        c = r.counts()
        assert (c['started'], c['underruns']) == (1, 0), f'{tag} 8 kHz {c}'
        # a pause in the blocks: a gap and one more start
        r = Rig(lib, mode, seed=3)
        r.stream(60, pause_at=30)
        in_order(r.heard, range(60), f'{tag} pause')
        c = r.counts()
        assert (c['started'], c['chained']) == (2, 58), f'{tag} pause {c}'
        # the stream stops: played out, then silence; nothing repeats
        r.advance(r.t + 2 * CLOCK[mode])
        in_order(r.heard, range(60), f'{tag} stop')
        # the speaker off and a halt: silent
        for what in ('speaker', 'halt'):
            r = Rig(lib, mode)
            r.rate = 11111
            r.speaker = 0 if what == 'speaker' else 1
            r.block(0)
            if what == 'halt':
                lib.sb_stream_halt(1)
            r.advance(r.t + 0.5 * CLOCK[mode])
            assert not r.heard, f'{tag} {what}: heard {len(r.heard)} samples'
        # an I/O window mid-block: nothing heard twice or out of order, the stream after it whole
        r = Rig(lib, mode, seed=5)
        r.stream(40, io_at=20)
        seen = r.heard
        assert len(set(seen)) == len(seen), f'{tag} I/O window: a sample heard twice'
        assert seen == sorted(seen), f'{tag} I/O window: out of order'
        assert [x for x in seen if x[0] >= 20] == [(b, k) for b in range(20, 40) for k in range(2048)], \
            f'{tag} I/O window: the blocks after it not whole'
        # a fifth block while four are held: one playing, one latched, two waiting
        r = Rig(lib, mode)
        r.rate = 11111
        r.block(0)
        r.advance(r.t + 3 * FIELD_CC[mode])
        r.block(1)
        r.advance(r.t + FIELD_CC[mode])
        assert r.addr.get(r.reg[0]) is not None, f'{tag}: the second block not latched'
        assert r.block(2) and r.block(3), f'{tag}: a block dropped with a slot free'
        assert not r.block(4) and r.counts()['dropped'] == 1, f'{tag}: a fifth block taken'
    print('sb stream: chained 400 blocks, 8 kHz, pause, stop, speaker, halt, I/O window, slots, PAL/NTSC: ok')


def build(tmp, plant):
    text = (SRC / 'sb_stream.c').read_text()
    if plant:
        old, new = plant
        assert text.count(old) == 1, f'plant text not unique: {old}'
        text = text.replace(old, new)
    src = Path(tmp) / 'sb_stream.c'
    src.write_text(text)
    lib = Path(tmp) / 'sb_stream.so'
    subprocess.run(['cc', '-O2', '-std=c99', '-Wall', '-Wextra', '-Werror', '-shared', '-fPIC',
                    f'-I{SRC}', '-o', str(lib), str(src)], check=True)
    return C.CDLL(str(lib))


def main():
    plants = {'margin': ('if (pos >= end + f / 4) {', 'if (pos >= end) {'),
              'lead': ('blk[queue[0]].age >= SB_LEAD_FIELDS', 'blk[queue[0]].age >= 0'),
              'slow': ('period = (uint16_t)(base + 1);', 'period = base;'),
              'silence': ('            latched = SILENT;\n            latch(out, SILENT);\n',
                          '            latched = SILENT;\n'),
              'used': ('if (s == cur || s == latched) {', 'if (s == cur) {'),
              'speaker': ('out->volume = speaker && !halted', 'speaker = 1;\n    out->volume = speaker && !halted'),
              'halt': ('    halted = h;\n', '    (void)h;\n'),
              'flush': ('holdoff = held / f + 2;', 'holdoff = (held / f + 2) * 0;'),
              'ntsc': ('return ntsc ? 128u * 119665u / p', 'return 0 ? 128u * 119665u / p')}
    cases = plants.items() if '--sabotage' in sys.argv else [('normal', None)]
    missed = []
    (ROOT / 'tmp').mkdir(exist_ok=True)
    for name, plant in cases:
        with tempfile.TemporaryDirectory(prefix='sb-stream-', dir=ROOT / 'tmp') as tmp:
            try:
                lib = build(tmp, plant)
            except subprocess.CalledProcessError:
                print(f'plant {name}: the build failed')
                missed.append(name)
                continue
            try:
                checks(lib)
                if plant:
                    print(f'plant {name}: MISSED')
                    missed.append(name)
            except AssertionError as e:
                if not plant:
                    print(f'SB STREAM FAIL: {e}')
                    return 1
                print(f'plant {name}: caught ({str(e)[:100]})')
    if plants and '--sabotage' in sys.argv:
        print(f"sb stream sabotage: {len(plants) - len(missed)} of {len(plants)} caught")
        if missed:
            print('SABOTAGE FAIL sb-stream: missed ' + ', '.join(missed))
            return 1
        print('SABOTAGE PASS sb-stream')
    return 0


if __name__ == '__main__':
    sys.exit(main())
