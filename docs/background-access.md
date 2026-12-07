# Background access

The workbench exposes its receiver connection to local scripts. Starting the workbench also starts this interface. A script can run while the window is minimized or another application has focus. The command-line client uses standard Python 3.12. The headless host also needs numpy and pyserial.

Run these commands from `workbench/`.

```sh
python halowctl.py sessions
python halowctl.py status
python halowctl.py record --seconds 30 --out readings.jsonl
python halowctl.py heltec-ring --out full-ring.json
python halowctl.py heltec-ring --hz 926500000 --bw 1 --out ring-926500.json
python halowctl.py heltec-clock --out cursor-timing.json
python halowctl.py heltec-detector --out detector-timing.json
```

- **status** returns each receiver's last link state, latest measurements, host timestamps and event sequence.
- **record** starts with the next new event and writes one JSON object per line. A `gap` record gives the number of events lost if a client falls behind the 512-event history.
- During a full-ring read or a bench test the station uses the serial connection for that operation, so ordinary telemetry can pause. The timestamps separate new measurements from the last available reading.
- **heltec-ring** takes a baseline and waits up to 25 seconds for a different stable 1,800-pair detector image. The output includes raw samples, CRCs, changed ranges and spectra. A quiet channel may time out.
- The optional center and bandwidth apply to that acquisition only. The worker checks the tuning, restores the original setting after success or failure, and verifies the restore. A restore failure is returned to the caller.
- Output files must have new names.
- **heltec-clock** records the detector write cursor with SPI read-time bounds. **heltec-detector** records the STF and LTF counters and the last detector timestamp. Both accept the same temporary tuning options as `heltec-ring`. [Measurements and timing units](../research/workbench/heltec-sample-clock.md)

## Headless host

When both serial ports are free, the same scripts can use a headless host:

```sh
python halowctl.py serve --lcd <port> --xiao <port>
```

Stop it with Ctrl+C. `--seconds 120` releases the ports after two minutes. On Windows it can run hidden:

```powershell
Start-Process python -ArgumentList 'halowctl.py serve --seconds 120 --lcd <port> --xiao <port>' -WindowStyle Hidden -WorkingDirectory (Get-Location).Path
python halowctl.py sessions
```

Allow a few seconds for receiver initialization. A running workbench already hosts the interface.

## How scripts share the connection

- Each workbench or headless host binds a random loopback port and writes a per-session token under the user's local app-data directory.
- The client finds reachable sessions automatically. If more than one is running, pass the PID from `sessions`, for example `python halowctl.py --pid 1234 status`.
- The serial worker runs one capture at a time. Status and event readers use its timestamped history.
- The capture request works with the existing receiver firmware.

## Measured example

The headless host opened both ports and a separate CLI process recorded telemetry.

- Across 12 passive Heltec tuning visits, six returned distinct, CRC-verified detector images and six timed out waiting for a changed image.
- All six exports contain 1,800 complex pairs.
- Both boards read back 915.000 MHz at 1 MHz bandwidth before and after the series.

[Visit log and capture filenames](../workbench/data/background-retune-study/visits.json) | [Concurrent event log](../workbench/data/background-retune-study/live-events.jsonl)

At 1 MHz bandwidth, moving the Heltec center down by 350 kHz moved the strongest fully changed FFT window's peak from bin -27 to +17. If both captures saw the same stationary signal, that is about **7.95 kHz per bin**. Across both bandwidths, assuming a sample rate equal to the configured bandwidth puts the six peak estimates between **935.883 and 935.944 MHz**. No independent generator was connected during this run, so the signal identity and absolute sample-rate calibration remain open. These were receive-only measurements outside the module's specified 902 to 928 MHz band.

[First 1 MHz capture](../workbench/data/background-retune-study/ring-04.json) | [Second 1 MHz capture](../workbench/data/background-retune-study/ring-08.json) | [Heltec specifications](https://wiki.heltec.org/docs/devices/wifi-halow/hc01p/)
