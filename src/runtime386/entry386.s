; Comanche's runtime entries (P5): the rt_* names the generated root program calls
; (translator/prog386.py docstring). Written for this project after X-Wing's
; src/runtime/rt_entry.s (pinned in manifest/references.tsv).
;
; Generated code holds the guest registers in d0-d5 (EAX ECX EDX EBX ESP EBP), a4 (ESI),
; a5 (EDI), the ES, SS and DS host bases in a1-a3 and a6 = guest linear 0; d6, d7 and a0
; are scratch. RT_SAVE stores the guest registers in rt_r for C, RT_LOAD takes them back
; and reloads a1-a3 from the state block (C may change segments). C follows the 68020 C
; ABI: arguments on the stack, the result in d0, d0-d1/a0-a1 clobbered.

	include	"state386.inc"

	xdef	rt_enter
	xdef	rt_int
	xdef	rt_poll
	xdef	rt_poll_back
	xdef	rt_twin_stop
	xdef	rt_dispatch_near
	xdef	rt_dispatch_call
	xdef	rt_dispatch_far
	xdef	rt_dispatch_farcall
	xdef	rt_return_stub
	xdef	rt_in8
	xdef	rt_in16
	xdef	rt_in32
	xdef	rt_out8
	xdef	rt_out16
	xdef	rt_out32
	xdef	rt_trap
	xdef	rt_unmapped
	xdef	rt_ret_mismatch
	xdef	rt_ret_stop
	xdef	rt_fault
	xdef	rt_halt
	xdef	rt_return_eip
	xdef	rt_vga_ld8
	xdef	rt_vga_ld16
	xdef	rt_vga_ld32
	xdef	rt_vga_st8
	xdef	rt_vga_st16
	xdef	rt_vga_st32
	xdef	rt_vga_string

	xref	rt_r
	xref	rt_int_c
	xref	rt_int_done_c
	xref	rt_poll_c
	xref	rt_dispatch_c
	xref	rt_in_c
	xref	rt_out_c
	xref	rt_stop_c
	xref	rt_vga_ld_c
	xref	rt_vga_st_c
	xref	rt_vga_string_c
	xref	rt_unwind_check_c
	xref	vga_planes
	xref	vga_win_base
	xref	vga_win_size
	xref	vga_st_plain
	xref	vga_ld_plain
	xref	vga_latch
	xref	vga_shown_start
	xref	vga_shown_bytes
	xref	vga_shown_changes
	xref	__code
	xref	__code_end

RT_SAVE	macro
	movem.l	d0-d5/a4-a5,rt_r
	endm
RT_LOAD	macro
	movem.l	rt_r,d0-d5/a4-a5
	movea.l	G_ESH(a6),a1
	movea.l	G_SSH(a6),a2
	movea.l	G_DSH(a6),a3
	endm

	section	.text,code

; rt_enter(code, guest): run guest code from its label with the guest registers in rt_r;
; the guest never returns here (a stop ends the run). Under it lies rt_lost_return: a
; guest return no translated call matches (its rts finds no jsr) stops there.
rt_enter:
	movea.l	4(a7),a0
	movea.l	8(a7),a6
	RT_LOAD
	pea	rt_lost_return
	jmp	(a0)

; int n: jsr'd with d7 = the next EIP, d6 = the vector. rt_int_c serves it (d0 = 0) or
; delivers it to a guest handler (d0 = its code: the frame is pushed and CS loaded); the
; handler's iret returns here with d7 = the popped EIP, then rt_int_done_c logs the
; return. d7 is the next EIP on the way out, as the site's return check expects.
rt_int:
	RT_SAVE
	move.l	d7,-(a7)
	move.l	d6,-(a7)
	jsr	rt_int_c
	addq.l	#4,a7
	movea.l	d0,a0
	RT_LOAD
	cmpa.w	#0,a0
	beq.s	.served
	jsr	(a0)
	RT_SAVE
	move.l	d7,-(a7)
	jsr	rt_int_done_c
	addq.l	#4,a7
	RT_LOAD
	move.l	(a7)+,d7
	rts
.served:
	move.l	(a7)+,d7
	rts

