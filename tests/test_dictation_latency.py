import threading

import numpy as np
import pytest

from whispa import inject
from whispa.audio import Recorder
from whispa.streaming import LiveSession, find_cut


def test_short_preview_only_reused_for_quiet_tail():
    seen = []
    session = LiveSession(lambda a, sr: seen.append(len(a)) or "Hello.")
    phrase = np.r_[np.full(900, 0.1), np.zeros(200)]
    assert not session.due(0.5, 1000)
    assert session.due(1.1, 1000)
    session.poll(lambda start: phrase[start:], 1000)
    assert session.started and not session.parts
    assert not session.due(1.2, 1000)
    assert session.finish(np.r_[phrase, np.zeros(100)], 1000) == "Hello."
    assert seen == [1100]


def test_short_preview_discards_stale_words_and_preserves_correction():
    phrase = np.r_[np.full(900, 0.1), np.zeros(200)]
    audio = np.r_[phrase, np.full(200, 0.004), np.zeros(250)]
    session = LiveSession(lambda a, sr: "Friday." if len(a) == len(phrase) else "Friday. I meant Thursday.")
    session.poll(lambda start: phrase[start:], 1000)
    assert session.started
    assert session.finish(audio, 1000) == "Friday. I meant Thursday."


def test_preview_retries_on_failure_and_ignores_noise():
    def recognize(a, sr):
        if len(a) == 1100:
            raise RuntimeError("preview failed")
        return "Full result."

    session = LiveSession(recognize)
    for clip in (np.zeros(1100), np.r_[np.full(900, 0.1), np.full(200, 0.005)]):
        session.poll(lambda start: clip[start:], 1000)
        assert not session.started
    phrase = np.r_[np.full(900, 0.1), np.zeros(200)]
    session.poll(lambda start: phrase[start:], 1000)
    assert session.started
    assert session.finish(np.r_[phrase, np.zeros(200)], 1000) == "Full result."


def test_early_pause_needs_context_and_sustained_quiet():
    speech = np.full(5000, 0.1, np.float32)
    assert find_cut(np.r_[speech, np.zeros(250)], 1000) is None
    assert find_cut(np.r_[speech[:3000], np.zeros(500), speech], 1000) is None
    assert find_cut(np.zeros(6000), 1000) is None
    audio = np.r_[speech, np.zeros(500), speech[:1000]]
    assert find_cut(audio, 1000) == 5250
    seen = []

    def recognize(piece, sr):
        seen.append(piece)
        return "First." if len(seen) == 1 else "Second."

    session = LiveSession(recognize)
    session.poll(lambda start: audio[start:], 1000)
    assert session.finish(audio, 1000) == "First. Second."
    np.testing.assert_array_equal(np.concatenate(seen), audio)


def test_capture_handoff_precedes_driver_close(monkeypatch):
    recorder = Recorder.__new__(Recorder)
    recorder._lock = threading.Lock()
    recorder._chunks = [np.ones(100, np.float32)]
    recorder.samplerate = 16000
    recorder.keep_open = False
    events = []
    monkeypatch.setattr(recorder, "_close", lambda: events.append("closed"))
    recorder.stop(on_audio=lambda a, sr: events.append((len(a), sr)))
    assert events == [(100, 16000), "closed"]


@pytest.mark.parametrize("native", [True, False])
def test_clipboard_wait_only_for_fallback(monkeypatch, native):
    import pyperclip

    events = []
    injector = inject.Injector()
    monkeypatch.setattr(inject, "copy_private", lambda text: native)
    monkeypatch.setattr(pyperclip, "copy", lambda text: events.append(text))
    reads = iter(["original", "new"])
    monkeypatch.setattr(pyperclip, "paste", lambda: next(reads))
    monkeypatch.setattr(inject.time, "sleep", events.append)
    monkeypatch.setattr(injector, "_send_shortcut", lambda shortcut: events.append("paste"))
    injector.inject("new")
    assert events == ([] if native else ["new", 0.04]) + ["paste", 0.3, "original"]


def test_cuda_buffers_keep_resampled_length_and_retry(monkeypatch):
    from types import SimpleNamespace
    from whispa.asr import Transcriber

    def recognize_batch(waves, lengths):
        assert waves.shape == (1, 64000)
        assert lengths.tolist() == [33333]
        assert np.all(waves[0, :33333] == 1)
        assert not waves[0, 33333:].any()
        return iter([SimpleNamespace(text=" complete ")])

    engine = Transcriber()
    engine._model = SimpleNamespace(
        resampler=lambda audio, lengths, sr: (audio[:, ::3], np.array([33333])),
        asr=SimpleNamespace(recognize_batch=recognize_batch),
        recognize=lambda audio, sample_rate: "standard")
    engine.ready.set()
    engine._cuda_batches = True
    audio = np.ones(99999, np.float32)
    assert engine.transcribe(audio, 48000) == "complete"
    engine._fast_asr = SimpleNamespace(recognize_batch=lambda *_: iter(()))
    assert engine.transcribe(audio, 48000) == "complete"
    assert engine._fast_asr is None and engine._cuda_batches
    assert engine.transcribe_background(audio, 48000) == "standard"
    assert engine.transcribe(np.ones(17 * 16000, np.float32), 16000) == "standard"
    monkeypatch.delattr(engine._model, "asr")
    assert engine.transcribe(audio, 48000) == "standard"
    assert not engine._cuda_batches


def test_room_noise_preview_rechecks_every_frame():
    noise = np.full(250, 0.008, np.float32)
    phrase = np.r_[noise, np.full(1000, 0.1), noise]
    for resumed in (False, True):
        session = LiveSession(lambda a, sr: "First." if len(a) == len(phrase) else "Corrected.")
        session.poll(lambda start: phrase[start:], 1000)
        assert session.started
        tail = noise.copy()
        if resumed:
            tail[100:125] = 0.02
        assert session.finish(np.r_[phrase, tail], 1000) == ("Corrected." if resumed else "First.")


def test_room_noise_after_cut_does_not_trigger_extra_recognition():
    audio = np.r_[np.full(1000, 0.01), np.full(4000, 0.1), np.full(500, 0.01)]
    session = LiveSession(lambda a, sr: "Words." if len(a) > 4000 else "Mm.")
    session.poll(lambda start: audio[start:], 1000)
    assert session.cut == 5250
    assert session.finish(audio, 1000) == "Words."


def test_sixteen_second_buffer_keeps_exact_length():
    from types import SimpleNamespace
    from whispa.asr import Transcriber

    seen = []

    def batch(waves, lengths):
        seen.append((waves.shape, lengths.tolist()))
        yield SimpleNamespace(text="words")

    engine = Transcriber()
    engine._model = SimpleNamespace(resampler=lambda x, lengths, sr: (x, lengths),
                                    asr=SimpleNamespace(recognize_batch=batch))
    engine.ready.set()
    engine._cuda_batches = True
    assert engine.transcribe(np.ones(14 * 16000, np.float32), 16000) == "words"
    assert seen == [((1, 16 * 16000), [14 * 16000])]
