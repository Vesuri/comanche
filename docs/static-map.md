# Static and live map (gate 2)

The map of COMANCHE.EXE's code, the external surface it reaches, and the sync set the
translator and every host reference take interrupts at. Addresses are (root, offset):
offsets in the unpacked load image (`tools/root_model.py`). In 32-bit code the offset
is EIP + 1800h, and a DS offset is root offset − 1800h.

| Command | What it does |
|---|---|
| `make map-corpus` | the milestones of `reference/milestones.csv`, kept as `ref/dosbox/runs/map-*` traces with the read watch on the frame counter and its neighbours (`tools/reference.py --read-watch COMANCHE.EXE+1b66c:12`); every pin is checked as in gate 1 |
| `make map` | `tools/sweep.py` (the map, the agreement with the traces, the frame counter, the sync set), `tools/code_writes.py` (writes into executed code) and `tools/surface.py` (interrupts, ports, VGA); MAP, CODE WRITES and SURFACE PASS; outputs in `tmp/map` |
| `make map-sabotage` | `tools/test_map.py`: 14 planted defects, each caught by the named check |

The tracer's map features are `tools/patches/dosbox-x-com-map.patch`:
- executed bytes carry their code mode;
- executed bytes outside the modules are recorded;
- writes are watched above 1 MB, and a read watch is available;
- interrupts taken in protected mode are attributed through the IDT and GDT;
- a protected-mode interrupt taken at a poll point is reported to the gate.

## Coverage

MEASURED on the corpus, 26 milestones from boot to flight, the radar display (F2), the
joystick's calibration and flight (m13, m14), the gameplay milestones (m15–m19: every
weapon and display, the clouds, the large pixels, Abort Mission, Exit to DOS) and the
menus' other screens (m20–m26: the overview, Detail High and Low, About, Your Stats, the
demo, the credits), against the
387,591-byte root:

| Pass | Decoded bytes | Executed bytes |
|---|---|---|
| Static seeds only: the entries, the protected-mode entry, the IDT's 256 gates and `annotations/entries.csv` | 105,686 | — |
| Static and traced starts | 121,703 | 108,419 |

The static descent alone decodes 89% of the executed instruction starts (`tools/sweep.py`'s
static-only pass against the traced classes). It follows:
- fall-through and direct transfers;
- far transfers, classed by relocation word (a real-mode segment) or by selector (10h, 20h);
- the constants loaded before `jmp/call reg`, a `push imm` return address, and the
  annotated computed-jump table;
- code pointers stored as immediates, to a fixpoint.

