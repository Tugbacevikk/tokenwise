"""Asks the editor model for small edit blocks, turns them into file changes, applies and undoes."""

from __future__ import annotations

import difflib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from .budget import RequestBudgetExceeded
from .config import Settings
from .effect import doubts, new_names
from .focus import focused_view
from .guard import ABOUT_REMOVING
from .guard import problems as guard_problems
from .llm import LLM, ContextTooLongError, Reply
from .lookup import resolve_path
from .prompts import EDIT_REMINDER, EDITOR_SYSTEM, NEW_FILE_REMINDER
from .selector import is_safe_path, normalize_path
from .textio import NotTextError, Style, read_source, read_style, write_source

ATTEMPTS_PER_MODEL = 2
MAX_LISTED_FILES = 200
UNDO_FILE = "last_change.json"
COMMITTED_FILE = "last_change.committed"  # the undone-able change went into this commit

# Lenient on purpose: small local models write 4–9 marker characters, drop the space before
# SEARCH, or put the file name in bold, backticks or a heading.
_EDIT_BLOCK = re.compile(
    r"(?:^(?P<path>[^\n]*?)[ \t]*\n)?(?:[ \t]*```[^\n]*\n)?"
    r"^[ \t]*<{4,9}[ \t]*SEARCH[ \t]*\n(?P<search>.*?)^[ \t]*={4,9}[ \t]*\n"
    r"(?P<replace>.*?)^[ \t]*>{4,9}[ \t]*REPLACE[ \t]*$",
    re.S | re.M,
)
_PATH_PREFIX = re.compile(r"^(?:#+\s*|(?:file|path|filename)\s*:\s*)", re.I)
_NEED_FILES = re.compile(r"^NEED_FILES:\s*(.+)$", re.M)
# A whole file instead of edit blocks: a path line, then the file, fenced or not.
_WHOLE_FILE = re.compile(
    r"\A\s*(?P<path>[^\n]+)\n+(?:```[^\n]*\n(?P<fenced>.*?)\n```\s*\Z|(?P<bare>.+)\Z)", re.S
)
# "# ... rest unchanged": a shortened file, which must not replace the real one.
_ELIDED = re.compile(r"^\s*(?:#|//|/\*)?\s*(?:\.\.\.|…|⋯)", re.M)


UNNAMED = "?"  # an edit block that came without a path
NOTHING_CHANGED = "the edit changed nothing"


class CheckOutcome(Protocol):
    """What `propose(verify=...)` gets back: checker.CheckResult, or a test's stand-in."""

    passed: bool
    output: str


class EditError(Exception):
    pass


@dataclass
class Edit:
    path: str
    search: str
    replace: str
    whole: bool = False  # `replace` is the file's complete new content


@dataclass
class Change:
    path: str
    old: str | None  # None = new file
    new: str

    @property
    def diff(self) -> str:
        lines = difflib.unified_diff(
            (self.old or "").splitlines(keepends=True),
            self.new.splitlines(keepends=True),
            fromfile="/dev/null" if self.old is None else f"a/{self.path}",
            tofile=f"b/{self.path}",
        )
        return "".join(lines)

    @property
    def stats(self) -> tuple[int, int]:
        added = removed = 0
        for line in self.diff.splitlines():
            if line.startswith("+") and not line.startswith("+++"):
                added += 1
            elif line.startswith("-") and not line.startswith("---"):
                removed += 1
        return added, removed


@dataclass
class Proposal:
    changes: list[Change]
    replies: list[Reply] = field(default_factory=list)
    files_sent: list[str] = field(default_factory=list)
    model: str = ""
    error: str | None = None
    check_passed: bool | None = None  # None = no check configured
    check_output: str = ""


def clean_path(line: str | None) -> str | None:
    """The file path on the line before an edit block, or None if the line is not a path."""
    if not line:
        return None
    line = line.strip().strip("*_`").strip()
    line = _PATH_PREFIX.sub("", line).strip().strip("*_`").rstrip(":").strip()
    if not line or line.startswith(("```", "<", "=", ">")) or " " in line:
        return None
    if "." not in line and "/" not in line:
        return None
    return normalize_path(line)


_DIVIDER = re.compile(r"^[ \t]*={7}[ \t]*\n", re.M)


