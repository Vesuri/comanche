"""Translator-emitted 68020 support for the 386 lowering (translator/lower386.py): the
state-block equates, segment loads and the FLAGS image. Generic 386 semantics, no guest
routine.

Written for this project after X-Wing's translator/support.py (the flag tables and
__flags_word are X-Wing's, adapted to Comanche's state block).

Contract: the routines read and write guest state in the state block (lower386.py
docstring) and take and return values in d7; they preserve every other register except
where named, and clobber the CCR.
"""

from __future__ import annotations

from .lower386 import STATE_EQU


def equates() -> str:
    return "\n".join(f"{n}\tequ\t{v}" for n, v in STATE_EQU) + "\n"


def _table(label: str, size: str, values) -> list[str]:
    values = list(values)
    return [f"{label}:"] + [f"\tdc.{size}\t" + ",".join(f"${v:x}" for v in values[k:k + 16])
                            for k in range(0, len(values), 16)]


# FLAGS bit 2 (PF) per result byte: even parity
_PARITY = [0 if bin(v).count("1") & 1 else 4 for v in range(256)]
# FLAGS CF, OF, ZF, SF per CCR image (C, V, Z, N)
_CCR_FLAGS = [(c & 1) | (c & 2) << 10 | (c & 4) << 4 | (c & 8) << 4 for c in range(16)]
TABLES = [";", "; tables of the flag routines"] + _table("__ccr_flags", "w", _CCR_FLAGS) + \
    _table("__parity", "b", _PARITY)

# The segment load (386 at CPL 0). Index: es 0, cs 1, ss 2, ds 3, fs 4, gs 5; the state
# block holds the selector at G_ES - 2 * index, the host base at G_ESH - 4 * index and the
# size bit at G_ESZ - index.
SLOAD = r"""
; __sload_<s>: segment register s from the selector in d7.w, as the 386 at CPL 0.
; Real mode (CR0.PE clear): base selector * 16, the size bit kept. Protected mode: the
; GDT descriptor, which must be present and usable (code at DPL 0 for CS, conforming or
; not; writable data at DPL 0 for SS; data or readable code otherwise); its accessed bit
; is left as it is, as the reference does (DOSBox-X never sets it). An LDT or RPL
; selector, one past the GDT limit, an unusable descriptor and a null selector stop
; through rt_trap (the caller set G_EIP): the CPU allows a null DS, ES, FS or GS until an
; access, the port stops at the load. Sets the selector, host base (a6 + base) and size
; bit, and a1 (ES), a2 (SS) or a3 (DS). Clobbers d6, d7, a0.
__sload_es:
	moveq	#0,d6
	bra.s	__sload
__sload_cs:
	moveq	#1,d6
	bra.s	__sload
__sload_ss:
	moveq	#2,d6
	bra.s	__sload
__sload_ds:
	moveq	#3,d6
	bra.s	__sload
__sload_fs:
	moveq	#4,d6
	bra.s	__sload
__sload_gs:
	moveq	#5,d6
__sload:
	movem.l	d0-d2,-(a7)
	andi.l	#$ffff,d7
	btst	#0,G_CR0+3(a6)
	bne.s	.pm
	move.l	d7,d0
	lsl.l	#4,d0
	lea	G_ESZ(a6),a0
	suba.l	d6,a0
	move.b	(a0),d1
	bra	.set
.pm:
	move.w	d7,d0
	andi.w	#$fffc,d0
	bne.s	.sel
	cmp.w	#1,d6
	beq.s	.sel
	cmp.w	#2,d6
	bne	.trap
.sel:
	move.w	d7,d0
	andi.w	#7,d0
	bne	.trap
	move.w	d7,d0
	ori.w	#7,d0
	cmp.w	G_GDTL(a6),d0
	bhi	.trap
	movea.l	G_GDTB(a6),a0
	adda.l	d7,a0
	adda.l	a6,a0
	move.b	5(a0),d1
	btst	#7,d1
	beq	.trap
	btst	#4,d1
	beq	.trap
	move.b	d1,d2
	andi.b	#$1e,d2
	cmp.w	#1,d6
	bne.s	.notcode
	btst	#3,d2
	beq	.trap
	move.b	d1,d0
	andi.b	#$60,d0
	bne	.trap
	bra.s	.ok
.notcode:
	cmp.w	#2,d6
	bne.s	.data
	move.b	d2,d0
	andi.b	#$0a,d0
	cmp.b	#2,d0
	bne	.trap
	move.b	d1,d0
	andi.b	#$60,d0
	bne	.trap
	bra.s	.ok
.data:
	btst	#3,d2
	beq.s	.ok
	btst	#1,d2
	beq	.trap
.ok:
	moveq	#0,d0
	move.b	7(a0),d0
	lsl.l	#8,d0
	move.b	4(a0),d0
	lsl.l	#8,d0
	move.b	3(a0),d0
	lsl.l	#8,d0
	move.b	2(a0),d0
	moveq	#0,d1
	btst	#6,6(a0)
	sne	d1
	neg.b	d1
.set:
	lea	G_ES(a6),a0
	suba.l	d6,a0
	suba.l	d6,a0
	move.w	d7,(a0)
	lea	G_ESZ(a6),a0
	suba.l	d6,a0
	move.b	d1,(a0)
	add.l	a6,d0
	lea	G_ESH(a6),a0
	move.l	d6,d1
	lsl.l	#2,d1
	suba.l	d1,a0
	move.l	d0,(a0)
	tst.w	d6
	bne.s	.notes
	movea.l	d0,a1
	bra.s	.done
.notes:
	cmp.w	#2,d6
	bne.s	.notss
	movea.l	d0,a2
	bra.s	.done
.notss:
	cmp.w	#3,d6
	bne.s	.done
	movea.l	d0,a3
.done:
	movem.l	(a7)+,d0-d2
	rts
.trap:
	movem.l	(a7)+,d0-d2
	addq.l	#4,a7
	jmp	rt_trap
"""

