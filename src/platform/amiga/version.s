| AmigaOS version string for Comanche (copied from X-Wing src/platform/amiga/version.s at 7d52e3c).
|
| AmigaDOS Version finds this by scanning the load image for the "$VER: "
| marker; no code references it. SHF_GNU_RETAIN keeps the otherwise
| unreferenced section alive through --gc-sections.
|
| Keep the date hardcoded so identical source trees produce identical builds.
	.section .rodata.version,"aR"
	.balign 2
	.asciz "$VER: Comanche 0.5 (11.12.2026)"
	.balign 2
