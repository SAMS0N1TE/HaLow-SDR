/* Reflective-LCD instrument. The local source is always the Heltec.
 * RF frames arrive over USB with their XIAO provenance and sample age. */
#include "driver/gpio.h"
#include "driver/usb_serial_jtag.h"
#include "esp_attr.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_rom_crc.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "radio.h"
#include "u8g2_st7305.h"
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "duolink.h"
#include "native.h"
static int native_state = -100;
static native_sample local_rf;
static bool try_native = true;
static RTC_NOINIT_ATTR uint32_t skip_boot;
#define DIAGNOSTIC_BOOT 0x48434447u
#define N 64
#define ROWS 48
#define PAGES 14
static u8g2_st7305_t screen;
static u8g2_t *g;
static radio_info radio;
static int page = 9, good, bad, live, sequence, ticks_khz;
static const char *names[PAGES] = {"Card registers",   "SPI timing",      "Chip clock",
                                   "Noise history",    "Training fields", "Baseband spectrum",
                                   "Spectral history", "I/Q phase plane", "RAM stability",
                                   "Heltec receiver",  "Heltec spectrum", "Receiver comparison",
                                   "Heltec waterfall", "Heltec I/Q"};
static int latency[N], rates[N], noise[N], stfs[N], ltfs[N], nt, nr;
static int center, width, packets, rfnoise, stf_rate, ltf_rate;
static uint8_t spec[ROWS][128], phase[N];
static int remote_bands = 64;
static int nspec;
static int noise_local[N], local_count;
static uint8_t local_rows[ROWS][128];
static int local_rows_count;
static int64_t last_local_snap;
static const int presets[] = {903500000, 914500000, 915000000, 926500000};
static unsigned preset_idx = 2;

static int64_t rf_at, snap_at, last_row[ROWS];
static int64_t now_ms(void) { return esp_timer_get_time() / 1000; }
static int bound(int v, int lo, int hi) { return v < lo ? lo : v > hi ? hi : v; }
static void push(int *v, int value) {
    memmove(v, v + 1, (N - 1) * sizeof(*v));
    v[N - 1] = value;
}
static void txt(int x, int y, const uint8_t *font, const char *fmt, ...) {
    char s[100];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(s, sizeof s, fmt, ap);
    va_end(ap);
    u8g2_SetFont(g, font);
    u8g2_DrawStr(g, x, y, s);
}
#define SMALL u8g2_font_6x13_tr
#define MED u8g2_font_7x14B_tr
#define BIG u8g2_font_helvB18_tr
static void field(int y, const char *label, uint32_t addr, uint32_t value) {
    txt(12, y, MED, "%s", label);
    txt(166, y, SMALL, "%08lX", (unsigned long)addr);
    txt(281, y, MED, "%08lX", (unsigned long)value);
    u8g2_DrawHLine(g, 12, y + 6, 374);
}
static void chart(const int *v, int used, int low, int high, const char *unit) {
    int x = 49, y = 108, w = 335, h = 118;
    for (int j = 0; j < 3; j++) {
        int yy = y + h * j / 2;
        txt(4, yy + 4, SMALL, "%d", high - (high - low) * j / 2);
        for (int k = x; k < x + w; k += 6)
            u8g2_DrawPixel(g, k, yy);
    }
    u8g2_DrawVLine(g, x, y, h + 1);
    u8g2_DrawHLine(g, x, y + h, w + 1);
    int prev = -1;
    for (int i = N - used; i < N; i++) {
        if (v[i] == -99999) {
            prev = -1;
            continue;
        }
        int py = y + h - bound(v[i] - low, 0, high - low) * h / (high - low);
        int px = x + i * w / (N - 1);
        if (prev >= 0)
            u8g2_DrawLine(g, x + (i - 1) * w / (N - 1), prev, px, py);
        u8g2_DrawPixel(g, px, py);
        prev = py;
    }
    txt(x, 246, SMALL, "older samples");
    txt(300, 246, SMALL, "latest / %s", unit);
}
/* Each horizontal position represents a measured FFT band. Both instruments
 * share the same fixed relative scale so waterfall rows remain comparable. */
#define FINE 128
#define DEPTH 36
static const uint8_t threshold[4][4] = {
    {0, 12, 8, 4}, {10, 5, 1, 15}, {6, 9, 13, 2}, {14, 3, 7, 11}};
