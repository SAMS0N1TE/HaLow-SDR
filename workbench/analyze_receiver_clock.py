"""Estimate detector producer rates using SPI read-time bounds; summarize LTF events."""

import argparse
from collections import defaultdict
import gzip
import json
from pathlib import Path
import statistics
import struct
import zlib

import numpy as np


def clock_segments(rows):
    points = np.asarray(rows, dtype=float)
    advancing = np.diff(points[:, 2]) > 0
    edges = np.flatnonzero(np.diff(np.r_[False, advancing, False]))
    found = []
    for start, stop in edges.reshape(-1, 2):
        # Endpoints may be idle just before a start or just after the producer stops.
        p = points[start + 1 : stop]
        if len(p) < 5 or p[-1, 0] - p[0, 1] < 3000:
            continue
        a, b, c = p.T
        i, j = np.triu_indices(len(p), 1)
        dc = c[j] - c[i]
        max_dt, min_dt = b[j] - a[i], a[j] - b[i]
        low = float(np.max(dc / max_dt))
        separate = min_dt > 0
        high = float(np.min(dc[separate] / min_dt[separate]))
        slope = float(np.polyfit((a + b) / 2, c, 1)[0])
        found.append(
            dict(
                first=int(start + 1),
                last=int(stop - 1),
                points=len(p),
                span_us=int(a[-1] - b[0]),
                advance=int(c[-1] - c[0]),
                fit_words_per_us=slope,
                lower=low,
                upper=high,
                consistent=low <= high,
            )
        )
    return found


def steady_segments(rows):
    """Find constant positive slopes without supplying a nominal rate."""
    p = np.asarray(rows, dtype=float)
    a, b, c = p.T
    mid = (a + b) / 2
    width = b - a
    normal = np.abs(width / np.median(width) - 1) <= 0.15
    slopes = np.diff(c) / np.diff(mid)
    usable = normal[:-1] & normal[1:] & (slopes > 0)
    # At each start, extend until the ratio of largest/smallest speed exceeds 1.025.
    # Keep the longest qualifying stretch from each strictly rising burst.
    edges = np.flatnonzero(np.diff(np.r_[False, np.diff(c) > 0, False]))
    answer = []
    for left, right in edges.reshape(-1, 2):
        best = None
        for i in range(left, right - 3):
            lo = hi = slopes[i]
            for j in range(i, right):
                if not usable[j]:
                    break
                lo = min(lo, slopes[j])
                hi = max(hi, slopes[j])
                if hi > 1.025 * lo:
                    break
                if j - i + 1 >= 4 and (best is None or j - i + 1 > best[1] - best[0]):
                    best = (i, j + 1)
        if best is None:
            continue
        i, j = best
        delta = c[j] - c[i]
        answer.append(
            dict(
                first=int(i),
                last=int(j),
                points=int(j - i + 1),
                span_us=float(mid[j] - mid[i]),
                advance=int(delta),
                rate=float(delta / (mid[j] - mid[i])),
                lower=float(delta / (b[j] - a[i])),
                upper=float(delta / (a[j] - b[i])),
            )
        )
    return answer


def analyze(directory):
    visits = json.loads((directory / "visits.json").read_text())
    segments, detectors, steady = [], [], []
    clocks = defaultdict(list)
    for visit in visits["traces"]:
        with gzip.open(directory / visit["file"], "rt", encoding="utf8") as stream:
            trace = json.load(stream)
        rows = trace["rows"]
        raw = b"".join(struct.pack("<5I", *(r + [0] * (5 - len(r)))) for r in rows)
        if f"{zlib.crc32(raw):08x}" != visit["crc32"] or len(rows) != visit["rows"]:
            raise ValueError("Invalid archived trace " + visit["file"])
        labels = {k: visit[k] for k in ("stage", "hz", "bw", "file")}
        if trace["mode"] == "clock":
            spans = clock_segments(rows)
            segments.extend(dict(**labels, **s) for s in spans)
            steady.extend(dict(**labels, **s) for s in steady_segments(rows))
            clocks[visit["bw"]].append(
                dict(
                    duration_us=rows[-1][1] - rows[0][0],
                    max_cursor=max(r[2] for r in rows),
                    count=len(spans),
                )
            )
            continue
        events = []
        for prev, cur in zip(rows, rows[1:]):
            dl = (cur[3] - prev[3]) & 0xFFFFFFFF
            if dl:
                events.append((dl, cur[3], cur[4], (prev[0] + cur[1]) / 2))
        intervals = []
        for prev, cur in zip(events, events[1:]):
            if cur[0] == prev[0] == 1:
                intervals.append(
                    dict(
                        ticks=(cur[2] - prev[2]) & 0xFFFFFFFF, host_us=cur[3] - prev[3]
                    )
                )
        detectors.append(
            dict(
                **labels,
                duration_us=rows[-1][1] - rows[0][0],
                stf_delta=(rows[-1][2] - rows[0][2]) & 0xFFFFFFFF,
                ltf_delta=(rows[-1][3] - rows[0][3]) & 0xFFFFFFFF,
                intervals=intervals,
            )
        )
    rates = {}
    for bw, measurements in clocks.items():
        group = [s for s in segments if s["bw"] == bw and s["consistent"]]
        rates[bw] = dict(
            traces=len(measurements),
            observed_s=sum(m["duration_us"] for m in measurements) / 1e6,
            max_cursor=max(m["max_cursor"] for m in measurements),
            consistent_segments=len(group),
        )
        if group:
            rates[bw]["whole_ramp_median_words_per_us"] = statistics.median(
                s["fit_words_per_us"] for s in group)
        flat = [s["rate"] for s in steady if s["bw"] == bw]
        if flat:
            rates[bw].update(steady_bursts=len(flat), steady_median_msps=statistics.median(flat),
                             steady_min_msps=min(flat), steady_max_msps=max(flat))
    return dict(clock=rates, segments=segments, steady=steady, detector=detectors)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    args = p.parse_args()
    report = analyze(args.directory)
    (args.directory / "timing-analysis.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report["clock"], indent=2))
