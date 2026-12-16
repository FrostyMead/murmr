"""Offline, paired full synthesis benchmark with cached Kokoro assets. No playback."""

import argparse
import os
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

CASES = [
    "The build is ready. Please share the download link with the design team before our review tomorrow morning.",
    "When the review is complete, please ask the team to send any remaining comments to Sam before the end of the day.",
]


def measure(engine, text):
    from whispa.speak import synth_pieces

    start = time.perf_counter()
    audio = np.concatenate(list(synth_pieces(engine, engine.pieces(text), "af_heart", 1.0)))
    elapsed = (time.perf_counter() - start) * 1000
    rms = np.sqrt(np.mean(audio ** 2))
    if not np.isfinite(rms) or rms <= 0:
        raise ValueError("Invalid audio")
    return elapsed, audio.size, rms


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=["auto", "cpu"], default="auto")
    parser.add_argument("--runs", type=int, default=7)
    parser.add_argument("--extended", action="store_true")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    os.environ["HF_HUB_OFFLINE"] = "1"
    from whispa.speak import Kokoro

    engines = [Kokoro(args.device, optimize=flag) for flag in (False, True)]
    if not engines[1].optimized or engines[0].backend != engines[1].backend:
        raise RuntimeError("Could not compare both models on the same backend")
    print(engines[0].backend, args.runs, "warm rounds")
    cases = CASES + (["See you at noon.", " ".join(CASES)] if args.extended else [])
    totals = np.zeros((2, args.runs))
    for text in cases:
        for engine in engines:
            measure(engine, text)
        times = np.zeros_like(totals)
        levels = np.zeros_like(totals)
        for i in range(args.runs):
            sizes = set()
            for j in (i % 2, 1 - i % 2):
                times[j, i], size, levels[j, i] = measure(engines[j], text)
                sizes.add(size)
            if len(sizes) != 1:
                raise ValueError("Audio duration changed")
        totals += times
        print(text[:24], size, "samples, median RMS", np.median(levels, axis=1))
        report(times)
    print("Complete set")
    report(totals)


def report(times):
    old, new = np.median(times, axis=1)
    print(f"{old:.1f} -> {new:.1f} ms, {1-new/old:.1%} reduction", flush=True)


if __name__ == "__main__":
    main()
