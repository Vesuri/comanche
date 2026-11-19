# Port design

## Owner decisions

Only the owner changes this table. "Open" rows are decided by the owner. Where a row has a
proposal, it is a default to put to the owner, not a decision.

| Decision | Status |
|---|---|
| Port Comanche to the Amiga | Requested (owner, 2026-11-19) |
| Installation source | The three-floppy DOS release in `002713_comanche.7z` (owner, 2026-11-19); [source inventory](source-inventory.md) |
| Earlier work to build on | The learnings of Secret Weapons of the Luftwaffe, Wing Commander 2, X-Wing and AmigaXDev are taken into account (owner, 2026-11-19); [port plan](port-plan.md) |
| Current scope | Project setup only, no analysis (owner, 2026-11-19). The next scope is the owner's to set; [open work](open-work.md) lists the next steps in order |
| Base version | Open: which release the disks hold is not yet known (open work 1) |
| Approach | Open. Proposal: translate the DOS program offline to 68020 assembly, copying and adapting the newest translator lineage (X-Wing's, at a pinned commit). This holds only for 16-bit real-mode code with at most 80186/286 forms; the opcode census (open work 1) decides. If the game needs 386 instructions or a DOS extender, the approach is put to the owner again with that evidence |
| Donor port | Open; follows the approach. Proposal: X-Wing at a pinned commit for the translator, runtime, reference loop and installer helper; SWOTL for the release tooling and the FM re-hoster; WC2 for the Sound Blaster model if needed |
| Amiga CPU | Open; set after the feasibility probe (open work 4). The earlier 3D DOS ports chose a 68030 minimum with a 68040 recommended; a voxel renderer is unmeasured |
| Chipset | Open; a 256-colour VGA mode implies AGA |
| Memory | Open; sized from measurements of the original's conventional, EMS and XMS use |
| Sound | Open; which devices the release supports is not yet known |
| Copy protection | Open; not yet known whether the release has any |
| Reference machine | Open; a scripted DOSBox-X at fixed cycles, chosen in P1 (`reference/dos-reference.md` in the shared docs) |

## Faithfulness boundary

The original DOS execution is the correctness reference for the port. Preserve game logic,
data interpretation and decisions; port-owned services handle Amiga display, audio, input
and platform integration. Any behaviour-changing departure needs an explicit owner decision
and validation against the original. The faithfulness-seam rule
(`docs/faithfulness-seam.md`) is written once the approach is chosen, before the first
twin or generated routine.
