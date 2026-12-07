"""Host a one-station WPA3 HaLow network on the XIAO, optionally testing a Heltec peer."""

import argparse
import getpass
import json
import os
import secrets
import sys
import time
from contextlib import ExitStack, closing

from bench_tools import latency, network, reply
from research_acquire import phy, tune_h, tune_x
from station import Port, get_stats


def rx_tuning(port, read):
    for attempt in range(3):
        try:
            value = read(port)
            return value["hz"], value["bw"]
        except (TimeoutError, ValueError):
            if attempt == 2:
                raise
            time.sleep(0.2)


def restore(port, read, tune, original):
    try:
        current = rx_tuning(port, read)
    except (OSError, TimeoutError):
        # An ESP restart re-enumerates USB and invalidates the open Windows handle.
        name = port.usb.port
        port.close()
        deadline = time.monotonic() + 12
        while True:
            try:
                with closing(Port(name)) as new_port:
                    tune(new_port, *original)
                    if rx_tuning(new_port, read) != original:
                        raise RuntimeError("Receive tuning restoration failed")
                return
            except (ValueError, StopIteration, OSError):
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.5)
    if current != original:
        tune(port, *original)
        if rx_tuning(port, read) != original:
            raise RuntimeError("Receive tuning restoration failed")


def check_idle(port):
    if reply(port, "linkstate", "LINK STATE ").split()[2] != "0":
        raise RuntimeError("The radio already has an active link session")


def ap_state(port):
    diag = reply(port, "linkdiag", "LINK DIAG ").split()
    if len(diag) != 9 or int(diag[6]) != 0:
        raise RuntimeError("AP channel information unavailable")
    return {
        "peer_state": int(diag[5]),
        "channel": int(diag[7]),
        "primary_mhz": int(diag[8]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=os.environ.get("XIAO_PORT"), required="XIAO_PORT" not in os.environ)
    parser.add_argument("--ssid", default="XIAO-HaLow")
    parser.add_argument(
        "--test-with",
        metavar="STA_PORT",
        help="join using the Heltec and verify 12 bidirectional exchanges",
    )
    parser.add_argument(
        "--seconds", type=int, help="AP uptime after startup or after the peer test"
    )
    args = parser.parse_args()
    if args.seconds is not None and args.seconds < 0:
        parser.error("--seconds must be nonnegative")
    if args.test_with and args.test_with.upper() == args.port.upper():
        parser.error("Choose separate ports for AP and station")
    key = os.environ.get("XIAO_AP_PASSPHRASE")
    if key is None:
        key = (
            secrets.token_hex(16)
            if args.test_with
            else getpass.getpass("32-character AP passphrase: ")
        )
    with ExitStack() as stack:
        x = stack.enter_context(closing(Port(args.port)))
        h = (
            stack.enter_context(closing(Port(args.test_with)))
            if args.test_with
            else None
        )
        check_idle(x)
        before = rx_tuning(x, get_stats)
        if h:
            check_idle(h)
            h_before = rx_tuning(h, phy)
            stack.callback(restore, h, phy, tune_h, h_before)
        stack.callback(restore, x, get_stats, tune_x, before)
        with network(
            h,
            x,
            lambda: False,
            lambda s: print(s, file=sys.stderr),
            beacon_only=h is None,
            beacon_tus=100,
            ssid=args.ssid,
            passphrase=key,
        ):
            status = {"ssid": args.ssid, "role": "AP", **ap_state(x)}
            if h:
                status["station_state"] = reply(h, "linkstate", "LINK STATE ")
                status["bidirectional_test"] = latency(h, x, lambda: False)
            print(json.dumps(status), flush=True)
            seconds = args.seconds if args.seconds is not None else (0 if h else None)
            deadline = time.monotonic() + seconds if seconds is not None else None
            while deadline is None or time.monotonic() < deadline:
                time.sleep(
                    5
                    if deadline is None
                    else min(5, max(0, deadline - time.monotonic()))
                )
                if reply(x, "linkstate", "LINK STATE ").split()[2] != "1":
                    raise RuntimeError("XIAO access point stopped")
                if h:
                    reply(h, "linkstate", "LINK STATE ")
    print("AP stopped and receiver tuning restored.", file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (ValueError, RuntimeError, OSError) as exc:
        sys.exit(str(exc))