def _one_answer(search: str, replace: str) -> str:
    """Small models sometimes write the ======= line twice, with nothing or the same change
    again after it. The first non-empty part is the change; the line itself is never code,
    unless the original has such lines (a reStructuredText heading)."""
    if _DIVIDER.search(search):
        return replace
    parts = [p for p in _DIVIDER.split(replace) if p.strip()]
    return parts[0] if parts else ("" if _DIVIDER.search(replace) else replace)


_CLOSED_WITH_DIVIDER = re.compile(r"^[ \t]*={7}[ \t]*(?:\n|\Z)", re.M)


def _close_last_block(text: str) -> str:
    """Ends the last block properly when the model closed it with ======= instead of
    >>>>>>> REPLACE, or went on repeating itself after that line. Only when the block's own
    divider came before, so a reply that was cut off is still not taken for a complete one."""
    start = text.rfind("<<<<<<< SEARCH")
    if start < 0 or ">>>>>>> REPLACE" in text[start:]:
        return text
    own = _DIVIDER.search(text, start)
    if own is None:
        return text
    end = _CLOSED_WITH_DIVIDER.search(text, own.end())
    while end and not text[own.end() : end.start()].strip():  # the divider written twice
        end = _CLOSED_WITH_DIVIDER.search(text, end.end())
    return text[: end.start()] + ">>>>>>> REPLACE\n" if end else text


def parse_edits(text: str, default_path: str | None = None) -> list[Edit]:
    """Edit blocks in a reply. A block without a usable path line goes to the previous block's
    file, or to `default_path` when only one file was sent."""
    edits: list[Edit] = []
    for match in _EDIT_BLOCK.finditer(_close_last_block(text.replace("\r\n", "\n"))):
        path = clean_path(match.group("path"))
        if path is None:
            path = edits[-1].path if edits else default_path
        if path is None:
            continue
        replace = _one_answer(match.group("search"), match.group("replace"))
        edits.append(Edit(path, match.group("search"), replace))
    return edits


_OPEN_BLOCK = re.compile(
    r"\A\s*(?:```[^\n]*\n)?(?P<path>[^\n]+)\n(?:```[^\n]*\n)?<{4,9} SEARCH[ \t]*\n(?P<body>.+)\Z",
    re.S,
)
_MARKERS = re.compile(r"^(?:<{4,9} SEARCH|={4,9}|>{4,9} REPLACE|```.*)[ \t]*$", re.M)


def parse_open_block(text: str, sent: list[str], root: Path, all_files: list[str]) -> Edit | None:
    """The whole changed file written into a block that never gets its second half: small
    models start with SEARCH, copy the file, and change the lines on the way. Accepted under
    the same conditions as a whole file, and only when it differs from the original."""
    match = _OPEN_BLOCK.match(text.replace("\r\n", "\n"))
    if match is None or _EDIT_BLOCK.search(text.replace("\r\n", "\n")):
        return None
    body = _MARKERS.sub("", match.group("body")).strip("\n")
    whole = parse_whole_file(f"{match.group('path')}\n{body}\n", sent, root, all_files)
    if whole is None or not _keeps_most(whole.search, whole.replace):
        return None  # cut off half-way: the rest of the file would be lost
    return whole


def _keeps_most(old: str, new: str) -> bool:
    before = set(old.splitlines())
    return len(before & set(new.splitlines())) >= 0.8 * len(before)


def _whole_from_empty_search(edits: list[Edit], root: Path) -> None:
    """An empty SEARCH for a file that has content, followed by the complete file: the model
    means "replace it all". Same conditions as for a whole file."""
    for edit in edits:
        target = root / edit.path
        if edit.search.strip() or edit.whole or not target.is_file():
            continue
        old = read_source(target, strict=False)
        if old and _keeps_most(old, edit.replace) and not _ELIDED.search(edit.replace):
            edit.whole, edit.replace = True, edit.replace.strip("\n") + "\n"


def place_edits(edits: list[Edit], sent: list[str], root: Path, all_files: list[str]) -> list[Edit]:
    """Gives a block whose path does not exist to the one shown file its SEARCH lines are in.
    Small models invent paths or copy one from an example, while the edit itself is right. A
    block without a path and without SEARCH lines has nothing to go by and is dropped."""
    texts = {p: read_source(root / p, strict=False) for p in sent if (root / p).is_file()}
    placed = []
    for edit in edits:
        if edit.path in sent and edit.path not in texts:
            edit.search = ""  # a new file has no lines to find, whatever the model put there
            edit.replace = edit.replace.lstrip("\n")
        elif edit.path not in all_files and not edit.whole:
            if edit.search.strip():
                fits = [p for p, text in texts.items() if _found_once(text, edit)]
                edit.path = fits[0] if len(fits) == 1 else edit.path
            elif edit.path == UNNAMED:
                continue
        placed.append(edit)
    return placed


