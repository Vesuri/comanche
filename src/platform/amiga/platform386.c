/* File services adapted from X-Wing's src/platform/amiga/amiga_platform.c at 7d52e3c (docs/upstream.md). */
/* The A1200 image's platform for Comanche's 386 runtime (step 12; make smoke): the
 * translated root program (build/gen/root386.s) and src/runtime386 built live (RT_LIVE)
 * inside Comanche.cpp's takeover. The runtime's DOS loader builds the state at the
 * unpacked entry from COMANCHE.EXE; the game's files are read from the current
 * directory, the guest's C:\COMANCHE (from Workbench, the icon's drawer), each DOS call
 * in an I/O window (amiga_io_begin). The clock is CIA-B's timers (clock386.c).
 *
 * The display: the field task (Comanche::field, each vertical blank) shows the VGA
 * model's displayed page (vga_view: the CRTC start address as latched at the retrace and
 * the line stride) when its pixels, its start or the DAC changed, at the first field
 * that finds the change, and never while the DAC is being written (vga_dac_settled):
 * the palette and the
 * page change in the same frame, as the game changes them in the same retrace. The page's four
 * planes interleave into a 320x240 chunky frame (the model's rows; rows a mode does not
 * have show its overscan colour, as a VGA's border), which Comanche::present converts to
 * the back bitplanes (c2p) and queues for the next vertical blank. The guest may draw
 * while the field task reads the page: that tears, as a PC display does, and changes
 * nothing the guest reads.
 *
 * The keyboard: the Amiga's keys as PC scan codes (Input.cpp) into the keyboard
 * controller's model (amiga386_scan: port 60h and IRQ1). The joystick: port 2 (and port 1's
 * throttle with the ANALOG option, a Shell switch or the icon's tooltype) into the
 * gameport's model (amiga386_joystick: port 201h).
 *
 * The sound: Audio.cpp, the OPL's registers through the FM re-hoster, and the sound
 * driver's digital channels each on a Paula voice (pcm386.c at each DSP block,
 * pcm_paula.c). */
#include <proto/exec.h>
#include <proto/dos.h>
#include <exec/memory.h>
#include <dos/dos.h>
#include <workbench/startup.h>
#include <workbench/workbench.h>
#include <proto/icon.h>
#include <proto/intuition.h>
#include <intuition/intuition.h>
#include "rt386.h"
#include "platform.h"
#include "amiga_platform.h"
#include "clock386.h"
#include "file_buffer.h"

struct DosLibrary *DOSBase = 0;

#define MAX_FILES 16
#define GUEST_STACK_BYTES 0x10000u
#define GUEST_SLACK 0x10000u
#define STATE_BYTES ((STATE_SIZE + 15u) & ~15u)
#define BLOCK_BYTES (STATE_BYTES + GUEST_BYTES + GUEST_SLACK)

static BPTR files[MAX_FILES];
static uint8_t *guest_block = 0, *guest_stack = 0;
static BPTR wb_old_dir = 0, wb_dir = 0;
static int clock_open = 0;

/* Guest RAM, for the fixtures. */
uint8_t *amiga386_guest = 0;

int32_t amiga_guest_call(void *stack_top);  /* amiga_run.s */

/* -- the game's files ---------------------------------------------------------------- */
void pcm386_opened(const char *path);   /* pcm386.c: the sound banks may load again */

/* Each handle's reads go through a read-ahead (file_buffer.h): a read or seek it holds
 * runs with no I/O window, so a load opens a window a buffer, not a read. */
static struct file_buffer file_buffers[MAX_FILES];

int32_t file_buffer_raw_read(int32_t f, void *dst, uint32_t n)
{
    return Read((BPTR)f, dst, (LONG)n);
}

