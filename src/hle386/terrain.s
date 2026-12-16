; The native twin of the terrain's march, (root, 0C7E0h)-(root, 10BA7h): written for this
; project (annotations/hle.csv, docs/translator-design.md D17). After its setup (root,
; 095B5h) and the sky (root, 18AC0h), (root, 0F1F3h) clears a horizon byte for each of
; the view's 192 columns on the stack and walks the depth slices front to back: at each
; slice (root, 0F22Ah) the centre moves on and the perpendicular step is set from the two
; tables and the view's sine and cosine; then 96 steps walk left from the centre (horizon
; bytes 77h down to 18h above the slice's six pushes) and, from the centre again, 96 walk
; right (70h up to CFh above its four). A step reads the height at the 1024 x 1024 map
; point (GS, the XMS block) its 10.22 position gives, adds the eye's offset and projects
; it through the slice's table row; above the column's horizon, the step's stub (root,
; 0C7E0h + 30h k) takes the colour (its patched displacement), sets the row from the old
; horizon and its patched roll, keeps the new horizon and enters the run writer (root,
; 08480h) for the rows between, through a push of its return address. At the slice's
; end the horizon bytes are copied to the slice's row (root, 10B6Dh).
;
; Entered from the generated program at a leader of its row's entries, d7 its index:
; 0 (root, 0F1F3h), 1 (root, 0F22Ah), 2 + k after step k (k 0-191, the leader its stub's
; push names, the last (root, 10B6Dh)); it leaves through hle_terrain_exits, k for step
; k's stub, 192 (root, 0F22Ah), 193 (root, 10BA1h), with the original's guest state there
; (every register, the memory, the stack below ESP as the original's pushes left it; no
; flag is read at any of them). In the steps ECX and ESP are held in tr_ecx and tr_esp
; and d1, d4, a0, a1 hold the step count, the slice's EAX, the horizon byte and the map's
; base. A poll point with G_IRQ set (a stub's, (root, 0F22Ah)) leaves to its poll check,
; which enters again after the step or at the slice. CS and DS must share their base (the
; stubs are read through DS) and the stack must be 32-bit; the run writer's rows and the
; stack must not meet. Each is checked; a failure stops (rt_twin_stop).
;
; A stub is decoded (16r) into tr_tab, 16 bytes a stub: its colour displacement in host
; order, its pushed return address as the stub holds it, its biased row and column and the
; entry's generation. The table runs from stub 191 down to 0 to use the march's DBRA count.
; The stubs are written only by the march's setup ((root, 07461h) and
; (root, 09692h) on, code-writes.csv), which runs outside the twin, but guest code runs
; between an exit and the next entry: every entry starts a generation (tr_gen), and a
; stub is decoded again at its first draw in it. An entry decodes nothing itself: with an
; interrupt pending the twin leaves at every stub's poll point and is entered again.
	xref	rt_twin_stop

TR_STUBS	equ	$afe0		; (root, 0C7E0h): the first stub's EIP; 30h bytes each
TR_DISP	equ	4			; a stub's colour displacement (patched)
TR_ROLL	equ	18			; its roll immediate (patched)
TR_COL	equ	1			; its column byte
TR_RET	equ	33			; its pushed return address
TR_LONG	equ	112			; from this stub on, [esp + K] takes a disp32: the roll 3 on, the push 6
TT_DISP	equ	0			; tr_tab's entry: the colour displacement, host order
TT_RET	equ	4			; the pushed return address, the stub's bytes
TT_ROW	equ	8			; high byte: (roll - 1) xor 80h, low byte: column
TT_GEN	equ	10			; the generation it was decoded in (tr_gen; 0 never)

; a little-endian dword from guest memory into a data register, and back
TR_LD	macro
	move.l	\1,\2
	ror.w	#8,\2
	swap	\2
	ror.w	#8,\2
	endm
TR_ST	macro
	ror.w	#8,\1
	swap	\1
	ror.w	#8,\1
	move.l	\1,\2
	endm
