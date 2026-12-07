/* Interactive receive-only bench console for the XIAO ESP32-S3 + Quectel FGH100M-H.
 *
 * Boots the Morse firmware in idle mode (no station, no AP, no scan) and then
 * answers one command per line on the USB-Serial-JTAG console at 115200:
 *
 *   tune <hz> [op_bw] [pri_bw] [pri_idx]  SET_CHANNEL through the SDK driver
 *   stats <core>                          raw TLV statistics (0 host, 1 MAC, 2 UPHY)
 *   statsr <core>                         the same, asking the firmware to reset them
 *   ringwait <ms> <min_cursor>            read the ring after a capture run ends
 *   rd <addr> <bytes>                     read chip memory over SPI (4-byte aligned)
 *   rate <ms>                             sample ring engine registers, the chip
 *                                         timer and detector counters back to back
 *   ring                                  engine registers, timer, counters and the
 *                                         1,800-word ring at 0x8030932C
 *   ate <hex>                             raw firmware command (header included)
 *   shutdown                              mmwlan_shutdown
 *
 * Addresses for the ring are specific to Morse firmware 1.17.9. Nothing in this
 * program asks the radio to transmit; ate commands are sent exactly as given. */
#include <stdio.h>
#include "duolink.h"
#include <stdlib.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "driver/usb_serial_jtag.h"
#include "esp_rom_crc.h"
#include "esp_timer.h"
#include "mmhalow.h"
#include "mmwlan.h"
#define mmdrv_set_channel mmint_mmdrv_set_channel
#include "mmdrv.h"
#define morse_trns_claim mmint_morse_trns_claim
#define morse_trns_release mmint_morse_trns_release
#define morse_trns_read_multi_byte mmint_morse_trns_read_multi_byte
#define morse_trns_read_le32 mmint_morse_trns_read_le32
#define morse_trns_write_le32 mmint_morse_trns_write_le32
#include "driver/transport/morse_transport.h"

static struct driver_data *radio;
morse_error_t __real_mmint_morse_trns_start(struct driver_data *);
morse_error_t __wrap_mmint_morse_trns_start(struct driver_data *d)
{
    morse_error_t status = __real_mmint_morse_trns_start(d);
    if (status == MORSE_SUCCESS) radio = d;
    return status;
}

enum { RING = 0x8030932c, RING_BYTES = 7200, ENGINE = 0x10088044, MTIME = 0x0200bff8,
       COUNTS = 0x80303530, BUF_BYTES = 8192 };
static uint8_t buffer[BUF_BYTES];

static void hexdump(const char *tag, const uint8_t *data, unsigned n)
{
    static const char digits[] = "0123456789abcdef";
    char row[513];
    for (unsigned off = 0; off < n; off += 256) {
        unsigned k = n - off < 256 ? n - off : 256;
        for (unsigned j = 0; j < k; j++) {
            row[2 * j] = digits[data[off + j] >> 4];
            row[2 * j + 1] = digits[data[off + j] & 15];
        }
        row[2 * k] = 0;
        printf("%s %u %s\n", tag, off, row);
    }
    printf("%sCRC %08lx %u\n", tag, (unsigned long)esp_rom_crc32_le(0, data, n), n);
}

static bool read_mem(uint32_t address, void *out, unsigned n)
{
    morse_trns_claim(radio);
    bool ok = morse_trns_read_multi_byte(radio, address, out, n) == MORSE_SUCCESS;
    morse_trns_release(radio);
    return ok;
}

static void cmd_stats(unsigned core, bool reset)
{
    struct mmwlan_morse_stats *s = mmwlan_get_morse_stats(core, reset);
    if (!s) { puts("ERR stats"); return; }
    /* The SDK counts the four-byte status in len, but buf points past it. */
    unsigned n = s->len >= 4 ? s->len - 4 : 0;
    printf("STATS %u %lld %u ", core, esp_timer_get_time(), n);
    for (unsigned i = 0; i < n; i++) printf("%02x", s->buf[i]);
    putchar('\n');
    mmwlan_free_morse_stats(s);
}

struct sample { int64_t t; uint64_t mtime; uint32_t engine[4]; uint32_t counts[4]; };
static struct sample samples[1500];

