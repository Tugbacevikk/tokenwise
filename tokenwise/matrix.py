"""The same tasks with several models, several times: success, cost and time side by side.

A cheap model that fails first and is replaced by a stronger one can cost more than starting
with the stronger one. So besides each model on its own, the ladder (start cheap, escalate on
failure) runs on the same tasks, and the money spent on attempts that were thrown away is shown.
"""

from __future__ import annotations

import math
import statistics

from .benchmark import Outcome, run_record, selection_from_runs, selection_markdown

LADDER = "ladder"


def wilson(passed: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval for a success rate; still sensible for few runs and for 0% or 100%."""
    if not total:
        return 0.0, 1.0
    rate = passed / total
    middle = rate + z * z / (2 * total)
    spread = z * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total))
    scale = 1 + z * z / total
    return max(0.0, (middle - spread) / scale), min(1.0, (middle + spread) / scale)


def row(runs: list[dict]) -> dict:
    """The totals of one variant, from its saved runs (`benchmark.run_record`)."""
    checked = [r for r in runs if r["passed"] is not None]
    passed = sum(r["passed"] for r in checked)
    low, high = wilson(passed, len(checked))
    cost, seconds = sum(r["cost"] for r in runs), sum(r["seconds"] for r in runs)
    return {
        "passed": passed,
        "checked": len(checked),
        "low": low,
        "high": high,
        "regressions": sum(r["regression"] for r in runs),
        "cost": cost,
        "cost_per_solved": cost / passed if passed else None,
        "wasted": sum(r["cost_before_escalation"] for r in runs),
        "median_seconds": statistics.median(r["seconds"] for r in runs) if runs else 0.0,
        "seconds_per_solved": seconds / passed if passed else None,
        "escalated": sum(r["escalated"] for r in runs),
    }


def matrix_json(results: dict[str, list[Outcome]]) -> dict:
    return {name: {"runs": [run_record(o) for o in found]} for name, found in results.items()}


def merge(parts: list[dict]) -> dict:
    """Several `matrix_json` results, for example one per machine, as one."""
    merged: dict = {}
    for part in parts:
        for name, data in part.items():
            merged.setdefault(name, {"runs": []})["runs"] += data["runs"]
    return merged


def matrix_markdown(data: dict, models: list[str]) -> str:
    results = {name: found["runs"] for name, found in data.items()}
    rows = {name: row(runs) for name, runs in results.items()}

    def number(value: float | None, fmt: str) -> str:
        return "–" if value is None else format(value, fmt)

    lines = [
        "# Models side by side",
        "",
        "| | Solved | 95% interval | Regressions | Cost ($) | Cost per solved ($) | "
        "Spent on dropped attempts ($) | Median time (s) | Time per solved (s) | Escalations |",
        "| --- |" + " ---: |" * 9,
    ]
    for name, r in rows.items():
        lines.append(
            f"| {name} | {r['passed']}/{r['checked']} | {r['low']:.0%}–{r['high']:.0%} | "
            f"{r['regressions']} | {r['cost']:.4f} | {number(r['cost_per_solved'], '.4f')} | "
            f"{r['wasted']:.4f} | {r['median_seconds']:.1f} | "
            f"{number(r['seconds_per_solved'], '.1f')} | {r['escalated']} |"
        )
    if LADDER in rows:
        lines += [
            "",
            f"{LADDER} = {' → '.join(models)}, started by the router, next one on failure.",
        ]
    lines += ["", "Runs of one task are not independent, so the real uncertainty is somewhat wider "
              "than the interval. Overlapping intervals: no difference shown.",
              "", "## Per task", "", "Solved runs out of all runs. A task solved only sometimes "
              "says more about luck than about the model.", "",
              "| Task | " + " | ".join(results) + " |",
              "| --- |" + " :---: |" * len(results)]  # fmt: skip
    tasks = list(dict.fromkeys(r["task"] for runs in results.values() for r in runs))
    for task in tasks:
        cells = []
        for runs in results.values():
            mine = [r for r in runs if r["task"] == task and r["passed"] is not None]
            cells.append(f"{sum(r['passed'] for r in mine)}/{len(mine)}" if mine else "–")
        lines.append(f"| {task} | " + " | ".join(cells) + " |")
    every = [r for runs in results.values() for r in runs]
    return "\n".join(lines) + "\n" + selection_markdown(selection_from_runs(every))
