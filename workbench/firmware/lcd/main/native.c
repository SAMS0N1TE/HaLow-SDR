#include "driver/gpio.h"
#include "driver/spi_master.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "mmhal_wlan.h"
#include "mmhalow.h"
#include "mmwlan.h"
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#define mmdrv_set_channel mmint_mmdrv_set_channel
#include "mmdrv.h"
#define morse_trns_claim mmint_morse_trns_claim
#define morse_trns_release mmint_morse_trns_release
#define morse_trns_read_multi_byte mmint_morse_trns_read_multi_byte
#include "driver/transport/morse_transport.h"

static struct driver_data *transport;
extern volatile uint32_t mmhal_spi_irq_poll_interval;
morse_error_t __real_mmint_morse_trns_start(struct driver_data *);
morse_error_t __wrap_mmint_morse_trns_start(struct driver_data *d) {
    morse_error_t r = __real_mmint_morse_trns_start(d);
    if (r == MORSE_SUCCESS)
        transport = d;
    return r;
}
/* The transport worker checks the device interrupt status at every timeout.
 * An unwired host IRQ must never dispatch a physical ISR. */
void __wrap_mmhal_wlan_register_spi_irq_handler(mmhal_irq_handler_t h) { (void)h; }
void __wrap_mmhal_wlan_set_spi_irq_enabled(bool on) { (void)on; }
esp_err_t __real_spi_bus_add_device(spi_host_device_t, const spi_device_interface_config_t *,
                                    spi_device_handle_t *);
