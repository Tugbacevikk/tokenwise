"""One request from start to finish: map → choose files → route → edit. No printing, no I/O
beyond reading the project, so the CLI, the JSON mode and the benchmark all share it."""

from __future__ import annotations

from dataclasses import dataclass, field

from .budget import BudgetedLLM, RequestBudgetExceeded
from .checker import make_verifier
from .config import Settings
from .editor import Change, propose
from .llm import LLM, Reply, Usage
from .lookup import mentioned_targets, merge_selection, named_files
from .pricing import reply_cost
from .repo_map import build_map, list_source_files
from .router import NAMES, ladder, route
from .selector import select_files


@dataclass
class Result:
    request: str
    files: list[str] = field(default_factory=list)  # sent to the editor in the end
    picked: list[str] = field(default_factory=list)  # the selector model's own answer
    selected: list[str] = field(default_factory=list)  # that plus files the request names
    level: str = ""
    route: list[dict] = field(default_factory=list)  # why the router started at `level`
    models: list[str] = field(default_factory=list)
    replies: list[Reply] = field(default_factory=list)
    changes: list[Change] = field(default_factory=list)
    model: str = ""
    error: str | None = None
    prices: dict = field(default_factory=dict)
    check: str = ""
    check_passed: bool | None = None
    check_output: str = ""
    left_out: list[str] = field(default_factory=list)  # see Proposal

    @property
    def ok(self) -> bool:
        return self.error is None and bool(self.changes)

    @property
    def usage(self) -> Usage:
        total = Usage()
        for reply in self.replies:
            total = total + reply.usage
        return total

    @property
    def cost(self) -> float:
        return sum(reply_cost(r, self.prices) for r in self.replies)

    @property
    def lines(self) -> tuple[int, int]:
        added = removed = 0
        for change in self.changes:
            a, r = change.stats
            added, removed = added + a, removed + r
        return added, removed

    def to_dict(self) -> dict:
        u = self.usage
        added, removed = self.lines
        return {
            "request": self.request,
            "ok": self.ok,
            "error": self.error,
            "files": self.files,
            "difficulty": self.level,
            "route": self.route,
            "models": self.models,
            "model": self.model,
            "changes": [
                {
                    "path": c.path,
                    "old": c.old,
                    "new": c.new,
                    "diff": c.diff,
                    "added": c.stats[0],
                    "removed": c.stats[1],
                }
                for c in self.changes
            ],
            "left_out": self.left_out,
            "lines": {"added": added, "removed": removed},
            "check": {
                "command": self.check,
                "passed": self.check_passed,
                "output": self.check_output,
            },
            "usage": {
                "input": u.input_tokens,
                "output": u.output_tokens,
                "cache_read": u.cache_read_tokens,
                "cache_write": u.cache_write_tokens,
            },
            "cost_usd": round(self.cost, 6),
            "calls": [
                {
                    "role": r.role,
                    "model": r.model,
                    "cached": r.cached,
                    "input": r.usage.input_tokens,
                    "output": r.usage.output_tokens,
                    "cost_usd": round(reply_cost(r, self.prices), 6),
                }
                for r in self.replies
            ],
        }


def run(
    request: str, settings: Settings, llm: LLM, model: str = "", files: list[str] | None = None
) -> Result:
    """`files`: the user picked the files, so the cheap selector is skipped entirely.
    With `max_usd_per_request` set, every model call of the request shares that ceiling."""
    if not settings.max_usd_per_request:
        return _run(request, settings, llm, model, files)
    budgeted = BudgetedLLM(llm, settings.max_usd_per_request, settings.prices)
    try:
        return _run(request, settings, budgeted, model, files)
    except RequestBudgetExceeded as exc:
        result = Result(request=request, prices=settings.prices, check=settings.check)
        result.replies = budgeted.replies  # what was spent before the ceiling stopped it
        result.model = exc.model
        result.error = str(exc)
        return result


GRAPH_FILE_LIMIT = 2000  # larger projects skip the import graph (it takes a few seconds)


def _graph(settings: Settings, files: list[str]):
    """The import graph for the router's reach signal; None when too big or unreadable."""
    if len(files) > GRAPH_FILE_LIMIT:
        return None
    from .graph import build_graph

    try:
        return build_graph(settings, files)
    except (OSError, ValueError):
        return None


def _run(request: str, settings: Settings, llm: LLM, model: str, files: list[str] | None) -> Result:
    result = Result(request=request, prices=settings.prices, check=settings.check)
    all_files = list_source_files(settings)
    if files:
        chosen = [f for f in dict.fromkeys(files) if f in all_files][: settings.max_files]
        focus: dict[str, list[str]] = {}
    else:
        repo_map = build_map(settings, all_files, request)
        chosen, selector_reply, focus = select_files(request, repo_map, settings, llm)
        result.replies.append(selector_reply)
        result.picked = list(chosen)
        mentioned = mentioned_targets(request, settings, all_files)
        chosen = named_files(request, all_files) + chosen
        chosen, focus = merge_selection(chosen, focus, mentioned, all_files, settings.max_files)
    result.files, result.selected = chosen, list(chosen)
    if not chosen:
        result.error = "the selector found no relevant files"
        return result

    if model:
        result.level, result.models = "forced", [model]
    else:
        graph = _graph(settings, all_files) if settings.router == "smart" else None
        decision = route(request, settings, chosen, focus, graph=graph)
        result.level, result.models = NAMES[decision.level], ladder(settings.models, decision.level)
        result.route = decision.to_dict()

    verify = make_verifier(settings, settings.check) if settings.check else None
    proposal = propose(request, chosen, settings, llm, all_files, result.models, verify, focus)
    result.replies += proposal.replies
    result.check_passed, result.check_output = proposal.check_passed, proposal.check_output
    result.files = proposal.files_sent
    result.changes = proposal.changes
    result.model = proposal.model
    result.left_out = proposal.left_out
    if proposal.error:
        result.error = proposal.error
    elif not proposal.changes:
        result.error = "the edit changed nothing"
    return result
