/* Copied from X-Wing src/runtime/platform.h at 7d52e3c and adapted (docs/upstream.md). */
/* Platform services the runtime needs: the game's files and their directory, the timer, the
 * mouse, the VGA status, the display of the mode 13h frame (changed rectangles, DAC), a log
 * line and exit. Copied from Secret Weapons of the Luftwaffe's (manifest/references.tsv) and
 * adapted. Implemented by src/platform/host (Unicorn harness) and src/platform/amiga
 * (dos.library). */
#ifndef COM_PLATFORM_H
#define COM_PLATFORM_H

#include <stdint.h>

/* Native runtime storage; allocation failure returns null. */
void *plat_alloc(uint32_t bytes);
void plat_free(void *memory);

/* path: game-relative, upper case, '/' separated ("RESOURCE/XWING.LFD"). mode 0 read,
 * 1 write, 2 read/write (existing file). < 0 if missing. */
int32_t plat_open(const char *path, int32_t mode);
/* New empty file (an existing one is truncated), open read/write; < 0 on error. */
int32_t plat_create(const char *path);
int32_t plat_read(int32_t handle, void *buffer, uint32_t length);
/* Bytes written, < 0 on error; length 0 truncates the file at the position. */
int32_t plat_write(int32_t handle, const void *buffer, uint32_t length);
/* < 0 if missing. */
int32_t plat_delete(const char *path);
/* whence 0 start, 1 current, 2 end; returns the new position, < 0 on error */
int32_t plat_seek(int32_t handle, int32_t offset, int32_t whence);
void plat_close(int32_t handle);
/* DOS caches the local calendar at startup: year:16, month:8, day:8. */
uint32_t plat_calendar_date(void);
/* Retain this explicit DOS timestamp when the open file is closed. */
void plat_file_stamp(int32_t handle, uint32_t dos_time, uint32_t dos_date);
/* The names of the files and directories in directory `dir` (game-relative as
 * above, "" the game directory), up to 12 chars each, case as stored, a
 * directory's followed by '/', NUL-terminated and packed, in one directory
 * pass: the bytes they need (0 for none or a missing directory); only names
 * that fit completely are written to buffer[size]. */
int32_t plat_dir_names(const char *dir, char *buffer, uint32_t size);
/* Metadata of file or directory `path` (local calendar, DOS packed time/date;
 * the size the filesystem gives): 0 a file, 1 a directory, < 0 missing. */
struct plat_file_info { uint32_t size; uint16_t dos_time, dos_date; };
int32_t plat_file_info(const char *path, struct plat_file_info *info);
/* PIT channel 0 now fires every `divisor` input clocks (1..65536, 1193182 Hz):
 * per period the platform raises IRQ0 (rt386.h). */
void plat_timer_rate(uint32_t divisor);
/* Publish rectangles of the 320x240 chunky frame (pixels, ends exclusive, x0
 * and x1 multiples of 32); the rest of the frame is unchanged. The platform
 * may queue the completed image for its next safe display handoff. */
struct plat_rect { uint16_t x0, y0, x1, y1; };
void plat_present(const uint8_t *frame, const struct plat_rect *rects, int32_t n);
/* The DAC changed (256 x 6-bit R, G, B): the next plat_present shows it with its
 * pixels, in the same frame (n 0: the palette alone). */
void plat_palette(const uint8_t *dac);
/* VGA input status 1 (port 3DAh) now: bit 3 vertical retrace, bit 0 display
 * disabled (the host replays the reference's reads, trace/retrace.csv). */
uint8_t plat_vga_status(void);
/* The platform's own work from the main program at a vertical blank. */
void plat_service(void);
void plat_log(const char *line);
/* The game's console output (DOS writes to CON), as written. */
void plat_console(const void *buffer, uint32_t length);
/* The run ends: a runtime stop (2), or the game's own exit to DOS (INT 21h 4Ch:
 * RT_GUEST_EXIT | its code). The platform hands the machine back. */
#define RT_GUEST_EXIT 0x100
void plat_exit(int32_t code) __attribute__((noreturn));

#endif
