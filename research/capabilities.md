# MM6108 capabilities

What the XIAO ESP32-S3 + Quectel FGH100M-H (MM6108A1, Morse firmware 1.17.9) can do beyond 802.11ah, plus corrections to the other research pages. The P4 + Heltec HT-HC01P (MM6108A2) was used only for a read-only identity check. A HackRF One with a 915 MHz antenna was the independent receiver and, for the tone tests, a weak CW source.

## Findings

- The 1,800-word detector ring at 0x8030932C holds **complex baseband samples**, int16 with **I in the high halfword and Q in the low halfword**. They run at **1 MS/s with 1 MHz operating bandwidth and 2 MS/s with 2 MHz**. A HackRF tone at known offsets appears as a single 23 to 37 dB line, constant across each 1.8 ms snapshot. Each capture run adds its own frequency shift, -37 to +55 kHz in these tests.
- **Receive tuning works from 750.0 to 950.0 MHz.** The firmware rejects centres outside that window. A real 935.900 MHz carrier appeared at the predicted offsets with the radio tuned to 935.7 and 936.15 MHz. Front-end selectivity limits usefulness outside roughly 895 to 940 MHz.
- The firmware's **medium-evaluation mode (command 0x811C)** works as a narrowband emitter finder. It reported 8 of 8 HackRF tone offsets within one 31 kHz bin, plus power in dBm.
- The HackRF "line near 914.375 MHz" in [quectel-live.md](quectel-live.md) is a **HackRF tuning spur**, not a signal at the Quectel. The run-5 channel plan in [quectel-detector-ring.md](quectel-detector-ring.md) was built around it.

## Hardware and safety

| Board | USB interface | Identity check |
| --- | --- | --- |
| ESP32-P4-NANO + Heltec HT-HC01P | CH343 serial | Boots the P4 probe (`halow_bench`). **id** and **diag** returned chip ID 0x00000406 (MM6108A2), OTP word 4 = 0, boot address 0x00100000, clock control 0xE1, CRC16 OK |
| XIAO ESP32-S3 + Quectel FGH100M-H | Espressif USB-Serial-JTAG | The flash app on the tested unit is a Wio-SX1262 tone console. It reports "TCXO did not start", so no SX1262 is fitted and nothing transmits |
| HackRF One | USB | Firmware 2.4.0, 915 MHz LoRa antenna |

**XIAO flash.** A full 8 MiB read failed at 37 % with a USB data error. On-chip digest verification matched an existing backup of the original flash, so that backup is an exact image of the board. The lab app was written into verified-erased sectors at 0x400000 with a temporary partition table. Afterwards the original table was rewritten and 0x400000 to 0x51FFFF erased. The **full 8 MiB again matched the backup digest**, and the original app answered. The P4 flash was not written.

**Transmissions.** Neither MM6108 radio was asked to transmit. Nothing on the Quectel created a station, AP or scan. The HackRF transmitted unmodulated carriers only, all between 914.400 and 915.700 MHz, with amp off and TX VGA 0 to 10 dB:

- One 12.6 to 42 s carrier at 915.150 MHz, VGA 0. A forced stop of hackrf_transfer left a process holding the device until a USB replug. The Quectel read its quiet -103 dBm level 42 s after the burst started.
- Twelve 8.0 s bursts at 914.400 to 915.700 MHz.

Bursts now play a fixed-length file and exit on their own ([tools/cw_source.py](../tools/cw_source.py)). The out-of-band tests (750 to 950 MHz) were receive-only on both radios.

## Corrections to the other pages

Every number in the other research pages was recomputed from the published ZIPs. These points are now known:

