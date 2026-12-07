# Workbench bench results

## Paired transfer

- Station: Heltec HT-HC01P on the Waveshare LCD board. Access point: XIAO with the Quectel FGH100M-H.
- Temporary SAE network at 914.500 MHz, 1 MHz bandwidth.
- A random 8,193-byte file crossed the air in both directions. The PC read the received copy from the far board over USB and checked every byte and its SHA-256 digest.

| Direction | Bytes | 128-byte blocks including the final short block | Elapsed | Application goodput | Application retries |
|---|---:|---:|---:|---:|---:|
| Heltec to XIAO | 8,193 | 65 | 3.250 s | 2.52 kB/s | 0 |
| XIAO to Heltec | 8,193 | 65 | 2.172 s | 3.77 kB/s | 0 |

The median round trip for 12 random 24-byte challenges was 47.0 ms and the longest was 78.0 ms, with 0 application retries. File and challenge timings both include the PC, two USB consoles and receiver polling. [Transfer and latency results](../../workbench/data/paired-file-test.json)

## Heltec capture experiment

The Heltec collected telemetry with the XIAO test access point off, with it on at a known center, and after shutdown. During the middle interval the Heltec moved through the centers below. Each accepted snapshot holds 128 complex samples, and its 512 original bytes passed the host CRC check. Counts are distinct snapshots seen by the host in each interval.

| XIAO test AP | Heltec center | Telemetry readings | Captures | Median reported noise | Change in PSDU counter |
|---|---:|---:|---:|---:|---:|
| Before beacon | 914.500 MHz | 11 | 1 | -100 dBm | 0 |
| XIAO beacon | 914.500 MHz | 9 | 1 | -102 dBm | 54 |
| XIAO beacon | 914.250 MHz | 13 | 0 | -76 dBm | 0 |
| XIAO beacon | 914.750 MHz | 13 | 0 | -102 dBm | 1 |
| XIAO beacon | 914.500 MHz | 13 | 0 | -100 dBm | 90 |
| After beacon | 914.500 MHz | 11 | 0 | -102 dBm | 0 |

- The host kept 70 telemetry readings and 2 distinct windows.
- The AP sends modulated beacons. A window can contain other in-band activity, and the tallest FFT bin can move between snapshots.
- This experiment establishes capture readout and allows on/off comparison. A known-offset tone is still needed to calibrate the Heltec frequency axis and verify I/Q lane order and spectral orientation.

[Raw samples and counters](../../workbench/data/beacon-iq-study.json)

The firmware records upper-PHY tags 0x3017, 0x3018 and 0x3019 when the radio firmware supplies them, and saves the statistics timestamp separately from the window timestamp. Values are signed raw counts.

| Tag | Windows containing tag | Minimum | Maximum | Distinct values |
|---|---:|---:|---:|---:|
| 0x3017 | 2 | 167 | 2577 | 2 |
| 0x3018 | 2 | -5570 | 50 | 2 |
| 0x3019 | 2 | 0 | 0 | 1 |

- For both raw windows, the firmware's spectrum routine reproduced all 128 integer-dB bands from an independent numpy FFT.
- In both windows the highest uncorrected FFT bin was DC. Subtracting the complex mean moved the strongest bin to -18 before the beacon and +23 with the beacon on.
- The PHY statistics preceded each accepted window by 18 ms on the ESP clock.
- With two windows and a modulated source, the data cannot assign either bin to a particular packet or convert the tag counts into Hz.

The PHY data-unit counter was a clearer tuning indicator. During the two on-center beacon intervals it advanced by 54 and 90. It advanced by zero and one in the two offset intervals and by zero in both on-center controls.

## Open work

- Step a common reference tone above and below center at both bandwidths and compare its known offset to each tag and the DC-removed FFT peak. Until then the Heltec display uses cycles per sample.
- The detector snapshots support spectral analysis with gaps. Continuous baseband streaming is unverified.

## Test network notes

The test network uses the vendor AP and station interfaces. The XIAO transmitter selects the AP virtual interface. Both radio PHYs are retuned to the test center before the network starts, so the SDK channel state agrees with the preceding SDR session. [Morse Micro soft AP example](https://github.com/MorseMicro/esp-halow/tree/4e9ba9b855926b28c0b622eb70e750bd4cc6bf49/halow/examples/softap) | [Morse Micro WLAN API](https://github.com/MorseMicro/mm-iot-sdk/blob/88606f94a929685144e5fdaf432310820ed2c8e0/framework/morselib/include/mmwlan.h)
