"""Per-workbench, local-only measurement interface. Serial I/O stays on Station."""

from collections import deque
from concurrent.futures import Future
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import threading
import time
from urllib.parse import parse_qs, urlsplit


def session_directory():
    return Path(os.environ["LOCALAPPDATA"]) / "HaLow Duo" / "sessions"


class ReceiverBridge:
    def __init__(self, station, directory=None):
        self.station = station
        self.lock = threading.Lock()
        self.history = deque(maxlen=512)
        self.latest = {}
        self.sequence = 0
        self.pending = None
        self.token = secrets.token_hex(32)
        directory = directory or session_directory()
        directory.mkdir(parents=True, exist_ok=True)
        self.descriptor = directory / f"{os.getpid()}-{secrets.token_hex(5)}.json"
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def setup(self):
                super().setup()
                self.connection.settimeout(5)

            def log_message(self, *args):
                pass

            def dispatch(self):
                try:
                    if not secrets.compare_digest(
                        self.headers.get("Authorization", ""), "Bearer " + bridge.token
                    ):
                        code, value = 403, {"error": "Invalid session token"}
                    else:
                        code, value = bridge.request(self.command, self.path)
                except (ValueError, TypeError) as exc:
                    code, value = 400, {"error": str(exc)}
                except Exception as exc:
                    code, value = 503, {"error": str(exc)}
                data = json.dumps(value, allow_nan=False).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    self.wfile.write(data)
                except OSError:
                    pass

            do_GET = do_POST = dispatch

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        temp = self.descriptor.with_suffix(".tmp")
        try:
            temp.write_text(
                json.dumps(dict(port=self.server.server_port, token=self.token))
            )
            temp.replace(self.descriptor)
            self.thread.start()
        except BaseException:
            self.server.server_close()
            temp.unlink(missing_ok=True)
            self.descriptor.unlink(missing_ok=True)
            raise

    def publish(self, event):
        with self.lock:
            self.sequence += 1
            row = dict(event, sequence=self.sequence)
            self.history.append(row)
            kind = event["kind"]
            if kind == "link":
                kind = event["role"]
            self.latest[kind] = row

    def request(self, method, path):
        url = urlsplit(path)
        params = parse_qs(url.query, strict_parsing=True)
        if method == "GET" and url.path == "/status" and not params:
            with self.lock:
                return 200, dict(
                    pid=os.getpid(),
                    ports=self.station.names,
                    sequence=self.sequence,
                    latest=self.latest.copy(),
                )
        if method == "GET" and url.path == "/events" and set(params) <= {"after"}:
            after = int(params.get("after", ["0"])[0])
            with self.lock:
                rows = [r for r in self.history if r["sequence"] > after]
                lost = max(0, rows[0]["sequence"] - 1 - after) if rows else 0
                return 200, dict(rows=rows, lost=lost, sequence=self.sequence)
        measurements = {
            "/heltec-ring": "ring",
            "/heltec-clock": "clock",
            "/heltec-detector": "detect",
        }
        if method != "POST" or url.path not in measurements:
            return 404, {"error": "Unknown measurement"}
        if set(params) not in (set(), {"hz", "bw"}):
            raise ValueError("Supply both hz and bw for a temporary receive setting")
        tune = None
        if params:
            hz, bw = int(params["hz"][0]), int(params["bw"][0])
            if not 750000000 <= hz <= 950000000 or bw not in (1, 2):
                raise ValueError("Unsupported receiver setting")
            tune = hz, bw
        result = Future()
        # Reject simultaneous captures. A request waiting behind a long foreground
        # operation expires before it can change the receiver.
        with self.lock:
            if self.station.halt.is_set() or self.pending is not None:
                return 409, {"error": "Receiver busy or closing"}
            self.pending = result
            self.station.commands.put(
                (
                    "background_ring",
                    (result, tune, time.monotonic() + 8, measurements[url.path]),
                )
            )
        try:
            return 200, result.result(timeout=75)
        except TimeoutError:
            result.cancel()
            return 503, {"error": "Capture timed out or no fresh ring was available"}
        finally:
            with self.lock:
                if result.done() and self.pending is result:
                    self.pending = None

    def close(self):
        with self.lock:
            if self.pending:
                self.pending.cancel()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.descriptor.unlink(missing_ok=True)

    def capture(self, result, tune, deadline, measurement="ring"):
        if not result.set_running_or_notify_cancel():
            return
        try:
            if (
                self.station.halt.is_set()
                or time.monotonic() > deadline
                or self.station.sweep
            ):
                raise RuntimeError("Receiver busy, surveying or closing")
            port = self.station.ports.get("lcd")
            if port is None:
                raise RuntimeError("Heltec offline")
            payload = self.measure(port, tune, measurement)
        except Exception as exc:
            result.set_exception(exc)
        else:
            result.set_result(payload)
        finally:
            with self.lock:
                if self.pending is result:
                    self.pending = None

    def measure(self, port, tune, measurement):
        from bench_tools import (
            fresh_full_ring,
            heltec_fft_scale,
            read_receiver_trace,
            reply,
        )

        def setting(expected=None):
            end = time.monotonic() + 5
            while True:
                fields = reply(port, "nativeinfo", "NATIVE ").split()
                actual = tuple(map(int, fields[3:5]))
                if (
                    int(fields[1]) == 0
                    and int(fields[2])
                    and (expected is None or actual == expected)
                ):
                    return actual
                if time.monotonic() >= end:
                    raise RuntimeError("Heltec tuning readback did not settle")
                time.sleep(0.15)

        def apply(target):
            hz, bw = target
            if reply(port, f"ntune {hz} {bw}", "NTUNE ", 8) != "NTUNE 0":
                raise RuntimeError("Heltec rejected receiver setting")
            setting(target)

        original = setting()
        target = tune or original
        try:
            if target != original:
                apply(target)
            if measurement == "ring":
                data = fresh_full_ring(port, self.station.halt.is_set)
                data.update(heltec_fft_scale(target[1]))
            else:
                data = read_receiver_trace(port, measurement)
            setting(target)
            return dict(center_hz=target[0], bandwidth_mhz=target[1], **data)
        finally:
            if target != original:
                apply(original)
