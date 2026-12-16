"""Time warm recognition after release on synthetic speech. No mic, clipboard or network."""

import os
import statistics
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main():
    os.environ["HF_HUB_OFFLINE"] = "1"
    from whispa.asr import Transcriber
    from whispa.speak import Kokoro, SAMPLE_RATE
    from whispa.streaming import POLL_MS, LiveSession

    voice = Kokoro(optimize=False)
    a, b, c, d = [voice.synth(voice.tokens(text), "af_heart", 1.0) for text in (
        "The build is ready. Please share the download link with the design team before our review tomorrow morning.",
        "Please send it to Sam.",
        "We need version four point zero point three by Friday.",
        "I meant Thursday afternoon.",
    )]
    del voice
    recognizer = Transcriber()
    recognizer.load()
    print(recognizer.backend, flush=True)
    sr = SAMPLE_RATE
    pause = np.zeros(3 * sr // 4, np.float32)
    for parts in ([a, b], [c, d], [a, c, b], [b]):
        clip = np.concatenate([p for x in parts for p in (x, pause)][:-1])
        times = [[], []]
        for i in range(6):
            # Vary the release point so the control does not reuse a single GPU shape.
            audio = np.pad(clip, (0, i * sr // 10))
            outputs = []
            for live in (i % 2, 1 - i % 2):
                # Background recognition uses the original unpadded model path.
                session = LiveSession(recognizer.transcribe if live else recognizer.transcribe_background)
                release = 0
                if live:
                    # Replay polls without waiting through idle time. Count unfinished
                    # prefix work against release latency if the speaker stops early.
                    step = sr * POLL_MS // 1000
                    for end in range(step, len(audio), step):
                        if not session.due(end / sr, sr):
                            continue
                        if release:
                            time.sleep(max(0, release - (len(audio) - end) / sr - time.perf_counter()))
                        session.poll(lambda start: audio[start:end], sr)
                        if session.started and not release:
                            release = time.perf_counter() + (len(audio) - end) / sr
                if release:
                    time.sleep(max(0, release - time.perf_counter()))
                start = time.perf_counter()
                outputs.append(session.finish(audio, sr))
                if i:
                    times[live].append(1000 * (time.perf_counter() - start))
            if not outputs[0] or outputs[0] != outputs[1]:
                raise ValueError(f"Transcript mismatch or empty result: {outputs}")
        old, new = map(statistics.median, times)
        print(f"{len(clip)/sr:.2f}s: {old:.1f} -> {new:.1f} ms ({1-new/old:.1%} reduction)", flush=True)


if __name__ == "__main__":
    main()
