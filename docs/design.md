# Port design

## Owner decisions

Only the owner changes this table. The owner settled every row in the decision round of
2026-11-19 (port plan step 5).

| Decision | Status |
|---|---|
| Port Comanche to the Amiga | Requested (owner, 2026-11-19) |
| Installation source | The three-floppy DOS release in `002713_comanche.7z` (owner, 2026-11-19); [source inventory](source-inventory.md) |
| Earlier work to build on | The learnings of Secret Weapons of the Luftwaffe, Wing Commander 2, X-Wing and AmigaXDev are taken into account (owner, 2026-11-19); [port plan](port-plan.md) |
| Current scope | Steps 6–8 of the [port plan](port-plan.md#steps): P0 import, the reference loop and the static and live map, reported at the P2 exit (owner, 2026-11-19) |
| Base version | The 1992 floppy release, serial `CMO-1BB-102`, as the disks hold it (owner, 2026-11-19); [source inventory](source-inventory.md) |
| Base after 0.4 | The 1992 floppy release's data with NovaLogic's update executable `C1.EXE` (serial `CMO-M3H-104`, from the update archive `Cmom3h.zip`), for its Haze, Reflections and Top Speed Lock (owner, 2026-12-04); 0.4 ships on the 1992 executable. The plan is the [port plan](port-plan.md#step-17-the-update-executable)'s step 17 |
| Approach | Offline translation to 68k assembly with a 386/32-bit front end for the stub and the protected-mode segment, as the main mechanism (owner, 2026-11-19). Hot routines will later be hand-optimised where needed (owner, 2026-11-19): the generated code is the baseline, a replacement is chosen from the target profile (F9) and validated against the original's state at the routine's boundary, so the translator and runtime keep routine boundaries replaceable from P0. Evidence: a home-grown DOS extender, 32-bit flat code, no x87 ([source inventory](source-inventory.md)) |
| Donor port | X-Wing at its pinned HEAD for the translator, runtime, harness and reference loop, with WC2's later harness fixes where X-Wing lacks them; SWOTL for the release tooling; the FM re-hoster as X-Wing's copy of SWOTL's, at the pin moved to `eecf1ba` with its Sound Blaster player (owner, 2026-11-29); WC2 for the Sound Blaster model (owner, 2026-11-19) |
| Amiga CPU | 68030 minimum (owner, 2026-11-19). The DERIVED estimate is about 1 frame/s on a 68030/50 before speed work ([feasibility](feasibility.md#frame-time-open-work-4a)); step 12 measures it, and a contradiction returns to the owner then |
| Chipset | AGA (owner, 2026-11-19): 256 colours through c2p |
| Memory | 8 MB Fast RAM (owner, 2026-11-19), against about 3 MB XMS and 600 KB conventional on the reference ([feasibility](feasibility.md#memory-open-work-4b)) |
| Sound | Sound Blaster digital effects and AdLib music, both on Paula, as the original is configured (owner, 2026-11-19). Render the completed music update so the transient high pitches written during the opening chord stay out of the Paula output (owner, 2026-12-16) |
| FM level | Halved (owner, 2026-12-02), as X-Wing's (its 251d5b0): the FM re-hoster's loops play 6 dB lower, the digital channels unchanged, as the digital sound was too quiet against the music ([translator design](translator-design.md#comanches-runtime-p5)) |
| Digital channels | No software mixing of the game's PCM channels on the Amiga (owner, 2026-12-01): each channel the game's mixer (root, 06AB0h) mixes plays on a Paula voice directly, and a channel priority shares the four voices with the music, borrowing a music voice only while a channel plays (an interim of one voice, the latest sample cutting off the one before, is allowed). Implemented: each sample plays from a Chip copy of its bank by DMA (owner, 2026-12-01: Chip memory allows it; [translator design](translator-design.md#comanches-runtime-p5)). A departure from the original's output (its echo ring and output table); the sync builds keep the game's own mixing for the lockstep. At most two voices for distinct samples, none when the driver is silent; rank by each sample's loudness computed at its bank copy with the channel's shift applied; a repeated sample restarts its voice. The rotor may keep one voice but yields to louder samples and returns (owner, 2026-12-16). Give one-shots that queue silence back to the music after the cached quiet tail (owner, 2026-12-16) |
| Input | The keyboard, and the PC gameport from the Amiga's controllers (owner, 2026-11-29): a digital joystick or CD32 pad in port 2 as the game's Normal Joystick, and an analog (proportional) stick on the POT lines with a second analog axis as the throttle, as its Flightstick w/Throttle. The 1992 release has no mouse support (MEASURED: its Control menu offers ThrustMaster, Flightstick w/Throttle, Normal Joystick, Keyboard, ThrustMaster WCS and pedals; no `int 33h`, serial or PS/2 access) |
| Joystick validation | The reference DOSBox-X scripts the joystick's axes and buttons by visit count, as it does the keys, and joystick milestones (calibration, flight with the stick and throttle) are recorded and run in lockstep (owner, 2026-11-29) |
| Copy protection | None found on the route to the first training mission. Any protection found later may be bypassed, validated against the original's state after a passed check (owner, 2026-11-19) |
| Reference machine | DOSBox-X (`make dos-tree`), 386 normal core at a fixed 30,000 cycles/ms, 4 MB, XMS on, EMS off, Sound Blaster Pro 2 at 220h/IRQ 7/DMA 1 with AdLib music (owner, 2026-11-19); [feasibility](feasibility.md#the-reference-machine) |
| Memory contract | Little-endian guest RAM: guest byte x at host base+x, words and longs swapped on access (owner, 2026-11-19). Chosen on DERIVED instruction counts; the timed probe had no valid time base ([feasibility](feasibility.md#the-memory-contract-open-work-4e)) |
| Validation policy | The efficiency rules F1–F11 as written in the [port plan](port-plan.md#how-this-port-stays-fast) (owner, 2026-11-19) |
| Alpha scope | Boot, title and menus to in-game flight from generated code: the player can fly and shoot (owner, 2026-11-19). Completing missions is not required |
| IRQ0 delivery | The CIA tick posts IRQ0 and the next poll point takes it, in every build: the reference's own discipline, which the host lockstep proves (owner, 2026-11-20). Asynchronous delivery at x86 instruction boundaries moves to step 16, only if the step-12 profile prices the poll checks. The measured footprint behind the choice: [translator design](translator-design.md#comanches-runtime-p5) |
| The LZEXE stub | The runtime's DOS loader does the stub's unpack natively, an `annotations/hle.csv` row with m01-boot-0 as its oracle (owner, 2026-11-25): an exception to F9, since the stub runs once at load and is not a priced routine |
| Run bounds | Wall-clock limits only to catch a stuck run, and a better signal than wall-clock time where there is one (owner, 2026-11-25): the ledger bounds a run by its process group's CPU time and stops it when that stops growing (port plan F5) |
| Release source | The ReadMe names the supported floppies by The Good Old Days collection's archive, `002713` (owner, 2026-11-25); no download link |

## Faithfulness boundary

The original DOS execution is the correctness reference for the port. Preserve game logic,
data interpretation and decisions; port-owned services handle Amiga display, audio, input
and platform integration. Any behaviour-changing departure needs an explicit owner decision
and validation against the original. The faithfulness-seam rule
(`docs/faithfulness-seam.md`) is written once the approach is chosen, before the first
twin or generated routine.
