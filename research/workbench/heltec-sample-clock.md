# Heltec detector sample clock and paired beacon timing

On the HT-HC01P (MM6108A2), during steady capture the detector writes one complex I/Q word per microsecond at **1 MHz receive bandwidth** and two per microsecond at **2 MHz**. That gives the nominal scales below for the 128-point FFT. The desktop spectrum and waterfall show the Heltec frequency offset in kHz for 128-bin captures. Full-ring and raw-window exports include the nominal sample rate and bin spacing.

| Receive bandwidth | Nominal complex samples/s | Sample interval | FFT bin spacing | Time spanned by 128 consecutive samples |
|---|---:|---:|---:|---:|
| 1 MHz | 1,000,000 | 1 us | 7.8125 kHz | 128 us of acquisition |
| 2 MHz | 2,000,000 | 0.5 us | 15.625 kHz | 64 us of acquisition |

![Measured Heltec cursor advances and detector intervals](../../workbench/data/receiver-clock/clock-and-beacons.png)

## How the clock was measured

- The ESP32 checks the 1,800-word detector descriptor, timestamps immediately before and after each SPI read of the producer cursor, and buffers the results before writing to USB.
- The host checks row order, byte count, time ordering and CRC32. Each producer word holds a pair of signed 16-bit lanes.
- The rate is the change in cursor divided by elapsed ESP timer time. The PC clock and USB transfer time do not enter it.

[Firmware](../../workbench/firmware/lcd/main/native.c) | [Example clock trace](../../workbench/data/receiver-clock/heltec-clock.json)

The analysis finds strictly increasing cursor runs, then takes the longest steady section per run. A section needs:

- at least four consecutive positive increments,
- SPI read durations within 15% of the trace median,
- a fastest-to-slowest increment rate ratio of at most 1.025.

These rules use no target sample rate. The retained sections spanned 2.14 to 3.75 ms. The figure uses the section nearest the repeat-run median at each bandwidth. [Analysis code](../../workbench/analyze_receiver_clock.py)

| Setting | First run: sections, median MS/s | Independent run: sections, median MS/s | Range of section estimates, both runs |
|---|---:|---:|---:|
| 1 MHz | 20, 1.00000 | 24, 1.00000 | 0.99627 to 1.00047 MS/s |
| 2 MHz | 10, 2.00000 | 23, 1.99963 | 1.99160 to 2.00037 MS/s |

- All qualifying sections occurred with the XIAO beacon running.
- Some cursor ramps slowed near the end. Other traces held a constant cursor or advanced intermittently.
- Applying the steady rate to a whole 1,800-word dump needs evidence that the words came from one uninterrupted acquisition.
- These measurements establish the nominal detector-memory rate on the Heltec. Oscillator accuracy in ppm, calibrated RF power and continuous streaming remain open.
- The ambient-signal retune gave about 7.95 kHz/bin at 1 MHz, assuming two peaks belonged to the same signal.

[Spectral cross-check](../../docs/background-access.md) | [First timing analysis](../../workbench/data/clock-and-beacon/timing-analysis.json) | [Independent timing analysis](../../workbench/data/clock-repeat/timing-analysis.json)

## Measuring an identifiable change from the second board

- The XIAO hosted its normal HaLow AP on 914.500 MHz. The host firmware can select the beacon interval for a test session.
- The Heltec stayed passive, recording training-field counters and the detector timestamp.
- The repeat used 137 time units, shut the AP down, then started it at 100 time units and shut it down again. One time unit is 1.024 ms.
- For each pair of successive single-count LTF increments in the same trace, the detector tick difference was compared with both programmed intervals.

[Morse AP configuration](https://github.com/MorseMicro/mm-iot-sdk/blob/88606f94a929685144e5fdaf432310820ed2c8e0/framework/morselib/include/mmwlan.h) | [Repeat-run schedule](../../workbench/data/clock-repeat/visits.json)

| XIAO setting, Heltec at 1 MHz | Eligible intervals | Within +/-0.5 ms of 102.400 ms | Within +/-0.5 ms of 140.288 ms | Median of matching intervals |
|---|---:|---:|---:|---:|
| 100 TU | 67 | 24 | 0 | 102.401 ms |
| 137 TU | 19 | 0 | 5 | 140.289 ms |
| AP off | 29 | 0 | 0 | n/a |

- This gives the pair a repeatable timing marker for receiver experiments.
- Background detections can split an interval, so the counts do not measure beacon reception percentage.
- At the tested 2 MHz receiver setting, no eligible interval matched either period.
- Across all 115 eligible 1 MHz intervals, the detector and ESP polling estimates differed by a median of 162 us in absolute value.
- Individual LTF detections carry no sender identity.

[Example detector trace](../../workbench/data/receiver-clock/heltec-detector.json)

## Reproduction

With the workbench or headless host running, both trace commands use the existing serial connection. Each can take a temporary receive center and bandwidth and restores the previous setting. Run from `workbench/`:

```sh
python halowctl.py heltec-clock --hz 914500000 --bw 2 --out clock.json
python halowctl.py heltec-detector --hz 914500000 --bw 1 --out detector.json
```

For the two-board controlled experiment, close the workbench to free both ports and use a new output directory. This test starts the paired XIAO AP. The extra passive sweep includes 935.750 and 936.100 MHz, outside the HT-HC01P's specified 902 to 928 MHz band. [Heltec specifications](https://wiki.heltec.org/docs/devices/wifi-halow/hc01p/)

```sh
python measure_receiver_clock.py clock-run --rounds 5 --periods 137 100 --lcd <port> --xiao <port>
python analyze_receiver_clock.py clock-run
```

- The first run kept 34 checked traces before a trace-completion check stopped acquisition. The independent run completed all 90 requested traces.
- Each manifest records the starting and restored tuning.
- Afterward, paired payloads crossed in both directions with zero application retries, both background trace commands passed, and both radios read back 915.000 MHz / 1 MHz.

[First-run manifest](../../workbench/data/clock-and-beacon/visits.json) | [Completed run](../../workbench/data/clock-repeat/visits.json)
