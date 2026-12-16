import sys
from types import SimpleNamespace

import pytest

from whispa import focus
from whispa.learn import CorrectionWatcher, Dictionary, find_corrections
from whispa.textproc import process


def mac_field(monkeypatch, attrs):
    def read(el, key, unused):
        return (0, attrs[key]) if key in attrs else (1, None)

    api = SimpleNamespace(
        AXIsProcessTrusted=lambda: True,
        AXUIElementCreateSystemWide=object,
        AXUIElementCreateApplication=lambda pid: object(),
        AXUIElementCopyAttributeValue=read,
        AXUIElementIsAttributeSettable=lambda *args: (0, True),
        kAXValueCFRangeType=4,
        AXValueCreate=lambda kind, span: span,
        AXUIElementCopyParameterizedAttributeValue=lambda el, key, span, unused:
            (0, attrs["contents"][span[0]:span[1]]),
    )
    monkeypatch.setitem(sys.modules, "ApplicationServices", api)
    monkeypatch.setitem(sys.modules, "AppKit", SimpleNamespace())
    return focus._mac_inspect()


@pytest.mark.parametrize("heard,meant", [("Sara", "Sarah"), ("Git Hub", "GitHub")])
def test_mac_last_edit_survives_restart(monkeypatch, tmp_path, heard, meant):
    attrs = {"AXFocusedUIElement": object(), "AXRole": "AXTextArea", "AXNumberOfCharacters": 0}
    field = mac_field(monkeypatch, attrs)
    before = field.read_text()
    assert before == ""
    path = tmp_path / "dictionary.json"
    watcher = CorrectionWatcher(Dictionary(path))
    monkeypatch.setattr(watcher, "_run", lambda *args: None)
    watcher.watch(field, before, heard, None)
    attrs.update(contents=heard, AXNumberOfCharacters=len(heard))
    assert watcher._poll(watcher._session)
    del attrs["AXNumberOfCharacters"]
    assert watcher._poll(watcher._session)
    attrs.update(contents=meant, AXNumberOfCharacters=len(meant))
    watcher.finish_latest()
    terms, corrections = Dictionary(path).snapshot()
    assert corrections == {heard.lower(): meant}
    assert process(f"Ask {heard}.", replacements=corrections, terms=terms) == f"Ask {meant}."


def test_mac_no_learning_from_secure_fields(monkeypatch):
    field = mac_field(monkeypatch, {"AXFocusedUIElement": object(), "AXRole": "AXTextField",
                                    "AXSubrole": "AXSecureTextField", "AXValue": "secret"})
    assert not field.readable and field.read_text() is None


def test_short_rewrites_are_not_names():
    for heard, meant in [("Tuesday", "Thursday"), ("4.0.3", "4.0.4"), ("Sara", "Bob")]:
        assert not find_corrections(heard, meant)


def test_ordinary_word_can_be_confirmed_or_dismissed_after_restart(tmp_path):
    path = tmp_path / "dictionary.json"
    dictionary = Dictionary(path)
    for heard, meant in [("rite", "write"), ("colour", "color")]:
        assert not dictionary.learn(find_corrections(heard, meant)[0])
    reloaded = Dictionary(path)
    assert reloaded.pending_snapshot() == [("colour", "color"), ("rite", "write")]
    reloaded.review_pending("rite", "write", True)
    reloaded.review_pending("colour", "color", False)
    saved = Dictionary(path)
    assert saved.pending_snapshot() == []
    assert saved.snapshot()[1] == {"rite": "write"}
