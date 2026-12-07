"""Bench operations for the two USB-attached HaLow radios."""

import hashlib
import json
import os
import secrets
import statistics
import tempfile
import time
import zlib
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from compare_ring_spectra import spectra_for_change


def reply(port, cmd, prefix, timeout=5):
    try:
        return port.query(cmd, prefix, timeout)[-1]
    except TimeoutError:
        if cmd not in ("linkstate", "linkid", "nativeinfo", "rawiq", "linkstop"):
            raise
        return port.query(cmd, prefix, timeout)[-1]


def check_cancel(stop):
    if stop():
        raise InterruptedError("Test cancelled")


@contextmanager
def network(heltec, xiao, stop, note, beacon_only=False, beacon_tus=None, *, ssid=None, passphrase=None):
    ports = (heltec, xiao)

    def address(port):
        fields = reply(port, "linkid", "LINK ID ").split()
        if fields[2] != "0" or len(bytes.fromhex(fields[3])) != 6:
            raise ValueError("Could not read active HaLow interface address")
        return fields[3]

    ap_address = "000000000000"
    ssid = "Duo-" + secrets.token_hex(4) if ssid is None else ssid
    key = secrets.token_hex(16) if passphrase is None else passphrase
    # The serial console separates arguments on whitespace.
    if not 1 <= len(ssid) <= 31 or not all("!" <= c <= "~" for c in ssid):
        raise ValueError("SSID requires 1-31 printable ASCII characters without spaces")
    if len(key) != 32 or not all("!" <= c <= "~" for c in key):
        raise ValueError("The installed firmware requires 32 printable ASCII passphrase characters without spaces")
    started = []
    try:
        # The SDR console tunes the PHY directly. Align its actual channel before
        # handing it back to the SDK's network interface and channel cache.
        status = xiao.query("tune 914500000 1 1 0")
        if not any("TUNE 914500000 1 1 0 0 " in s for s in status):
            raise ValueError("XIAO did not accept the test channel")
        if (
            not beacon_only
            and reply(heltec, "ntune 914500000 1", "NTUNE ", 10) != "NTUNE 0"
        ):
            raise ValueError("Heltec did not accept the test channel")
        for index in (1,) if beacon_only else (1, 0):
            check_cancel(stop)
            port = ports[index]
            # Also clean up a start whose USB acknowledgement was lost.
            started.append(port)
            cmd = f"linkstart {ssid} {key} {ap_address}"
            if index == 1 and beacon_tus is not None:
                cmd += f" {int(beacon_tus)}"
            answer = reply(port, cmd, "LINK START ", 25)
            if answer != "LINK START 0":
                raise ValueError(
                    f"{('Heltec station', 'XIAO access point')[index]} returned {answer}"
                )
            if index == 1:
                ap_address = address(port)
        if not beacon_only:
            note("Associating with the paired XIAO at 914.500 MHz")
            deadline = time.monotonic() + 50
            while reply(heltec, "linkstate", "LINK STATE ") != "LINK STATE 1 2":
                check_cancel(stop)
                if time.monotonic() > deadline:
                    h = reply(heltec, "linkdiag", "LINK DIAG ").split()
                    a = reply(xiao, "linkdiag", "LINK DIAG ").split()
                    raise TimeoutError(
                        f"Association timed out. Paired AP scan reports {h[3]}, "
                        f"STA event {h[2]}, AP peer state {a[5]}, AP channel {a[7]}."
                    )
                time.sleep(0.25)
            sta_address = address(heltec)
            if reply(xiao, f"linkpeer {sta_address}", "LINK PEER ") != "LINK PEER 0":
                raise ValueError("Could not bind the paired station")
        yield
    finally:
        errors = []
        for port in reversed(started):
            try:
                if reply(port, "linkstop", "LINK STOP ", 15) != "LINK STOP 0":
                    errors.append("radio rejected stop")
            except (ValueError, TimeoutError, OSError) as exc:
                errors.append(str(exc))
        if errors:
            raise RuntimeError("Test network shutdown: " + ", ".join(errors))