; d3 = ((EDX >> 22) << 10) | (EDI >> 22): shld ebx, edx, 10; shld ebx, edi, 10 from 0;
; by bit fields (16w): EDX's top 20 bits, EDI's top ten inserted as the low ten
TR_IDX	macro
	ifd	PLANT_TWIN_TERRAIN_IDX
	move.l	a5,d3			; tests/hle386_sabotage.py: the two positions swapped
	bfextu	d3{0:20},d3
	bfextu	d2{0:10},d6
	else
	bfextu	d2{0:20},d3
	move.l	a5,d6
	bfextu	d6{0:10},d6
	endc
	bfins	d6,d3{22:10}
	endm
; ECX and ESP held, with the rows' base (the run writer's 64 KiB, from its middle) and the
; return address's slot below ESP
TR_HOLD	macro
	move.l	d1,tr_ecx
	move.l	d4,tr_esp
	move.l	d1,d6
	clr.w	d6
	add.l	a3,d6
	addi.l	#$8000,d6
	move.l	d6,tr_rows
	move.l	d4,d6
	subq.l	#4,d6
	move.l	d6,tr_retp
	endm
; step k's stub and the run writer, inline (d1 = \2 - k, \3 the half's table offset,
; d3 = EBX, d7 = AH, \1 the column's horizon byte):
; mov cl, col; mov al, [ebx + disp]; xor ebx, ebx; mov bl, [esp + K];
; mov ch, bl; add ch, roll; mov [esp + K], ah; sub bl, ah; lea ebx, [ebx * 4 + 6C80h];
; push ret; jmp ebx; then mov [ecx], al; inc ch for each row up to AH, and its ret. EAX
; and EBX are not read again before they are written (the next step, the slice's end);
; a1, the map's base, is loaded again after.
TR_DRAW	macro
	move.w	d1,d6
	add.w	d6,d6
	lea	(tr_tab+\3,za0,d6.w*8),a1
	move.w	tr_gen,d0
	cmp.w	TT_GEN(a1),d0
	beq.s	.k\@
	move.w	#\2,d6
	sub.w	d1,d6			; the stub's number
	bsr	.stub			; not yet decoded in this entry
.k\@:	move.l	TT_DISP(a1),d0
	add.l	d3,d0
	move.b	(a3,d0.l),d3		; AL: the colour
	move.l	tr_retp,d0
	move.l	TT_RET(a1),(a2,d0.l)	; the pushed return address
	moveq	#0,d0
	move.b	d7,d0			; AH: the new horizon
	move.b	\1,d7			; BL: the horizon before
	move.b	d0,\1
	sub.b	d7,d0			; the rows: AH - BL, 1-255
	ifd	PLANT_TWIN_TERRAIN
	subq.b	#1,d0			; tests/hle386_sabotage.py: one row short
	beq.s	.n\@
	endc
	subq.w	#1,d0
	lsl.w	#8,d7			; old horizon in the row byte
	move.w	TT_ROW(a1),d6
	add.w	d7,d6			; biased index of the row before the first
	movea.l	tr_rows,a1
	move.w	#$100,d7
	ifd	PLANT_TWIN_TERRAIN_WRAP
	ext.l	d6			; tests/hle386_sabotage.py: carry across the row byte
	move.l	#$100,d7
.p\@:	add.l	d7,d6
	move.b	d3,(a1,d6.l)
	else
.p\@:	add.w	d7,d6
	move.b	d3,(a1,d6.w)		; signed index from the middle of the 64 KiB
	endc
	dbra	d0,.p\@
	eori.w	#$8000,d6
	move.w	d6,tr_ecx+2		; CH: last row, CL: column
.n\@:	movea.l	G_GSH(a6),a1
	endm
; d7 = the step's projected height (AH), d0 its AL: mov eax, [esp]; add al, gs:[ebx];
; mov ah, [eax]
TR_PROJ	macro
	move.l	d4,d0
	add.b	(a1,d3.l),d0
	move.b	(a3,d0.l),d7
	endm

hle_terrain:
	moveq	#1,d6
	movea.l	G_CSH(a6),a0
	cmpa.l	a0,a3
	bne	.stop
	moveq	#2,d6
	tst.b	G_SSZ(a6)
	beq	.stop
	ifd	PLANT_TWIN_TERRAIN_TABLE
	tst.w	tr_gen			; tests/hle386_sabotage.py: one generation, the first entry's
	bne.s	.gen
	endc
	addq.w	#1,tr_gen		; a new generation: every stub to be decoded again
	beq	.wrap
.gen:	subq.l	#1,d7
	bcs.s	.start
	beq	.slice
	subq.l	#1,d7			; d7 = k
	cmpi.l	#95,d7
	bcs	.left			; k 0-94: on to step k + 1
	beq	.mid			; k 95: the right half
	cmpi.l	#191,d7
	bcs	.right			; k 96-190
	beq	.end			; k 191: the slice's end
.stop1:	moveq	#3,d6
.stop:	movea.l	G_ESH(a6),a1
	jmp	rt_twin_stop

; (root, 0F1F3h): the horizon bytes cleared (rep stosd through ES), the centre, the eye
.start:	subi.l	#$c0,d4
	movea.l	d4,a5
	moveq	#0,d0
	moveq	#$30-1,d1
.clr:	move.l	d0,(a1,a5.l)
	addq.l	#4,a5
	dbra	d1,.clr
	moveq	#0,d1
	TR_LD	($19d64,a3),d6
	movea.l	d6,a5
	TR_LD	($19d68,a3),d3
	TR_LD	($19eec,a3),d0
	TR_ST	d0,($19f6c,a3)
	move.b	($19e8c,a3),d0
	not.b	d0
	lsr.b	#1,d0
	move.b	d0,($19f6c,a3)
	TR_LD	($19f6c,a3),d0
	; (root, 0F22Ah), a poll point
.head:	tst.b	G_IRQ(a6)
	beq.s	.slice
	move.l	#192,d6
	bra	.exit

; (root, 0F22Ah): the slice's centre and perpendicular step, its six pushes
.slice:	subq.l	#4,d4			; push ecx
	move.l	d1,d6
	TR_ST	d6,(a2,d4.l)
	lea	($1a35c,a3),a0
	TR_LD	(a0,d1.l*4),d0
	TR_LD	($19d40,a3),d6
	muls.l	d6,d2:d0		; imul dword [19D40h]
	adda.l	d2,a5			; add edi, edx
	TR_LD	(a0,d1.l*4),d0
	TR_LD	($19d44,a3),d6
	muls.l	d6,d2:d0
	sub.l	d2,d3			; sub ebx, edx
	subq.l	#4,d4			; push edi
	move.l	a5,d6
	TR_ST	d6,(a2,d4.l)
	subq.l	#4,d4			; push ebx
	move.l	d3,d6
	TR_ST	d6,(a2,d4.l)
	lea	($19f74,a3),a0
	TR_LD	(a0,d1.l*4),d0
	TR_LD	($19d40,a3),d6
	muls.l	d6,d2:d0
	movea.l	d2,a4			; mov esi, edx
	TR_LD	(a0,d1.l*4),d0
	TR_LD	($19d44,a3),d6
	muls.l	d6,d2:d0
	move.l	d2,d5			; mov ebp, edx
	TR_LD	($19f00,a3),d1		; mov ecx, [19F00h]
	move.l	d3,d2			; mov edx, ebx
	subq.l	#4,d4			; push edi
	move.l	a5,d6
	TR_ST	d6,(a2,d4.l)
	subq.l	#4,d4			; push edx
	move.l	d2,d6
	TR_ST	d6,(a2,d4.l)
	TR_LD	($19f6c,a3),d0		; push dword [19F6Ch]
	subq.l	#4,d4
	move.l	d0,d6
	TR_ST	d6,(a2,d4.l)
	; the run writer's 64 KiB (ECX's top word) clear of the slice's stack
	move.l	d1,d6
	clr.w	d6
	add.l	G_DSH(a6),d6		; the rows' host base
	move.l	d4,d7
	subq.l	#4,d7
	add.l	G_SSH(a6),d7		; the lowest stack byte written (a push below ESP)
	sub.l	d6,d7
	cmpi.l	#$10000,d7
	bcc.s	.clear
	moveq	#4,d6
	bra	.stop
