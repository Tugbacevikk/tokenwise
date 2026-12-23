"""Which files a request is probably about, from its words alone. No model is called.

Used when a project is so large that its map has room for file paths only: the most likely
files then keep their functions and classes in the map. Ranking is BM25 over the words in each
file's path and in the names it defines (`getUserName` counts as get, user, name)."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable
from functools import lru_cache

_WORD = re.compile(r"[^\W\d_]+", re.U)
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_COMMON = frozenset(
    "the a an and or to of in on for with from by is are be it its this that as at not no when if"
    " should must can add fix fixed make made use used new def class self return none true false"
    " int str bool async function const export public private static void py js ts src lib init"
    " bir ve ile için da de olsun ekle düzelt yap değil".split()
)
_K, _B = 1.2, 0.6
PATH_WEIGHT = 3  # a word in the path says more than one among a hundred method names


def _stem(word: str) -> str:
    for ending in ("ations", "ation", "ings", "ing", "ies", "ers", "er", "ed", "es", "s", "e"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[: -len(ending)]
    return word


def words(text: str) -> list[str]:
    found = (w.lower() for part in _WORD.findall(text) for w in _CAMEL.split(part))
    return [_stem(w) for w in found if len(w) > 2 and w not in _COMMON]


@lru_cache(maxsize=20_000)
def _terms(path: str, symbols: tuple[str, ...]) -> Counter[str]:
    names = " ".join(s.split("(")[0] for s in symbols)
    counts = Counter(words(names))
    for word in words(path):
        counts[word] += PATH_WEIGHT
    return counts


def ranked_files(request: str, files: Iterable[tuple[str, tuple[str, ...]]]) -> list[str]:
    """Paths by how well they match, best first; files that share no word are left out.
    `files` are (path, outline) pairs."""
    wanted = set(words(request))
    docs = [(path, _terms(path, symbols)) for path, symbols in files]
    if not wanted or not docs:
        return []
    average = sum(sum(t.values()) for _, t in docs) / len(docs) or 1
    seen = Counter(w for _, terms in docs for w in wanted if w in terms)
    scores = []
    for path, terms in docs:
        length = _K * (1 - _B + _B * sum(terms.values()) / average)
        score = 0.0
        for word in wanted:
            if count := terms.get(word, 0):
                rare = math.log(1 + (len(docs) - seen[word] + 0.5) / (seen[word] + 0.5))
                score += rare * count * (_K + 1) / (count + length)
        if score:
            scores.append((-score, path))
    return [path for _, path in sorted(scores)]
