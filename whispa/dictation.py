"""The shared text pipeline for new dictations and history edits."""

from __future__ import annotations

import logging
import time

from . import styles, textproc
from .formatting import preserve_versions

log = logging.getLogger(__name__)

_TECH_TERMS = {
    "git hub": "GitHub", "git lab": "GitLab", "type script": "TypeScript",
    "java script": "JavaScript", "node dot js": "Node.js", "node.js": "Node.js",
    "vs code": "VS Code", "v s code": "VS Code", "c plus plus": "C++",
    "c sharp": "C#", "a p i": "API", "s q l": "SQL", "j s o n": "JSON",
    "h t t p s": "HTTPS", "h t m l": "HTML", "c s s": "CSS",
}


def wait_for_speech(transcriber, cancelled) -> bool:
    """Allow Escape during a first download and surface a failed load immediately."""
    deadline = time.monotonic() + 300
    while not transcriber.ready.wait(timeout=.1):
        if cancelled():
            return False
        if getattr(transcriber, "error", None):
            raise RuntimeError("Speech model failed to load. Check Settings.")
        if time.monotonic() >= deadline:
            raise RuntimeError("Speech model is still loading")
    return not cancelled()


def format_dictation(raw: str, mode: str, cfg, dictionary, polisher, *,
                     app: str = "", context=(), allow_ai=True, history=False) -> str:
    """History edits don't use the current screen, translation target or snippet expansions."""
    terms, corrections = dictionary.snapshot()
    known = {t.lower() for t in terms}
    names = [] if history else [n for n in context if n.lower() not in known]
    technical = mode == "technical" or (cfg.mode == "auto" and styles.category(app) == "code")
    defaults = _TECH_TERMS if technical and cfg.smart_formatting else {}
    replacements = {**defaults, **corrections, **cfg.replacements}
    text = textproc.process(raw, fillers=cfg.remove_fillers, commands=cfg.voice_commands,
                            replacements=replacements, terms=terms, smart=cfg.smart_formatting,
                            self_corrections=mode != "exact" and cfg.self_corrections)
    if names:
        text = textproc.apply_terms(text, names, threshold=0.86, min_len=5, case_only=False)
    snippets = {} if history else dictionary.snippets_snapshot()
    triggers = textproc.find_snippets(text, snippets)
    if mode != "exact" and allow_ai:
        polished = polisher.polish(
            text, app=app, terms=terms + names[:40],
            mode_prompt=styles.prompt_for(mode, cfg.custom_mode_prompt),
            language="" if history else cfg.output_language, allow_drop=mode == "notes")
        if history and polisher.last_issue == "unavailable":
            raise RuntimeError(f"{styles.mode_name(mode)} needs the local AI")
        if not polished or not polished.strip():
            polished = text
        if cfg.smart_formatting:
            polished = preserve_versions(text, polished)
        if not triggers or textproc.find_snippets(polished, snippets) == triggers:
            # The model can reintroduce spelling mistakes. Honor the user's corrections.
            text = textproc.apply_replacements(polished, replacements)
    text = styles.apply(text, mode, keep=set(terms) | set(names))
    if triggers:
        # Expand last so the AI and formatting rules never change stored snippet bodies.
        text = textproc.expand_snippets(text, snippets)
        log.info("Snippets used: %d", len(triggers))
    return text.strip()  # a trailing newline can send a chat message