1. **The 914.375 MHz line is a HackRF spur.** It appears in [quectel-live.md](quectel-live.md), [quectel-detector-ring.md](quectel-detector-ring.md) and the run-5 plan in [snapshot.c](../firmware/xiao-listen/main/snapshot.c). The reference-only capture `ref-915300000.iq`, taken after `SHUTDOWN 0`, shows the line at 914.37422 MHz, +15.6 dB, identical to run 2, with the Quectel shut down. A 914.7 MHz LO moves the line to 913.751 MHz. In E1, the line at 914.375 MHz is +18.9 to 19.0 dB only at HackRF LO 915.0 and 915.3 MHz, which share RFFC mixer LO 3434 MHz. It is at most 0.3 dB at LO 914.0, 914.3, 914.7, 915.7 and 916.0 MHz. The run-5 centres 914.1875 to 914.5625 MHz were chosen to watch it translate, but the Quectel could never receive it.
2. **The detector-ring correlation result says nothing about I/Q identity.** The search was sound, but no real signal was on the air, only noise plus the internal spur above. The ring is complex baseband (E3, E9, E11).
3. **Frequency readback confirms the command, not the synthesizer.** Tag 0x3007 echoes the last accepted SET_CHANNEL. A rejected request leaves the previous value, and readback follows any centre from 750 to 950 MHz whatever the front end passes (E4). E11 supplies the RF confirmation.
4. **The statistics dictionary in [mm6108-memory.md](mm6108-memory.md) belongs to a different firmware.** It comes from the Linux image `rel_mm6108_2_2_2_2026_Sep_23`, which is newer than the running 1.17.9 (`rel_1_17_9_2026_Apr_20`). Its tag numbers do not apply to 1.17.9. In 1.17.9: 0x3008 current_op_bw_mhz, 0x3018 final_frequency_offset, 0x3019 freq_offset_hz, 0x301C fem_state, 0x301E received_pwr, 0x305E tx_num_switches_polar, 0x306B non_wlan_energy_reading, 0x3070 noise_dbm, 0x3071 intrf_overall_presence_ratio. nb_intrf_power_dbm and nb_intrf_bw_hz do not exist there. Evidence: version strings in both ELFs, and `list_stats.py` on both.
5. **"Application core" and "Host instructions" are the same region.** [mm6108-core.md](mm6108-core.md) and [mm6108-memory.md](mm6108-memory.md) use different names. The statistics call this core "host".
6. **The Quectel PHY bank differences are bit noise.** The 8 and 7 differing bytes are 15 single-bit flips in 786,432 bits, in both directions, at scattered addresses. That reads as SRAM state noise rather than live data (`check_memory.py` in the evidence ZIP).

### Results confirmed as published

- Chip IDs 0x306/0x406 and the register table, reproduced on the Heltec. The 64-bit timer advanced 107.6 ms across the 100 ms diag delay.
- Map repeat counts (256/254, 256/255, and so on) and across-radio counts (0 to 2). None of the 256-byte blocks matches the vendor ELF segments (0 to 3 equal bytes each).
- PHY bank differences 0/0/8/7. RAM write and restore acknowledged on both radios.
- The RV32I encodings (all five words decode as listed, and the jump lands on `lw`), plus both core transcripts.
- 385 statistics definitions (99/169/117) in the 2.2.2 image, and 94/165/118 fields in 1.17.9.
- Firmware 1.17.9, morselib 2.12.3 and BCF API 8.0.0 from the console. All 14 tunes returned 0. The noise table, STF 4 to 551, LTF 0 to 5, and zero PSDU and narrowband fields.
- 39 CRC-verified surveys at three centres. Longest changing run of 7,200 bytes at 0x8030932C at each centre; lower bank stable.
- Disassembly at 0x1F085A to 0x1F0878, 0x1FABA4 and 0x1F5DCC as described.
- Counts 12/4/8 and 10/3/7. Read latency 1.078 to 1.089 ms, at most 1.748 ms from the preceding poll. Transfer 5.559 to 5.937 ms. Cursor unchanged in 33 of 44 reads. Words 0 to 901 changed in the plotted pair.
- Correlation medians 0.265/0.263 and 0.257/0.263 over all rows; coherent medians 0.279/0.286 and 0.316/0.301; best 0.368 and 0.360.
- XIAO flash restoration: the full image matched the backup digest.

