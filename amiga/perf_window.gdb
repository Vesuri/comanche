# A long profile window (tools/perf_flight.py --after-open): the A1200 image with no input
# runs the logo, the title and the attract loop. The window starts at the first page flip
# ((root, 17487h), once a flip) after the game opens a file whose name starts with @NAME@
# (compared a long at a time): a guest event, the same scene in every build.
# Then @CAPTURES@ consecutive 100-field instruction profiles (FS-UAE's most), no gdb stop
# inside one. Between two captures, while gdb holds the machine (no emulated time passes),
# the capture just written is reduced to its summary and deleted: a 100-field capture of
# the flight is about 2 GB (MEASURED), its summary a few MB (tools/profile_report.py
# --save). Breakpoints are deleted before the window, so a runtime stop inside it shows as
# rt_stop's executions in the summaries (perf_flight.py refuses the window then).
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
break *plat_open if @COND@
continue
printf "OPENED @NAME@ field %u ticks %u\n", amiga_frames, rt_irq_taken[0]
delete $bpnum
break *R_17487
continue
printf "WINDOW_MARK field %u ticks %u\n", amiga_frames, rt_irq_taken[0]
delete
set $c = 0
while $c < @CAPTURES@
  printf "PROFILE_START %d field %u ticks %u\n", $c, amiga_frames, rt_irq_taken[0]
  eval "monitor profile 100 \"\" \"@OUT@-%d.bin\"", $c
  printf "PROFILE_END %d field %u ticks %u\n", $c, amiga_frames, rt_irq_taken[0]
  eval "shell @REDUCE@", $c, $c, $c
  set $c = $c + 1
end
printf "COM_PERF_OK\n"
quit 0
