#!/usr/bin/env python3
"""The game's digital channels on Paula (src/platform/amiga/pcm_paula.c, open work 16o).

  python3 tests/test_pcm_paula.py [--sabotage]

Two parts.

Synthetic: a model of the sound driver's channels (its play (root, 0673Ah), queue (root,
06806h) and the mixer's arithmetic (root, 06AB0h), sample by sample) drives pcm_block at
each DSP block, 2,048 samples at 11,111 Hz apart; once a field pcm_field's voices are
written as Audio.cpp's vertical blank writes them (a restart starts the loop given;
otherwise a changed loop goes to AUDxLC/LEN, which the voice takes at the end of the loop
playing; the period and volume always) to a model of Paula's voices, each a loop of
AUDxLEN words from AUDxLC at AUDxPER colour clocks a sample. Every sample is tagged; the
bytes heard on a channel's voice must be its samples in the driver's order: a looping
sample end to end with no gap and no restart, a one-shot once and then silence, a queued
sample straight after the one before, a played sample from its start; at most two distinct samples, the loudest after the driver
shift on voices 3 and 2, a displaced loop returning, a repeated sample restarting one voice, the voice back to the music once the driver shows
the channel silent; the period from the step and the volume from the shift. PAL and
NTSC.

Recorded: the original's channels at each mixer call (its entry, where the DSP block
has just started) and the driver's plays and queues between them, captured from the
host lockstep (tests/host386.py, build/host386, the twin mixing as the original:
tests/hle386.py) of RECORD's milestones. Fed to pcm_block in order, the player must
start a channel exactly at the blocks after a play that left it audible, latch exactly
after a queue that changed what follows (as the queue's registers and the state at its
entry give it) or a step written to the next directly (the rotor's pitch, [421Eh] from
(root, 1A892h): the next's step changed between blocks, its sample and shift not), and
do nothing else: the mixer's last call predicted by its arithmetic
(pcm_paula.c advance) against the original's. The capture is kept in
tmp/test/pcm-record-<milestone>.json.

--sabotage plants faults (-DPLANT_<name> in pcm_paula.c) the cases must catch.
Written for this project after tests/test_sb_stream.py.
"""
from __future__ import annotations

import ctypes as C
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src/platform/amiga"
sys.path.insert(0, str(ROOT / "tests"))
CLOCK = {0: 3546895, 1: 3579545}
FIELD_CC = {0: 313 * 227, 1: 263 * 227.5}       # colour clocks a field
RATE = 1000000 // (256 - 0xA6)                   # the DSP's rate (MEASURED: time constant A6h)
BLOCK = 2048
SILENT = 0x417A
RECORD = ["m04-attract-external", "m05-attract-cockpit"]
NONE, START, LATCH, RELEASE = range(4)


class Chan(C.Structure):
    _fields_ = [("base", C.c_uint32), ("lim", C.c_uint32), ("pos", C.c_uint32), ("step", C.c_uint32),
                ("next", C.c_uint32), ("nlim", C.c_uint32), ("nstep", C.c_uint32),
                ("shift", C.c_uint8), ("nshift", C.c_uint8)]


class Levels(C.Structure):
    _fields_ = [("power", C.c_uint32), ("audible_bytes", C.c_uint32)]


class Sample(C.Structure):
    _fields_ = [("pcm", C.c_void_p), ("bytes", C.c_uint32), ("levels", Levels)]


class Step(C.Structure):
    _fields_ = [("loop", C.c_void_p), ("bytes", C.c_uint16), ("volume", C.c_uint8)]


class Voice(C.Structure):           # src/audio/fm_paula.h struct fm_voice
    _fields_ = [("loop", C.c_void_p), ("bytes", C.c_uint16), ("period", C.c_uint16),
                ("volume", C.c_uint8), ("restart", C.c_uint8), ("channel", C.c_int8),
                ("steps", C.c_uint8), ("step", Step * 4)]


RESOLVE = C.CFUNCTYPE(C.c_int, C.c_uint32, C.c_uint32, C.POINTER(Sample), C.POINTER(C.c_uint32))


