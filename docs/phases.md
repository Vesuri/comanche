# Phases and gates

Copied from X-Wing `docs/phases.md` at `7d52e3c` (itself from Secret Weapons of the
Luftwaffe's), adapted to Comanche. The last column says what changed from X-Wing.

Each gate must pass before work of the next phase is committed. Exit criteria name
generated-code coverage, not pictures. Later changes rerun only the affected gates
(`AGENTS.md`, Validation scope). Completed phases need no blanket revalidation for an
isolated subsystem change. The [port plan](port-plan.md#steps) steps carry the work for
each gate. P0 (the import, step 6) comes before gate 1. Its checks are `make test`,
`make test-sabotage`, `make smoke` and `make smoke-sabotage`.

| # | Step | Phase | Exit | From X-Wing |
|---|---|---|---|---|
| 1 | 7 | PC reference loop | The original runs unattended from a disposable copy of the configured install, with deterministic input and pinned BIOS ticks. Boot, title, menu, attract flights and the mission start are named milestones reached by guest state. The root image is captured at a named state and reproduced from the files plus the LZEXE unpack and the protected-mode segment's layout. | Changed: the image proof covers the LZEXE unpack and the 32-bit segment instead of overlays |
| 2 | 8 | Static/live map | The DOS extender (thunks, GDT, IDT, reflector), entry points, indirect targets, interrupts in both modes, ports, VGA use, XMS and A20, and code writes are mapped. Static map and traces agree, and no executed byte is unclassified. The sync set is derived from the static map and frozen (port plan F1). | Changed: the extender and XMS instead of the overlay manager and music drivers; the frozen sync set added |
| 3 | 9 | x86 semantics | Decoder and IR cover every opcode present: the 386 forms, 66h/67h prefixes, FS/GS, SIB addressing and 32-bit default code segments. The randomized instruction and short-block differential against Unicorn (16-bit for the stub, 32-bit for the segment) is clean, each opcode with a planted defect. | Changed: 386 and 32-bit forms instead of 186/286 |
| 4 | 10 | 68020 backend | Generated blocks match the x86 oracle on the host 68k core under the little-endian memory contract. The audits pass: no unexpected spills, full-flag materializations or dispatcher exits. | Changed: little-endian guest RAM ([design](design.md)) |
| 5 | 11 | First vertical slice | An attract-flight frame runs on the 68030 model from generated code only, with the minimum runtime (the extender's services, XMS, IRQ0). RAM and frame match the reference at a named point. | Changed: an attract-flight frame instead of the logo |
| 6 | 13 | Whole game | Every module is translated and the runtime surfaces are complete. Lockstep against DOSBox-X is clean over the reference milestones, the gameplay milestones chosen by coverage included (port plan F6). The coverage report shows the HLE share and zero unclassified. | Changed: no copy-protection oracle (none found; [design](design.md)) |
| 7 | 16 | Performance | Profiled on the 68030 model and checked on a 68060. Optimizations go in the translator or `annotations/hle.csv` (a hand-written routine with its reason and its boundary oracle, [design](design.md) Approach). All relevant fidelity gates stay green. | Changed: target CPUs; hand-optimised routines planned |
| 8 | 15 | Package | KickEmu/WHDLoad slave, an installer for the user's own floppies, and the release audits, including the CPU matrix and the minimum Fast RAM. | Kept |

The platform phase (P7, step 14: AGA display, input, AdLib music and Sound Blaster effects
on Paula) has per-surface checks in the plan instead of a numbered gate. Step 12 (the first
target profile) sits between gates 5 and 6.
