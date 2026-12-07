# HaLow detector memory and frequency-offset measurements

- The Heltec HT-HC01P can export its complete 1,800-word detector buffer through the LCD board wiring. Workbench command: **Bench tests**, **Save Heltec full I/Q ring**.
- Upper-PHY field **0x3018** is the most useful new measurement. With the XIAO acting as a 914.500 MHz beacon, it tracked the direction of every held-out fine tuning step on the Heltec.

![Measured tuning predictions and buffer changes](../../workbench/data/chip-investigation.png)

## Detuning from the Heltec PHY fields

The XIAO transmitted ordinary 1 MHz HaLow beacons at a fixed center. The Heltec visited different receiver centers in both directions.

- Each visit had a 350 ms settling interval and about 4.5 s of telemetry. The workbench checked the chip's returned center and bandwidth.
- 405 telemetry readings in the first run and 402 in an independent run with intermediate settings.
- The counter below records PHY data units (PSDUs). It accumulates across packets and has no sender identifier.

| Heltec receiver shift from the beacon | PSDU counter increase across repeated visits |
|---|---:|
| 0 kHz | 109 in the first run, 113 in the independent run |
| -20 / +20 kHz | 61 / 64 |
| -40 / +40 kHz | 0 / 0 |
| -10 / +10 kHz, independent run | 70 / 70 |
| -15 / +15 kHz, independent run | 68 / 69 |

Offset estimate:

- Each visit contributed one median of field 0x3018, using only polls where the PSDU counter had advanced since the previous poll.
- A line fit to the 0 and +/-20 kHz visits gives the receiver shift in Hz as about **20.89 times the raw median, minus 4,239**.
- The eight nonzero validation visits used +/-10 and +/-15 kHz. All eight predicted directions matched the commanded shift. Median absolute error was **2.52 kHz** and the largest error was **6.73 kHz**.
- This is a relative, pair-specific measurement at 1 MHz bandwidth. A single packet, another board, another bandwidth or a temperature change can give a different result.
- The experiment used the two board oscillators, with no independent frequency standard.

[First run](../../workbench/data/beacon-offset-run/observations.json) | [Independent run](../../workbench/data/beacon-holdout/observations.json) | [Fit and individual predictions](../../workbench/data/chip-study-validation.json)

The 1.17.9 statistics dictionary names 0x3017 coarse_frequency_offset, 0x3018 final_frequency_offset and 0x3019 freq_offset_hz. The field that predicted the steps was 0x3018. Field 0x3019 stayed at zero. The Heltec FFT axis remains in cycles per sample: a detuning estimate from decoded traffic does not establish the I/Q sample rate.

## How much of a full buffer is fresh

Read path:

- The Heltec firmware reads the detector descriptor, copies 7,200 bytes, checks the descriptor again, rereads every byte, then checks the descriptor a third time. It accepts matching contents and descriptors.
- The PC verifies block offsets, length and CRC32.
- The GUI takes a baseline at the current tuning and waits up to 25 seconds for a changed, stable capture.
- The export includes all 1,800 signed I/Q pairs in memory order, the cursor, both checksums, the device-side read times and the exact changed ranges.
- Equal values can occur in successive samples, so the changed-pair count compares memory contents.

| Measurement across both passive sweeps | Heltec MM6108A2 | Quectel MM6108A1 |
|---|---:|---:|
| Distinct changed buffers within tuning visits | 81 | 369 |
| Median complex pairs differing from the preceding retained image | 375 of 1,800 | 561 of 1,800 |
| Smallest to largest changed-pair count | 32 to 914 | 221 to 1,800 |
| Buffers with all 1,800 pairs different | 0 | 6 |

The two boards used different acquisition checks. The Quectel host used a single-read path with a device checksum and producer-state checks. The Heltec used two byte-identical reads with matching descriptors and took about **162 ms** to verify one accepted image. The counts compare these two capture paths, not RF sensitivity.

- The Heltec yielded four changed images at **926.500 MHz / 1 MHz** in the paired in-band sweep and none at 915 MHz.
- A separate 25-second GUI command timed out at 926.500 MHz. The same command succeeded at 936.100 MHz, where the first **222** complex pairs differed and the remaining **1,578** matched the preceding image.
- Acquisition opportunities depend on detector activity. The short 128-pair view remains available on the LCD.

[Example export](../../workbench/data/Heltec-full-ring-example.json) | [Passive sweep records](../../workbench/data/full-ring-run/observations.json) | [In-band records](../../workbench/data/inband-rings/observations.json)

The passive sweep included 935.700 and 936.100 MHz to check an ambient carrier. The run did not have enough evidence to identify that carrier or calibrate the Heltec FFT axis. Those two settings were receive-only and outside the modules' specified 902 to 928 MHz band. The last 903.500 MHz / 2 MHz in-band visit saved partial results after the XIAO returned an unexpected detector descriptor. The records keep the verified reads up to that point.

[Heltec specifications](https://wiki.heltec.org/docs/devices/wifi-halow/hc01p/) | [Quectel specifications](https://www.quectel.com/product/wi-fi-halow-fgh100m-h/) | [Morse Micro chip brief](https://www.morsemicro.com/resources/product_brief/MM6108-Product-Brief.pdf)

## Can the Quectel correct its FFT frequency axis

Ten distinct CRC-verified detector buffers from an archived known-tone experiment were reprocessed. The HackRF set the transmitter offsets independently.

- The closest statistics sample was between 479 ms before and 133 ms after its ring read.
- The signed FFT error ranged from **-36.8 to +55.4 kHz**.
- Raw 0x3017 and the error were correlated across the ten buffers (Pearson r = -0.83).
- Holding out every buffer with the same commanded offset and bandwidth, fitting on the rest and predicting the held-out error: median absolute error was **17.8 kHz** uncorrected and **19.5 kHz** corrected. An automatic correction would make the median result worse.
- A decisive test would pair each known-tone capture with a same-event statistics record and repeat at both bandwidths.

[Per-tone data with timestamps and source archive digest](../../workbench/data/archived-tone-offsets.json)

## Repeating the measurements

Close the workbench to release both ports. With Python 3.12, numpy and pyserial installed, run from `workbench/`:

```sh
python research_acquire.py offsets run-offsets --lcd <port> --xiao <port>
python research_acquire.py refine run-holdout --lcd <port> --xiao <port>
python research_acquire.py inband run-inband --lcd <port> --xiao <port>
python research_acquire.py rings run-wide --lcd <port> --xiao <port>
```

- Each run creates a new directory, saves observations even if interrupted, and restores the previous receiver settings on normal completion or a handled acquisition failure.
- The offset experiments start the paired XIAO AP. The two ring sweeps are passive.
- The numpy archives keep the original little-endian signed halfwords in Q,I memory order using the project's lane convention. Each observation names its array, tuning, checksum and cursor.
- Independent timing or a reference tone is still needed to verify lane orientation and sample rate on the Heltec.

[Wide sweep arrays](../../workbench/data/full-ring-run/rings-qi-int16.npz) | [In-band arrays](../../workbench/data/inband-rings/rings-qi-int16.npz)

## Waterfall panel writes

- The display keeps each row's pixel shading attached as it scrolls, uses a less regular halftone pattern, and skips a waterfall write when the framebuffer checksum is unchanged.
- The footer shows the device uptime of the last row, so ordinary age updates leave the image alone.
- On each physical waterfall page, eight redraw requests over about 6.5 seconds produced zero redundant panel writes.
- This checks the software write path. Any optical shimmer at a given viewing angle still needs a visual check.

[Panel counters](../../workbench/data/panel-write-test.json)