def _found_once(text: str, edit: Edit) -> bool:
    return (len(_line_matches(text, edit.search)) == 1
            or _replace_ignoring_indent(text, edit.search, edit.replace) is not None)  # fmt: skip


def parse_whole_file(text: str, sent: list[str], root: Path, all_files: list[str]) -> Edit | None:
    """A reply that is a whole file instead of edit blocks, which small local models often
    write despite the instructions. Accepted only for a file the model saw in full or a new
    file, and only when nothing looks cut out; the check still decides if it is right."""
    if "<<<<<<<" in text or "NEED_FILES:" in text:
        return None
    match = _WHOLE_FILE.match(text.replace("\r\n", "\n"))
    if match is None:
        return None
    path = clean_path(match.group("path"))
    if path is None:
        return None
    path = resolve_path(resolve_path(path, sent), all_files)
    content = match.group("fenced") if match.group("fenced") is not None else match.group("bare")
    content = content.rstrip("\n") + "\n"
    if "```" in content or _ELIDED.search(content):
        return None
    if path not in sent and path in all_files:
        return None  # not shown to it: it is guessing the file
    target = root / path
    old = read_source(target, strict=False) if path in sent and target.is_file() else ""
    if old and len(content.splitlines()) < len(old.splitlines()) // 2:
        return None  # most of the file is gone: likely a shortened copy
    return Edit(path, old, content, whole=True)


def parse_need_files(text: str) -> list[str]:
    match = _NEED_FILES.search(text)
    if not match or "<<<<<<< SEARCH" in text:
        return []
    return [normalize_path(p) for p in match.group(1).split(",") if p.strip()]


def resolve(root: Path, rel: str) -> Path:
    if not is_safe_path(rel):
        raise EditError(f"{rel}: path must stay inside the project")
    path = (root / rel).resolve()
    if not path.is_relative_to(root.resolve()):
        raise EditError(f"{rel}: path must stay inside the project")
    return path


def _strip_blank_edges(text: str) -> str:
    lines = text.splitlines(keepends=True)
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "".join(lines)


def _line_matches(text: str, search: str) -> list[int]:
    """Where SEARCH occurs starting at the beginning of a line (never in the middle of one)."""
    if not search:
        return []
    hits, start = [], 0
    while (at := text.find(search, start)) != -1:
        if at == 0 or text[at - 1] == "\n":
            hits.append(at)
        start = at + 1
    return hits


def _indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


def _replace_ignoring_indent(text: str, search: str, replace: str) -> str | None:
    """Matches SEARCH line by line ignoring leading/trailing whitespace. On exactly one match,
    shifts REPLACE by the indentation the model got wrong and returns the new text."""
    want = [line.strip() for line in search.splitlines()]
    while want and not want[0]:
        want.pop(0)
    while want and not want[-1]:
        want.pop()
    if not want:
        return None
    lines = text.splitlines(keepends=True)
    hits = [
        i
        for i in range(len(lines) - len(want) + 1)
        if [line.strip() for line in lines[i : i + len(want)]] == want
    ]
    if len(hits) != 1:
        return None
    start = hits[0]
    first_search = next(line for line in search.splitlines() if line.strip())
    have, had = _indent(lines[start]), _indent(first_search)

    shifted = []
    for line in replace.splitlines():
        if not line.strip():
            shifted.append("")
        elif len(have) >= len(had):
            shifted.append(
                have[len(had) :] + line if line.startswith(had) else have + line.lstrip()
            )
        else:
            cut = len(had) - len(have)
            shifted.append(line[cut:] if line[:cut].strip() == "" else line.lstrip())
    while shifted and not shifted[0]:
        shifted.pop(0)
    while shifted and not shifted[-1]:
        shifted.pop()
    block = "".join(f"{line}\n" for line in shifted)
    end = start + len(want)
    if end == len(lines) and not lines[-1].endswith("\n"):
        block = block[:-1]
    return "".join(lines[:start]) + block + "".join(lines[end:])


