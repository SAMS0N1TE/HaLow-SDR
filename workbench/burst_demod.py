"""Offline baseband replay for Duo detector snapshots and interleaved I/Q files."""

import argparse
import csv
import json
import sys
import zlib
from pathlib import Path

import numpy as np


def load_iq(path, rate=None, part=None):
    """Return one contiguous memory span; never concatenate independent captures."""
    suffix = path.suffix.lower()
    if suffix in (".cu8", ".cs16"):
        if not rate or rate < 1:
            raise ValueError("Supply the recorded sample rate with --rate")
        if part is not None:
            raise ValueError("--part applies to detector snapshots")
        if path.stat().st_size % (2 if suffix == ".cu8" else 4):
            raise ValueError("Truncated I/Q pair")
        if suffix == ".cu8":
            # Scale to signed 16-bit PCM while preserving the half-count midpoint.
            a = (np.fromfile(path, np.uint8).astype(np.int16) * 128 - 16320).reshape(
                -1, 2
            )
        else:
            a = np.fromfile(path, "<i2").reshape(-1, 2)
        meta = {"rate_hz": rate, "source": path.name}
    elif suffix == ".json":
        d = json.loads(path.read_text(encoding="utf8"))
        full = "iq_iq16_memory_order" in d
        key = "iq_iq16_memory_order" if full else "iq_iq16"
        if key not in d:
            raise ValueError("This JSON has no original signed I/Q samples")
        raw = np.asarray(d[key])
        if (
            raw.shape != (1800 if full else 128, 2)
            or raw.dtype.kind != "i"
            or np.any((raw < -32768) | (raw > 32767))
        ):
            raise ValueError("Invalid signed I/Q samples")
        a = raw.astype("<i2")
        if zlib.crc32(a[:, ::-1].tobytes()) != int(d["crc32"], 16):
            raise ValueError("Detector CRC mismatch")
        fs = int(d["bandwidth_mhz"]) * 1_000_000
        if fs not in (1_000_000, 2_000_000) or (rate is not None and rate != fs):
            raise ValueError("Sample rate disagrees with the captured bandwidth")
        meta = {
            "rate_hz": fs,
            "center_hz": d["center_hz"],
            "source": path.name,
            "crc32": d["crc32"],
        }
        if full:
            cursor = d["cursor"]
            if not isinstance(cursor, int) or cursor < 0:
                raise ValueError("Invalid detector cursor")
            ranges = d["changed_ranges_start_end_exclusive"]
            changed = np.zeros(1800, bool)
            previous = 0
            for lo, hi in ranges:
                if not previous <= lo < hi <= 1800:
                    raise ValueError("Invalid changed-word ranges")
                changed[lo:hi] = True
                previous = hi
            if int(changed.sum()) != d["changed_pairs"]:
                raise ValueError("Changed-word count mismatch")
            if cursor < 1800:
                changed[cursor:] = False
            # Keep the two sides of the write cursor and the physical memory wrap separate.
            boundary = cursor % 1800
            spans = []
            for low, high in ((0, boundary), (boundary, 1800)):
                edges = np.flatnonzero(np.diff(np.r_[False, changed[low:high], False]))
                spans.extend(
                    (int(l + low), int(h + low))
                    for l, h in edges.reshape(-1, 2)
                    if h - l >= 2
                )
            if not spans:
                raise ValueError("No contiguous changed span with two or more pairs")
            k = (
                max(range(len(spans)), key=lambda i: spans[i][1] - spans[i][0])
                if part is None
                else part
            )
            if not 0 <= k < len(spans):
                raise ValueError(f"Select a --part between 0 and {len(spans) - 1}")
            lo, hi = spans[k]
            a = a[lo:hi]
            meta.update(eligible_spans=spans, selected_part=k, memory_start=lo)
        elif part is not None:
            raise ValueError("A short I/Q window already contains one span")
    else:
        raise ValueError("Use a raw Duo JSON, .cu8 or .cs16 file")
    if len(a) < 2:
        raise ValueError("At least two complex samples are required")
    meta.update(samples=len(a), duration_us=len(a) * 1e6 / meta["rate_hz"])
    return a, meta


def signal(a):
    return a[:, 0].astype(float) + 1j * a[:, 1]


def discriminator(z, fs):
    return np.angle(z[1:] * z[:-1].conj()) * (fs / (2 * np.pi))