## What the firmware and SDK expose

The static survey with file:line citations is in [mm6108-command-survey.md](mm6108-command-survey.md). Facts used below:

- **`mmwlan_ate_execute_command`** is public. It forwards any command ID outside 0xB000 to 0xBF01 unchanged to the chip, so every firmware command is reachable from an ESP application. A 12-byte header precedes the payload: flags, ID, length, host, VIF, pad.
- **`mmint_mmdrv_set_channel(freq_hz, pri_idx, op_bw, pri_bw, off_channel)`** and **`mmint_morse_trns_read_multi_byte`** link from an application. The esp-halow build prefixes SDK-internal symbols with `mmint_`.
- No command returns samples, channel estimates or CSI, and none starts a CW tone. Static decoding of the 1.17.9 dispatch tables shows sample play (0x8002/0x8003), TX_POLAR, SET_FEM_SETTINGS and GET_RSSI falling through to -22. This was not tested on air.
- MEDIUM_EVAL (0x811C) is handled by the upper PHY. It arms the same ring and runs a custom-opcode accelerator over it, which looks like an FFT, writing results to 0x8030B500. GET_CHANNEL_USAGE (0x003B) returns listen time, busy time, frequency, noise and bandwidth.

## Experiments

All raw logs, JSON results, analysis scripts and HackRF transfer logs are in [capabilities-evidence.zip](capabilities-evidence.zip). Its `MANIFEST.json` lists sizes and SHA-256 for every file, including full HackRF captures that are not published. The ZIP also has median spectra and 10 ms I/Q excerpts of each capture. Console logs from the identity checks are under `bench/` (`p4-heltec-id-diag.txt`, `p4-boot.txt`, `p4-peek.txt`, `xiao-help.txt`, `xiao-peek.txt`, `xiao-status.txt`). Build, flash and restore logs are not included. The XIAO ran [firmware/xiao-lab](../firmware/xiao-lab) with the host driver [tools/lab.py](../tools/lab.py).

### E1: HackRF spur test (receive only, both MM6108 radios without firmware)

Eight 0.5 s captures at 6 MS/s, 5 MHz filter, LNA 24 dB, VGA 26 dB, amp off. The table gives level above the local median at four fixed RF frequencies (`e1/lines.txt`):

| HackRF LO (MHz) | Mixer LO (MHz) | 913.124 | 913.751 | 914.375 | 915.000 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 914.000 | 3433 | **19.2** | 0.3 | 0.0 | 0.0 |
| 914.300 | 3433 | 0.5 | **19.3** | 0.1 | 0.2 |
| 914.375 | 3433 | 0.1 | **18.8** | DC | 0.3 |
| 914.700 | 3433 | 0.2 | **19.2** | 0.3 | 0.1 |
| 915.000 | 3434 | 0.3 | 0.3 | **18.9** | DC |
| 915.300 | 3434 | 0.1 | 0.3 | **19.0** | 0.1 |
| 915.700 | 3434 | n/a | 0.3 | 0.2 | **19.4** |
| 916.000 | 3435 | n/a | 0.2 | 0.3 | **18.6** |

A real emitter would show at its frequency for every LO within +/-2.4 MHz. Instead each line appears only for particular tuning settings: these are receiver spurs. LO 915.0 and 915.3 MHz both put one at 914.375 MHz, which is why the 915.0 and 915.3 MHz recordings in [quectel-live.md](quectel-live.md) agreed. Later tests (E10) therefore identify real lines only when they persist across different mixer LO settings.

### E2: Ring producer rate

Over 3.4 s at each tuning, `rate` sampled the ring engine registers 0x10088044 to 0x10088053, the chip timer 0x0200BFF8 and the detector counters every 2.29 ms (`e2/rate.json`).

