; The native twin of the Sound Blaster mixer, (root, 06AB0h)-(root, 06BA9h): written for
; this project (annotations/hle.csv, docs/translator-design.md D17). The game's IRQ 7
; handler calls it (root, 03967h) to fill the next half of its DMA buffer: three channels,
; each a 16.16 position and step over 8-bit samples shifted and offset by its two patched
; immediates, summed with the echo ring, then mapped through the output table.
;
; Entered from the generated program (prog386.py twin_entry) at a leader of its row's
; entries, with the guest state there and d7 = that leader's index in them (06AB0h 06AEAh
; 06AFFh 06B29h 06B55h); it leaves through its
; row's exits with the guest state of the original at that leader: every register, the
; memory, the flags the leader reads. Between entry and exit it keeps the three positions
; and the ring count natively (mx_store writes them back). At each poll point with G_IRQ
; set it leaves to that point's poll check, which delivers and enters again. The
; aliasing it assumes (the output and the ring clear of what it holds) is checked at each
; entry; a failure stops (rt_twin_stop). An entry at a poll point continues past that
; point's check, which the generated code has just made.
;
; Live builds (RT_LIVE, open work 16o) play the channels on Paula from their state
; (src/platform/amiga/pcm_paula.c), so nothing hears the mix: at each sample boundary the
; twin skips to the sample in which the next channel ends (mx_skip), each position
; advanced by its step times the samples skipped and the ring count by them, and mixes
; only the samples in which a channel ends, as the original does. The channels' state
; leaves as the original's; the output half and the ring's bytes do not
; (tests/hle386.py --live).
	xref	rt_twin_stop

MX_POS0	equ	0			; the positions, native: [41FEh], [4202h], [4206h]
MX_POS1	equ	4
MX_POS2	equ	8
MX_CNT	equ	12			; the ring count [4228h], its mask [422Ch]
MX_MASK	equ	16
MX_LIM0	equ	20			; the sample ends [41F2h], [41F6h], [41FAh]
MX_LIM1	equ	24
MX_LIM2	equ	28
MX_BAS0	equ	32			; the sample bases [41E6h], [41EAh], [41EEh] as host addresses
MX_BAS1	equ	36
MX_BAS2	equ	40
MX_SH0	equ	44			; the shift counts (the patched immediates & 31)
MX_SH1	equ	48
MX_SH2	equ	52
MX_END	equ	56			; the output's end [5070h]
MX_RING	equ	60			; host addresses of the ring (4230h) and the table (4CA2h)
MX_TAB	equ	64
MX_AD0	equ	68			; the added immediates, bytes
MX_AD1	equ	69
MX_AD2	equ	70
MX_SIZE	equ	72

; a little-endian dword from guest memory into a data register, and back
MX_LD	macro
	move.l	\1,\2
	ror.w	#8,\2
	swap	\2
	ror.w	#8,\2
	endm
MX_ST	macro
	ror.w	#8,\1
	swap	\1
	ror.w	#8,\1
	move.l	\1,\2
	endm

hle_mixer:
	tst.l	d7			; (root, 06AB0h)
	bne.s	.load
	; (root, 06AB0h): the other half of the buffer, its end, the steps
	MX_LD	($5074,a3),d6
	eori.l	#$800,d6
	move.l	d6,d0
	MX_ST	d0,($5074,a3)
	MX_LD	($506c,a3),d0
	add.l	d0,d6
	movea.l	d6,a5
	addi.l	#$800,d6
	MX_ST	d6,($5070,a3)
	moveq	#0,d0
	moveq	#0,d2
	MX_LD	($41da,a3),d6
	movea.l	d6,a4
	MX_LD	($41de,a3),d1
	MX_LD	($41e2,a3),d5