static void shade(int x, int y, int w, int h, int db) {
    int ink = (DEPTH - bound(db, 0, DEPTH)) * 16 / DEPTH;
    for (int yy = y; yy < y + h; yy++)
        for (int xx = x; xx < x + w; xx++)
            if (threshold[(yy - y) & 3][xx & 3] < ink)
                u8g2_DrawPixel(g, xx, yy);
}
static void band_axis(bool heltec, int bw, int y) {
    txt(8, y, SMALL, heltec ? "-0.50 cyc/smp" : "-%d kHz", bw * 500);
    txt(193, y, SMALL, "DC");
    txt(heltec ? 323 : 337, y, SMALL, heltec ? "+0.50 cyc/smp" : "+%d kHz", bw * 500);
}
static void spectral_trace(const uint8_t *bins, int count, bool heltec, int hz, int bw) {
    const int x = 34, y = 96, w = 354, h = 137;
    int peak = 0;
    for (int i = 1; i < count; i++)
        if (bins[i] < bins[peak])
            peak = i;
    double offset = (double)(peak - count / 2) / count;
    if (heltec)
        txt(10, 84, MED, "%.3f MHz   Peak %+.3f cyc/smp", hz / 1e6, offset);
    else
        txt(10, 84, MED, "%.3f MHz   Peak %+.1f kHz", hz / 1e6, offset * bw * 1000);
    for (int db = 0; db <= DEPTH; db += 6) {
        int yy = y + h * db / DEPTH;
        txt(5, yy + 4, SMALL, "%d", -db);
        for (int xx = x; xx <= x + w; xx += 9)
            u8g2_DrawPixel(g, xx, yy);
    }
    for (int i = 0; i <= 4; i++) {
        int xx = x + w * i / 4;
        for (int yy = y; yy <= y + h; yy += 8)
            u8g2_DrawPixel(g, xx, yy);
        u8g2_DrawVLine(g, xx, y + h, 4);
    }
    int px = 0, py = 0;
    for (int i = 0; i < count; i++) {
        int xx = x + (2 * i + 1) * w / (2 * count);
        int yy = y + bound(bins[i], 0, DEPTH) * h / DEPTH;
        if (i) {
            u8g2_DrawLine(g, px, py, xx, yy);
            u8g2_DrawLine(g, px, py + 1, xx, yy + 1);
        }
        px = xx;
        py = yy;
    }
    band_axis(heltec, bw, 251);
    txt(9, 269, SMALL, "%d measured bands    6 dB/div    peak = 0 dB", count);
}
static void waterfall(const uint8_t rows[][128], int total, int bands, bool heltec, int bw) {
    int count = bound(total, 0, ROWS);
    if(!count)return;
    int hist[61]={0};
    for(int j=0;j<count;j++)for(int i=0;i<bands;i++)
        hist[bound(rows[(total-1-j)%ROWS][i],0,60)]++;
    int bright=0,dark=60,acc=0;
    for(int i=0;i<=60;i++){
        acc+=hist[i];
        if(acc*100<count*bands*4)bright=i;
        if(acc*100>=count*bands*96){dark=i;break;}
    }
    dark=bound(dark,10,60);bright=bound(bright,0,dark-10);
    int row_h=bound(144/count,3,12);
    txt(10, 83, MED, "Newest at top   %d captures   %d bands", count, bands);
    for (int j = 0; j < count; j++) {
        const uint8_t *r = rows[(total - 1 - j) % ROWS];
        for (int i = 0; i < bands; i++)
            shade(8+i*384/bands,92+j*row_h,384/bands,row_h,
                  (r[i]-bright)*DEPTH/(dark-bright));
    }
    u8g2_DrawFrame(g, 7, 91, 386, 3 * ROWS + 2);
    band_axis(heltec, bw, 251);
    txt(8, 269, SMALL, "%d dB",-dark);
    for (int i = 0; i <= 12; i++)
        shade(60 + i * 10, 257, 10, 11, 36 - i * 3);
    txt(194,269,SMALL,"%d dB    shared contrast range",-bright);
}

