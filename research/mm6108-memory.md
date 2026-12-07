# MM6108 memory access on the Quectel and Heltec

Register reads, RAM writes and PHY bank dumps over the wired host interface, before any wireless firmware starts. Both modules are labeled or reported as US915.

## Findings

All measurements used the wired host interface with the cage open. Neither radio was given a wireless firmware image or a board configuration file.

| Register | XIAO / Quectel FGH100M-H | P4 / Heltec HT-HC01P |
| --- | --- | --- |
| Chip ID at 0x10054D20 | 0x00000306 (MM6108A1) | 0x00000406 (MM6108A2) |
| OTP data word 4 at 0x10054128 | 0 | 0 |
| Application boot address at 0x10054020 | 0x00100000 | 0x00100000 |
| Clock control at 0x1005406C | 0xE1 | 0xE1 |
| Manifest pointer at 0x10054D40 | 0 | 0 |

- Each ID repeated across reset and again after accessing another SPI window.
- The 64-bit microsecond timer at 0x0200BFF8 advanced on both units.
- The silicon ID alone cannot select the module's RF front-end configuration.

[Morse silicon IDs](https://github.com/MorseMicro/morse_driver/blob/270da4733cd4dc62e78e897746f98f6dfb3bef80/hw.h) / [MM6108 addresses and memory ranges](https://github.com/MorseMicro/morse_driver/blob/270da4733cd4dc62e78e897746f98f6dfb3bef80/mm6108.c)

Both units acknowledged the RAM write and restore, returned the requested change and preserved all three neighboring words. This establishes writable volatile host data memory. A [two-challenge execution test](mm6108-core.md) then succeeded on both radio revisions.

## Method

Use the [P4 wiring and build instructions](../docs/hardware.md) for the Heltec. For the XIAO, use ESP-IDF 5.4.3 in `firmware/xiao-probe`. The probe runs in ESP32-S3 RAM. Resetting the XIAO returns it to the application in flash. Back up the XIAO's original 8 MiB flash before testing.

~~~sh
idf.py set-target esp32s3
idf.py build
python -m esptool --chip esp32s3 --port <port> --no-stub --after no_reset load_ram build/xiao_halow_probe.bin
~~~

At 115200 baud, send one command per line. Each measurement command resets the **radio**, then releases the host pins when done. These commands capture the state before wireless firmware starts.

| Command | Measurement |
| --- | --- |
| pins | Idle GPIO levels, without resetting the radio |
| id | Silicon ID and OTP data word 4 |
| diag | Boot and clock registers, manifest, two timer readings and the first four host data words |
| map | First 256 bytes at each of nine ELF load bases. Every 16-byte read checks data CRC16. The first four words in each window are also read individually and compared. |
| ramtest | Complement four bytes at 0x80100004 in the vendor's bus-test region, verify them and three adjacent words, then restore and verify the original 16 bytes. Requires a recognized ID and a zero manifest pointer. |
| phy | Extract the upper and lower PHY data banks. Checks every 16-byte read and independently rereads the first word of each 128-byte row. |

From the repository root with pyserial installed, run `python tools/capture_phy.py <port> captures/quectel` for the XIAO, or `python tools/capture_phy.py <port> captures/heltec` for the P4. The tool checks contiguous addresses, expected lengths and matching radio IDs before saving the two banks.

## What changes across radio resets?

Each row shows equal byte positions out of 256 between two consecutive hardware resets with power applied. The final column compares the first capture on each radio. The nine regions have different data on each module. None of the 256-byte blocks exactly matched the corresponding load bytes of the vendor firmware.

| Region | Start | Heltec repeats | Quectel repeats | Across radios |
| --- | --- | ---: | ---: | ---: |
| Host instructions | 0x00100000 | 256 | 254 | 1 |
| Host data | 0x80100000 | 256 | 256 | 1 |
| MAC instructions | 0x00120000 | 256 | 256 | 1 |
| MAC read-only data (ELF section) | 0x00150000 | 256 | 256 | 0 |
| MAC data | 0x80200000 | 256 | 256 | 1 |
| Upper PHY instructions | 0x001F0000 | 256 | 256 | 2 |
| Upper PHY data | 0x80300000 | 256 | 256 | 0 |
| Lower PHY instructions | 0x00158000 | 256 | 255 | 2 |
| Lower PHY data | 0x80400000 | 256 | 255 | 0 |

"Host instructions" is the region [mm6108-core.md](mm6108-core.md) calls the host (application) core.

## Full PHY bank captures

Each run covered 98,304 bytes per module. The table compares captures separated by a radio pin reset while board power remained applied. SPI data CRCs, row addresses, first-word rereads and the final chip-ID check passed on both runs. The raw dumps (binary captures, per-file hashes, register readings and RAM challenge results) are not published.

| Module | Bank start | Bytes per run | Bytes differing across runs |
| --- | --- | ---: | ---: |
| Heltec | 0x80300000 | 65,536 | 0 |
| Heltec | 0x80400000 | 32,768 | 0 |
| Quectel | 0x80300000 | 65,536 | 8 |
| Quectel | 0x80400000 | 32,768 | 7 |

The 8 and 7 differing Quectel bytes are 15 single-bit flips in 786,432 bits, in both directions, at scattered addresses. That reads as SRAM state noise rather than live data. See [capabilities.md](capabilities.md).

## Receiver statistics in the Linux firmware image

The Linux MM6108 firmware is a RISC-V ELF with nine loadable segments. Separately, the file contains 385 statistics definitions across the host (99), MAC (169) and upper PHY (117). The CLI requests current statistics for the selected core and decodes the tagged response with this build-specific dictionary. With pyelftools installed, run `python tools/list_stats.py mm6108.bin` to print it. The inspected image is `rel_mm6108_2_2_2_2026_Sep_23` (2.2.2), SHA-256 `aeacb187816b62c55efc362cde256c02b862613ebf136b96e11e4fa05b3e1b03`. [Firmware image](https://github.com/MorseMicro/morse-firmware/blob/db4b69fd212990c59c5f1712e23060cbb94276ec/firmware/mm6108.bin) / [Statistics format](https://github.com/MorseMicro/morse_cli/blob/f7b9293735e64f4ab99aa9fd75855f7ddbfdcb46/offchip_statistics.h) / [CLI request path](https://github.com/MorseMicro/morse_cli/blob/f7b9293735e64f4ab99aa9fd75855f7ddbfdcb46/stats.c)

Tags in the 2.2.2 image:

| Tag | Firmware field |
| --- | --- |
| 0x3008 | current_rf_freq_hz |
| 0x3018 / 0x3019 | coarse_frequency_offset / final_frequency_offset |
| 0x301C | agc_gain |
| 0x301E | inband_power_dB |
| 0x3031 | ltf_correlator_pwr |
| 0x305E | noise_dbm |
| 0x306B | nb_intrf_detected |
| 0x306D | nb_intrf_peak_freq_khz |
| 0x3070 / 0x3071 | nb_intrf_power_dbm / nb_intrf_bw_hz |

**These tags do not apply to firmware 1.17.9**, the build that the ESP SDK loads (`rel_1_17_9_2026_Apr_20`, older than 2.2.2). In 1.17.9: 0x3008 current_op_bw_mhz, 0x3018 final_frequency_offset, 0x3019 freq_offset_hz, 0x301C fem_state, 0x301E received_pwr, 0x305E tx_num_switches_polar, 0x306B non_wlan_energy_reading, 0x3070 noise_dbm, 0x3071 intrf_overall_presence_ratio. nb_intrf_power_dbm and nb_intrf_bw_hz do not exist there. Decode 1.17.9 telemetry with the 1.17.9 ELF, as in [quectel-live.md](quectel-live.md).

In the 2.2.2 image the interference detector defines a peak offset relative to the local oscillator (kHz), power (dBm) and bandwidth (Hz). The CLI requests upper-PHY statistics with command 0x200E. [Morse command definitions](https://github.com/MorseMicro/morse_cli/blob/f7b9293735e64f4ab99aa9fd75855f7ddbfdcb46/morse_commands.h)

## Limitations

- The dumps on this page are reset-state baselines, taken before wireless firmware runs.
- An I/Q claim requires observation during reception, a sample format and rate, and agreement with a reference signal. That work is in [quectel-detector-ring.md](quectel-detector-ring.md) and [capabilities.md](capabilities.md).
