"""The first pass must work without Apple Intelligence or Ollama."""
from unittest.mock import Mock

import pytest

from whispa.config import Config
from whispa.dictation import format_dictation
from whispa.learn import Dictionary
from whispa.revisions import resolve_revisions


@pytest.mark.parametrize("spoken,expected", [
    ("Book it on Friday. No, actually, Monday at 3.", "Book it on Monday at 3."),
    ("Meet on Tuesday, sorry, on Wednesday.", "Meet on Wednesday."),
    ("Please send it to John, I mean Mike.", "Please send it to Mike."),
    ("Call Sam. No wait, call Sam tomorrow.", "Call Sam tomorrow."),
    ("Call Sarah, actually, call Tom instead.", "Call Tom instead."),
    ("Send to John, I mean to Mike.", "Send to Mike."),
    ("Send it to Joe, no actually send it to Sam.", "Send it to Sam."),
    ("At 3 pm, no, make that 4 pm.", "At 4 pm."),
    ("Meet Friday morning, change that to Thursday afternoon.", "Meet Thursday afternoon."),
    ("Send it to Sara, no, Sam.", "Send it to Sam."),
    ("We need 12, that should be 15.", "We need 15."),
    ("Use version 4.0.3, I mean version 4.0.4.", "Use version 4.0.4."),
    ("Make it twenty dollars I mean thirty dollars.", "Make it thirty dollars."),
    ("I need five, sorry six, no wait seven.", "I need seven."),
    ("Try version four point zero point three, no wait four point zero point four.", "Try version 4.0.4."),
])
def test_offline_revisions(tmp_path, spoken, expected):
    assert format_dictation(spoken, "formal", Config(), Dictionary(tmp_path / "words"),
                            None, allow_ai=False) == expected


@pytest.mark.parametrize("text", [
    "I mean it.", "Sorry, I can't today.", "I bought one. No one else did.",
    "Send it to John, I mean it.", "Can we actually start tomorrow?",
    "Tomorrow, sorry, I can't.", "There was no wait at the airport.",
    "I actually prefer the first one.", "I need a correction to my account.",
    "She said she was sorry she was late.",
    "Call Sarah. No problem.", "Call Sarah, no thanks.",
    "Meet Tuesday.\nNo wait, Wednesday.", "We have no one on duty.",
])
def test_ordinary_speech_is_preserved(text):
    assert resolve_revisions(text) == text


def test_revisions_precede_ai_and_respect_exact_and_opt_out(tmp_path):
    cfg = Config()
    dictionary = Dictionary(tmp_path / "words")
    spoken = "Book Tuesday, no wait, Wednesday."
    ai = Mock()
    ai.polish.side_effect = lambda text, **kwargs: text
    assert format_dictation(spoken, "formal", cfg, dictionary, ai) == "Book Wednesday."
    assert ai.polish.call_args.args[0] == "Book Wednesday."
    assert format_dictation(spoken, "exact", cfg, dictionary, None) == spoken
    cfg.self_corrections = False
    assert format_dictation(spoken, "formal", cfg, dictionary, None, allow_ai=False) == spoken
