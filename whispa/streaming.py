"""Transcribe during recording on a single background worker.

Short phrases get one provisional pass when speech goes quiet. After four
seconds of context a clear pause can instead commit a completed piece.
"""

from __future__ import annotations

import logging
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable

import numpy as np

log = logging.getLogger(__name__)

MIN_CHUNK_S = 4.0
PREVIEW_MIN_S = 0.75
PREVIEW_QUIET_S = 0.15
PREVIEW_PEAK = 0.001
POLL_MS = 100
MAX_CHUNK_S = 45.0  # cut at the quietest moment even if there's no clear pause
SEARCH_S = 6.0  # look for a pause in the last few seconds of the waiting audio
WINDOW_S = 0.25

_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="live-asr")


def _noise_limit(body: np.ndarray, sr: int) -> float:
    """Estimate steady room noise from earlier audio, never from the candidate tail."""
    win = max(1, sr // 20)
    n = len(body) // win
    if n < 10:
        return 0.0
    levels = np.sqrt(np.mean(body[:n * win].reshape(n, win) ** 2, axis=1))
    floor, speech = np.percentile(levels, [10, 90])
    if floor < PREVIEW_PEAK or speech < max(0.01, 5 * floor):
        return 0.0
    return min(0.2 * speech, 1.35 * floor)


def _quiet_tail(samples: np.ndarray, sr: int, limit: float) -> bool:
    if not samples.size:
        return True
    if not limit:
        return bool(np.max(np.abs(samples)) <= PREVIEW_PEAK)
    # Check short frames (including the last partial one) so a brief correction
    # cannot disappear into the average of a much longer quiet interval.
    win = max(1, sr // 40)
    n = len(samples) // win
    if n and np.any(np.mean(samples[:n * win].reshape(n, win) ** 2, axis=1) > limit ** 2):
        return False
    return n * win == len(samples) or bool(np.mean(samples[n * win:] ** 2) <= limit ** 2)


def find_cut(audio: np.ndarray, sr: int, force: bool = False) -> int | None:
    """Sample index in the middle of a pause near the end of ``audio``, or None."""
    win = max(1, int(WINDOW_S * sr))
    start = max(0, len(audio) - int(SEARCH_S * sr))
    tail = audio[start:]
    n = len(tail) // win
    if n < 3:
        return None
    frames = tail[: n * win].reshape(n, win)
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    # Speech level of the whole piece; a pause is far below it.
    loud = float(np.percentile(np.sqrt(np.mean(
        audio[: len(audio) // win * win].reshape(-1, win) ** 2, axis=1)), 90))
    if len(audio) < 20 * sr and not force:
        # For short dictations require a sustained pause, not a dip inside a word.
        if loud < 0.002:
            return None
        quiet = rms <= max(0.06 * loud, _noise_limit(audio[:-2 * win], sr), 1e-4)
        for i in range(n - 1, 0, -1):
            cut = start + i * win
            if cut < MIN_CHUNK_S * sr:
                break
            if quiet[i - 1] and quiet[i]:
                return cut
        return None
    i = int(np.argmin(rms[1:-1])) + 1  # not the very edge: the next word may be starting
    if not force and rms[i] > max(0.15 * loud, 1e-4):
        return None
    return start + i * win + win // 2


class LiveSession:
    """One recording's background transcription."""

    def __init__(self, transcribe: Callable[[np.ndarray, int], str]):
        self._transcribe = transcribe
        self.cut = 0  # samples already sent for transcription
        self.parts: list[Future] = []
        self._preview: Future | None = None
        self._preview_end = 0
        self._preview_limit = 0.0
        self._cut_limit = 0.0
        self._next_poll = 0.0

    def due(self, duration: float, sr: int) -> bool:
        """Avoid copying long recordings at the short-phrase polling rate."""
        remaining = duration - self.cut / sr
        if remaining < PREVIEW_MIN_S or duration < self._next_poll:
            return False
        if remaining < MIN_CHUNK_S:
            return self._preview is None
        self._next_poll = duration + 0.25
        return True

    @property
    def started(self) -> bool:
        return bool(self.parts) or self._preview is not None

    def _try_preview(self, waiting: np.ndarray, sr: int) -> None:
        """Speculate once on a short phrase. Never commit a sentence break here."""
        if self._preview is not None or len(waiting) < PREVIEW_MIN_S * sr:
            return
        tail = waiting[-max(1, int(PREVIEW_QUIET_S * sr)):]
        if np.max(np.abs(waiting)) < 0.02:
            return
        self._preview_limit = _noise_limit(waiting[:-len(tail)], sr)
        if not _quiet_tail(tail, sr, self._preview_limit):
            return
        self._preview_end = self.cut + len(waiting)
        self._preview = _pool.submit(self._transcribe, waiting, sr)

    def poll(self, samples_since: Callable[[int], np.ndarray], sr: int) -> None:
        if self.parts and not self.parts[-1].done():
            return  # the last piece isn't done (a slow computer): never queue up more work
        waiting = samples_since(self.cut)
        if len(waiting) < MIN_CHUNK_S * sr:
            self._try_preview(waiting, sr)
            return
        cut = find_cut(waiting, sr, force=len(waiting) >= MAX_CHUNK_S * sr)
        if cut is None:
            return
        piece = waiting[:cut]
        self._cut_limit = _noise_limit(piece, sr)
        if self._preview is not None:
            self._preview.cancel()
            self._preview = None
        self.cut += cut
        log.info("Transcribing %.1fs while you talk", len(piece) / sr)
        self.parts.append(_pool.submit(self._transcribe, piece, sr))

    def finish(self, audio: np.ndarray, sr: int) -> str:
        """The whole transcript: the pieces done while recording, then the rest."""
        from .asr import join_pieces

        try:
            texts = [f.result() for f in self.parts]
        except Exception:
            log.exception("Live chunk failed, retrying the complete recording")
            return self._transcribe(audio, sr)
        rest = audio[self.cut:]
        if self._preview is not None:
            extra = audio[self._preview_end:]
            if len(audio) >= self._preview_end and _quiet_tail(extra, sr, self._preview_limit):
                try:
                    result = self._preview.result()
                    if result.strip():
                        return join_pieces([t.strip() for t in [*texts, result] if t.strip()])
                except Exception:
                    log.debug("Retrying short dictation after preview failure", exc_info=True)
            else:
                self._preview.cancel()
        noise_only = (self._cut_limit and len(rest) <= sr // 2
                      and _quiet_tail(rest, sr, self._cut_limit))
        if not texts or (rest.size and np.any(rest) and not noise_only):
            texts.append(self._transcribe(rest, sr))
        return join_pieces([t.strip() for t in texts if t and t.strip()])
