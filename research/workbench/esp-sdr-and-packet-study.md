# Per-packet readings and detector-window selection

- The Heltec and XIAO report radio measurements for a specific received packet. In two independent associations at 914.500 MHz and 1 MHz bandwidth, both receivers returned the exact test bytes, sequence number, RSSI, receiver noise, center frequency and bandwidth for all 128 probes.
- Comparing successive detector snapshots shows how easily retained memory can move the apparent spectral peak.
- These two paths answer different questions. A packet reading has a verified sender and payload. A detector snapshot has an unknown trigger source.

## Which samples belong in the spectrum

ESPARGOS ESP-SDR follows the hardware write cursor and, on the ESP32-C61, reads a completed capture bank. The same idea was tested on the MM6108:

- Compare two detector-memory reads at the same tuning and mark each 32-bit complex word that differs.
- Compute two spectra from the later image. Both use 128-sample Hann windows aligned to memory offset zero, skip the window crossing the cursor, subtract the mean of each window and average linear power before converting to dB.
- One spectrum uses every eligible window. The other uses only windows where every word differs from the baseline.
- Rewritten words can have the same value, so this is a conservative selection rule.

[ESPARGOS ESP-SDR](https://espargos.net/espsdr/) | [Analysis code](../../workbench/compare_ring_spectra.py)

| Observed across two passive sweeps | Heltec HT-HC01P, MM6108A2 | XIAO + Quectel FGH100M-H, MM6108A1 |
|---|---:|---:|
| Changed detector snapshots | 81 | 369 |
| Snapshots with both a fully changed window and a fully unchanged window, and power in both spectra | 80 | 363 |
| Peak moved by more than two of the 128 FFT bins between the two estimates | 77 of 80 | 163 of 363 |

- The examples below are nearest the median peak separation for each board. Each trace is normalized to its own peak.
- The Heltec example was a passive observation outside the module's specified 902 to 928 MHz range. Its horizontal axis is in bins because the sample rate was not yet calibrated.
- The peak shift measures sensitivity to sample selection. Averaging fewer windows also raises spectral variance.

[Per-capture results](../../workbench/data/ring-spectrum-comparison.json)

![Two spectra from the same Heltec capture and two from the same XIAO capture](../../workbench/data/changed-window-spectra.png)

**Bench tests**, **Save Heltec full I/Q ring** exports both spectra, each set of window offsets and the count of fully unchanged windows. In a 936.100 MHz receive-only export, only the first 222 of 1,800 words differed, so only the window at offset zero qualified for the changed-only spectrum. An empty changed-window list means there was not enough contiguous evidence for that estimate. [Example with raw samples](../../workbench/data/heltec-spectra-example.json)

The archived XIAO known-tone data had only one successive stable pair under the same transmitter setting. All 13 eligible windows changed in that pair, so both filters selected identical data. For a commanded -250 kHz tone at 2 MHz bandwidth both estimates peaked at -203.125 kHz. Deciding which estimator tracks a carrier better needs a known tone and a partially overwritten ring in the *same* observation. [Known-tone comparison](../../workbench/data/known-tone-window-test.json)

## Does the cursor identify a new capture

On the XIAO, 16 passive requests per condition were made at 915.000 MHz. Each request polled for up to 450 ms for the cursor to reach a threshold and then stay still across successive polls. Returned data also had to pass length, CRC and before/after producer checks. Distinct and repeated checksums are counted within each condition.

| Bandwidth | Cursor threshold | Distinct stable images including baseline | Repeats | Producer changed during read | Timeout |
|---|---:|---:|---:|---:|---:|
| 1 MHz | 128 | 13 | 2 | 1 | 0 |
| 1 MHz | 1,500 | 0 | 0 | 0 | 16 |
| 2 MHz | 128 | 15 | 0 | 1 | 0 |
| 2 MHz | 1,500 | 4 | 0 | 2 | 10 |

- A stationary cursor returned the same image twice at the lower threshold.
- Raising the threshold lost every 1 MHz opportunity.
- Keep the checksum history and the before/after checks when counting new captures.

[All 64 requests](../../workbench/data/cursor-trigger-study.json)

## How the sample words decode

ESP-SDR reports 10-bit I and 10-bit Q for its Espressif capture path. The signed 16-bit lanes in the MM6108 dumps span the ranges below, and both low bits toggle. Copying the Espressif packing would discard observed information. The ranges describe stored values, which may already include digital gain or scaling. ADC precision and gain encoding remain open. [ESP-SDR sample format](https://espargos.net/espsdr/) | [Counts and bit ranges](../../workbench/data/sample-word-analysis.json)

| Receiver | Changed pairs examined | Q range | I range |
|---|---:|---:|---:|
| Heltec | 26,017 | -1,813 to +1,854 | -1,841 to +1,743 |
| XIAO | 258,164 | -11,463 to +12,382 | -10,280 to +10,281 |

## Measurements attached to real HaLow packets

Espressif's CSI examples use a controlled sender and record receiver metadata alongside channel measurements. The workbench follows the controlled-packet method: **Bench tests**, **Measure per-packet radio readings**.

- The tool brings up the temporary paired network and sends 64 probes in shuffled order, eight each at 8, 32, 64 and 128 bytes per direction.
- Each probe gets one application send attempt. The radios can still perform normal MAC retries.
- The receiver checks the sequence and every random byte. The export records its SHA-256.

[Espressif paired collection](https://github.com/espressif/esp-csi/blob/master/examples/get-started/README.md)

| Receiver | Verified packets across both runs | Reported RSSI | Reported noise |
|---|---:|---:|---:|
| Heltec | 64 of 64 | -4 to 0 dBm | -105 to -100 dBm |
| XIAO | 64 of 64 | -6 to -1 dBm | -94 to -83 dBm |

- The Morse receive callback keeps the payload and the driver metadata from the same packet buffer.
- Every packet reported 914.5 MHz, 1 MHz and traffic identifier 0.
- The driver timestamp and the ESP callback timestamp describe software processing on that board. Independent clocks cannot measure time of flight.
- The near-zero RSSI comes from the boards being close together. The test establishes field availability and packet identity. Sensitivity or absolute power needs controlled attenuation.

[Packet run 1](../../workbench/data/packet-study-1.json) | [Packet run 2](../../workbench/data/packet-study-2.json) | [Morse receive driver](https://github.com/MorseMicro/mm-iot-sdk/blob/88606f94a929685144e5fdaf432310820ed2c8e0/framework/morselib/src/driver/morse_driver/skbq.c)

## Open work

- Packet-linked complex channel estimates per OFDM subcarrier (CSI) are unverified.
- The most useful next SDR test is a repeatable in-band reference tone at several known offsets, with a pre-trigger baseline and a post-trigger image for every trial, at both bandwidths. That data can test peak polarity, Hz per bin and how often changed-window selection improves the frequency estimate. [Espressif CSI reference](https://docs.espressif.com/projects/esp-idf/en/v5.4.2/esp32/api-guides/wifi.html)

## XIAO boot fix and checks

- The XIAO could enter a watchdog reset loop on the return to passive capture. The stack trace placed the timeout in GPIO interrupt service setup at boot. A USB hardware reset restored operation.
- The XIAO firmware masks the external radio interrupt and holds the Quectel in reset before the SDK installs that service. The trace alone cannot show which interrupt first triggered the fault.
- With that change, the pair completed two new associations, verified **another 128 of 128 probes** and transferred a 777-byte file in both directions on both associations. All four received copies matched byte for byte, with zero application retries.
- The XIAO booted and returned PHY readings after two USB hardware resets. The desktop then read four fresh tuning and RF records per board at **915.000 MHz / 1 MHz**.

[Packet and file records](../../workbench/data/restart-validation.json)
