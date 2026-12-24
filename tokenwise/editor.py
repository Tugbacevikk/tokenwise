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
from .repo_map import is_test_file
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
    left_out: list[str] = field(default_factory=list)  # tests or documents whose edit did not fit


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


# files that go with a change but are not what was asked for
_SIDE_FILES = (".md", ".rst")
_ABOUT_SIDE_FILES = re.compile(r"(?i)test|\bdoc|readme|changelog|belge|döküman|doküman")


def plan_code_first(root: Path, edits: list[Edit], request: str) -> tuple[list[Change], list[str]]:
    """plan_changes, but an edit of a test or document that does not fit its file does not cost
    the change of the code: that file is left out and named in the second value. Not when the
    request is about tests or documents, and not when nothing else changes."""
    try:
        return plan_changes(root, edits), []
    except EditError:
        side = {e.path for e in edits if is_test_file(e.path) or e.path.endswith(_SIDE_FILES)}
        if not side or _ABOUT_SIDE_FILES.search(request):
            raise
        left_out = []
        for path in sorted(side):
            try:
                plan_changes(root, [e for e in edits if e.path == path])
            except EditError:
                left_out.append(path)
        changes = plan_changes(root, [e for e in edits if e.path not in left_out])
        if all(c.path in side for c in changes):
            raise
        return changes, left_out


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


_ORIGINAL = "SEARCH must still match the ORIGINAL files above."


class _TryAgain(Exception):
    """The attempt gave nothing to offer. The text is the feedback for the next one."""