int32_t file_buffer_raw_seek(int32_t f, int32_t offset, int32_t whence)
{
    static const LONG mode[3] = {OFFSET_BEGINNING, OFFSET_CURRENT, OFFSET_END};
    if (whence < 0 || whence > 2 || Seek((BPTR)f, offset, mode[whence]) < 0) {
        return -1;
    }
    return Seek((BPTR)f, 0, OFFSET_CURRENT);    /* Seek returns the old position */
}

uint8_t *file_buffer_raw_alloc(void)
{
    return (uint8_t *)AllocMem(FILE_BUFFER_BYTES, MEMF_ANY);
}

void file_buffer_raw_free(uint8_t *data)
{
    FreeMem(data, FILE_BUFFER_BYTES);
}

/* In a window, before the roster's creation or a write: a file's contents may change,
 * so no handle keeps bytes read before it. */
static void drop_buffers(void)
{
    for (int32_t h = 1; h < MAX_FILES; ++h) {
        if (files[h] && file_buffer_drop(&file_buffers[h], (int32_t)files[h]) < 0) {
            rt_stop("cannot seek a buffered file", (uint32_t)h, file_buffers[h].pos);
        }
    }
}

int32_t plat_open(const char *path, int32_t mode)
{
    if (mode != 0) {
        return -1;                      /* the 386 runtime opens for reading only */
    }
    pcm386_opened(path);
    int32_t handle = -1;
    amiga_io_begin();
    for (int32_t h = 1; h < MAX_FILES; ++h) {
        if (!files[h]) {
            files[h] = Open((CONST_STRPTR)path, MODE_OLDFILE);
            handle = files[h] ? h : -1;
            file_buffer_open(&file_buffers[h]);
            break;
        }
    }
    amiga_io_end();
    return handle;
}

int32_t plat_read(int32_t handle, void *buffer, uint32_t length)
{
    if (handle <= 0 || handle >= MAX_FILES || !files[handle]) {
        return -1;
    }
    struct file_buffer *b = &file_buffers[handle];
    uint32_t got = file_buffer_take(b, buffer, length);
    if (got == length || file_buffer_ended(b)) {
        return (int32_t)got;            /* held, or at the end the last read found: no window */
    }
    amiga_io_begin();
    int32_t n = file_buffer_fill(b, (int32_t)files[handle], (uint8_t *)buffer, got, length);
    amiga_io_end();
    return n;
}

/* The pilot roster, COMANCHE.NAM, as a mission's end leaves it (dos386.c, INT 21h 3Ch). */
int32_t plat_create(const char *path)
{
    int32_t handle = -1;
    amiga_io_begin();
    drop_buffers();
    for (int32_t h = 1; h < MAX_FILES; ++h) {
        if (!files[h]) {
            files[h] = Open((CONST_STRPTR)path, MODE_NEWFILE);
            handle = files[h] ? h : -1;
            file_buffer_open(&file_buffers[h]);
            break;
        }
    }
    amiga_io_end();
    return handle;
}

int32_t plat_write(int32_t handle, const void *buffer, uint32_t length)
{
    if (handle <= 0 || handle >= MAX_FILES || !files[handle]) {
        return -1;
    }
    amiga_io_begin();
    drop_buffers();                     /* the real position is the game's again */
    int32_t n;
    if (length) {
        n = Write(files[handle], (APTR)buffer, (LONG)length);
    } else {                            /* DOS: a write of 0 bytes truncates at the position */
        LONG at = Seek(files[handle], 0, OFFSET_CURRENT);
        n = at < 0 || SetFileSize(files[handle], at, OFFSET_BEGINNING) < 0 ? -1 : 0;
    }
    int moved = file_buffer_moved(&file_buffers[handle], (int32_t)files[handle]) >= 0;
    amiga_io_end();
    if (!moved) {
        rt_stop("cannot read a written file's position", (uint32_t)handle, 0);
    }
    return n;
}

