; The native twin of the remap's image pass, (root, 2D48Ah)-(root, 2D495h): written for
; this project (annotations/hle.csv, docs/translator-design.md D17). Once the nearest-
; colour searches have built their table at DS:5D000h, the remap (root, 2D419h) maps each
; byte of the loaded picture through it in place, a word at a time (DERIVED from the code:
; at (root, 2D477h) EDI the picture, EDX 5D000h, ECX its words):
;   2D48A mov dl, [edi]; mov al, [edx]; mov dl, [edi + 1]; mov ah, [edx]; stosw;
;   loop 2D48A
;
; Entered from the generated program at its row's one entry (2D48Ah, past its poll check)
; with the guest state there; it leaves through its row's exits with the original's
; state at that leader: EDI, ECX, AL, AH and DL as the last word left them, the memory,
; the flags untouched (the loop changes none). At the loop's poll point (2D48Ah) with
; G_IRQ set it leaves to that point's poll check, which delivers and enters again; the
; loop's end leaves at 2D497h. Each word's two bytes are read, then written, in the
; original's order, at ES:EDI = DS:EDI (another ES stops, as does a table the words would
; overwrite, or ECX 0: the original's 2^32 words).
	xref	rt_twin_stop

hle_remap:
	tst.l	d7
	beq.s	.go
	moveq	#1,d6			; an entry index out of range
	jmp	rt_twin_stop
.go:	cmpa.l	a1,a3			; ES = DS: in place
	beq.s	.es
	moveq	#2,d6
	jmp	rt_twin_stop
.es:	tst.l	d1			; ECX 0
	bne.s	.cx
	moveq	#3,d6
	jmp	rt_twin_stop
.cx:	move.l	d2,d6			; the table T, EDX's high 24 bits, clear of the words:
	clr.b	d6			; EDI >= T + 100h or EDI + 2 ECX <= T
	move.l	d6,d7
	addi.l	#$100,d7
	cmpa.l	d7,a5
	bhs.s	.ok
	move.l	a5,d7
	add.l	d1,d7
	add.l	d1,d7
	cmp.l	d6,d7
	bls.s	.ok
	moveq	#4,d6
	jmp	rt_twin_stop
.ok:	movem.l	a0/a2,-(a7)
	movea.l	a3,a2
	adda.l	d6,a2			; the table, as a host address
	movea.l	a3,a0
	adda.l	a5,a0			; DS:EDI, as a host address
	moveq	#0,d6			; the index: its high bits 0
	bra.s	.word			; the entry: its poll check made
.top:	tst.b	G_IRQ(a6)		; (root, 2D48Ah), a poll point
	bne.s	.xtop
.word:	move.b	(a0),d6			; mov dl, [edi]; mov al, [edx]
	move.b	(a2,d6.w),(a0)+		; (the word's first byte, read before its write)
	move.b	(a0),d6			; mov dl, [edi + 1]; mov ah, [edx]; stosw
	ifd	PLANT_TWIN_REMAP
	addq.b	#1,d6			; tests/hle386_sabotage.py: the second byte's next entry
	endc
	move.b	(a2,d6.w),(a0)+
	subq.l	#1,d1			; loop 2D48A
	bne.s	.top
	move.l	#R_2D497,d7		; (root, 2D497h): the loop's end
	bra.s	.out
.xtop:	move.l	#R_2D48A,d7		; the poll
.out:	move.b	d6,d2			; DL: the last byte read
	move.b	-2(a0),d0		; AL, AH: the last word written
	ror.w	#8,d0
	move.b	-1(a0),d0
	ror.w	#8,d0
	suba.l	a3,a0			; EDI
	movea.l	a0,a5
	movem.l	(a7)+,a0/a2
	movea.l	d7,a0
	jmp	(a0)
