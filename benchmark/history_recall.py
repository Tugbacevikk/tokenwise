"""Can the files a change needs be found from the request alone? Measured on a project's own
history, without a model: the request is a commit's message, the answer the source files that
commit changed (1 to 3 files, tests and docs not counted).

    python benchmark/history_recall.py <git repository> [commits]
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from tokenwise.config import load_settings
from tokenwise.lookup import mentioned_targets, named_files
from tokenwise.relevance import ranked_files
from tokenwise.repo_map import (
    estimate_tokens,
    file_outline,
    fit_map,
    is_support_file,
    is_test_file,
    list_source_files,
)


def main(root: Path, limit: int) -> None:
    log = subprocess.run(
        ["git", "log", "--no-merges", f"-{limit}", "--name-only", "--format=%x00%B%x01"],
        cwd=root, capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    settings = load_settings(root)
    files = [f for f in list_source_files(settings) if not is_test_file(f)]
    known = set(files)
    outlines = [(f, file_outline(root, f)[1]) for f in files]
    found = {8: 0.0, 20: 0.0, 40: 0.0}
    named = in_map = 0.0
    used = 0
    for entry in log.split("\0")[1:]:
        message, _, names = entry.partition("\1")
        code = [n for n in names.split() if n.endswith(settings.extensions)]
        needed = {n for n in code if not is_test_file(n) and not is_support_file(n)}
        if not 1 <= len(needed) <= 3 or not needed <= known:
            continue
        used += 1
        ranking = ranked_files(message, outlines)
        for top in found:
            found[top] += len(needed & set(ranking[:top])) / len(needed)
        plain = {p for p, _ in mentioned_targets(message, settings, files)}
        plain |= set(named_files(message, files))
        named += len(needed & plain) / len(needed)
        text, _ = fit_map(settings, files, message)
        in_map += sum(f"{n}\n  " in text or "lines]\n  " in text.partition(n)[2][:40]
                      for n in needed) / len(needed)  # fmt: skip
    text, level = fit_map(settings, files, "")
    name = root.resolve().name
    print(f"{name}: {len(files)} files, map {estimate_tokens(text)} tokens ({level}),"
          f" {used} commits")  # fmt: skip
    print(f"  named in the message: {named / used:.0%}")
    for top, total in found.items():
        print(f"  among the best {top}: {total / used:.0%}")
    print(f"  shown with their functions in the map: {in_map / used:.0%}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 300)