def build(plant: str | None) -> C.CDLL:
    out = Path(tempfile.mkdtemp()) / "libpcm.so"
    defs = [f"-DPLANT_{plant}"] if plant else []
    subprocess.run(["cc", "-O2", "-std=c99", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC", *defs,
                    f"-I{SRC}", f"-I{SRC.parents[1] / 'audio'}", "-o", str(out), str(SRC / "pcm_paula.c")],
                   check=True)
    lib = C.CDLL(str(out))
    lib.pcm_measure.argtypes = [C.c_void_p, C.c_uint32, C.POINTER(Levels)]
    lib.pcm_measure.restype = None
    lib.pcm_init.argtypes = [C.c_void_p, C.c_uint8]
    lib.pcm_block.argtypes = [C.POINTER(Chan), C.c_uint32, RESOLVE]
    lib.pcm_field.argtypes = [C.c_uint32, C.POINTER(Voice)]
    lib.pcm_field.restype = C.c_uint16
    return lib


# -- the driver's model -------------------------------------------------------------------
class Driver:
    """The channels as the driver and its mixer keep them (DS offsets for samples)."""

    def __init__(self, samples: dict[int, bytes]):
        self.samples = samples              # base -> the sample's bytes after its header
        self.ch = [dict(base=SILENT, lim=0x8080, pos=0x40000, step=0, shift=0,
                        next=SILENT, nstep=0, nshift=0) for _ in range(3)]

    def lim(self, base: int) -> int:
        return 0x8080 if base == SILENT else len(self.samples[base]) + 4

    def play(self, c: int, base: int, step: int, shift: int, loop: bool):
        h = self.ch[c]
        h.update(base=base, lim=self.lim(base), pos=0x40000, step=step, shift=shift)
        if loop:
            h.update(next=base, nstep=step, nshift=shift)
        else:
            h.update(next=SILENT, nstep=0, nshift=0)

    def queue(self, c: int, base: int, step: int, shift: int):
        self.ch[c].update(next=base, nstep=step, nshift=shift)

    def state(self) -> list[Chan]:
        return [Chan(h["base"], h["lim"], h["pos"], h["step"], h["next"],
                     0 if h["next"] == SILENT or not h["nstep"] else self.lim(h["next"]),
                     h["nstep"], h["shift"], h["nshift"]) for h in self.ch]

    def mix(self):
        """One mixer call, sample by sample as (root, 06AEAh)-(root, 06BA3h)."""
        for _ in range(BLOCK):
            for h in self.ch:
                if (h["pos"] & 0xFFFFFFFF) >> 16 >= h["lim"]:
                    h.update(base=h["next"], lim=self.lim(h["next"]), step=h["nstep"], shift=h["nshift"],
                             pos=0x40000)
                h["pos"] = (h["pos"] + h["step"]) & 0xFFFFFFFF


