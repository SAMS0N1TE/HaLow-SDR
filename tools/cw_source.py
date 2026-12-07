"""HackRF One as a weak CW reference, limited to 902-928 MHz with minimum TX gain and amp off.

Each burst plays a fixed-length file once, so hackrf_transfer ends by itself. On Windows,
terminating it mid-transfer can leave a process that keeps the USB device claimed."""
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np

HACKRF = shutil.which("hackrf_transfer") or "hackrf_transfer"
RATE = 2_000_000


def carrier_file(path, seconds, offset_hz=0.0, amplitude=100):
    """Write signed 8-bit I,Q for a tone at offset_hz from the HackRF centre."""
    path = Path(path)
    n = int(seconds * RATE)
    phase = 2 * np.pi * offset_hz / RATE * np.arange(n)
    iq = np.empty(2 * n, dtype=np.int8)
    iq[0::2] = np.round(amplitude * np.cos(phase))
    iq[1::2] = np.round(amplitude * np.sin(phase))
    iq.tofile(path)
    return path


class Burst:
    def __init__(self, carrier, hz, log_path, vga=0):
        assert 902_500_000 <= hz <= 927_500_000, "outside the 902-928 MHz bench limit"
        assert 0 <= vga <= 10, "TX VGA gain limit"
        self.seconds = Path(carrier).stat().st_size / 2 / RATE
        self.log = open(log_path, "a")
        self.log.write(f"\n# {time.time():.3f} burst {hz} Hz vga {vga} amp 0 {self.seconds:.1f} s\n")
        self.log.flush()
        self.proc = subprocess.Popen([HACKRF, "-t", str(carrier), "-f", str(hz), "-s", str(RATE),
                                      "-x", str(vga), "-a", "0"], stdout=self.log, stderr=self.log)
        self.start = time.monotonic()

    def __enter__(self):
        time.sleep(0.8)
        if self.proc.poll() is not None:
            raise RuntimeError("hackrf_transfer exited early")
        return self

    def remaining(self):
        return self.seconds - (time.monotonic() - self.start)

    def __exit__(self, *exc):
        code = self.proc.wait(timeout=self.seconds + 15)
        self.log.write(f"# {time.time():.3f} burst ended, exit {code}\n")
        self.log.close()
        time.sleep(0.5)