; A poll point with G_IRQ set: jsr'd with d7 = the point's EIP, before its instruction.
; rt_poll_c delivers the interrupt due here (d0 = the handler's code) or returns 0; after
; a handler's iret (d7 = the popped EIP, which must be the point's) it asks again.
rt_poll:
	move.l	d7,-(a7)
.again:
	RT_SAVE
	move.l	(a7),-(a7)
	jsr	rt_poll_c
	addq.l	#4,a7
	movea.l	d0,a0
	RT_LOAD
	cmpa.w	#0,a0
	beq.s	.none
	jsr	(a0)
rt_poll_back	equ	*		; a delivered handler's return (tests/irq_footprint386.py)
	cmp.l	(a7),d7
	bne	rt_ret_stop
	bra.s	.again
.none:
	addq.l	#4,a7
	rts

; Indirect transfers: d7 = the target EIP (CS already loaded for the far ones). The near
; and far jumps were jmp'd, the calls jsr'd, so jumping to the target's code is right for
; all four: the callee's rts returns to the call site. rt_dispatch_c gives the code; a
; target in the BIOS area is served there and leaves through rt_return_stub, which
; returns as the service's iret or retf did (d7 = the popped EIP).
rt_dispatch_near:
rt_dispatch_call:
rt_dispatch_far:
rt_dispatch_farcall:
	RT_SAVE
	move.l	d7,-(a7)
	jsr	rt_dispatch_c
	addq.l	#4,a7
	movea.l	d0,a0
	RT_LOAD
	jmp	(a0)

rt_return_stub:
	move.l	rt_return_eip,d7
	rts

; Ports: d6 = the port, d7 = the value (out) or the result (in). Only C's scratch
; registers and a1 (ES, reloaded) need keeping: the rest are callee-saved in the ABI.
PORT_IN	macro
	movem.l	d0-d1/a1,-(a7)
	move.l	d6,-(a7)
	pea	\1
	jsr	rt_in_c
	addq.l	#8,a7
	move.l	d0,d7
	movem.l	(a7)+,d0-d1/a1
	rts
	endm
PORT_OUT	macro
	movem.l	d0-d1/a1,-(a7)
	move.l	d7,-(a7)
	move.l	d6,-(a7)
	pea	\1
	jsr	rt_out_c
	lea	12(a7),a7
	movem.l	(a7)+,d0-d1/a1
	rts
	endm
rt_in8:	PORT_IN	8
rt_in16:	PORT_IN	16
rt_in32:	PORT_IN	32
rt_out8:	PORT_OUT	8
rt_out16:	PORT_OUT	16
rt_out32:	PORT_OUT	32

; VGA memory sites: a0 = the host address of the access. rt_vga_ld<w> returns the value in
; d7, rt_vga_st<w> takes it from the stack (above the return address); every other
; register is kept. rt_vga_string runs a whole string op (d6 its descriptor, the guest
; registers in rt_r; translator/lower386.py vga_string).
VGA_LD	macro
	movem.l	d0-d1/a0-a1,-(a7)
	move.l	a0,d0
	sub.l	a6,d0
	move.l	d0,-(a7)
	pea	\1
	jsr	rt_vga_ld_c
	addq.l	#8,a7
	move.l	d0,d7
	movem.l	(a7)+,d0-d1/a0-a1
	rts
	endm
VGA_ST	macro
	movem.l	d0-d1/a0-a1,-(a7)
	move.l	20(a7),-(a7)
	move.l	a0,d0
	sub.l	a6,d0
	move.l	d0,-(a7)
	pea	\1
	jsr	rt_vga_st_c
	lea	12(a7),a7
	movem.l	(a7)+,d0-d1/a0-a1
	rts
	endm
