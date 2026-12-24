"""Notices a model that is going round in circles, so its answer can be stopped.

Small models sometimes repeat the same lines until the token limit: up to half an hour on a
slow machine, for an answer that is worthless. Only exact repetition at the end counts, and
enough of it that ordinary code (a table, a row of closing braces) is not mistaken for it."""

from __future__ import annotations

MAX_BLOCK = 40  # lines in the repeated part
MIN_TIMES = 5
MIN_CHARS = 600  # the repeated text altogether


def runs_in_circles(text: str) -> bool:
    lines = text.split("\n")[:-1]  # the last one may still be growing
    for size in range(1, min(MAX_BLOCK, len(lines) // MIN_TIMES) + 1):
        block = lines[-size:]
        if not any(line.strip() for line in block):
            continue
        times = 1
        while lines[-size * (times + 1) : -size * times] == block:
            times += 1
        if times >= MIN_TIMES and times * (sum(map(len, block)) + size) >= MIN_CHARS:
            return True
    return False