esp_err_t __wrap_spi_bus_add_device(spi_host_device_t bus, const spi_device_interface_config_t *cfg,
                                    spi_device_handle_t *handle) {
    spi_device_interface_config_t copy = *cfg;
    if (bus == SPI2_HOST)
        copy.clock_speed_hz = 1000000;
    return __real_spi_bus_add_device(bus, &copy, handle);
}
int native_tune(uint32_t hz, int bw) { return mmdrv_set_channel(hz, 0, bw, 1, false); }
int native_boot(void) {
    gpio_set_level(3, 1);
    gpio_set_direction(3, GPIO_MODE_OUTPUT);
    mmhal_spi_irq_poll_interval = 10;
    mmhal_init();
    mmwlan_init();
    const struct mmwlan_s1g_channel_list *us =
        mmwlan_lookup_regulatory_domain(get_regulatory_db(), "US");
    /* Network tests use one US operating channel; the passive SDR tuner
     * continues to address the PHY directly. Keep the vendor's channel limits. */
    static struct mmwlan_s1g_channel_list bench_list;
    if(!us)return -1;
    bench_list=*us;
    for(unsigned i=0;i<us->num_channels;i++){
        if(us->channels[i].centre_freq_hz==914500000 && us->channels[i].bw_mhz==1){
            bench_list.channels=us->channels+i;bench_list.num_channels=1;break;
        }
    }
    if (mmwlan_set_channel_list(&bench_list) != MMWLAN_SUCCESS)
        return -1;
    struct mmwlan_boot_args args = MMWLAN_BOOT_ARGS_INIT;
    int r = mmwlan_boot(&args);
    if (!r && transport) {
        mmwlan_set_power_save_mode(MMWLAN_PS_DISABLED);
        mmhalow_print_version_info();
        /* Enable passive medium evaluation, using the same firmware command as the Quectel. */
        uint8_t request[] = {0, 0, 0x1c, 0x81, 1, 0, 0, 0, 0xff, 0xff, 0, 0, 1}, reply[64];
        uint32_t bytes = sizeof reply;
        int result = mmwlan_ate_execute_command(request, sizeof request, reply, &bytes);
        printf("HC medium evaluation %d reply bytes %lu\n", result, (unsigned long)bytes);
        return native_tune(915000000, 1);
    }
    return r ? r : -2;
}
bool native_read(uint32_t addr, unsigned n, void *data) {
    if (!transport)
        return false;
    morse_trns_claim(transport);
    bool ok = morse_trns_read_multi_byte(transport, addr, data, n) == MORSE_SUCCESS;
    morse_trns_release(transport);
    return ok;
}
static int32_t latest_offsets[3];
static unsigned latest_offset_mask;
bool native_stats(int32_t out[7]) {
    const uint16_t tags[] = {0x3007, 0x3008, 0x3070, 0x3013, 0x3014, 0x3016, 0x301e};
    struct mmwlan_morse_stats *s = mmwlan_get_morse_stats(2, false);
    if (!s)
        return false;
    unsigned seen = 0, n = s->len >= 4 ? s->len - 4 : 0;
    latest_offset_mask=0;
    for (unsigned pos = 0; pos + 4 <= n;) {
        uint16_t tag, len;
        memcpy(&tag, s->buf + pos, 2);
        memcpy(&len, s->buf + pos + 2, 2);
        pos += 4;
        if (!len || pos + len > n)
            break;
        if(len==4 && tag>=0x3017 && tag<=0x3019){
            int i=tag-0x3017;
            memcpy(&latest_offsets[i],s->buf+pos,4);
            latest_offset_mask|=1u<<i;
        }
        if (len == 4)
            for (int i = 0; i < 7; i++)
                if (tags[i] == tag) {
                    memcpy(&out[i], s->buf + pos, 4);
                    seen |= 1 << i;
                }
        pos += len;
    }
    mmwlan_free_morse_stats(s);
    return seen == 127;
}
#include "esp_rom_crc.h"
void native_trace(bool detector) {
    /* Timestamp around each SPI transaction. Printing happens after acquisition. */
    enum { LIMIT = 768, MAX_US = 900000, PER_ROW = 12 };
    struct observation { uint32_t begin, end, value[3]; };
    struct observation *rows = malloc(LIMIT * sizeof(*rows));
    uint32_t descriptor[4], check[4];
    const uint32_t engine = 0x10088044;
    const uint32_t addr = detector ? 0x80303530 : engine + 12;
    const char *status = "read-error";
    if (!rows) { puts("TRACEEND no-memory"); return; }
    if (!native_read(engine, sizeof descriptor, descriptor) ||
        descriptor[0] != 0x8030932c || descriptor[1] != 1800) goto done;
    unsigned n = 0;
    int64_t start = esp_timer_get_time();
    while (n < LIMIT && esp_timer_get_time() - start < MAX_US) {
        struct observation *r = &rows[n];
        r->value[1] = r->value[2] = 0;
        r->begin = (uint32_t)(esp_timer_get_time() - start);
        if (!native_read(addr, detector ? 12 : 4, r->value)) goto done;
        r->end = (uint32_t)(esp_timer_get_time() - start);
        n++;
    }
    if (!native_read(engine, sizeof check, check) || memcmp(descriptor, check, 8)) goto done;
    printf("TRACEMETA %s %lld %u %08lx\n", detector ? "detect" : "clock", start, n,
           (unsigned long)esp_rom_crc32_le(0, (const uint8_t *)rows, n * sizeof(*rows)));
    static const char digits[] = "0123456789abcdef";
    for (unsigned i = 0; i < n; i += PER_ROW) {
        unsigned count = n-i < PER_ROW ? n-i : PER_ROW;
        const uint8_t *bytes = (const uint8_t *)&rows[i];
        char line[PER_ROW * sizeof(*rows) * 2 + 1];
        unsigned len = count * sizeof(*rows);
        for (unsigned j = 0; j < len; j++) {
            line[2*j] = digits[bytes[j] >> 4];
            line[2*j+1] = digits[bytes[j] & 15];
        }
        line[2*len] = 0;
        printf("TRACEROW %u %s\n", i, line);
    }
    status = "ok";
done:
    free(rows);
    printf("TRACEEND %s\n", status);
}

void native_phy_read(void) {
    int32_t values[7];
    if (!native_stats(values)) {
        puts("PHYREAD unavailable");
        return;
    }
    printf("PHYREAD %lld %ld %ld %ld %ld %ld %ld %u %ld %ld %ld\n",
           esp_timer_get_time(), (long)values[0], (long)values[1], (long)values[2],
           (long)values[3], (long)values[4], (long)values[5], latest_offset_mask,
           (long)latest_offsets[0], (long)latest_offsets[1], (long)latest_offsets[2]);
}