int32_t plat_seek(int32_t handle, int32_t offset, int32_t whence)
{
    if (handle <= 0 || handle >= MAX_FILES || !files[handle] || whence < 0 || whence > 2) {
        return -1;
    }
    struct file_buffer *b = &file_buffers[handle];
    int32_t position = file_buffer_seek_held(b, offset, whence);
    if (position >= 0) {
        return position;                /* inside the buffered span: no window */
    }
    amiga_io_begin();
    position = file_buffer_seek(b, (int32_t)files[handle], offset, whence);
    amiga_io_end();
    return position;
}

void plat_close(int32_t handle)
{
    if (handle > 0 && handle < MAX_FILES && files[handle]) {
        amiga_io_begin();
        file_buffer_close(&file_buffers[handle]);
        Close(files[handle]);
        amiga_io_end();
        files[handle] = 0;
    }
}

void plat_console(const void *buffer, uint32_t length)
{
    amiga_io_begin();
    BPTR out = Output();
    if (out && length) {
        Write(out, (APTR)buffer, (LONG)length);
    }
    amiga_io_end();
}

/* The last line logged (a runtime stop's reason), for the fixtures. */
char amiga386_log[160];

void plat_log(const char *line)
{
    LONG n = 0;
    while (line[n]) {
        if (n < (LONG)sizeof amiga386_log - 1) {
            amiga386_log[n] = line[n];
        }
        ++n;
    }
    amiga386_log[n < (LONG)sizeof amiga386_log ? n : (LONG)sizeof amiga386_log - 1] = 0;
    amiga_io_begin();
    BPTR out = Output();
    if (out) {
        Write(out, (APTR)line, n);
        Write(out, (APTR)"\n", 1);
    }
    amiga_io_end();
}

/* A Workbench start has no console for the stop's line (plat_log writes to Output(), none
 * there): after the hand-back a requester shows it. A Shell has shown it already, and
 * under WHDLoad (a CLI process) the slave's requester says the game stopped. */
void amiga_report_stop(void)
{
    if (!amiga_wb_startup) {
        return;
    }
    struct Library *IntuitionBase = OpenLibrary((CONST_STRPTR)"intuition.library", 37);
    if (!IntuitionBase) {
        return;
    }
    struct EasyStruct es = {
        sizeof(struct EasyStruct), 0, (UBYTE *)"Comanche",
        (UBYTE *)"Comanche stopped: it reached something this\n"
                 "version does not support yet.\n\n%s\n\n"
                 "Please report this line and what you were doing\n"
                 "(see the ReadMe).",
        (UBYTE *)"OK"};
    EasyRequest(0, &es, 0, (ULONG)amiga386_log);
    CloseLibrary(IntuitionBase);
}

/* -- the display ------------------------------------------------------------------- */
static uint8_t chunky[320 * AMIGA_SCREEN_ROWS] __attribute__((aligned(4)));
/* Step 16g: each screen row's source as last converted, so a row whose source has not
 * changed is neither rebuilt in chunky nor given to the c2p (the title's logo, the
 * page flips' unchanged rows): a picture row's four plane spans (4 x 80 bytes, as 80
 * longs), or a border row's colour (shadow_kind 100h | colour; 0 a picture row, FFFFh
 * nothing known). */
static uint32_t shadow[AMIGA_SCREEN_ROWS][80];
static uint16_t shadow_kind[AMIGA_SCREEN_ROWS];
static struct plat_rect shown_rects[AMIGA_SCREEN_ROWS];
static uint8_t shown_dac[768];
static uint32_t shown_changes = 0xffffffffu;
/* Frames converted and palettes shown (the fixtures read them). */
volatile uint32_t amiga386_frames, amiga386_palettes;
/* Fields that found the page changed and left it unshown, and those of them that waited
 * for the DAC (tests/amiga_palette386.py: equal, every change shown at the first field
 * the DAC allows). At most one new frame a field still: Comanche::verticalBlank shows
 * one queued update, and a present replaces one still queued. */
volatile uint32_t amiga386_held, amiga386_held_dac;

