"""The English phrasebook covers every Turkish text the page can show: its own and the server's."""

import ast
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent / "tokenwise"
BOOK = json.loads((ROOT / "static" / "en.json").read_text("utf-8"))
PATTERNS = [
    re.compile(".*?".join(map(re.escape, k.replace("`", "").split("{}"))), re.S) for k in BOOK
]
TURKISH = re.compile(r"[çğıöşüÇĞİÖŞÜ]")
# Turkish that never reaches the page on its own: prompts, terminal reports, word lists
SKIPPED = re.compile(
    r"^(İstek: |# |\*\*(?!Genel|Risk)|_\(|- X)|^\{last\[|bilinmeyen araç|"
    r"kurulu değil|coverage\.json|Önceki öneri|bağımlı$|"
    r"^; öneri hazır|Son sorun|^ |Önce: $"
)


def covered(text: str) -> bool:
    return any(p.fullmatch(text.replace("`", "")) for p in PATTERNS)


def server_texts() -> list[str]:
    found = []
    for name in ("analyzers", "js_security", "lang_security", "php_security", "cli_server",
                 "server/doctor", "server/selftest", "external", "release", "health", "web",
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


def test_terminal_reports_in_english(tmp_path):
    """Whole reports, so that a text put together from parts is covered too."""
    import subprocess

    from tokenwise.config import Settings
    from tokenwise.health import scan, weekly_report
    from tokenwise.phrases import to_english, translator
    from tokenwise.release import assess, to_markdown

    def git(*args: str) -> None:
        who = ["-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", "-C", str(tmp_path), *who, *args], check=True, capture_output=True)

    def branches(n: int) -> str:
        return "def busy(x):\n" + "".join(
            f"    if x == {i}:\n        return {i}\n" for i in range(n)
        )

    git("init", "-q", "-b", "main")
    (tmp_path / "a.py").write_text(branches(14), "utf-8")
    (tmp_path / "b.py").write_text("import a\n\n\ndef use():\n    return a.busy(1)\n", "utf-8")
    git("add", "."), git("commit", "-qm", "fix: start")
    git("checkout", "-qb", "work")
    (tmp_path / "a.py").write_text(
        branches(24) + "\n\n" + branches(13).replace("busy", "more"), "utf-8"
    )
    git("commit", "-qam", "grow")
    settings = Settings(root=tmp_path)
    scan(settings)
    report = assess(settings, "main")
    assert report.new_findings and report.worse_findings
    for text in (to_markdown(report, to_english), weekly_report(settings, t=to_english)):
        assert "complex" in text and not TURKISH.search(text), text
    assert TURKISH.search(to_markdown(report))
    assert translator("tr")("Güvenlik") == "Güvenlik" and translator("en")("Güvenlik") == "Security"
    two = "f karmaşık (karmaşıklık 1 → 2); g karmaşık (karmaşıklık 3 → 4)"
    assert to_english(two) == "f is complex (complexity 1 → 2); g is complex (complexity 3 → 4)"


def test_the_computers_language_decides_unless_the_setting_does(tmp_path, monkeypatch):
    from tokenwise.config import load_settings
    from tokenwise.phrases import system_language

    monkeypatch.setenv("LC_ALL", "tr_TR.UTF-8")
    assert system_language() == "tr"
    monkeypatch.setenv("LC_ALL", "de_DE.UTF-8")
    assert system_language() == "en"
    monkeypatch.setenv("TOKENWISE_LANGUAGE", "tr")
    assert load_settings(tmp_path).language == "tr"
    monkeypatch.setenv("TOKENWISE_LANGUAGE", "xx")
    with pytest.raises(ValueError, match="language"):
        load_settings(tmp_path)