def deliver(tx, rx, seq, block, stop):
    accepted = False
    for attempt in range(4):
        check_cancel(stop)
        result = reply(tx, f"linkput {seq} {block.hex()}", "LINK PUT ")
        if result != "LINK PUT 0":
            time.sleep(0.1)
            continue
        accepted = True
        end = time.monotonic() + 0.85
        while time.monotonic() < end:
            check_cancel(stop)
            line = reply(rx, "linkget", "LINK ")
            fields = line.split()
            if (
                len(fields) == 4
                and fields[:2] == ["LINK", "DATA"]
                and int(fields[2]) == seq
            ):
                received = bytes.fromhex(fields[3])
                if received != block:
                    raise ValueError(f"Payload mismatch at block {seq}")
                return received, attempt
            time.sleep(0.012)
    if not accepted:
        raise RuntimeError(f"Sender rejected block {seq} on every attempt ({result})")
    raise TimeoutError(f"No matching frame arrived over HaLow for block {seq}")


def transfer(tx, rx, source, destination, stop, note):
    src, dst = Path(source), Path(destination)
    if src.resolve() == dst.resolve():
        raise ValueError("Choose a different received-file path")
    size = src.stat().st_size
    if not size:
        raise ValueError("Choose a nonempty file for an over-the-air test")
    sent_hash, recv_hash = hashlib.sha256(), hashlib.sha256()
    seq = 0
    total = retries = 0
    tmp = None
    start = time.monotonic()
    last = start
    try:
        with (
            src.open("rb") as reader,
            tempfile.NamedTemporaryFile(dir=dst.parent, delete=False) as writer,
        ):
            tmp = Path(writer.name)
            while block := reader.read(128):
                got, extra = deliver(tx, rx, seq, block, stop)
                writer.write(got)
                sent_hash.update(block)
                recv_hash.update(got)
                retries += extra
                total += len(got)
                seq += 1
                if time.monotonic() - last >= 1:
                    note(f"Received {total:,} of {size:,} bytes")
                    last = time.monotonic()
        if total != size or sent_hash.digest() != recv_hash.digest():
            raise ValueError("File size or SHA-256 mismatch")
        os.replace(tmp, dst)
    finally:
        if tmp and tmp.exists():
            tmp.unlink()
    return dict(
        bytes=total,
        blocks=seq,
        retries=retries,
        sha256=recv_hash.hexdigest(),
        elapsed_s=round(time.monotonic() - start, 3),
        received_file=str(dst),
    )


def latency(heltec, xiao, stop):
    durations = []
    retries = 0
    for i in range(12):
        token = secrets.token_bytes(24)
        start = time.monotonic()
        received, a = deliver(heltec, xiao, i * 2, token, stop)
        _, b = deliver(xiao, heltec, i * 2 + 1, received, stop)
        durations.append(round(1000 * (time.monotonic() - start), 2))
        retries += a + b
    return dict(
        round_trips=len(durations),
        median_ms=statistics.median(durations),
        max_ms=max(durations),
        retries=retries,
        samples_ms=durations,
    )


def research_reply(port, command):
    # A short, separate acknowledgement terminates the USB transfer even when
    # the preceding reply ends exactly on a USB packet boundary.
    lines = port.query(command + "\npanelstats", "PANEL ", 8)
    return lines[:-1]


def read_full_ring(port):
    lines = research_reply(port, "fullring")
    if not lines:
        raise ValueError("Missing Heltec ring acknowledgement")
    if lines[-1] == "FULLEND busy":
        return None
    if lines[-1] != "FULLEND ok":
        raise ValueError(f"Heltec full-ring read returned {lines[-1]}")
    meta = next(s.split() for s in lines if s.startswith("FULLMETA "))
    data = bytearray()
    for line in lines:
        if line.startswith("FULLROW "):
            _, offset, hexdata = line.split()
            if int(offset) != len(data):
                raise ValueError("Missing or out-of-order Heltec ring block")
            data.extend(bytes.fromhex(hexdata))
    if len(data) != 7200 or zlib.crc32(data) != int(meta[4], 16):
        raise ValueError("Heltec full ring failed length or CRC verification")
    return dict(
        start_us=int(meta[1]),
        end_us=int(meta[2]),
        cursor=int(meta[3]),
        crc32=meta[4],
        data=bytes(data),
    )


