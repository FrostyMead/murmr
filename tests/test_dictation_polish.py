from concurrent.futures import Future
from unittest.mock import Mock

import pytest

from whispa.app import MurmrApp
from whispa.config import Config
from whispa.dictation import format_dictation
from whispa.inject import Injector
from whispa.learn import Dictionary
from whispa.textproc import process


def test_technical_terms_and_personal_overrides(tmp_path):
    cfg = Config()
    words = Dictionary(tmp_path / "dict.json")
    words.set_correction("git hub", "GitHub Enterprise")
    raw = "Use git hub with type script and node dot js."
    assert format_dictation(raw, "technical", cfg, words, None, allow_ai=False) == (
        "Use GitHub Enterprise with TypeScript and Node.js.")
    assert format_dictation("Play C sharp.", "formal", cfg, words, None,
                            allow_ai=False) == "Play C sharp."


def test_editor_context_and_empty_cleanup(tmp_path):
    cfg = Config()
    cfg.mode = "auto"
    words = Dictionary(tmp_path / "dict.json")
    ai = Mock()
    ai.polish.return_value = " "
    assert format_dictation("Check use effect in type script.", "formal", cfg, words, ai,
                            app="Cursor", context=["useEffect"]) == "Check useEffect in TypeScript."


def test_explicit_punctuation():
    assert process("Ready insert question mark yes insert comma please.") == "Ready? Yes, please."
    assert process("Explain the question mark.") == "Explain the question mark."
    assert process("How do I insert a comma?") == "How do I insert a comma?"
    assert process("insert comma", commands=False) == "insert comma"


def test_never_type_after_focus_change_or_held_modifier():
    for released, focused in [(False, True), (True, False)]:
        injector = Injector(wait_for_release=lambda: released)
        injector._paste = Mock()
        injector._type = Mock()
        with pytest.raises(RuntimeError):
            injector.inject("private", still_focused=lambda: focused)
        injector._paste.assert_not_called()
        injector._type.assert_not_called()


def test_cancelled_worker_releases_dock_and_duplicate_completion_is_safe():
    app = Mock()
    future = Future()
    future.cancel()
    MurmrApp._worker_finished(app, future)
    app.bridge.discarded.emit.assert_called_once()
    app.pending = 0
    MurmrApp._on_discarded(app)
    assert app.pending == 0


def test_uncertain_shortcut_does_not_duplicate_text(monkeypatch):
    monkeypatch.setattr("whispa.inject.copy_private", lambda text: True)
    injector = Injector(restore_clipboard=False)
    injector._send_shortcut = Mock(side_effect=OSError("interrupted"))
    injector._type = Mock()
    with pytest.raises(OSError):
        injector.inject("once")
    injector._type.assert_not_called()
    focus = iter([True, False])
    with pytest.raises(RuntimeError, match="Window changed"):
        injector.inject("once", still_focused=lambda: next(focus))
    injector._send_shortcut.assert_called_once()