- Between captures the count at 0x10088050 idles at 375 to 377 (boot default, 2 MHz) or 221 to 222 (after tuning to 1 MHz). During a capture run it climbs. One interval fully inside a 2 MHz run gave **2.0004 counts per us**.
- Under tone conditions the runs end at a fixed length: 56,053 to 56,058 counts at 1 MHz and 112,039 to 112,671 at 2 MHz (E9). The ratio is 2.00, so each run is about 56 ms at 1 or 2 MS/s.
- Without a signal, 1 MHz runs were rare. Apart from one run right after a retune, five 3 s waits saw none (E8).

### E3 and E9: Known tone into the ring

The HackRF sent a carrier at 915.000 MHz plus an offset while the Quectel sat at 915.000 MHz. `ringwait` reads the ring only after the cursor passes 1,500 and holds still, so no read overlaps a run. Reading each ring from the cursor position, the tone frequency per snapshot is (`tools/tonefit.py`, `tools/stft.py`):

| Op BW | Offset (kHz) | Tone in ring, normalized = kHz | Distinct snapshots |
| --- | ---: | --- | ---: |
| 1 MHz | +150 | +0.1283 to +0.1651 = +128 to +165 | 8 |
| 1 MHz | -250 | -0.2505 to -0.2495 = -250.5 to -249.5 | 3 |
| 1 MHz | +400 | +0.4015 = +401.5 | 1 |
| 1 MHz | -100 | -0.1189 to -0.0734 = -119 to -73 | 3 |
| 2 MHz | +150 | +0.0566 to +0.0701 = +113 to +140 | 3 |
| 2 MHz | -250 | -0.1012 to -0.0973 = -202 to -195 | 2 |
| 2 MHz | +700 | +0.3413 to +0.3739 = +683 to +748 | 3 |

- Each snapshot is a single clean line, 23 to 37 dB above the median bin. Its frequency is constant across eight 225-sample segments.
- The sign is correct with the high halfword as I.
- Quiet snapshots from E3 and E6 peak at only 12 to 18 dB above the median, against 10.3 dB expected for noise alone. One fresh snapshot right after a retune (E8) had a 23.5 dB line at -44 kHz from an unknown source.
- The spread between snapshots of the same tone is additive and does not scale with offset, so it is a per-run frequency shift, not a rate error. That shift is -37 to +55 kHz relative to the commanded offset, including any fixed HackRF to Quectel clock difference. The firmware's coarse_frequency_offset (0x3017) moved by +/-5,000 to 21,000 units between reads during these runs. A receiver frequency correction applied before the ring is the likely cause; this is untested.
- The sample rate comes from the counter (2.0004 per us at 2 MHz) and the 2:1 run lengths. Tone offsets alone cannot separate rate from the per-run shift.

### E4: Out-of-band tuning (receive only)

SET_CHANNEL at 1 MHz/1 MHz returned 0, with the frequency read back, for every centre from **750.0 to 950.0 MHz**. It returned 14 (`MMWLAN_COMMAND_ERROR`, a firmware status) at 700, 730, 960, 980, 1000 and 1050 MHz. It also refused 902.5 and 927.5 MHz, the 1 MHz exclusions in the Quectel BCF. A rejected command leaves the previous readback in place.

| Centre (MHz) | 750 | 760 | 800 | 850 | 863.5 | 880 | 890 | 895 | 900 | 915 | 930 | 935 | 940 | 950 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Noise (dBm) | -118 | -102 | -112 | -108 | -108 | -108 | -108 | -92 | -82 | -88 | -84 | -84 | -90 | -108 |
| STF detections per second | 0 | 21 | 3 | 47 | 81 | 81 | 118 | 204 | 80 | 18 | 34 | 108 | 671 | 66 |

The noise floor drops by 15 to 30 dB outside about 895 to 940 MHz. The 869 to 894 MHz cellular downlink band reads -106 to -108 dBm. Both point to front-end filtering. The out-of-band floor was not checked against the HackRF. GET_CHANNEL_USAGE returned the same noise values, plus listen and busy times. The PLL statistics (0x305F to 0x3061) read zero throughout.

### E5 to E7: Medium evaluation

Command `00001c8101000000ffff0000` plus `01` (on) or `00` (off) returned status 0.

