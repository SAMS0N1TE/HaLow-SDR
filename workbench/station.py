"""Serial transport and measured records for the two receivers."""

import math
import queue
import re
import struct
import threading
import time
import zlib
from decimal import Decimal
import numpy as np
import serial
import bench_tools
from radio_bridge import ReceiverBridge

PRESETS = {
    "915 MHz bench": (915000000, 1),
    "US lower channel": (903500000, 1),
    "US middle channel": (914500000, 1),
    "US upper channel": (926500000, 1),
    "915 MHz wide": (915000000, 2),
    "935.9 MHz reference": (935900000, 1),
}
VIEWS = (
    "Card registers",
    "SPI timing",
    "Chip clock",
    "Noise history",
    "Training fields",
    "Baseband spectrum",
    "Spectral history",
    "I/Q phase plane",
    "RAM stability",
    "Heltec receiver",
    "Heltec spectrum",
    "Receiver comparison",
    "Heltec waterfall",
    "Heltec I/Q",
)


def frequency(text):
    m = re.fullmatch(r"(\d+(?:\.\d+)?|\.\d+)\s*(MHz|kHz|Hz)?", text.strip(), re.I)
    if not m:
        raise ValueError("Enter a frequency, for example 915.25 MHz.")
    hz = Decimal(m[1]) * {"mhz": 1000000, "khz": 1000, "hz": 1}[(m[2] or "MHz").lower()]
    if hz != int(hz) or not 750000000 <= hz <= 950000000:
        raise ValueError("Use a whole-Hz center from 750 to 950 MHz.")
    return int(hz)


class Port:
    def __init__(self, name):
        self.usb = serial.Serial(
            port=None, baudrate=115200, timeout=0.12, write_timeout=1
        )
        self.usb.port = name
        self.usb.dtr = self.usb.rts = False
        self.usb.open()
        self.usb.reset_input_buffer()
        self.tail = b""

    def send(self, cmd):
        self.usb.write(cmd.encode("ascii") + b"\n")

    def query(self, cmd, stop="DONE", timeout=3):
        self.send(cmd)
        lines = []
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.tail += self.usb.read(max(1, self.usb.in_waiting))
            while b"\n" in self.tail:
                raw, self.tail = self.tail.split(b"\n", 1)
                s = raw.rstrip(b"\r").decode("ascii", "replace")
                if s == stop:
                    return lines
                if s.startswith(stop) and stop != "DONE":
                    return lines + [s]
                lines.append(s)
        raise TimeoutError("No reply to " + cmd.split()[0])

    def close(self):
        self.usb.close()


def get_stats(port):
    lines = port.query("stats 2")
    line = next((s[s.index("STATS 2 ") :] for s in lines if "STATS 2 " in s), None)
    if line is None:
        raise ValueError("Missing upper-PHY statistics")
    _, _, tm, n, raw = line.split()
    data = bytes.fromhex(raw)
    if len(data) != int(n):
        raise ValueError("Truncated upper-PHY reply")
    pos = 0
    tags = {}
    while pos < len(data):
        tag, length = struct.unpack_from("<HH", data, pos)
        pos += 4
        if not length or pos + length > len(data):
            raise ValueError("Invalid statistic length")
        tags[tag] = data[pos : pos + length]
        pos += length
    fields = {
        "hz": 0x3007,
        "bw": 0x3008,
        "noise": 0x3070,
        "stf": 0x3013,
        "ltf": 0x3014,
        "psdu": 0x3016,
        "nb_count": 0x306C,
        "offset": 0x306D,
        "power": 0x306E,
    }
    row = {
        k: int.from_bytes(tags[t], "little", signed=k in ("noise", "offset", "power"))
        for k, t in fields.items()
    }
    row["t_us"] = int(tm)
    return row


