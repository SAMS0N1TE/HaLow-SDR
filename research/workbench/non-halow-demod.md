# Working with non-HaLow bursts

The detector exposes signed complex samples from a short stretch of the tuned channel. Save that stretch once, then measure the spacing between two FSK tones, examine on/off pulse widths, or run new decoders against the same signal. All commands below run in a terminal from `workbench/` without the workbench window. They need Python with numpy. Live capture also needs pyserial.

Over-the-air results with a HackRF, including 200 kbaud FSK words recovered on both radios, are in [HackRF burst results](hackrf-burst-results.md). The decoder accepts a tone deviation for comparing energy in each symbol.

## Try a recorded capture

The first command opens a capture made at 915 MHz with the XIAO. The second runs the exported version through the same analysis code.

```sh
python burst_demod.py inspect data/non-halow/xiao-passive.json
python burst_demod.py demod data/non-halow/xiao-passive.cs16 --rate 1000000 --out replay.csv
```

- A raw CS16 file holds interleaved little-endian signed 16-bit I and Q. Its sample rate must be supplied separately.
- The CSV gives elapsed microseconds, envelope in receiver counts, and the phase change between adjacent samples in Hz. Frequency estimates on weak signals can be dominated by noise.
- A second example, `data/non-halow/xiao-known-tone.cs16`, uses 2000000 samples/s. It holds 680.5 us from a controlled carrier test. The strongest FFT peak is -194.6 kHz relative to tuning, for a commanded RF offset of -250 kHz. Treat the frequency axis as relative and allow for receiver offset.

## Capture a new burst

```sh
python xiao_burst.py --port <port> --out xiao-new.json
python burst_demod.py export xiao-new.json --out xiao-new.cs16
```

The XIAO command needs a free serial port, uses the current receive tuning and closes the port afterward. For the Heltec, a running headless host or workbench takes the capture through its local connection:

```sh
python halowctl.py heltec-ring --hz 915000000 --bw 1 --out heltec-new.json
python burst_demod.py inspect heltec-new.json
```

- A quiet channel may time out.
- The exporter verifies the radio's CRC and defaults to the longest contiguous changed span inside the valid write region.
- `inspect` lists eligible spans. Select another with `--part` and its zero-based index.
- Gaps between captures have unknown content.
- The 128-sample legacy format has no change mask and is exported as a single window.

## Measure on/off pulses or recover two-tone FSK bits

```sh
python burst_demod.py ook xiao-new.json --low 1000 --high 2000
python burst_demod.py fsk xiao-new.json --baud 20000 --mid-hz 10000 --phase-samples 5
```

These numbers illustrate the controls.

OOK:

- Inspect the envelope in the CSV and choose low and high thresholds between the off and on levels.
- The output gives pulse and gap durations in microseconds and flags intervals cut by a capture edge.
- A generated test with 20 and 15 us on pulses recovered both widths. Live OOK sensor identification is unverified.

FSK:

- Enter the symbol rate, the midpoint between the two tones relative to tuning, and the offset to the first symbol in samples.
- Higher frequency maps to one. Use `--invert` for the opposite convention.
- The slicer returns one decision per complete symbol and a question mark for zero accumulated signal.
- Noise can produce bits. Check them against a known field or a valid packet checksum.

## Decode a 915 MHz soil sensor recording

Download either WH51 CU8 recording from the public rtl_433 test corpus. The command finds timing and polarity and checks both the CRC and the additive checksum before reporting a message. [Reference I/Q and expected readings](https://github.com/merbanan/rtl_433_tests/tree/1bd5af52f389f0150bda566437e7d5e17e11fc7f/tests/fineoffset/fineoffset_wh51) | [Fine Offset protocol decoder](https://github.com/merbanan/rtl_433/blob/master/src/devices/fineoffset.c)

```sh
python burst_demod.py wh51 wh51_00c50f_915M_1000k.cu8 --rate 1000000
```

| Recording | Verified moisture | Battery | Frames recovered |
|---|---:|---:|---:|
| 00c50f | 80% | 1.3 V | 2 |
| 0d69ae | 41% | 1.5 V | 1 |

- Using timing from the complete recordings, excerpts aligned to the first payload byte recovered the first 31 bits in 1.8 ms, 15 bits in 0.9 ms, and 3 bits in 222 us for each frame.
- The expected bits came from the protocol family byte and the published sensor IDs.
- A complete 136-bit sync and message takes about 7.9 ms at 58 us per symbol.
- These tests show what fits once timing is known. Acquiring an unknown signal or its timing from one short clip is a separate problem.

[Validation results](../../workbench/data/non-halow/demod-validation.json)

## Hardware results

- The XIAO at 915 MHz returned a CRC-checked changed image. After excluding memory beyond the short-write cursor, 221 contiguous pairs were available, 221 us of signal. Its modulation and source are unidentified.
- Two 25-second Heltec attempts at 926.5 and 915 MHz timed out. An archived Heltec capture separately verified a 222-pair export.
- Both archived hardware examples round-tripped byte for byte through CS16.

[XIAO image](../../workbench/data/non-halow/xiao-passive.json) | [Demodulated XIAO trace](../../workbench/data/non-halow/xiao-passive.csv) | [Heltec detector timing](heltec-sample-clock.md)

## Limits

- Software replay reruns a captured waveform through a decoder. Over-the-air replay also needs a transmitter that accepts arbitrary I/Q.
- In the Quectel 1.17.9 firmware, the sample-play handlers return an error. Arbitrary waveform transmission is not demonstrated on either module.
- Both radios can listen to the same known repeating sensor transmission and compare the fragments they catch. Each receiver has its own trigger and clock.
