"""Two known FSK words and transmitter-off controls, with finite HackRF transfers."""
import argparse
import os
import shutil
import hashlib
import json
import subprocess
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

import numpy as np
from bench_tools import read_full_ring, read_iq
from research_acquire import phy
from station import Port, get_stats
from xiao_burst import read_xiao

pkg = Path(__file__).resolve().parent
words = {"A": "d3961ac5", "B": "1e4bb239"}
baud = 200000
dev = 100000
tx_rate = 8000000
exe = Path(shutil.which("hackrf_transfer") or "hackrf_transfer")


def waveform(word, long_bursts, tone_control=False, offset_test=False):
    if tone_control:
        t = np.arange(8000) / tx_rate
        f = (-250000 if word == words["A"] else 250000) + 1000000
        phase = 2 * np.pi * f * t
        return (
            np.rint(80 * np.column_stack((np.cos(phase), np.sin(phase))))
            .astype("i1")
            .tobytes()
        )
    bits = np.unpackbits(np.frombuffer(bytes.fromhex(word), np.uint8))
    offset = (
        np.tile(
            np.repeat(2 * bits.astype(int) - 1, tx_rate // baud),
            400 if long_bursts else 10,
        )
        * dev
    )
    if long_bursts:
        offset = np.r_[np.full(16000, 150000), offset]
    if offset_test:
        offset += 800000
    phase = 2 * np.pi * np.cumsum(offset) / tx_rate
    iq = np.rint(80 * np.column_stack((np.cos(phase), np.sin(phase)))).astype("i1")
    return np.vstack((iq, np.zeros((len(iq) // 4, 2), dtype="i1"))).tobytes()


def replay_block(path):
    from scipy.signal import resample

    iq = np.fromfile(path, "<i2").reshape(-1, 2)
    if iq.shape != (160, 2):
        raise ValueError("Expected one bench word of 160 complex samples")
    z = iq[:, 0].astype(float) + 1j * iq[:, 1]
    # One period of captured I/Q, periodically interpolated and translated for the HackRF LO.
    up = resample(z, len(z) * 8) * np.exp(2j * np.pi * np.arange(len(z) * 8) / 8)
    up = up * (110 / max(abs(up)))
    lead = 80 * np.exp(2j * np.pi * 950000 * np.arange(16000) / tx_rate)
    active = np.r_[lead, np.tile(up, 400)]
    gate = np.r_[active, np.zeros(len(active) // 4)]
    return np.rint(np.column_stack((gate.real, gate.imag))).astype("i1").tobytes()


def run(
    out,
    gain,
    long_bursts,
    tone_control=False,
    offset_test=False,
    reverse=False,
    replay=False,
):
    out.mkdir(parents=True, exist_ok=False)
    events, arrays = [], {}
    read_errors = []
    replay_inputs = {}
    with ExitStack() as stack:
        ports = {}
        for label, name in (("Heltec", os.environ["LCD_PORT"]), ("XIAO", os.environ["XIAO_PORT"])):
            port = Port(name)
            stack.callback(port.close)
            ports[label] = port
        readers = {"Heltec": read_full_ring, "XIAO": read_xiao}

        def tuning():
            for attempt in range(3):
                try:
                    return {
                        k: (r["hz"], r["bw"])
                        for k, r in (
                            ("Heltec", phy(ports["Heltec"])),
                            ("XIAO", get_stats(ports["XIAO"])),
                        )
                    }
                except (TimeoutError, ValueError):
                    if attempt == 2:
                        raise
                    time.sleep(0.4)

        before = tuning()
        if set(before.values()) != {(915000000, 1)}:
            raise ValueError(
                f"Expected both receivers at 915 MHz / 1 MHz. Found {before}"
            )
        previous = {}
        previous_short = None
        with tempfile.TemporaryDirectory() as tmp:
            for label in (
                "off-first",
                *(("B", "A") if reverse else ("A", "B")),
                "off-last",
            ):
                tx = None
                if label in words:
                    wave = Path(tmp) / "finite.iq"
                    if replay:
                        name = "XIAO-A.cs16" if label == "A" else "Heltec-B.cs16"
                        source = pkg / "data/hackrf-replay-examples" / name
                        replay_inputs[label] = {
                            "file": name,
                            "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                        }
                        block = replay_block(source)
                    else:
                        block = waveform(
                            words[label], long_bursts, tone_control, offset_test
                        )
                    with wave.open("wb") as f:
                        for _ in range(round(6.4 * 2 * tx_rate / len(block))):
                            f.write(block)
                    log = stack.enter_context((out / f"tx-{label}.txt").open("w"))
                    tx = subprocess.Popen(
                        [
                            str(exe),
                            "-t",
                            str(wave),
                            "-f",
                            str(
                                914000000 if tone_control or offset_test else 915000000
                            ),
                            "-s",
                            str(tx_rate),
                            "-a",
                            "0",
                            "-p",
                            "0",
                            "-x",
                            str(gain),
                        ],
                        stdout=log,
                        stderr=log,
                    )
                start = time.monotonic()
                totals = {k: 0 for k in ports}
                try:
                    while time.monotonic() - start < (6.1 if tx else 3.0):
                        for board, port in ports.items():
                            t = time.monotonic() - start
                            if board == "Heltec" and offset_test:
                                short = read_iq(port)
                                if short and short["crc32"] != previous_short:
                                    if previous_short is not None:
                                        key = f"clip{len(events):04d}"
                                        arrays[key] = np.array(
                                            short["iq_iq16"], dtype="<i2"
                                        )
                                        events.append(
                                            {
                                                "key": key,
                                                "board": "Heltec-window",
                                                "phase": label,
                                                "seconds": round(t, 3),
                                                "crc": short["crc32"],
                                                "samples": 128,
                                            }
                                        )
                                    previous_short = short["crc32"]
                            try:
                                ring = readers[board](port)
                            except (ValueError, StopIteration, TimeoutError) as exc:
                                read_errors.append(
                                    {
                                        "phase": label,
                                        "board": board,
                                        "seconds": round(t, 3),
                                        "error": str(exc),
                                    }
                                )
                                continue
                            if not ring:
                                continue
                            crc = ring["crc32"]
                            raw = np.frombuffer(ring["data"], "<u4")
                            prev = previous.get(board)
                            previous[board] = (crc, raw)
                            if prev is None or prev[0] == crc:
                                continue
                            changed = raw != prev[1]
                            end = min(1800, ring["cursor"])
                            changed[end:] = False
                            boundary = ring["cursor"] % 1800
                            for lo, hi in ((0, boundary), (boundary, 1800)):
                                edges = (
                                    np.flatnonzero(
                                        np.diff(np.r_[False, changed[lo:hi], False])
                                    ).reshape(-1, 2)
                                    + lo
                                )
                                for a, b in edges:
                                    if b - a < 32:
                                        continue
                                    key = f"clip{len(events):04d}"
                                    arrays[key] = (
                                        raw[a:b]
                                        .view("<i2")
                                        .reshape(-1, 2)[:, ::-1]
                                        .copy()
                                    )
                                    events.append(
                                        {
                                            "key": key,
                                            "board": board,
                                            "phase": label,
                                            "seconds": round(t, 3),
                                            "crc": crc,
                                            "cursor": ring["cursor"],
                                            "previous_crc": prev[0],
                                            "start": int(a),
                                            "samples": int(b - a),
                                        }
                                    )
                                    totals[board] += 1
                finally:
                    if tx is not None and tx.wait(timeout=20):
                        raise RuntimeError(f"HackRF transfer error, see tx-{label}.txt")
                print(label, totals, flush=True)
        after = tuning()
        np.savez_compressed(out / "clips.npz", **arrays)
        (out / "run.json").write_text(
            json.dumps(
                {
                    "before": before,
                    "after": after,
                    "baud": baud,
                    "deviation_hz": dev,
                    "tx_vga_db": gain,
                    "long_bursts": long_bursts,
                    "tone_control": tone_control,
                    "reverse": reverse,
                    "replay_inputs": replay_inputs,
                    "fsk_mid_hz": -200000 if offset_test else 0,
                    "words": words,
                    "clips": events,
                    "read_errors": read_errors,
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("--gain", type=int, choices=[0, 8, 16, 22], default=0)
    p.add_argument("--long-bursts", action="store_true")
    p.add_argument("--tone-control", action="store_true")
    p.add_argument("--offset-test", action="store_true")
    p.add_argument("--reverse", action="store_true")
    p.add_argument(
        "--replay",
        action="store_true",
        help="Transmit only the saved bench word captures",
    )
    a = p.parse_args()
    if a.replay and (not a.offset_test or not a.long_bursts or a.tone_control):
        p.error(
            "Replay needs --offset-test and --long-bursts and excludes --tone-control"
        )
    run(
        a.out, a.gain, a.long_bursts, a.tone_control, a.offset_test, a.reverse, a.replay
    )