def get_ring(port):
    lines = port.query("ring", timeout=4)
    meta = next(l.split() for l in lines if l.startswith("RINGMETA "))
    if int(meta[5], 16) != 0x8030932C or int(meta[6]) != 1800:
        raise ValueError("Unexpected ring layout")
    parts = {
        int(l.split()[1]): bytes.fromhex(l.split()[2])
        for l in lines
        if l.startswith("RING ")
    }
    data = b"".join(parts[k] for k in sorted(parts))
    digest = next(l.split() for l in lines if l.startswith("RINGCRC "))
    checksum = zlib.crc32(data)
    if len(data) != 7200 or int(digest[2]) != 7200 or checksum != int(digest[1], 16):
        raise ValueError("Ring CRC or length failed")
    stable = meta[8] == meta[10] and meta[11:13] == meta[15:17]
    cursor = int(meta[8])
    return checksum, data, cursor, stable


def analyze(data, cursor):
    lanes = np.frombuffer(data, dtype="<i2").reshape(-1, 2)
    sig = np.roll(lanes[:, 1].astype(float) + 1j * lanes[:, 0], -(cursor % 1800))
    # Average periodograms over contiguous 256-sample windows, then average power in four-bin bands.
    fft = np.fft.fftshift(
        np.fft.fft(sig[:1792].reshape(7, 256) * np.hanning(256), axis=1), axes=1
    )
    periodogram = (abs(fft) ** 2).mean(axis=0)
    power = periodogram.reshape(64, 4).mean(axis=1)
    if power.max() <= 0:
        raise ValueError("Ring is flat")
    db = 10 * np.log10(np.maximum(power, 1e-20) / power.max())
    samples = sig[np.linspace(0, len(sig) - 1, 32, dtype=int)]
    xy = np.column_stack((samples.real, samples.imag))
    scale = max(1, float(np.abs(xy).max()))
    fine = periodogram.reshape(128, 2).mean(axis=1)
    fine = np.clip(np.rint(-10 * np.log10(np.maximum(fine, 1e-20) / fine.max())), 0, 60)
    return {
        "fine_bins": fine.astype("uint8").tolist(),
        "bins": np.clip(np.rint(-db), 0, 60).astype("uint8").tolist(),
        "xy": np.clip(np.rint(127.5 + 127.5 * xy / scale), 0, 255)
        .astype("uint8")
        .flatten()
        .tolist(),
        "scale": int(scale),
        "rms": round(float(np.sqrt(np.mean(abs(sig) ** 2))), 2),
    }


