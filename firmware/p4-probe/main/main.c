#include <stdio.h>
#include <string.h>
#include "driver/gpio.h"
#include "sdkconfig.h"
#if CONFIG_IDF_TARGET_ESP32S3
#include "driver/usb_serial_jtag.h"
#else
#include "driver/uart.h"
#endif
#include "esp_err.h"
#include "esp_rom_sys.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#if CONFIG_IDF_TARGET_ESP32S3
enum { SCK = 7, MISO = 8, MOSI = 9, CS = 4, RESET_N = 1, IRQ = 3, BUSY = 5, WAKE = 2 };
#elif CONFIG_IDF_TARGET_ESP32P4
enum { SCK = 2, MISO = 3, MOSI = 6, CS = 53, RESET_N = 23, IRQ = 22, BUSY = 5, WAKE = 4 };
#else
#error Unsupported bench host
#endif


// Low-speed mode-0 GPIO SPI for the pre-firmware identity check.
static uint8_t exchange(uint8_t tx)
{
    uint8_t rx = 0;
    for (unsigned bit = 0; bit < 8; bit++) {
        gpio_set_level(MOSI, (tx & 0x80) != 0);
        esp_rom_delay_us(2);
        rx = (rx << 1) | gpio_get_level(MISO);
        gpio_set_level(SCK, 1);
        esp_rom_delay_us(2);
        gpio_set_level(SCK, 0);
        tx <<= 1;
    }
    return rx;
}

static void start_command(unsigned number, uint32_t arg)
{
    uint8_t msg[6] = {0x40 | number, arg >> 24, arg >> 16, arg >> 8, arg, 0};
    uint8_t crc = 0;
    for (unsigned i = 0; i < 5; i++) {
        crc ^= msg[i];
        for (int j = 0; j < 8; j++) crc = (crc << 1) ^ ((crc & 0x80) ? 0x12 : 0);
    }
    msg[5] = crc | 1;
    gpio_set_level(CS, 0);
    exchange(0xff);
    for (int i = 0; i < 6; i++) exchange(msg[i]);
}

static int command(unsigned number, uint32_t arg, uint8_t reply[48])
{
    start_command(number, arg);
    for (int i = 0; i < 48; i++) reply[i] = exchange(0xff);
    gpio_set_level(CS, 1);
    exchange(0xff);
    // Some controllers see the first R1 zero one bit early (Morse SPI quirk).
    int first = 0;
    while (first < 48 && reply[first] == 0xff) first++;
    if (first < 48 && reply[first] == 0xfe) {
        unsigned carry = 0x80;
        for (int j = 0; j < 48; j++) {
            unsigned next = (reply[j] & 1) << 7;
            reply[j] = carry | (reply[j] >> 1);
            carry = next;
        }
    }
    int i = 1;
    while (i < 48 && reply[i] == 0xff) i++;
    if (i == 48 || reply[i] != 0) {
        printf("CMD%u status %02x, first bytes %02x %02x %02x %02x\n",
               number, i == 48 ? 0xff : reply[i], reply[0], reply[1], reply[2], reply[3]);
        return -1;
    }
    return i + 1;
}

static bool select_window(uint32_t address)
{
    uint8_t r[48];
    const uint8_t window[] = {address >> 16, address >> 24, 2};
    for (int i = 0; i < 3; i++)
        if (command(52, 0x90000000u | ((0x10000u + i) << 9) | window[i], r) < 0)
            return false;
    return true;
}

static uint16_t data_crc(const uint8_t *v, unsigned n)
{
    uint16_t crc = 0;
    for (unsigned i = 0; i < n; i++) {
        crc ^= (uint16_t)v[i] << 8;
        for (int j = 0; j < 8; j++) crc = (crc << 1) ^ ((crc & 0x8000) ? 0x1021 : 0);
    }
    return crc;
}

static bool read_selected(uint32_t address, unsigned n, uint8_t *v)
{
    uint8_t r[48];
    if (!n || n > 24) return false;
    int off = command(53, 0x14000000u | ((address & 0xffffu) << 9) | n, r);
    if (off < 0) return false;
    while (off < 48 && r[off] != 0xfe) off++;
    if (off + n + 2 >= sizeof r) { puts("No data token"); return false; }
    memcpy(v, r + off + 1, n);
    return data_crc(v, n) == (((uint16_t)r[off+n+1] << 8) | r[off+n+2]);
}