class _Conversation:
    """What `propose` knows between two calls: the files the models see, what came back so far
    and what to tell the next attempt."""

    def __init__(self, request: str, paths: list[str], settings: Settings, llm: LLM,
                 all_files: list[str], verify, focus: dict[str, list[str]] | None):  # fmt: skip
        self.request, self.settings, self.llm = request, settings, llm
        self.all_files, self.verify = all_files, verify
        self.paths = list(dict.fromkeys(paths))
        self.focus = dict(focus or {})
        self.replies: list[Reply] = []
        self.feedback = ""
        self.last_problem = ""
        self.failed_check: Proposal | None = None
        self.doubtful: Proposal | None = None  # applies, but seems to miss the request
        self.before_growth: tuple[list[str], dict[str, list[str]]] | None = None
        self.too_large: set[str] = set()  # asked for, but do not fit the model's context
        self.new = new_names(request, settings.root, all_files)

    def ask(self, model: str) -> Reply | None:
        """One call; None when the files it had asked for turn out to be too large."""
        prompt = build_prompt(self.request, self.paths, self.settings.root, self.all_files,
                              self.feedback, self.focus, self.settings.focus_lines)  # fmt: skip
        try:
            reply = self.llm.complete(
                model=model,
                system=EDITOR_SYSTEM,
                prompt=prompt,
                max_tokens=self.settings.max_output_tokens,
            )
        except ContextTooLongError:
            if self.before_growth is None:
                raise
            paths, focus = self.before_growth  # take back the files it asked for
            self.too_large |= (set(self.paths) - set(paths)) | (set(focus) - set(self.focus))
            self.paths, self.focus, self.before_growth = paths, focus, None
            self.feedback = ("The file you asked for is too large to show in full. Make the change"
                             " with what is shown above.")  # fmt: skip
            return None
        reply.role = "editor"
        self.replies.append(reply)
        return reply

    def asked_files(self, reply: Reply) -> list[str]:
        asked = [resolve_path(p, self.all_files) for p in parse_need_files(reply.text)]
        return [p for p in asked if p not in self.too_large]

    def add_files(self, reply: Reply) -> bool:
        """Shows the files the model asked for from now on; False when there are none to add."""
        asked = self.asked_files(reply)
        needed = [p for p in asked if p in self.all_files and p not in self.paths]
        whole = [p for p in asked if p in self.focus]  # it wants all of a file shown in part
        if not needed and not whole:
            return False
        self.before_growth = list(self.paths), dict(self.focus)
        self.paths = self.paths + needed
        self.focus = {p: v for p, v in self.focus.items() if p not in whole}
        self.feedback = ""
        return True

    def read_edits(self, reply: Reply) -> list[Edit]:
        """The edits in a reply, also when it kept to the format only loosely."""
        root, all_files = self.settings.root, self.all_files
        shown_whole = [p for p in self.paths if p not in self.focus]
        edits = parse_edits(reply.text, self.paths[0] if len(self.paths) == 1 else UNNAMED)
        for edit in edits:  # e.g. "path/to/predict.py" copied from the instructions
            if edit.path not in all_files:
                edit.path = resolve_path(resolve_path(edit.path, self.paths), all_files)
        edits = place_edits(edits, self.paths, root, all_files)
        _whole_from_empty_search([e for e in edits if e.path in shown_whole], root)
        if not edits:
            whole = parse_whole_file(reply.text, shown_whole, root, all_files)
            whole = whole or parse_open_block(reply.text, shown_whole, root, all_files)
            edits = [whole] if whole else []
        if not edits:
            self.last_problem = "the reply had no edit blocks"
            raise _TryAgain(_no_edits_feedback(self.asked_files(reply), self.paths, all_files))
        if self.new and not (
            ABOUT_REMOVING.search(self.request) or _ABOUT_REPLACING.search(self.request)
        ):
            keep_replaced_code(edits, self.new)
        return edits

    def plan(self, edits: list[Edit], reply: Reply) -> tuple[list[Change], list[str]]:
        """The changes and the files left out of them. Raises _TryAgain when they do not
        apply, break the code or change nothing."""
        root = self.settings.root
        try:
            changes, left_out = plan_code_first(root, edits, self.request)
        except EditError as exc:
            self.last_problem = str(exc)
            raise _TryAgain(
                f"Your previous edit could not be applied: {exc}. "
                "Copy the SEARCH lines exactly from the files above."
                + _still_missing(self.new, reply.text)
            ) from None
        found = guard_problems(root, changes, self.all_files, self.request)
        if found:
            self.last_problem = "; ".join(found)
            raise _TryAgain("Your previous change applied, but it breaks the code:\n- "
                            + "\n- ".join(found)
                            + f"\nWrite a corrected change. {_ORIGINAL}")  # fmt: skip
        if not changes:
            self.last_problem = NOTHING_CHANGED
            raise _TryAgain("Your edit left the file as it was: the part after ======= must differ"
                            " from the SEARCH part. Write the changed lines there."
                            + _still_missing(self.new, reply.text))  # fmt: skip
        return changes, left_out

    def judge(self, proposal: Proposal) -> Proposal:
        """The proposal, if it can be offered. Raises _TryAgain when its check fails or, with no
        check to run, when it seems to miss the request."""
        changes = proposal.changes
        if self.verify is None:
            unsure = doubts(self.request, self.settings.root, changes, self.all_files)
            if not unsure:
                return proposal
            self.doubtful = proposal
            raise _TryAgain("Your previous change applied, but it seems to miss the request: "
                            + "; ".join(unsure) + ". Write a change that does what the request"
                            f" asks. {_ORIGINAL}")  # fmt: skip
        check = self.verify(changes)
        proposal.check_output = check.output
        if getattr(check, "skipped", False):  # could not run here: offer it unverified
            return proposal
        proposal.check_passed = check.passed
        if check.passed:
            return proposal
        self.failed_check = proposal
        raise _TryAgain("Your previous change applied cleanly but the project's check failed:\n"
                        f"```\n{check.output}\n```\n"
                        f"Write a corrected change. {_ORIGINAL}")  # fmt: skip

    def attempt(self, reply: Reply) -> Proposal:
        changes, left_out = self.plan(self.read_edits(reply), reply)
        return self.judge(
            Proposal(changes, self.replies, self.paths, model=reply.model, left_out=left_out)
        )

    def best_of_failures(self, models: list[str]) -> Proposal:
        tried = " → ".join(dict.fromkeys(models))
        if self.failed_check is not None:
            self.failed_check.error = f"the check still fails after trying {tried}"
            return self.failed_check
        if self.doubtful is not None:  # nobody did better: let the user judge it
            return self.doubtful
        error = self.last_problem
        if error != NOTHING_CHANGED:
            error = f"no applicable edit from {tried}" + (f"; last problem: {error}" * bool(error))
        return Proposal([], self.replies, self.paths, error=error)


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
    talk = _Conversation(request, paths, settings, llm, all_files, verify, focus)
    for model in models:
        attempts = 0
        while attempts < ATTEMPTS_PER_MODEL:
            try:
                reply = talk.ask(model)
            except RequestBudgetExceeded as exc:  # the ceiling ends escalation here
                best = talk.failed_check or talk.doubtful
                return _out_of_budget(best, talk.replies, talk.paths, str(exc))
            if reply is not None and talk.add_files(reply):
                continue
            attempts += 1
            if reply is None:
                continue
            try:
                proposal = talk.attempt(reply)
            except _TryAgain as again:
                talk.feedback = str(again)
                continue
            proposal.model = model
            return proposal
    return talk.best_of_failures(models)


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