- While it runs, the narrowband statistics 0x306C to 0x306F and the lists 0x3072 to 0x3074 fill in. 0x306C counts detections; it is not a flag.
- On a quiet channel it reported an emitter 7 bins above 915.000 MHz in two separate runs, at +217 kHz and -86 to -88 dBm. A detection from 915.1 MHz at +124 kHz puts the same source near 915.22 MHz. Band-edge entries at +/-496 kHz (1 MHz) and +/-992 kHz (2 MHz) also appear.
- Values latch between updates. Turning medium evaluation on did not by itself refresh the ring (E6).

### E9: Medium evaluation with the tone

| Op BW | Offset (kHz) | Reported offset (kHz) | Reported power (dBm) |
| --- | ---: | ---: | ---: |
| 1 MHz | +150 | +155 | -84 |
| 1 MHz | -250 | -248 | -84 |
| 1 MHz | +400 | +372 | -86 |
| 1 MHz | -100 | -124 | -84 |
| 2 MHz | +150 | +124 | -82 |
| 2 MHz | -250 | -248 | -82 |
| 2 MHz | +700 | +682, then +930 | -84, -76 |
| 2 MHz | -600 | -589 | -84 |

Each first report is an integer multiple of 31 kHz and within one bin of the tone. The 2 MHz +700 kHz case later added one entry at +930 kHz.

A four-step HackRF TX VGA ladder (0, 3, 6, 10 dB) moved the readings as follows:

- Narrowband power: -84, -82, -78/-80, -76 dBm.
- Medium energy (0x3075): -84, -82, -80, -78 dBm.

Both are monotonic, in 2 dB steps, with a slope of 0.6 to 0.8 dB per dB. received_pwr (0x301E) updates only on packet detection: -103 dBm quiet, -90 dBm with the tone.

### E10 and E11: Out-of-band reception confirmed with a real carrier

The HackRF found two stable carriers above 928 MHz that persist across different mixer LO settings: 930.000 MHz (+16 dB at three settings) and 935.900 MHz (+11 dB at two). 900.626 MHz turned out to be another spur.

With the Quectel at **935.7 MHz**, two fresh rings showed the 935.900 MHz carrier at **+192 and +189 kHz** (expected +200), SNR 31 to 37 dB. At **936.15 MHz**, medium evaluation reported it at **-248 kHz**, -80 dBm (expected -250). The 936.15 MHz ring still held samples from before the retune, so ring freshness must be checked after every tune. The 930.000 MHz carrier was too weak at the Quectel to register.

## Possibilities, ranked

