; The native twin of the sky's column loop, (root, 18B03h)-(root, 18E0Ch): written for
; this project (annotations/hle.csv, docs/translator-design.md D17). The sky (root,
; 18AC0h) copies 192 columns of 150 bytes from its picture (DS:ESI, 512 columns of 150
; bytes from EBX to EBP) into the view's 64K buffer (EDX's high word), its rows by DH and
; its column by DL rotated right once (DERIVED from the code):
;   18B03 ror dl, 1; mov dh, [edi + 3CE20h]; 150 times: dec dh; lodsb; mov [edx], al
;   18DF9 cmp esi, ebp; jae 18E0Ah
;   18DFD rol dl, 1; dec dl; dec edi; dec ecx; jne 18B03; 18E09 ret
;   18E0A mov esi, ebx; jmp 18DFD
;
; Entered from the generated program at a leader of its row's entries with the guest
; state there and d7 that leader's index (18B03h and 18DFDh, each past its poll check);
; it leaves through its row's exits with the original's state at that leader: every
; register, the memory and the flags (at 18DFDh the compare's; at 18B03h and the ret
; dec ecx's, with rol dl's CF). At the loop's poll points (18B03h, 18DFDh) with G_IRQ set
; it leaves to that point's poll check, which delivers and enters again; the loop's end
; leaves at the ret (18E09h). Each byte is read, then written, in the original's order,
; so a picture or table the buffer overlaps reads what the original reads. The rows of a
; column run down the buffer 100h bytes at a time, in two runs where DH wraps through 0.
	xref	rt_twin_stop

hle_sky:
	cmpi.l	#2,d7
	blo.s	.go
	moveq	#1,d6			; an entry index out of range
	jmp	rt_twin_stop
.go:	movem.l	d4/a1-a2,-(a7)
	tst.l	d7
	bne	.e1			; 1: (root, 18DFDh), its poll check made
	bra.s	.col			; 0: (root, 18B03h), its poll check made
.top:	tst.b	G_IRQ(a6)		; (root, 18B03h), a poll point
	bne	.x0
.col:	ror.b	#1,d2			; ror dl, 1
	move.l	a5,d6
	addi.l	#$3ce20,d6
	moveq	#0,d4
	move.b	(a3,d6.l),d4		; mov dh, [edi + 3CE20h]: R
	move.l	d2,d6
	clr.w	d6
	move.b	d2,d6			; EDX's high word, row 0, the column
	movea.l	a3,a2
	adda.l	d6,a2
	lea	(a3,a4.l),a0		; DS:ESI, as a host address
	move.l	d4,d6
	lsl.l	#8,d6
	adda.l	d6,a2			; row R: each row's dec dh, then its byte
	move.w	#150,d7
	cmp.w	d7,d4
	bhs.s	.one			; rows R-1 to R-150: no wrap
	move.w	d4,d7			; rows R-1 to 0
	bsr	sky_rows
	adda.l	#$10000,a2		; then 255 down
	move.w	#150,d7
	sub.w	d4,d7
.one:	bsr	sky_rows
	move.w	d4,d6			; DH: R - 150
	subi.b	#150,d6
	lsl.w	#8,d6
	move.b	d2,d6
	move.w	d6,d2
	move.b	-1(a0),d0		; AL: the last byte
	suba.l	a3,a0
	movea.l	a0,a4			; ESI
	movea.l	a4,a1			; (the compare's ESI, for its flags at 18DFDh)
	cmpa.l	d5,a4			; cmp esi, ebp; jae 18E0Ah
	blo.s	.p1
	movea.l	d3,a4			; mov esi, ebx
.p1:	tst.b	G_IRQ(a6)		; (root, 18DFDh), a poll point
	bne.s	.x1
.e1:	rol.b	#1,d2			; rol dl, 1
	subq.b	#1,d2			; dec dl
	subq.l	#1,a5			; dec edi
	subq.l	#1,d1			; dec ecx; jne 18B03h
	bne.s	.top
	bsr.s	.dec			; (root, 18E09h): the ret
	move.l	#R_18E09,d7
	bra.s	.out
.x0:	bsr.s	.dec			; the poll at 18B03h
	move.l	#R_18B03,d7
	bra.s	.out
.x1:	move.l	a1,d7			; the poll at 18DFDh: cmp esi, ebp's flags
	move.l	d7,d6
	sub.l	d5,d6
	move	ccr,d4
	andi.b	#$0f,d4
	move.b	d4,G_FL+1(a6)		; CF, OF, ZF, SF
	move.b	d6,G_PF(a6)		; PF: the result's low byte
	eor.l	d7,d6
	eor.l	d5,d6
	andi.b	#$10,d6
	move.b	d6,G_AF(a6)		; AF: bit 4's borrow
	move.l	#R_18DFD,d7
.out:	movem.l	(a7)+,d4/a1-a2
	movea.l	d7,a0
	jmp	(a0)
; dec ecx's flags, CF rol dl's (DL's low bit after the rol, before its dec)
.dec:	move.l	d1,d7
	addq.l	#1,d7			; ECX before the dec
	move.l	d7,d6
	subq.l	#1,d6
	move	ccr,d4
	andi.b	#$0e,d4			; OF, ZF, SF
	btst	#0,d2
	bne.s	.c0
	ori.b	#1,d4
.c0:	move.b	d4,G_FL+1(a6)
	move.b	d6,G_PF(a6)
	eor.l	d7,d6
	andi.b	#$10,d6
	move.b	d6,G_AF(a6)
	rts

; d7.w rows (0-150), each a2 100h lower, then the next byte from (a0)+ there
sky_rows:
	subi.w	#10,d7
	bcs.s	.rest
.ten:	move.b	(a0)+,-$100(a2)
	move.b	(a0)+,-$200(a2)
	move.b	(a0)+,-$300(a2)
	move.b	(a0)+,-$400(a2)
	move.b	(a0)+,-$500(a2)
	move.b	(a0)+,-$600(a2)
	move.b	(a0)+,-$700(a2)
	move.b	(a0)+,-$800(a2)
	move.b	(a0)+,-$900(a2)
	ifd	PLANT_TWIN_SKY
	addq.l	#1,a0			; tests/hle386_sabotage.py: a row of each ten not written
	else
	move.b	(a0)+,-$a00(a2)
	endc
	lea	-$a00(a2),a2
	subi.w	#10,d7
	bcc.s	.ten
.rest:	addi.w	#10,d7
	bra.s	.rc
.r1:	lea	-$100(a2),a2
	move.b	(a0)+,(a2)
.rc:	dbra	d7,.r1
	rts