class Station(threading.Thread):
    def __init__(self, lcd, node, events, *, background=False):
        # A background capture may need to restore the radio after the window closes.
        super().__init__(daemon=not background)
        self.names = {"lcd": lcd, "node": node}
        self.ports = {}
        self.retry = {}
        self.events = events
        self.commands = queue.Queue()
        self.halt = threading.Event()
        self.cancel_test = threading.Event()
        self.hz, self.bw = PRESETS["915 MHz bench"]
        self.previous = None
        self.fingerprint = None
        self.last_ring = 0
        self.last_sweep = 0
        self.native_capture = None
        self.native_stamp = None
        self.compare_hz = None
        self.sweep = False
        self.sweep_index = 0
        self.sweep_target = "Both"
        self.last_detector = None
        self.background = background
        self.bridge = None

    def event(self, kind, **values):
        event = {"kind": kind, "time": time.time(), **values}
        if self.bridge:
            self.bridge.publish(event)
        self.events.put(event)

    def tune(self, p, hz, bw):
        lines = p.query(f"tune {hz} {bw} 1 0")
        match = next(
            (
                re.search(r"TUNE (\d+) (\d+) (\d+) (\d+) (\d+) (\d+)", l)
                for l in lines
                if "TUNE " in l
            ),
            None,
        )
        if not match or int(match[5]) != 0:
            self.event("message", text=f"Radio rejected {hz / 1e6:.6f} MHz / {bw} MHz")
            return
        self.hz, self.bw = hz, bw
        self.previous = None
        self.last_detector = None
        baseline, _, _, stable = get_ring(p)
        self.fingerprint = baseline if stable else None
        self.last_ring = time.monotonic()
        if "lcd" in self.ports:
            self.ports["lcd"].send("clear")
        self.event("tuned", hz=hz, bw=bw)

    def connect(self, role, port=None):
        if time.monotonic() < self.retry.get(role, 0):
            return
        self.retry[role] = time.monotonic() + 4
        p = port if port is not None else Port(self.names[role])
        try:
            if role == "lcd":
                p.query("info", "DUO 1 ")
                try:
                    self.fine_lcd = p.query("duover", "DUOVER ", 1)[-1] == "DUOVER 2"
                except TimeoutError:
                    self.fine_lcd = False
                p.send("clear")
            else:
                get_stats(p)
                ack = p.query("ate 00001c8101000000ffff000001")
                if not any("ATE status=0" in l for l in ack):
                    self.event("message", text="Medium evaluation unavailable")
                self.tune(p, self.hz, self.bw)
            self.ports[role] = p
        except Exception:
            p.close()
            raise
        self.event("link", role=role, up=True, text=self.names[role] + " connected")

    def read_lcd(self, p):
        fields = p.query("info", "DUO 1 ")[-1].split()
        _, _, page, seq, ok, bad, chip, otp, boot, clock, ticks, host, us, khz, live = (
            fields
        )
        self.event(
            "local",
            page=int(page),
            seq=int(seq),
            ok=int(ok),
            bad=int(bad),
            chip=chip,
            otp=otp,
            boot=boot,
            clock=clock,
            ticks=int(ticks),
            host=int(host),
            us=int(us),
            khz=int(khz),
            live=int(live),
        )

        f = p.query("nativeinfo", "NATIVE ")[-1].split()
        state, ms, hz, bw, noise, stf, ltf, psdu, pwr, srate, lrate, cap = map(
            int, f[1:13]
        )
        if state != 0 or not ms:
            return
        if ms != self.native_stamp:
            self.native_stamp = ms
            self.event(
                "heltec_rf",
                hz=hz,
                bw=bw,
                noise=noise,
                stf=stf,
                ltf=ltf,
                psdu=psdu,
                power=pwr,
                stf_rate=srate if srate >= 0 else None,
                ltf_rate=lrate if lrate >= 0 else None,
                t_us=ms * 1000,
            )
        if cap and (cap, f[13]) != self.native_capture:
            g = p.query("nativeiq", "NATIVEIQ ")[-1].split()
            if int(g[1]) == cap and g[2] == f[13]:
                self.native_capture = (cap, g[2])
                fine = {}
                if self.fine_lcd:
                    raw = bench_tools.read_iq(p)
                    if raw and raw["device_ms"] == cap and raw["crc32"] == g[2]:
                        a = np.asarray(raw["iq_iq16"])
                        signal = a[:, 0] + 1j * a[:, 1]
                        power = (
                            abs(
                                np.fft.fftshift(np.fft.fft(signal * np.hanning(len(a))))
                            )
                            ** 2
                        )
                        fine["fine_bins"] = (
                            np.clip(
                                np.rint(
                                    -10
                                    * np.log10(np.maximum(power, 1e-20) / power.max())
                                ),
                                0,
                                60,
                            )
                            .astype(int)
                            .tolist()
                        )
                self.event(
                    "heltec_capture",
                    **fine,
                    hz=hz,
                    bw=bw,
                    crc=g[2],
                    bins=list(bytes.fromhex(g[3])),
                    xy=list(bytes.fromhex(g[4])),
                    scale=int(f[14]),
                    capture_age_ms=max(0, ms - cap),
                )

    def tune_heltec(self, hz, bw):
        p = self.ports["lcd"]
        ans = p.query(f"ntune {hz} {bw}", "NTUNE ", timeout=10)[-1]
        if ans != "NTUNE 0":
            self.event(
                "message", text=f"Heltec rejected {hz / 1e6:.6f} MHz / {bw} MHz ({ans})"
            )
        else:
            self.event("heltec_tuned", hz=hz, bw=bw)
            self.native_capture = None

    def read_node(self, p):
        row = get_stats(p)
        if (row["hz"], row["bw"]) != (self.hz, self.bw):
            raise ValueError("Firmware channel readback differs from requested setting")
        prev = self.previous
        for field in ("stf", "ltf"):
            row[field + "_rate"] = None
            if prev:
                dt = (row["t_us"] - prev["t_us"]) / 1e6
                if 0 < dt < 4 and row[field] >= prev[field]:
                    row[field + "_rate"] = round((row[field] - prev[field]) / dt, 1)
        row["detector_updated"] = bool(prev and row["nb_count"] > prev["nb_count"])
        self.previous = row
        self.event("rf", **row)
        lcd = self.ports.get("lcd")
        if lcd:
            rates = [
                round(row[k]) if row[k] is not None else -99999
                for k in ("stf_rate", "ltf_rate")
            ]
            lcd.send(
                "rf %d %d %d %d %d %d"
                % (row["hz"], row["bw"], row["noise"], *rates, row["psdu"])
            )
        if time.monotonic() - self.last_ring >= 2.2:
            self.last_ring = time.monotonic()
            key, data, cursor, stable = get_ring(p)
            if stable and self.fingerprint is not None and key != self.fingerprint:
                frame = analyze(data, cursor)
                self.event("capture", hz=self.hz, bw=self.bw, crc=f"{key:08x}", **frame)
                if lcd:
                    lcd.send(
                        f"{'iq2' if self.fine_lcd else 'iq'} {self.hz} {self.bw} "
                        + bytes(
                            frame["fine_bins"] if self.fine_lcd else frame["bins"]
                        ).hex()
                        + " "
                        + bytes(frame["xy"]).hex()
                    )
            if stable:
                self.fingerprint = key

    def run_survey_step(self):
        if not self.sweep or time.monotonic() - self.last_sweep < 5:
            return
        self.last_sweep = time.monotonic()
        h = (903500000, 914500000, 926500000)[self.sweep_index]
        self.sweep_index = (self.sweep_index + 1) % 3
        for role, name in (("lcd", "Heltec"), ("node", "XIAO")):
            if self.sweep_target not in ("Both", name) or role not in self.ports:
                continue
            try:
                if role == "lcd":
                    self.tune_heltec(h, 1)
                else:
                    self.tune(self.ports[role], h, 1)
            except (
                OSError,
                ValueError,
                TimeoutError,
                IndexError,
                StopIteration,
            ) as exc:
                self.event("message", text=f"{name} survey tune failed: {exc}")

    def bench(self, action, source="", destination="", reverse=False):
        self.sweep = False
        note = lambda s: self.event("message", text=s)
        stop = lambda: self.halt.is_set() or self.cancel_test.is_set()
        try:
            h, x = self.ports.get("lcd"), self.ports.get("node")
            if not h or (action not in ("raw", "fullring") and not x):
                raise ValueError(
                    "Connect the required receiver(s) before starting the test"
                )
            if action == "raw":
                result = bench_tools.read_iq(h)
                if not result:
                    raise ValueError("Heltec is waiting for a fresh I/Q capture")
                bench_tools.save_result(destination, result)
                note(f"Saved 128 CRC-verified complex samples to {destination}")
                return
            f = bench_tools.reply(h, "nativeinfo", "NATIVE ").split()
            if int(f[1]) or not int(f[2]):
                raise ValueError("Waiting for Heltec tuning readback")
            saved_hz, saved_bw = int(f[3]), int(f[4])
            if action == "fullring":
                result = bench_tools.fresh_full_ring(h, stop)
                after = bench_tools.reply(h, "nativeinfo", "NATIVE ").split()
                if after[3:5] != f[3:5]:
                    raise ValueError("Heltec tuning changed during capture")
                result.update(center_hz=saved_hz, bandwidth_mhz=saved_bw)
                result.update(bench_tools.heltec_fft_scale(saved_bw))
                bench_tools.save_result(destination, result)
                note(f"Saved 1,800 verified complex pairs to {destination}")
                return
            try:
                if action == "study":
                    result = bench_tools.capture_study(h, x, stop, note)
                    bench_tools.save_result(destination, result)
                    note(
                        f"Saved {len(result['windows'])} raw windows and {len(result['samples'])} readings to {destination}"
                    )
                else:
                    with bench_tools.network(h, x, stop, note):
                        if action == "packets":
                            result = bench_tools.packet_study(h, x, stop, note)
                            bench_tools.save_result(destination, result)
                            count = sum(
                                r["status"] == "verified" for r in result["rows"]
                            )
                            note(
                                f"Verified {count} of {len(result['rows'])} packets. Saved per-packet readings to {destination}"
                            )
                        elif action == "transfer":
                            tx, rx = (x, h) if reverse else (h, x)
                            result = bench_tools.transfer(
                                tx, rx, source, destination, stop, note
                            )
                            rate = result["bytes"] / max(0.001, result["elapsed_s"])
                            note(
                                f"Verified {result['bytes']:,} bytes, {rate:,.0f} B/s end-to-end, {result['retries']} retries. SHA-256 {result['sha256']}"
                            )
                        else:
                            result = bench_tools.latency(h, x, stop)
                            bench_tools.save_result(destination, result)
                            note(
                                f"12 verified round trips. Median {result['median_ms']:.1f} ms, max {result['max_ms']:.1f} ms including USB."
                            )
            finally:
                try:
                    self.tune_heltec(saved_hz, saved_bw)
                finally:
                    self.tune(x, self.hz, self.bw)
        except (OSError, RuntimeError, ValueError, IndexError, StopIteration) as exc:
            note(f"Bench test: {exc}")
        finally:
            self.event("bench_done")

    def run(self):
        try:
            if self.background:
                try:
                    self.bridge = ReceiverBridge(self)
                except OSError as exc:
                    self.event("message", text=f"Background measurements unavailable: {exc}")
            while not self.halt.is_set():
                for role in ("lcd", "node"):
                    try:
                        if role not in self.ports:
                            self.connect(role)
                        p = self.ports.get(role)
                        if p:
                            (self.read_lcd if role == "lcd" else self.read_node)(p)
                    except (
                        OSError,
                        ValueError,
                        TimeoutError,
                        IndexError,
                        StopIteration,
                        struct.error,
                        KeyError,
                    ) as exc:
                        p = self.ports.pop(role, None)
                        if p:
                            p.close()
                        self.event("link", role=role, up=False, text=str(exc))
                        self.retry[role] = time.monotonic() + 3
                while not self.commands.empty():
                    cmd, args = self.commands.get()
                    try:
                        if cmd == "background_ring":
                            self.bridge.capture(*args)
                        elif cmd == "bench":
                            self.bench(*args)
                        elif cmd == "view":
                            self.ports["lcd"].send(f"view {args[0]}")
                        elif cmd == "tune":
                            self.sweep = False
                            h, b, *selected = args
                            target = selected[0] if selected else "Both"
                            for role, name in (("lcd", "Heltec"), ("node", "XIAO")):
                                if target in ("Both", name) and role not in self.ports:
                                    self.event(
                                        "message",
                                        text=f"{name} offline. Tune was not sent.",
                                    )
                            if target in ("Both", "Heltec") and "lcd" in self.ports:
                                self.tune_heltec(h, b)
                            if target in ("Both", "XIAO") and "node" in self.ports:
                                self.tune(self.ports["node"], h, b)
                        elif cmd == "sweep":
                            self.sweep = args[0]
                            self.sweep_target = args[1] if len(args) > 1 else "Both"
                            self.sweep_index = 0
                            self.last_sweep = 0
                            self.event(
                                "message",
                                text="Three-center survey "
                                + ("running" if self.sweep else "stopped"),
                            )
                    except (
                        KeyError,
                        OSError,
                        ValueError,
                        TimeoutError,
                        IndexError,
                        StopIteration,
                    ) as exc:
                        self.event("message", text=f"{cmd} failed: {exc}")
                self.run_survey_step()
                self.halt.wait(0.6)
        finally:
            for p in self.ports.values():
                p.close()
            if self.bridge:
                self.bridge.close()
