"""Findings and reports are written in Turkish; this gives them in English, from the phrasebook
the web page uses (`static/en.json`, "Turkish with {} slots": "English with the same slots")."""

from __future__ import annotations

import json
import locale
import os
import re
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

BOOK = Path(__file__).parent / "static" / "en.json"
Translate = Callable[[str], str]


@lru_cache(maxsize=1)
def _book() -> tuple[dict[str, str], list[tuple[re.Pattern[str], str]]]:
    phrases = json.loads(BOOK.read_text("utf-8"))
    slotted = sorted((k for k in phrases if "{}" in k), key=lambda k: -len(k.replace("{}", "")))
    return phrases, [(re.compile("(.*?)".join(map(re.escape, k.split("{}"))), re.S), phrases[k])
                     for k in slotted]  # fmt: skip


def _closed(value: str) -> bool:
    """Every ")" in it has its "(" before it, and the other way round."""
    depth = 0
    for char in value:
        depth += (char == "(") - (char == ")")
        if depth < 0:
            return False
    return depth == 0


def to_english(text: str) -> str:
    """The same rules as `tr()` in index.html: an exact phrase, else the pattern with the most
    fixed text, whose values are translated too. Text it does not know stays as it is."""
    phrases, patterns = _book()
    if not text.strip():
        return text
    if text in phrases:
        return phrases[text]
    for pattern, english in patterns:
        found = pattern.fullmatch(text)
        if found is None or not all(map(_closed, found.groups())):
            continue  # the second: a slot that swallowed the start of the next item of a list
        values = iter(found.groups())

        def value(slot: re.Match[str], found=found, values=values) -> str:
            part = found[int(slot[1]) + 1] if slot[1] else next(values)
            return to_english(part)

        return re.sub(r"\{(\d*)\}", value, english)
    return text


def system_language() -> str:
    """ "tr" on a computer set to Turkish, else "en"."""
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if os.environ.get(name):
            return "tr" if os.environ[name].lower().startswith("tr") else "en"
    name = locale.getlocale()[0] or ""
    return "tr" if name.lower().startswith(("tr_", "turkish")) else "en"


def translator(language: str) -> Translate:
    """For a `language` setting: "en", "tr" or "auto" (the computer's language)."""
    chosen = system_language() if language == "auto" else language
    return str if chosen == "tr" else to_english
