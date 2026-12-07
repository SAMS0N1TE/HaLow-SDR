"""Decode bench STATS lines against the dictionary in a matching firmware ELF."""
import argparse
import csv
import re
import struct
import sys
from pathlib import Path

from list_stats import tags


def entries(line, legacy):
    _, step, core, size, hexdata = line.split()
    data = bytes.fromhex(hexdata)
    if len(data) != int(size):
        raise ValueError("Truncated statistics line")
    if legacy:
        data = data[:-4]
    pos = 0
    while pos < len(data):
        if pos + 4 > len(data):
            raise ValueError("Truncated TLV header")
        tag, length = struct.unpack_from("<HH", data, pos)
        pos += 4
        if not length or pos + length > len(data):
            raise ValueError(f"Bad length for tag {tag:#06x}")
        yield int(step), int(core), tag, data[pos:pos + length]
        pos += length


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", type=Path)
    parser.add_argument("log", type=Path)
    parser.add_argument("--legacy-sdk-length", action="store_true",
                        help="For the first bench run, discard the four bytes counted past the payload")
    args = parser.parse_args()
    dictionary = {int(tag, 16): (name, kind) for _, tag, kind, name, _, _ in tags(args.elf)}
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["step", "core", "tag", "name", "value"])
    for line in args.log.read_text().splitlines():
        if not line.startswith("STATS "):
            continue
        for step, core, tag, data in entries(line, args.legacy_sdk_length):
            name, kind = dictionary.get(tag, ("", ""))
            integer = re.fullmatch(r"(u?)int(8|16|32|64)_t", kind)
            value = data.hex()
            if integer and 8 * len(data) == int(integer[2]):
                value = int.from_bytes(data, "little", signed=not integer[1])
            writer.writerow([step, core, f"0x{tag:04x}", name, value])


if __name__ == "__main__":
    main()
