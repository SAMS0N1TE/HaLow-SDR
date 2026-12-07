# XIAO as a HaLow access point

The XIAO ESP32S3 and Quectel FGH100M-H host a single-station WPA3-SAE HaLow network:

- 914.500 MHz, US channel 25, 1 MHz primary bandwidth.
- Protected management frames required.
- The ESP32 host application caps the HaLow transmitter at 6 dBm in AP mode. This is a configured limit. Radiated power and outdoor range have not been measured.

## Start the access point

From `workbench/`, with the XIAO port free and the antenna attached:

```sh
python xiao_ap.py --port <port> --ssid XIAO-HaLow
```

- Enter a 32-character printable ASCII passphrase with no spaces at the hidden prompt. An unattended process can pass it in the `XIAO_AP_PASSPHRASE` environment variable.
- Use a HaLow client configured for WPA3-SAE on the matching US channel.
- The AP runs until Ctrl+C. Add `--seconds 300` for a five-minute session.
- The CLI uses Python, pyserial and numpy. The workbench and the CLI share the same serial port, so only one can own it at a time.
- The XIAO boots into SDR receive mode. The host keeps AP mode alive with keepalives. Without them the firmware stops the link after about 90 seconds.
- A clean exit stops the link and restores the previous receiver tuning.

## Test it with the Heltec

```sh
python xiao_ap.py --port <port> --test-with <lcd-port>
```

The test creates a session passphrase, joins the Heltec as a station and checks 12 bidirectional exchanges with fresh random payloads. Both receivers return to their previous tuning on exit.

| Run | Payloads recovered | Application retries | Median round trip | Maximum |
|---|---:|---:|---:|---:|
| First paired test | 12 of 12 | 0 | 55 ms | 171 ms |
| Second paired start | 12 of 12 | 0 | 54.5 ms | not recorded |

Timings include USB and host polling. A separate AP-only run stayed up for 95 seconds with host keepalives. Afterward both boards read back 915.000 MHz, 1 MHz bandwidth, with link mode inactive.

[First test](../workbench/data/xiao-ap-live.json) | [Repeat test](../workbench/data/xiao-ap-repeat.json) | [Final receiver state](../workbench/data/xiao-ap-final-state.json)

## Limits

- The data service carries the workbench's Ethernet test frames.
- No DHCP, IP routing or internet uplink in the firmware.
- Another HaLow station can associate with the standalone command, but ordinary IP applications need more network-stack support.