static int dac_changed(void)
{
    int changed = 0;
    for (uint32_t k = 0; k < 768; ++k) {
        if (shown_dac[k] != vga_dac[k]) {
            shown_dac[k] = vga_dac[k];
            changed = 1;
        }
    }
    return changed;
}

#ifndef COM_RELEASE
/* The smoke's key and joystick (tests/amiga_smoke386.py; the Shell arguments KEYAT=field
 * and JOYAT=field, read in amiga_guest_open, as the debugger's writes do not reach the
 * models): the field task presses Enter through Input.cpp's path (amiga_key) at KEYAT
 * fields since the takeover and releases it 5 fields later, and holds joystick A's
 * button 1 through Input.cpp's joystick (amiga_joystick_script) from JOYAT for 5 fields.
 * KEYS=list (tools/perf_meter.py's menus) presses a list of keys the same way: items
 * "field:raw" separated by commas, raw the Amiga raw key code in hex, and a field with a
 * leading + counted from the previous key's make (at most TEST_KEYS keys).
 * Not in a release image. */
#define TEST_KEY_RAW 0x44               /* Return */
#define TEST_KEYS 32
static uint32_t test_key_at, test_joy_at, test_stop_at;
static uint16_t test_key_fields, test_joy_fields;
static uint32_t test_keys_at[TEST_KEYS];    /* fields; + items made absolute at their make */
static uint8_t test_keys_raw[TEST_KEYS], test_keys_rel[TEST_KEYS];
static uint32_t test_keys_n, test_keys_i, test_keys_last;
/* tests/amiga_stop386.py: at STOPAT fields the field task arms a runtime stop, which the
 * next 3DAh read raises from the guest's own context (clock386.c plat_vga_status_at), as
 * the dispatcher's stops are raised: the stop's log and hand-back then run as a real
 * stop's do, after the game has run. */
extern volatile uint8_t amiga_test_stop;   /* clock386.c */

static void test_key(void)
{
    if (!test_key_at && test_keys_i < test_keys_n) {
        uint32_t at = test_keys_at[test_keys_i];
        test_key_at = test_keys_rel[test_keys_i] ? test_keys_last + at : at;
    }
    if (!test_key_at || amiga_frames < test_key_at) {
        return;
    }
    uint8_t raw = test_keys_i < test_keys_n ? test_keys_raw[test_keys_i] : TEST_KEY_RAW;
    if (!test_key_fields) {
        amiga_key(raw, 0);
        test_keys_last = amiga_frames;
        test_key_fields = 5;
    } else if (!--test_key_fields) {
        amiga_key(raw, 1);
        test_key_at = 0;
        if (test_keys_i < test_keys_n) {
            ++test_keys_i;
        }
    }
}

/* KEYS's list; 0 on a malformed one (the options fail). */
static int test_keys_parse(const char *p)
{
    while (*p) {
        if (test_keys_n == TEST_KEYS) {
            return 0;
        }
        uint32_t at = 0, raw = 0, digits = 0, hex = 0;
        test_keys_rel[test_keys_n] = *p == '+';
        p += *p == '+';
        while (*p >= '0' && *p <= '9') {
            at = at * 10 + (uint32_t)(*p++ - '0');
            ++digits;
        }
        if (!digits || *p++ != ':') {
            return 0;
        }
        for (;;) {
            char c = *p;
            uint32_t v = c >= '0' && c <= '9' ? (uint32_t)(c - '0') :
                         c >= 'a' && c <= 'f' ? (uint32_t)(c - 'a' + 10) :
                         c >= 'A' && c <= 'F' ? (uint32_t)(c - 'A' + 10) : 16u;
            if (v == 16u) {
                break;
            }
            raw = raw * 16 + v;
            ++hex;
            ++p;
        }
        if (!hex || raw > 0x7f || (*p && *p++ != ',')) {
            return 0;
        }
        test_keys_at[test_keys_n] = at;
        test_keys_raw[test_keys_n++] = (uint8_t)raw;
    }
    return test_keys_n != 0;
}

