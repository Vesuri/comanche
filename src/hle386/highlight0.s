; The native twins of the menus' highlight (root, 27B1Eh), its four plane passes: written
; for this project (annotations/hle.csv, docs/translator-design.md D17). For each plane p
; the highlight selects the map mask 1 << p and the read map p, then remaps each row of
; its box through the 256-byte table at DS:5D100h in place, a word at a time (DERIVED from
; the code: (root, 27BC6h) EDX 5D100h, ECX the row's words, EDI the row in the window):
;   27BDB mov dl, [edi]; mov al, [edx]; mov dl, [edi + 1]; mov ah, [edx]; stosw;
;   loop 27BDB
; and the same at 27C11h, 27C47h and 27C7Ch (highlight1-3.s). In the VGA model a read in
; read mode 0 loads the four latches and returns the read map's byte, and a write in
; write mode 0's plain form writes each enabled plane (vga386.c), so with the map mask the
; read map's plane alone each word is the remap of two bytes of that plane in place, as
; the remap's twin (remap.s) does in memory.
;
; hle_highlight_pass: entered from a twin's entry (its poll check made) with the guest
; state there; it returns d7 = the exit's index (0 the poll point, 1 the loop's end) with
; the original's state at that leader: EDI, ECX, AL, AH and DL as the last word left them,
; the plane's bytes, the latches as the last byte read left them (vga386.c vga_rd: the
; read plane's byte before its write), one shown change when a byte written is in the
; shown page (vga386.c mark_run), the flags untouched (the loop changes none). At the
; loop's poll point with G_IRQ set it leaves to that point's poll check, which delivers
; and enters again. It stops on another entry index, ES other than DS, ECX 0 (the
; original's 2^32 words), another read or write form or a map mask other than the read
; map's plane, a row outside the window or across a plane's 64 KiB, or a table outside
; guest RAM or inside the VGA's addresses.
	xref	rt_twin_stop
	xref	vga_planes
	xref	vga_latch
	xref	vga_win_base
	xref	vga_win_size
	xref	vga_ld_plain
	xref	vga_st_plain
	xref	vga_shown_start
	xref	vga_shown_bytes
	xref	vga_shown_changes

hle_highlight0:
	jsr	hle_highlight_pass
	lea	hle_highlight0_exits,a0
	movea.l	(a0,d7.l*4),a0
	jmp	(a0)

hle_highlight_pass:
	tst.l	d7
	beq.s	.e0
	moveq	#1,d6			; an entry index out of range
	jmp	rt_twin_stop
.e0:	cmpa.l	a1,a3			; ES = DS
	beq.s	.es
	moveq	#2,d6
	jmp	rt_twin_stop
.es:	tst.l	d1			; ECX 0
	bne.s	.cx
	moveq	#3,d6
	jmp	rt_twin_stop
.cx:	movem.l	d3-d5/a2,-(a7)
	moveq	#0,d3
	move.b	vga_ld_plain,d3		; read mode 0 unchained: the read map + 1
	beq.s	.form
	subq.b	#1,d3			; d3 = the read map p
	moveq	#1,d7
	lsl.b	d3,d7
	cmp.b	vga_st_plain,d7		; write mode 0 plain, the map mask 1 << p
	beq.s	.row
.form:	moveq	#4,d6
	jmp	rt_twin_stop
.row:	move.l	a3,d4			; DS:EDI, linear, then its window offset
	sub.l	a6,d4
	add.l	a5,d4
	sub.l	vga_win_base,d4
	cmp.l	vga_win_size,d4
	bhs.s	.win
	cmpi.l	#$8000,d1		; 2 ECX bytes, inside the window and the plane
	bhi.s	.win
	move.l	d1,d7
	add.l	d7,d7
	add.l	d4,d7
	cmp.l	vga_win_size,d7
	bhi.s	.win
	andi.l	#$ffff,d4		; d4 = the row's plane offset
	move.l	d1,d7
	add.l	d7,d7
	add.l	d4,d7
	cmpi.l	#$10000,d7
	bls.s	.tab
.win:	moveq	#5,d6
	jmp	rt_twin_stop
.tab:	move.l	d2,d7			; the table T: EDX's high 24 bits, linear
	clr.b	d7
	add.l	a3,d7
	sub.l	a6,d7
	cmpi.l	#$400000-$100,d7	; inside guest RAM
	bhi.s	.tbad
	cmpi.l	#$c0000,d7		; and outside the VGA's addresses
	bhs.s	.tok
	cmpi.l	#$a0000-$100,d7
	bls.s	.tok
.tbad:	moveq	#6,d6
	jmp	rt_twin_stop
.tok:	movea.l	a6,a2
	adda.l	d7,a2			; the table, as a host address
	lea	vga_planes,a0
	move.l	d3,d7
	swap	d7			; p * 10000h
	adda.l	d7,a0
	adda.l	d4,a0			; the row in plane p
	move.l	d1,-(a7)		; ECX at the entry
	moveq	#0,d6			; the index: its high bits 0
	bra.s	.word			; the entry: its poll check made
.top:	tst.b	G_IRQ(a6)		; (the row's loop head), a poll point
	bne.s	.xtop
.word:	move.b	(a0),d6			; mov dl, [edi]; mov al, [edx]
	move.b	(a2,d6.w),(a0)+		; (the word's first byte, read before its write)
	move.b	(a0),d6			; mov dl, [edi + 1]; mov ah, [edx]; stosw
	ifd	PLANT_TWIN_HIGHLIGHT
	addq.b	#1,d6			; tests/hle386_sabotage.py: the second byte's next entry
	endc
	move.b	(a2,d6.w),(a0)+
	subq.l	#1,d1			; loop
	bne.s	.top
	moveq	#1,d7			; the loop's end
	bra.s	.out
.xtop:	moveq	#0,d7			; the poll
.out:	move.l	(a7)+,d5		; the bytes done: 2 (ECX at the entry - ECX)
	sub.l	d1,d5
	add.l	d5,d5
	adda.l	d5,a5			; EDI
	move.l	d4,-(a7)		; a shown change (vga386.c mark_run of the bytes written)
	sub.l	vga_shown_start,d4
	andi.l	#$ffff,d4
	tst.l	vga_shown_bytes
	beq.s	.latch
	cmp.l	vga_shown_bytes,d4
	blo.s	.mark
	add.l	d5,d4
	cmpi.l	#$10000,d4
	bls.s	.latch
.mark:	addq.l	#1,vga_shown_changes
.latch:	move.l	(a7)+,d4		; the latches: each plane's byte at the last read, the
	add.l	d5,d4			; read plane's before its write
	subq.l	#1,d4
	lea	vga_planes,a2
	adda.l	d4,a2
	lea	vga_latch,a1
	move.b	(a2),(a1)
	move.b	($10000,a2),1(a1)
	move.b	($20000,a2),2(a1)
	move.b	($30000,a2),3(a1)
	move.b	d6,(a1,d3.w)
	movea.l	a3,a1			; ES = DS
	move.b	d6,d2			; DL: the last byte read
	move.b	-2(a0),d0		; AL, AH: the last word written
	ror.w	#8,d0
	move.b	-1(a0),d0
	ror.w	#8,d0
	movem.l	(a7)+,d3-d5/a2
	rts