; rt_vga_ld8's own direct path (16l): a byte inside the window while the read form is
; read mode 0 unchained (vga386.c vga_ld_plain: the read map's plane + 1, 0 for any other
; form) loads the four latches and returns the read map's byte in d7, as vga_rd does; any
; other load takes the C path. Every other register is kept. The menus' highlight
; (root, 27B1Eh) reads each byte of its box in each plane.
rt_vga_ld8:
	movem.l	d6/a0-a1,-(a7)
	moveq	#0,d6
	move.b	vga_ld_plain,d6
	beq.s	.c
	move.l	a0,d7
	sub.l	a6,d7
	sub.l	vga_win_base,d7
	cmp.l	vga_win_size,d7
	bhs.s	.c
	andi.l	#$ffff,d7
	lea	vga_planes,a0
	adda.l	d7,a0
	lea	vga_latch,a1
	move.b	(a0),(a1)+
	move.b	($10000,a0),(a1)+
	move.b	($20000,a0),(a1)+
	move.b	($30000,a0),(a1)+
	ifd	PLANT_VGA_LD8
	moveq	#1,d6			; tests/host386_sabotage.py: plane 0's byte, whatever the read map
	endc
	moveq	#0,d7
	move.b	-5(a1,d6.w),d7		; a1 = vga_latch + 4, d6 = the plane + 1
	movem.l	(a7)+,d6/a0-a1
	rts
.c:	movem.l	(a7)+,d6/a0-a1
	VGA_LD	8
rt_vga_ld16:	VGA_LD	16
rt_vga_ld32:	VGA_LD	32
; rt_vga_st8's own direct path (step 16c): a byte inside the window while the write form
; is mode 0's plain one (vga386.c vga_st_plain: the map mask, 0 for any other form) goes
; to each enabled plane here, marked as a shown change as vga386.c mark() does; any
; other store takes the C path. d6, d7 and a0 are kept as the C path keeps them.
rt_vga_st8:
	movem.l	d6-d7/a0,-(a7)		; the value's low byte now at 19(a7)
	move.b	vga_st_plain,d7
	beq.s	.c
	move.l	a0,d6
	sub.l	a6,d6
	sub.l	vga_win_base,d6
	cmp.l	vga_win_size,d6
	bhs.s	.c
	andi.l	#$ffff,d6
	move.l	d6,d7
	sub.l	vga_shown_start,d7
	andi.l	#$ffff,d7
	cmp.l	vga_shown_bytes,d7
	bhs.s	.shown
	addq.l	#1,vga_shown_changes
.shown:
	lea	vga_planes,a0
	adda.l	d6,a0
	move.b	19(a7),d6
	move.b	vga_st_plain,d7
	ifd	PLANT_VGA_ST8
	andi.b	#7,d7			; tests/host386_sabotage.py: plane 3 dropped
	endc
	lsr.b	#1,d7
	bcc.s	.p1
	move.b	d6,(a0)
.p1:	lsr.b	#1,d7
	bcc.s	.p2
	move.b	d6,($10000,a0)
.p2:	lsr.b	#1,d7
	bcc.s	.p3
	move.b	d6,($20000,a0)
.p3:	lsr.b	#1,d7
	bcc.s	.done
	move.b	d6,($30000,a0)
.done:	movem.l	(a7)+,d6-d7/a0
	rts
.c:	movem.l	(a7)+,d6-d7/a0
	VGA_ST	8
; rt_vga_st16's direct path (16p), as rt_vga_st8's: both bytes inside the window and in
; one plane run (not at plane offset FFFFh), the low byte at the lower address; marked
; when either byte is in the shown page. The console's blit (root, 18440h) is a stosw
; per word.
rt_vga_st16:
	movem.l	d6-d7/a0,-(a7)		; the value's low word now at 18(a7), byte 0 at 19
	move.b	vga_st_plain,d7
	beq	.c
	move.l	a0,d6
	sub.l	a6,d6
	sub.l	vga_win_base,d6
	addq.l	#1,d6			; the second byte inside the window too
	cmp.l	vga_win_size,d6
	bhs	.c
	subq.l	#1,d6
	andi.l	#$ffff,d6
	cmpi.w	#$ffff,d6
	beq	.c
	move.l	d6,d7
	sub.l	vga_shown_start,d7
	andi.l	#$ffff,d7
	cmp.l	vga_shown_bytes,d7
	blo.s	.mark
	addq.l	#1,d7
	andi.l	#$ffff,d7
	cmp.l	vga_shown_bytes,d7
	bhs.s	.shown