void native_full_ring(void) {
    enum { WORDS = 1800, BYTES = WORDS * 4, BLOCK = 256 };
    const uint32_t engine = 0x10088044, base = 0x8030932c;
    uint32_t before[4], middle[4], after[4], compare[BLOCK / 4];
    uint8_t *buf = malloc(BYTES);
    int64_t start = esp_timer_get_time();
    const char *result = "busy";
    if (!buf) { puts("FULLEND no-memory"); return; }
    if (!native_read(engine, sizeof before, before) || before[0] != base || before[1] != WORDS ||
        !native_read(base, BYTES, buf) || !native_read(engine, sizeof middle, middle)) {
        result = "read-error";
        goto done;
    }
    if (memcmp(before, middle, sizeof before)) goto done;
    for (unsigned offset = 0; offset < BYTES; offset += BLOCK) {
        unsigned size = BYTES - offset < BLOCK ? BYTES - offset : BLOCK;
        if (!native_read(base + offset, size, compare)) { result = "read-error"; goto done; }
        if (memcmp(buf + offset, compare, size)) goto done;
    }
    if (!native_read(engine, sizeof after, after)) { result = "read-error"; goto done; }
    if (memcmp(before, after, sizeof before)) goto done;
    printf("FULLMETA %lld %lld %lu %08lx\n", start, esp_timer_get_time(),
           (unsigned long)before[3], (unsigned long)esp_rom_crc32_le(0, buf, BYTES));
    for (unsigned offset = 0; offset < BYTES; offset += BLOCK) {
        unsigned size = BYTES - offset < BLOCK ? BYTES - offset : BLOCK;
        char hex[BLOCK * 2 + 1];
        const char digits[] = "0123456789abcdef";
        for (unsigned i = 0; i < size; i++) {
            hex[2*i] = digits[buf[offset+i] >> 4];
            hex[2*i+1] = digits[buf[offset+i] & 15];
        }
        hex[2*size] = 0;
        printf("FULLROW %u %s\n", offset, hex);
    }
    result = "ok";
done:
    free(buf);
    printf("FULLEND %s\n", result);
}
#include "native.h"
#include <math.h>
static uint32_t last_crc;
static bool have_crc;
static int64_t next_capture;
enum { IQ_WORDS = 128, IQ_START = 0 };
static int16_t iq[2 * IQ_WORDS], confirm_iq[2 * IQ_WORDS];
static float real_part[IQ_WORDS], imag_part[IQ_WORDS], window[IQ_WORDS], tw_re[IQ_WORDS / 2],
    tw_im[IQ_WORDS / 2];
