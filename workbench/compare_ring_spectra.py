"""Compare full-buffer and changed-word spectra in a saved paired-ring experiment."""

import argparse
import json
from pathlib import Path
import zlib

import numpy as np


def spectra_for_change(data, changed, cursor):
    starts = np.arange(0, 1800 - 127, 128)
    cursor %= 1800
    starts = starts[(starts >= cursor) | (starts + 128 <= cursor)]
    indices = starts[:, None] + np.arange(128)
    diff = changed[indices]
    fresh = diff.all(axis=1)
    q, i = data.T.astype(float)
    segments = (i + 1j * q)[indices]
    segments -= segments.mean(axis=1, keepdims=True)
    power = (
        abs(np.fft.fftshift(np.fft.fft(segments * np.hanning(128), axis=1), axes=1))
        ** 2
    )

    def relative_db(p):
        if not np.any(p > 0):
            return None
        return np.round(10 * np.log10(np.maximum(p / p.max(), 1e-8)), 3).tolist()

    return dict(
        window_starts=starts.tolist(),
        changed_window_starts=starts[fresh].tolist(),
        unchanged_window_count=int((~diff.any(axis=1)).sum()),
        all_db_to_peak=relative_db(power.mean(axis=0)),
        changed_db_to_peak=relative_db(power[fresh].mean(axis=0))
        if fresh.any()
        else None,
    )


def compare(directory):
    rows = json.loads((directory / "observations.json").read_text(encoding="utf-8"))
    previous = {}
    lookup = {}
    results = []
    with np.load(directory / "rings-qi-int16.npz", allow_pickle=False) as arrays:
        for row in rows:
            if "crc32" not in row:
                continue
            key = row["visit"], row["board"]
            crc = row["crc32"]
            if "array" in row:
                data = arrays[row["array"]]
                if data.shape != (1800, 2) or zlib.crc32(data.tobytes()) != int(
                    crc, 16
                ):
                    raise ValueError("Invalid detector buffer")
                lookup[key, crc] = data
            data = lookup[key, crc]
            old = previous.get(key)
            previous[key] = data
            if old is None or row["status"] != "changed":
                continue
            analysis = spectra_for_change(
                data, np.any(data != old, axis=1), row["cursor"]
            )
            result = {k: row[k] for k in ("board", "visit", "hz", "bw", "crc32")}
            result.update(
                windows=len(analysis["window_starts"]),
                all_changed=len(analysis["changed_window_starts"]),
                all_equal=analysis["unchanged_window_count"],
            )
            if (
                analysis["changed_db_to_peak"]
                and analysis["all_db_to_peak"]
                and result["all_equal"]
            ):
                all_peak, fresh_peak = (
                    int(np.argmax(analysis[k]))
                    for k in ("all_db_to_peak", "changed_db_to_peak")
                )
                gap = abs(all_peak - fresh_peak)
                result.update(
                    full_peak_bin=all_peak - 64,
                    changed_peak_bin=fresh_peak - 64,
                    peak_distance_bins=min(gap, 128 - gap),
                )
            results.append(result)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", nargs="+", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    results = [
        dict(run=directory.name, **row)
        for directory in args.directories
        for row in compare(directory)
    ]
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(results, out, indent=2)
    for board in ("Heltec", "XIAO"):
        sample = [r for r in results if r["board"] == board]
        distances = [
            r["peak_distance_bins"] for r in sample if "peak_distance_bins" in r
        ]
        print(
            board,
            "changed buffers",
            len(sample),
            "comparable",
            len(distances),
            "peak shifts >2 bins",
            sum(d > 2 for d in distances),
            "median changed windows",
            np.median([r["all_changed"] for r in sample]) if sample else None,
        )
