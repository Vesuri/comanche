/* Comanche's runtime on the 386 contract (P5): the machine the generated root program
 * (build/gen/root386.s, translator/prog386.py) runs on. Written for this project after
 * X-Wing's src/runtime (pinned in manifest/references.tsv): the same split into the
 * rt_* entries of the generated-code contract (entry386.s) and the DOS, BIOS, XMS and
 * port services the reference presents (DOSBox-X), on little-endian guest RAM.
 *
 * Guest linear L is at rt_guest + L (a6); the state block is below it
 * (build/gen/state386.h, from translator/lower386.py). The guest registers are in rt_r
 * while the runtime runs (entry386.s saves and restores them). */
#ifndef COM_RT386_H
#define COM_RT386_H

#include <stdint.h>
#include "state386.h"

#define GUEST_BYTES 0x400000u      /* 4 MiB: conventional memory, the HMA, the XMS block */
#define LOAD_LIN ((uint32_t)LOADSEG << 4)

struct rt_regs {                   /* entry386.s RT_SAVE order: d0-d5, a4, a5 */
    uint32_t eax, ecx, edx, ebx, esp, ebp, esi, edi;
};
extern struct rt_regs rt_r;
extern uint8_t *rt_guest;

/* Guest memory, little-endian at any alignment. */
static inline uint8_t rd8(uint32_t a) { return rt_guest[a]; }
static inline uint16_t rd16(uint32_t a) { return (uint16_t)(rt_guest[a] | rt_guest[a + 1] << 8); }
static inline uint32_t rd32(uint32_t a) { return rd16(a) | (uint32_t)rd16(a + 2) << 16; }
static inline void wr8(uint32_t a, uint8_t v) { rt_guest[a] = v; }
static inline void wr16(uint32_t a, uint16_t v) { rt_guest[a] = (uint8_t)v; rt_guest[a + 1] = (uint8_t)(v >> 8); }
static inline void wr32(uint32_t a, uint32_t v) { wr16(a, (uint16_t)v); wr16(a + 2, (uint16_t)(v >> 16)); }

/* The state block. */
#define ST8(o) (*(volatile uint8_t *)(rt_guest + (o)))
#define ST16(o) (*(volatile uint16_t *)(rt_guest + (o)))
#define ST32(o) (*(volatile uint32_t *)(rt_guest + (o)))
enum { S_ES, S_CS, S_SS, S_DS, S_FS, S_GS };
static inline uint16_t sel_of(int s) { return ST16(G_ES - 2 * s); }
static inline uint32_t base_of(int s) { return ST32(G_ESH - 4 * s) - (uint32_t)rt_guest; }
static inline int big_of(int s) { return ST8(G_ESZ - s) != 0; }
static inline int pmode(void) { return ST32(G_CR0) & 1; }

/* 16-bit register views. */
#define AX ((uint16_t)rt_r.eax)
#define BX ((uint16_t)rt_r.ebx)
#define CX ((uint16_t)rt_r.ecx)
#define DX ((uint16_t)rt_r.edx)
#define SI ((uint16_t)rt_r.esi)
#define DI ((uint16_t)rt_r.edi)
#define BP ((uint16_t)rt_r.ebp)
#define AL ((uint8_t)rt_r.eax)
#define AH ((uint8_t)(rt_r.eax >> 8))
#define BL ((uint8_t)rt_r.ebx)
#define DL ((uint8_t)rt_r.edx)
static inline void set16(uint32_t *r, uint16_t v) { *r = (*r & 0xFFFF0000u) | v; }
static inline void set_lo8(uint32_t *r, uint8_t v) { *r = (*r & 0xFFFFFF00u) | v; }
static inline void set_hi8(uint32_t *r, uint8_t v) { *r = (*r & 0xFFFF00FFu) | (uint32_t)v << 8; }

/* load386.c: DOSBox-X's EXEC of COMANCHE.EXE and the LZEXE stub's unpack (step 12) */
void rt386_load(uint8_t *guest);

/* machine386.c */
void rt386_start(uint8_t *block);
void rt_stop(const char *why, uint32_t a, uint32_t b) __attribute__((noreturn));
uint16_t flags_word(void);
void set_flags_word(uint16_t f);
void set_cf(int on);
void set_zf(int on);
int seg_load(int s, uint16_t sel);           /* 0 ok, < 0 a selector the CPU refuses */
uint32_t stack_lin(int32_t k);
void push16(uint16_t v);
void push32(uint32_t v);
uint16_t pop16(void);
uint32_t pop32(void);
void rt_irq_post(int vector);
void rt_service(int ret, int vector);       /* the service log (svc 0, svc_ret 1) */