static bool read_data(uint32_t address, unsigned n, uint8_t *v)
{
    return select_window(address) && read_selected(address, n, v);
}

// Each bank fits within one aligned 64 KiB SPI window on the MM6108.
static bool dump_phy_bank(uint32_t base, unsigned length)
{
    if (!select_window(base)) return false;
    for (unsigned offset = 0; offset < length; offset += 128) {
        uint8_t line[128], word[4];
        for (unsigned i = 0; i < sizeof line; i += 16)
            if (!read_selected(base + offset + i, 16, line + i)) return false;
        if (!read_selected(base + offset, 4, word) || memcmp(word, line, 4) != 0)
            return false;
        printf("PHY %08lx ", (unsigned long)(base + offset));
        for (unsigned i = 0; i < sizeof line; i++) printf("%02x", line[i]);
        putchar('\n');
        if ((offset % 4096) == 0) vTaskDelay(1);
    }
    return true;
}

static bool show(uint32_t address, const char *label, unsigned n)
{
    uint8_t v[24];
    if (!read_data(address, n, v)) { printf("%s read failed\n",label); return false; }
    printf("%s %08lx", label, (unsigned long)address);
    for (unsigned k=0; k<n; k+=4)
        printf(" %02x%02x%02x%02x",v[k+3],v[k+2],v[k+1],v[k]);
    puts(" CRC16 OK");
    return true;
}

/* Physical load bases from the published MM6108 ELF. Limit inspection to
 * the first 256 bytes per region; the radio is reset before each map. */
static bool sample_regions(void)
{
    const uint32_t bases[] = {0x00100000, 0x80100000, 0x00120000, 0x00150000, 0x80200000,
                              0x001f0000, 0x80300000, 0x00158000, 0x80400000};
    bool all_ok = true;
    for (unsigned region = 0; region < sizeof bases / sizeof bases[0]; region++) {
        uint8_t image[256], word[4];
        bool ok = true;
        for (unsigned i = 0; i < sizeof image; i += 16) {
            if (!read_data(bases[region] + i, 16, image + i)) { ok = false; break; }
        }
        for (unsigned i = 0; ok && i < 16; i += 4)
            ok = read_data(bases[region] + i, 4, word) && memcmp(word, image + i, 4) == 0;
        printf("MAP %08lx %s", (unsigned long)bases[region], ok ? "OK" : "FAIL");
        if (ok) for (unsigned i = 0; i < sizeof image; i++) printf("%02x", image[i]);
        putchar('\n');
        all_ok = all_ok && ok;
    }
    return all_ok;
}

// CMD53 byte-mode write; callers select the fixed bench addresses.
static bool write_word(uint32_t target, const uint8_t word[4])
{
    if (!select_window(target)) return false;
    uint16_t crc = data_crc(word, 4);
    uint8_t response[48];
    start_command(53, 0x94000004u | ((target & 0xffffu) << 9));
    for (int i = 0; i < 8; i++) response[i] = exchange(0xff);
    response[8] = exchange(0xfe);
    for (int i = 0; i < 4; i++) response[9+i] = exchange(word[i]);
    response[13] = exchange(crc >> 8);
    response[14] = exchange(crc);
    for (int i = 15; i < 48; i++) response[i] = exchange(0xff);
    gpio_set_level(CS, 1);
    exchange(0xff);
    unsigned i = 0;
    while (i < 8 && response[i] == 0xff) i++;
    if (i == 8 || response[i] != 0) return false;
    i = 8;
    while (i < 48 && response[i] == 0xff) i++;
    if (i == 48 || (response[i] & 31) != 5) return false;
    while (++i < 48) if (response[i] == 0xff) return true;
    return false;
}

