# Live PHY telemetry from the Quectel FGH100M-H

Statistics read from a running MM6108A1 (XIAO ESP32-S3 + Quectel FGH100M-H) in idle mode, tuned with the SDK driver's SET_CHANNEL command. Receive only. [Application](../firmware/xiao-listen/main/listen.c)

![Quectel receiver noise by frequency and HackRF spectrum measured during both runs](quectel-live-telemetry.png)

## Findings

- The radio reports firmware 1.17.9, host library 2.12.3 and BCF API 8.0.0.
- Both runs returned 94 host, 165 MAC and 118 upper-PHY fields in the initial snapshot.
- All 14 SET_CHANNEL commands succeeded, including four quarter-MHz requests.
- On every dwell, the frequency field in the upper-PHY statistics (tag 0x3007) equaled the requested value. This confirms the command, not the synthesizer: 0x3007 echoes the last accepted SET_CHANNEL, a rejected request leaves the previous value, and readback follows any centre from 750 to 950 MHz. RF confirmation with a real carrier is in [capabilities.md](capabilities.md) (E11).

| Run | Commanded centers in dwell order (MHz) | Noise estimate after each dwell (dBm) |
| --- | --- | --- |
| 1 | 914.5, 915.5, 916.5, 915.5, 914.5 | -82, -82, -78, -82, -84 |
| 2 | 914.5, 915.5, 916.5, 915.5, 914.5, 914.25, 914.75, 914.25, 914.75 | -80, -82, -80, -82, -82, -82, -82, -84, -80 |

- In run 2, short-training-field detections rose from 4 to 551, and long-training-field detections from 0 to 5.
- The non-NDP PSDU receive counter stayed at zero.
- The narrowband-detection flag and peak offset both stayed zero in every recorded snapshot. Each snapshot was taken after a one-second dwell, so an event between snapshots could be missed.

## HackRF line near 914.375 MHz

The simultaneous HackRF recordings put a line at 914.37598 MHz in run 1 (LO 915 MHz) and 914.37422 MHz in run 2 (LO 915.3 MHz). Both peaks were about 14 dB above their local spectral baseline using 2.93 kHz FFT bins. A reference-only capture with a 914.7 MHz LO showed a stronger line near 913.751 MHz and no comparable peak at 914.375 MHz.

This line is a HackRF tuning spur, not a signal at the Quectel. LO 915.0 and 915.3 MHz share one mixer LO setting and both put a spur at 914.375 MHz. See [capabilities.md](capabilities.md), E1. The narrowband-detector result therefore does not establish a sensitivity limit. The chart uses receiver-reported dBm for the Quectel and uncalibrated dBFS per bin for the HackRF.

## Firmware-specific decoder

The dictionary comes from the ELF in the firmware submodule pinned by esp-halow. Its upper-PHY instruction and initialized data sections match the loaded MBIN bytes. In this build, tag 0x3007 gives the current channel frequency, 0x306D the narrowband peak offset and 0x3070 the noise estimate. The 2.2.2 Linux image (a newer build) maps 0x3070 to a different statistic. Keep the dictionary with the radio firmware revision. [Matching ELF](https://github.com/MorseMicro/morse-firmware/blob/ea18605f53387281c1029ea9eb8e0de2bda7bae2/firmware/mm6108.bin) / [SDK statistics implementation](https://github.com/MorseMicro/mm-iot-sdk/blob/88606f94a929685144e5fdaf432310820ed2c8e0/framework/morselib/src/driver/driver.c)

To regenerate a telemetry table, extract the evidence ZIP, install pyelftools, then run:

~~~sh
python tools/decode_stats.py /path/to/matching/mm6108.bin second/radio.log
~~~

## Method

The XIAO boots the MM6108A1 into idle mode, sends fixed SET_CHANNEL commands and reads core statistics before shutdown. Neither the app nor the HackRF requested transmission. The radio and the HackRF used independent antennas in an open cage.

1. Check out esp-halow at 4e9ba9b855926b28c0b622eb70e750bd4cc6bf49 and initialize its submodules. Set ESP_HALOW_DIR to the checkout. Use an ESP-IDF 5.5.4 environment.
2. From firmware/xiao-listen, run `idf.py set-target esp32s3` and `idf.py build`. The project includes the XIAO pin map, US domain and Quectel BCF selection. It boots the Morse radio without creating a station or AP. [Vendor board preset](https://github.com/MorseMicro/esp-halow/blob/4e9ba9b855926b28c0b622eb70e750bd4cc6bf49/halow/configs/sdkconfig.defaults.seeed_xiao_esp32s3-seeed_xiao_mm6108)
3. On the tested XIAO, the original partition table pointed the factory app at 0x10000. The test image was written to verified-erased sectors at 0x400000, using a temporary factory partition entry. After the runs, the test sectors were erased and the original partition table restored. The full 8 MiB of flash matched the original backup by digest before and after. Check the flash contents of another XIAO before reusing this layout.

| Input | SHA-256 |
| --- | --- |
| Radio firmware mm6108.mbin | aff63921985784af433ee98463629dccdef39a98cd70025a76f554d3eaa27d3e |
| Dictionary mm6108.bin | b4824f2d0afdf7193c32ef87f0021dade4af3fc0bdc40dc74f6c6f54ac247d40 |
| bcf_fgh100mhaamd.bin | 55089af7d08597a16ddd4002ca4b23f24729aa5bd0f1b75b6e04bc5270d23ba6 |

## Data files

- [quectel-live-evidence.zip](quectel-live-evidence.zip): normalized TLVs, decoded fields, host timing markers, full-band median spectra and a 20 ms complex HackRF excerpt per run. HackRF data are signed interleaved 8-bit I,Q at 6 MS/s. The Quectel supplied firmware telemetry.

## Limitations

- Snapshots after one-second dwells can miss events between them.
- Tags are valid for firmware 1.17.9 only.
- HackRF levels are uncalibrated.