.clear:	move.l	d6,d7			; and the other way: the stack's top below the rows
	move.l	d4,d6
	addi.l	#24+$c0,d6
	add.l	G_SSH(a6),d6
	cmp.l	d7,d6
	bls.s	.clear2
	move.l	d4,d6			; the stack's bottom past the rows' end
	subq.l	#4,d6
	add.l	G_SSH(a6),d6
	addi.l	#$10000,d7
	cmp.l	d7,d6
	bcc.s	.clear2
	moveq	#4,d6
	bra	.stop
.clear2:
	; step 0, at the centre
	TR_HOLD
	move.l	d0,d4			; the slice's EAX
	movea.l	G_GSH(a6),a1
	move.l	tr_esp,d6
	lea	$78(a2,d6.l),a0
	moveq	#95,d1
	bra.s	.b1

; the left half: step k compares horizon byte 77h - k above the slice's six pushes
.left:	bsr	.steps
	move.l	tr_esp,d6
	lea	$77(a2,d6.l),a0
	suba.l	d7,a0			; above step k + 1's byte (cmp.b -(a0))
	moveq	#94,d1
	sub.l	d7,d1
.s1:	sub.l	a4,d2			; sub edx, esi
	suba.l	d5,a5			; sub edi, ebp
.b1:	TR_IDX
	TR_PROJ
	cmp.b	-(a0),d7
	dbhi	d1,.s1
	bls	.mid0
	tst.b	G_IRQ(a6)
	bne	.xleft
	TR_DRAW	(a0),95,96*16
	dbra	d1,.s1