static void cmd_rate(unsigned ms)
{
    unsigned n = 0;
    int64_t end = esp_timer_get_time() + (int64_t)ms * 1000;
    while (esp_timer_get_time() < end && n < sizeof samples / sizeof samples[0]) {
        struct sample *s = &samples[n];
        morse_trns_claim(radio);
        bool ok = morse_trns_read_multi_byte(radio, ENGINE, (uint8_t *)s->engine, 16) == MORSE_SUCCESS &&
                  morse_trns_read_multi_byte(radio, MTIME, (uint8_t *)&s->mtime, 8) == MORSE_SUCCESS &&
                  morse_trns_read_multi_byte(radio, COUNTS, (uint8_t *)s->counts, 16) == MORSE_SUCCESS;
        morse_trns_release(radio);
        s->t = esp_timer_get_time();
        if (!ok) { puts("ERR rate read"); return; }
        n++;
    }
    for (unsigned i = 0; i < n; i++) {
        const struct sample *s = &samples[i];
        printf("RATE %u %lld %llu %08lx %lu %lx %lu %lu %lu %lu\n", i, s->t, (unsigned long long)s->mtime,
               (unsigned long)s->engine[0], (unsigned long)s->engine[1], (unsigned long)s->engine[2],
               (unsigned long)s->engine[3], (unsigned long)s->counts[0], (unsigned long)s->counts[1],
               (unsigned long)s->counts[2]);
        if ((i & 63) == 63) vTaskDelay(1);
    }
    printf("RATEN %u\n", n);
}

static void cmd_ring(void)
{
    uint32_t before[4], after[4], counts[4], counts_after[4];
    uint64_t mtime0 = 0, mtime1 = 0;
    morse_trns_claim(radio);
    int64_t t0 = esp_timer_get_time();
    bool ok = morse_trns_read_multi_byte(radio, ENGINE, (uint8_t *)before, 16) == MORSE_SUCCESS &&
              morse_trns_read_multi_byte(radio, MTIME, (uint8_t *)&mtime0, 8) == MORSE_SUCCESS &&
              morse_trns_read_multi_byte(radio, COUNTS, (uint8_t *)counts, 16) == MORSE_SUCCESS &&
              morse_trns_read_multi_byte(radio, RING, buffer, RING_BYTES) == MORSE_SUCCESS &&
              morse_trns_read_multi_byte(radio, ENGINE, (uint8_t *)after, 16) == MORSE_SUCCESS &&
              morse_trns_read_multi_byte(radio, MTIME, (uint8_t *)&mtime1, 8) == MORSE_SUCCESS &&
              morse_trns_read_multi_byte(radio, COUNTS, (uint8_t *)counts_after, 16) == MORSE_SUCCESS;
    int64_t t1 = esp_timer_get_time();
    morse_trns_release(radio);
    if (!ok) { puts("ERR ring read"); return; }
    printf("RINGMETA %lld %lld %llu %llu %08lx %lu %lx %lu %lx %lu %lu %lu %lu %lu %lu %lu %lu\n", t0, t1,
           (unsigned long long)mtime0, (unsigned long long)mtime1, (unsigned long)before[0],
           (unsigned long)before[1], (unsigned long)before[2], (unsigned long)before[3],
           (unsigned long)after[2], (unsigned long)after[3], (unsigned long)counts[0],
           (unsigned long)counts[1], (unsigned long)counts[2], (unsigned long)counts[3],
           (unsigned long)counts_after[0], (unsigned long)counts_after[1], (unsigned long)counts_after[2]);
    hexdump("RING", buffer, RING_BYTES);
}

/* Wait for a capture run (cursor above min_cursor) to finish, then read the ring once
 * the cursor has held still for two polls, so the read does not race the producer. */
static void cmd_ringwait(unsigned timeout_ms, unsigned min_cursor)
{
    int64_t end = esp_timer_get_time() + (int64_t)timeout_ms * 1000;
    uint32_t last = 0, engine[4];
    unsigned still = 0, polls = 0;
    bool seen = false;
    while (esp_timer_get_time() < end) {
        if (!read_mem(ENGINE, engine, 16)) { puts("ERR ringwait read"); return; }
        polls++;
        uint32_t cursor = engine[3];
        if (cursor >= min_cursor) seen = true;
        still = cursor == last ? still + 1 : 0;
        last = cursor;
        if (seen && still >= 2) {
            printf("RINGWAIT %u %lu\n", polls, (unsigned long)cursor);
            cmd_ring();
            return;
        }
    }
    printf("RINGWAIT_TIMEOUT %u %lu\n", polls, (unsigned long)last);
}

static void cmd_ate(const char *hex)
{
    static uint8_t command[512], response[1024];
    unsigned n = 0;
    while (hex[0] && hex[1] && n < sizeof command) {
        char pair[3] = {hex[0], hex[1], 0};
        command[n++] = (uint8_t)strtoul(pair, NULL, 16);
        hex += 2;
    }
    uint32_t response_len = sizeof response;
    enum mmwlan_status status = mmwlan_ate_execute_command(command, n, response, &response_len);
    printf("ATE status=%d len=%lu ", status, (unsigned long)response_len);
    for (unsigned i = 0; i < response_len && i < sizeof response; i++) printf("%02x", response[i]);
    putchar('\n');
}