static bool test_ram(void)
{
    const uint32_t base = 0x80100000;
    uint32_t id, manifest;
    uint8_t before[16], expected[16], actual[16];
    if (!read_data(0x10054d20, 4, (uint8_t *)&id) || (id != 0x306 && id != 0x406) ||
        !read_data(0x10054d40, 4, (uint8_t *)&manifest) || manifest != 0 ||
        !read_data(base, sizeof before, before)) return false;

    memcpy(expected, before, sizeof expected);
    for (int i = 4; i < 8; i++) expected[i] ^= 0xff;
    bool accepted = write_word(base + 4, expected + 4);
    bool changed = read_data(base, sizeof actual, actual) &&
                   memcmp(expected, actual, sizeof actual) == 0;
    // A failed acknowledgement can still follow a successful write.
    bool restore_ack = write_word(base + 4, before + 4);
    bool restored = read_data(base, sizeof actual, actual) &&
                    memcmp(before, actual, sizeof actual) == 0;
    printf("RAMTEST 80100004 write_ack=%d challenge_and_neighbors=%d restore_ack=%d restored=%d\n",
           accepted, changed, restore_ack, restored);
    return accepted && changed && restore_ack && restored;
}

static bool reset_bus(void)
{
    uint8_t r[48];
    gpio_set_level(RESET_N, 0);
    vTaskDelay(pdMS_TO_TICKS(60));
    gpio_set_level(RESET_N, 1);
    vTaskDelay(pdMS_TO_TICKS(150));
    for (int i = 0; i < 18; i++) exchange(0xff);
    int status = -1;
    for (int i = 0; i < 3 && status < 0; i++) {
        status = command(63, 0, r);
        if (status < 0) command(0, 0, r);
    }
    return status >= 0;
}

static bool write_verified(uint32_t addr, uint32_t val)
{
    uint32_t readback;
    return write_word(addr, (const uint8_t *)&val) &&
           read_data(addr, 4, (uint8_t *)&readback) && readback == val;
}

static bool test_core(void)
{
    const uint32_t imem = 0x00100000, mailbox = 0x80100000;
    // RV32I: lui t0,0x80100; lw t1,0(t0); xori t1,t1,-1;
    // sw t1,4(t0); jal zero,-12. The loop only touches two SRAM words.
    const uint32_t program[] = {0x801002b7, 0x0002a303, 0xfff34313, 0x0062a223, 0xff5ff06f};
    uint32_t code[5], data[3], id, boot, manifest, clock, reply = 0;
    if (!read_data(0x10054d20, 4, (uint8_t *)&id) || (id != 0x306 && id != 0x406) ||
        !read_data(0x10054020, 4, (uint8_t *)&boot) || boot != imem ||
        !read_data(0x10054d40, 4, (uint8_t *)&manifest) || manifest ||
        !read_data(0x1005406c, 4, (uint8_t *)&clock) || clock != 0xe1 ||
        !read_data(imem, sizeof code, (uint8_t *)code) ||
        !read_data(mailbox, sizeof data, (uint8_t *)data)) return false;
    bool ok = true;
    for (unsigned i = 0; ok && i < 5; i++)
        ok = write_verified(imem + i * 4, program[i]);
    const uint32_t challenge[] = {0x197b5ea3, 0x6d02c8f1};
    ok = ok && write_verified(mailbox, challenge[0]) &&
         write_verified(mailbox+4, 0x55aa1234);
    vTaskDelay(pdMS_TO_TICKS(20));
    ok = ok && read_data(mailbox+4, 4, (uint8_t *)&reply) && reply == 0x55aa1234;
    printf("CORE pretrigger=%08lx ready=%d\n", (unsigned long)reply, ok);
    uint32_t irq = 1;
    ok = ok && write_word(0x02000000, (const uint8_t *)&irq);
    for (unsigned i = 0; ok && i < 2; i++) {
        if (i) ok = write_verified(mailbox, challenge[i]);
        vTaskDelay(pdMS_TO_TICKS(20));
        uint32_t snapshot[3];
        ok = ok && read_data(mailbox, sizeof snapshot, (uint8_t *)snapshot);
        if (ok) {
            printf("CORE input=%08lx output=%08lx guard=%d\n",
                   (unsigned long)snapshot[0], (unsigned long)snapshot[1], snapshot[2] == data[2]);
            ok = snapshot[0] == challenge[i] && snapshot[1] == ~challenge[i] && snapshot[2] == data[2];
        }
    }
    // Return the core to its boot wait before restoring instruction memory.
    bool restored = reset_bus();
    if (restored) {
        for (unsigned i = 0; i < 5; i++) restored &= write_verified(imem + i*4, code[i]);
        for (unsigned i = 0; i < 2; i++) restored &= write_verified(mailbox + i*4, data[i]);
    }
    printf("CORE execution=%d restore=%d\n", ok, restored);
    return ok && restored;
}