def plan_changes(root: Path, edits: list[Edit]) -> list[Change]:
    """Applies edits in memory. Raises EditError if any SEARCH part does not match exactly once."""
    originals: dict[str, str | None] = {}
    working: dict[str, str] = {}
    for edit in edits:
        if edit.path not in working:
            path = resolve(root, edit.path)
            try:
                originals[edit.path] = read_source(path) if path.exists() else None
            except NotTextError as exc:
                raise EditError(str(exc)) from None
            working[edit.path] = originals[edit.path] or ""
        text = working[edit.path]

        if edit.whole:
            working[edit.path] = edit.replace
            continue
        if not edit.search.strip():
            if text.strip():
                raise EditError(f"{edit.path}: file is not empty, SEARCH must not be empty")
            working[edit.path] = edit.replace
            continue

        search, replace = edit.search, edit.replace
        hits = _line_matches(text, search)
        if not hits:
            search, replace = _strip_blank_edges(search), _strip_blank_edges(replace)
            hits = _line_matches(text, search)
        if not hits:
            loose = _replace_ignoring_indent(text, edit.search, edit.replace)
            if loose is None:
                raise EditError(f"{edit.path}: SEARCH text not found")
            working[edit.path] = loose
            continue
        if len(hits) > 1:
            raise EditError(f"{edit.path}: SEARCH text matches {len(hits)} places, make it unique")
        at = hits[0]
        working[edit.path] = text[:at] + replace + text[at + len(search) :]

    return [Change(p, originals[p], working[p]) for p in working if working[p] != originals[p]]


_DEFINES = re.compile(
    r"^[ \t]*(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:def|function|func|class)\s+(\w+)", re.M
)

_ABOUT_REPLACING = re.compile(r"(?i)replac|renam|instead|yerine|değiştir|adlandır")


def keep_replaced_code(edits: list[Edit], wanted: list[str]) -> bool:
    """A model asked to add a function sometimes writes it over the one next to it. Puts the
    old code back in front of the new, and says whether there was anything to put back.
    `wanted`: names the request introduces."""
    changed = False
    for edit in edits:
        before, after = (set(_DEFINES.findall(t)) for t in (edit.search, edit.replace))
        if edit.whole or not before or before & after or not after & set(wanted):
            continue
        edit.replace = edit.search.rstrip("\n") + "\n\n\n" + edit.replace.lstrip("\n")
        changed = True
    return changed


def build_prompt(
    request: str,
    paths: list[str],
    root: Path,
    all_files: list[str],
    feedback: str = "",
    focus: dict[str, list[str]] | None = None,
    focus_lines: int = 300,
) -> str:
    parts = [f"Request: {request}", "", "Files:"]
    for rel in paths:
        path = root / rel
        if not path.is_file():
            parts.append(f"{rel}\n(does not exist yet)")
            continue
        source = read_source(path, strict=False)
        view = None
        if focus and rel in focus and source.count("\n") + 1 > focus_lines:
            view = focused_view(rel, source, focus[rel])
        if view is None:
            parts.append(f"{rel}\n```\n{source}\n```")
        else:
            parts.append(f"{rel} (shown in part)\n```\n{view}\n```")
    others = [f for f in all_files if f not in paths][:MAX_LISTED_FILES]
    if others:
        parts += ["", "Other project files (ask with NEED_FILES if needed):", ", ".join(others)]
    if feedback:
        parts += ["", feedback]
    reminder = EDIT_REMINDER if (root / paths[0]).is_file() else NEW_FILE_REMINDER
    parts += ["", reminder.format(path=paths[0])]
    return "\n".join(parts)


def _still_missing(new: list[str], text: str) -> str:
    """The names the request introduces that the model has not written anywhere."""
    names = [f"`{n}`" for n in new if not re.search(rf"\b{re.escape(n)}\b", text)]
    return f" The request needs {', '.join(names)}, which you have not written." if names else ""


