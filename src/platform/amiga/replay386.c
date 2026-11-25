/* The 68030 replay image's platform for Comanche's runtime (P5, gate 5;
 * tests/amiga_replay386.py). Written for this project after X-Wing's
 * src/platform/amiga/amiga_platform.c (pinned in manifest/references.tsv): a Shell
 * program that keeps the OS running and needs no display.
 *
 * It loads, from dh0:replay/, the reference's state at the unpacked entry (guest RAM,
 * the guest registers and the state block, written by the harness from m01-boot's entry
 * snapshot) and the replay blob (src/runtime386/replay386.c), then runs the generated
 * program from there. The game's files are read from the current directory, the
 * guest's C:\COMANCHE. A gdb fixture stops at the milestone's snapshot and dumps what
 * the harness compares; a runtime stop ends in plat_exit, where the fixture fails. */
#include <proto/exec.h>
#include <proto/dos.h>
#include <exec/memory.h>
#include <dos/dos.h>
#include <stddef.h>
#include "rt386.h"
#include "platform.h"

struct DosLibrary *DOSBase = 0;

#define MAX_FILES 16
static BPTR files[MAX_FILES];

/* The image's guest block: the state block, guest RAM, and slack after it. The
 * fixture reads replay386_guest for the dumps. */
uint8_t *replay386_guest = 0;
#define GUEST_SLACK 0x10000u
/* state.bin: the STATE_BYTES below guest linear 0 (the state block, rounded up so that
 * guest RAM is 16-byte aligned). Its six host bases (G_ESH ... G_GSH) are written as
 * guest linear addresses by the harness; the image adds its guest base. */
#define STATE_BYTES ((STATE_SIZE + 15u) & ~15u)

/* Seam for the fixture: the image's result (0: the run came back, never expected). */
void __attribute__((noinline)) replay386_done(int code)
{
    __asm__ volatile("" : : "r"(code) : "memory");
}

static int32_t load(const char *path, void *at, uint32_t bytes)
{
    BPTR f = Open((STRPTR)path, MODE_OLDFILE);
    if (!f) {
        return -1;
    }
    int32_t n = Read(f, at, (LONG)bytes);
    Close(f);
    return n;
}

static int32_t file_size(const char *path)
{
    BPTR f = Open((STRPTR)path, MODE_OLDFILE);
    if (!f) {
        return -1;
    }
    Seek(f, 0, OFFSET_END);
    int32_t n = Seek(f, 0, OFFSET_BEGINNING);
    Close(f);
    return n;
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
    int32_t blob_bytes = file_size("dh0:replay/replay.bin");
    uint8_t *blob = blob_bytes > 0 ? AllocMem((uint32_t)blob_bytes, MEMF_ANY) : 0;
    if (!block || !blob) {
        plat_log("replay386: not enough memory for the guest or the replay blob");
        plat_exit(3);
    }
    uint8_t *guest = block + STATE_BYTES;
    replay386_guest = guest;
    if (load("dh0:replay/ram.bin", guest, GUEST_BYTES) != (int32_t)GUEST_BYTES ||
        load("dh0:replay/state.bin", block, STATE_BYTES) != (int32_t)STATE_BYTES ||
        load("dh0:replay/regs.bin", &rt_r, sizeof rt_r) != (int32_t)sizeof rt_r ||
        load("dh0:replay/replay.bin", blob, (uint32_t)blob_bytes) != blob_bytes) {
        plat_log("replay386: a replay file is missing or short");
        plat_exit(3);
    }
    for (int s = 0; s < 6; ++s) {
        uint8_t *p = guest + G_ESH - 4 * s;
        uint32_t lin = (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
        uint32_t host = lin + (uint32_t)guest;
        p[0] = (uint8_t)(host >> 24);
        p[1] = (uint8_t)(host >> 16);
        p[2] = (uint8_t)(host >> 8);
        p[3] = (uint8_t)host;
    }
    replay_init(blob);
    rt386_start(guest);
    replay386_done(0);
    return 0;
}

/* -- the runtime's platform (src/runtime/platform.h) --------------------------------- */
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
char replay386_log[160];

void plat_log(const char *line)
{
    LONG n = 0;
    while (line[n]) {
        if (n < (LONG)sizeof replay386_log - 1) {
            replay386_log[n] = line[n];
        }
        ++n;
    }
    replay386_log[n < (LONG)sizeof replay386_log ? n : (LONG)sizeof replay386_log - 1] = 0;
    BPTR out = Output();
    if (out) {
        Write(out, (APTR)line, n);
        Write(out, (APTR)"\n", 1);
    }
}

void __attribute__((noinline, noreturn)) plat_exit(int32_t code)
{
    replay386_done(code);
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
