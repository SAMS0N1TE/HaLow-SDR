#include "driver/gpio.h"
#include "driver/usb_serial_jtag.h"
#include "esp_err.h"
#include "esp_rom_sys.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "sdkconfig.h"
#include <stdio.h>
#include <string.h>

enum { SCK = 17, MISO = 2, MOSI = 43, CS = 1, RESET_N = 44, WAKE = 3 };

// Low-speed mode-0 GPIO SPI for the pre-firmware identity check.
static uint8_t exchange(uint8_t tx) {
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

static void start_command(unsigned number, uint32_t arg) {
    uint8_t msg[6] = {0x40 | number, arg >> 24, arg >> 16, arg >> 8, arg, 0};
    uint8_t crc = 0;
    for (unsigned i = 0; i < 5; i++) {
        crc ^= msg[i];
        for (int j = 0; j < 8; j++)
            crc = (crc << 1) ^ ((crc & 0x80) ? 0x12 : 0);
    }
    msg[5] = crc | 1;
    gpio_set_level(CS, 0);
    exchange(0xff);
    for (int i = 0; i < 6; i++)
        exchange(msg[i]);
}

static int command(unsigned number, uint32_t arg, uint8_t reply[48]) {
    start_command(number, arg);
    for (int i = 0; i < 48; i++)
        reply[i] = exchange(0xff);
    gpio_set_level(CS, 1);
    exchange(0xff);
    // Some controllers see the first R1 zero one bit early (Morse SPI quirk).
    int first = 0;
    while (first < 48 && reply[first] == 0xff)
        first++;
    if (first < 48 && reply[first] == 0xfe) {
        unsigned carry = 0x80;
        for (int j = 0; j < 48; j++) {
            unsigned next = (reply[j] & 1) << 7;
            reply[j] = carry | (reply[j] >> 1);
            carry = next;
        }
    }
    int i = 1;
    while (i < 48 && reply[i] == 0xff)
        i++;
    if (i == 48 || reply[i] != 0) {
        printf("CMD%u status %02x, first bytes %02x %02x %02x %02x\n", number,
               i == 48 ? 0xff : reply[i], reply[0], reply[1], reply[2], reply[3]);
        return -1;
    }
    return i + 1;
}

static bool select_window(uint32_t address) {
    uint8_t r[48];
    const uint8_t window[] = {address >> 16, address >> 24, 2};
    for (int i = 0; i < 3; i++)
        if (command(52, 0x90000000u | ((0x10000u + i) << 9) | window[i], r) < 0)
            return false;
    return true;
}

static uint16_t data_crc(const uint8_t *v, unsigned n) {
    uint16_t crc = 0;
    for (unsigned i = 0; i < n; i++) {
        crc ^= (uint16_t)v[i] << 8;
        for (int j = 0; j < 8; j++)
            crc = (crc << 1) ^ ((crc & 0x8000) ? 0x1021 : 0);
    }
    return crc;
}

static bool read_selected(uint32_t address, unsigned n, uint8_t *v) {
    uint8_t r[48];
    if (!n || n > 24)
        return false;
    int off = command(53, 0x14000000u | ((address & 0xffffu) << 9) | n, r);
    if (off < 0)
        return false;
    while (off < 48 && r[off] != 0xfe)
        off++;
    if (off + n + 2 >= sizeof r) {
        puts("No data token");
        return false;
    }
    memcpy(v, r + off + 1, n);
    return data_crc(v, n) == (((uint16_t)r[off + n + 1] << 8) | r[off + n + 2]);
}

static bool read_data(uint32_t address, unsigned n, uint8_t *v) {
    return select_window(address) && read_selected(address, n, v);
}

static bool reset_bus(void) {
    uint8_t r[48];
    gpio_set_level(RESET_N, 0);
    vTaskDelay(pdMS_TO_TICKS(60));
    gpio_set_level(RESET_N, 1);
    vTaskDelay(pdMS_TO_TICKS(150));
    for (int i = 0; i < 18; i++)
        exchange(0xff);
    int status = -1;
    for (int i = 0; i < 3 && status < 0; i++) {
        status = command(63, 0, r);
        if (status < 0)
            command(0, 0, r);
    }
    return status >= 0;
}

#include "esp_timer.h"
#include "radio.h"

const uint32_t radio_banks[4] = {0x80100000, 0x80200000, 0x80300000, 0x80400000};
static bool online;

static void idle_bus(void) {
    const gpio_config_t idle = {
        .pin_bit_mask = (1ULL << SCK) | (1ULL << MISO) | (1ULL << MOSI) | (1ULL << CS) |
                        (1ULL << RESET_N) | (1ULL << WAKE),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
    };
    ESP_ERROR_CHECK(gpio_config(&idle));
}

void radio_init(void) { idle_bus(); }

bool radio_poll(radio_info *v) {
    if (!online) {
        const int pins[] = {CS, SCK, MOSI, WAKE, RESET_N}, levels[] = {1, 0, 1, 1, 0};
        for (int i = 0; i < 5; i++) {
            gpio_set_level(pins[i], levels[i]);
            gpio_set_direction(pins[i], GPIO_MODE_OUTPUT);
        }
        online = reset_bus();
    }
    int64_t start = esp_timer_get_time();
    bool ok = online && read_data(0x10054d20, 4, (uint8_t *)&v->id) && v->id == 0x406 &&
              read_data(0x10054128, 4, (uint8_t *)&v->otp) &&
              read_data(0x10054020, 4, (uint8_t *)&v->boot) &&
              read_data(0x1005406c, 4, (uint8_t *)&v->clk) &&
              read_data(0x0200bff8, 8, (uint8_t *)&v->ticks);
    for (int k = 0; ok && k < 4; k++)
        ok = read_data(radio_banks[k], 16, v->memory[k]);
    v->host = esp_timer_get_time();
    v->latency = v->host - start;
    if (!ok) {
        online = false;
        idle_bus();
    }
    return ok;
}