def read_receiver_trace(port, mode):
    import struct

    commands = {"clock": "clocktrace", "detect": "detecttrace"}
    lines = research_reply(port, commands[mode])
    trailer = [line for line in lines if line.startswith("TRACEEND ")]
    if trailer != ["TRACEEND ok"]:
        raise ValueError(
            "Heltec trace returned " + (", ".join(trailer) or "no completion marker")
        )
    headers = [line.split() for line in lines if line.startswith("TRACEMETA ")]
    if len(headers) != 1:
        raise ValueError("Missing or ambiguous Heltec trace header")
    meta = headers[0]
    _, kind, start, count, crc = meta
    data = bytearray()
    for line in lines:
        if line.startswith("TRACEROW "):
            _, offset, payload = line.split()
            if int(offset) * 20 != len(data):
                raise ValueError("Missing or out-of-order trace data")
            data.extend(bytes.fromhex(payload))
    if (
        kind != mode
        or not 0 < int(count) <= 768
        or len(data) != 20 * int(count)
        or zlib.crc32(data) != int(crc, 16)
    ):
        raise ValueError("Trace identity, length or CRC mismatch")
    rows = list(struct.iter_unpack("<5I", data))
    if any(b < a for a, b, *_ in rows) or any(
        rows[i][0] < rows[i - 1][1] for i in range(1, len(rows))
    ):
        raise ValueError("Invalid SPI read timestamps")
    columns = ["begin_us", "end_us"] + (
        ["cursor"] if mode == "clock" else ["stf", "ltf", "last_detector_tick"]
    )
    return dict(
        mode=mode,
        start_us=int(start),
        crc32=crc,
        columns=columns,
        rows=[r[: len(columns)] for r in rows],
    )


def heltec_fft_scale(bandwidth_mhz):
    if bandwidth_mhz not in (1, 2):
        return {}
    nominal = bandwidth_mhz * 1_000_000
    return dict(nominal_complex_samples_per_s=nominal, fft128_bin_hz=nominal / 128)


def fresh_full_ring(port, stop, reader=read_full_ring):
    baseline = None
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        check_cancel(stop)
        ring = reader(port)
        if ring:
            if baseline is not None and ring["crc32"] != baseline["crc32"]:
                data = ring.pop("data")
                changed = np.frombuffer(data, dtype="<u4") != np.frombuffer(
                    baseline["data"], dtype="<u4"
                )
                edges = np.flatnonzero(np.diff(np.r_[False, changed, False]))
                ring["baseline_crc32"] = baseline["crc32"]
                ring["changed_pairs"] = int(changed.sum())
                ring["changed_ranges_start_end_exclusive"] = edges.reshape(
                    -1, 2
                ).tolist()
                pairs = np.frombuffer(data, dtype="<i2").reshape(-1, 2)[:, ::-1]
                ring["iq_iq16_memory_order"] = pairs.tolist()
                ring["hann128_memory_spectra"] = spectra_for_change(
                    pairs[:, ::-1], changed, ring["cursor"]
                )
                return ring
            baseline = ring
        time.sleep(0.15)
    raise TimeoutError("No changed, stable full ring within 25 seconds")


def packet_study(heltec, xiao, stop, note):
    """Record RF metadata from the same received buffer as each verified payload."""
    radios = {"Heltec": heltec, "XIAO": xiao}

    def poll(name):
        port = radios[name]
        if name == "Heltec":
            lines = research_reply(port, "linkmeta")
        else:
            lines = port.query("linkmeta\nlinkstate", "LINK STATE ", 5)[:-1]
        response = next((line for line in lines if line.startswith("LINK ")), "")
        if response == "LINK EMPTY":
            return None
        fields = response.split()
        if len(fields) != 13 or fields[:2] != ["LINK", "META"]:
            raise ValueError("Packet metadata requires current firmware on both radios")
        keys = (
            "sequence",
            "callback_us",
            "driver_ms",
            "radio_fields",
            "rssi_dbm",
            "noise_dbm",
            "frequency_100khz",
            "bandwidth_mhz",
            "tid",
            "vif",
        )
        record = dict(zip(keys, map(int, fields[2:12])))
        return record, bytes.fromhex(fields[12])

    rows = []
    plan = [(rx, n) for _ in range(8) for rx in radios for n in (8, 32, 64, 128)]
    secrets.SystemRandom().shuffle(plan)
    start_seq = secrets.randbelow(0x7FFFFFFF)
    for name in radios:
        if poll(name) is not None:
            raise ValueError("Unexpected frame before the first study probe")
    for i, (receiver, size) in enumerate(plan):
        check_cancel(stop)
        transmitter = "XIAO" if receiver == "Heltec" else "Heltec"
        seq = start_seq + i
        token = secrets.token_bytes(size)
        row = dict(receiver=receiver, transmitter=transmitter, bytes=size, sequence=seq)
        ack = reply(radios[transmitter], f"linkput {seq} {token.hex()}", "LINK PUT ")
        row["status"] = ack
        if ack == "LINK PUT 0":
            row["status"] = "timeout"
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                check_cancel(stop)
                frame = poll(receiver)
                if frame is None or frame[0]["sequence"] != seq:
                    time.sleep(0.01)
                    continue
                fields, received = frame
                if received != token:
                    raise ValueError(f"Received bytes differ at sequence {seq}")
                row.update(
                    fields,
                    status="verified",
                    payload_sha256=hashlib.sha256(token).hexdigest(),
                )
                break
        rows.append(row)
        if (i + 1) % 16 == 0:
            note(f"Completed {i + 1} of {len(plan)} packet probes")
    return dict(center_hz=914500000, configured_bw_mhz=1, rows=rows)


