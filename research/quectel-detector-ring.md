# Quectel detector ring

Locating the hardware-programmed ring of 1,800 four-byte words in the running MM6108A1 receiver (XIAO ESP32-S3 + Quectel FGH100M-H, Morse firmware 1.17.9). Receive only. A HackRF One recorded continuously on a separate antenna.

![Measured signed halfwords and changed words in a matched quiet and hit pair](quectel-detector-ring.png)

## Findings

- The ring is 1,800 words at **0x8030932C**, programmed through MMIO base 0x10088044 and length 0x10088048.
- The captures show where the words live and how they change after detector activity.
- The ring holds complex baseband samples, I in the high halfword and Q in the low halfword, at 1 MS/s (1 MHz bandwidth) or 2 MS/s (2 MHz). That was established later with a known tone; see [capabilities.md](capabilities.md) (E2, E3, E9, E11).
- The correlation search on this page found no repeatable match. No real signal was on the air during these runs, so that negative result says nothing about I/Q identity.
- The "persistent line near 914.3742 MHz" seen by the HackRF is a HackRF tuning spur, not an RF signal at the Quectel ([capabilities.md](capabilities.md), E1). The run 5 channel plan was built around it, and the Quectel could never receive it.

## From full banks to the trigger

Thirty-nine CRC-verified surveys covered 64 KiB at 0x80300000 and 32 KiB at 0x80400000. At each of three tune settings the longest contiguous stretch of changing words was 7,200 bytes beginning at **0x8030932C**. Every lower-bank byte was stable within each tuning group. The roughly 88 ms survey read often spanned additional detector events, so a shorter read is used for the matched controls. Pausing all four cores made a subsequent statistics query time out, so the final acquisition leaves the clocks running.

The loaded upper-PHY program at 0x1F085A through 0x1F0878 computes an index modulo 1,800, scales by four and adds this base. At 0x1FABA4 it passes 1,800 and the base to the routine at 0x1F5DCC, which writes them to MMIO. Independently, **44 live readbacks** returned base 0x8030932C at 0x10088044 and length 1,800 at 0x10088048. Register 0x10088050 is used by the firmware in its indexing logic. Its observed value sometimes exceeds 1,800. Every file keeps physical memory order. [Matching Morse ELF](https://github.com/MorseMicro/morse-firmware/blob/ea18605f53387281c1029ea9eb8e0de2bda7bae2/firmware/mm6108.bin)

## Hit and quiet controls

The upper-PHY long-training-field count at 0x80303534 and low detector timestamp word at 0x80303538 matched the preceding SDK statistics in all 39 surveys. The focused probe polls the counter block at 0x80303530.

- A hit requires a long-training-field (LTF) increment, or an STF increment after 1.2 seconds waiting for an LTF.
- Quiet requires at least 5 ms of unchanged STF and LTF counts immediately before the read, with both still unchanged after all 7,200 bytes.
- Quiet captures may contain retained samples.
- A detector increment does not establish a decoded frame.

| Focused sweep | Quiet | STF hits | LTF hits | Frequency plan |
| --- | ---: | ---: | ---: | --- |
| Run 4 | 12 | 4 | 8 | 914.25, 914.75 and 915.5 MHz in repeated blocks |
| Run 5 | 10 | 3 | 7 | Five interleaved centers from 914.1875 to 914.5625 MHz, revisited in reverse order |

All 44 reads passed host-side CRC32 verification against the ESP's checksum. On hits the ESP started reading the ring 1.078 to 1.089 ms after observing the counter change. From the preceding poll start to the ring read was at most 1.748 ms. Transferring the ring took 5.559 to 5.937 ms. The putative producer counter was identical before and after 33 of 44 reads. This is a check on movement, not a guarantee of an atomic snapshot.

The plot uses run 4, capture 2 (quiet) and capture 3 (LTF), both at 914.25 MHz. Only words 0 to 901 changed. The detector counter and register 0x10088050 were stable during both reads. Treating the low and high halfwords as little-endian signed lanes gives the waveforms shown above. No sample-rate assumption enters this figure.

## HackRF comparison

The independent HackRF receiver ran at 915.3 MHz, 6 MS/s, with a 5 MHz filter. Its first full-bank survey showed a line near 914.3742 MHz, later identified as a HackRF spur (see Findings). Event time was estimated from ESP/host synchronization lines and host timestamps on HackRF USB blocks. There was no shared sample clock or hardware trigger.

For each focused capture, five 256-word pieces were compared against the receiver-centered HackRF signal at trial rates of 1, 2 and 4 MS/s. The search used lag-one complex products, both conjugations and all alignments from 45 ms before to 15 ms after estimated read start, and repeated the same search 320 ms later as a displaced control.

- Median best normalized correlations were 0.265 versus 0.263 in run 4 and 0.257 versus 0.263 in run 5 (near versus displaced).
- A separate coherent search on hits assumed conjugated 1 MS/s samples and allowed carrier errors from -30 to +30 kHz. Its medians were 0.279 versus 0.286 and 0.316 versus 0.301.
- The best near-window score across both runs was 0.368, versus 0.360 for the displaced control.

These searches did not produce a repeatable match. The known-tone tests in [capabilities.md](capabilities.md) replace this method.

## Reproduction

Enable **HaLow bench / Capture detector-triggered PHY data banks** in the [XIAO receive application](../firmware/xiao-listen). This pins the addresses to firmware 1.17.9. The source uses the run 5 channel plan ([snapshot.c](../firmware/xiao-listen/main/snapshot.c)).

The XIAO app is written to previously erased flash. Back up the full 8 MiB flash first and verify it by digest after restoring the original partition table.

## Data files

- [quectel-detector-captures.zip](quectel-detector-captures.zip): the 39 full surveys, 44 focused binary rings, counts, timing, correlation results, analysis scripts and HackRF reference excerpts for the plotted pair.
- [quectel-detector-hackrf-reference.zip](quectel-detector-hackrf-reference.zip): all 84 saved near and displaced HackRF windows.
- Ring files are little-endian words. HackRF files are signed interleaved 8-bit complex samples.

## Limitations

- Addresses are valid for firmware 1.17.9 only.
- Uninterrupted HackRF recordings and failed runs are not published.
- No shared clock or hardware trigger between the ESP and the HackRF.
