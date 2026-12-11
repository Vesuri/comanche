/* The 68030 live image's platform for Comanche's runtime (step 12; tests/amiga_live386.py):
 * a Shell program that keeps the OS running and needs no display, as replay386.c, but
 * nothing is replayed. The runtime's DOS loader (src/runtime386/load386.c) builds the
 * state at the unpacked entry from COMANCHE.EXE, read with the game's other files from
 * the current directory, the guest's C:\COMANCHE.
 *
 * The clock is CIA-B's timers (clock386.c).
 *
 * A gdb fixture stops at the milestone's snapshot and dumps what the harness reports; a
 * runtime stop ends in plat_exit, where the fixture fails. */
#include <proto/exec.h>
#include <proto/dos.h>
#include <exec/memory.h>
#include <dos/dos.h>
#include <stddef.h>
#include "rt386.h"
#include "platform.h"
#include "clock386.h"

struct DosLibrary *DOSBase = 0;

#define MAX_FILES 16
static BPTR files[MAX_FILES];

/* The image's guest block: the state block, guest RAM, and slack after it. The fixture
 * reads live386_guest for the dumps. */
uint8_t *live386_guest = 0;
#define GUEST_SLACK 0x10000u
#define STATE_BYTES ((STATE_SIZE + 15u) & ~15u)

/* Seam for the fixture: the image's result (0: the run came back, never expected). */
void __attribute__((noinline)) live386_done(int code)
{
    __asm__ volatile("" : : "r"(code) : "memory");
}

int main(int argc, char **argv)
{
    (void)argc;
    (void)argv;
    DOSBase = (struct DosLibrary *)OpenLibrary((STRPTR)"dos.library", 37);
    if (!DOSBase) {
        return 20;
    }
    uint32_t total = STATE_BYTES + GUEST_BYTES + GUEST_SLACK;
    uint8_t *block = AllocMem(total, MEMF_ANY | MEMF_CLEAR);
    if (!block) {
        plat_log("live386: not enough memory for the guest");
        plat_exit(3);
    }
    if (!clock386_open()) {
        plat_log("live386: CIA-B's timers are in use");
        plat_exit(3);
    }
    uint8_t *guest = block + STATE_BYTES;
    live386_guest = guest;
    rt386_load(guest);
    rt386_start(guest);
    live386_done(0);
    clock386_close();
    return 0;
}

/* -- the runtime's platform (src/runtime386/platform.h), as replay386.c ------------------- */
int32_t plat_open(const char *path, int32_t mode)
{
    if (mode != 0) {
        return -1;
    }
    for (int32_t h = 1; h < MAX_FILES; ++h) {
        if (!files[h]) {
            files[h] = Open((STRPTR)path, MODE_OLDFILE);
            return files[h] ? h : -1;
        }
    }
    return -1;
}

/* No fixture milestone writes a file (the replay ends at m04, the live run at m08; the
 * abort's roster write is m18's, platform386.c): a write here stops. */
int32_t plat_create(const char *path)
{
    (void)path;
    rt_stop("a file created in a fixture image", 0, 0);
}

int32_t plat_write(int32_t handle, const void *buffer, uint32_t length)
{
    (void)buffer;
    rt_stop("a file written in a fixture image", (uint32_t)handle, length);
}

int32_t plat_read(int32_t handle, void *buffer, uint32_t length)
{
    if (handle <= 0 || handle >= MAX_FILES || !files[handle]) {
        return -1;
    }
    return Read(files[handle], buffer, (LONG)length);
}

int32_t plat_seek(int32_t handle, int32_t offset, int32_t whence)
{
    static const LONG mode[3] = {OFFSET_BEGINNING, OFFSET_CURRENT, OFFSET_END};
    if (handle <= 0 || handle >= MAX_FILES || !files[handle] || whence < 0 || whence > 2) {
        return -1;
    }
    if (Seek(files[handle], offset, mode[whence]) < 0) {
        return -1;
    }
    return Seek(files[handle], 0, OFFSET_CURRENT);
}

void plat_close(int32_t handle)
{
    if (handle > 0 && handle < MAX_FILES && files[handle]) {
        Close(files[handle]);
        files[handle] = 0;
    }
}

void plat_console(const void *buffer, uint32_t length)
{
    BPTR out = Output();
    if (out && length) {
        Write(out, (APTR)buffer, (LONG)length);
    }
}

/* The last line logged (a runtime stop's reason), for the fixture. */
char live386_log[160];

void plat_log(const char *line)
{
    LONG n = 0;
    while (line[n]) {
        if (n < (LONG)sizeof live386_log - 1) {
            live386_log[n] = line[n];
        }
        ++n;
    }
    live386_log[n < (LONG)sizeof live386_log ? n : (LONG)sizeof live386_log - 1] = 0;
    BPTR out = Output();
    if (out) {
        Write(out, (APTR)line, n);
        Write(out, (APTR)"\n", 1);
    }
}

/* The DSP's blocks: counted, nothing plays (the A1200 image plays them, Audio.cpp). */
uint32_t live386_sb_blocks;

void plat_sb_block(uint32_t linear, uint32_t bytes, uint32_t rate)
{
    (void)linear;
    (void)bytes;
    (void)rate;
    ++live386_sb_blocks;
}

void plat_sb_halt(uint8_t halted)
{
    (void)halted;
}

void __attribute__((noinline, noreturn)) plat_exit(int32_t code)
{
    clock386_close();
    live386_done(code);
    for (;;) {
        Wait(0);
    }
}

void *memcpy(void *d, const void *s, size_t n)
{
    uint8_t *p = d;
    const uint8_t *q = s;
    while (n--) {
        *p++ = *q++;
    }
    return d;
}

void *memset(void *d, int c, size_t n)
{
    uint8_t *p = d;
    while (n--) {
        *p++ = (uint8_t)c;
    }
    return d;
}

/* The CIA tick's sound hook (clock386.c pit_tick): this image has no sound. */
void amiga_audio_tick(uint32_t posted)
{
    (void)posted;
}
