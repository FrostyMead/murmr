"""Persist meetings independently of optional, potentially slow AI work."""

from __future__ import annotations

import logging
import threading
import time
import uuid

from .meetings import MeetingStore

log = logging.getLogger(__name__)


class MeetingArchive:
    """Keep text checkpoints. Captions-only sessions never write to disk."""

    def __init__(self, store: MeetingStore):
        self.store = store
        self.drafts = MeetingStore(store.root / "pending")
        self._pending: set[threading.Event] = set()
        self._lock = threading.Lock()

    def track(self, session) -> None:
        if session.keep:
            session.note_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:12]
            session.last_checkpoint = 0.0
            session.on_update = lambda: self.checkpoint(session)

    @staticmethod
    def _snapshot(session, draft=False):
        with session._lock:
            lines = [vars(line).copy() for line in session.lines]
            if draft:
                for ch in session.channels:
                    if ch.partial:
                        lines.append({"who": ch.capture.who, "text": ch.partial,
                                      "t": ch.committed / ch.capture.samplerate})
        return {"id": session.note_id, "started": session.started, "duration": round(session.elapsed, 1),
                "sources": [c.capture.who for c in session.channels], "lines": lines,
                "title": "", "summary": ""}

    def checkpoint(self, session) -> None:
        # UI edits also trigger on_update. Keep disk work on the transcription thread.
        if threading.current_thread() is not session._thread or not session.running:
            return
        now = time.monotonic()
        if session.last_checkpoint and now - session.last_checkpoint < 10:
            return
        note = self._snapshot(session, draft=True)
        if note["lines"]:
            note["summary_error"] = "Recovered from an interrupted meeting. Review the last lines."
            try:
                self.drafts.save(note)
                session.last_checkpoint = now
            except OSError:
                log.exception("Could not checkpoint meeting")

    def finish(self, session) -> str:
        session.stop()
        if not session.keep:
            return ""
        note = self._snapshot(session)
        if not note["lines"]:
            self.drafts.delete(session.note_id)
            return ""
        mid = self.store.save(note)
        self.drafts.delete(mid)
        return mid

    def finish_async(self, session, completed, failed) -> None:
        done = threading.Event()
        with self._lock:
            self._pending.add(done)

        def work():
            try:
                mid = self.finish(session)
            except Exception:
                log.exception("Could not finish meeting")
                failed()
                return
            finally:
                done.set()
                with self._lock:
                    self._pending.discard(done)
            completed(mid)

        threading.Thread(target=work, name="meeting-stop", daemon=True).start()

    def drain(self) -> None:
        with self._lock:
            pending = tuple(self._pending)
        for done in pending:
            done.wait()


def summarize(store, mid, polisher, progress):
    from .llm import summarize_meeting
    from .meetings import transcript_text

    meeting = store.load(mid)
    if meeting is None:
        return
    if not polisher.reachable(wait=True):
        store.save_summary(meeting, summary_error="AI unavailable. The transcript is saved. "
                           "Check Smart features, then click Summarize again.")
        return
    try:
        title, summary = summarize_meeting(polisher, transcript_text(meeting["lines"]), progress)
    except Exception as exc:
        log.exception("Meeting summary failed")
        store.save_summary(meeting, summary_error=f"The summary failed ({exc}). Click Summarize again.")
    else:
        store.save_summary(meeting, title=title, summary=summary, summary_error="")
