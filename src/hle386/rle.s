; The native twin of the RLE decoder's loop, (root, 17CF4h)-(root, 17D38h): written for
; this project (annotations/hle.csv, docs/translator-design.md D17). The loader (root,
; 17CDBh) decodes a picture from its 2000h-byte read buffer at 2FDF4h to ES:EDI until EDI
; reaches EBP: a byte below C0h is one pixel, C0h-FFh a count (its low six bits) of the
; next byte. At the buffer's end the loop refills it by push calls to (root, 17BE5h), a DOS
; read that returns at 17CFCh (before a pixel or a count) or 17D33h (before a count's
; byte), with ESI at 2FDF4h again.
;
; Entered from the generated program at a leader of its row's entries with the guest
; state there and d7 that leader's index (17CF4h past its poll check, 17CFCh, 17D33h); it
; leaves through its row's exits with the original's state at that leader: every
; register, the memory, the flags of the last compare. At the loop's poll point (17CF4h)
; with G_IRQ set it leaves to that point's poll check, which delivers and enters again;
; the refills leave at 17D08h and 17D12h, the end at 17D3Ah. The bytes are read and
; written one at a time in the original's order, so a picture written over the buffer
; reads what the original reads.
	xref	rt_twin_stop

; the flags of `cmp \1, \2` (two data registers; d6 and d7 scratch)
RL_CMP	macro
	move.l	\1,d6
	sub.l	\2,d6
	move	ccr,d7
	andi.b	#$0f,d7
	move.b	d7,G_FL+1(a6)		; CF, OF, ZF, SF
	move.b	d6,G_PF(a6)		; PF: the result's low byte
	eor.l	\1,d6
	eor.l	\2,d6
	andi.b	#$10,d6
	move.b	d6,G_AF(a6)		; AF: bit 4's borrow
	endm

hle_rle:
	cmpi.l	#3,d7
	blo.s	.go
	moveq	#1,d6			; an entry index out of range
	jmp	rt_twin_stop
.go:	movem.l	d2-d3,-(a7)
	move.l	d5,d2
	add.l	a1,d2			; ES:EBP, the end, as a host address
	move.l	#$31df4,d3
	add.l	a3,d3			; DS:31DF4h, the buffer's end
	adda.l	a3,a4			; ESI and EDI as host addresses
	adda.l	a1,a5
	subq.l	#1,d7
	bmi.s	.top1			; 0: (root, 17CF4h), its poll check made
	beq.s	.lit			; 1: (root, 17CFCh), back from a refill
	bra.s	.run			; 2: (root, 17D33h), back from a refill
.top:	tst.b	G_IRQ(a6)		; (root, 17CF4h), a poll point
	bne.s	.xtop
.top1:	cmpa.l	d3,a4			; cmp esi, 31DF4h; jae 17D08h
	bhs.s	.xlit
.lit:	move.b	(a4)+,d0		; lodsb; cmp al, 0C0h; jae 17D26h
	cmpi.b	#$c0,d0
	bhs.s	.cnt
	move.b	d0,(a5)+		; stosb; cmp edi, ebp; jb 17CF4h
	cmpa.l	d2,a5
	blo.s	.top
	bra.s	.xend			; jmp 17D3Ah
.cnt:	andi.b	#$3f,d0			; (root, 17D26h): and al, 3Fh; movzx ecx, al
	moveq	#0,d1
	move.b	d0,d1
	cmpa.l	d3,a4			; cmp esi, 31DF4h; jae 17D12h
	bhs.s	.xrun
.run:	move.b	(a4)+,d0		; (root, 17D33h): lodsb; rep stosb
	tst.l	d1
	beq.s	.r0
.r1:	move.b	d0,(a5)+
	subq.l	#1,d1
	bne.s	.r1
	ifd	PLANT_TWIN_RLE
	subq.l	#1,a5			; tests/hle386_sabotage.py: a run one byte short
	endc
.r0:	cmpa.l	d2,a5			; cmp edi, ebp; jb 17CF4h
	blo	.top
.xend:	move.l	#R_17D3A,a0		; (root, 17D3Ah): cmp edi, ebp not below
	bra.s	.edi
.xtop:	move.l	#R_17CF4,a0		; the poll: the last cmp edi, ebp below
.edi:	suba.l	a3,a4
	suba.l	a1,a5
	move.l	a5,d3
	RL_CMP	d3,d5
	movem.l	(a7)+,d2-d3
	jmp	(a0)
.xlit:	move.l	#R_17D08,a0		; the refills: cmp esi, 31DF4h not below
	bra.s	.esi
.xrun:	move.l	#R_17D12,a0
.esi:	suba.l	a3,a4
	suba.l	a1,a5
	move.l	a4,d3
	move.l	#$31df4,d2
	RL_CMP	d3,d2
	movem.l	(a7)+,d2-d3
	jmp	(a0)
