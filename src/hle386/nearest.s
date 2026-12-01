; The native twin of the nearest-colour search, (root, 2D2F0h)-(root, 2D36Ch): written for
; this project (annotations/hle.csv, docs/translator-design.md D17). The palette's loaders
; call it (the remap's (root, 2D419h) a colour at a time, and eleven others) for the
; colour in [2BAE8h]-[2BAEAh]: the first two mapped through the byte table at 2BAA0h and
; the third doubled are pushed as a dword, and each palette entry [2BAE4h]-[2BAE0h] of the
; 3-byte table at 2A950h is priced as the sum of three dword tables (2AEA0h, 2B2A0h,
; 2B6A0h) indexed by its bytes' differences from the pushed ones. EBX keeps the cheapest
; entry (EDX its price); a price of 0 ends the search.
;
; Entered from the generated program at a leader of its row's entries with the guest
; state there and d7 that leader's index (2D2F0h; 2D330h past its poll check); it leaves
; through its row's exits with the original's state at that leader: every register, the
; memory (the pushed dword), and at the poll point the flags the original has there. The
; two ends, (root, 2D35Ah) and (root, 2D369h), `add esp, 4; ret`, set their own flags. At
; the loop's poll point (2D330h) with G_IRQ set it leaves to that point's poll check,
; which delivers and enters again. EAX above its low byte is 0 in the loop (the entry's
; `xor eax, eax`); an entry at the poll point with it otherwise stops (rt_twin_stop).
	xref	rt_twin_stop

; a little-endian dword from guest memory into a data register
NR_LD	macro
	move.l	\1,\2
	ror.w	#8,\2
	swap	\2
	ror.w	#8,\2
	endm

hle_nearest:
	tst.l	d7
	beq.s	.start
	subq.l	#1,d7
	bne.s	.stop1
	cmpi.l	#$ff,d0			; (root, 2D330h), its poll check made
	bhi.s	.stop2
	move.l	a5,d7			; EDI in d7; a5 the pushed dword, a0 the tables
	movea.l	d4,a5
	adda.l	a2,a5
	lea	($2aea0,a3),a0
	adda.l	a3,a4			; ESI as a host address
	bra	.lp1
.stop2:	moveq	#2,d6			; EAX above its low byte not 0
	jmp	rt_twin_stop
.stop1:	moveq	#1,d6			; an entry index out of range
	jmp	rt_twin_stop

.start:	moveq	#0,d0			; xor eax, eax
	move.b	($2bae8,a3),d0		; mov al, [2BAE8h]; mov bh, [eax + 2BAA0h]
	moveq	#0,d6
	move.b	($2baa0,a3,d0.l),d6
	move.b	($2bae9,a3),d0		; mov al, [2BAE9h]; mov bl, [eax + 2BAA0h]
	andi.l	#$ffff0000,d3
	lsl.w	#8,d6
	or.w	d6,d3
	move.b	($2baa0,a3,d0.l),d3
	lsl.l	#8,d3			; shl ebx, 8
	move.b	($2baea,a3),d6		; mov bl, [2BAEAh]; shl bl, 1
	add.b	d6,d6
	move.b	d6,d3
	subq.l	#4,d4			; push ebx
	move.l	d3,d6
	ror.w	#8,d6
	swap	d6
	ror.w	#8,d6
	move.l	d6,(a2,d4.l)
	NR_LD	($2bae0,a3),d1		; mov ecx, [2BAE0h]; inc ecx; mov ebp, [2BAE4h];
	addq.l	#1,d1			; sub ecx, ebp
	NR_LD	($2bae4,a3),d5
	move.l	d1,d6			; d6 ECX before the sub, for the poll's flags
	sub.l	d5,d1
	move.l	d5,d7			; lea esi, [ebp + ebp*2 + 2A950h]
	add.l	d5,d7
	add.l	d5,d7
	addi.l	#$2a950,d7
	movea.l	d7,a4
	moveq	#-1,d2			; mov edx, 0FFFFFFFFh
	tst.b	G_IRQ(a6)		; (root, 2D330h), first from the entry
	beq.s	.go
	; the poll: the flags of `sub ecx, ebp`
	move.l	d6,d7
	sub.l	d5,d7
	move	ccr,d7
	andi.b	#$0f,d7
	move.b	d7,G_FL+1(a6)
	move.b	d1,G_PF(a6)
	eor.l	d5,d6
	eor.l	d1,d6
	andi.b	#$10,d6
	move.b	d6,G_AF(a6)
	jmp	R_2D330
.go:	move.l	a5,d7			; EDI in d7; a5 the pushed dword, a0 the tables
	movea.l	d4,a5
	adda.l	a2,a5
	lea	($2aea0,a3),a0
	adda.l	a3,a4
	bra	.lp1

.lp:	tst.b	G_IRQ(a6)		; (root, 2D330h), a poll point
	bne.s	.xpoll
.lp1:	move.b	(a4)+,d0		; lodsb; sub al, [esp + 2]; mov edi, [eax*4 + 2AEA0h]
	sub.b	2(a5),d0
	NR_LD	(a0,d0.l*4),d7
	move.b	(a4)+,d0		; lodsb; sub al, [esp + 1]; add edi, [eax*4 + 2B2A0h]
	sub.b	1(a5),d0
	NR_LD	($400,a0,d0.l*4),d6
	add.l	d6,d7
	move.b	(a4)+,d0		; lodsb; sub al, [esp]; add edi, [eax*4 + 2B6A0h]
	ifd	PLANT_TWIN_NEAREST
	sub.b	1(a5),d0		; tests/hle386_sabotage.py: the third byte's difference from the second
	else
	sub.b	(a5),d0
	endc
	NR_LD	($800,a0,d0.l*4),d6
	add.l	d6,d7
	cmp.l	d2,d7			; cmp edi, edx; jb 2D35Eh
	blo.s	.best
	addq.l	#1,d5			; inc ebp; loop 2D330h
	subq.l	#1,d1
	bne.s	.lp
	movea.l	#R_2D35A,a0
	bra.s	.out
.best:	move.l	d7,d2			; (root, 2D35Eh): mov edx, edi; mov ebx, ebp;
	move.l	d5,d3			; or edi, edi; je 2D369h
	tst.l	d7
	beq.s	.end2
	addq.l	#1,d5			; inc ebp; loop 2D330h
	subq.l	#1,d1
	bne.s	.lp
.end2:	movea.l	#R_2D369,a0
.out:	suba.l	a3,a4
	movea.l	d7,a5
	movea.l	G_SSH(a6),a2
	jmp	(a0)

; the poll after `inc ebp; loop`: CF 0 (the cmp's not below, or the or's), the rest inc's
.xpoll:	suba.l	a3,a4
	movea.l	d7,a5
	movea.l	G_SSH(a6),a2
	move.l	d5,d6
	subq.l	#1,d6
	move.l	d6,d7
	addq.l	#1,d7
	move	ccr,d7
	andi.b	#$0e,d7
	move.b	d7,G_FL+1(a6)
	move.b	d5,G_PF(a6)
	eor.l	d5,d6
	andi.b	#$10,d6
	move.b	d6,G_AF(a6)
	jmp	R_2D330
