"""Check recovered symbols against both fixed words, independent of TX state."""

import json
import sys
from pathlib import Path

import numpy as np


def score(iq, words, period, center=0):
    z = iq[:, 0].astype(float) + 1j * iq[:, 1]
    results = {word: {"matches": 0, "best_bits": 0} for word in words}
    for phase in range(period):
        # Sum phase differences within each symbol, excluding transitions.
        n = (len(z) - phase) // period
        if n < 32:
            continue
        slices = z[phase : phase + n * period].reshape(n, period)
        freq = (
            np.angle((slices[:, 1:] * slices[:, :-1].conj()).sum(axis=1))
            * 1e6
            / (2 * np.pi)
        )
        for mid in range(center - 80000, center + 80001, 20000):
            # Compare energies in the two transmitted tones over complete symbols.
            t = np.arange(period) * (-2j * np.pi / 1e6)
            one = np.abs(slices @ np.exp(t * (mid + 100000)))
            zero = np.abs(slices @ np.exp(t * (mid - 100000)))
            bits = (one > zero).astype(int)
            for word, pattern in words.items():
                same = (np.correlate(2 * bits - 1, 2 * pattern - 1, "valid") + 32) // 2
                best = int(same.max())
                if best > results[word]["best_bits"]:
                    at = int(same.argmax())
                    f = freq[at : at + 32]
                    results[word].update(
                        best_bits=best,
                        sample=phase + at * period,
                        phase=phase,
                        mid_hz=mid,
                        mark_hz=round(float(np.median(f[pattern == 1]))),
                        space_hz=round(float(np.median(f[pattern == 0]))),
                    )
                results[word]["matches"] = max(
                    results[word]["matches"], int((same == 32).sum())
                )
    return results


def analyze(folder):
    run = json.loads((folder / "run.json").read_text())
    patterns = {
        k: np.unpackbits(np.frombuffer(bytes.fromhex(v), np.uint8)).astype(int)
        for k, v in run["words"].items()
    }
    rows = []
    agg = {}
    with np.load(folder / "clips.npz") as arrays:
        for clip in run["clips"]:
            row = dict(
                **clip,
                scores=score(
                    arrays[clip["key"]],
                    patterns,
                    1000000 // run["baud"],
                    run.get("fsk_mid_hz", 0),
                ),
            )
            rows.append(row)
            key = clip["phase"] + " " + clip["board"]
            entry = agg.setdefault(
                key,
                {
                    "clips": 0,
                    "eligible": 0,
                    "A": 0,
                    "B": 0,
                    "crcs": {},
                    "best_A": 0,
                    "best_B": 0,
                },
            )
            entry["clips"] += 1
            if max(x["best_bits"] for x in row["scores"].values()):
                entry["eligible"] += 1
            for word, r in row["scores"].items():
                if r["matches"]:
                    entry[word] += 1
                    crcs = entry["crcs"].setdefault(word, [])
                    if clip["crc"] not in crcs:
                        crcs.append(clip["crc"])
                entry["best_" + word] = max(entry["best_" + word], r["best_bits"])
    (folder / "decode.json").write_text(
        json.dumps({"counts": agg, "clips": rows}, indent=2)
    )
    print({k: {x: y for x, y in v.items() if x != "crcs"} for k, v in agg.items()})


if __name__ == "__main__":
    analyze(Path(sys.argv[1]))
