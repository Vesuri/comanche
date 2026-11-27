# The attract flight's frames and profile (tools/perf_flight.py): the A1200 image with no
# input runs the logo, the title and the attract flights. The window starts at the first
# page flip (the block after its retrace-start wait, (root, 17487h), once a flip,
# docs/feasibility.md) once @MARK@ IRQ0 periods have been taken: the attract scenes
# follow the PIT clock, so that is the same scene in every build. At each of the next
# @FRAMES@ flips the field and the IRQ0 periods taken, one gdb stop per frame, outside
# any capture, and on to the first flip after a gap of more than @GAP@ fields (a scene
# load: the attract loop shows each scene a fixed PIT time, so on the 68030 two or three
# flight frames and then a load of 14-23 s, MEASURED), so the captures start in flight; then @CAPTURES@ consecutive 100-field instruction profiles (FS-UAE's
# capture holds at most 100 fields, MEASURED): the attract loop alternates flights and
# scene loads, and each capture is reported apart. Adapted from Wing Commander 2's
# amiga/perf_flight.gdb at 1367440.
set pagination off
set confirm off
break *rt_stop
commands
  silent
  x/s *(char **)($sp+4)
  quit 1
end
break Comanche::handBack
commands
  silent
  printf "COM_PERF_HANDBACK %s\n", amiga386_log
  quit 1
end
break *R_17487 if rt_irq_taken[0] >= @MARK@
continue
delete $bpnum
printf "WINDOW_MARK field %u ticks %u\n", amiga_frames, rt_irq_taken[0]
break *R_17487
set $n = 0
set $prev = amiga_frames
set $armed = 0
while $n < @FRAMES@ || !$armed
  continue
  printf "FRAME %d field %u ticks %u\n", $n, amiga_frames, rt_irq_taken[0]
  if $n >= @FRAMES@ && amiga_frames - $prev > @GAP@
    set $armed = 1
  end
  set $prev = amiga_frames
  set $n = $n + 1
end
printf "ARMED field %u: the first flip after a gap of more than @GAP@ fields\n", amiga_frames
delete
set $c = 0
while $c < @CAPTURES@
  printf "PROFILE_START %d field %u ticks %u\n", $c, amiga_frames, rt_irq_taken[0]
  eval "monitor profile 100 \"\" \"@OUT@-%d.bin\"", $c
  printf "PROFILE_END %d field %u ticks %u\n", $c, amiga_frames, rt_irq_taken[0]
  set $c = $c + 1
end
printf "COM_PERF_OK\n"
quit 0
