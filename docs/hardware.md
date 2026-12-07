# Hardware and setup

## Radios

| Radio | Chip | Host board | Used by |
| --- | --- | --- | --- |
| Heltec HT-HC01P (US915) on the Heltec debug board | MM6108A2 (chip ID 0x406) | Waveshare ESP32-P4-NANO | `firmware/p4-probe` |
| Heltec HT-HC01P (US915) | MM6108A2 | Waveshare ESP32-S3-RLCD-4.2 | `workbench/firmware/lcd` |
| Quectel FGH100M-H (Seeed Wi-Fi HaLow module for XIAO) | MM6108A1 | Seeed XIAO ESP32S3 | `firmware/xiao-*`, `workbench/firmware/xiao` |

A HackRF One is used as an independent receive reference and as a test transmitter. It is optional.

## Heltec HT-HC01P on the ESP32-P4-NANO

- Load the P4 probe firmware with the HaLow card out of the socket.
- Check that `pins` at 115200 baud answers `HALOW-PROBE input-only`.
- Remove USB and all other power before changing the card or jumpers.
- Use the Heltec debug board header labels.
- On the Nano, use the Waveshare pin drawing with USB and power at the top. Header numbers count from the top. Odd numbers are in the left column of each 2x13 block.
- If the board ran other firmware that drives GPIO22, note that GPIO22 is a radio output on this card. The Heltec RESET_N is active low.

| Breakout | P4 | Nano pin | Direction |
| --- | --- | --- | --- |
| 3V3 | 3.3 V | Right 5 | Supply to card |
| GND | Ground | Right 7 | Common return |
| CLK | GPIO2 | Right 11 | P4 to card |
| MISO | GPIO3 | Right 9 | Card to P4 |
| MOSI | GPIO6 | Right 12 | P4 to card |
| CS | GPIO53 | Right 14 | P4 to card, active low |
| RESET | GPIO23 | Left 7 | P4 to card, active low |
| INT | GPIO22 | Left 16 | Card to P4 |
| BUSY | GPIO5 | Left 11 | Card to P4 |
| WAKE | GPIO4 | Left 12 | P4 to card |

- The Heltec carrier takes 3.3 V.
- The V2 high-power card has a different front end and board file. Record the revision, region and antenna before loading a board configuration file (BCF).
- Check the supply budget for your card version before any transmit test.

Links: [Waveshare Nano pin definition](https://docs.waveshare.com/assets/images/ESP32-P4-NANO-details-inter-7d57c8d9e67e7deb6af7fbf47ba97a1a.webp), [Heltec card datasheet, pin table pp. 6 to 8](https://resource.heltec.cn/download/HT-HC01P/Datasheet/HT-HC01P_Rev.1.0.0.pdf), [Heltec debug board](https://heltec.org/project/ht-hc01p-debug-board/), [HT-HC01P](https://heltec.org/project/ht-hc01p/), [HT-HC01P V2](https://heltec.org/project/hc01p-v2/)

## Seeed XIAO ESP32S3 with the FGH100M-H

- Leave the Quectel expansion board plugged into its XIAO.
- Seeed's S3 pin map (ESP32-S3 GPIO): RESET_N 1, WAKE 2, BUSY 5, SCK 7, MOSI 9, MISO 8, CS 4, IRQ 3. This differs from the P4 map.
- Use the BCF that matches the Quectel suffix and region (`bcf_fgh100mhaamd.bin` for the tested US module, from the Seeed SDK).
- If powering the module through breakout pads, follow Seeed's 5 V, 3.3 V and ground instructions.

Links: [Seeed board guide and schematics](https://wiki.seeedstudio.com/getting_started_with_wifi_halow_module_for_xiao/), [Seeed S3 pin configuration](https://github.com/Seeed-Studio/mm-iot-esp32/blob/main/framework/mm_shims/Kconfig)

## Board configuration files

BCF files are vendor files and are not included. Download them and check the hash.

| Vendor directory | File | SHA-256 |
| --- | --- | --- |
| [HT-HC01P](https://resource.heltec.cn/download/HT-HC01P/BCF/driver_1_15_3) | bcf_HC0P.bin | 57c50cb2c1d51187667677b392684285c616ddbf3fe262c3aeece342f446773e |
| [HT-HC01P_V2](https://resource.heltec.cn/download/HT-HC01P_V2/BCF/driver_1_15_3) | bcf_HC01P-V2.bin | cfff9880cae774b60c18cea88ed9d763b6c9d1e06f4a81fa8d1c2936d0a1c161 |

Both are ELF files with a US regulatory section. Check the card markings before loading one.

## P4 probe firmware

Build from `firmware/p4-probe` with ESP-IDF 5.5.4:

```text
idf.py set-target esp32p4
idf.py build
idf.py -p <port> flash monitor
```

The defaults target a rev 3 ESP32-P4. To write only the app over an existing partition layout:

```text
python -m esptool --chip esp32p4 --port <port> --baud 460800 write_flash 0x10000 build/halow_bench.bin
```

Console commands:

- `pins`: reports idle levels of IRQ, BUSY, RESET and WAKE. All eight card signals boot as inputs. Levels float with the socket empty and do not identify a radio.
- `id`: pulses RESET_N, wakes the card and runs low-speed mode 0 SPI. CMD63 enters SPI mode, CMD52 selects the register window, CMD53 reads four-byte words. Every read checks the data CRC16. IRQ and BUSY stay inputs. Driven pins return to input mode before the command completes.

The probe loads no radio firmware or BCF and issues no transmit commands.

## Identity check

Two separately reset probes of an HT-HC01P (US915 label) returned:

- `0x00000406` at chip ID address `0x10054D20`, valid CRC16. Family 0x06, silicon revision 4: MM6108A2.
- `0x00000000` for OTP data word 4 (board type and country) at `0x10054128`, valid CRC. The card carries no factory board selection.

This exercises reset and SPI together. BUSY and IRQ are tested separately by the firmware that loads the radio.

References: [Morse device definitions](https://github.com/MorseMicro/morse_driver/blob/270da4733cd4dc62e78e897746f98f6dfb3bef80/hw.h), [MM6108 registers and OTP](https://github.com/MorseMicro/morse_driver/blob/270da4733cd4dc62e78e897746f98f6dfb3bef80/mm6108.c), [SPI transport](https://github.com/MorseMicro/morse_driver/blob/270da4733cd4dc62e78e897746f98f6dfb3bef80/spi.c)

The XIAO module identity (MM6108A1) and memory reads are in [MM6108 memory](../research/mm6108-memory.md).
