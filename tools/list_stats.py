"""List the statistics tags described by a Morse firmware ELF (requires pyelftools)."""
import argparse
import csv
from pathlib import Path
import struct
import sys

from elftools.elf.elffile import ELFFile

# statistics_offchip_data in Morse CLI offchip_statistics.h
ENTRY = struct.Struct("<50s50s100sIH")


def tags(path):
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        for section in elf.iter_sections():
            if not section.name.endswith("_offchip_stats"):
                continue
            for kind, name, description, fmt, tag in ENTRY.iter_unpack(section.data()):
                fields = [s.split(b"\x00", 1)[0].decode("utf-8") for s in (kind, name, description)]
                yield [section.name, f"0x{tag:04x}", *fields, fmt]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", type=Path)
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["section", "tag", "type", "name", "description", "format"])
    writer.writerows(tags(parser.parse_args().elf))