static void test_joy(void)
{
    if (!test_joy_at || amiga_frames < test_joy_at) {
        return;
    }
    if (!test_joy_fields) {
        amiga_joystick_script(1);
        test_joy_fields = 5;
    } else if (!--test_joy_fields) {
        amiga_joystick_script(0);
        test_joy_at = 0;
    }
}
#endif

/* The options: ANALOG (the joystick's pot counters, Input.cpp), from the Shell or as the
 * icon's tooltype; a test image also takes KEYAT, JOYAT, STOPAT and KEYS. */
#ifdef COM_RELEASE
#define OPTIONS "ANALOG/S"
#else
#define OPTIONS "ANALOG/S,KEYAT/K/N,JOYAT/K/N,STOPAT/K/N,KEYS/K"
#endif
static int options(void)
{
    if (amiga_wb_startup) {
        /* The tool types: the project icon's (Comanche.info, whose default tool is
         * data/Comanche) when Workbench passed one, else the tool's own. */
        struct Library *IconBase = OpenLibrary((CONST_STRPTR)"icon.library", 37);
        if (IconBase) {
            struct WBArg *arg = &amiga_wb_startup->sm_ArgList[amiga_wb_startup->sm_NumArgs - 1];
            BPTR old = CurrentDir(arg->wa_Lock);
            struct DiskObject *icon = GetDiskObject((STRPTR)arg->wa_Name);
            CurrentDir(old);
            if (icon) {
                if (FindToolType(icon->do_ToolTypes, (STRPTR)"ANALOG")) {
                    amiga_joystick_analog(1);
                }
                FreeDiskObject(icon);
            }
            CloseLibrary(IconBase);
        }
        return 1;
    }
    LONG values[5] = {0, 0, 0, 0, 0};
    struct RDArgs *args = ReadArgs((CONST_STRPTR)OPTIONS, values, 0);
    if (!args) {
        PrintFault(IoErr(), (CONST_STRPTR)"Comanche");
        return 0;
    }
    amiga_joystick_analog(values[0] != 0);
#ifndef COM_RELEASE
    if (values[1]) {
        test_key_at = (uint32_t)*(LONG *)values[1];
    }
    if (values[2]) {
        test_joy_at = (uint32_t)*(LONG *)values[2];
    }
    if (values[3]) {
        test_stop_at = (uint32_t)*(LONG *)values[3];
    }
    if (values[4] && (values[1] || !test_keys_parse((const char *)values[4]))) {
        FreeArgs(args);
        PutStr((CONST_STRPTR)"Comanche: KEYS takes field:raw items (+field after the last make), without KEYAT\n");
        return 0;
    }
#endif
    FreeArgs(args);
    return 1;
}

