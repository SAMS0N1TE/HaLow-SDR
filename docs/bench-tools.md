# Spectrum, waterfall and radio tests

Measured file transfer, latency and Heltec PHY field results are in [bench results](../research/workbench/bench-results.md).

## LCD spectrum and waterfall

On the LCD, tap KEY or use the workbench page selector. **Heltec spectrum** and **Heltec waterfall** work on the display alone. **Baseband spectrum** and **Spectral history** receive XIAO captures through the workbench.

- Traces show 128 measured frequency bands, 6 dB per division and the position of the strongest band.
- The Heltec axis is in cycles per sample. The XIAO axis is kHz relative to the selected center.
- Power is relative to the peak in each capture.

Read the waterfall from the top down:

- Each stripe is one accepted capture. As history grows, rows narrow to fit up to 48 captures.
- Dark ink is stronger on the LCD. The labeled swatch gives the two clipping levels.
- One contrast range is set from all visible bands and rows, so quiet bands stay visible.
- Capture spacing is irregular.
- The desktop uses cream for stronger and navy for weaker signals, with the same newest-first order.

## Bench tests menu

| Tool | What it measures |
|---|---|
| Measure per-packet radio readings | Sends 64 shuffled probes over the paired network. Saves the receiver's RSSI, noise, center frequency, bandwidth, traffic identifier and timestamps next to each verified sequence and payload digest. |
| File transfer, either direction | Choose a source file and a separate destination for the received copy on the PC. The PC feeds the source board over USB. That board sends chunks over the paired HaLow network. The PC reads the received bytes from the other board and checks them against the sender, including SHA-256, before writing the destination file. The result includes elapsed time, application goodput and retries. |
| Paired round-trip latency | Twelve random challenges. Each crosses the radio link, is read from the receiving board, and is sent back over the radio. The median and maximum include USB, PC scheduling and polling. The result file includes all twelve times. |
| Save Heltec raw I/Q window | Exports the last accepted 128 complex samples, original memory checksum, device timestamp, tuning and host-calculated FFT peak, DC and RMS statistics. The JSON array holds signed integer pairs in I,Q order using the project's current lane assignment. |
| Save Heltec full I/Q ring | Waits up to 25 seconds for two different stable detector images. Exports the later 1,800 complex pairs, both CRCs, the cursor, the exact ranges that changed, and 128-bin spectra for all eligible windows and fully changed windows. An empty changed-window list means no complete window qualified. |
| Beacon on/off capture study | Measures the Heltec before turning on the XIAO test AP, at three receiver centers with the AP running, and again after shutdown. The JSON keeps device timestamps, raw windows, PHY counters and receiver noise. |

## Test network

- File and latency tests use a temporary SAE-protected HaLow network on US channel 25, 914.5 MHz, with a fresh session passphrase.
- The XIAO is the access point and the Heltec is the station. The beacon study runs the Heltec in receive mode.
- SDR tuning and live plots pause during a network test. When a test finishes, the desktop restores receiver tuning.
- **Bench tests**, **Cancel running test** requests cancellation. An interrupted transfer keeps the previous destination file.
- After loss of desktop control, an idle test interface expires after 90 seconds.
- The USB connections carry control and file input/output. The receiving test interface accepts payloads from its paired radio.
- A file result counts as successful only after matching bytes arrive from the far board over its own USB port. The measured file rate includes this complete path.
