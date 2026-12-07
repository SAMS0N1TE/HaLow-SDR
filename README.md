# MM6108-SDR

Research tools for raw radio access on the Morse Micro MM6108 Wi-Fi HaLow (802.11ah) chip. Tested with a Heltec HT-HC01P card and a Quectel FGH100M-H module on ESP32-P4 and ESP32-S3 hosts.

## Features

- Chip identity and OTP reads over SPI before any radio firmware is loaded
- Host, MAC and PHY memory reads on MM6108A1 and MM6108A2
- Custom RV32I code loaded over SPI and run on the radio's application core
- Live host, MAC and upper-PHY statistics during receive-only tuning
- Detector-triggered PHY memory capture: 1,800-word complex baseband snapshots at 1 or 2 MS/s
- Receive tuning from 750 to 950 MHz on the Quectel module
- Offline replay and demodulation of captured bursts: two-tone FSK, OOK pulse timing, Fine Offset WH51 decode
- Two-radio receiver workbench (Python/Tk) with spectrum, waterfall, I/Q, file transfer and latency tests
- WPA3 HaLow access point on the XIAO for link tests
- HackRF One comparisons and captures for every measurement

## Hardware

- Heltec HT-HC01P (MM6108A2), with the Heltec debug board
- Waveshare ESP32-P4-NANO (SPI probe) or Waveshare ESP32-S3-RLCD-4.2 (workbench display board)
- Seeed XIAO ESP32S3 with the Wi-Fi HaLow module for XIAO (Quectel FGH100M-H, MM6108A1)
- Optional: HackRF One as a reference receiver and test transmitter

Wiring, pin maps and BCF files: [docs/hardware.md](docs/hardware.md)

## Layout

| Path | Contents |
| --- | --- |
| `firmware/p4-probe` | ESP32-P4 SPI probe: pin check and chip ID before firmware load |
| `firmware/xiao-probe` | The same probe as a RAM-only ESP32-S3 app for the XIAO |
| `firmware/xiao-listen` | XIAO receive app with optional PHY snapshot capture |
| `firmware/xiao-lab` | XIAO lab console: tuning, stats, memory reads, ring capture |
| `workbench/` | Two-radio workbench, host scripts, LCD and XIAO firmware, measured data |
| `tools/` | Capture, stats decode, console parse and analysis scripts |
| `research/` | Notes, figures and capture archives |
| `docs/` | Hardware setup and workbench guides |

## Install

- ESP-IDF 5.5.4
- Morse Micro [esp-halow](https://github.com/MorseMicro/esp-halow) with submodules, `ESP_HALOW_DIR` set to the checkout
- For the XIAO apps: Seeed [mm-iot-esp32](https://github.com/Seeed-Studio/mm-iot-esp32) for the FGH100M-H BCF
- For the LCD app: Waveshare [ESP32-S3-RLCD-4.2](https://github.com/waveshareteam/ESP32-S3-RLCD-4.2), passed as `-D WAVESHARE_SDK=<path>`
- Host: Python 3.12, numpy, pyserial; pyelftools for the stats tools

Build any firmware folder:

```text
idf.py set-target <esp32p4|esp32s3>
idf.py build
idf.py -p <port> flash monitor
```

Vendor BCF files are not included. See [docs/hardware.md](docs/hardware.md#board-configuration-files).

## Usage

P4 probe console (115200 baud):

```text
pins
id
```

Capture a PHY memory dump from a running probe:

```text
python tools/capture_phy.py <port> captures/heltec
```

Run the workbench:

```text
cd workbench
python workbench.py
```

Host scripts take `--lcd <port>` and `--xiao <port>`, or read `LCD_PORT` and `XIAO_PORT` from the environment.

## Documentation

- [Hardware and setup](docs/hardware.md)
- [Workbench](workbench/README.md), [bench tools](docs/bench-tools.md), [background access](docs/background-access.md), [XIAO access point](docs/xiao-access-point.md)
- [MM6108 memory](research/mm6108-memory.md)
- [Code execution on the radio core](research/mm6108-core.md)
- [Quectel live telemetry](research/quectel-live.md)
- [Detector ring capture](research/quectel-detector-ring.md)
- [Capabilities and corrections](research/capabilities.md)
- [MM6108 command survey](research/mm6108-command-survey.md)
- Workbench results: [XIAO frequency range](research/workbench/xiao-frequency-range.md), [HackRF bursts](research/workbench/hackrf-burst-results.md), [non-HaLow demodulation](research/workbench/non-halow-demod.md), [Heltec sample clock](research/workbench/heltec-sample-clock.md), [chip investigation](research/workbench/chip-investigation.md), [packet study](research/workbench/esp-sdr-and-packet-study.md), [Heltec notes](research/workbench/heltec-research.md), [bench results](research/workbench/bench-results.md)

## Known limitations

- No continuous I/Q stream. Captures are detector-triggered snapshots of PHY memory.
- Snapshot amplitude is uncalibrated. Sample word packing is measured, not documented by the vendor.
- The Heltec US915 card is specified for 902 to 928 MHz. Results outside that range are measured on one module only.
- The 914.375 MHz line seen in early HackRF comparisons is a receiver spur.
- Results come from one HT-HC01P and one FGH100M-H. Other revisions may differ.
- The workbench background-access session files use the Windows `LOCALAPPDATA` directory.

## Credits

- Morse Micro [esp-halow](https://github.com/MorseMicro/esp-halow), [morse_driver](https://github.com/MorseMicro/morse_driver) and [morse_cli](https://github.com/MorseMicro/morse_cli) for the host interface reference
- Seeed Studio [mm-iot-esp32](https://github.com/Seeed-Studio/mm-iot-esp32) for the XIAO pin map and BCF
- Heltec for the HT-HC01P board files
- Waveshare for the ESP32-S3-RLCD-4.2 display driver
- Inspired by [ESP-SDR](https://github.com/ESPARGOS/esp-sdr). No ESP-SDR code is included.

## License

[GPL-3.0](LICENSE). Vendor SDKs and BCF files keep their own licenses and are not distributed here.