void amiga386_field(void)
{
#ifndef COM_RELEASE
    test_key();
    test_joy();
    if (test_stop_at && amiga_frames >= test_stop_at) {
        test_stop_at = 0;
        amiga_test_stop = 1;
    }
#endif
    if (!amiga386_guest) {
        return;
    }
    /* The DAC as the guest left it at least a field ago: a field that finds it written
     * since the last waits a field, the picture with it (vga386.c vga_dac_settled). */
    int settled = vga_dac_settled();
    int pending = vga_shown_changes != shown_changes;
#ifdef PLANT_EVERY_OTHER_FIELD
    static uint8_t phase;               /* tests/amiga_palette386.py: every second field only */
    if (++phase & 1) {
        amiga386_held += (uint32_t)pending;
        return;
    }
#endif
    if (!settled) {                     /* the next field shows */
        amiga386_held += (uint32_t)pending;
        amiga386_held_dac += (uint32_t)pending;
        return;
    }
    uint32_t start, stride, rows;
    uint8_t border;
    if (!vga_view(&start, &stride, &rows, &border)) {
        return;
    }
    int dac = dac_changed();
#ifdef PLANT_PALETTE_LATE
    /* tests/amiga_palette386.py: the palette after its pixels, once the display showed them
     * (a present a field later could replace theirs before a vertical blank showed it) */
    extern volatile uint32_t amiga_display_count;
    static uint8_t late;
    static uint32_t late_shown;
    if (late) {
        if (amiga_display_count == late_shown) {
            return;
        }
        late = 0;
        ++amiga386_palettes;
        plat_palette(shown_dac);
        plat_present(chunky, shown_rects, 0);
        return;
    }
    if (dac) {
        late = 1;
        late_shown = amiga_display_count;
        dac = 0;
    }
#endif
    if (dac) {
        ++amiga386_palettes;
        plat_palette(shown_dac);        /* shown by this field's present, with its rows */
    }
    uint32_t changes = vga_shown_changes;
    if (changes == shown_changes) {
        if (dac) {
            plat_present(chunky, shown_rects, 0);   /* the palette alone */
        }
        return;
    }
    shown_changes = changes;
#ifdef PLANT_STRIDE
    stride = 80;                        /* tests/amiga_smoke386_sabotage.py: the CRTC's stride ignored */
#endif
    /* More rows than the screen's only between the game's mode writes (its 256 colours
     * at (root, 174B8h) before the row doubling at 174EDh: mode 12h's 480 lines, a few
     * instructions long); the screen shows the first 240. */
    if (rows > AMIGA_SCREEN_ROWS) {
        rows = AMIGA_SCREEN_ROWS;
    }
#ifdef PLANT_ROWS_200
    rows = 200;                         /* tests/amiga_smoke386_sabotage.py: the 200-row frame */
#endif
    int32_t n = 0;
    for (uint32_t y = 0; y < AMIGA_SCREEN_ROWS; ++y) {
        uint8_t *d = chunky + 320 * y;
        if (y >= rows) {                /* below the picture: the overscan colour */
            if (shadow_kind[y] == (0x100u | border)) {
                continue;
            }
            shadow_kind[y] = (uint16_t)(0x100u | border);
            for (uint32_t x = 0; x < 320; ++x) {
                d[x] = border;
            }
        } else {
            uint32_t row = (start + y * stride) & 0xffff;
            uint32_t *sh = shadow[y];
            if (row + 80 <= 0x10000u) {
                const uint32_t *p0 = (const uint32_t *)(const void *)&vga_planes[0][row];
                const uint32_t *p1 = (const uint32_t *)(const void *)&vga_planes[1][row];
                const uint32_t *p2 = (const uint32_t *)(const void *)&vga_planes[2][row];
                const uint32_t *p3 = (const uint32_t *)(const void *)&vga_planes[3][row];
                if (shadow_kind[y] == 0) {
                    uint32_t k = 0, longs = 20;
#ifdef PLANT_SHADOW_FIRST
                    longs = 1;          /* tests/amiga_smoke386_sabotage.py: a row's first 16 pixels decide */
#endif
                    while (k < longs && p0[k] == sh[k] && p1[k] == sh[20 + k] && p2[k] == sh[40 + k] &&
                           p3[k] == sh[60 + k]) {
                        ++k;
                    }
                    if (k == longs) {
                        continue;       /* the row as last converted */
                    }
                }
                /* Step 16n: a long of each plane is 16 pixels, every fourth (plane p's byte o
                 * is pixel 4o + p); a 4x4 byte transpose in registers makes them four chunky
                 * longs (big-endian: a long's first byte is its lowest address). */
                uint32_t *out = (uint32_t *)(void *)d;
                for (uint32_t k = 0; k < 20; ++k) {
                    uint32_t a = p0[k], b = p1[k], c = p2[k], e = p3[k];
                    sh[k] = a;
                    sh[20 + k] = b;
                    sh[40 + k] = c;
                    sh[60 + k] = e;
                    uint32_t t0 = (a & 0xff00ff00u) | (b >> 8 & 0x00ff00ffu);   /* A0 B0 A2 B2 */
                    uint32_t t1 = (a << 8 & 0xff00ff00u) | (b & 0x00ff00ffu);   /* A1 B1 A3 B3 */
                    uint32_t t2 = (c & 0xff00ff00u) | (e >> 8 & 0x00ff00ffu);   /* C0 D0 C2 D2 */
                    uint32_t t3 = (c << 8 & 0xff00ff00u) | (e & 0x00ff00ffu);   /* C1 D1 C3 D3 */
                    out[0] = (t0 & 0xffff0000u) | t2 >> 16;
                    out[1] = (t1 & 0xffff0000u) | t3 >> 16;
#ifndef PLANT_TRANSPOSE
                    out[2] = t0 << 16 | (t2 & 0xffffu);
                    out[3] = t1 << 16 | (t3 & 0xffffu);
#else
                    out[3] = t0 << 16 | (t2 & 0xffffu);  /* tests/amiga_smoke386_sabotage.py */
                    out[2] = t1 << 16 | (t3 & 0xffffu);
#endif
                    out += 4;
                }
                shadow_kind[y] = 0;
            } else {
                shadow_kind[y] = 0xffff;    /* wraps at 64 KiB: converted every time */
                for (uint32_t x = 0; x < 80; ++x) {
                    uint32_t o = (row + x) & 0xffff;
                    d[0] = vga_planes[0][o];
                    d[1] = vga_planes[1][o];
                    d[2] = vga_planes[2][o];
                    d[3] = vga_planes[3][o];
                    d += 4;
                }
            }
        }
        if (n && shown_rects[n - 1].y1 == y) {
            shown_rects[n - 1].y1 = (uint16_t)(y + 1);
        } else {
            shown_rects[n].x0 = 0;
            shown_rects[n].y0 = (uint16_t)y;
            shown_rects[n].x1 = 320;
            shown_rects[n].y1 = (uint16_t)(y + 1);
            ++n;
        }
    }
    ++amiga386_frames;                  /* a shown frame, its rows changed or not */
    plat_present(chunky, shown_rects, n);
}

