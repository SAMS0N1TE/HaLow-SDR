"""Capture a reset-state MM6108 PHY dump from a running bench probe (pyserial)."""
import argparse
import hashlib
from pathlib import Path
import re
import time

import serial


def capture(port, output):
    output.mkdir(parents=True, exist_ok=True)
    banks = {0x80300000: bytearray(), 0x80400000: bytearray()}
    with serial.Serial(port=None, baudrate=115200, timeout=3) as link:
        link.port = port
        link.dtr = False
        link.rts = False
        link.open()
        # Allow a P4 USB-UART bridge to settle after opening.
        time.sleep(2)
        link.write(b"\npins\n")
        deadline = time.monotonic() + 12
        while b"HALOW-PROBE input-only" not in link.readline():
            if time.monotonic() > deadline:
                raise TimeoutError("No reply from bench probe")
            link.write(b"pins\n")
        link.write(b"phy\n")
        deadline = time.monotonic() + 180
        chip = control = None
        while time.monotonic() < deadline:
            line = link.readline().strip()
            if b"ID probe complete" in line:
                break
            if b"ID probe failed" in line:
                raise ValueError("Radio reported a failed read or cross-check")
            if m := re.search(rb"(CHIP_ID|ID_CONTROL) 10054d20 ([0-9a-f]{8}) CRC16 OK", line):
                if m[1] == b"CHIP_ID":
                    chip = int(m[2], 16)
                else:
                    control = int(m[2], 16)
            if line.startswith(b"PHY "):
                _, address, payload = line.split()
                address = int(address, 16)
                base = address & 0xffff0000
                data = bytes.fromhex(payload.decode("ascii"))
                if base not in banks or address != base + len(banks[base]) or len(data) != 128:
                    raise ValueError(f"Unexpected row at {address:#010x}")
                banks[base].extend(data)
        else:
            raise TimeoutError("Incomplete PHY dump")
    if chip not in (0x306, 0x406) or chip != control:
        raise ValueError("Chip identity check failed")
    if [len(data) for data in banks.values()] != [65536, 32768]:
        raise ValueError("Incomplete PHY banks")
    for base, data in banks.items():
        path = output / f"{chip:04x}-{base:08x}.bin"
        path.write_bytes(data)
        print(path.name, len(data), hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    capture(args.port, args.output)