| Rank | Capability | Verdict | Evidence | Limits |
| ---: | --- | --- | --- | --- |
| 1 | Baseband I/Q snapshots, 1,800 samples at 1 or 2 MS/s | **Works** | E2, E3, E9, E11 | Gapped snapshots of 1.8 or 0.9 ms. A ring read takes 5.6 ms over SPI. Fresh only after a firmware capture run. Per-run shift -37 to +55 kHz. Addresses tied to firmware 1.17.9 |
| 2 | Receive tuning outside 902 to 928 MHz (750 to 950 MHz) | **Works** | E4, E11 | Front-end filtering outside about 895 to 940 MHz. No sensitivity figure yet |
| 3 | Narrowband emitter finder, offset and power | **Works** | E5, E9, E11 | 31 kHz bins. Latched values, edge entries and an unexplained +217 kHz entry |
| 4 | Channel occupancy scanner (STF/s, GET_CHANNEL_USAGE busy time and noise, any 750 to 950 MHz centre) | **Works**, coarse | E4 | Detector-defined; not a calibrated power spectrum |
| 5 | Power meter (narrowband power, medium energy, noise) | Promising | E9 ladder | 2 dB steps, slope 0.6 to 0.8, uncalibrated |
| 6 | Stepped spectrum analyzer combining ranks 1 to 4 | Promising | Parts proven | Not built. Medium evaluation took 1 to 3 s per centre to report |
| 7 | Own RV32I code on the host (application) core | Works before firmware boot | [mm6108-core.md](mm6108-core.md) | Not tried alongside running firmware |
| 8 | Monitor mode and per-frame metadata (CRC error, MCS, 64-bit timestamp) | Promising, untested | Survey section 3: MAC accepts interface type 3, and the SDK drops those fields where a hook can recover them | Needs a HaLow transmitter |
| 9 | Per-packet frequency offset meter (0x3017 to 0x3019) | Promising, untested | Values vary per detection | Units and sign unknown |
| 10 | Device fingerprint from reset-state PHY SRAM | Promising, non-RF | 0 to 3 of 256 bytes equal across radios; 15 bit flips in 786,432 on repeat | Needs power-cycle tests |
| 11 | CSI or channel-estimate export | Dead end in 1.17.9 | Survey section 6 | |
| 12 | CW tone or arbitrary waveform from the MM6108 | Dead end in 1.17.9 | No tone or sample-play command (survey section 6) | Not tested on air. Undocumented IDs 0x800F, 0x8015, 0x8017 and 0x8019 are unidentified |
| 13 | Spread spectrum or non-OFDM modulation | Dead end | The PHY is fixed 802.11ah OFDM; the nearest is MCS10 repetition | Host-side integration of ring snapshots is speculative |
| 14 | Continuous I/Q streaming | Dead end | 1,800-word ring, 5.6 ms read against 1.8 ms fill | Gapped capture only |

## Next experiments

1. **Make snapshots deterministic and frequency-exact.** Find what starts the 56 ms capture runs and what sets the per-run shift. After each run, read 0x3017/0x3018 and the register block 0x10088000 to 0x100881BC. Then test whether UPHY 0x8023, or the 0x1008804C bit 1 arming path that medium evaluation uses, captures on demand. Done means repeated snapshots of the same tone within +/-1 kHz, and a capture with no tone present.
2. **Calibrated stepped spectrum analyzer from 750 to 950 MHz.** Sweep 0.5 MHz steps at 1 MHz bandwidth, recording medium-evaluation lists, ring FFTs and channel usage, and compare against `hackrf_sweep`. Map front-end loss outside 895 to 940 MHz with real ambient carriers (receive only). Calibrate power inside 902 to 928 MHz with the HackRF tone and a step attenuator.
3. **A real HaLow source for frame metadata and modulated-signal checks.** Bring up the Heltec as an AP inside 902 to 928 MHz at normal power, after confirming its BCF. On the XIAO, add interface type 3 and hook `mmint_morse_skbq_process_rx` to log per-frame RSSI, MCS, CRC flag and timestamp. Match ring snapshots against beacon STF/LTF to confirm sample rate and lane order on OFDM.

## Reproduction

- **Build.** ESP-IDF 5.5.4 and esp-halow 4e9ba9b with submodules, `ESP_HALOW_DIR` pointing at the checkout. In `firmware/xiao-lab`: `idf.py set-target esp32s3`, then `idf.py build`. On Windows the Xtensa toolchain (esp-14.2.0) may need to be added to PATH by hand, and a short drive substitution avoids long-path errors.
- **Flash.** Use the same procedure as the listen app:
  1. Verify the flash against a backup and confirm 0x400000 onward is erased.
  2. Write the app at 0x400000, then the temporary table at 0x8000.
  3. Afterwards rewrite the original table, erase the app sectors and verify the full image.
- **Console commands:** `tune`, `stats`, `statsr`, `rd`, `rate`, `ring`, `ringwait`, `ate`, `shutdown`, documented at the top of [lab.c](../firmware/xiao-lab/main/lab.c). The evidence ZIP's `scripts/` folder holds the experiment scripts; each run used [tools/lab.py](../tools/lab.py).

## Limitations

- All ring addresses and statistics tags are for firmware 1.17.9 only.
- Power readings are uncalibrated. The out-of-band noise floor was not checked against the HackRF.
- Command-table conclusions marked as static in the survey were not tested on air.