static uint8_t rev[IQ_WORDS];
static bool fft_ready;
static void init_fft(void) {
    for (int i = 0; i < IQ_WORDS; i++) {
        unsigned r = 0;
        for (int k = 0; k < 7; k++)
            r = (r << 1) | ((i >> k) & 1);
        rev[i] = r;
        window[i] = 0.5f - 0.5f * cosf(2 * M_PI * i / (IQ_WORDS - 1));
        if (i < IQ_WORDS / 2) {
            tw_re[i] = cosf(2 * M_PI * i / IQ_WORDS);
            tw_im[i] = -sinf(2 * M_PI * i / IQ_WORDS);
        }
    }
    fft_ready = true;
}
static bool spectrum(native_sample *s) {
    float power[64] = {0};
    if (!fft_ready)
        init_fft();
    {
        for (int i = 0; i < IQ_WORDS; i++) {
            unsigned j = 2 * i;
            real_part[rev[i]] = iq[j + 1] * window[i];
            imag_part[rev[i]] = iq[j] * window[i];
        }
        for (int span = 2; span <= IQ_WORDS; span *= 2) {
            int half = span / 2;
            for (int j = 0; j < half; j++) {
                int tw = j * IQ_WORDS / span;
                float wr = tw_re[tw], wi = tw_im[tw];
                for (int a = j; a < IQ_WORDS; a += span) {
                    int b = a + half;
                    float x = real_part[b] * wr - imag_part[b] * wi,
                          y = real_part[b] * wi + imag_part[b] * wr;
                    real_part[b] = real_part[a] - x;
                    imag_part[b] = imag_part[a] - y;
                    real_part[a] += x;
                    imag_part[a] += y;
                }
            }
        }
        for (int i = 0; i < IQ_WORDS; i++)
            power[((i + IQ_WORDS / 2) % IQ_WORDS) / (IQ_WORDS / 64)] +=
                real_part[i] * real_part[i] + imag_part[i] * imag_part[i];
    }
    float peak = 0;
    for (int i = 0; i < 64; i++)
        peak = fmaxf(peak, power[i]);
    if (!(peak > 0))
        return false;
    for (int i = 0; i < 64; i++)
        s->bins[i] = lroundf(fminf(60, -10 * log10f(fmaxf(power[i], peak * 1e-8f) / peak)));
    float fine_power[IQ_WORDS], fine_peak = 0;
    for (int i = 0; i < IQ_WORDS; i++) {
        int k = (i + IQ_WORDS / 2) % IQ_WORDS;
        fine_power[i] = real_part[k] * real_part[k] + imag_part[k] * imag_part[k];
        fine_peak = fmaxf(fine_peak, fine_power[i]);
    }
    for (int i = 0; i < IQ_WORDS; i++)
        s->fine[i] =
            lroundf(fminf(60, -10 * log10f(fmaxf(fine_power[i], fine_peak * 1e-8f) / fine_peak)));
    memcpy(s->raw, iq, sizeof iq);
    int scale = 1;
    int16_t xy[64];
    for (int n = 0; n < 32; n++) {
        unsigned j = 2 * (n * (IQ_WORDS - 1) / 31);
        xy[2 * n] = iq[j + 1];
        xy[2 * n + 1] = iq[j];
        for (int k = 0; k < 2; k++)
            if (abs(xy[2 * n + k]) > scale)
                scale = abs(xy[2 * n + k]);
    }
    s->scale = scale;
    for (int i = 0; i < 64; i++)
        s->xy[i] = lroundf(127.5f + 127.5f * xy[i] / scale);
    return true;
}
static unsigned attempts, unstable, unchanged, read_errors;
static uint32_t observed[4];
void native_ring_info(void) {
    printf("RINGHEALTH %u %u %u %u %08lx %lu %08lx %lu %08lx\n", attempts, unstable, unchanged,
           read_errors, (unsigned long)observed[0], (unsigned long)observed[1],
           (unsigned long)observed[2], (unsigned long)observed[3], (unsigned long)last_crc);
}
static bool read_ring(native_sample *s) {
    /* At 1 MHz SPI the entire 7200-byte ring can change during a single read.
     * Compare two byte-for-byte copies of one contiguous FFT window. Always use
     * the same address for the post-retune baseline and every subsequent CRC. */
    uint32_t before[4], after[4];
    attempts++;
    if (!native_read(0x10088044, sizeof before, before)) {
        read_errors++;
        return false;
    }
    memcpy(observed, before, sizeof observed);
    if (before[0] != 0x8030932c || before[1] != 1800 ||
        !native_read(before[0] + 4 * IQ_START, sizeof iq, iq) ||
        !native_read(before[0] + 4 * IQ_START, sizeof confirm_iq, confirm_iq) ||
        !native_read(0x10088044, sizeof after, after)) {
        read_errors++;
        return false;
    }
    unsigned cursor = after[3] % 1800;
    if (before[0] != after[0] || before[1] != after[1] ||
        (cursor > IQ_START && cursor < IQ_START + IQ_WORDS) || memcmp(iq, confirm_iq, sizeof iq)) {
        unstable++;
        return false;
    }
    uint32_t crc = esp_rom_crc32_le(0, (uint8_t *)iq, sizeof iq);
    bool changed = have_crc && crc != last_crc;
    last_crc = crc;
    have_crc = true;
    if (!changed) {
        unchanged++;
        return false;
    }
    if (!spectrum(s))
        return false;
    s->capture_crc = crc;
    s->capture_ms = esp_timer_get_time() / 1000;
    return true;
}
bool native_registers(radio_info *v) {
    int64_t start = esp_timer_get_time();
    bool ok = native_read(0x10054d20, 4, &v->id) && v->id == 0x406 &&
              native_read(0x10054128, 4, &v->otp) && native_read(0x10054020, 4, &v->boot) &&
              native_read(0x1005406c, 4, &v->clk) && native_read(0x0200bff8, 8, &v->ticks);
    for (int i = 0; ok && i < 4; i++)
        ok = native_read(radio_banks[i], 16, v->memory[i]);
    v->host = esp_timer_get_time();
    v->latency = v->host - start;
    return ok;
}
bool native_update(native_sample *s) {
    int32_t v[7];
    if (!native_stats(v))
        return false;
    int64_t now = esp_timer_get_time() / 1000;
    bool same = s->time_ms && v[0] == s->hz && v[1] == s->bw;
    if (!same) {
        have_crc = false;
        s->capture_ms = 0;
        next_capture = 0;
    }
    int64_t dt = now - s->time_ms;
    s->stf_rate =
        same && dt > 0 && dt < 4000 && v[3] >= s->stf ? (int)((v[3] - s->stf) * 1000LL / dt) : -1;
    s->ltf_rate =
        same && dt > 0 && dt < 4000 && v[4] >= s->ltf ? (int)((v[4] - s->ltf) * 1000LL / dt) : -1;
    s->hz = v[0];
    s->bw = v[1];
    s->noise = v[2];
    s->stf = v[3];
    s->ltf = v[4];
    s->psdu = v[5];
    s->power = v[6];
    s->time_ms = now;
    if (now >= next_capture) {
        next_capture = now + 1850;
        if(read_ring(s)){
            s->offset_mask=latest_offset_mask;
            memcpy(s->offset_tags,latest_offsets,sizeof latest_offsets);
            s->stats_at_capture_ms=now;
        }
    }
    return true;
}
/* Assert CS high while the radio leaves reset, as on this carrier's proven ID probe. */
void __wrap_mmhal_wlan_hard_reset(void) {
    gpio_set_level(1, 1);
    gpio_set_level(44, 0);
    vTaskDelay(pdMS_TO_TICKS(60));
    gpio_set_level(44, 1);
    vTaskDelay(pdMS_TO_TICKS(150));
}
static uint8_t cmd_crc(const uint8_t *buf) {
    uint8_t c = 0;
    for (int j = 0; j < 5; j++) {
        c ^= buf[j];
        for (int i = 0; i < 8; i++)
            c = (c << 1) ^ ((c & 128) ? 0x12 : 0);
    }
    return c | 1;
}
int mmhal_wlan_sdio_startup(void) {
    mmhal_wlan_send_training_seq();
    for (int j = 0; j < 3; j++) {
        uint8_t cmd[] = {0x7f, 0, 0, 0, 0, 0}, resp[16];
        cmd[5] = cmd_crc(cmd);
        mmhal_wlan_spi_cs_assert();
        mmhal_wlan_spi_rw(255);
        mmhal_wlan_spi_write_buf(cmd, 6);
        for (int i = 0; i < 16; i++)
            resp[i] = mmhal_wlan_spi_rw(255);
        mmhal_wlan_spi_cs_deassert();
        mmhal_wlan_spi_rw(255);
        printf("HC START %02x %02x %02x %02x %02x %02x\n", resp[0], resp[1], resp[2], resp[3],
               resp[4], resp[5]);
        for (int i = 1; i < 12; i++)
            if (resp[i] == 0 || (resp[i - 1] == 0xfe && (resp[i] >> 1) == 0))
                return 0;
    }
    return -1;
}
/* Normalize the early R5 response observed on this carrier. Retrieve bytes only
 * through the R5 data field so the SDK can consume the subsequent data token. */
