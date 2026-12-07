"""Compare passive producer timing and the Heltec detector with the paired XIAO beacon."""

import os
import argparse
from contextlib import ExitStack
import gzip
import json
from pathlib import Path
import time

from bench_tools import network, read_receiver_trace, reply
from research_acquire import phy, tune_h, tune_x
from station import Port, get_stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--lcd", default=os.environ.get("LCD_PORT"), required="LCD_PORT" not in os.environ)
    parser.add_argument("--xiao", default=os.environ.get("XIAO_PORT"), required="XIAO_PORT" not in os.environ)
    parser.add_argument(
        "--periods",
        type=int,
        nargs="+",
        default=[100, 137],
        help="XIAO beacon intervals in TUs, one stage per value",
    )
    args = parser.parse_args()
    if not 1 <= args.rounds <= 30:
        parser.error("Choose 1 to 30 rounds")
    with ExitStack() as stack:
        h = Port(args.lcd)
        stack.callback(h.close)
        x = Port(args.xiao)
        stack.callback(x.close)
        end = time.monotonic() + 30
        while True:
            try:
                h0 = phy(h)
                break
            except (ValueError, TimeoutError, StopIteration):
                if time.monotonic() >= end:
                    raise RuntimeError("Heltec PHY did not become ready")
                time.sleep(0.4)
        x0 = get_stats(x)
        args.directory.mkdir(parents=True, exist_ok=False)
        original = [(r["hz"], r["bw"]) for r in (h0, x0)]
        log = dict(initial=original, traces=[])
        manifest = args.directory / "visits.json"

        def visit(stage, hz, bw, modes, rounds):
            tune_h(h, hz, bw)
            readback = phy(h)
            if (readback["hz"], readback["bw"]) != (hz, bw):
                raise RuntimeError("Heltec setting mismatch")
            for _ in range(rounds):
                for mode in modes:
                    for attempt in range(3):
                        try:
                            trace = read_receiver_trace(h, mode)
                            break
                        except (ValueError, TimeoutError) as exc:
                            log.setdefault("failed_reads", []).append(
                                dict(
                                    stage=stage, hz=hz, bw=bw, mode=mode, error=str(exc)
                                )
                            )
                            if attempt == 2:
                                raise
                    trace.update(stage=stage, hz=hz, bw=bw)
                    name = f"{len(log['traces']):03d}-{mode}.json.gz"
                    with gzip.open(
                        args.directory / name, "wt", encoding="utf-8"
                    ) as stream:
                        json.dump(trace, stream, separators=(",", ":"))
                    log["traces"].append(
                        dict(
                            file=name,
                            stage=stage,
                            hz=hz,
                            bw=bw,
                            rows=len(trace["rows"]),
                            crc32=trace["crc32"],
                        )
                    )
                    manifest.write_text(json.dumps(log, indent=2))
            print(stage, hz, bw, len(log["traces"]), flush=True)

        try:
            visit("before", 914500000, 1, ["clock", "detect"], args.rounds)
            log["periods_tu"] = args.periods
            for index, period in enumerate(args.periods):
                with network(
                    h, x, lambda: False, print, beacon_only=True, beacon_tus=period
                ):
                    visit(
                        f"beacon-{index + 1}",
                        914500000,
                        1,
                        ["clock", "detect"],
                        args.rounds,
                    )
                    reply(x, "linkstate", "LINK STATE ")
                    visit(
                        f"beacon-{index + 1}",
                        914500000,
                        2,
                        ["clock", "detect"],
                        args.rounds,
                    )
                visit(f"off-{index + 1}", 914500000, 1, ["detect"], args.rounds)
            for hz in (936100000, 935750000, 926500000):
                for bw in (1, 2):
                    visit("passive", hz, bw, ["clock"], args.rounds)
        finally:
            try:
                tune_h(h, *original[0])
            finally:
                tune_x(x, *original[1])
            time.sleep(0.5)
            hf, xf = phy(h), get_stats(x)
            log["final"] = [(r["hz"], r["bw"]) for r in (hf, xf)]
            manifest.write_text(json.dumps(log, indent=2))
            if log["final"] != original:
                raise RuntimeError("Receiver restoration readback mismatch")


if __name__ == "__main__":
    main()
