"""The English phrasebook covers every Turkish text the page can show: its own and the server's."""

import ast
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent / "tokenwise"
BOOK = json.loads((ROOT / "static" / "en.json").read_text("utf-8"))
PATTERNS = [re.compile(".*?".join(map(re.escape, k.split("{}"))), re.S) for k in BOOK]
TURKISH = re.compile(r"[çğıöşüÇĞİÖŞÜ]")
# Turkish that never reaches the page on its own: prompts, terminal reports, word lists
SKIPPED = re.compile(
    r"^(İstek: |#|\*\*|\||_|- |Çözülenler|Düzelt|kötüleşti: |önem )|^\{last\[|bilinmeyen araç|"
    r"kurulu değil|coverage\.json|Önceki öneri|commit'te değişti|hata düzeltmesi$|bağımlı$|"
    r"tokenwise scan|önceden vardı|^X kötüleşti$|^; öneri hazır|Son sorun|^ |Önce: $|Açık bulgu"
)


def covered(text: str) -> bool:
    return any(p.fullmatch(text) for p in PATTERNS)


def server_texts() -> list[str]:
    found = []
    for name in ("analyzers", "js_security", "lang_security", "external", "release", "health", "web",
                 "services/changes", "services/chat", "services/assistant", "services/records",
                 "services/setup", "services/messages"):  # fmt: skip
        tree = ast.parse((ROOT / f"{name}.py").read_text("utf-8"))
        inside = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
        inside |= {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}  # docstrings
        for node in ast.walk(tree):
            if isinstance(node, ast.JoinedStr):
                text = "".join(v.value if isinstance(v, ast.Constant) else "X" for v in node.values)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                if id(node) in inside:
                    continue
                text = re.sub(r"\{\w+\}", "X", node.value)
            else:
                continue
            if TURKISH.search(text) and " " in text and not SKIPPED.search(text):
                found.append(text.replace("`", ""))
    return found


@pytest.mark.parametrize("text", server_texts())
def test_server_text_has_english(text):
    pieces = [text, text + "X", "X" + text]  # some are the start of a longer sentence
    assert any(covered(p) for p in pieces) or any(text in k.replace("{}", "X") for k in BOOK), text


def test_page_text_has_english():
    page = (ROOT / "static" / "index.html").read_text("utf-8")
    script = page[page.index("<script>") :]
    texts = [a or b for a, b in re.findall(r'"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\]|\\.)*)`', script)]
    html = re.sub(r"<style>.*?</style>", "", page[: page.index("<script>")], flags=re.S)
    texts += [t.strip() for t in re.findall(r">([^<>]+)<", html)]
    texts += re.findall(r'(?:title|placeholder|aria-label)="([^"]+)"', html)
    missing = []
    for text in texts:
        text = re.sub(r"\$\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", "X", text).replace("\\n", "\n").strip()
        if TURKISH.search(text) and text not in ("Türkçe",) and not covered(text):
            if not any(text in k.replace("{}", "X") for k in BOOK):
                missing.append(text)
    assert not missing


def test_english_side_is_english_and_keeps_the_values():
    for turkish, english in BOOK.items():
        assert not TURKISH.search(english), english
        slots = english.count("{}") + len(re.findall(r"\{\d\}", english))
        assert slots <= turkish.count("{}"), english
