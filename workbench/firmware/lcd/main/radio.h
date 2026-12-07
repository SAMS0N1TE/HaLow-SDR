#pragma once
#include <stdbool.h>
#include <stdint.h>
typedef struct {
    uint32_t id, otp, boot, clk;
    uint64_t ticks;
    uint8_t memory[4][16], changed[4];
    int64_t host, latency;
} radio_info;
extern const uint32_t radio_banks[4];
void radio_init(void);
bool radio_poll(radio_info *v);
