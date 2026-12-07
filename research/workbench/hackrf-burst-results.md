# Short FSK reception and over-the-air waveform replay

- The XIAO/Quectel and the Heltec both captured a complete non-HaLow 32-bit test word from a HackRF One.
- A saved XIAO waveform, sent back over the air through the HackRF, was received again on the XIAO and decoded to its original four bytes.

## Generated words

Settings:

- Both receivers tuned to 915.000 MHz at 1 MHz bandwidth.
- Continuous-phase binary FSK at 200,000 symbols/s, tones at 914.700 and 914.900 MHz. One 32-bit word lasts 160 us.
- Each burst repeats the word 400 times after a 2 ms tone lead-in. Each test word was sent for about 6.4 seconds.
- HackRF RF amplifier and antenna-port power off, TX VGA 16 dB.
- Other settings returned no complete matches. Several parameters changed together, so those trials do not isolate the effect of each setting.

| Test | XIAO exact-match clips | Heltec exact-match clips |
|---|---:|---:|
| First pass, word A (`D3961AC5`) then word B (`1E4BB239`) | 3 A, 4 B | 1 B |
| Repeat, B then A | 2 B, 4 A | 0 |
| Both passes, transmitter off | 0 | 0 eligible full-word clips |

- Both words were searched in every eligible clip, including the off controls. No clip matched the word from the other transmission.
- The XIAO yielded 100 eligible clips during transmission and 53 during off controls.
- The Heltec yielded two eligible clips during transmission. Its 128-sample windows are too short for a 160-sample word.
- Counts are detector fragments read by the PC, not transmitted packets or a packet-loss estimate.

[First pass](../../workbench/data/hackrf-fsk-run3/decode.json) | [Reverse-order repeat](../../workbench/data/hackrf-fsk-repeat/decode.json)

## Captured-waveform replay

- The replay transmitter read 160 complex I/Q samples from the original XIAO capture of word A and 160 from the Heltec capture of word B.
- It periodically interpolated each excerpt from 1 to 8 MS/s, translated it for the HackRF tuning, scaled the amplitude, and repeated it after a separate lead-in. The payload waveform came directly from the captured samples.
- Input hashes and receiver tuning are recorded for each run.

Results:

- The first replay at TX VGA 16 dB yielded zero exact words.
- In the reverse-order repeat at 22 dB, the XIAO recovered **A in three contiguous clips from two distinct receiver-buffer CRCs**. Both CRCs differ from the original capture.
- The Heltec yielded zero exact replayed words, and neither board recovered B in full.
- Zero exact matches in the repeat's transmitter-off clips. Three invalid hardware reads were logged and discarded. Two earlier repeat attempts ended on transient read errors.
- After transmission both receivers read back 915.000 MHz, 1 MHz bandwidth. The HackRF reported a successful TX stop and close.

[Replay settings and input hashes](../../workbench/data/hackrf-replay-repeat2/run.json) | [Per-clip replay results](../../workbench/data/hackrf-replay-repeat2/decode.json) | [First replay](../../workbench/data/hackrf-waveform-replay/decode.json)

## Replay the captures offline

Run from `workbench/`. Each file holds exactly 160 signed little-endian I/Q pairs. Both commands should print `11010011100101100001101011000101`, or `D3961AC5`. The first file is the original reception. The second is a new reception after playback through the HackRF.

```sh
python burst_demod.py fsk data/hackrf-replay-examples/XIAO-A.cs16 --rate 1000000 --baud 200000 --mid-hz -240000 --deviation-hz 100000
python burst_demod.py fsk data/hackrf-replay-examples/XIAO-received-replay-A.cs16 --rate 1000000 --baud 200000 --mid-hz -240000 --deviation-hz 100000
```

For the original Heltec capture, use `Heltec-B.cs16` with `--mid-hz -245000`. That gives `1E4BB239`. The midpoint is a receiver-side decoding setting. [Clip metadata](../../workbench/data/hackrf-replay-examples/examples.json) | [Symbol-by-symbol plot](../../workbench/data/hackrf-replay-examples/received-words.png)

To rescore a whole run offline:

```sh
python analyze_hackrf_bursts.py data/hackrf-replay-repeat2
```

- It searches five sample phases and nine frequency midpoints and compares tone energies over each complete symbol.
- An exact match needs all 32 consecutive decisions from one contiguous clip.
- The live acquisition script `hackrf_burst_test.py` has separate options for the generated-word and recorded-waveform tests. It needs both serial ports free and both receivers tuned to 915 MHz at 1 MHz bandwidth.
