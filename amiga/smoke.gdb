# The empty-image smoke (make smoke), adapted from Wing Commander 2's amiga/diag_smoke.gdb:
# the takeover is live once the VERTB handler has counted 100 fields, and the empty
# image (no translated program, amiga_platform.c) must then hand back. COM_SMOKE_OK only
# at a hand-back after those 100 fields; a stop, an early hand-back or a return before
# the takeover fails. gdb aborts the whole file at the first unknown symbol: keep in
# step with the source.
set $live = 0
break *rt_stop
commands
  silent
  printf "COM_SMOKE_STOP\n"
  x/s *(char **)($sp+4)
  quit 1
end
break Comanche::verticalBlank if amiga_frames >= 100 && $live == 0
commands
  silent
  set $live = 1
  printf "COM_SMOKE_LIVE amiga_frames=%u\n", amiga_frames
  continue
end
break Comanche::handBack
commands
  silent
  if $live
    printf "COM_SMOKE_OK amiga_frames=%u\n", amiga_frames
    quit 0
  end
  printf "COM_SMOKE_EARLY_EXIT amiga_frames=%u\n", amiga_frames
  quit 1
end
break amiga_start_return
commands
  silent
  printf "COM_SMOKE_RETURNED %d\n", *(int *)($sp+4)
  quit 1
end
continue