/* dos386.c: services by vector; 0 when served, < 0 when unknown (a loud stop). */
int dos_int21(void);
int bios_int2f(void);
int bios_int10(void);
void bios_int08(void);
int xms_call(void);
int bios_call(uint32_t linear);              /* a call or jump into the BIOS area */
void bios_iret(void);                        /* pop IP, CS, FLAGS: rt_return_eip */
void bios_retf(void);                        /* pop IP, CS */
extern uint32_t rt_return_eip;

/* ports386.c */
uint32_t port_in(uint16_t port, int width);
void port_out(uint16_t port, int width, uint32_t value);

/* devices386.c: the time is PIT input ticks; a sync build passes 0 */
int dev_port(uint16_t port);
uint8_t dev_in(uint16_t port, uint32_t now, uint8_t *timing);
void dev_out(uint16_t port, uint8_t v, uint32_t now);
void dev_pit2_reference(uint8_t v);
void dev_sb_irq(void);
int dev_sb_due(uint32_t now, uint32_t *end);
int dev_sb_alarm(uint32_t *end);
extern uint8_t rt_opl[256];                 /* the OPL's registers as written */
extern volatile uint8_t rt_opl_keyon[9];    /* key-on edges per channel, wrapping */
void dev_opl_irq0_begin(void);
void dev_opl_irq0_end(void);
void dev_opl_snapshot(uint8_t *regs, uint8_t *keyon, uint32_t *keyon_at);
extern uint8_t rt_sb_speaker;               /* the DSP's speaker, D1h on */

/* keyboard386.c: the keyboard controller (60h, 64h, IRQ1) and the BIOS's INT 09h */
int dev_kbd_due(void);                      /* a byte came into port 60h: IRQ1 */
uint8_t kbd_in(uint16_t port);
void kbd_out_port(uint16_t port, uint8_t v);
void bios_int09(void);

/* Live builds (RT_LIVE, machine386.c): the platform's clock posts the interrupts and the
 * next poll point takes them (D8). The platform calls rt_irq_tick per PIT channel 0
 * period (from its interrupt) and rt_irq_alarm at a plat_alarm time; rt_poll_every makes
 * every poll point ask (the host's clock advances there). */
void rt_irq_tick(uint32_t periods);
void rt_irq_alarm(void);
void rt_key(uint8_t code, int e0);          /* a set 1 scan code, from the platform's interrupt */
#include "gameport386.h"                    /* rt_joystick: the gameport, from the platform */
extern volatile uint32_t rt_kbd_head;
extern uint32_t rt_kbd_dropped;
void pic_command(uint8_t b);
void pic_mask_changed(void);
extern uint8_t pic_mask;
extern uint8_t rt_poll_every;
extern uint32_t rt_irq_taken[8], rt_irq_requested[8];
uint32_t plat_now(void);                    /* PIT input ticks (1,193,182 Hz), wrapping */
void plat_alarm(uint32_t when);             /* rt_irq_alarm at or after when */
uint8_t plat_vga_status_at(uint32_t now);   /* 3DAh: the beam, or vga_status_at */
/* DSP 14h: a block of `bytes` at guest linear `linear`, `rate` Hz; D0h on a playing
 * block (1) and its D4h (0). */
void plat_sb_block(uint32_t linear, uint32_t bytes, uint32_t rate);
void plat_sb_halt(uint8_t halted);

/* vga386.c */
void vga_reset(int mode);
uint8_t vga_rd(uint32_t linear);
void vga_wr(uint32_t linear, uint8_t v);
uint8_t vga_port_in(uint16_t port);
uint8_t vga_status_at(uint32_t now);         /* 3DAh from the CRTC's timing at PIT time now */
/* Live builds: the displayed page's start (the CRTC's as latched at the retrace the
 * guest reads) and line stride (plane bytes), its rows (the CRTC's vertical display end
 * over its scan doubling: 240 in the game's mode) and the overscan colour, 1 while the
 * display is the game's unchained 256 colours; vga_shown_changes counts the page's pixel,
 * start, stride and row changes. vga_dac_settled, asked each field: 1 when the DAC may
 * be shown (no write since the last call, or two calls waited). */
int vga_view(uint32_t *start, uint32_t *stride, uint32_t *rows, uint8_t *border);
extern volatile uint32_t vga_shown_changes;
int vga_dac_settled(void);
void vga_port_out(uint16_t port, uint8_t v);
uint32_t rt_vga_ld_c(uint32_t w, uint32_t lin);
void rt_vga_st_c(uint32_t w, uint32_t lin, uint32_t v);
void rt_vga_string_c(uint32_t d);
extern uint8_t vga_planes[4][0x10000];
extern uint8_t vga_dac[768];

/* replay386.c: the reference's interrupts and port reads (sync builds) */
void replay_init(const uint8_t *blob);
int replay_irq(uint32_t poll_index, uint32_t hits);    /* the vector due, or -1 */
uint32_t replay_port(uint16_t port, int width);
uint8_t replay_retrace(void);
extern uint32_t rt_services;               /* service events so far */

#endif