static bool probe(const char *mode)
{
    const int pins[] = {CS, SCK, MOSI, WAKE, RESET_N}, levels[] = {1, 0, 1, 1, 0};
    for (int i = 0; i < 5; i++) {
        gpio_set_level(pins[i], levels[i]);
        gpio_set_direction(pins[i], GPIO_MODE_OUTPUT);
    }
    bool connected = reset_bus();
    bool ok = false;
    if (connected) {
        ok = show(0x10054d20, "CHIP_ID", 4) && show(0x10054128, "OTP_DATA4", 4);
        if (ok && strcmp(mode, "diag") == 0) {
            ok &= show(0x10054020, "APPS_BOOT", 4);
            ok &= show(0x1005406c, "CLK_CTRL", 4);
            ok &= show(0x10054d40, "MANIFEST_PTR", 4);
            ok &= show(0x0200bff8, "MTIME_1", 8);
            vTaskDelay(pdMS_TO_TICKS(100));
            ok &= show(0x0200bff8, "MTIME_2", 8);
            ok &= show(0x80100000, "DMEM_HEAD", 16);
            ok &= show(0x10054d20, "ID_CONTROL", 4);
        }
    }
    if (ok && strcmp(mode, "core") == 0) ok = test_core();
    if (ok && strcmp(mode, "ramtest") == 0) ok = test_ram();
    if (ok && strcmp(mode, "map") == 0) ok = sample_regions() && show(0x10054d20, "ID_CONTROL", 4);
    if (ok && strcmp(mode, "phy") == 0)
        ok = dump_phy_bank(0x80300000, 65536) && dump_phy_bank(0x80400000, 32768) &&
             show(0x10054d20, "ID_CONTROL", 4);
    for (int i = 0; i < 5; i++) gpio_set_direction(pins[i], GPIO_MODE_INPUT);
    return ok;
}

void app_main(void)
{
    const gpio_config_t idle = {
        .pin_bit_mask = (1ULL << SCK) | (1ULL << MISO) | (1ULL << MOSI) | (1ULL << CS) |
                        (1ULL << RESET_N) | (1ULL << IRQ) | (1ULL << BUSY) | (1ULL << WAKE),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    ESP_ERROR_CHECK(gpio_config(&idle));
#if CONFIG_IDF_TARGET_ESP32S3
    usb_serial_jtag_driver_config_t usb = USB_SERIAL_JTAG_DRIVER_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb));
#else
    ESP_ERROR_CHECK(uart_driver_install(UART_NUM_0, 256, 0, 0, NULL, 0));
#endif
    puts("HaLow-SDR input-only at boot. Commands: pins, id, diag, map, ramtest, phy, core.");
    char line[32];
    size_t n = 0;
    for (;;) {
        uint8_t ch;
#if CONFIG_IDF_TARGET_ESP32S3
        if (usb_serial_jtag_read_bytes(&ch, 1, portMAX_DELAY) != 1) continue;
#else
        if (uart_read_bytes(UART_NUM_0, &ch, 1, portMAX_DELAY) != 1) continue;
#endif
        if (ch != '\r' && ch != '\n') {
            if (n < sizeof(line) - 1) line[n++] = (char)ch;
            continue;
        }
        line[n] = 0;
        if (strcmp(line, "core") == 0 || strcmp(line, "id") == 0 || strcmp(line, "diag") == 0 ||
            strcmp(line, "map") == 0 || strcmp(line, "ramtest") == 0 || strcmp(line, "phy") == 0) {
            puts(probe(line) ? "ID probe complete" : "ID probe failed");
            fflush(stdout);
        } else if (strcmp(line, "pins") == 0) {
            printf("HALOW-PROBE input-only IRQ=%d BUSY=%d RESET=%d WAKE=%d\n",
                   gpio_get_level(IRQ), gpio_get_level(BUSY), gpio_get_level(RESET_N), gpio_get_level(WAKE));
            fflush(stdout);
        }
        n = 0;
    }
}