`annotations/entries.csv` seeds code that neither a trace nor a gate of the last
protected-mode snapshot reaches, in its mode; such a seed is no gate, though the loops of
the code it reaches are loop heads like any others. Its first row is the early IDT's IRQ1
stub at (root, 309Ch), `int 41h; iretd`: until
(root, 30FDh) installs the game's keyboard handler, gate 09h leads there, and INT 41h's
gate (root, 0E00h) reflects the interrupt to real mode's `int 09h`, the BIOS's handler
(the live runtime's keyboard, [translator design](translator-design.md#comanches-runtime-p5)).
The other thirteen are the entries of four code-pointer tables whose index range the code
bounds (DERIVED, each row's reason). An untraced entry of such a table was a stop in
play: F2's radar at (root, 8FA0h), now in the m12 route, stopped the A1200 image. Each is
a `call reg` loaded from `[index*4+table]`:
- the left display's routine (root, 0EF2Ah, 0EF67h), indexed by the mode F1–F6 select
  (0–5): F4, F5 and F6's routines, traced since m15-weapons;
- the weapon's routine (root, 1AAB7h), indexed by the weapon (0–5, stepped with wraps):
  weapons 0 and 5, traced since m15-weapons;
- an object type's routine (root, 081D5h), indexed by a type stored only below 0Ah:
  types 4, 5, 8 and 9, which no milestone meets;
- the view's coordinate routine (root, 09602h, 1207Dh), indexed from 1 by the view the
  number keys select (1–8; entry 0 unused): views 2–5, which no milestone selects (the
  owner's key 2 stopped the A1200 image at (root, 9490h), 2026-11-30).

`tools/table_survey.py` lists every indirect site fed by such a table load (`mov reg,
[index*4+table]`, entry 0 allowed unused). After these rows its other undecoded entries
are dwords past the tables (zeros and data), so no further bounded table has an undecoded
entry (DERIVED). Two sites it does not parse are bounded by hand (DERIVED, 2026-11-30):
(root, 2D6BBh) `jmp [ebx*4+2C9D5h EIP]` after `cmp bl,5`, whose undecoded entries 1, 4
and 5 are other sound devices' routines (INFERRED: the traced one drives the AdLib's
388h) that the installed configuration ([546Ah EIP],
read only) does not select; and the command dispatcher's `call [ebx+2C8B9h EIP]` (root,
2D4BAh), passed only commands 30h–80h, whose undecoded entries 0–2 and 7 no caller
selects; the other indirect sites take
targets set at run time, which only milestones cover: `tools/route_gain.py` counts the
decoded starts and indirect sites no milestone reaches (3,408 starts and 1 of 377 sites,
MEASURED; [open work](open-work.md)).

Agreement (`tools/sweep.py`, MAP PASS):
- every traced start is a decoded start in its traced mode, and no executed byte is
  unclassified;
- there are no conflicts outside the self-modified regions;
- every traced root edge has a static reason;
- every executed byte outside the root and the LZEXE stub is in the BIOS area: DOSBox-X's
  callbacks and BIOS at C0000h and above, the XMS entry at C4000h among them.

The static map has 377 indirect sites (`tmp/map/indirect.csv`, with their traced targets),
50 mode switches and 578 loop heads.

## The extender

MEASURED (traces) and DERIVED (decoded code). The game is its own DOS extender, with three code modes:
- **Real mode:** the startup, XMS and A20 (below), the DOS calls, and the exit to DOS:
  (root, 0C06h) leaves protected mode, restores the vectors (14F0h), frees the XMS block
  through a routine reached by `call ax` from cs:[872h] ((root, 0CC0h), m19-exit), restores
  INT 24h (1552h) and ends with INT 21h 4Ch at 0C67h.
- **16-bit protected mode:** selector 10h, base at load. The thunks and reflector gates.
- **32-bit protected mode:** selector 20h, base at load + 1800h. The game.

| Piece | Where |
|---|---|
| GDT, IDT | (root, 0), (root, 70h); 256 gates, 236 into 32-bit code and 20 into 16-bit code (gates 30h–32h, 40h–50h); 208 share the default entry (root, 2CA1h) |
| Into protected mode | `mov cr0, eax` after `or eax, 1` at (root, 0BB5h), then `jmp 20h:1538h` at (root, 0C01h) to the protected-mode entry (root, 2D38h) |
| Thunks | 23 real-to-16-bit and 23 16-bit-to-real `mov cr0, eax` sites, 60h apart from (root, 0D5Ch); one 32-to-16-bit `jmp 10h:0C06h` at (root, 30F6h); 16-bit to 32-bit through `jmp 20h:offset` at (root, 1669h–16FDh), whose offset the 32-bit code writes before switching down (self-modified, below) |
| Reflector | INT 21h in 32-bit code enters the gate at (root, 30E0h), whose `int 31h` enters the 16-bit gate (root, 13EEh). That gate switches to real mode and calls DOS (5,930 calls, every one). INT 22h: (root, 30E4h) → INT 32h → (root, 1478h), 17 calls. INT 40h: (root, 0DA0h), 17 calls. Before the game's handlers, gates 08h–17h lead to stubs from (root, 3098h), `int 40h+n; iretd`, whose gates reflect IRQ n to real mode |
| Hardware interrupts in protected mode | IRQ0 → (root, 3098h), (root, 3530h): 31,239; IRQ1 → (root, 3390h): 877; IRQ7 (Sound Blaster) → (root, 38A0h): 2,271 |
| Hardware interrupts in real mode | IRQ0 → (root, 1620h), IRQ7 → (root, 16B0h), before protected mode; IRQ1 → (root, 1590h) during a DOS call (once, the abort's roster write in m18): it switches up, enters the keyboard handler (root, 3390h) through `jmp 20h:offset` (self-modified, below) and switches back |
| XMS and A20 | real mode, (root, 0C69h–0CBFh): `lcall cs:[6Ch]` at (root, 0C7Ah, 0C81h, 0CA1h, 0CADh) into the driver at C4000h: A20 on, largest block, allocate, lock ([feasibility](feasibility.md#memory-open-work-4b)) |

## Surface

MEASURED, corpus totals (`tools/surface.py`, SURFACE PASS):
- every traced port access comes from a decoded `in`/`out` with the same immediate port;
- every traced software interrupt comes from a decoded `int` with the same vector;
- 93 static `int` sites, 33 of them traced; 229 port sites, 215 of them traced.

| Vector | Mode | Kind | Count | Handler |
|---|---|---|---|---|
| 08h | real | hardware / INT | 262 / 17 | (root, 1620h), BIOS |
| 08h | pm32 | hardware | 31,239 | (root, 3098h), (root, 3530h) |
| 09h | real / pm32 | hardware | 1 / 877 | (root, 1590h) / (root, 3390h) |
| 0Fh | real / pm32 | hardware | 1 / 2,271 | (root, 16B0h) / (root, 38A0h) |
| 10h, 1Ch, 2Fh | real | INT | 233, 35, 36 | BIOS, DOS |
| 1Ah | real | INT | 1 | the BIOS clock, from DOSBox-X's DOS inside the abort's create (not the game's) |
| 21h | real | INT | 6,058 | DOS |
| 21h, 22h | pm32 | INT | 5,930, 17 | the reflector (above) |
| 31h, 32h, 40h | pm32 | INT | 5,930, 17, 17 | the 16-bit gates |

| Device | Ports |
|---|---|
| VGA | 3C0h, 3C4h/3C5h, 3C8h/3C9h, 3CEh/3CFh, 3D4h/3D5h, 3DAh (206.0 M reads: the retrace polls) |
| AdLib OPL | 388h/389h |
| Sound Blaster | 226h, 22Ah, 22Ch, 22Eh |
| DMA channel 1 | 02h, 03h, 0Ah–0Ch, page 83h |
| PIC, PIT, port 61h | 20h/21h; 40h, 42h, 43h; 61h |
| keyboard, gameport | 60h; 201h (the buttons at each IRQ0; the one-shots in m13 and m14) |

The MPU-401 is not reached with this configuration. VGA memory is reached from 177 sites
(250.1 M writes, 7.7 M reads), all in 32-bit code, listed in `tmp/map/vga-sites.csv`
(the map fails on a site that is not a decoded instruction): 90 byte `mov`s and 87 string
operations (45 16-bit `stos`, 10 byte `stos`, 9 byte and 8 dword `rep movs`, 7 byte
`rep stos`, 6 byte `movs`, 2 word `rep movs`). The generated code reaches the window only
through them ([translator design](translator-design.md#comanches-runtime-p5)).

## Memory above 1 MB

MEASURED (`high-writes.csv`: the last writer per byte at 110000h and above). Every write
there comes from the game's 32-bit code:
- up to 14AEA5h in the menus;
- up to 3CA14Dh in the mission and in flight;
- up to 3DF2E0h in the attract flights, that is 2.8 MB of the 3,008 KB XMS block.

The main writers are (root, 2D493h), (root, 17D34h), (root, 17D01h) and (root, 177DCh).
The target's 8 MB covers this (design).

## Code writes

MEASURED (`tools/code_writes.py`, CODE WRITES PASS). Each write into an executed
instruction's bytes is classed as:
- the LZEXE stub's unpack: 106,803 bytes;
- DOS or BIOS: none;
- inside an `annotations/self-modifying.csv` region: 1,616 bytes in 626 instructions, all
  of them immediates or displacements (no opcode or ModRM byte is written).

Every other write by the game into an executed instruction fails the check. Game writes
beside executed instructions are data: 141,762 bytes.

| Region | What is written |
|---|---|
| (root, 15D9h–15DDh) | the offset of the real-mode IRQ1 handler's `jmp 20h:offset`, stored once at startup |
| (root, 1669h–16FDh) | the offset of the 16-to-32-bit `jmp 20h:offset` thunks |
| (root, 6B07h–6B99h) | shift counts, immediates and one displacement of a pixel loop |
| (root, C7E2h–EBC5h) | the unrolled column renderer: 192 displacements and 192 `add ch, imm8` immediates, set per frame |
| (root, 10BB2h–12005h) | the large-pixel column renderer (m17): 96 displacements and 96 `add ch, imm8` immediates, set per frame |
| (root, 1DA32h–1E187h) | a second unrolled run: 40 displacements |

The other annotations:
- `annotations/inline-args.csv`: the callees that return past a file name after the
  call. Four are MEASURED; (root, 175D0h), the file write, is DERIVED.
- `annotations/computed-jumps.csv`: the renderer's `jmp ebx` table at (root, 8480h),
  with 256 entries (109 traced, all of them decoded through the row; the generator makes
  each a leader).

The map fails if a row matches no decoded site, or if a traced target lies outside its table.

## The frame counter

[19E74h], at (root, 1B674h), is written only by the page flip, at (root, 1742Ah): every
10 frames it copies the tick counter [19E6Ch]. No game code reads it in any of the 11
milestones, flight included. The read watch over (root, 1B66Ch–1B677h) sees the control
reads of the counter's neighbours:
- (root, 3542h), the IRQ0 handler, reads [19E6Ch];
- (root, 17416h), (root, 1741Ch) and (root, 17425h), the page flip, read [19E70h] and [19E6Ch].

The only decoded instruction that names [19E74h] is the write. So the game does not scale
motion by a measured frame rate; motion is per frame (DERIVED). The only reader in the
corpus is the LZEXE stub's copy, during the unpack.

## The sync set

The sync set (port plan F1, `tools/sweep.py sync_points`) is derived from the static map, so
that traces found later cannot change it. It holds:
- every loop head of the decoded root: the target of a backward direct branch in the
  same mode, excluding indirect, switch and table sites (578);
- every mode switch (50);
- every IDT gate entry (49 distinct).

That makes 677 points, written as `tmp/map/poll-points.csv` in the tracer's `COM_POLLS`
format. Their fingerprint is frozen in `manifest/sync-set.txt`:
`polls=7a91d7cfed46083e`, the tracer's FNV-1a over that file (re-frozen twice in step 13:
for the loops of the radar display's code, which only the F2 route reaches, and of the
nine table entries above; then for the two mode switches of the real-mode IRQ1
handler at (root, 1590h), which only m18-abort reaches, a key arriving while the game is
in real mode: it enters the 32-bit keyboard handler (root, 3390h) through a self-modified
`jmp 20h:offset` and returns to real mode). The joystick's
milestones left it unchanged: their axis loop, (root, 1A2B4h), was already a static loop
head; so did the other gameplay milestones, whose code was decoded already (MEASURED).
The fourteen earlier host references' pins came out equal under the new set (MEASURED). `make map` fails on any
difference. `tools/sweep.py --freeze` records a deliberate change, batched with others, and
every host reference is then re-recorded.

The control is the tracer under the gate (`pc_run.py --polls tmp/map/poll-points.csv`),
which takes hardware interrupts only at these points:
- it reports the same `polls=` digest;
- it runs the m11 route from boot to flight, m12's on to the radar display, m13's
  and m14's through the joystick's calibration to flight on the stick and the throttle,
  m15–m18's through the weapons, both detail renderers and the abort to the title,
  m19's out to DOS, and m20–m26's through the menus' other screens;
- it takes 1,967 interrupts in m11, 2,118 in m12, 2,930 in m13, 3,160 in m14, 4,028 in
  m15, 2,153 in m16, 2,161 in m17, 1,915 in m18, 1,901 in m19, 1,217 in m20, 2,234 in m21, 2,146
  in m22, 1,915 in m23, 1,046 in m24, 1,476 in m25 and 1,145 in m26 (MEASURED, `make
  host-ref`: its `irq` events).

The translator's poll points (P3, P4) are this set.
