"""The same tasks with several models, several times: success, cost and time side by side.

A cheap model that fails first and is replaced by a stronger one can cost more than starting
with the stronger one. So besides each model on its own, the ladder (start cheap, escalate on
failure) runs on the same tasks, and the money spent on attempts that were thrown away is shown.
"""

from __future__ import annotations

import math
import statistics

from .benchmark import Outcome, selection_stats, to_json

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


def row(outcomes: list[Outcome]) -> dict:
    checked = [o for o in outcomes if o.passed is not None]
    passed = sum(bool(o.passed) for o in checked)
    low, high = wilson(passed, len(checked))
    cost = sum(o.result.cost for o in outcomes)
    by_task: dict[str, list[bool]] = {}
    for o in checked:
        by_task.setdefault(o.task.name, []).append(bool(o.passed))
    return {
        "passed": passed,
        "checked": len(checked),
        "low": low,
        "high": high,
        "always": sum(all(v) for v in by_task.values()),
        "sometimes": sum(any(v) and not all(v) for v in by_task.values()),
        "never": sum(not any(v) for v in by_task.values()),
        "regressions": sum(o.regression for o in outcomes),
        "cost": cost,
        "cost_per_solved": cost / passed if passed else None,
        "wasted": sum(o.cost_before_escalation for o in outcomes),
        "median_seconds": statistics.median(o.seconds for o in outcomes),
        "seconds_per_solved": sum(o.seconds for o in outcomes) / passed if passed else None,
        "escalated": sum(o.escalated for o in outcomes),
        "recall": selection_stats(outcomes)["recall_selected"],
    }


def matrix_json(results: dict[str, list[Outcome]]) -> dict:
    return {name: {"summary": row(found), **to_json(found)} for name, found in results.items()}


def matrix_markdown(results: dict[str, list[Outcome]], models: list[str]) -> str:
    rows = {name: row(found) for name, found in results.items()}

    def number(value: float | None, fmt: str) -> str:
        return "–" if value is None else format(value, fmt)

    lines = [
        "# Models side by side",
        "",
        "| | Solved | 95% interval | Regressions | Cost ($) | Cost per solved ($) | "
        "Spent on dropped attempts ($) | Median time (s) | Time per solved (s) | Escalations | "
        "File recall |",
        "| --- |" + " ---: |" * 10,
    ]
    for name, r in rows.items():
        lines.append(
            f"| {name} | {r['passed']}/{r['checked']} | {r['low']:.0%}–{r['high']:.0%} | "
            f"{r['regressions']} | {r['cost']:.4f} | {number(r['cost_per_solved'], '.4f')} | "
            f"{r['wasted']:.4f} | {r['median_seconds']:.1f} | "
            f"{number(r['seconds_per_solved'], '.1f')} | {r['escalated']} | "
            f"{number(r['recall'], '.0%')} |"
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
    tasks = list(dict.fromkeys(o.task.name for found in results.values() for o in found))
    for task in tasks:
        cells = []
        for found in results.values():
            mine = [o for o in found if o.task.name == task and o.passed is not None]
            cells.append(f"{sum(bool(o.passed) for o in mine)}/{len(mine)}" if mine else "–")
        lines.append(f"| {task} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"
