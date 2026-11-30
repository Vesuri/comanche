# The release image started by Workbench from the installed Comanche.info (amiga/debug.sh
# COM_WORKBENCH; make test-release-workbench), after X-Wing's amiga/workbench.gdb.in
# (eecf1ba): it must run the game for 600 fields with the Workbench message held and
# frames shown, so it found its game files in data/ (the tool's drawer). A runtime stop,
# an exit or a return before then fails.
set pagination off
set confirm off
break plat_exit
commands
  silent
  printf "COM_WORKBENCH_EXIT\n"
  quit 1
end
break rt_stop
commands
  silent
  x/s *(char **)($sp+4)
  quit 1
end
break amiga_start_return
commands
  silent
  printf "COM_PROGRAM_RETURNED\n"
  quit 1
end
break amiga386_field if amiga_frames >= 600
continue
printf "COM_WORKBENCH_FIELDS message=%d frames=%u shown=%u\n", amiga_wb_startup != 0, amiga_frames, amiga386_frames
if amiga_wb_startup == 0 || amiga386_frames == 0
  quit 1
end
printf "COM_WORKBENCH_OK\n"
detach
quit 0
