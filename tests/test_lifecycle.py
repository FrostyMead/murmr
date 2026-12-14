"""Interleavings around async recording, AI edits and shutdown."""
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from whispa import app, audio, commands, focus, textproc
from whispa.app import MurmrApp
from whispa.config import LLMCleanup
from whispa.hotkey import Hotkey, PTTStateMachine
from whispa.llm import Polisher
from whispa.meeting_tasks import MeetingArchive, summarize
from whispa.meetings import Line, MeetingSession, MeetingStore


def test_missed_modifier_release_does_not_break_hands_free():
    stopped = []
    sm = PTTStateMachine(Hotkey.parse("ctrl+alt"), on_start=lambda: None,
                         on_stop=lambda: stopped.append(1), on_cancel=lambda _: None, on_lock=lambda: None)
    sm.press({"ctrl", "alt"})
    sm.reconcile_modifiers(lambda key: False)
    assert not stopped
    sm.reconcile_modifiers(lambda key: True)
    sm.reconcile_modifiers(lambda key: False)
    assert not stopped
    sm.reconcile_modifiers(lambda key: False)
    assert stopped == [1] and not sm.held
    sm.toggle_hands_free()
    sm.reconcile_modifiers(lambda key: False)
    sm.reconcile_modifiers(lambda key: False)
    assert sm.state == sm.LOCKED


def test_hung_open_after_release_recovers():
    m = MagicMock()
    m._rec_id, m._mic_open_id, m.recording, m.recorder.wedged = 5, 4, False, False
    MurmrApp._check_mic_opened(m, 5)
    assert m.recorder.wedged
    m._on_mic_wedged.assert_called_once()


def test_no_device_scan_on_success(monkeypatch):
    rec = audio.Recorder()
    monkeypatch.setattr(rec, "_open_device", lambda dev: None)
    monkeypatch.setattr(audio, "fallback_input_devices", lambda: pytest.fail("scanned"))
    rec.start()


def test_speech_wait_is_cancellable_and_reports_failure():
    t = SimpleNamespace(ready=threading.Event(), error=RuntimeError("load"))
    assert not app.wait_for_speech(t, lambda: True)
    with pytest.raises(RuntimeError, match="failed to load"):
        app.wait_for_speech(t, lambda: False)


def test_cancel_while_command_is_being_transcribed(monkeypatch):
    m = MagicMock()
    m._cancelled.side_effect = [False, False, True]
    m.transcriber.transcribe.return_value = "volume down"
    with patch.object(commands, "run") as run:
        MurmrApp._process_command(m, np.ones(16000), 16000, 1)
        run.assert_not_called()
    m.bridge.discarded.emit.assert_called_once()
    m.injector.copy_selection.assert_not_called()


def test_password_never_uses_clipboard_fallback(monkeypatch):
    m = MagicMock()
    m._cancelled.return_value = False
    m.cfg.computer_commands = False
    m.transcriber.transcribe.return_value = "Edit this"
    monkeypatch.setattr(focus, "inspect", lambda: focus.Focus(is_password=True))
    MurmrApp._process_command(m, np.ones(16000), 16000, 1)
    MurmrApp._read_selection(m)
    with patch.object(app.threading, "Thread", side_effect=lambda target, **kw: SimpleNamespace(start=target)):
        MurmrApp.add_selection_to_dictionary(m)
    m.injector.copy_selection.assert_not_called()
    m.polisher.command.assert_not_called()
    m.dictionary.add_term.assert_not_called()


def test_remote_context_needs_separate_consent():
    p = Polisher(LLMCleanup(base_url="https://example.invalid", allow_remote=True))
    for share in (False, True):
        p.cfg.share_remote_context = share
        system = p._messages("hello", "ExampleApp", ["ScreenName"])[0]["content"]
        assert ("ExampleApp" in system) == share
        assert ("ScreenName" in system) == share
        with patch.object(p, "_chat", return_value="reply") as chat:
            p.command("say hello", None, app="ExampleApp")
            assert ("ExampleApp" in str(chat.call_args)) == share


@pytest.mark.parametrize("delete", [True, False])
def test_summary_cannot_undo_user_edits(tmp_path, delete):
    store = MeetingStore(tmp_path)
    mid = store.save({"started": 1, "lines": [vars(Line(0, "Unknown", "test"))]})

    def during_summary(*args):
        if delete:
            store.delete(mid)
        else:
            store.update(mid, lambda note: note["lines"][0].update(who="Sam"))
        return "stale", "stale"

    with patch("whispa.llm.summarize_meeting", during_summary):
        summarize(store, mid, MagicMock(), lambda text: None)
    current = store.load(mid)
    if delete:
        assert current is None
    else:
        assert current["lines"][0]["who"] == "Sam" and not current.get("summary")


