# Cockpit window for tools/perf_meter.py. Stop at the first view-switch open.
# Enable the guest-flip and display-handoff taps when DEMO1.SCR opens.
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
break *R_17487
set $flip_bp = $bpnum
commands
  silent
  printf "FLIP %u %u %u\n", amiga_frames, amiga_display_count, pcm386_copies
  continue
end
break *amiga_display_shown
set $shown_bp = $bpnum
commands
  silent
  printf "SHOWN %u\n", amiga_frames
  continue
end
disable $flip_bp $shown_bp
set $cockpit = 0
break *plat_open
commands
  silent
  set $path = *(char **)($sp+4)
  if !$cockpit && @DEMO_COND@ && *(unsigned short *)($path+8) == 0x5200
    printf "DEMO %u %u\n", amiga_frames, pcm386_copies
    set $cockpit = 1
    enable $flip_bp $shown_bp
  end
  if $cockpit && @SWITCH_COND@ && *(unsigned int *)($path+8) == 0x2e504358 && $path[12] == 0
    printf "SWITCH %u\n", amiga_frames
    printf "COM_PERF_OK\n"
    quit 0
  end
  continue
end
continue
