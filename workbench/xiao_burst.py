"""Save one changed detector image at the XIAO's current tuning using a free serial port."""

import os
import argparse
import json
import sys
from pathlib import Path

from bench_tools import fresh_full_ring
from station import Port, get_ring, get_stats


def read_xiao(port):
    crc, data, cursor, stable = get_ring(port)
    if stable:
        return {"crc32": f"{crc:08x}", "data": data, "cursor": cursor}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=os.environ.get("XIAO_PORT"), required="XIAO_PORT" not in os.environ)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Choose a new output filename")
    port = Port(args.port)
    try:
        before = get_stats(port)
        ring = fresh_full_ring(port, lambda: False, reader=read_xiao)
        after = get_stats(port)
        if (before["hz"], before["bw"]) != (after["hz"], after["bw"]):
            raise ValueError("Tuning changed during the capture")
    finally:
        port.close()
    ring.update(
        board="XIAO + Quectel", center_hz=before["hz"], bandwidth_mhz=before["bw"]
    )
    with args.out.open("x", encoding="utf8") as f:
        json.dump(ring, f)
    print(f"Saved {ring['changed_pairs']} changed pairs to {args.out}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, StopIteration) as exc:
        sys.exit(f"Capture failed: {exc}")