def test_drain_waits_for_notes_and_recovers_crash(tmp_path):
    store = MeetingStore(tmp_path)
    archive = MeetingArchive(store)
    session = MeetingSession([], lambda *_: "")
    session.lines = [Line(0, "You", "first line")]
    session._thread = threading.current_thread()
    session.running = True
    archive.track(session)
    session.on_update()
    assert not store.list()
    store.recover()
    assert store.load(session.note_id)["lines"][0]["text"] == "first line"
    store.delete(session.note_id)
    store.recover()
    assert not store.list()
    proceed = threading.Event()
    session.stop = lambda: proceed.wait(2)
    archive.finish_async(session, lambda mid: None, lambda: pytest.fail("save failed"))
    drained = threading.Event()
    t = threading.Thread(target=lambda: (archive.drain(), drained.set()))
    t.start()
    assert not drained.wait(.05)
    proceed.set()
    t.join(2)
    assert drained.is_set() and store.load(session.note_id)


def test_captions_cannot_create_a_draft(tmp_path):
    archive = MeetingArchive(MeetingStore(tmp_path))
    session = MeetingSession([], lambda *_: "", keep=False, lines=[Line(0, "You", "private")])
    archive.track(session)
    session.on_update()
    archive.finish(session)
    assert not list(tmp_path.rglob("*"))


def test_exact_dictionary_entries_beat_similar_names_and_keep_following_words():
    terms = ["Kubernetes", "Kubernetis", "PyTorch"]
    assert textproc.apply_terms("Kubernetes is ready", terms) == "Kubernetes is ready"
    assert textproc.apply_terms("Kubernetis is ready", terms) == "Kubernetis is ready"
    assert textproc.apply_terms("Use Py Torch now.", terms) == "Use PyTorch now."
    assert textproc.apply_terms("Py. Torch", terms) == "Py. Torch"


@pytest.mark.parametrize("history", [False, True])
def test_version_survives_dictation_and_redo(tmp_path, history):
    from whispa.config import Config
    from whispa.dictation import format_dictation
    from whispa.learn import Dictionary

    polisher = MagicMock()
    polisher.polish.return_value = "Try version 4.3."
    result = format_dictation("Try version four point oh point three.", "formal",
                              Config(), Dictionary(tmp_path / "dict.json"), polisher,
                              history=history)
    assert result == "Try version 4.0.3."
    assert polisher.polish.call_args.args[0] == result


def test_oversize_clip_does_not_evict_existing_samples(tmp_path):
    from whispa.learn import TrainingStore

    store = TrainingStore(tmp_path, max_mb=1)
    sid = store.add(np.zeros(16000), 16000, "keep")
    assert sid
    assert store.add_read(np.zeros(24_000 * 14), 24000, "too long", "") is None
    assert (tmp_path / f"{sid}.wav").exists()
    assert store.stats()["clips"] == 1


def test_empty_final_transcript_discards_partial_draft(tmp_path):
    archive = MeetingArchive(MeetingStore(tmp_path))
    session = MeetingSession([], lambda *_: "")
    archive.track(session)
    archive.drafts.save({"id": session.note_id, "started": 1, "lines": []})
    assert not archive.finish(session)
    archive.store.recover()
    assert archive.store.load(session.note_id) is None


def test_failed_local_model_and_gpu_do_not_leave_waiters_hanging(tmp_path, monkeypatch):
    from whispa import asr

    transcriber = asr.Transcriber(str(tmp_path))
    monkeypatch.setattr(asr, "select_providers", lambda _: (["CUDAExecutionProvider"], "CUDA"))
    monkeypatch.setattr(transcriber, "_lean_options", lambda providers: ("lean", providers))
    attempts = []

    def fail(name, quantization, providers, options):
        assert transcriber.error is None
        attempts.append((name, providers[0], options))
        raise RuntimeError("unavailable")

    monkeypatch.setattr(asr, "_load", fail)
    with pytest.raises(RuntimeError, match="unavailable") as err:
        transcriber.load()
    assert len(attempts) == 4
    assert attempts[-1] == (asr.BASE_MODEL, "CPUExecutionProvider", "lean")
    assert transcriber.error is err.value
    assert not transcriber.ready.is_set()


def test_failed_live_chunk_retries_all_audio():
    from concurrent.futures import Future

    from whispa.streaming import LiveSession

    transcribe = MagicMock(return_value="whole recording")
    session = LiveSession(transcribe)
    chunk = Future()
    chunk.set_exception(RuntimeError("interrupted"))
    session.parts.append(chunk)
    session.cut = 8000
    recording = np.zeros(16000)
    assert session.finish(recording, 16000) == "whole recording"
    transcribe.assert_called_once_with(recording, 16000)
