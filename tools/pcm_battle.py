#!/usr/bin/env python3
"""P7's sample/music voice census on the cycle-exact 68030 (perf_flight.py's machine).

  make t-pcm-battle
  pcm_battle.py OUT [--exe EXE --elf ELF] [--baseline]
  pcm_battle.py --analyse LOG [--baseline]

The m07-m10 menu route, X for rockets, then Space every 50 fields twenty times.
Count each field from X (4900) through 300 fields after the last Space (6200):
FM_RESERVE at fm_field's entry counts the sample voices; po_field's commands count
music voices (unlent, nonzero volume and loop). Report the whole window, firing
(first through last Space) and the next 300 fields. This route also has to release
a voice early on a quiet tail. No wall-time measure.

The reference is 0364501's image: 2.39 sample voices over the window, three in half
its fields; 1.4 music voices while firing, then 1 (MEASURED, docs/feasibility.md).
--baseline reports an old image/log without enforcing the current audio rules. Every
run needs all key makes/releases, the mission's files, every field in both taps and
an explicit end; a timeout or a partial log fails. Output is never overwritten.
--self-test plants missing keys/files/fields/end, a third sample voice, lost music
and a missing quiet-tail release in a positive log. Each must fail the analyser.
Written for this project, after tools/perf_keys.py and the P7 battle probe.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import perf_flight as F

ROOT = F.ROOT
KEYS = ['1600:44', '+300:4C', '+100:4C', '+100:44', '+400:44', '+400:44',
        '+400:44', '+600:44', '+1000:32'] + ['+50:40'] * 20
START, FIRST, LAST, END = 4900, 4950, 5900, 6200
REFERENCE = {'commit': '0364501', 'samples_mean': 2.39,
             'music_firing': 1.4, 'music_after': 1.0}


def fixture(check_tails: bool = False) -> str:
    text = '''set pagination off
set confirm off
break *rt_stop
commands
  silent
  printf "BATTLE_STOP\\n"
  x/s *(char **)($sp+4)
  quit 1
end
break Comanche::handBack
commands
  silent
  printf "BATTLE_EARLY_EXIT %s\\n", amiga386_log
  quit 1
end
break *plat_open
commands
  silent
  printf "OPEN %u %s\\n", amiga_frames, *(char **)($sp+4)
  continue
end
break *amiga_key
commands
  silent
  printf "KEY %u %x %u\\n", amiga_frames, *(unsigned *)($sp+4), *(unsigned *)($sp+8)
  if amiga_frames == 4900 && *(unsigned *)($sp+4) == 0x32 && !*(unsigned *)($sp+8)
    enable $fm_bp $po_bp
  end
  continue
end
break *fm_field
set $fm_bp = $bpnum
commands
  silent
  printf "FM %u %x\\n", amiga_frames, *(unsigned *)($sp+12) & 0xffff
  continue
end
break *po_field
set $po_bp = $bpnum
commands
  silent
  set $v = (struct fm_voice *) *(unsigned *)($sp+4)
  set $lent = *(unsigned *)($sp+8) & 0xff
  set $music = 0
  set $i = 0
  while $i < 4
    if !(($lent >> $i) & 1) && $v[$i].volume && $v[$i].loop
      set $music = $music + 1
    end
    set $i = $i + 1
  end
  printf "VOICES %u %x %u\\n", amiga_frames, $lent, $music
  if amiga_frames >= 6200
    printf "BATTLE_END %u\\n", amiga_frames
    printf "COM_PERF_OK\\n"
    quit 0
  end
  continue
end
disable $fm_bp $po_bp
continue
'''
    if check_tails:
        text = text.replace('break *fm_field', 'set $tails = -1\nbreak *fm_field', 1)
        start = '  printf "FM '
        text = text.replace(start, '  if $tails == -1\n    set $tails = (int) pcm_tail_releases\n  end\n' + start, 1)
        finish = '    printf "BATTLE_END '
        text = text.replace(finish, '    printf "TAIL_RELEASES %u\\n", pcm_tail_releases - $tails\n' + finish, 1)
    return text


def analyse(lines: list[str], baseline: bool = False, check_tails: bool = False) -> dict:
    keys, opens, fm, voices = [], [], {}, {}
    end = False
    tail_releases = []
    for x in lines:
        w = x.split()
        if x.startswith('KEY '):
            keys.append((int(w[1]), int(w[2], 16), int(w[3])))
        elif x.startswith('OPEN '):
            opens.append((int(w[1]), w[2]))
        elif x.startswith('FM '):
            f = int(w[1])
            if f in fm:
                raise ValueError(f'duplicate FM field {f}')
            fm[f] = int(w[2], 16) >> 12
        elif x.startswith('VOICES '):
            f = int(w[1])
            if f in voices:
                raise ValueError(f'duplicate voice field {f}')
            voices[f] = (int(w[2], 16), int(w[3]))
        elif x == f'BATTLE_END {END}':
            end = True
        elif x.startswith('TAIL_RELEASES '):
            tail_releases.append(int(w[1]))
        elif x.startswith(('BATTLE_STOP', 'BATTLE_EARLY_EXIT')):
            raise ValueError(x)
    expected, field = [], 0
    for item in KEYS:
        when, raw = item.split(':')
        field = field + int(when[1:]) if when.startswith('+') else int(when)
        expected.append((field, int(raw, 16)))
    if [(f, r) for f, r, up in keys if not up] != expected:
        raise ValueError('missing or different key makes')
    releases = [(r, up) for _, r, up in keys if up]
    if releases != [(r, 1) for _, r in expected]:
        raise ValueError('missing or different key releases')
    for name in ('MISSION.DTA', 'MUSDAY.RLE', 'SKY2.RLE', 'CONSOL1S.DTA'):
        if not any(2500 <= f < START and n == name for f, n in opens):
            raise ValueError(f'mission file not opened: {name}')
    fields = set(range(START, END + 1))
    if not end or 'COM_PERF_OK' not in lines:
        raise ValueError('no positive completion')
    if set(fm) != fields or set(voices) != fields:
        raise ValueError('missing fields in the two voice taps')
    if any(fm[f] != voices[f][0] for f in fields):
        raise ValueError('FM reserve and backend lent masks differ')
    if any(fm[f] & ~15 or not 0 <= voices[f][1] <= 4 - fm[f].bit_count() for f in fields):
        raise ValueError('invalid voice counts')
    def mean(values):
        return sum(values) / len(values)
    result = {'fields': len(fields), 'samples_mean': mean([fm[f].bit_count() for f in sorted(fields)]),
              'samples_max': max(m.bit_count() for m in fm.values()),
              'three_sample_fields': sum(m.bit_count() == 3 for m in fm.values()),
              'music_firing': mean([voices[f][1] for f in range(FIRST, LAST + 1)]),
              'music_after': mean([voices[f][1] for f in range(LAST + 1, END + 1)])}
    if not baseline:
        if result['samples_max'] > 2:
            raise ValueError('more than two sample voices')
        if result['music_firing'] <= REFERENCE['music_firing'] or result['music_after'] <= REFERENCE['music_after']:
            raise ValueError('music voice counts did not improve over 0364501')
    if check_tails:
        if len(tail_releases) != 1 or tail_releases[0] < 1:
            raise ValueError('no early voice release on a quiet tail')
        result['tail_releases'] = tail_releases[0]
    return result


def self_test() -> None:
    lines, field = [], 0
    for item in KEYS:
        when, raw = item.split(':')
        field = field + int(when[1:]) if when.startswith('+') else int(when)
        lines += [f'KEY {field} {raw.lower()} 0', f'KEY {field + 5} {raw.lower()} 1']
    lines += [f'OPEN 4000 {n}' for n in ('MISSION.DTA', 'MUSDAY.RLE', 'SKY2.RLE', 'CONSOL1S.DTA')]
    for f in range(START, END + 1):
        lines += [f'FM {f} c000', f'VOICES {f} c 2']
    lines += ['TAIL_RELEASES 1', f'BATTLE_END {END}', 'COM_PERF_OK']
    analyse(lines, check_tails=True)
    plants = {'key': [x for x in lines if x != 'KEY 4950 40 0'],
              'release': [x for x in lines if x != 'KEY 4955 40 1'],
              'mission': [x for x in lines if 'MISSION.DTA' not in x],
              'field': [x for x in lines if x != 'FM 5000 c000'],
              'end': [x for x in lines if not x.startswith('BATTLE_END')],
              'cap': [x.replace('FM 5000 c000', 'FM 5000 e000').replace('VOICES 5000 c 2', 'VOICES 5000 e 1') for x in lines],
              'music': [x[:-1] + '1' if x.startswith('VOICES ') else x for x in lines],
              'tail': ['TAIL_RELEASES 0' if x == 'TAIL_RELEASES 1' else x for x in lines]}
    for name, planted in plants.items():
        try:
            analyse(planted, check_tails=True)
        except ValueError as e:
            print(f'battle plant {name}: caught ({e})')
        else:
            sys.exit(f'battle plant {name}: MISSED')
    print('PCM_BATTLE SELF-TEST PASS')


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('out', type=Path, nargs='?')
    ap.add_argument('--exe', type=Path, default=ROOT / 'amiga/out/Comanche.exe')
    ap.add_argument('--elf', type=Path, default=ROOT / 'amiga/out/Comanche.elf')
    ap.add_argument('--analyse', type=Path)
    ap.add_argument('--baseline', action='store_true')
    ap.add_argument('--self-test', action='store_true')
    ap.add_argument('--timeout', type=int, default=1800)
    args = ap.parse_args()
    if args.self_test:
        self_test()
        return 0
    if args.analyse:
        lines = args.analyse.read_text().splitlines()
        inputs = {}
    else:
        if args.out is None:
            ap.error('OUT required for a run')
        out = args.out.resolve()
        if out.exists():
            sys.exit(f'{out} exists; never overwrite a measurement')
        inputs = {'fs-uae': F.check_emulator(), 'keys': KEYS,
                  'sha256': {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in (args.exe, args.elf)}}
        out.mkdir(parents=True)
        lines = F.run_fixture(args, out, out / 'run', fixture(not args.baseline), com_args='KEYS=' + ','.join(KEYS))
    try:
        result = analyse(lines, args.baseline, check_tails=not args.baseline)
    except ValueError as e:
        print(f'PCM_BATTLE FAIL: {e}')
        return 1
    print(json.dumps(result, indent=2))
    print(f'0364501: {json.dumps(REFERENCE)}')
    if not args.analyse:
        (out / 'voices.json').write_text(json.dumps(dict(inputs=inputs, result=result, reference=REFERENCE), indent=2) + '\n')
    print('PCM_BATTLE PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
