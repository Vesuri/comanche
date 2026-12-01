# A key's response (tools/perf_keys.py): the test image presses its KEYS list
# (platform386.c test_key); one gdb stop at each key event (amiga_key), page flip
# ((root, 17487h)), present (plat_present: its rectangles), file open (plat_open) and
# field (amiga386_field), where no emulated time passes, each printing the field
# (amiga_frames). @WAIT@ fields after each make the keyboard poll every menu calls
# ((root, 1A252h)) is counted over one field: a menu waiting for its next key calls it
# thousands of times a field (MEASURED, the pilot selector: some 2,700). The run ends
# @WAIT@ fields after the last make, once that count is printed. Breakpoints on rt_stop
# and the hand-back refuse the run.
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
set $ks = (unsigned int) &R_1A252
set $ak = (unsigned int) &amiga_key
set $pp = (unsigned int) &plat_present
set $af = (unsigned int) &amiga386_field
break *plat_open
break *R_17487
break *amiga_key
break *plat_present
break *amiga386_field
break *R_1A252
set $ksb = $bpnum
disable $ksb
set $makes = 0
set $probe = 0
set $probe_at = 0
set $cnt = 0
set $done = 0
while !$done
  continue
  if $pc == $ks
    set $cnt = $cnt + 1
    if amiga_frames > $probe
      printf "WAIT field %u visits %u\n", $probe, $cnt
      disable $ksb
      set $probe = 0
      if $makes == @KEYS@
        set $done = 1
      end
    end
  end
  if $pc == $af && $probe && amiga_frames > $probe + 1
    printf "WAIT field %u visits %u\n", $probe, $cnt
    disable $ksb
    set $probe = 0
    if $makes == @KEYS@
      set $done = 1
    end
  end
  if $pc == $flip
    printf "FLIP field %u\n", amiga_frames
  end
  if $pc == $pp
    printf "PRESENT field %u rects %d\n", amiga_frames, *(int *)($sp+12)
  end
  if $pc == $ak
    printf "KEY field %u raw %x up %u\n", amiga_frames, *(unsigned int *)($sp+4), *(unsigned int *)($sp+8)
    if *(unsigned int *)($sp+8) == 0
      set $makes = $makes + 1
      set $probe_at = amiga_frames + @WAIT@
    end
  end
  if $pc != $ks && $pc != $flip && $pc != $pp && $pc != $ak && $pc != $af
    printf "OPEN field %u name %s\n", amiga_frames, *(char **)($sp+4)
  end
  if $probe_at && amiga_frames >= $probe_at && !$probe
    set $probe = amiga_frames
    set $probe_at = 0
    set $cnt = 0
    enable $ksb
  end
end
printf "COM_PERF_OK\n"
quit 0
