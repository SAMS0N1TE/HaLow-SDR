# XIAO / Quectel receiver frequency range

- The XIAO with the FGH100M-H produced repeatable receiver I/Q peaks near 944 MHz, 16 MHz above the module's specified upper edge.
- Known FSK payload reception is verified near 915 MHz.
- Receive tuning succeeded at tested centers from 750.0 through 950.0 MHz, with some exceptions inside that span.
- The tests used the 1 MHz receive configuration and left the module at 915.000 MHz.

| Question | Result |
|---|---|
| What does Quectel specify? | 902 to 928 MHz for the FGH100M-H. The 850 to 950 MHz listing is for the FGH100M variant. [FGH100M-H specification](https://files.seeedstudio.com/wiki/wifi_halow/res/Quectel_FGH100M-H_Short-Range_Module_Specification_V1.0.0_Preliminary_20241018.pdf) \| [FGH100M product page](https://www.quectel.com/product/wi-fi-halow-fgh100m/) |
| Which limits does the firmware accept? | Repeated success and matching frequency readback at 750.0 and 950.0 MHz. Repeated status 14 at 749.9 and 950.1 MHz. These probes resolve both outer edges to 100 kHz. 56 requests at 48 distinct centers. [Commands, status and readbacks](../../workbench/data/xiao-frequency/tuning.json) |
| Which other centers matter? | 868.3 MHz succeeded. 315, 433.92 and 470 MHz failed. Inside the rated band, 902.5 and 927.5 MHz failed in this configuration. |
| Where has a complete payload been received? | Near 915 MHz the XIAO recovered both 32-bit FSK test words, including on a reverse-order repeat. [Generated-word and waveform replay results](hackrf-burst-results.md) |
| How much spectrum is captured at once? | One 1 MHz setting at a time. The detector exports short I/Q fragments. |

## What a rejected tune means

- The XIAO console forwards the requested center in Hz to the Morse driver.
- With driver diagnostics on, the radio returned `-32755` (`MORSE_SET_INVALID_CHAN_CONFIG`) at 433.920, 749.900 and 950.100 MHz. The SDK reports all three as status 14.
- At 1, 2, 4 and 8 MHz operating width, with 1 MHz primary width and primary index zero, the radio returned the same error at all three centers. The 915 MHz control succeeded at each width.
- After each rejection the frequency readback stayed at the previous successful setting.
- At 902.5 MHz and 1 MHz width the radio returned a different status, `-32768` (`MORSE_FAILED`).
- The source of each check inside the radio is unresolved. The XIAO was restored to 915 MHz at 1 MHz.

[Driver replies and readbacks](../../workbench/data/xiao-frequency/channel-status.json) | [Width controls](../../workbench/data/xiao-frequency/channel-width-controls.json)

A center-frequency limit and a signal-frequency limit differ. At an accepted center of 950.000 MHz, a 950.100 MHz signal sits at +100 kHz in complex baseband, inside the nominal 1 MS/s sampling window. Sensitivity there is unmeasured.

## Evidence at 944 MHz

The HackRF was used only as a passive spectrum reference here.

- Four HackRF tuning settings placed the peak between 943.999343 and 944.001500 MHz, 8.2 to 8.8 dB above the local spectral median.
- The XIAO then visited eight centers between 943.690 and 944.195 MHz.
- For each CRC-checked stable detector image that had changed since the previous stable read at that tuning, the analysis used its longest contiguous changed span of at least 128 complex samples. It excluded unwritten memory and kept both sides of the cursor separate.
- The strongest peak was taken across the whole complex spectrum after removing DC and applying a Hann window.

[HackRF reference](../../workbench/data/xiao-frequency/reference-944.json) | [XIAO observations](../../workbench/data/xiao-frequency/holdout-944000000.json)

Results:

- At all eight XIAO settings, at least one capture put its strongest peak within 10 kHz of 944.000 MHz after adding the receiver tuning frequency. Combined: 54 of 292.
- The same +/-10 kHz window centered on 943.900 and 944.100 MHz gave 4 and 0 captures.
- The counts describe sampled detector windows. They do not measure calibrated sensitivity, frequency accuracy or packet success rate.
- The origin and modulation of the feature are unknown.

[Plot of all 292 captures](../../workbench/data/xiao-frequency/944MHz-tracking.png)

## Other frequencies

- Near 935.9 MHz the HackRF saw a persistent narrow line. At an XIAO tuning of 935.710 MHz, three of four changed clips placed their strongest peak within 2.1 kHz of 935.900 MHz.
- Other tunings often showed a second apparent feature near 936.020 MHz. Its relation to the first is unresolved.

[Initial measurements](../../workbench/data/xiao-frequency/ambient-tracking.json) | [Independent retunes](../../workbench/data/xiao-frequency/holdout-936020000.json)

- Below 902 MHz, the passive reference survey found no suitable persistent narrow peak near 868.3 MHz or in the wider scan from about 849 to 901 MHz.
- Sensitivity at 868 MHz and reception down to 750 MHz remain open.
- A controlled comparison would feed the same known low-level FSK signal through an attenuated, shielded connection at 868.3, 915 and 944 MHz and measure the level needed for comparable decoding.

[Selected reference scans](../../workbench/data/xiao-frequency/reference-peaks.json) | [Additional reference scans](../../workbench/data/xiao-frequency/additional-reference-peaks.json)
