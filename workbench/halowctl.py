"""Collect HaLow Duo readings in the background. Requires only standard Python."""

import os
import argparse
from contextlib import ExitStack, nullcontext
import http.client
import json
from pathlib import Path
import sys
import time
from urllib.parse import urlencode

from radio_bridge import session_directory


def request(session, route, *, method="GET", timeout=5):
    connection = http.client.HTTPConnection(
        "127.0.0.1", int(session["port"]), timeout=timeout
    )
    try:
        connection.request(
            method, route, headers={"Authorization": "Bearer " + session["token"]}
        )
        response = connection.getresponse()
        data = json.loads(response.read())
        if response.status != 200:
            raise RuntimeError(data.get("error", f"HTTP {response.status}"))
        return data
    finally:
        connection.close()


def sessions(directory, pid):
    active = []
    for path in directory.glob("*.json"):
        if pid is not None and path.name.split("-", 1)[0] != str(pid):
            continue
        try:
            endpoint = json.loads(path.read_text())
            status = request(endpoint, "/status", timeout=1)
        except (ValueError, OSError, KeyError, RuntimeError, http.client.HTTPException):
            continue
        active.append((endpoint, status))
    return active


def serve(lcd, xiao, *, stop=None, seconds=None):
    from queue import Empty, Queue
    from radio_bridge import ReceiverBridge
    from station import Port, Station, get_stats

    if lcd.upper() == xiao.upper():
        raise ValueError("Use distinct ports for the two receivers")
    events = Queue()
    station = Station(lcd, xiao, events)
    with ExitStack() as cleanup:
        # Claim both serial handles before sending anything to either device.
        ports = {}
        for role, name in station.names.items():
            ports[role] = Port(name)
            cleanup.callback(ports[role].close)
        previous = get_stats(ports["node"])
        station.hz, station.bw = previous["hz"], previous["bw"]
        station.bridge = ReceiverBridge(station)
        try:
            for role, port in ports.items():
                station.connect(role, port=port)
            station.start()
        except BaseException:
            station.bridge.close()
            raise
        deadline = time.monotonic() + seconds if seconds is not None else float("inf")
        try:
            while (
                station.is_alive()
                and time.monotonic() < deadline
                and not (stop and stop.is_set())
            ):
                try:
                    events.get(timeout=0.5)
                except Empty:
                    pass
        finally:
            station.halt.set()
            station.join()


def main(argv=None, directory=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pid", type=int, help="select a workbench when multiple sessions are running"
    )
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("sessions", help="list reachable workbenches")
    host = sub.add_parser(
        "serve",
        help="run the receiver without a desktop window, using free serial ports",
    )
    host.add_argument("--lcd", default=os.environ.get("LCD_PORT"), required="LCD_PORT" not in os.environ)
    host.add_argument("--xiao", default=os.environ.get("XIAO_PORT"), required="XIAO_PORT" not in os.environ)
    host.add_argument(
        "--seconds",
        type=int,
        help="release the ports automatically after this many seconds",
    )
    sub.add_parser(
        "status", help="latest radio readings, timestamps and link states as JSON"
    )
    record = sub.add_parser("record", help="stream new workbench events as JSON lines")
    record.add_argument("--seconds", type=int, default=30)
    record.add_argument("--out", type=Path)
    captures = {
        "heltec-ring": "capture a changed full detector ring",
        "heltec-clock": "time the detector write cursor",
        "heltec-detector": "time short and long training field detections",
    }
    for name, description in captures.items():
        capture = sub.add_parser(name, help=description)
        capture.add_argument(
            "--hz", type=int, help="temporary receive center in whole Hz"
        )
        capture.add_argument(
            "--bw", type=int, choices=(1, 2), help="temporary bandwidth in MHz"
        )
        capture.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if args.action == "serve":
        if args.seconds is not None and args.seconds < 1:
            parser.error("--seconds must be positive")
        serve(args.lcd, args.xiao, seconds=args.seconds)
        return
    if args.action in captures and (args.hz is None) != (args.bw is None):
        parser.error("Supply --hz and --bw together")
    if args.action == "record" and args.seconds <= 0:
        parser.error("--seconds must be positive")
    active = sessions(directory or session_directory(), args.pid)
    if args.action == "sessions":
        print(json.dumps([dict(pid=s["pid"], ports=s["ports"]) for _, s in active]))
        return
    if not active:
        raise RuntimeError(
            "No background-capable workbench found. The existing session may use an older build."
        )
    if len(active) != 1:
        raise RuntimeError(
            "Several workbenches are active. Run sessions, then select one with --pid."
        )
    endpoint, status = active[0]
    if args.action == "status":
        print(json.dumps(status, indent=2))
        return
    if args.action == "record":
        after = status["sequence"]
        end = time.monotonic() + args.seconds
        with (
            args.out.open("x", encoding="utf-8")
            if args.out
            else nullcontext(sys.stdout) as out
        ):
            while time.monotonic() < end:
                time.sleep(min(0.5, max(0, end - time.monotonic())))
                batch = request(endpoint, f"/events?after={after}")
                if batch["lost"]:
                    print(json.dumps(dict(kind="gap", lost=batch["lost"])), file=out)
                for row in batch["rows"]:
                    print(json.dumps(row), file=out)
                out.flush()
                after = batch["sequence"]
    else:
        query = (
            "?" + urlencode({"hz": args.hz, "bw": args.bw})
            if args.hz is not None
            else ""
        )
        if args.out and args.out.exists():
            raise FileExistsError(args.out)
        data = request(endpoint, "/" + args.action + query, method="POST", timeout=85)
        with (
            args.out.open("x", encoding="utf-8")
            if args.out
            else nullcontext(sys.stdout) as out
        ):
            print(json.dumps(data, indent=2), file=out)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (RuntimeError, OSError, ValueError, http.client.HTTPException) as exc:
        sys.exit(str(exc))
