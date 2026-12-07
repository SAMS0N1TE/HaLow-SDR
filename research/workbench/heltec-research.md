# Heltec HT-HC01P on the Waveshare ESP32-S3-RLCD-4.2

Related notes:

- [Full-ring and frequency-offset investigation](chip-investigation.md): complete detector buffers and field 0x3018 against independent receiver tuning steps.
- [Paired transfer and controlled I/Q experiment](bench-results.md): file transfer in both directions, raw capture windows and three upper-PHY fields.
- [Bench tools](../../docs/bench-tools.md) | [Raw I/Q example](../../workbench/data/Heltec-raw-example.json): full signed capture windows and 128-bin spectral displays.

The measurements below cover the first display firmware, with 64-band spectra.

## Summary

The US915 HT-HC01P runs a complete Morse receive firmware on the ESP32-S3 LCD board over header wires. It tunes, returns independent upper-PHY statistics, and keeps measuring with the XIAO serial bridge closed.

| Board | Result |
|---|---|
| Heltec HT-HC01P on the LCD board | MM6108A2, silicon ID 0x406, OTP data word 4 read as zero. Morse 1.17.9, morselib 2.12.3, BCF API 12.1.0, board description mf08551. |
| XIAO ESP32S3 + Quectel FGH100M-H | Independent receiver. Supplies upper-PHY counters, receiver noise, narrowband reports and intermittent complex baseband snapshots over USB. |

- The original and V2 Heltec cards have separate board configuration files.
- This card boots with Heltec's original **bcf_HC0P.bin**, SHA-256 57c50cb2c1d51187667677b392684285c616ddbf3fe262c3aeece342f446773e.
- Heltec lists the US card for 902 to 928 MHz and 1, 2, 4 and 8 MHz operating bandwidths. The workbench uses 1 and 2 MHz.

[Heltec hardware, schematic and both BCF downloads](https://wiki.heltec.org/docs/devices/wifi-halow/hc01p/)

## Wiring

| ESP32-S3 GPIO | Heltec signal |
|---|---|
| 17 | SPI clock |
| 2 | MISO |
| 43 | MOSI |
| 1 | Chip select |
| 44 | Active-low reset |
| 3 | Wake, held high |

- The SPI layer keeps chip select asserted through each CMD53 command and data transfer, checks the read-block CRC16 and handles a one-bit-early response.
- The host runs SPI at 1 MHz and polls device interrupt status every 10 ms. IRQ and BUSY are not wired.
- These connections carry receiver commands and bulk memory reads without a microSD breakout.
- The radio timer measured 1000 kHz against the ESP timer.

[Morse transport implementation](https://github.com/MorseMicro/mm-iot-sdk/blob/88606f94a929685144e5fdaf432310820ed2c8e0/framework/morselib/src/driver/transport/sdio.c) | [Boot and firmware readback](../../workbench/data/Heltec-boot.txt)

## Paired receiver observations

- Both devices acknowledged each tuning request. One Heltec USB read needed a retry.
- All 40 paired records have distinct, increasing Heltec sample timestamps. A zero ring timestamp means no accepted capture for that setting, even if the checksum field still holds an earlier value.
- The host read back center, bandwidth, noise estimate and cumulative detection counters from each radio. Each row summarizes eight sequential pairs.
- Noise values depend on the input, front end and proprietary estimator. They cannot rank receiver sensitivity without a controlled common input.

| Center MHz | BW MHz | Paired reads | Heltec noise dBm | XIAO noise dBm |
|---:|---:|---:|---:|---:|
| 903.5 | 1 | 8 | -96 | -91 to -78 |
| 914.5 | 1 | 8 | -98 | -92 |
| 915 | 2 | 8 | -94 | -86 |
| 926.5 | 1 | 8 | -100 | -90 |
| 915 | 1 | 8 | -102 | -92 |

STF and LTF count short and long training field detections. Their rates use differences between device readings and elapsed time. A detection alone identifies neither a sender nor a decoded packet. PSDU is a cumulative PHY counter. The receiver comparison uses device-reported noise from recent readings on matching channels. [40 timestamped pairs](../../workbench/data/paired-receivers.csv)

## What the capture visuals mean

Heltec:

- The integration session accepted **10 changed Heltec windows**. Each has 64 spectral bands and 32 signed-pair display positions from a 128-word window. One accepted memory checksum was d5573508.
- All 14 screens were read back from the LCD framebuffer.
- The Heltec FFT routine matched numpy on a generated complex tone in all 64 rounded display bands.
- A known-frequency stimulus is still needed to verify spectral orientation, sample rate and per-capture frequency error on the Heltec.
- The Heltec uses a smaller, twice-read contiguous window because a full read often overlaps a detector update on this wiring.

Quectel:

- The integration run accepted **7 changed full-ring captures**.
- Controlled tests on that board identified I in the high halfword, Q in the low halfword, and 1 or 2 MS/s at the matching bandwidth. [Capabilities](../capabilities.md)
- The firmware can add a per-capture frequency shift. Its 1,800-sample snapshots are separated by gaps.
- Desktop processing averages seven 256-point Hann periodograms and groups them into 64 bands.

Display:

- Spectra show dB relative to the peak in each accepted capture. The Heltec horizontal scale is in cycles per sample pending a board-specific reference.
- Each phase plot uses a common I/Q scale within that capture.
- Neither spectrum is calibrated in dBm per bin.
- The waterfall time axis advances once per accepted capture.

[Integration records](../../workbench/data/duo-session.json) | [Display framebuffers](../../workbench/data/LCD-pages.png)

## Open work

- Feed both receivers a known common in-band signal at several levels, then compare measured offsets and detector response at 1 and 2 MHz.
