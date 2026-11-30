# The step 16 meter (tools/perf_meter.py): the A1200 image with no input runs the logo, the
# title's flight and the attract demo. No profile: one gdb stop at each page flip
# ((root, 17487h)) and at each file open (plat_open), where no emulated time passes, each
# printing the field (amiga_frames), the shown frames (amiga386_frames, one a present)
# and the IRQ0 periods taken. The title starts at the open of @TITLE@, the demo at the open
# of @DEMO@ after it; the run ends at the first flip @FLIGHT@ fields or more after the
# demo flight's first flip. Breakpoints on rt_stop and the hand-back refuse the run.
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
set $flip = (unsigned int) &R_17487
break *plat_open
break *R_17487
set $phase = 0
set $first = 0
set $done = 0
while !$done
  continue
  if $pc == $flip
    printf "FLIP field %u shown %u ticks %u\n", amiga_frames, amiga386_frames, rt_irq_taken[0]
    if $phase == 2
      if $first == 0
        set $first = amiga_frames
      end
      if amiga_frames >= $first + @FLIGHT@
        set $done = 1
      end
    end
  else
    printf "OPEN field %u shown %u ticks %u name %s\n", amiga_frames, amiga386_frames, rt_irq_taken[0], *(char **)($sp+4)
    if $phase == 0 && @TITLE_COND@
      set $phase = 1
    end
    if $phase == 1 && @DEMO_COND@
      set $phase = 2
    end
  end
end
printf "COM_PERF_OK\n"
quit 0
