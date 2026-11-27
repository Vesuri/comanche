/* The live runtime's CIA-B clock (clock386.c). */
#ifndef COM_CLOCK386_H
#define COM_CLOCK386_H
#include <stdint.h>
/* Both CIA-B timers with their interrupts; 0 when either is in use. Before the run. */
int clock386_open(void);
void clock386_close(void);
/* Periods posted in all, and one-shot alarms ended (the fixtures read them). */
extern volatile uint32_t live386_posted, live386_alarms;
#endif
