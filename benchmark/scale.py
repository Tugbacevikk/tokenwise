"""How long the parts that run before any model call take on a large project. No model is called.

python benchmark/scale.py <project folder> [more folders]     # prints a Markdown table
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from tokenwise.config import load_settings
from tokenwise.graph import build_graph
from tokenwise.lookup import mentioned_targets
from tokenwise.pipeline import GRAPH_FILE_LIMIT
from tokenwise.repo_map import estimate_tokens, fit_map, list_source_files, source_tokens


def timed(work):
    start = time.perf_counter()
    result = work()
    return result, time.perf_counter() - start


def measure(root: Path) -> str:
    settings = load_settings(root)
    files, listing = timed(lambda: list_source_files(settings))
    (text, level), first = timed(lambda: fit_map(settings, files))
    _, again = timed(lambda: fit_map(settings, files))
    _, lookup = timed(lambda: mentioned_targets("fix QuerySet.filter", settings, files))
    _, graph = timed(lambda: build_graph(settings, files))
    used = "" if len(files) <= GRAPH_FILE_LIMIT else " (not used by the router)"
    return (
        f"| {root.resolve().name} | {len(files):,} | {source_tokens(settings, files):,} | "
        f"{estimate_tokens(text):,} ({level}) | {listing:.2f} | {first:.2f} | {again:.2f} | "
        f"{lookup:.2f} | {graph:.2f}{used} |"
    )


if __name__ == "__main__":
    print("| Project | Files | Source tokens | Map tokens (detail) | List (s) | Map, first (s) | "
          "Map, again (s) | Name lookup (s) | Import graph (s) |")  # fmt: skip
    print("| --- |" + " ---: |" * 8)
    for folder in sys.argv[1:]:
        print(measure(Path(folder)), flush=True)