.load:
	lea	hle_mixer_f,a1
	MX_LD	($41fe,a3),d6
	move.l	d6,MX_POS0(a1)
	MX_LD	($4202,a3),d6
	move.l	d6,MX_POS1(a1)
	MX_LD	($4206,a3),d6
	move.l	d6,MX_POS2(a1)
	MX_LD	($4228,a3),d6
	move.l	d6,MX_CNT(a1)
	MX_LD	($422c,a3),d6
	move.l	d6,MX_MASK(a1)
	MX_LD	($41f2,a3),d6
	move.l	d6,MX_LIM0(a1)
	MX_LD	($41f6,a3),d6
	move.l	d6,MX_LIM1(a1)
	MX_LD	($41fa,a3),d6
	move.l	d6,MX_LIM2(a1)
	MX_LD	($41e6,a3),d6
	add.l	a3,d6
	move.l	d6,MX_BAS0(a1)
	MX_LD	($41ea,a3),d6
	add.l	a3,d6
	move.l	d6,MX_BAS1(a1)
	MX_LD	($41ee,a3),d6
	add.l	a3,d6
	move.l	d6,MX_BAS2(a1)
	MX_LD	($5070,a3),d6
	move.l	d6,MX_END(a1)
	moveq	#31,d6
	and.b	($5309,a3),d6		; (root, 06B07h) shr al, imm
	move.l	d6,MX_SH0(a1)
	moveq	#31,d6
	and.b	($5333,a3),d6		; (root, 06B31h) shr dl, imm
	move.l	d6,MX_SH1(a1)
	moveq	#31,d6
	and.b	($535f,a3),d6		; (root, 06B5Dh) shr dl, imm
	move.l	d6,MX_SH2(a1)
	move.b	($530b,a3),MX_AD0(a1)	; (root, 06B0Ah) add al, imm
	move.b	($5336,a3),MX_AD1(a1)	; (root, 06B34h) add dl, imm
	move.b	($5362,a3),MX_AD2(a1)	; (root, 06B60h) add dl, imm
	lea	($4230,a3),a0
	move.l	a0,MX_RING(a1)
	lea	($4ca2,a3),a0
	move.l	a0,MX_TAB(a1)
	; the aliasing assumed: the ring below the output's end (5070h), the output before
	; the mixer's variables (41DAh) or past its last patched immediate (5362h), and at
	; least one sample to go
	moveq	#1,d6
	cmpi.l	#$e40,MX_MASK(a1)
	bcc	.stop
	moveq	#2,d6
	cmpa.l	MX_END(a1),a5
	bcc	.stop
	cmpi.l	#$41da,MX_END(a1)
	bls.s	.go
	cmpa.l	#$5363,a5
	bcs	.stop
.go:
	subq.l	#1,d7
	bcs.s	.l0			; (root, 06AB0h): to the poll point
	beq.s	.e52ea			; (root, 06AEAh): its poll check done
	subq.l	#1,d7
	beq.s	.e52ff
	subq.l	#2,d7
	bcs	.e5329
	beq	.e5355
	moveq	#3,d6
.stop:
	movea.l	G_ESH(a6),a1
	jmp	rt_twin_stop

; one sample: (root, 06AEAh) to (root, 06BA3h)
.l0:
	ifd	RT_LIVE
	bsr	mx_skip
	beq	.end			; the samples left skipped
	endc
	tst.b	G_IRQ(a6)
	bne	.x52ea
.e52ea:	move.l	MX_POS0(a1),d3
	clr.w	d3
	swap	d3
	cmp.l	MX_LIM0(a1),d3
	bcc	.x6a50
.e52ff:	movea.l	MX_BAS0(a1),a0
	move.b	(a0,d3.l),d0
	move.l	MX_SH0(a1),d6
	lsr.b	d6,d0
	add.b	MX_AD0(a1),d0
	andi.w	#$ff,d0
	move.l	a4,d6
	add.l	d6,MX_POS0(a1)
	move.l	MX_POS1(a1),d3
	clr.w	d3
	swap	d3
	cmp.l	MX_LIM1(a1),d3
	bcc	.x6bb0
	tst.b	G_IRQ(a6)
	bne	.x5329
.e5329:	movea.l	MX_BAS1(a1),a0
	move.b	(a0,d3.l),d2
	move.l	MX_SH1(a1),d6
	lsr.b	d6,d2
	add.b	MX_AD1(a1),d2
	add.w	d2,d0
	add.l	d1,MX_POS1(a1)
	move.l	MX_POS2(a1),d3
	clr.w	d3
	swap	d3
	cmp.l	MX_LIM2(a1),d3
	bcc	.x6c10
	tst.b	G_IRQ(a6)
	bne	.x5355
