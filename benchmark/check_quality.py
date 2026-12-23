"""Are the tasks' checks good enough to notice a wrong change? No model is called.

A check that passes says little if it would also pass for a subtly wrong solution. So each
task's reference solution is broken on purpose, one small mistake at a time and only in the
lines the solution adds (`<=` for `<`, 9 for 8, True for False, a line left out ...). The
check should fail for every such mistake. The ones it lets through are listed: each is either
a hole in the check, or a change that makes no real difference; a person has to decide which.

    python benchmark/check_quality.py [folder]   # default github; writes <folder>/check-quality.md
"""

from __future__ import annotations

import ast
import difflib
import json
import re
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
GITHUB = HERE / "github"
sys.path.insert(0, str(GITHUB))

from estimate import ScriptedModel  # noqa: E402

from tokenwise.benchmark import load_tasks  # noqa: E402
from tokenwise.checker import copy_project, run_command  # noqa: E402
from tokenwise.config import Settings  # noqa: E402
from tokenwise.editor import apply_changes  # noqa: E402
from tokenwise.pipeline import run  # noqa: E402

SWAPS = [
    (r"<=", "<"), (r">=", ">"), (r"(?<![<=>-])<(?![<=/])", "<="), (r"(?<![<=>-])>(?![>=])", ">="),
    (r"===", "!=="), (r"!==", "==="), (r"(?<![=!<>])==(?!=)", "!="), (r"!=(?!=)", "=="),
    (r"\band\b", "or"), (r"\bor\b", "and"), (r"&&", "||"), (r"\|\|", "&&"), (r"\bnot ", ""),
    (r"\bTrue\b", "False"), (r"\bFalse\b", "True"), (r"\btrue\b", "false"), (r"\bfalse\b", "true"),
]  # fmt: skip
_NUMBER = re.compile(r"(?<![\w.])\d+(?![\w.])")
_STRING = re.compile(r"\"[^\"\n]*\"|'[^'\n]*'|`[^`\n]*`")
_COMMENT = re.compile(r"^\s*(#|//|\*|/\*|\"\"\"|''')")
CHECK_TIMEOUT = 120
MAX_PER_TASK = 40


def added_lines(old: str, new: str) -> list[int]:
    matcher = difflib.SequenceMatcher(None, old.splitlines(), new.splitlines(), autojunk=False)
    return [n for tag, _, _, a, b in matcher.get_opcodes() if tag != "equal" for n in range(a, b)]


def mutants(path: str, old: str, new: str) -> list[tuple[int, str, str]]:
    """(line number, the broken line or "" when it is left out, whole new text)."""
    lines = new.splitlines(keepends=True)
    found = []
    for n in added_lines(old, new):
        line = lines[n]
        body = line.rstrip("\r\n")
        if not body.strip() or _COMMENT.match(body):
            continue
        quoted = [m.span() for m in _STRING.finditer(body)]
        variants = [""]  # the line left out
        for pattern, other in SWAPS:
            for m in re.finditer(pattern, body):
                if not any(a <= m.start() < b for a, b in quoted):
                    variants.append(body[: m.start()] + other + body[m.end() :])
        for m in _NUMBER.finditer(body):
            if not any(a <= m.start() < b for a, b in quoted):
                variants.append(body[: m.start()] + str(int(m.group()) + 1) + body[m.end() :])
        for variant in dict.fromkeys(variants):
            text = "".join([*lines[:n], variant + "\n" if variant else "", *lines[n + 1 :]])
            if path.endswith(".py") and not _parses(text):
                continue  # any check notices a syntax error; it proves nothing
            found.append((n + 1, variant, text))
    return found


def _parses(text: str) -> bool:
    try:
        ast.parse(text)
    except SyntaxError:
        return False
    return True


def measure(task, ref: dict, folder: Path = GITHUB) -> dict:
    with tempfile.TemporaryDirectory(prefix="tw-quality-") as tmp:
        root = Path(tmp) / task.project.name
        copy_project(task.project, root)
        settings = Settings(root=root, cache=False)
        result = run(
            task.request, settings, ScriptedModel(json.dumps(ref["targets"]), ref["edits"])
        )
        if not result.ok:
            raise SystemExit(f"{task.name}: the reference edit did not apply: {result.error}")
        before = run_command(task.check, root, CHECK_TIMEOUT, folder / "checks")
        if before.passed:
            raise SystemExit(f"{task.name}: the check passes without any change")
        apply_changes(settings, result.changes)

        def check():
            for cache in root.rglob("__pycache__"):  # same size and second = stale bytecode
                shutil.rmtree(cache, ignore_errors=True)
            return run_command(task.check, root, CHECK_TIMEOUT, folder / "checks")

        good = check()
        row = {"task": task.name, "caught": 0, "total": 0, "missed": [], "skipped": good.skipped}
        if good.skipped:
            return row
        if not good.passed:
            raise SystemExit(f"{task.name}: the check fails on the reference solution")
        every = [(c, *m) for c in result.changes for m in mutants(c.path, c.old or "", c.new)]
        step = max(1, -(-len(every) // MAX_PER_TASK))
        for change, number, line, text in every[::step]:
            target = root / change.path
            kept = target.read_bytes()
            target.write_text(text, "utf-8")
            passed = check().passed
            target.write_bytes(kept)
            row["total"] += 1
            if passed:
                original = change.new.splitlines()[number - 1].strip()
                row["missed"].append([f"{change.path}:{number}", original, line.strip()])
            else:
                row["caught"] += 1
        return row


def markdown(rows: list[dict]) -> str:
    done = [r for r in rows if r["total"]]
    caught, total = sum(r["caught"] for r in done), sum(r["total"] for r in done)
    out = [
        "# Görev kontrollerinin kalitesi",
        "",
        "Her görevin doğru çözümü bilerek küçük küçük bozuldu ve kontrolün bunu fark edip "
        "etmediğine bakıldı (bkz. `benchmark/check_quality.py`). Model çağrılmadı.",
        "",
        f"**{total} hatanın {caught} tanesi yakalandı (%{100 * caught / max(1, total):.0f}).** "
        "Kaçanlar ya kontrolde bir boşluktur ya da davranışı değiştirmeyen bir farktır; hangisi "
        "olduğuna bir insan bakmalı.",
        "",
        "| Görev | Yakalanan | Kaçan |",
        "| --- | ---: | ---: |",
    ]
    for r in rows:
        cells = (
            "kontrol çalışamadı | –"
            if r["skipped"]
            else f"{r['caught']}/{r['total']} | {len(r['missed'])}"
        )
        out.append(f"| {r['task']} | {cells} |")
    out += ["", "## Kaçanlar", ""]
    for r in done:
        for where, before, after in r["missed"]:
            change = f"`` {after} ``" if after else "satır silindi"
            out.append(f"- **{r['task']}**, {where}: `` {before} `` → {change}")
    return "\n".join(out) + "\n"


def main() -> None:
    folder = HERE / (sys.argv[1] if len(sys.argv) > 1 else "github")
    refs = tomllib.loads((folder / "reference.toml").read_text("utf-8"))
    rows = []
    for task in load_tasks(folder / "tasks.toml"):
        rows.append(measure(task, refs[task.name], folder))
        print(f"{task.name}: {rows[-1]['caught']}/{rows[-1]['total']}", flush=True)
    (folder / "check-quality.md").write_text(markdown(rows), "utf-8")


if __name__ == "__main__":
    main()