def propose(
    request: str,
    paths: list[str],
    settings: Settings,
    llm: LLM,
    all_files: list[str],
    models: list[str] | None = None,
    verify: Callable[[list[Change]], CheckOutcome] | None = None,
    focus: dict[str, list[str]] | None = None,
) -> Proposal:
    """Asks each model in `models` (cheapest first) for edits, climbing to the next on failure.

    Each model gets ATTEMPTS_PER_MODEL tries with feedback. A NEED_FILES reply adds the file
    and does not count as a failure. With `verify` (returns an object with .passed and
    .output), a change that fails it counts as a failed attempt and its output is fed back.
    """
    models = models or list(settings.models)
    paths = list(dict.fromkeys(paths))
    focus = dict(focus or {})
    replies: list[Reply] = []
    feedback = ""
    last_problem = ""
    last: Proposal | None = None
    doubtful: Proposal | None = None  # applies, but seems to miss the request
    before_growth: tuple[list[str], dict[str, list[str]]] | None = None
    too_large: set[str] = set()  # asked for, but do not fit the model's context
    new = new_names(request, settings.root, all_files)
    for model in models:
        attempts = 0
        while attempts < ATTEMPTS_PER_MODEL:
            prompt = build_prompt(
                request, paths, settings.root, all_files, feedback, focus, settings.focus_lines
            )
            try:
                reply = llm.complete(
                    model=model,
                    system=EDITOR_SYSTEM,
                    prompt=prompt,
                    max_tokens=settings.max_output_tokens,
                )
            except RequestBudgetExceeded as exc:  # the ceiling ends escalation here
                return _out_of_budget(last or doubtful, replies, paths, str(exc))
            except ContextTooLongError:
                if before_growth is None:
                    raise
                too_large |= (set(paths) - set(before_growth[0])) | (
                    set(before_growth[1]) - set(focus)
                )
                paths, focus = before_growth  # take back the files it asked for
                before_growth = None
                attempts += 1
                feedback = ("The file you asked for is too large to show in full. Make the change"
                            " with what is shown above.")  # fmt: skip
                continue
            reply.role = "editor"
            replies.append(reply)

            asked = [resolve_path(p, all_files) for p in parse_need_files(reply.text)]
            asked = [p for p in asked if p not in too_large]
            needed = [p for p in asked if p in all_files and p not in paths]
            unfocus = [p for p in asked if p in focus]
            if needed or unfocus:
                before_growth = list(paths), dict(focus)
                paths = paths + needed
                for p in unfocus:
                    del focus[p]  # it wants the whole file
                feedback = ""
                continue
            attempts += 1
            edits = parse_edits(reply.text, paths[0] if len(paths) == 1 else UNNAMED)
            for edit in edits:  # e.g. "path/to/predict.py" copied from the instructions
                if edit.path not in all_files:
                    edit.path = resolve_path(resolve_path(edit.path, paths), all_files)
            edits = place_edits(edits, paths, settings.root, all_files)
            _whole_from_empty_search(
                [e for e in edits if e.path in paths and e.path not in focus], settings.root
            )
            if not edits:
                whole = parse_whole_file(reply.text, [p for p in paths if p not in focus],
                                         settings.root, all_files)  # fmt: skip
                whole = whole or parse_open_block(
                    reply.text, [p for p in paths if p not in focus], settings.root, all_files
                )
                edits = [whole] if whole else []
            if not edits:
                last_problem = "the reply had no edit blocks"
                feedback = _no_edits_feedback(asked, paths, all_files)
                continue
            if new and not (ABOUT_REMOVING.search(request) or _ABOUT_REPLACING.search(request)):
                keep_replaced_code(edits, new)
            try:
                changes = plan_changes(settings.root, edits)
            except EditError as exc:
                last_problem = str(exc)
                feedback = (
                    f"Your previous edit could not be applied: {exc}. "
                    "Copy the SEARCH lines exactly from the files above."
                ) + _still_missing(new, reply.text)
                continue
            found = guard_problems(settings.root, changes, all_files, request)
            if found:
                last_problem = "; ".join(found)
                feedback = (
                    "Your previous change applied, but it breaks the code:\n- "
                    + "\n- ".join(found)
                    + "\nWrite a corrected change. "
                    "SEARCH must still match the ORIGINAL files above."
                )
                continue
            if not changes:
                last_problem = NOTHING_CHANGED
                feedback = ("Your edit left the file as it was: the part after ======= must differ"
                            " from the SEARCH part. Write the changed lines there."
                            + _still_missing(new, reply.text))  # fmt: skip
                continue
            proposal = Proposal(changes, replies, paths, model=model)
            unsure = doubts(request, settings.root, changes, all_files)
            if unsure and verify is None:
                doubtful = proposal
                feedback = ("Your previous change applied, but it seems to miss the request: "
                            + "; ".join(unsure) + ". Write a change that does what the request"
                            " asks. SEARCH must still match the ORIGINAL files above.")  # fmt: skip
                continue
            if verify is None:
                return proposal
            check = verify(changes)
            if getattr(check, "skipped", False):  # could not run here: offer it unverified
                proposal.check_output = check.output
                return proposal
            proposal.check_passed, proposal.check_output = check.passed, check.output
            if check.passed:
                return proposal
            last = proposal
            feedback = (
                "Your previous change applied cleanly but the project's check failed:\n"
                f"```\n{check.output}\n```\n"
                "Write a corrected change. SEARCH must still match the ORIGINAL files above."
            )
    tried = " → ".join(dict.fromkeys(models))
    if last is not None:
        last.replies = replies
        last.error = f"the check still fails after trying {tried}"
        return last
    if doubtful is not None:  # nobody did better: let the user judge it
        doubtful.replies = replies
        return doubtful
    if last_problem == NOTHING_CHANGED:
        return Proposal([], replies, paths, error=NOTHING_CHANGED)
    detail = f"; last problem: {last_problem}" if last_problem else ""
    return Proposal([], replies, paths, error=f"no applicable edit from {tried}{detail}")