static void reset_rf(void) {
    nr = 0;
    nspec = 0;
    rf_at = 0;
    snap_at = 0;
}
static uint32_t panel_crc, panel_writes, panel_skips;
static int panel_page = -1;
static void draw(void) {
    u8g2_ClearBuffer(g);
    u8g2_SetDrawColor(g, 1);
    u8g2_DrawBox(g, 0, 0, 400, 29);
    u8g2_SetDrawColor(g, 0);
    txt(10, 20, MED, (page < 3 || page >= 8) ? "HELTEC  /  MM6108A2" : "XIAO  /  QUECTEL RX");
    txt(349, 20, MED, "%02d/14", page + 1);
    u8g2_SetDrawColor(g, 1);
    txt(10, 61, BIG, "%s", names[page]);
    int64_t now = now_ms();
    if (duolink_active()) {
        txt(12, 125, BIG, "HaLow link test");
        txt(12, 157, MED, "Paired transfer  /  914.500 MHz");
        txt(12, 188, SMALL, "Receiver monitoring resumes after the test.");
    } else if (page >= 9) {
        if (native_state != 0 || !local_rf.time_ms) {
            txt(12, 137, BIG, try_native ? "Starting receiver" : "RF telemetry unavailable");
            txt(12, 175, MED, "Heltec boot status %d", native_state);
            if (!try_native && native_state == -100)
                txt(12, 199, MED, "Hold KEY to retry the receiver.");
        } else if (page == 9) {
            txt(10, 91, MED, "%.6f MHz    %d MHz BW", local_rf.hz / 1e6, local_rf.bw);
            chart(noise_local, local_count, -120, -60, "dBm");
            txt(10, 265, MED, "%d dBm  /  STF %d/s   LTF %d/s   PSDU %d", local_rf.noise,
                local_rf.stf_rate, local_rf.ltf_rate, local_rf.psdu);
        } else if (page == 11) {
            txt(12, 91, SMALL, "RECEIVER-REPORTED NOISE  /  sampled separately");
            txt(12, 124, BIG, "Heltec");
            txt(152, 124, BIG, "%d dBm", local_rf.noise);
            txt(12, 147, MED, "%.3f MHz  /  %d MHz", local_rf.hz / 1e6, local_rf.bw);
            u8g2_DrawHLine(g, 12, 159, 375);
            txt(12, 192, BIG, "Quectel");
            if (rf_at && now - rf_at < 3500) {
                txt(152, 192, BIG, "%d dBm", rfnoise);
                txt(12, 214, MED, "%.3f MHz  /  %d MHz", center / 1e6, width);
                if (center == local_rf.hz && width == local_rf.bw)
                    txt(12, 253, MED, "Heltec minus Quectel   %+d dB", local_rf.noise - rfnoise);
                else
                    txt(12, 253, MED, "Tune both receivers to compare.");
            } else
                txt(152, 192, MED, "Waiting for PC link");
        } else if (!local_rf.capture_ms) {
            txt(12, 140, BIG, "Awaiting a new capture");
            txt(12, 168, MED, "Waiting for a verified 128-sample window.");
        } else if (page == 10) {
            spectral_trace(local_rf.fine, 128, true, local_rf.hz, local_rf.bw);
        } else if (page == 12) {
            waterfall(local_rows, local_rows_count, 128, true, local_rf.bw);
        } else {
            txt(12, 90, MED, "32 signed pairs   /   +/- %d counts", local_rf.scale);
            u8g2_DrawFrame(g, 126, 99, 148, 148);
            u8g2_DrawHLine(g, 126, 173, 148);
            u8g2_DrawVLine(g, 200, 99, 148);
            for (int i = 0; i < N; i += 2)
                u8g2_DrawBox(g, 128 + local_rf.xy[i] * 143 / 255,
                             243 - local_rf.xy[i + 1] * 143 / 255, 2, 2);
            txt(280, 178, MED, "I");
            txt(208, 115, MED, "Q");
        }
    } else if (page == 0 && live) {
        txt(12, 90, SMALL, "FIELD                    SPI ADDRESS         VALUE");
        field(120, "Silicon ID", 0x10054d20, radio.id);
        field(151, "OTP data 4", 0x10054128, radio.otp);
        field(182, "Boot vector", 0x10054020, radio.boot);
        field(213, "Clock control", 0x1005406c, radio.clk);
        txt(12, 251, MED, "%d validated polls  /  %d failed", good, bad);
    } else if (page == 0) {
        txt(12, 135, BIG, "Waiting for Heltec");
        txt(12, 164, MED, "Check 3.3 V, WAKE and carrier wiring.");
    } else if (page == 1) {
        txt(12, 87, MED, "Nine-read SPI poll  / %lld us", radio.latency);
        int max = 1000;
        for (int i = N - nt; i < N; i++)
            if (latency[i] > max)
                max = latency[i];
        chart(latency, nt, 0, ((max + 999) / 1000) * 1000, "us");
    } else if (page == 2) {
        txt(12, 87, MED, "MTIME against ESP timer  /  %d kHz", ticks_khz);
        int hi = 1, lo = 1000000;
        for (int i = N - nt; i < N; i++)
            if (rates[i] >= 0) {
                if (rates[i] > hi)
                    hi = rates[i];
                if (rates[i] < lo)
                    lo = rates[i];
            }
        if (lo > hi)
            lo = 0;
        chart(rates, nt, lo > 1 ? lo - 1 : 0, hi + 1, "kHz");
    } else if (page == 8) {
        txt(12, 87, SMALL, "16 bytes per bank   /   bit 7 at top   /   filled = 1");
        if (live) {
            const char *labels[] = {"Host RAM", "MAC RAM", "Upper PHY", "Lower PHY"};
            for (int bank = 0; bank < 4; bank++) {
                int y = 100 + bank * 42;
                txt(12, y + 15, MED, "%s", labels[bank]);
                txt(12, y + 32, SMALL, "%08lX", (unsigned long)radio_banks[bank]);
                for (int i = 0; i < 16; i++)
                    for (int bit = 0; bit < 8; bit++)
                        if ((radio.memory[bank][i] >> (7 - bit)) & 1)
                            u8g2_DrawBox(g, 132 + 11 * i, y + bit * 4, 9, 3);
                txt(319, y + 17, SMALL, "%d/16 diff", radio.changed[bank]);
            }
        } else
            txt(12, 158, BIG, "Waiting for Heltec");
    } else if (!rf_at) {
        txt(12, 140, BIG, "Waiting for XIAO");
        txt(12, 170, MED, "Open HaLow Duo on the connected PC.");
    } else if (page == 3) {
        txt(12, 87, MED, "%.3f MHz  /  %d MHz BW   %d dBm", center / 1e6, width, rfnoise);
        chart(noise, nr, -125, -55, "dBm");
    } else if (page == 4) {
        txt(12, 88, MED, "Short / long detections per second");
        int top = 1;
        for (int i = N - nr; i < N; i++)
            if (stfs[i] > top)
                top = stfs[i];
        chart(stfs, nr, 0, top, "STF/s");
        txt(12, 266, SMALL, "STF %d/s     LTF %d/s     PSDU count %d", stf_rate, ltf_rate, packets);
    } else if (!nspec) {
        txt(12, 140, BIG, "Awaiting a new capture");
        txt(12, 171, MED, "A stable, changed I/Q ring is required.");
    } else if (page == 5) {
        spectral_trace(spec[(nspec - 1) % ROWS], remote_bands, false, center, width);
    } else if (page == 6) {
        waterfall(spec, nspec, remote_bands, false, width);
    } else {
        txt(12, 87, MED, "32 signed pairs across one capture");
        u8g2_DrawFrame(g, 126, 99, 148, 148);
        u8g2_DrawHLine(g, 126, 173, 148);
        u8g2_DrawVLine(g, 200, 99, 148);
        for (int i = 0; i < N; i += 2) {
            int x = 128 + phase[i] * 143 / 255, y = 243 - phase[i + 1] * 143 / 255;
            u8g2_DrawBox(g, x, y, 2, 2);
        }
        txt(279, 178, MED, "I");
        txt(206, 114, MED, "Q");
        txt(12, 264, SMALL, "Common amplitude scale per capture; phase preserved.");
    }
    u8g2_DrawHLine(g, 8, 275, 384);
    txt(10, 292, SMALL, "Tap: page  Hold: preset");
    if (page == 6 || page == 12) {
        int64_t at = page == 6 ? snap_at : local_rf.capture_ms;
        if (at) txt(215, 292, SMALL, "Last row @ %.1f s uptime", at / 1000.0);
    } else if (page >= 9 && local_rf.time_ms) {
        int64_t at =
            (page == 10 || page == 12 || page == 13) ? local_rf.capture_ms : local_rf.time_ms;
        if (at)
            txt(251, 292, SMALL, "Age %.1f s", (now - at) / 1000.0);
    } else if (page < 3 || page >= 8)
        txt(192, 292, SMALL, "%s  /  poll %d", live ? "SPI OK" : "LINK DOWN", sequence);
    else if (rf_at) {
        int64_t age = now - (page >= 5 && nspec ? snap_at : rf_at);
        txt(177, 292, SMALL, "%s  /  %.1f s old", age > 3500 ? "HELD" : "MEASURED", age / 1000.0);
    }
    if (page == 6 || page == 12) {
        uint32_t crc = esp_rom_crc32_le(0, u8g2_GetBufferPtr(g), u8g2_GetBufferSize(g));
        if (panel_page == page && panel_crc == crc) { panel_skips++; return; }
        panel_crc = crc;
    }
    panel_page = page;
    panel_writes++;
    u8g2_SendBuffer(g);
}
static bool hexbytes(const char *str, uint8_t *dst) {
    if (strlen(str) != N * 2)
        return false;
    for (int i = 0; i < N; i++) {
        unsigned v;
        char pair[3] = {str[2 * i], str[2 * i + 1], 0};
        if (strspn(pair, "0123456789abcdefABCDEF") != 2 || sscanf(pair, "%x", &v) != 1)
            return false;
        dst[i] = v;
    }
    return true;
}
static bool command(char *s) {
    if (duolink_command(s))
        return true;
    int p, h, b, z, st, lt, pc;
    if (!strcmp(s, "clocktrace") || !strcmp(s, "detecttrace")) {
        if (native_state || duolink_active()) puts("TRACEEND unavailable");
        else native_trace(!strcmp(s, "detecttrace"));
        fflush(stdout);
        return false;
    }
    if (!strcmp(s, "fullring") || !strcmp(s, "phyread")) {
        bool full = !strcmp(s, "fullring");
        if (native_state || duolink_active()) puts(full ? "FULLEND unavailable" : "PHYREAD unavailable");
        else if (full) native_full_ring();
        else native_phy_read();
        fflush(stdout);
        return false;
    }
    if (!strcmp(s, "panelstats")) {
        printf("PANEL %d %lu %lu\n", panel_page, (unsigned long)panel_writes, (unsigned long)panel_skips);
        fflush(stdout);
        return false;
    }
    if (!strcmp(s, "rawiq")) {
        printf("RAWIQ %lld %d %d %08lx ", local_rf.capture_ms, local_rf.hz, local_rf.bw,
               (unsigned long)local_rf.capture_crc);
        const uint8_t *bytes = (const uint8_t *)local_rf.raw;
        if (local_rf.capture_ms)
            for (unsigned i = 0; i < sizeof(local_rf.raw); i++)
                printf("%02x", bytes[i]);
        printf(" %lld %u %ld %ld %ld\n",local_rf.stats_at_capture_ms,local_rf.offset_mask,
            (long)local_rf.offset_tags[0],(long)local_rf.offset_tags[1],(long)local_rf.offset_tags[2]);
        fflush(stdout);
        return false;
    }
    if (!strcmp(s, "duover")) {
        puts("DUOVER 2");
    } else if (!strcmp(s, "ringhealth")) {
        native_ring_info();
    } else if (!strcmp(s, "nativeinfo")) {
        printf("NATIVE %d %lld %d %d %d %d %d %d %d %d %d %lld %08lx %d\n", native_state,
               local_rf.time_ms, local_rf.hz, local_rf.bw, local_rf.noise, local_rf.stf,
               local_rf.ltf, local_rf.psdu, local_rf.power, local_rf.stf_rate, local_rf.ltf_rate,
               local_rf.capture_ms, (unsigned long)local_rf.capture_crc, local_rf.scale);
    } else if (!strcmp(s, "nativeiq")) {
        printf("NATIVEIQ %lld %08lx ", local_rf.capture_ms, (unsigned long)local_rf.capture_crc);
        for (int i = 0; i < N; i++)
            printf("%02x", local_rf.bins[i]);
        putchar(' ');
        for (int i = 0; i < N; i++)
            printf("%02x", local_rf.xy[i]);
        putchar(10);
    } else if (sscanf(s, "ntune %d %d", &h, &b) == 2 && !duolink_active() && native_state == 0 &&
               h >= 750000000 && h <= 950000000 && (b == 1 || b == 2)) {
        int status = native_tune(h, b);
        if (status == 0) {
            local_rf.time_ms = 0;
            local_rf.capture_ms = 0;
            local_count = local_rows_count = 0;
            last_local_snap = 0;
        }
        printf("NTUNE %d\n", status);
    } else if (!strcmp(s, "info")) {
        printf("DUO 1 %d %d %d %d %08lx %08lx %08lx %08lx %llu %lld %lld %d %d\n", page, sequence,
               good, bad, (unsigned long)radio.id, (unsigned long)radio.otp,
               (unsigned long)radio.boot, (unsigned long)radio.clk, (unsigned long long)radio.ticks,
               radio.host, radio.latency, ticks_khz, live);
    } else if (!strcmp(s, "banks")) {
        printf("BANKS %d %d", sequence, live);
        for (int k = 0; k < 4; k++) {
            printf(" %08lx:", (unsigned long)radio_banks[k]);
            for (int i = 0; i < 16; i++)
                printf("%02x", radio.memory[k][i]);
        }
        putchar(10);
    } else if (sscanf(s, "view %d", &p) == 1 && p >= 0 && p < PAGES) {
        page = p;
        return true;
    } else if (!strcmp(s, "clear")) {
        reset_rf();
        return true;
    } else if (sscanf(s, "rf %d %d %d %d %d %d", &h, &b, &z, &st, &lt, &pc) == 6 &&
               h >= 750000000 && h <= 950000000 && (b == 1 || b == 2)) {
        if (h != center || b != width)
            reset_rf();
        if (rf_at && now_ms() - rf_at > 3500) {
            push(noise, -99999);
            push(stfs, -99999);
            nr = bound(nr + 1, 0, N);
        }
        center = h;
        width = b;
        rfnoise = z;
        stf_rate = st;
        ltf_rate = lt;
        packets = pc;
        rf_at = now_ms();
        push(noise, z);
        push(stfs, st);
        push(ltfs, lt);
        nr = bound(nr + 1, 0, N);
        return true;
    } else if (!strncmp(s, "iq2 ", 4)) {
        char level[257], xy[129];
        uint8_t decoded[128], points[64];
        if (sscanf(s + 4, "%d %d %256s %128s", &h, &b, level, xy) == 4 && center == h &&
            width == b && strlen(level) == 256 && hexbytes(xy, points)) {
            if (!hexbytes(level + 128, decoded + 64))
                return false;
            level[128] = 0;
            if (!hexbytes(level, decoded))
                return false;
            if (remote_bands != 128)
                nspec = 0;
            remote_bands = 128;
            memcpy(spec[nspec % ROWS], decoded, 128);
            memcpy(phase, points, 64);
            nspec++;
            snap_at = now_ms();
            return true;
        }
    } else if (!strncmp(s, "iq ", 3)) {
        char a[N * 2 + 1], bstr[N * 2 + 1];
        uint8_t level[N], xy[N];
        if (sscanf(s + 3, "%d %d %128s %128s", &h, &b, a, bstr) == 4 && center == h && width == b &&
            hexbytes(a, level) && hexbytes(bstr, xy)) {
            if (remote_bands != 64)
                nspec = 0;
            remote_bands = 64;
            memcpy(spec[nspec % ROWS], level, N);
            memcpy(phase, xy, N);
            last_row[nspec % ROWS] = now_ms();
            nspec++;
            snap_at = now_ms();
            return true;
        }
    } else if (!strcmp(s, "frame")) {
        uint8_t *p = u8g2_GetBufferPtr(g);
        unsigned n = u8g2_GetBufferSize(g);
        printf("FRAME %u ", n);
        for (unsigned i = 0; i < n; i++)
            printf("%02x", p[i]);
        putchar('\n');
    }
    fflush(stdout);
    return false;
}
void app_main(void) {
    if (esp_reset_reason() == ESP_RST_SW && skip_boot == DIAGNOSTIC_BOOT) {
        try_native = false;
        page = 0;
    }
    skip_boot = 0;
    usb_serial_jtag_driver_config_t usb = {.tx_buffer_size = 4096, .rx_buffer_size = 2048};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb));
    radio_init();
    u8g2_st7305_config_t cfg = u8g2_st7305_default_config();
    cfg.mosi_io = 12;
    cfg.sclk_io = 11;
    cfg.dc_io = 5;
    cfg.cs_io = 40;
    cfg.reset_io = 41;
    cfg.rotation = U8G2_R1;
    cfg.tile_buf_height = U8G2_ST7305_TILE_BUF_FULL;
    ESP_ERROR_CHECK(u8g2_st7305_init(&screen, &cfg));
    g = u8g2_st7305_get_u8g2(&screen);
    gpio_config_t key = {
        .pin_bit_mask = 1ULL << 18, .mode = GPIO_MODE_INPUT, .pull_up_en = GPIO_PULLUP_ENABLE};
    ESP_ERROR_CHECK(gpio_config(&key));
    int64_t next = 0, lastpress = 0, frame_at = 0;
    bool down = false, dirty = true;
    char line[640];
    size_t n = 0;
    bool overflow = false;
    for (;;) {
        uint8_t bytes[128];
        int nread = usb_serial_jtag_read_bytes(bytes, sizeof bytes, 0);
        for (int i = 0; i < nread; i++) {
            int c = bytes[i];
            if (c == 10 || c == 13) {
                line[n] = 0;
                if (n && !overflow)
                    dirty = command(line) || dirty;
                n = 0;
                overflow = false;
            } else if (n < sizeof line - 1)
                line[n++] = c;
            else
                overflow = true;
        }
        int64_t now = now_ms();
        duolink_tick();
        if (now >= next && !duolink_active()) {
            radio_info v = {0};
            bool ok =
                native_state == 0 ? native_registers(&v) : native_state == -100 && radio_poll(&v);
            if (try_native && ok) {
                try_native = false;
                native_state = native_boot();
                if (native_state != 0) {
                    printf("HC boot failed %d, entering diagnostics\n", native_state);
                    fflush(stdout);
                    skip_boot = DIAGNOSTIC_BOOT;
                    esp_restart();
                }
                nt = 0;
                live = 0;
            }
            if (native_state == 0 && native_update(&local_rf)) {
                push(noise_local, local_rf.noise);
                local_count = bound(local_count + 1, 0, N);
                if (local_rf.capture_ms && local_rf.capture_ms != last_local_snap) {
                    memcpy(local_rows[local_rows_count++ % ROWS], local_rf.fine, 128);
                    last_local_snap = local_rf.capture_ms;
                }
            }
            sequence++;
            ticks_khz = 0;
            if (ok) {
                good++;
                if (live && v.host > radio.host && v.ticks >= radio.ticks)
                    ticks_khz =
                        (int)llround(1000.0 * (v.ticks - radio.ticks) / (v.host - radio.host));
                for (int k = 0; k < 4; k++)
                    for (int i = 0; i < 16; i++)
                        v.changed[k] += live && radio.memory[k][i] != v.memory[k][i];
                radio = v;
            } else
                bad++;
            push(latency, ok ? v.latency : -99999);
            push(rates, ok && live ? ticks_khz : -99999);
            nt = bound(nt + 1, 0, N);
            live = ok;
            next = now + (ok ? 900 : 2000);
            dirty = true;
        }
        bool pressed = gpio_get_level(18) == 0;
        if (pressed && !down)
            lastpress = now;
        if (!pressed && down && now - lastpress >= 30) {
            if (now - lastpress >= 750 && !try_native && native_state == -100) {
                esp_restart();
            }
            if (now - lastpress >= 750 && native_state == 0 && !duolink_active()) {
                preset_idx = (preset_idx + 1) % 4;
                if (native_tune(presets[preset_idx], 1) == 0) {
                    local_rf.time_ms = local_rf.capture_ms = last_local_snap = 0;
                    local_count = local_rows_count = 0;
                    page = 9;
                }
            } else
                page = (page + 1) % PAGES;
            dirty = true;
        }
        down = pressed;
        if (dirty && now >= frame_at) {
            draw();
            dirty = false;
            frame_at = now + 150;
        }
        vTaskDelay(pdMS_TO_TICKS(10));
    }
}