.mark:	addq.l	#1,vga_shown_changes
.shown:
	lea	vga_planes,a0
	adda.l	d6,a0
	move.w	18(a7),d6
	ror.w	#8,d6			; byte 0 high: it lands at the lower address
	move.b	vga_st_plain,d7
	ifd	PLANT_VGA_ST16
	andi.b	#7,d7			; tests/host386_sabotage.py: plane 3 dropped
	endc
	lsr.b	#1,d7
	bcc.s	.p1
	move.w	d6,(a0)
.p1:	lsr.b	#1,d7
	bcc.s	.p2
	move.w	d6,($10000,a0)
.p2:	lsr.b	#1,d7
	bcc.s	.p3
	move.w	d6,($20000,a0)
.p3:	lsr.b	#1,d7
	bcc.s	.done
	move.w	d6,($30000,a0)
.done:	movem.l	(a7)+,d6-d7/a0
	rts
.c:	movem.l	(a7)+,d6-d7/a0
	VGA_ST	16
rt_vga_st32:	VGA_ST	32

rt_vga_string:
	RT_SAVE
	move.l	d6,-(a7)
	jsr	rt_vga_string_c
	addq.l	#4,a7
	RT_LOAD
	rts

; A return check failed (bne'd from the site, the frame already popped): d7 = the EIP
; the guest's ret popped. A guest that drops its own return address (`pop r; ret`, an
; early exit to its caller's caller) returns to an enclosing translated call: then every
; host frame up to that call's is a translated call site (its `cmp.l #ret,d7`, after at
; most one bra: a chain's jsr), and the frames it skipped are dropped. Any other frame,
; or no match, stops. A narrowed ret (d6's upper word 4E52h, its kept status flags below)
; may land only where those flags are all the site needs (machine386.c rt_unwind_check_c).
rt_ret_mismatch:
	ifd	PLANT_UNWIND
	bra	rt_ret_stop			; tests/host386_sabotage.py
	endc
	move.l	d6,rt_ret_kept			; a narrowed ret's kept flags, tagged (16f), or 0
	movea.l	a7,a0
.frame:
	move.l	(a0)+,d6
	cmp.l	#__code,d6
	blo	rt_ret_stop
	cmp.l	#__code_end,d6
	bhs	rt_ret_stop
	movea.l	d6,a1
	cmpi.b	#$60,(a1)
	bne.s	.check
	move.w	(a1)+,d6
	tst.b	d6
	beq.s	.w16
	cmpi.b	#$ff,d6
	beq.s	.w32
	ext.w	d6
	ext.l	d6
	adda.l	d6,a1
	bra.s	.check
.w16:	adda.w	(a1),a1
	bra.s	.check
.w32:	adda.l	(a1),a1
.check:
	cmpi.w	#$bebc,(a1)
	bne	rt_ret_stop
	cmp.l	2(a1),d7
	bne.s	.frame
	movea.l	a0,a7
	move.l	rt_ret_kept,d6			; from a narrowed ret (translator/prog386.py
	swap	d6				; narrow_rets): the site's live flags must
	cmpi.w	#$4e52,d6			; be among those it kept
	bne.s	.go
	ifnd	PLANT_UNWIND_FLAGS		; tests/host386_sabotage.py: not checked
	movem.l	d7/a1,-(a7)
	RT_SAVE
	swap	d6
	move.l	d6,-(a7)
	move.l	d7,-(a7)
	jsr	rt_unwind_check_c
	addq.l	#8,a7
	RT_LOAD
	movem.l	(a7)+,d7/a1
	endc
.go:	movea.l	a1,a0
	movea.l	G_ESH(a6),a1
	jmp	(a0)

; Loud stops (rt_stop_c never returns): the reason, then d7 (and d6).
RTSTOP	macro
	RT_SAVE
	move.l	d6,-(a7)
	move.l	d7,-(a7)
	pea	\1
	jsr	rt_stop_c
	endm
rt_trap:	RTSTOP	1
rt_unmapped:	RTSTOP	3
rt_ret_stop:	RTSTOP	4
rt_fault:	RTSTOP	5
rt_halt:	RTSTOP	6
rt_lost_return:	RTSTOP	7
rt_twin_stop:	RTSTOP	8			; a native twin's assumption failed (d7 its entry, d6 which)

	section	.bss,bss
rt_return_eip:	ds.l	1
rt_ret_kept:	ds.l	1