def _no_edits_feedback(asked: list[str], paths: list[str], all_files: list[str]) -> str:
    """What to tell a model whose reply had nothing to apply. A NEED_FILES that adds nothing
    gets a specific answer, or the model would ask for the same file again."""
    missing = [p for p in asked if p not in all_files]
    shown = [p for p in asked if p in paths]
    parts = []
    if missing:
        parts.append(f"{', '.join(missing)} does not exist yet. To create it, write an edit "
                     "block with that path and an empty SEARCH part.")  # fmt: skip
    if shown:
        parts.append(f"{', '.join(shown)} is already shown above in full.")
    parts.append("Reply only with edit blocks.")
    if not asked:
        parts.insert(0, "Your reply had no valid edit blocks.")
    return " ".join(parts)


def _out_of_budget(last: Proposal | None, replies: list[Reply], paths: list[str],
                   why: str) -> Proposal:  # fmt: skip
    """The best proposal so far (one whose check failed), or none, with the reason."""
    if last is not None:
        last.replies, last.error = replies, f"{why}; the check still fails"
        return last
    return Proposal([], replies, paths, error=why)


def apply_changes(settings: Settings, changes: list[Change]) -> None:
    """Writes the changes, keeping each file's line endings and BOM; remembers how to undo."""
    paths = {c.path: resolve(settings.root, c.path) for c in changes}
    styles = {c.path: read_style(paths[c.path]) for c in changes if c.old is not None}
    # A new file follows the files changed with it (else LF), so a CRLF project stays CRLF.
    new_style = next(iter(styles.values()), Style())
    undo = {
        c.path: None if c.old is None else {"text": c.old, **styles[c.path].to_dict()}
        for c in changes
    }
    settings.state_dir.mkdir(exist_ok=True)
    (settings.state_dir / COMMITTED_FILE).unlink(missing_ok=True)
    (settings.state_dir / UNDO_FILE).write_text(json.dumps(undo, ensure_ascii=False), "utf-8")
    for change in changes:
        write_source(paths[change.path], change.new, styles.get(change.path, new_style))


def forget_undo(settings: Settings, paths: list[str], sha: str) -> None:
    """After a commit of the last change, undoing it would leave the commit in place and the
    files modified, so the undo record is dropped and the commit remembered instead."""
    undo_path = settings.state_dir / UNDO_FILE
    if not undo_path.exists() or not set(json.loads(undo_path.read_text("utf-8"))) <= set(paths):
        return
    undo_path.unlink()
    (settings.state_dir / COMMITTED_FILE).write_text(sha, "utf-8")


def committed_change(settings: Settings) -> str:
    """The commit the last change went into, if it was committed after being applied."""
    path = settings.state_dir / COMMITTED_FILE
    return path.read_text("utf-8").strip() if path.exists() else ""


def undo_last(settings: Settings) -> list[str]:
    undo_path = settings.state_dir / UNDO_FILE
    if not undo_path.exists():
        return []
    undo: dict[str, dict | str | None] = json.loads(undo_path.read_text("utf-8"))
    for rel, old in undo.items():
        path = resolve(settings.root, rel)
        if old is None:
            path.unlink(missing_ok=True)
        elif isinstance(old, str):  # written by tokenwise 1.0.0
            write_source(path, old, Style())
        else:
            style = Style(newline=old["newline"], bom=old["bom"])
            write_source(path, old["text"], style)
    undo_path.unlink()
    return list(undo)
