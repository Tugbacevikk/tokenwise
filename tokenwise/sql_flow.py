"""A query handed from function to function until one of them runs it.

Each language module lists its *passes*: "function `find` gives its parameter 1 to `run` as
argument 0". From these and the functions known to run SQL follows which others do too, one
step at a time (a -> b -> c). Shared by python_sql.py, lang_security.py and php_security.py."""

from __future__ import annotations

from collections.abc import Iterable
from typing import NamedTuple

Runners = dict[str, set[int]]  # functions that run a parameter as SQL: name -> positions
MAX_STEPS = 4  # functions between the one that builds the query and the database


class Pass(NamedTuple):
    function: str
    parameter: int
    called: str
    argument: int
    to_database: bool  # `called` is a database method (`cursor.execute`) by its name


def runners(passes: Iterable[Pass], imported: Runners | None = None) -> Runners:
    """The functions of one file that run a parameter as SQL, themselves or through others.
    `imported`: the same for the files it imports."""
    passes = list(passes)
    found: Runners = {}
    for p in passes:
        if p.to_database:
            found.setdefault(p.function, set()).add(p.parameter)
    for _ in range(MAX_STEPS):
        known = {**(imported or {}), **found}
        more = [p for p in passes if p.argument in known.get(p.called, ())
                and p.parameter not in found.get(p.function, ())]  # fmt: skip
        if not more:
            break
        for p in more:
            found.setdefault(p.function, set()).add(p.parameter)
    return found


def merge(parts: Iterable[Runners]) -> Runners:
    merged: Runners = {}
    for part in parts:
        for name, positions in part.items():
            merged[name] = merged.get(name, set()) | positions
    return merged


def across_files(passes: dict[str, list[Pass]], uses: dict[str, set[str]]) -> dict[str, Runners]:
    """For each file, what the files it uses offer: file -> their functions that run SQL."""
    own = {path: runners(found) for path, found in passes.items()}
    imported: dict[str, Runners] = {}
    for _ in range(MAX_STEPS):
        imported = {path: merge(own[u] for u in used if own.get(u)) for path, used in uses.items()}
        again = {path: runners(found, imported.get(path)) for path, found in passes.items()}
        if again == own:
            break
        own = again
    return {path: found for path, found in imported.items() if found}
