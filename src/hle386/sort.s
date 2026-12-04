; The native twin of the depth sort, (root, 26411h)-(root, 2645Ah): written for this
; project (annotations/hle.csv, docs/translator-design.md D17). The view's objects (root,
; 263A7h) sort the 130 indices at DS:1FCBCh (positions 1-130, a long each) by the long
; keys at DS:20AF4h (key v at 20AF4h + 4v), a selection sort from position 130 down
; (DERIVED from the code):
;   26411 mov edx, 82h
;   26416 mov ecx, edx; mov eax, edx; dec ecx; je 2645Bh
;   2641D mov ebp, [edx*4 + 1FCBCh]; mov esi, [ebp*4 + 20AF4h]
;   2642B mov ebp, [ecx*4 + 1FCBCh]; mov edi, [ebp*4 + 20AF4h]; cmp edi, esi; jl 26441h
;   2643D mov esi, edi; mov eax, ecx
;   26441 loop 2642Bh
;   26443 mov ecx, [eax*4 + 1FCBCh]; xchg [edx*4 + 1FCBCh], ecx;
;         mov [eax*4 + 1FCBCh], ecx; dec edx; jmp 26416h
; The compare is signed and skips only a smaller key: of equal keys the later found (the
; lower position) becomes the largest.
;
; Entered from the generated program at a leader of its row's entries with the guest
; state there and d7 that leader's index (26411h, which makes the check of the poll point
; at 26416h the original passes next; 26416h and 2642Bh past their poll checks: the
; lockstep counts every poll visit); it leaves through its row's exits with the original's state at that leader:
; every register, the memory and the flags (at 2642Bh the last compare's, or the pass's
; dec ecx; at 26416h dec edx's and at 2645Bh dec ecx's, each with the last compare's CF).
; At the poll points (26416h, 2642Bh) with G_IRQ set it leaves to that point's poll
; check, which delivers and enters again; the sort's end leaves at 2645Bh. Without G_IRQ
; at its entry and with EDX and every index 1-130 (keys clear of the indices: only the
; indices are written), it compares the keys from a copy by position (so_kk), built at
; the entry and swapped with the indices; otherwise it reads them from guest memory as
; the original does.
	xref	rt_twin_stop

SO_SW	macro				; a little-endian long's bytes
	ror.w	#8,\1
	swap	\1
	ror.w	#8,\1
	endm

; the loop reading the keys from guest memory (a2 DS:20AF4h; a1 DS:1FCBCh, d4 the largest
; key before its last change), every register kept as the original's
so_m_outer:
	tst.b	G_IRQ(a6)		; (root, 26416h), a poll point
	bne	so_x16
so_m_outer1:
	move.l	d2,d1			; mov ecx, edx; mov eax, edx; dec ecx; je 2645Bh
	move.l	d2,d0
	subq.l	#1,d1
	beq	so_xend
	move.l	(a1,d2.l*4),d5		; mov ebp, [edx*4 + 1FCBCh]
	SO_SW	d5
	move.l	(a2,d5.l*4),d7		; mov esi, [ebp*4 + 20AF4h]
	SO_SW	d7
	movea.l	d7,a4
so_m_inner:
	tst.b	G_IRQ(a6)		; (root, 2642Bh), a poll point
	bne	so_m_x2b
so_m_inner1:
	move.l	(a1,d1.l*4),d5		; mov ebp, [ecx*4 + 1FCBCh]
	SO_SW	d5
	move.l	(a2,d5.l*4),d7		; mov edi, [ebp*4 + 20AF4h]
	SO_SW	d7
	movea.l	d7,a5
	cmp.l	a4,d7			; cmp edi, esi; jl 26441h
	ifd	PLANT_TWIN_SORT
	ble.s	so_m_skip		; tests/hle386_sabotage.py: equal keys the other way
	else
	blt.s	so_m_skip
	endc
	move.l	a4,d4			; mov esi, edi; mov eax, ecx
	movea.l	d7,a4
	move.l	d1,d0
so_m_skip:
	subq.l	#1,d1			; loop 2642Bh
	bne.s	so_m_inner
	bsr	so_cmpfl		; (root, 26443h): the last compare's CF
	bsr	so_swap
	bra	so_m_outer

; the loop on the copy (a2 so_kk): ESI in d3 and EDI in so_kk, ESI, EDI and EBP set at
; the pass's end and at a poll exit
so_f_outer:
	tst.b	G_IRQ(a6)		; (root, 26416h), a poll point
	bne	so_x16
so_f_outer1:
	move.l	d2,d1			; mov ecx, edx; mov eax, edx; dec ecx; je 2645Bh
	move.l	d2,d0
	subq.l	#1,d1
	beq	so_xend
	move.l	(a1,d2.l*4),d5		; mov ebp, [edx*4 + 1FCBCh]
	SO_SW	d5
	move.l	(a2,d2.l*4),d3		; mov esi, [ebp*4 + 20AF4h]
so_f_inner:
	tst.b	G_IRQ(a6)		; (root, 2642Bh), a poll point
	bne	so_f_x2b
so_f_inner1:
	cmp.l	(a2,d1.l*4),d3		; cmp edi, esi; jl 26441h: ESI above EDI
	ifd	PLANT_TWIN_SORT
	bge.s	so_f_skip		; tests/hle386_sabotage.py: equal keys the other way
	else
	bgt.s	so_f_skip
	endc
	move.l	d3,d4			; mov esi, edi; mov eax, ecx
	move.l	(a2,d1.l*4),d3
	move.l	d1,d0
so_f_skip:
	subq.l	#1,d1			; loop 2642Bh
	bne.s	so_f_inner
	movea.l	d3,a4			; ESI; EDI and EBP position 1's, read last
	move.l	4(a2),d7
	movea.l	d7,a5
	move.l	4(a1),d5
	SO_SW	d5
	bsr	so_cmpfl		; (root, 26443h): the last compare's CF
	lea	(a2,d0.l*4),a0		; the copy's swap, then the indices'
	move.l	(a2,d2.l*4),d7
	move.l	(a0),(a2,d2.l*4)
	move.l	d7,(a0)
	bsr	so_swap
	bra	so_f_outer

; (root, 26443h): [EAX] and [EDX] swapped, ECX [EDX] before, dec edx
so_swap:
	lea	(a1,d0.l*4),a0
	move.l	(a1,d2.l*4),d6
	move.l	(a0),(a1,d2.l*4)
	move.l	d6,(a0)
	SO_SW	d6
	move.l	d6,d1
	subq.l	#1,d2
	rts

hle_sort:
	cmpi.l	#3,d7
	blo.s	.go
	moveq	#1,d6			; an entry index out of range
	jmp	rt_twin_stop
.go:	movem.l	d3-d4/a1-a2,-(a7)
	move.b	d7,so_entry
	move.b	G_FL+1(a6),d6		; the last compare's CF, from the entry's flags
	andi.b	#1,d6
	move.b	d6,so_cf
	lea	$1fcbc(a3),a1
	tst.l	d7
	bne.s	.e
	move.l	#$82,d2			; (root, 26411h): mov edx, 82h
	tst.b	G_IRQ(a6)		; (root, 26416h), a poll point the original passes next
	beq.s	.e
	move.l	#R_26416,d7		; its check: the flags as at the entry
	bra	so_out
.e:	tst.b	G_IRQ(a6)
	bne.s	.mem			; one step to the next poll point
	move.l	d2,d6
	subq.l	#1,d6
	cmpi.l	#130,d6
	bhs.s	.mem
	lea	$20af4(a3),a0		; the copy: each position's key
	lea	so_kk+4,a2
	moveq	#4,d6
	move.w	#130-1,d4
.copy:	move.l	(a1,d6.l),d7
	SO_SW	d7
	subq.l	#1,d7
	cmpi.l	#130,d7
	bhs.s	.mem			; an index outside 1-130
	move.l	4(a0,d7.l*4),d7
	SO_SW	d7
	move.l	d7,(a2)+
	addq.l	#4,d6
	dbra	d4,.copy
	lea	so_kk,a2
	move.l	a4,d3			; ESI
	cmpi.b	#2,so_entry
	beq	so_f_inner1
	bra	so_f_outer1
.mem:	lea	$20af4(a3),a2
	cmpi.b	#2,so_entry
	beq	so_m_inner1
	bra	so_m_outer1

so_f_x2b:
	movea.l	d3,a4			; ESI
	move.l	d1,d6			; EDI and EBP: position ECX + 1's, if read
	addq.l	#1,d6
	cmp.l	d2,d6
	beq.s	so_m_x2b
	move.l	(a1,d6.l*4),d5
	SO_SW	d5
	move.l	(a2,d6.l*4),d7
	movea.l	d7,a5
so_m_x2b:				; the poll at 2642Bh
	move.l	d1,d6
	addq.l	#1,d6
	cmp.l	d2,d6
	beq.s	.first
	bsr	so_cmpfl		; after a compare: its flags
	bra.s	.out
.first:	move.l	d1,d6			; the pass's first: dec ecx's
	bsr	so_decfl
.out:	move.l	#R_2642B,d7
	bra.s	so_out
so_x16:	move.l	d2,d6			; the poll at 26416h: dec edx's flags
	bsr	so_decfl
	move.l	#R_26416,d7
	bra.s	so_out
so_xend:
	moveq	#0,d6			; (root, 2645Bh): dec ecx's flags
	bsr	so_decfl
	move.l	#R_2645B,d7
so_out:	movem.l	(a7)+,d3-d4/a1-a2
	movea.l	d7,a0
	jmp	(a0)

; the flags of a dec to d6, CF so_cf's (d4, d6, d7 changed)
so_decfl:
	move.l	d6,d7
	addq.l	#1,d7			; the operand
	move.l	d7,d6
	subq.l	#1,d6
	move	ccr,d4
	andi.b	#$0e,d4			; OF, ZF, SF
	or.b	so_cf,d4
	move.b	d4,G_FL+1(a6)
	move.b	d6,G_PF(a6)		; PF: the result's low byte
	eor.l	d7,d6
	andi.b	#$10,d6
	move.b	d6,G_AF(a6)		; AF: bit 4's borrow
	rts

; the flags of the compare at position ECX + 1: cmp edi, esi with ESI before that
; compare (d4 if it changed ESI, EAX then that position), its CF also to so_cf (d4, d6,
; d7 changed)
so_cmpfl:
	move.l	d1,d6
	addq.l	#1,d6
	move.l	a4,d7
	cmp.l	d0,d6
	bne.s	.n
	move.l	d4,d7
.n:	move.l	a5,d6
	sub.l	d7,d6
	move	ccr,d4
	andi.b	#$0f,d4
	move.b	d4,G_FL+1(a6)		; CF, OF, ZF, SF
	andi.b	#1,d4
	move.b	d4,so_cf
	move.b	d6,G_PF(a6)
	eor.l	d7,d6
	move.l	a5,d7
	eor.l	d7,d6
	andi.b	#$10,d6
	move.b	d6,G_AF(a6)
	rts

	section	.bss,bss
so_kk:	ds.l	131			; each position's key, native (1-130)
so_cf:	ds.b	1
so_entry:
	ds.b	1
	section	.text,code