int mmhal_wlan_sdio_cmd(uint8_t index, uint32_t arg, uint32_t *rsp) {
    uint8_t cmd[] = {0x40 | index, arg >> 24, arg >> 16, arg >> 8, arg, 0};
    cmd[5] = cmd_crc(cmd);
    mmhal_wlan_spi_cs_assert();
    int wait = 0;
    while (mmhal_wlan_spi_rw(255) != 255 && ++wait < 100) {
    }
    mmhal_wlan_spi_write_buf(cmd, 6);
    uint8_t a = 255, b = 255, d = 0;
    int n = 0;
    while (n++ < 100 && (a = mmhal_wlan_spi_rw(255)) == 255) {
    }
    b = mmhal_wlan_spi_rw(255);
    if (a == 0xfe) {
        a = (a << 7) | (b >> 1);
        uint8_t tail = mmhal_wlan_spi_rw(255);
        d = (b << 7) | (tail >> 1);
    } else
        d = b;
    mmhal_wlan_spi_cs_deassert();
    if (rsp)
        *rsp = d;
    static unsigned reported;
    if (reported < 18) {
        printf("HC CMD%u r=%02x d=%02x\n", index, a, d);
        reported++;
    }
    return (a == 0 && (index != 53 || d == 0)) ? 0 : MMHAL_SDIO_OTHER_ERROR;
}
struct hc_stream {
    bool shifted;
    uint8_t prev;
};
static uint8_t align_byte(struct hc_stream *s, uint8_t raw) {
    uint8_t value = s->shifted ? (uint8_t)((s->prev << 7) | (raw >> 1)) : raw;
    s->prev = raw;
    return value;
}
static uint16_t hc_crc16(const uint8_t *p, unsigned n) {
    uint16_t crc = 0;
    while (n--) {
        crc ^= (uint16_t)*p++ << 8;
        for (int k = 0; k < 8; k++)
            crc = (crc << 1) ^ ((crc & 0x8000) ? 0x1021 : 0);
    }
    return crc;
}
static bool begin53(uint32_t arg, struct hc_stream *s) {
    uint8_t cmd[] = {0x75, arg >> 24, arg >> 16, arg >> 8, arg, 0};
    cmd[5] = cmd_crc(cmd);
    mmhal_wlan_spi_cs_assert();
    unsigned n = 0;
    while (mmhal_wlan_spi_rw(255) != 255 && ++n < 120) {
    }
    mmhal_wlan_spi_write_buf(cmd, 6);
    uint8_t a, b;
    for (n = 0; n < 120; n++) {
        a = mmhal_wlan_spi_rw(255);
        if (a != 255)
            break;
    }
    s->shifted = a == 0xfe;
    s->prev = a;
    if (s->shifted)
        a = align_byte(s, mmhal_wlan_spi_rw(255));
    b = align_byte(s, mmhal_wlan_spi_rw(255));
    return a == 0 && b == 0;
}
static int end53(bool ok) {
    mmhal_wlan_spi_cs_deassert();
    mmhal_wlan_spi_rw(255);
    return ok ? 0 : MMHAL_SDIO_OTHER_ERROR;
}
int mmhal_wlan_sdio_cmd53_read(const struct mmhal_wlan_sdio_cmd53_read_args *args) {
    struct hc_stream s = {0};
    if (!begin53(args->sdio_arg, &s))
        return end53(false);
    unsigned blocks = args->block_size ? args->transfer_length : 1;
    unsigned size = args->block_size ? args->block_size : args->transfer_length;
    uint8_t *dst = args->data;
    for (unsigned j = 0; j < blocks; j++, dst += size) {
        uint8_t token = 255;
        unsigned tries = 0;
        while (tries++ < 200 && (token = align_byte(&s, mmhal_wlan_spi_rw(255))) != 0xfe) {
        }
        if (token != 0xfe) {
            printf("HC read token %02x\n", token);
            return end53(false);
        }
        mmhal_wlan_spi_read_buf(dst, size);
        for (unsigned i = 0; i < size; i++)
            dst[i] = align_byte(&s, dst[i]);
        uint16_t crc = align_byte(&s, mmhal_wlan_spi_rw(255)) << 8;
        crc |= align_byte(&s, mmhal_wlan_spi_rw(255));
        if (hc_crc16(dst, size) != crc) {
            printf("HC read CRC len %u\n", size);
            return end53(false);
        }
    }
    return end53(true);
}
int mmhal_wlan_sdio_cmd53_write(const struct mmhal_wlan_sdio_cmd53_write_args *args) {
    struct hc_stream s = {0};
    if (!begin53(args->sdio_arg, &s))
        return end53(false);
    unsigned blocks = args->block_size ? args->transfer_length : 1;
    unsigned size = args->block_size ? args->block_size : args->transfer_length;
    const uint8_t *src = args->data;
    for (unsigned j = 0; j < blocks; j++, src += size) {
        unsigned tries = 0;
        while (mmhal_wlan_spi_rw(255) != 255 && ++tries < 200) {
        }
        if (tries >= 200)
            return end53(false);
        mmhal_wlan_spi_rw(255);
        mmhal_wlan_spi_rw(blocks > 1 ? 0xfc : 0xfe);
        mmhal_wlan_spi_write_buf(src, size);
        uint16_t crc = hc_crc16(src, size);
        mmhal_wlan_spi_rw(crc >> 8);
        s.prev = mmhal_wlan_spi_rw(crc);
        uint8_t token = 255;
        for (int k = 0; k < 12; k++) {
            token = align_byte(&s, mmhal_wlan_spi_rw(255));
            if (token != 255)
                break;
        }
        if ((token & 31) != 5) {
            printf("HC write token %02x len %u\n", token, size);
            return end53(false);
        }
    }
    if (blocks > 1)
        mmhal_wlan_spi_rw(0xfd);
    return end53(true);
}
