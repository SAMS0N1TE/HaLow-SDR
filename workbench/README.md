# HaLow receiver workbench

A desktop workbench and firmware for two Wi-Fi HaLow receivers: a Heltec HT-HC01P (MM6108A2) on a Waveshare ESP32-S3-RLCD-4.2 and a Seeed XIAO ESP32S3 with a Quectel FGH100M-H (MM6108A1).

- **XIAO access point.** Start a single-client WPA3 HaLow network from the terminal, or test a Heltec station with 12 bidirectional exchanges. [AP controls and hardware results](../docs/xiao-access-point.md)
- **XIAO tuning range.** The Quectel accepts tested receive centers from 750 to 950 MHz. Passive measurements against a HackRF reference tracked a signal near 944 MHz on eight XIAO tunings. [Frequency range and evidence](../research/workbench/xiao-frequency-range.md)
- **Over-the-air FSK.** Both modules recovered a complete 32-bit word from an independent HackRF transmitter. The XIAO recovered both test words again with their order reversed. [Results, captured I/Q and replay commands](../research/workbench/hackrf-burst-results.md)
- **Non-HaLow demodulation and replay.** Capture a short burst, replay its signed I/Q on the PC, slice two-tone FSK bits, measure OOK pulse widths or decode a complete Fine Offset WH51 soil-sensor recording. [Commands, examples and hardware limits](../research/workbench/non-halow-demod.md)
- **Heltec sample clock.** Direct cursor timing established nominal 1 and 2 MS/s detector captures. The workbench labels fine Heltec spectra in kHz, and the two radios can measure a programmable beacon interval. [Sample clock, measurements and commands](../research/workbench/heltec-sample-clock.md)
- **Background access.** Scripts can read both radios through the running workbench, log events, and request a CRC-checked Heltec detector capture with optional temporary receive tuning. A headless host covers sessions with no desktop window. [Commands and examples](../docs/background-access.md)
- **Per-packet readings and detector windows.** The workbench measures radio readings for individual verified packets and exports separate spectra for all eligible windows and fully changed windows in the Heltec detector memory. [Packet tests, sample packing and cursor results](../research/workbench/esp-sdr-and-packet-study.md)
- **Full detector buffer.** The workbench can export the Heltec's full 1,800-pair detector buffer and identify which ranges changed. A paired beacon test evaluated the Heltec frequency-offset fields on held-out receiver settings. [Results, measurements and capture examples](../research/workbench/chip-investigation.md)
- **Bench tests menu.** Bidirectional HaLow file transfer, a paired latency test, raw Heltec I/Q export and a repeatable beacon experiment. Both spectral LCD pages use 128 measured bands. The waterfall shows recent captures first and labels its shared contrast range. [Bench tools and display controls](../docs/bench-tools.md)
- **Measured results.** File goodput in both directions, twelve latency measurements and a controlled receiver experiment. [Measured results](../research/workbench/bench-results.md) | [Spectrum and waterfall pages captured from the LCD](data/Spectral-LCD-v2.png)

## Hardware

- Heltec HT-HC01P, US915 variant, specified for 902 to 928 MHz. Wired to the header of a Waveshare ESP32-S3-RLCD-4.2 reflective LCD board. [Pin table](../research/workbench/heltec-research.md)
- Seeed XIAO ESP32S3 with the Quectel FGH100M-H HaLow add-on in its own socket.
- Both boards on USB to a PC. The Heltec keeps receiving on the LCD board when the PC application is closed.

## Run the workbench

From `workbench/`, with Python 3.12, numpy and pyserial installed:

```sh
python workbench.py
```

Set the LCD board port and the XIAO port in the top toolbar.

## Operating notes