class Rig:
    """The player, the vertical blank and Paula's voices."""

    def __init__(self, lib, mode: int, samples: dict[int, bytes]):
        self.lib, self.mode = lib, mode
        self.silence = (C.c_int8 * 4)()
        self.chip = {}                      # base -> (ctypes buffer, address)
        self.levels = {}
        self.owner = {C.addressof(self.silence): (SILENT, 4)}
        for base, data in samples.items():
            n = len(data) & ~1
            buf = (C.c_int8 * max(n, 2))(*[(b ^ 0x80) - 256 if b ^ 0x80 > 127 else b ^ 0x80 for b in data[:n]])
            self.chip[base] = buf
            self.levels[base] = Levels()
            lib.pcm_measure(data, n, C.byref(self.levels[base]))
            self.owner[C.addressof(buf)] = (base, n)
        lib.pcm_init(self.silence, mode)

        def resolve(base, lim, out, gen):
            buf = self.chip.get(base)
            if buf is None:
                raise AssertionError(f"resolve of an unknown sample {base:x}")
            n = len(self.chip_bytes(base))
            out[0].pcm = C.addressof(buf)
            out[0].bytes = n
            out[0].levels = self.levels[base]
            return 1 if n >= 2 else 0
        self.resolve = RESOLVE(resolve)
        self.driver = Driver(samples)
        self.samples = samples
        self.field = 0
        self.time_cc = 0.0                  # colour clocks since the start
        self.next_block = 0.0
        self.block_cc = BLOCK / RATE * CLOCK[mode]
        self.voices = [dict(lc=None, len=0, per=124, vol=0, cur=None, pos=0, frac=0.0, shown=None)
                       for _ in range(4)]
        self.heard = [[] for _ in range(4)]   # per voice: (field, base, offset) heard, volume > 0
        self.masks = []
        self.actions = []
        self.commands = []

    def chip_bytes(self, base: int) -> bytes:
        data = self.samples[base]
        return data[:len(data) & ~1]

    def addr_of(self, p) -> tuple[int, int]:
        """The sample and offset a Chip address is in."""
        for a, (base, n) in self.owner.items():
            if a <= p < a + max(n, 2):
                return base, p - a
        raise AssertionError(f"a Chip address in no sample: {p:x}")

    def block(self):
        st = (Chan * 3)(*self.driver.state())
        self.lib.pcm_block(st, RATE, self.resolve)
        acts = (C.c_uint8 * 3).in_dll(self.lib, "pcm_action")
        self.actions.append(list(acts))
        self.driver.mix()

    def vblank(self):
        v = (Voice * 4)()
        for k in range(4):
            v[k].loop = None
        mask = self.lib.pcm_field(self.field, v)
        self.masks.append(mask)
        self.commands.append({k: (self.addr_of(v[k].loop), v[k].restart, v[k].volume)
                              for k in range(4) if mask >> (12 + k) & 1})
        for k in range(4):
            if not mask >> (12 + k) & 1:
                vo = self.voices[k]
                vo["vol"] = 0             # the music's: not modelled
                continue
            x, vo = v[k], self.voices[k]
            if x.restart:
                vo.update(lc=x.loop, len=x.bytes // 2, cur=(x.loop, x.bytes // 2), pos=0, frac=0.0, shown=x.loop)
            elif x.loop != vo["shown"]:
                vo.update(lc=x.loop, len=x.bytes // 2, shown=x.loop)
            vo["per"], vo["vol"] = x.period, x.volume

    def play_field(self):
        """One field of Paula's output."""
        for k, vo in enumerate(self.voices):
            if vo["cur"] is None:
                continue
            vo["frac"] += FIELD_CC[self.mode] / vo["per"]
            while vo["frac"] >= 1:
                vo["frac"] -= 1
                lc, words = vo["cur"]
                if vo["vol"] and lc != C.addressof(self.silence) and self.voices[k]["vol"]:
                    base, off = self.addr_of(lc + vo["pos"])
                    self.heard[k].append((self.field, base, off))
                elif vo["vol"]:
                    self.heard[k].append((self.field, SILENT, 0))
                vo["pos"] += 1
                if vo["pos"] >= 2 * words:
                    vo["cur"], vo["pos"] = (vo["lc"], vo["len"]), 0

    def run(self, fields: int, events: dict[int, list] | None = None):
        """`fields` fields; events[field] driver calls made in that field before its blocks."""
        events = events or {}
        for _ in range(fields):
            for f in events.get(self.field, []):
                f(self.driver)
            end = self.time_cc + FIELD_CC[self.mode]
            while self.next_block < end:
                self.block()
                self.next_block += self.block_cc
            self.vblank()
            self.play_field()
            self.time_cc = end
            self.field += 1


def runs(heard: list) -> list[tuple[int, int, int]]:
    """The heard bytes as runs: (sample, first offset, bytes), consecutive offsets merged."""
    out = []
    for _, base, off in heard:
        if out and out[-1][0] == base and (base == SILENT or out[-1][1] + out[-1][2] == off):
            out[-1] = (base, out[-1][1], out[-1][2] + 1)
        else:
            out.append((base, off, 1))
    return out


def synthetic(lib_of, mode: int) -> list[str]:
    bad = []
    A, B, R, S = 0x1000, 0x8000, 0x20000, 0x30000
    samples = {A: bytes((i * 7) & 255 for i in range(6000)), B: bytes((i * 13 + 1) & 255 for i in range(4000)),
               R: bytes((i * 3 + 5) & 255 for i in range(724)), S: bytes((i * 11 + 9) & 255 for i in range(9000))}
    period = lambda step: min(65535, max(124, (((CLOCK[mode] << 4) // RATE) << 12) // step))  # noqa: E731

    # a looping sample: one start, then end to end, voice 3, no restart
    rig = Rig(lib_of(), mode, samples)
    rig.run(200, {3: [lambda d: d.play(2, R, 0xC000, 2, True)]})
    starts = sum(a[2] == START for a in rig.actions)
    r = runs(rig.heard[3])
    n = len(samples[R]) & ~1
    whole = all(base == R for base, _, _ in r) and r and r[0][1] == 0 and sum(x[2] for x in r) > 10 * n and \
        all(x[1] == 0 for x in r[1:]) and all(x[2] == n for x in r[1:-1])
    if starts != 1 or not whole or any(a[2] == LATCH for a in rig.actions):
        bad.append(f"loop: {starts} starts, runs {r[:4]}... (want one start, the sample end to end)")
    if rig.masks[-1] != 1 << 15:
        bad.append(f"loop: mask {rig.masks[-1]:#x}, want voice 3's")
    v = rig.voices[3]
    if v["per"] != period(0xC000) or v["vol"] != 8:
        bad.append(f"loop: period {v['per']} volume {v['vol']}, want {period(0xC000)} and 8")

    # a one-shot: once, then silence, and the voice back to the music
    rig = Rig(lib_of(), mode, samples)
    rig.run(150, {2: [lambda d: d.play(0, A, 0xFFFF, 0, False)]})
    r = [x for x in runs(rig.heard[3]) if x[0] != SILENT]
    if r != [(A, 0, len(samples[A]) & ~1)]:
        bad.append(f"one-shot: heard {r[:4]} (want the sample once)")
    if rig.masks[-1] != 0 or not any(m == 1 << 15 for m in rig.masks):
        bad.append(f"one-shot: the voice not back to the music (masks end {rig.masks[-3:]})")

    # A quiet gap followed by more sound, then a quiet tail on a DC offset. Release
    # at the rounded last audible window plus one field as the guest continues.
    loud = bytes([64, 192]) * 128
    quiet = bytes([139, 141]) * 128
    body = loud * 6 + quiet * 22 + loud
    tailed = {A: body + quiet * 19, B: loud * 8}
    step = 0xFFFF
    cutoff = math.ceil(len(body) * period(step) / FIELD_CC[mode]) + 1
    full_end = math.ceil(len(tailed[A]) * period(step) / FIELD_CC[mode])
    rig = Rig(lib_of(), mode, tailed)
    rig.run(cutoff, {0: [lambda d: d.play(0, A, step, 0, False)]})
    rig.run(1)
    if rig.levels[A].audible_bytes != len(body):
        bad.append(f"tail threshold: end {rig.levels[A].audible_bytes}, want {len(body)} after the late burst")
    if (rig.masks[:cutoff] != [1 << 15] * cutoff or rig.masks[cutoff] or rig.driver.ch[0]["base"] != A):
        bad.append(f"tail release: want voice 3 through field {cutoff - 1}, then free while the driver plays A")

    # A late queue must not restart the cut tail. Its successor starts at the
    # first field at or after the original end and at the successor's first byte.
    rig.run(full_end + 2 - rig.field, {cutoff + 1: [lambda d: d.queue(0, B, step, 0)]})
    if any(rig.masks[cutoff:full_end]) or rig.commands[full_end].get(3) != ((B, 0), 1, 32):
        bad.append(f"late queue: want silence until field {full_end}, then a new B from byte zero")

    rig = Rig(lib_of(), mode, tailed)
    rig.run(full_end + 3, {0: [lambda d: d.play(0, A, step, 0, False), lambda d: d.queue(0, B, step, 0)]})
    r = runs(rig.heard[3])
    if len(r) < 2 or r[0] != (A, 0, len(tailed[A])) or r[1][:2] != (B, 0):
        bad.append(f"queued tail: heard {r[:3]}, want all A then B at its natural boundary")

    def skip_tail(d):
        d.play(0, A, step, 0, False)
        d.ch[0]["pos"] += (len(body) + 256) << 16

    rig = Rig(lib_of(), mode, tailed)
    rig.run(1, {0: [skip_tail]})
    if rig.masks[0] or rig.driver.ch[0]["base"] != A:
        bad.append("tail offset: a one-shot started inside its quiet tail takes a voice")

    # The final window can be short. Equal power on either side of the floor,
    # checking that the cache neither deletes a late sound nor extends the tail.
    rig = Rig(lib_of(), mode, {A: loud + bytes([125, 131]) * 10,
                              B: loud + bytes([126, 130]) * 10})
    if rig.levels[A].audible_bytes != 276 or rig.levels[B].audible_bytes != 256:
        bad.append("tail partial window: the 30 dB floor classified a short final window incorrectly")

    # a queue: B straight after A, then B repeats
    rig = Rig(lib_of(), mode, samples)
    rig.run(160, {2: [lambda d: d.play(1, A, 0xFFFF, 0, False)], 8: [lambda d: d.queue(1, B, 0xFFFF, 0)],
                  30: [lambda d: d.queue(1, B, 0xFFFF, 0)]})
    r = runs(rig.heard[3])
    nb = len(samples[B]) & ~1
    if len(r) < 3 or r[0] != (A, 0, len(samples[A]) & ~1) or r[1] != (B, 0, nb) or r[2][:2] != (B, 0):
        bad.append(f"queue: heard {r[:4]} (want A once, B straight after, B again)")

    # a play on a playing channel: the sample from its start, cut where it was
    rig = Rig(lib_of(), mode, samples)
    rig.run(120, {2: [lambda d: d.play(0, S, 0xFFFF, 0, False)], 20: [lambda d: d.play(0, S, 0xFFFF, 1, False)]})
    r = [x for x in runs(rig.heard[3]) if x[0] != SILENT]
    if len(r) != 2 or r[0][:2] != (S, 0) or r[1] != (S, 0, len(samples[S]) & ~1) or r[0][2] >= len(samples[S]):
        bad.append(f"replay: heard {r[:4]} (want S cut short, then S whole)")
    if rig.voices[3]["vol"] != 16 and rig.masks[-1]:
        bad.append(f"replay: volume {rig.voices[3]['vol']}, want 16 at shift 1")

    # Three channels, only the two loudest; after B ends the rotor returns.
    rig = Rig(lib_of(), mode, samples)
    rig.run(120, {2: [lambda d: d.play(2, R, 0xC000, 2, True), lambda d: d.play(0, A, 0xFFFF, 0, True),
                      lambda d: d.play(1, B, 0x8000, 0, False)]})
    if max(m.bit_count() for m in rig.masks) > 2:
        bad.append("limit: more than two sample voices")
    heard = lambda k: {b for _, b, _ in rig.heard[k]} - {SILENT}
    if heard(3) != {A} or heard(2) != {B, R} or heard(1) or heard(0):
        bad.append(f"loudest/return: heard {[heard(k) for k in range(4)]}, want A and B then R on two voices")

    # Stop a looping channel explicitly, before its sample ends (release control).
    rig = Rig(lib_of(), mode, samples)
    rig.run(30, {0: [lambda d: d.play(0, S, 0xFFFF, 0, True)],
                 10: [lambda d: d.play(0, SILENT, 0, 0, False)]})
    if rig.masks[-1]:
        bad.append("release: explicitly stopped loop keeps a voice")

    # Known powers, independent of the player: a longer, quieter sample must lose to
    # two short loud ones, regardless of channel order; shift 2 reverses their rank.
    shaped = {A: bytes([132, 124]) * 20000, B: bytes([160, 96]) * 4000,
              R: bytes([144, 112]) * 362, S: bytes([140, 116]) * 10000}
    rig = Rig(lib_of(), mode, shaped)
    rig.run(20, {0: [lambda d: d.play(0, A, 0x8000, 0, True),
                     lambda d: d.play(1, B, 0x8000, 2, True),
                     lambda d: d.play(2, R, 0x4F00, 0, True)]})
    sounding = {cmd[0][0] for cmd in rig.commands[-1].values()}
    if sounding != {B, R}:
        bad.append(f"loudest: heard {sounding}, want B and R over quiet long A")
    rig.run(30, {20: [lambda d: d.play(1, B, 0x8000, 3, True)]})
    # B's effective amplitude 4 ties A. Replace A with amplitude 12, so shift matters.
    rig.run(20, {50: [lambda d: d.play(0, S, 0x8000, 0, True)]})
    sounding = {cmd[0][0] for cmd in rig.commands[-1].values()}
    if sounding != {S, R}:
        bad.append(f"shift: heard {sounding}, want S and R over attenuated B")
    # A queued louder sample must re-enter even when the channel lost its voice.
    rig.run(180, {70: [lambda d: d.queue(1, B, 0x8000, 0)]})
    if B not in {cmd[0][0] for cmd in rig.commands[-1].values()}:
        bad.append("queue without voice: louder queued sample never returns")

    # Rotor starts alone, yields to two loud one-shots and returns without a new play.
    rig = Rig(lib_of(), mode, samples)
    rig.run(180, {0: [lambda d: d.play(2, R, 0x4F00, 3, True)],
                  20: [lambda d: d.play(0, A, 0xFFFF, 0, False),
                       lambda d: d.play(1, B, 0x8000, 0, False)]})
    sounding = [{cmd[0][0] for cmd in cs.values()} for cs in rig.commands]
    if sounding[10] != {R} or {A, B} not in sounding[20:80] or sounding[-1] != {R}:
        bad.append(f"rotor: did not yield and return ({sounding[10]}, {sounding[30]}, {sounding[-1]})")

    # Same sample on a second channel: retain the old voice and restart from zero.
    # The older instance must not return, even though the driver still loops it.
    rig = Rig(lib_of(), mode, samples)
    rig.run(140, {0: [lambda d: d.play(0, S, 0xFFFF, 0, True)],
                  20: [lambda d: d.play(1, S, 0xFFFF, 0, False)]})
    repeated = [(k, cs[3]) for k, cs in enumerate(rig.commands) if 3 in cs and cs[3][1]]
    if max(m.bit_count() for m in rig.masks) != 1 or len(repeated) != 2 or repeated[1][1][0] != (S, 0):
        bad.append(f"duplicate: want one voice, restarted at zero; restarts {repeated[:4]}")
    if rig.masks[-1]:
        bad.append("duplicate: older instance reappeared after the newer ended")
    # A different queued sample ends that suppression; queueing S again is a new
    # instance and must be eligible too, without an explicit driver play.
    rig.run(100, {140: [lambda d: d.queue(0, A, 0xFFFF, 0)]})
    rig.run(120, {240: [lambda d: d.queue(0, S, 0xFFFF, 0)]})
    if {cmd[0][0] for cmd in rig.commands[-1].values()} != {S}:
        bad.append("duplicate: a later queued instance stays suppressed")

    # pcm_clear (a DSP halt): every voice back; the next block starts what plays
    rig = Rig(lib_of(), mode, samples)
    rig.run(40, {2: [lambda d: d.play(2, R, 0xC000, 2, True)]})
    rig.lib.pcm_clear()
    rig.vblank()
    if rig.masks[-1] != 0:
        bad.append(f"clear: mask {rig.masks[-1]:#x} after pcm_clear")
    rig.run(30)
    if rig.masks[-1] != 1 << 15:
        bad.append(f"clear: the loop not started again (mask {rig.masks[-1]:#x})")
    return bad


# -- the recorded original ----------------------------------------------------------------
def play_channel(bl: int, eax: int, dl: int, bases: list[int]) -> int | None:
    """The channel a play (root, 0673Ah) takes, from its registers and the channels then:
    (root, 0673Ch)-(root, 0678Bh). None when it plays nothing."""
    if not bl & 0x80:
        return bl
    if bl != 0xFE:
        for k in range(3):
            if bases[k] == SILENT:
                return k
    for k in range(3):
        if bases[k] == eax:
            return k
    return None if dl >= 1 else 0


def record(milestone: str) -> dict:
    import host386 as H
    import uc as U
    path = ROOT / f"tmp/test/pcm-record-{milestone}.json"
    if path.exists():
        return json.loads(path.read_text())
    ref = H.Reference(milestone)
    host = H.Host(ref, False)
    e = host.e
    st = host.st
    out = {"blocks": [], "calls": []}

    def ds() -> int:
        return (host.u32(H.GUEST + st["G_DSH"]) - H.GUEST) & 0xFFFFFFFF

    def rd32(a):
        return int.from_bytes(e.read(H.GUEST + a, 4), "little")

    def rd16(a):
        return int.from_bytes(e.read(H.GUEST + a, 2), "little")

    def chans():
        d = ds()
        res = []
        for c in range(3):
            nxt, nstep = rd32(d + 0x420A + 4 * c), rd32(d + 0x4216 + 4 * c)
            res.append(dict(base=rd32(d + 0x41E6 + 4 * c), lim=rd32(d + 0x41F2 + 4 * c),
                            pos=rd32(d + 0x41FE + 4 * c), step=rd32(d + 0x41DA + 4 * c),
                            next=nxt, nstep=nstep, nlim=0 if nxt == SILENT or not nstep else rd16(d + nxt),
                            shift=e.read(H.GUEST + d + (0x5309, 0x5333, 0x535F)[c], 1)[0] & 31,
                            nshift=e.read(H.GUEST + d + 0x4225 + c, 1)[0] & 31))
        return res
    labels = {host.leaders[0x6AB0]: "mix", host.leaders[0x673A]: "play", host.leaders[0x6806]: "queue"}

    @U.CODE_CB
    def at(h, addr, size, user):
        try:
            kind = labels[addr]
            if kind == "mix":
                out["blocks"].append(chans())
            else:
                r = {n: e.reg_read(U.M68K[m]) & 0xFFFFFFFF for n, m in
                     (("eax", "d0"), ("ecx", "d1"), ("edx", "d2"), ("ebx", "d3"))}
                out["calls"].append(dict(kind=kind, block=len(out["blocks"]), **r, state=chans()))
        except Exception as x:                  # a harness error is a failure
            host.fail(f"harness error: {x!r}")
            e.stop()
    for lab in labels:
        e.hook_range(U.HOOK_CODE, at, lab, lab)
    host.run(milestone, 7200)
    if host.problem:
        raise SystemExit(f"PCM FAIL: the lockstep of {milestone}: {host.problem}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out))
    return out


def recorded(lib, milestone: str) -> tuple[list[str], str]:
    rec = record(milestone)
    lib.pcm_init(None, 0)
    calls_by = {}
    for c in rec["calls"]:
        calls_by.setdefault(c["block"], []).append(c)
    def resolve(base, lim, out, gen):
        out[0] = Sample(0x1000, 2, Levels(0, 2))
        return 1
    stub = RESOLVE(resolve)
    bad = []
    counts = {START: 0, LATCH: 0, "plays": 0, "queues": 0}
    for k, blk in enumerate(rec["blocks"]):
        played, queued = set(), set()
        for c in calls_by.get(k, []):
            s = c["state"]
            bases = [x["base"] for x in s]
            bl, dl = c["ebx"] & 0xFF, c["edx"] & 0xFF
            if c["kind"] == "play":
                ch = play_channel(bl, c["eax"], dl, bases)
                if ch is not None:
                    played.add(ch)
                    counts["plays"] += 1
            else:
                ch = bl
                step = c["ecx"]
                if ch < 3:
                    counts["queues"] += 1
                    x = s[ch]
                    if bases[ch] == SILENT:
                        played.add(ch)          # a queue on an idle channel plays (root, 06849h)
                    elif (x["next"], x["nshift"]) != (c["eax"], dl) or (step and step != x["nstep"]):
                        queued.add(ch)
        if k:
            for ch in range(3):
                x, y = blk[ch], rec["blocks"][k - 1][ch]
                if (x["next"], x["nshift"]) == (y["next"], y["nshift"]) and x["nstep"] != y["nstep"]:
                    queued.add(ch)          # the rotor's pitch, written directly
        st = (Chan * 3)(*[Chan(**x) for x in blk])
        lib.pcm_block(st, RATE, stub)
        acts = list((C.c_uint8 * 3).in_dll(lib, "pcm_action"))
        for ch in range(3):
            x = blk[ch]
            audible = lambda b, s, li: b != SILENT and s and li > 5  # noqa: E731
            at_end = (x["pos"] >> 16) >= x["lim"] and x["base"] != SILENT
            on = audible(x["next"], x["nstep"], x["nlim"]) if at_end else audible(x["base"], x["step"], x["lim"])
            want_start = ch in played and on
            if acts[ch] == START:
                counts[START] += 1
            if acts[ch] == LATCH:
                counts[LATCH] += 1
            if k == 0:
                continue                        # the first block: no prediction yet
            if (acts[ch] == START) != want_start:
                bad.append(f"{milestone} block {k} channel {ch}: action {acts[ch]}, a play {'' if ch in played else 'not '}"
                           f"made, audible {bool(on)}")
            elif acts[ch] == LATCH and ch not in queued:
                bad.append(f"{milestone} block {k} channel {ch}: a latch with no queue changing the next")
            elif ch in queued and on and ch not in played and acts[ch] != LATCH:
                bad.append(f"{milestone} block {k} channel {ch}: a queue changed the next, action {acts[ch]}")
    summary = (f"{milestone}: {len(rec['blocks'])} blocks, {counts['plays']} plays and {counts['queues']} queues; "
               f"{counts[START]} starts and {counts[LATCH]} latches")
    return bad, summary


PLANTS = [
    ("PCM_PREDICT", "the prediction ignores a channel's end (advance)"),
    ("PCM_LATCH", "a queued sample never latched"),
    ("PCM_RELEASE", "a silenced channel keeps its voice"),
    ("PCM_VOICE", "every channel on voice 3"),
    ("PCM_POWER", "all samples have the same power"),
    ("PCM_LIMIT", "all three channels take voices"),
    ("PCM_LOUDEST", "channel order instead of loudness"),
    ("PCM_SHIFT", "volume shifts ignored in ranking"),
    ("PCM_RETURN", "a displaced sample cannot return"),
    ("PCM_DUPLICATE", "a repeated sample takes another voice"),
    ("PCM_TAIL_THRESHOLD", "the sample scan misses the quiet tail"),
    ("PCM_TAIL_RELEASE", "a one-shot keeps its voice past the cutoff"),
    ("PCM_TAIL_QUEUED", "the cutoff is applied to a queued sample"),
    ("PCM_TAIL_REPLAY", "a late queue brings back the previous sample's tail"),
    ("PCM_TAIL_SKIP", "a partial start ignores its offset when setting the cutoff"),
]


def check(plant: str | None, quiet: bool) -> list[str]:
    bad = []
    power_lib = build(plant)
    for values in ([], [-128] * 65530, [0] * 700, [-32, 16, 0, 127], [1, -1] * 55):
        buf = bytes(x + 128 for x in values)
        want = sum(x * x for x in values) // len(values) if values else 0
        levels = Levels()
        power_lib.pcm_measure(buf, len(values), C.byref(levels))
        got = levels.power
        if got != want:
            bad.append(f"sample power: {got}, want mean square {want}")
    for mode in (0, 1):
        bad += [f"{'NTSC' if mode else 'PAL'} {b}" for b in synthetic(lambda: build(plant), mode)]
    lib = build(plant)
    for m in RECORD:
        b, summary = recorded(lib, m)
        if not quiet:
            print(summary)
        bad += b[:5] + ([f"... {len(b) - 5} more"] if len(b) > 5 else [])
    return bad


def main() -> int:
    if "--sabotage" in sys.argv:
        missed = []
        for name, what in PLANTS:
            bad = check(name, True)
            print(f"plant {name} ({what}): {'caught: ' + bad[0] if bad else 'MISSED'}")
            if not bad:
                missed.append(name)
        print(f"pcm_paula sabotage: {len(PLANTS) - len(missed)} of {len(PLANTS)} caught")
        return 1 if missed else 0
    bad = check(None, False)
    for b in bad:
        print(b)
    print("PCM_PAULA " + ("FAIL" if bad else "PASS"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