/* The keyboard: Input.cpp's set 1 scan codes (RT_KEY_E0, 100h, for the grey keys), from
 * the vertical blank's interrupt or the I/O window's VERTB server, go to the runtime's
 * keyboard controller (devices386.c rt_key: port 60h and IRQ1) once the loader has set
 * up the guest. Each event is counted. */
volatile uint32_t amiga386_keys;

void amiga386_scan(uint16_t scan)
{
    ++amiga386_keys;
#ifndef PLANT_SCAN
    if (rt_guest) {                     /* tests/amiga_smoke386_sabotage.py: never */
#else
    if (0) {
#endif
        rt_key((uint8_t)scan, (scan & 0x100) != 0);
    }
}

/* The joystick: Input.cpp's axes and buttons, from the vertical blank's interrupt, go to
 * the gameport's model (gameport386.c rt_joystick: port 201h) once the loader has set up
 * the guest. Each change is counted. */
volatile uint32_t amiga386_joy_events;
static int16_t joy_last[4];
static uint8_t joy_last_buttons;
static uint8_t joy_seen;                /* the first reading is the baseline, not a change */

void amiga386_joystick(const int16_t axes[4], uint8_t buttons)
{
    int changed = buttons != joy_last_buttons;
    for (int k = 0; k < 4; ++k) {
        changed |= axes[k] != joy_last[k];
        joy_last[k] = axes[k];
    }
    joy_last_buttons = buttons;
    amiga386_joy_events += changed && joy_seen;
    joy_seen = 1;
#ifndef PLANT_JOYSTICK
    if (rt_guest) {                     /* tests/amiga_smoke386_sabotage.py: never */
#else
    if (0) {
#endif
        rt_joystick(axes, buttons);
    }
}

/* -- the run ------------------------------------------------------------------------- */
static int guest_loaded;

int amiga_guest_open(void)
{
    DOSBase = (struct DosLibrary *)OpenLibrary((CONST_STRPTR)"dos.library", 39);
    if (!DOSBase) {
        return 0;
    }
    if (amiga_wb_startup) {
        /* The program's drawer is the game's directory. A project icon's default tool may
         * hold a path relative to the tool's lock (data/Comanche from the Comanche
         * drawer), so the drawer is the tool file's parent (X-Wing's wb_options). */
        struct WBArg *tool = amiga_wb_startup->sm_ArgList;
        BPTR old = CurrentDir(tool->wa_Lock);
#ifdef PLANT_WB_DIR                     /* tools/test_release_workbench.sh --sabotage */
        BPTR file = 0;
        wb_dir = DupLock(tool->wa_Lock);    /* the tool's lock, the icon's drawer */
#else
        BPTR file = Lock((CONST_STRPTR)tool->wa_Name, ACCESS_READ);
#endif
        if (file) {
            wb_dir = ParentDir(file);
            UnLock(file);
        }
        CurrentDir(old);
        if (!wb_dir) {
            return 0;
        }
        wb_old_dir = CurrentDir(wb_dir);
    }
    if (!options()) {
        return 0;
    }
    guest_block = (uint8_t *)AllocMem(BLOCK_BYTES, MEMF_ANY | MEMF_CLEAR);
    guest_stack = (uint8_t *)AllocMem(GUEST_STACK_BYTES, MEMF_ANY);
    if (!guest_block || !guest_stack) {
        plat_log("Comanche: not enough memory");
        return 0;
    }
    if (!(clock_open = clock386_open())) {
        plat_log("Comanche: CIA-B's timers are in use");
        return 0;
    }
    amiga386_guest = guest_block + STATE_BYTES;
    for (uint32_t k = 0; k < 768; ++k) {
        shown_dac[k] = 0;
    }
    for (uint32_t y = 0; y < AMIGA_SCREEN_ROWS; ++y) {
        shadow_kind[y] = 0xffff;        /* the first frame converts every row */
    }
    /* The loader reads COMANCHE.EXE, and a failure (none there, another file) stops
     * loudly: its rt_stop unwinds through plat_exit, so it runs inside amiga_guest_call,
     * before the takeover, and the stop returns its line and a failure to the Shell. */
#ifdef PLANT_LOAD_OUTSIDE               /* tests/amiga_stop386.py --sabotage */
    rt386_load(amiga386_guest);         /* plat_exit with no stack saved to unwind to */
    guest_loaded = 1;
#endif
    if (amiga_guest_call(guest_stack + GUEST_STACK_BYTES) != -1) {
        return 0;
    }
    guest_loaded = 1;
    return 1;
}

/* amiga_run.s's entry on the private stack; plat_exit unwinds to amiga_guest_call. The
 * first call loads, the second runs. */
void rt_run_guest(void)
{
    if (!guest_loaded) {
        rt386_load(amiga386_guest);
        return;
    }
#ifndef PLANT_EXIT
    rt386_start(amiga386_guest);        /* tests/amiga_smoke386_sabotage.py: returns at once */
#endif
}

long amiga_guest_run(void)
{
    return amiga_guest_call(guest_stack + GUEST_STACK_BYTES);
}

void amiga_guest_close(void)
{
    if (clock_open) {
        clock386_close();
        clock_open = 0;
    }
    for (int32_t k = 1; k < MAX_FILES; ++k) {
        plat_close(k);
    }
    amiga386_guest = 0;
    if (guest_stack) {
        FreeMem(guest_stack, GUEST_STACK_BYTES);
        guest_stack = 0;
    }
    if (guest_block) {
        FreeMem(guest_block, BLOCK_BYTES);
        guest_block = 0;
    }
    if (DOSBase && amiga_wb_startup && wb_dir) {
        CurrentDir(wb_old_dir);
        UnLock(wb_dir);
        wb_dir = 0;
    }
    if (DOSBase) {
        CloseLibrary((struct Library *)DOSBase);
        DOSBase = 0;
    }
}