- **Tune target** selects the Heltec, XIAO or both. A preset applies immediately. For a manual center, enter MHz (the default), kHz or Hz, choose 1 or 2 MHz bandwidth, and press Apply. Read back the accepted setting in the inspector. The Heltec US915 module is specified for 902 to 928 MHz.
- **Plot source** selects which radio provides the noise, detector, spectrum, waterfall, I/Q and survey data. The SPI tab always measures the Heltec link. Both receivers have independent clocks.
- The three-center survey steps the selected receiver or pair through 903.5, 914.5 and 926.5 MHz at 1 MHz bandwidth, about five seconds per center. Choose the target before starting the survey. Applying a tune stops the survey.
- The File menu exports session records as CSV and the selected radio's latest processed I/Q analysis as JSON. New captures contain 128 spectral bands alongside the 64-band compatibility view and 32 scaled I/Q pairs. For original signed Heltec samples, use **Bench tests**, **Save Heltec raw I/Q window**. The desktop keeps the most recent 12,000 session records in memory.
- On the physical **KEY**, tap to advance one page. Hold for 0.75 seconds and release to cycle the standalone Heltec receiver through 903.5, 914.5, 915 and 926.5 MHz. The PC toolbar can select a page directly. The two-radio comparison shows a difference only when center and bandwidth agree and a recent XIAO measurement is available.

| LCD pages (display numbering) | Measurement |
|---|---|
| 01 to 03 | Heltec identity and register readback, SPI poll duration, radio timer against ESP timer |
| 04 to 08 | XIAO noise history, preamble activity, baseband spectrum, capture waterfall, I/Q phase plane |
| 09 | Sixteen directly read bytes in each of four Heltec memory banks, with changed-byte counts |
| 10 to 11 | Standalone Heltec noise and detector readings, then a spectrum from its own capture memory |
| 12 | Paired Heltec and XIAO receiver noise, channel and bandwidth |
| 13 to 14 | Standalone Heltec waterfall and I/Q phase plane |

The XIAO pages receive measurements through the desktop USB bridge. Both radios produce intermittent detector-triggered snapshots. Capture age matters, particularly in a quiet band. Each waterfall row is a newly accepted capture. Vertical spacing counts captures, not elapsed seconds. See [Heltec notes](../research/workbench/heltec-research.md) for evidence and measurement limits.

## Build the firmware

- `workbench/firmware/lcd`: Waveshare ESP32-S3-RLCD-4.2 with the Heltec.
- `workbench/firmware/xiao`: XIAO ESP32S3 with the Quectel. Uses its own `partitions.csv`.

Requirements:

- ESP-IDF 5.5.4.
- [Morse Micro esp-halow](https://github.com/MorseMicro/esp-halow) at commit 4e9ba9b855926b28c0b622eb70e750bd4cc6bf49, with submodules. Set `ESP_HALOW_DIR` to the checkout.
- For the LCD build: [Waveshare ESP32-S3-RLCD-4.2](https://github.com/waveshareteam/ESP32-S3-RLCD-4.2) at commit 9e754fdf431ef4fce21e4e8b19bd4079ba043e86, passed with `-D WAVESHARE_SDK=<path>`.
- The Heltec board configuration file `bcf_HC0P.bin` is not included. Download it from [Heltec driver_1_15_3](https://resource.heltec.cn/download/HT-HC01P/BCF/driver_1_15_3) into `workbench/firmware/lcd`. SHA-256: 57c50cb2c1d51187667677b392684285c616ddbf3fe262c3aeece342f446773e.
- The XIAO uses `bcf_fgh100mhaamd.bin` from the [Seeed mm-iot-esp32 SDK](https://github.com/Seeed-Studio/mm-iot-esp32).

```sh
cd workbench/firmware/lcd
idf.py -D WAVESHARE_SDK=<path> build

cd ../xiao
idf.py build
```

## Recovery

- Back up the full flash of each board before installing:

  ```sh
  python -m esptool --port <port> read_flash 0 ALL backup.bin
  ```

- Boards can enumerate on different ports. Identify each one by MAC with `python -m esptool --port <port> read_mac` and label its backup.
- To restore, close the workbench to release the port and write the full image at offset 0:

  ```sh
  python -m esptool --port <port> write_flash 0 backup.bin
  ```