.mid0:	bra.s	.mid1

; after step 95 (root, 0FE75h): sub edx, esi; sub edi, ebp; pop eax; pop edx; pop edi;
; push eax; the right half from the centre
.mid:	bsr	.steps
.mid1:	sub.l	a4,d2
	suba.l	d5,a5
	move.l	tr_esp,d6
	TR_LD	(a2,d6.l),d0		; pop eax
	TR_LD	4(a2,d6.l),d2		; pop edx
	TR_LD	8(a2,d6.l),d3		; pop edi
	movea.l	d3,a5
	addq.l	#8,d6			; push eax
	move.l	d6,tr_esp
	subq.l	#4,d6
	move.l	d6,tr_retp
	addq.l	#4,d6
	move.l	d0,d3
	TR_ST	d3,(a2,d6.l)
	lea	$70(a2,d6.l),a0
	moveq	#95,d1
	bra.s	.s2

; the right half: step k (96-191) compares horizon byte 70h + k - 96 above its four
.right:	bsr	.steps
	move.l	tr_esp,d6
	lea	$70-95(a2,d6.l),a0
	adda.l	d7,a0			; step k + 1's byte (cmp.b (a0)+)
	move.l	#190,d1
	sub.l	d7,d1
.s2:	add.l	a4,d2			; add edx, esi
	adda.l	d5,a5			; add edi, ebp
	TR_IDX
	TR_PROJ
	cmp.b	(a0)+,d7
	dbhi	d1,.s2
	bls	.end0
	tst.b	G_IRQ(a6)
	bne	.xright
	TR_DRAW	-1(a0),191,0
	dbra	d1,.s2
.end0:	move.l	tr_ecx,d1
	move.l	tr_esp,d4
	movea.l	G_ESH(a6),a1