.e5355:	movea.l	MX_BAS2(a1),a0
	move.b	(a0,d3.l),d2
	move.l	MX_SH2(a1),d6
	lsr.b	d6,d2
	add.b	MX_AD2(a1),d2
	add.w	d2,d0
	add.l	d5,MX_POS2(a1)
	move.l	MX_CNT(a1),d3
	and.l	MX_MASK(a1),d3
	addq.l	#1,MX_CNT(a1)
	movea.l	MX_RING(a1),a0
	moveq	#0,d6
	move.b	(a0,d3.l),d6
	add.w	d6,d0			; add al, [ring]; adc ah, 0
	addq.l	#1,d0
	lsr.l	#2,d0			; X = the CF shr eax, 2 leaves
	move.b	d0,(a0,d3.l)
	ifd	PLANT_TWIN_MIXER
	lsl.w	#1,d0			; tests/hle386_sabotage.py: rcl's carry lost
	else
	roxl.w	#1,d0			; rcl ax, 1
	endc
	movea.l	MX_TAB(a1),a0
	move.b	(a0,d0.l),d0
	move.b	d0,(a3,a5.l)
	addq.l	#1,a5
	cmpa.l	MX_END(a1),a5
	bne	.l0
.end:	bsr.s	mx_store
	move.b	#4,G_FL+1(a6)		; cmp edi, [5070h] equal: ZF, PF (result 0), no AF
	clr.b	G_PF(a6)
	clr.b	G_AF(a6)
	jmp	R_06BA9
.x52ea:	bsr.s	mx_store
	jmp	R_06AEA
.x5329:	bsr.s	mx_store
	jmp	R_06B29
.x5355:	bsr.s	mx_store
	jmp	R_06B55
.x6a50:	bsr.s	mx_store
	jmp	R_06A50
.x6bb0:	bsr.s	mx_store
	jmp	R_06BB0
.x6c10:	bsr.s	mx_store
	jmp	R_06C10

; the native state back to guest memory; a1 the ES base again
mx_store:
	move.l	MX_POS0(a1),d6
	MX_ST	d6,($41fe,a3)
	move.l	MX_POS1(a1),d6
	MX_ST	d6,($4202,a3)
	move.l	MX_POS2(a1),d6
	MX_ST	d6,($4206,a3)
	move.l	MX_CNT(a1),d6
	MX_ST	d6,($4228,a3)
	movea.l	G_ESH(a6),a1
	rts

	ifd	RT_LIVE
; The samples before the first channel's end, at most those left: the positions, the ring
; count and the output pointer moved past them. Z when the output is full. a1 the frame,
; a4/d1/d5 the steps, a5 the output.
mx_skip:
	movem.l	d0/d2-d4/d7,-(a7)
	move.l	MX_END(a1),d7
	sub.l	a5,d7
	move.l	MX_POS0(a1),d0
	move.l	MX_LIM0(a1),d2
	move.l	a4,d3
	bsr.s	mx_ends
	move.l	MX_POS1(a1),d0
	move.l	MX_LIM1(a1),d2
	move.l	d1,d3
	bsr.s	mx_ends
	move.l	MX_POS2(a1),d0
	move.l	MX_LIM2(a1),d2
	move.l	d5,d3
	bsr.s	mx_ends
	tst.l	d7
	beq.s	.none
	move.l	a4,d0
	mulu.l	d7,d0
	add.l	d0,MX_POS0(a1)
	move.l	d1,d0
	mulu.l	d7,d0
	add.l	d0,MX_POS1(a1)
	move.l	d5,d0
	mulu.l	d7,d0
	add.l	d0,MX_POS2(a1)
	ifnd	PLANT_LIVE_MIXER
	add.l	d7,MX_CNT(a1)		; tests/hle386_sabotage.py: the ring count left behind
	endc
	adda.l	d7,a5
.none:	movem.l	(a7)+,d0/d2-d4/d7
	cmpa.l	MX_END(a1),a5
	rts

; d0 a channel's position, d2 its end, d3 its step: d7 the lesser of d7 and the samples
; it reads before its end check fails ((root, 06AF3h)). None when the position can wrap
; before the end (the samples then go one by one); all when the step is 0 or the end is
; past any position's sample.
mx_ends:
	move.l	d0,d4
	clr.w	d4
	swap	d4
	cmp.l	d2,d4
	bcc.s	.zero
	tst.l	d3
	beq.s	.all
	cmpi.l	#$10000,d2
	bcc.s	.all
	swap	d2
	clr.w	d2
	add.l	d3,d2
	bcs.s	.zero
	subq.l	#1,d2
	sub.l	d0,d2
	divu.l	d3,d2			; the samples left: (end << 16 - position) / step, rounded up
	cmp.l	d7,d2
	bcc.s	.all
	move.l	d2,d7
.all:	rts
.zero:	moveq	#0,d7
	rts
	endc

	section	.bss,bss
hle_mixer_f:	ds.b	MX_SIZE
	section	.text,code