static void handle(char *line)
{

    if(duolink_active()){puts("ERR link active");return;}
    char *argv[6] = {0};
    int argc = 0;
    for (char *tok = strtok(line, " "); tok && argc < 6; tok = strtok(NULL, " ")) argv[argc++] = tok;
    if (!argc) return;
    if (!strcmp(argv[0], "tune") && argc >= 2) {
        uint32_t hz = strtoul(argv[1], NULL, 0);
        uint8_t op = argc > 2 ? atoi(argv[2]) : 1, pri = argc > 3 ? atoi(argv[3]) : 1;
        uint8_t idx = argc > 4 ? atoi(argv[4]) : 0;
        int status = mmdrv_set_channel(hz, idx, op, pri, false);
        printf("TUNE %lu %u %u %u %d %lld\n", (unsigned long)hz, op, pri, idx, status, esp_timer_get_time());
    } else if (!strcmp(argv[0], "stats") && argc == 2) {
        cmd_stats(atoi(argv[1]), false);
    } else if (!strcmp(argv[0], "statsr") && argc == 2) {
        cmd_stats(atoi(argv[1]), true);
    } else if (!strcmp(argv[0], "ringwait") && argc == 3) {
        cmd_ringwait(atoi(argv[1]), atoi(argv[2]));
    } else if (!strcmp(argv[0], "rd") && argc == 3) {
        uint32_t address = strtoul(argv[1], NULL, 0), n = strtoul(argv[2], NULL, 0);
        if ((address & 3) || (n & 3) || !n || n > BUF_BYTES) { puts("ERR rd args"); return; }
        if (!read_mem(address, buffer, n)) { puts("ERR rd"); return; }
        printf("RD %08lx %lu %lld\n", (unsigned long)address, (unsigned long)n, esp_timer_get_time());
        hexdump("MEM", buffer, n);
    } else if (!strcmp(argv[0], "rate") && argc == 2) {
        cmd_rate(atoi(argv[1]));
    } else if (!strcmp(argv[0], "ring")) {
        cmd_ring();
    } else if (!strcmp(argv[0], "ate") && argc == 2) {
        cmd_ate(argv[1]);
    } else if (!strcmp(argv[0], "shutdown")) {
        printf("SHUTDOWN %d\n", mmwlan_shutdown());
    } else {
        printf("ERR unknown %s\n", argv[0]);
    }
}

void app_main(void)
{
    // A CPU-only restart can leave the separately powered radio asserting IRQ.
    // Quiesce that pin before the SDK installs the shared GPIO ISR service.
    ESP_ERROR_CHECK(gpio_intr_disable(CONFIG_MM_SPI_IRQ));
    ESP_ERROR_CHECK(gpio_set_intr_type(CONFIG_MM_SPI_IRQ, GPIO_INTR_DISABLE));
    ESP_ERROR_CHECK(gpio_set_level(CONFIG_MM_RESET_N, 0));
    ESP_ERROR_CHECK(gpio_set_direction(CONFIG_MM_RESET_N, GPIO_MODE_OUTPUT));
    usb_serial_jtag_driver_config_t usb = USB_SERIAL_JTAG_DRIVER_CONFIG_DEFAULT();
    usb.rx_buffer_size = 1024;
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb));
    vTaskDelay(pdMS_TO_TICKS(2500));
    mmhal_init();
    mmwlan_init();
    const struct mmwlan_s1g_channel_list *channels =
        mmwlan_lookup_regulatory_domain(get_regulatory_db(), "US");
    if (!channels || mmwlan_set_channel_list(channels) != MMWLAN_SUCCESS) {
        puts("CHANNEL_LIST_FAILED");
        return;
    }
    struct mmwlan_boot_args boot = MMWLAN_BOOT_ARGS_INIT;
    int status = mmwlan_boot(&boot);
    printf("IDLE_BOOT %d driver=%d\n", status, radio != NULL);
    if (status != MMWLAN_SUCCESS || !radio) return;
    mmhalow_print_version_info();
    mmwlan_set_power_save_mode(MMWLAN_PS_DISABLED);
    puts("LAB_READY");
    fflush(stdout);
    static char line[1100];
    size_t n = 0;
    for (;;) {
        uint8_t ch;
        duolink_tick();
        if (usb_serial_jtag_read_bytes(&ch, 1, pdMS_TO_TICKS(400)) != 1) continue;
        if (ch != '\r' && ch != '\n') {
            if (n < sizeof line - 1) line[n++] = (char)ch;
            continue;
        }
        line[n] = 0;
        if (n && !duolink_command(line)) {
            handle(line);
            puts("DONE");
            fflush(stdout);
        }
        n = 0;
    }
}
