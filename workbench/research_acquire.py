"""Acquire full detector rings or run the paired beacon offset experiment."""

import os
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import time

import numpy as np
from bench_tools import network, read_full_ring, reply, research_reply
from station import Port, get_ring, get_stats


def tune_h(port, hz, bw):
    if reply(port, f"ntune {hz} {bw}", "NTUNE ", 8) != "NTUNE 0":
        raise RuntimeError("Heltec rejected tuning")


def tune_x(port, hz, bw):
    lines = port.query(f"tune {hz} {bw} 1 0")
    if not any(f"TUNE {hz} {bw} 1 0 0 " in line for line in lines):
        raise RuntimeError("XIAO rejected tuning")


def phy(port):
    response = next(
        s for s in research_reply(port, "phyread") if s.startswith("PHYREAD ")
    )
    values = list(map(int, response.split()[1:]))
    keys = "device_us hz bw noise stf ltf psdu mask coarse final offset".split()
    if len(values) != len(keys):
        raise ValueError("Incomplete upper-PHY sample")
    return dict(zip(keys, values))


def capture_paired(h, x, visit, hz, bw, log, arrays):
    tune_h(h, hz, bw)
    tune_x(x, hz, bw)
    time.sleep(0.4)
    for reading in (phy(h), get_stats(x)):
        if (reading["hz"], reading["bw"]) != (hz, bw):
            raise ValueError("Receiver frequency or bandwidth readback mismatch")
    baselines = {}
    seen = {"Heltec": set(), "XIAO": set()}
    end = time.monotonic() + 13
    while time.monotonic() < end and min(map(len, seen.values())) < 4:
        for board in seen:
            start = time.monotonic_ns()
            ring = None
            status = "busy"
            if board == "Heltec":
                ring = read_full_ring(h)
            else:
                try:
                    checksum, data, cursor, stable = get_ring(x)
                    if stable:
                        ring = dict(data=data, cursor=cursor, crc32=f"{checksum:08x}")
                except ValueError as exc:
                    status = str(exc)
            row = dict(
                visit=visit,
                board=board,
                hz=hz,
                bw=bw,
                host_start_ns=start,
                host_end_ns=time.monotonic_ns(),
                status=status,
            )
            if ring:
                payload = ring.pop("data")
                row.update(ring)
                crc = ring["crc32"]
                if board not in baselines:
                    baselines[board] = crc
                    status = "baseline"
                elif crc == baselines[board] or crc in seen[board]:
                    status = "repeat"
                else:
                    seen[board].add(crc)
                    status = "changed"
                row["status"] = status
                if status != "repeat":
                    key = f"{board}_{visit}_{crc}"
                    arrays[key] = (
                        np.frombuffer(payload, dtype="<i2").reshape(1800, 2).copy()
                    )
                    row["array"] = key
            log.append(row)
    print(hz, bw, {board: len(rows) for board, rows in seen.items()}, flush=True)


def offset_visit(h, index, phase, step, rows):
    hz = 914500000 + step
    tune_h(h, hz, 1)
    time.sleep(0.35)
    end = time.monotonic() + 4.5
    while time.monotonic() < end:
        row = phy(h)
        if (row["hz"], row["bw"]) != (hz, 1):
            raise RuntimeError(f"Visit {index} read back {row['hz']} Hz")
        rows.append(dict(visit=index, phase=phase, rx_step_hz=step, **row))
        time.sleep(0.11)
    print(index, phase, step, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["rings", "inband", "offsets", "refine"])
    parser.add_argument(
        "directory", type=Path, help="New output directory for this run"
    )
    parser.add_argument("--lcd", default=os.environ.get("LCD_PORT"), required="LCD_PORT" not in os.environ)
    parser.add_argument("--xiao", default=os.environ.get("XIAO_PORT"), required="XIAO_PORT" not in os.environ)
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=False)
    rows, arrays = [], {}
    with ExitStack() as stack:
        h = Port(args.lcd)
        stack.callback(h.close)
        x = Port(args.xiao)
        stack.callback(x.close)
        initial = reply(h, "nativeinfo", "NATIVE ").split()
        if int(initial[1]) or not int(initial[2]):
            raise RuntimeError("Heltec has no tuning readback")
        initial_x = get_stats(x)
        stack.callback(tune_x, x, initial_x["hz"], initial_x["bw"])
        stack.callback(tune_h, h, int(initial[3]), int(initial[4]))
        try:
            if args.mode in ("rings", "inband"):
                visits = (
                    (915000000, 1),
                    (935700000, 1),
                    (936100000, 1),
                    (936100000, 2),
                    (935700000, 2),
                    (915000000, 2),
                )
                if args.mode == "inband":
                    visits = (
                        (903500000, 1),
                        (914500000, 1),
                        (926500000, 1),
                        (926500000, 2),
                        (914500000, 2),
                        (903500000, 2),
                    )
                for i, (hz, bw) in enumerate(visits):
                    capture_paired(h, x, i, hz, bw, rows, arrays)
            else:
                offset_visit(h, 0, "before", 0, rows)
                with network(h, x, lambda: False, print, beacon_only=True):
                    steps = [
                        0,
                        40000,
                        -20000,
                        20000,
                        -40000,
                        0,
                        -40000,
                        20000,
                        -20000,
                        40000,
                        0,
                    ]
                    if args.mode == "refine":
                        steps = [
                            0,
                            -10000,
                            15000,
                            -15000,
                            10000,
                            0,
                            10000,
                            -15000,
                            15000,
                            -10000,
                            0,
                        ]
                    for i, step in enumerate(steps, 1):
                        reply(x, "linkstate", "LINK STATE ")
                        offset_visit(h, i, "beacon", step, rows)
                offset_visit(h, len(steps) + 1, "after", 0, rows)
        finally:
            (args.directory / "observations.json").write_text(
                json.dumps(rows, indent=2), encoding="utf-8"
            )
            if arrays:
                np.savez_compressed(args.directory / "rings-qi-int16.npz", **arrays)


if __name__ == "__main__":
    main()
