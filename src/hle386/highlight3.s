; The highlight's plane pass at (root, 27C7Ch): the twin highlight0.s describes, its body
; hle_highlight_pass there. Written for this project.
hle_highlight3:
	jsr	hle_highlight_pass
	lea	hle_highlight3_exits,a0
	movea.l	(a0,d7.l*4),a0
	jmp	(a0)