def slice_fsk(z, fs, baud, mid_hz, phase, invert=False, deviation_hz=None):
    """Slice complete symbols with a supplied clock and tone midpoint."""
    if not np.isfinite([baud, mid_hz, phase]).all() or not 0 < baud <= fs / 4:
        raise ValueError("Use a finite baud rate with at least four samples per bit")
    period = fs / baud
    if not (0 <= phase < period and -fs / 2 <= mid_hz < fs / 2):
        raise ValueError(
            "Phase must lie in one symbol and midpoint in the recorded passband"
        )
    left = (
        phase
        + np.arange(max(0, int(np.floor((len(z) - phase) / period + 1e-10)))) * period
    )
    if deviation_hz is not None:
        if not np.isfinite(deviation_hz) or not 0 < deviation_hz < fs / 2 - abs(mid_hz):
            raise ValueError("Both FSK tones must be inside the recorded passband")
        if not len(left):
            return ""
        # Compare coherent tone amplitudes in each symbol. Only their magnitudes matter.
        edges = np.rint(np.r_[left, phase + len(left) * period]).astype(int)
        t = -2j * np.pi * np.arange(len(z)) / fs

        def energy(frequency):
            integral = np.r_[0j, np.cumsum(z * np.exp(t * frequency))]
            return np.abs(np.diff(integral[edges]))

        delta = energy(mid_hz + deviation_hz) - energy(mid_hz - deviation_hz)
        return "".join("?" if u == 0 else str(int((u > 0) != invert)) for u in delta)
    start = np.rint(left + 0.17 * period).astype(int)
    end = np.rint(left + 0.83 * period).astype(int)
    accum = np.r_[0j, np.cumsum(z[1:] * z[:-1].conj())]
    v = (accum[end] - accum[start]) * np.exp(-2j * np.pi * mid_hz / fs)
    return "".join("?" if u == 0 else str(int((u.imag > 0) != invert)) for u in v)


def crc8(payload):
    value = 0
    for byte in payload:
        value ^= byte
        for _ in range(8):
            value = ((value << 1) ^ (0x31 if value & 128 else 0)) & 255
    return value


def ook_runs(z, fs, low, high):
    """Use envelope hysteresis to measure high pulses and low gaps."""
    if not np.isfinite([low, high]).all() or not 0 <= low < high:
        raise ValueError("Choose finite envelope thresholds with 0 <= low < high")
    runs = []
    state = None
    start = 0
    for i, level in enumerate(abs(z)):
        new = True if level >= high else False if level <= low else state
        if new == state:
            continue
        if state is not None:
            runs.append((state, start, i))
        state, start = new, i
    if state is not None:
        runs.append((state, start, len(z)))
    return [
        {
            "high": state,
            "start_sample": lo,
            "samples": hi - lo,
            "duration_us": (hi - lo) * 1e6 / fs,
            "touches_edge": (lo == 0 or hi == len(z)),
        }
        for state, lo, hi in runs
    ]


