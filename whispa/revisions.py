"""Resolve explicit English revisions before optional AI editing.

Do not guess how many words to take back. Require matching kinds of values,
a name in a recipient position, or a repeated phrase anchoring the restart.
"""
from __future__ import annotations

import re

_PAUSE = r"[,.:!?…—– \t-]+"
_CUE = re.compile(
    rf"(?<![,.:!?…—– \t-]){_PAUSE}(?P<cue>(?:(?:no|sorry){_PAUSE})?"
    rf"(?:wait|actually|make (?:it|that)|i mean(?:t)?|change that to|that should be)"
    rf"|sorry|or rather|correction|no){_PAUSE}", re.I)
_NUM = (r"(?:\d+(?:[,.:]\d+)*|zero|one|two|three|four|five|six|seven|eight|nine|ten|"
        r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
        r"(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)"
        r"(?:[ -](?:one|two|three|four|five|six|seven|eight|nine))?)")
_SLOTS = (
    r"(?:version +|v)\d+(?:\.\d+)+",
    r"(?:(?:next|this|last) )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"today|tomorrow|yesterday|tonight)(?: (?:morning|afternoon|evening|night))?",
    r"january|february|march|april|may|june|july|august|september|october|november|december",
    rf"[$£€]?{_NUM}(?: ?(?:[ap]\.?m\.?|percent|%|dollars?|minutes?|hours?|days?|weeks?))?",
)
_PAIRS = [(re.compile(rf"(?<![\w.:])(?:{slot})$", re.I),
           re.compile(rf"(?:{slot})(?!\w)", re.I)) for slot in _SLOTS]
_RECIPIENT = re.compile(r"(?i:\b(to|with|ask|invite|call|email|tell|for|from|contact) )([A-Z][a-z]+)$")
_NAME = re.compile(r"[A-Z][a-z]+\b")
_WORD = re.compile(r"[\w'’]+")


def _cut(left: str, right: str, match: re.Match) -> int | None:
    cue = match["cue"].lower()
    if cue == "no" and re.match(r"one\b", right, re.I):
        return None  # "I bought one. No one else did."
    # A repeated preposition belongs to the replacement ("on Friday, sorry, on Monday").
    prep = re.match(r"(?:at|on|for|to|by) ", right, re.I)
    start = prep.end() if prep else 0
    for before, after in _PAIRS:
        old = before.search(left)
        if old and after.match(right, start):
            if not prep:
                return old.start()
            if re.search(r"\b" + prep[0] + "$", left[:old.start()], re.I):
                return old.start() - start
    # "She said she was sorry she was late" is not a restart. Require a
    # pause or a stronger cue for prose than for matching values.
    if cue in ("sorry", "actually") and match[0].strip() == match["cue"]:
        return None
    # "Please send it to Joe, no actually send it to Sam." Match at least
    # two words of the restart, within the same short clause.
    words = list(_WORD.finditer(left, max(0, len(left) - 160)))[-12:]
    restart = _WORD.findall(right[:96])
    if len(restart) >= 3 and cue not in ("no", "wait"):
        for a, b in reversed(list(zip(words, words[1:]))):
            if (a[0].lower() == restart[0].lower()
                    and b[0].lower() == restart[1].lower()
                    and not re.search(r"[.!?\n]", left[a.start():])):
                return a.start()
    name = _RECIPIENT.search(left)
    if name:
        repeated = re.match(re.escape(name[1]) + " ", right, re.I)
        new = _NAME.match(right, repeated.end() if repeated else 0)
        if (new and new[0] not in ("It", "The", "We", "That", "Can", "What", "This", "How", "Do",
                                   "I", "He", "She", "They", "You", "One", "Problem", "Thanks")
                and (cue not in ("no", "wait") or match[0].startswith((",", "—", "-")))):
            return name.start(1 if repeated else 2)
    return None


def resolve_revisions(text: str) -> str:
    pos = 0
    while match := _CUE.search(text, pos):
        left, right = text[:match.start()], text[match.end():]
        cut = _cut(left, right, match)
        if cut is None:
            pos = match.end()
            continue
        if left[cut].isupper() and (cut == 0 or left[:cut].rstrip().endswith((".", "!", "?"))):
            right = right[:1].upper() + right[1:]
        text = left[:cut] + right
        pos = cut
    return text