FLAGS = r"""
; d7 := FLAGS (bit 1 set, bits 12-14 from G_FX), zero-extended
__flags_word:
	move.l	d6,-(a7)
	moveq	#0,d6
	move.b	G_PF(a6),d6
	moveq	#2,d7
	or.b	__parity(pc,d6.w),d7
	moveq	#$0f,d6
	and.b	G_FL+1(a6),d6
	or.w	__ccr_flags(pc,d6.w*2),d7
	move.b	G_AF(a6),d6
	andi.w	#$10,d6
	or.w	d6,d7
	tst.b	G_TF(a6)
	beq.s	.1
	ori.w	#$100,d7
.1:	tst.b	G_IF(a6)
	beq.s	.2
	ori.w	#$200,d7
.2:	tst.b	G_DF(a6)
	beq.s	.3
	ori.w	#$400,d7
.3:	or.w	G_FX(a6),d7
	move.l	(a7)+,d6
	rts

; CF PF AF ZF SF TF IF DF OF and G_FX (bits 12-14) from the FLAGS image in d7.w
__set_flags_word:
	movem.l	d6-d7,-(a7)
	moveq	#0,d6
	btst	#0,d7
	beq.s	.1
	ori.b	#1,d6
.1:	btst	#11,d7
	beq.s	.2
	ori.b	#2,d6
.2:	btst	#6,d7
	beq.s	.3
	ori.b	#4,d6
.3:	btst	#7,d7
	beq.s	.4
	ori.b	#8,d6
.4:	move.w	d6,G_FL(a6)
	btst	#2,d7
	seq	d6
	andi.b	#1,d6
	move.b	d6,G_PF(a6)
	move.b	d7,d6
	andi.b	#$10,d6
	move.b	d6,G_AF(a6)
	btst	#8,d7
	sne	d6
	neg.b	d6
	move.b	d6,G_TF(a6)
	btst	#9,d7
	sne	d6
	neg.b	d6
	beq.s	.5
	tst.b	G_IF(a6)
	bne.s	.5			; IF already set: nothing was held by it
	move.b	#1,G_IRQ(a6)		; IF set from clear: a held request may be due (rt_poll_c)
.5:	move.b	d6,G_IF(a6)
	btst	#10,d7
	sne	d6
	neg.b	d6
	move.b	d6,G_DF(a6)
	move.w	d7,d6
	andi.w	#$7000,d6
	move.w	d6,G_FX(a6)
	movem.l	(a7)+,d6-d7
	rts
"""

HELPERS = SLOAD + FLAGS + "\n".join(TABLES) + "\n\teven\n"
