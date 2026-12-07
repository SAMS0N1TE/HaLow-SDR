"""Host driver for the xiao-lab console (pyserial). Every received line is logged with host time."""
import struct
import time

import serial


class Lab:
    def __init__(self, port, log_path, ready_timeout=25):
        self.log = open(log_path, "a", encoding="utf-8")
        self.s = serial.Serial(port=None, baudrate=115200, timeout=0.5)
        self.s.port = port
        # USB-Serial-JTAG resets the S3 on a normal open; keep DTR and RTS low.
        self.s.dtr = False
        self.s.rts = False
        self.s.open()
        self.buf = b""
        self.version = []
        if ready_timeout:
            try:
                self.wait_for(b"LAB_READY", ready_timeout)
            except TimeoutError:
                # Already booted before the port opened: a harmless command proves it is alive.
                self.cmd("stats 0")

    def _lines(self, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            chunk = self.s.read(max(1, self.s.in_waiting))
            self.buf += chunk
            while b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                line = line.rstrip(b"\r")
                self.log.write(f"{time.time():.6f} {line.decode(errors='replace')}\n")
                yield line
        raise TimeoutError("no reply")

    def wait_for(self, token, timeout):
        for line in self._lines(timeout):
            if b"version" in line or b"IDLE_BOOT" in line:
                self.version.append(line.decode(errors="replace"))
            if token in line:
                return line

    def cmd(self, text, timeout=20):
        self.log.write(f"{time.time():.6f} >>> {text}\n")
        self.s.write(text.encode() + b"\n")
        out = []
        for line in self._lines(timeout):
            if line == b"DONE":
                self.log.flush()
                return out
            out.append(line.decode(errors="replace"))

    def stats(self, core=2):
        line = next(l for l in self.cmd(f"stats {core}") if l.startswith("STATS "))
        _, _, t, n, hexdata = line.split()
        data = bytes.fromhex(hexdata)
        assert len(data) == int(n)
        out, pos = {}, 0
        while pos + 4 <= len(data):
            tag, length = struct.unpack_from("<HH", data, pos)
            pos += 4
            out[tag] = data[pos:pos + length]
            pos += length
        return int(t), out

    def mem(self, address, n):
        lines = self.cmd(f"rd {address:#x} {n}")
        rows = {int(l.split()[1]): bytes.fromhex(l.split()[2]) for l in lines if l.startswith("MEM ")}
        data = b"".join(rows[o] for o in sorted(rows))
        assert len(data) == n
        return data

    def close(self):
        self.s.close()
        self.log.close()


def s32(b):
    return struct.unpack("<i", b[:4])[0] if len(b) >= 4 else None


def u32(b):
    return struct.unpack("<I", b[:4])[0] if len(b) >= 4 else None