; (root, 10B6Dh): pop eax; inc word [19F6Dh]; the horizon bytes to the slice's row (rep
; movsd, DS:ESI to ES:EDI); pop ebx; pop edi; pop ecx; inc ecx; cmp ecx, [19F70h]; jb
.end:	TR_LD	(a2,d4.l),d0
	addq.l	#4,d4
	move.b	($19f6d,a3),d6
	move.b	($19f6e,a3),d7
	lsl.w	#8,d7
	move.b	d6,d7
	addq.w	#1,d7
	move.b	d7,($19f6d,a3)
	lsr.w	#8,d7
	move.b	d7,($19f6e,a3)
	move.l	d4,d6
	addi.l	#$c,d6
	movea.l	d6,a4			; mov esi, esp; add esi, 0Ch
	TR_LD	8(a2,d4.l),d6
	lsl.l	#8,d6
	TR_LD	($19ef0,a3),d7
	add.l	d7,d6
	addi.l	#$20,d6
	movea.l	d6,a5
	moveq	#$30-1,d1
.copy:	move.l	(a3,a4.l),(a1,a5.l)
	addq.l	#4,a4
	addq.l	#4,a5
	dbra	d1,.copy
	moveq	#0,d1
	TR_LD	(a2,d4.l),d3		; pop ebx
	TR_LD	4(a2,d4.l),d6		; pop edi
	movea.l	d6,a5
	TR_LD	8(a2,d4.l),d1		; pop ecx
	addi.l	#12,d4
	addq.l	#1,d1
	TR_LD	($19f70,a3),d6
	cmp.l	d6,d1
	bcs	.head
	move.l	#193,d6			; (root, 10BA1h): add esp, 0C0h; ret

; leave through hle_terrain_exits[d6]
.exit:	lea	hle_terrain_exits,a0
	movea.l	(a0,d6.w*4),a0
	jmp	(a0)

; a stub's poll point with G_IRQ set: calculate k and restore the stub's entry state
.xleft:	moveq	#95,d6
	bra.s	.xstub
.xright:	move.l	#191,d6
.xstub:	sub.w	d1,d6			; k = 95 - d1 on the left, 191 - d1 on the right
	ror.w	#8,d0			; AH = the projected height
	move.b	d7,d0
	ror.w	#8,d0
	move.l	tr_ecx,d1
	move.l	tr_esp,d4
	movea.l	G_ESH(a6),a1
	bra.s	.exit

; an entry after a step (d7 = k): ECX and ESP held, the slice's EAX from [ESP]
.steps:	TR_HOLD
	TR_LD	(a2,d4.l),d4
	movea.l	G_GSH(a6),a1
	rts

; stub k's entry decoded (a1 the entry, d6 = k, d0 = tr_gen; d0 and d6 not kept):
; CS's base is DS's, checked at the entry
.stub:	move.w	d0,TT_GEN(a1)
	move.l	a4,-(a7)
	move.w	d6,d0
	mulu.w	#48,d0
	lea	(TR_STUBS,a3,d0.l),a4	; the stub
	TR_LD	TR_DISP(a4),d0
	move.l	d0,TT_DISP(a1)
	move.b	TR_COL(a4),TT_ROW+1(a1)
	cmpi.w	#TR_LONG,d6
	bcs.s	.sshort
	addq.l	#3,a4			; the roll 3 on, the push 6 on
	move.l	TR_RET+3(a4),TT_RET(a1)
	bra.s	.sroll
.sshort:	move.l	TR_RET(a4),TT_RET(a1)
.sroll:	move.b	TR_ROLL(a4),d0
	subi.b	#$81,d0			; roll - 1, with the sign bit biased
	move.b	d0,TT_ROW(a1)
	movea.l	(a7)+,a4
	rts

; tr_gen wrapped to 0: every entry's generation cleared, the generation 1
.wrap:	movem.l	d0/a0,-(a7)
	lea	tr_tab+TT_GEN,a0
	move.w	#192-1,d0
.wclr:	clr.w	(a0)
	lea	16(a0),a0
	dbra	d0,.wclr
	move.w	#1,tr_gen
	movem.l	(a7)+,d0/a0
	bra	.gen

	section	.bss,bss
tr_ecx:	ds.l	1
tr_esp:	ds.l	1
tr_rows:	ds.l	1		; the rows' host base + 8000h (TR_HOLD)
tr_retp:	ds.l	1		; ESP - 4: the return address's slot
tr_tab:	ds.b	192*16
tr_gen:	ds.w	1		; the entry's generation, 1-65535
	section	.text,code
