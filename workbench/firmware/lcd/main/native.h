#pragma once
#include "radio.h"
#include <stdbool.h>
#include <stdint.h>
typedef struct {
    int hz, bw, noise, stf, ltf, psdu, power;
    int stf_rate, ltf_rate;
    int64_t time_ms, capture_ms;
    uint32_t capture_crc;
    uint8_t bins[64], xy[64], fine[128];
    int16_t raw[256];
    int32_t offset_tags[3];
    unsigned offset_mask;
    int64_t stats_at_capture_ms;
    int scale;
} native_sample;
int native_boot(void);
int native_tune(uint32_t hz, int bw);
bool native_stats(int32_t out[7]);
bool native_registers(radio_info *v);
bool native_update(native_sample *sample);

void native_ring_info(void);
void native_full_ring(void);
void native_phy_read(void);
void native_trace(bool detector);
