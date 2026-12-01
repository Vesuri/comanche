; The native twin of the view's column setup, (root, 0963Dh)-(root, 0C7DEh): written for
; this project (annotations/hle.csv, docs/translator-design.md D17). Each frame, after the
; view's bank slope (root, 095B5h-0963Dh), the original sets up each of the 192 columns
; in one straight run (4,042 instructions): the roll's row offset DH of the column (EBP
; summing the slope from the centre, plus 80h), from it two dwords of the column's pair
; at 320F8h - 8k (left, k 0-95) or 32100h + 8j (right, j 0-95), its stub's roll
; immediate ((root, 0C7F2h) + 30h a stub, 3 on from stub 112, whose operands take a
; disp32) and its sky row at 3CE7Fh - k or 3CE80h + j: 32h -/+ DH plus the eye's offset
; [19E10h].
;
; Entered at (root, 0963Dh) (d7 0) with the guest state there; it leaves through
; hle_columns_end, the region's ret as the program lowers it, with the original's state
; before that ret: every register, the memory, the flags of its last `add edx, ecx`.
; No poll point, no exit; the addresses it writes are fixed and none is one it reads.
	xref	rt_twin_stop

CL_STORE	macro			; the dword in d0 to \1, little-endian, through d2
	move.l	d0,d2
	ror.w	#8,d2
	swap	d2
	ror.w	#8,d2
	move.l	d2,\1
	endm
; one column from DH in d7: al = 30h -/+ DH (\1 sub or add); xor ebx, ebx; sar al, 3;
; rcr bl, 1; movzx eax, al; add eax, ebx; [a1] = eax; sub eax, ebx; xor bl, 80h;
; cmp bl, 80h; adc eax, ebx; [a1 + 4] = eax; al = 32h -/+ DH + [19E10h]; [a4] = al;
; [a5] = al
CL_COL	macro
	move.b	#$30,d0
	\1.b	d7,d0
	moveq	#0,d3
	asr.b	#3,d0			; X: the last bit out
	roxr.b	#1,d3
	andi.l	#$ff,d0
	add.l	d3,d0
	CL_STORE	(a1)
	sub.l	d3,d0
	eori.b	#$80,d3
	bmi.s	.n\@
	addq.l	#1,d0			; bl 0 (below 80h): the carry
	ifd	PLANT_TWIN_COLUMNS
	addq.l	#1,d0			; tests/hle386_sabotage.py: the carry twice
	endc
	bra.s	.c\@
.n\@:	add.l	d3,d0
.c\@:	CL_STORE	4(a1)
	move.b	#$32,d0
	\1.b	d7,d0
	add.b	d6,d0
	move.b	d0,(a4)
	move.b	d0,(a5)
	endm

hle_columns:
	tst.l	d7
	beq.s	.go
	moveq	#3,d6
	movea.l	G_ESH(a6),a1
	jmp	rt_twin_stop
.go:	movem.l	d4/a4/a5,-(a7)
	move.l	d0,d2			; mov [19D8Ch], eax
	CL_STORE	($19d8c,a3)
	move.l	($19e4c,a3),d6		; sub eax, [19E4Ch]; sub eax, 32h
	ror.w	#8,d6
	swap	d6
	ror.w	#8,d6
	sub.l	d6,d0
	subi.l	#$32,d0
	move.b	d0,($19e10,a3)		; mov [19E10h], al
	move.b	d0,d6			; the eye's offset, for every column
	move.l	($19d88,a3),d2		; the slope
	ror.w	#8,d2
	swap	d2
	ror.w	#8,d2
	movea.l	d2,a0
	moveq	#0,d5			; xor ebp, ebp
	move.l	#$80,d1			; mov ecx, 80h
	lea	($320f8,a3),a1
	lea	($aff2,a3),a4
	lea	($3ce7f,a3),a5
	moveq	#96-1,d4
.left:	add.l	a0,d5			; add ebp, [19D88h]
	move.l	d5,d7
	add.l	d1,d7			; mov edx, ebp; add edx, ecx
	lsr.w	#8,d7			; DH
	CL_COL	sub
	subq.l	#8,a1
	lea	$30(a4),a4
	subq.l	#1,a5
	dbra	d4,.left
	moveq	#0,d5			; xor ebp, ebp; xor edx, edx
	moveq	#0,d7
	lea	($32100,a3),a1
	lea	($c1f2,a3),a4
	lea	($3ce80,a3),a5
	moveq	#96-1,d4
	bra.s	.right1
.right:	add.l	a0,d5
	move.l	d5,d7
	add.l	d1,d7
	lsr.w	#8,d7
.right1:
	CL_COL	add
	addq.l	#8,a1
	lea	$30(a4),a4
	cmpi.w	#96-16,d4		; past stub 111: the roll 3 on
	bne.s	.same
	addq.l	#3,a4
.same:	addq.l	#1,a5
	dbra	d4,.right
	; (root, 0C7D4h): add ebp, [19D88h]; mov edx, ebp; add edx, ecx, whose flags stay
	add.l	a0,d5
	move.l	d5,d2
	add.l	d1,d2
	move	ccr,d7
	andi.b	#$0f,d7
	move.b	d7,G_FL+1(a6)		; CF, OF, ZF, SF
	move.b	d2,G_PF(a6)		; PF: the result's low byte
	move.b	d5,d4
	eor.b	d1,d4
	eor.b	d2,d4
	andi.b	#$10,d4
	move.b	d4,G_AF(a6)		; AF: bit 4's carry
	movem.l	(a7)+,d4/a4/a5
	movea.l	G_ESH(a6),a1
	jmp	hle_columns_end