def wh51(z, fs):
    """Search PCM clock and phase; infer the two-tone decision from the sync pattern."""
    sync = np.unpackbits(np.array([0xAA, 0x2D, 0xD4, 0x51], np.uint8))
    high, low = sync.astype(bool), ~sync.astype(bool)
    total_bits = 24 + 14 * 8
    if len(z) < int(total_bits * 57e-6 * fs):
        return []
    # Vector averaging of the conjugate products weights noisy, low-level samples down.
    accum = np.r_[0j, np.cumsum(z[1:] * z[:-1].conj())]
    frames = []
    for symbol_us in (58, 57.75, 58.25, 57.5, 58.5, 57, 59):
        period = fs * symbol_us * 1e-6
        if period < 4:
            raise ValueError("The WH51 decoder needs at least four samples per symbol")
        for phase in np.arange(8) * period / 8:
            count = max(0, int(np.floor((len(z) - phase) / period + 1e-10)))
            left = phase + np.arange(count) * period
            a = np.rint(left + 0.17 * period).astype(int)
            b = np.rint(left + 0.83 * period).astype(int)
            values = np.angle(accum[b] - accum[a])
            if len(values) < total_bits:
                continue
            # The header includes alternating mark/space bits and a fixed family byte.
            # Compare its frequency classes in each candidate, independently of RF offset.
            windows = np.lib.stride_tricks.sliding_window_view(values, len(sync))[
                : len(values) - total_bits + 1
            ]
            # Frequency is circular. Express each window relative to its first (high) bit.
            rel = (windows - windows[:, :1] + np.pi) % (2 * np.pi) - np.pi
            hi, lo = rel[:, high], rel[:, low]
            plus = hi.min(1) > lo.max(1)
            minus = hi.max(1) < lo.min(1)
            for pos in np.flatnonzero(plus | minus):
                mark, space = np.median(hi[pos]), np.median(lo[pos])
                if abs(mark - space) < 1e-4:
                    continue
                threshold = (mark + space) / 2
                u = (values[pos + 24 : pos + total_bits] - values[pos] + np.pi) % (
                    2 * np.pi
                ) - np.pi
                payload = np.packbits(
                    u > threshold if plus[pos] else u < threshold
                ).tobytes()
                if (
                    payload[0] != 0x51
                    or crc8(payload[:12]) != payload[12]
                    or sum(payload[:13]) % 256 != payload[13]
                ):
                    continue
                start = round(left[pos])
                if any(
                    abs(frame["sync_sample"] - start) < 2 * period for frame in frames
                ):
                    continue
                frames.append(
                    {
                        "sync_sample": start,
                        "sensor_id": payload[1:4].hex(),
                        "symbol_us": symbol_us,
                        "invert": bool(minus[pos]),
                        "mid_hz": float(
                            ((values[pos] + threshold + np.pi) % (2 * np.pi) - np.pi)
                            * fs
                            / (2 * np.pi)
                        ),
                        "moisture_percent": payload[6],
                        "battery_mv": (payload[4] & 31) * 100,
                        "adc": ((payload[7] & 1) << 8) | payload[8],
                        "frame_hex": payload.hex(),
                        "crc_ok": True,
                        "checksum_ok": True,
                    }
                )
    return sorted(frames, key=lambda f: f["sync_sample"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("inspect", "demod", "export", "wh51", "fsk", "ook")
    )
    parser.add_argument("input", type=Path)
    parser.add_argument("--rate", type=int, help="sample rate in Hz for raw files")
    parser.add_argument(
        "--part", type=int, help="zero-based changed span in a full-ring JSON"
    )
    parser.add_argument("--baud", type=float, help="symbol rate for binary FSK")
    parser.add_argument(
        "--deviation-hz",
        type=float,
        help="compare energy at the midpoint plus and minus this offset",
    )
    parser.add_argument(
        "--mid-hz", type=float, default=0, help="tone midpoint relative to tuning"
    )
    parser.add_argument(
        "--phase-samples",
        type=float,
        default=0,
        help="offset to first symbol in samples",
    )
    parser.add_argument(
        "--invert", action="store_true", help="map the lower FSK tone to one"
    )
    parser.add_argument(
        "--low", type=float, help="OOK low threshold in envelope counts"
    )
    parser.add_argument(
        "--high", type=float, help="OOK high threshold in envelope counts"
    )
    parser.add_argument(
        "--out", type=Path, help="new CSV for demod or signed I/Q .cs16 file for export"
    )
    args = parser.parse_args()
    a, meta = load_iq(args.input, args.rate, args.part)
    if args.action in ("demod", "export") and not args.out:
        parser.error("Supply --out for this action")
    if args.action in ("inspect", "wh51", "fsk", "ook") and args.out:
        parser.error("This action writes JSON to standard output")
    z = signal(a)
    if args.action == "export":
        if args.out.suffix.lower() != ".cs16":
            parser.error("Use .cs16 for signed little-endian interleaved I/Q")
        with args.out.open("xb") as out:
            out.write(a.astype("<i2", copy=False).tobytes())
    elif args.action == "demod":
        envelope = abs(z)
        freq = discriminator(z, meta["rate_hz"])
        with args.out.open("x", encoding="utf8", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(["sample", "time_us", "envelope_counts", "phase_step_hz"])
            for i, amplitude in enumerate(envelope):
                step = (
                    round(freq[i - 1], 3) if i and amplitude and envelope[i - 1] else ""
                )
                writer.writerow(
                    [i, 1e6 * i / meta["rate_hz"], round(amplitude, 3), step]
                )
    elif args.action == "wh51":
        meta["frames"] = wh51(z, meta["rate_hz"])
    elif args.action == "fsk":
        if args.baud is None:
            parser.error("Supply --baud for binary FSK slicing")
        meta["bits"] = slice_fsk(
            z,
            meta["rate_hz"],
            args.baud,
            args.mid_hz,
            args.phase_samples,
            args.invert,
            args.deviation_hz,
        )
    elif args.action == "ook":
        if args.low is None or args.high is None:
            parser.error("Supply --low and --high envelope thresholds")
        meta["runs"] = ook_runs(z, meta["rate_hz"], args.low, args.high)
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError) as exc:
        sys.exit(str(exc))