def read_iq(port):
    fields = reply(port, "rawiq", "RAWIQ ").split()
    if int(fields[1]) == 0:
        return None
    raw = bytes.fromhex(fields[5])
    if len(raw) != 512 or zlib.crc32(raw) != int(fields[4], 16):
        raise ValueError("Heltec raw I/Q length or CRC failed")
    lanes = np.frombuffer(raw, dtype="<i2").reshape(128, 2)
    iq = lanes[:, ::-1].copy()
    c = iq[:, 0].astype(float) + 1j * iq[:, 1]
    power = abs(np.fft.fftshift(np.fft.fft(c * np.hanning(128)))) ** 2
    peak = int(power.argmax()) - 64
    extra = {}
    if len(fields) >= 11:
        mask = int(fields[7])
        extra["phy_stats_device_ms"] = int(fields[6])
        extra["phy_offset_raw"] = {
            f"0x{0x3017 + i:04x}": int(fields[8 + i])
            for i in range(3)
            if mask & (1 << i)
        }
    centered = (c - c.mean()) * np.hanning(128)
    ac_power = abs(np.fft.fftshift(np.fft.fft(centered))) ** 2
    ac_peak = int(ac_power.argmax()) - 64 if ac_power.max() > 0 else None
    return dict(
        device_ms=int(fields[1]),
        center_hz=int(fields[2]),
        bandwidth_mhz=int(fields[3]),
        crc32=fields[4],
        peak_bin=peak,
        peak_cycles_per_sample=peak / 128,
        **heltec_fft_scale(int(fields[3])),
        dc_removed_peak_bin=ac_peak,
        mean_power_fraction=round(float(abs(c.mean()) ** 2 / np.mean(abs(c) ** 2)), 6),
        rms_counts=round(float(np.sqrt(np.mean(abs(c) ** 2))), 2),
        dc_i_counts=round(float(c.real.mean()), 2),
        dc_q_counts=round(float(c.imag.mean()), 2),
        iq_iq16=iq.tolist(),
        **extra,
    )


def capture_study(heltec, xiao, stop, note):
    rows = []
    windows = []
    seen = set()

    def sample(label, hz, seconds):
        check_cancel(stop)
        note(f"{label} at {hz / 1e6:.3f} MHz")
        if reply(heltec, f"ntune {hz} 1", "NTUNE ", 10) != "NTUNE 0":
            raise ValueError("Heltec rejected research center")
        until = time.monotonic() + seconds
        last = None
        while time.monotonic() < until:
            check_cancel(stop)
            f = reply(heltec, "nativeinfo", "NATIVE ").split()
            if int(f[2]) and int(f[3]) == hz and int(f[2]) != last:
                last = int(f[2])
                rows.append(
                    dict(
                        condition=label,
                        center_hz=hz,
                        device_ms=last,
                        noise_dbm=int(f[5]),
                        stf=int(f[6]),
                        ltf=int(f[7]),
                        psdu=int(f[8]),
                    )
                )
                if int(f[12]) and (f[12], f[13]) not in seen:
                    c = read_iq(heltec)
                    if (
                        c
                        and c["center_hz"] == hz
                        and (str(c["device_ms"]), c["crc32"]) not in seen
                    ):
                        seen.add((str(c["device_ms"]), c["crc32"]))
                        c["condition"] = label
                        windows.append(c)
            time.sleep(0.25)

    sample("Before beacon", 914500000, 10)
    with network(heltec, xiao, stop, note, beacon_only=True):
        for center in (914500000, 914250000, 914750000, 914500000):
            sample("XIAO beacon", center, 12)
    sample("After beacon", 914500000, 10)
    return dict(
        beacon_center_hz=914500000, iq_columns=["I", "Q"], samples=rows, windows=windows
    )


def save_result(path, result):
    destination = Path(path)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=destination.parent, delete=False
        ) as f:
            tmp = Path(f.name)
            json.dump(result, f, indent=2)
        os.replace(tmp, destination)
    finally:
        if tmp and tmp.exists():
            tmp.unlink()
