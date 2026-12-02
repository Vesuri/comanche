# WHDLoad slave

`whdload/ComancheSlave.s` (`make whdload` writes `build/whdload/`), copied from X-Wing's
`whdload/XWingSlave.s` at `eecf1ba`, itself from Secret Weapons of the Luftwaffe's
([upstream](upstream.md)). X-Wing's and SWOTL's `docs/whdload.md` hold the reasons behind
each rule kept here; the merged rules are in AmigaXDev's
`docs/playbooks/new-port-playbook.md` §13. Test: `tools/test_whdload.py` (`make
test-whdload`). Packaging: [release](release.md).

## Model

- **Kickemu:** `kick31.s` boots Kickstart 3.1 in WHDLoad's space. `BOOTDOS` and `HDINIT`
  mount `slv_CurrentDir` (`data`) through kickfs.
- **Start:** `_bootdos` loads `data/Comanche` (the stripped release image), locks the
  current drawer as PROGDIR, and runs the image through `RunCommand` with a 16 KiB stack
  and an empty argument line. The same image runs from a Shell and from Workbench.
- **Failure:** a nonzero result gives `TDREASON_FAILMSG` ("Comanche stopped"): the image
  returns 20 after a runtime stop (`src/main.cpp`) and when it cannot start. A missing
  executable gives `TDREASON_DOSREAD`.
- **Header:** `slv_Version` 17, with `WHDLF_NoError|WHDLF_ReqAGA|WHDLF_Req68020`;
  `BLACKSCREEN`, `INITAGA`, `SEGTRACKER` and `NO68020`; no `STACKSIZE` (kick31's A600
  patch); an empty `slv_config`.
- **Quit key:** keypad `(` (`$5a`, the PC's Num Lock in `Input.cpp`'s table). Del and
  Help are the game's F11 and F12 (owner, 2026-11-30), and every other key the PC has is
  mapped. Num Lock is the PC key a flight game least needs (INFERRED: no milestone presses
  it, and its use in the game's key handling is not mapped).
- **Caches:** `CACHE`. `_bootdos` reads CACR and, if the instruction cache is off
  (WHDLoad without the MMU), sets `CACHECHIP`'s value.

## Memory

- **Reservation:** `CHIPMEMSIZE` `$200000`; `FASTMEMSIZE` `$600000`, so ExpMem is 6.5 MiB
  with the Kickstart image.
- **Free low-water marks (MEASURED, 2026-12-02):** the `MemFree` slave (`make -C whdload
  memfree FASTSIZE=<bytes>`, decimal; `tools/test_whdload.py --mode run --slave ...`) on
  the 68030 model without MMU, Kickstart 40.68, 3,000 fields from the start (the logo, the
  title and the attract flights, their sound played):
  - `FASTMEMSIZE` `$680000` on the preset's memory: 1,368,056 bytes Fast, 1,492,968 Chip;
  - `FASTMEMSIZE` `$600000` on 8 MiB Zorro II alone (`--fast 8192 --z3 0`): 843,768
    bytes Fast, 1,492,968 Chip.

  The digital channels' Chip pool (320 KiB, `Audio.cpp`, open work 16o) takes 311,296
  bytes of Chip more than 0.2's stream did and 5,208 bytes of Fast (0.2's image under the
  same slaves: 1,373,264 and 848,976 Fast, 1,804,264 Chip).

  The guest's memory is one fixed block (4 MiB of guest RAM and the state block,
  `platform386.c`) and the sound's Chip pools are fixed too (the banks copied into the
  channels' pool, never allocated), so flight allocates nothing
  the attract does not (DERIVED from the allocation sites).
- **Host:** WHDLoad runs the game on an 8 MiB Zorro II machine, the 8 MB target
  (`docs/design.md`, Memory).

## Tests

`tools/test_whdload.py` uses FS-UAE with WHDLoad, Kickstart 3.1 A1200 and the original
installer's tree as `data/`:

| Mode | Slave | Checks |
|---|---|---|
| `smoke` | AmigaXDev's shared `SmokeSlave.s` | the harness |
| `boot` | `BootTest.slave` | kickemu boots |
| `load` | `LoadTest.slave` | LoadSeg and PROGDIR |
| `run` | `Comanche.slave` | it ends by `TIMEOUT` with `COREDUMP` ("DEBUG caused" at the CIA-A event count, not a fault); at least half of the unpacked `COMANCHE.EXE`'s 64-byte blocks lie in guest RAM, in their own byte order; the CACR matches the cache policy |

MEASURED on 2026-11-30 on the 68030 without MMU: smoke, boot, load and run pass, CACR
2011, 1,749 of 2,138 blocks resident.
