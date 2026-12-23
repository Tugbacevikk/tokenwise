"""Cheap checks on a proposed change, before anyone sees it.

Found in the first real runs with a small local model: an edit that leaves a Python file
unparsable, one that deletes a function the file still calls, and one that renames a setting
other modules import. None needs tests to notice, so every change goes through these checks and
a failure is sent back to the model like any other failed attempt.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from .textio import read_source

MAX_PROBLEMS = 5


def _top_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def _methods(tree: ast.Module) -> set[str]:
    """`Cart.total` for every method of a top-level class."""
    return {
        f"{node.name}.{item.name}"
        for node in tree.body
        if isinstance(node, ast.ClassDef)
        for item in node.body
        if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef)
    }


def _lost_methods(old: str, new: str) -> set[str]:
    """Methods the change removed, unless another class of the file still has that name."""
    try:
        before, after = _methods(ast.parse(old)), _methods(ast.parse(new))
    except SyntaxError:
        return set()
    kept = {name.split(".")[1] for name in after}
    return {name for name in before - after if name.split(".")[1] not in kept}


def _method_problems(root: Path, change, all_files: list[str], changes: list) -> list[str]:
    """A removed method that code still calls as `.name(`."""
    found = []
    texts = {c.path: c.new for c in changes}
    for full in sorted(_lost_methods(change.old or "", change.new)):
        name = full.split(".")[1]
        if name.startswith("__"):
            continue
        call = re.compile(rf"\.{re.escape(name)}\(")
        for path in [change.path, *(f for f in all_files if f != change.path)]:
            if not path.endswith(".py"):
                continue
            text = texts[path] if path in texts else read_source(root / path, strict=False)
            if call.search(text) and (path == change.path or full.split(".")[0] in text
                                      or full.split(".")[0].lower() in text):  # fmt: skip
                found.append(f"{change.path}: you removed `{full}`, but {path} still calls it")
                break
    return found


def _used_names(tree: ast.Module) -> set[str]:
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}


def _python_problems(path: str, old: str | None, new: str) -> tuple[list[str], set[str]]:
    """Problems inside the file, and top-level names the change removed."""
    old_tree = None
    if old is not None:
        try:
            old_tree = ast.parse(old)
            compile(old_tree, path, "exec", dont_inherit=True)
        except SyntaxError:
            return [], set()  # it was already broken; do not blame the change
    try:
        new_tree = ast.parse(new)
        # ast.parse accepts some invalid code ('return' outside a function, 'break' outside a
        # loop, 'await' outside async); only compiling finds those. Seen in a real run.
        compile(new_tree, path, "exec", dont_inherit=True)
    except SyntaxError as exc:
        line = (exc.text or "").strip()
        where = f"line {exc.lineno}" + (f" (`{line}`)" if line else "")
        return [f"{path}: your change makes the file invalid Python at {where}: {exc.msg}"], set()
    if old_tree is None:
        return [], set()
    removed = _top_names(old_tree) - _top_names(new_tree)
    still_used = sorted(removed & _used_names(new_tree))
    problems = [f"{path}: you removed `{name}`, but the file still uses it" for name in still_used]
    return problems, removed - set(still_used)


_LEFT_OVER = re.compile(r"^(?:<{7} |={7}$|>{7} )", re.M)
_ABOUT_REMOVING = re.compile(
    r"(?i)remove|delete|drop|strip|clean|simplif|rewrite|split|move|extract|sil|kaldır|temizle|"
    r"sadeleş|baştan|böl|taşı|çıkar"
)
MANY_LINES = 30
MOST = 0.6


def _text_problems(change, request: str) -> list[str]:
    """Problems any language can have: marker lines in the code, or most of the file gone."""
    old, new = change.old or "", change.new
    if len(_LEFT_OVER.findall(new)) > len(_LEFT_OVER.findall(old)):
        return [f"{change.path}: a marker line (=======) ended up in the code"]
    before = [line for line in old.splitlines() if line.strip()]
    if len(before) >= MANY_LINES and not _ABOUT_REMOVING.search(request):
        kept = set(new.splitlines())
        lost = sum(line not in kept for line in before)
        if lost > MOST * len(before):
            return [f"{change.path}: your change removes {lost} of its {len(before)} lines, which "
                    "the request does not ask for"]  # fmt: skip
    return []


def _syntax_problems(change) -> list[str]:
    """A JavaScript, TypeScript, Go or Java file that parsed before and no longer does."""
    from . import syntax

    if syntax.language_for(change.path) is None:
        return []
    after = syntax.parse(change.path, change.new)
    if after is None or not after.root_node.has_error:
        return []
    if change.old is not None:
        before = syntax.parse(change.path, change.old)
        if before is None or before.root_node.has_error:
            return []  # the grammar did not understand it before either
    lines = change.new.splitlines()
    for node in syntax.walk(after.root_node):
        if node.type == "ERROR" or node.is_missing:
            number = node.start_point[0] + 1
            text = lines[number - 1].strip() if number <= len(lines) else ""
            return [f"{change.path}: your change makes the file invalid at line {number}"
                    f" (`{text}`)"]  # fmt: skip
    return [f"{change.path}: your change makes the file invalid"]


def _unknown_attributes(change) -> list[str]:
    """`self.discount` read in a class that never sets it. Only for classes without a base,
    where nothing else could provide it, and only for names the change brings in."""
    try:
        tree = ast.parse(change.new)
        old_names = {n.attr for n in ast.walk(ast.parse(change.old or ""))
                     if isinstance(n, ast.Attribute)}  # fmt: skip
    except SyntaxError:
        return []
    found = []
    for node in tree.body:
        if not isinstance(node, ast.ClassDef) or node.name.endswith("Mixin"):
            continue
        if node.bases or node.keywords or node.decorator_list:
            continue
        defined = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
        known = {n.name for n in ast.walk(node) if isinstance(n, defined)}
        if known & {"__getattr__", "__getattribute__"} or "setattr" in _used_names(tree):
            continue
        known |= {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
        own = [n for n in ast.walk(node) if isinstance(n, ast.Attribute)
               and isinstance(n.value, ast.Name) and n.value.id == "self"]  # fmt: skip
        known |= {n.attr for n in own if isinstance(n.ctx, ast.Store)}
        for name in dict.fromkeys(n.attr for n in own if isinstance(n.ctx, ast.Load)):
            if name not in known and name not in old_names and not name.startswith("__"):
                found.append(f"{change.path}: `self.{name}` is used, but {node.name} never sets it")
    return found


def problems(root: Path, changes: list, all_files: list[str], request: str = "") -> list[str]:
    """Human-readable problems with `changes` (objects with path, old, new); [] if none."""
    found: list[str] = []
    for change in changes:
        found += _text_problems(change, request) or _syntax_problems(change)
    removed_by_file: dict[str, set[str]] = {}
    changed = {c.path for c in changes}
    for change in changes:
        if not change.path.endswith(".py"):
            continue
        own, removed = _python_problems(change.path, change.old, change.new)
        found += own or _unknown_attributes(change)
        if change.old is not None:
            found += _method_problems(root, change, all_files, changes)
        if removed:
            removed_by_file[change.path] = removed

    if removed_by_file:
        others = [f for f in all_files if f not in changed and f.endswith(".py")]
        new_text = {c.path: c.new for c in changes}
        for path, names in removed_by_file.items():
            module = Path(path).stem
            for name in sorted(names):
                pattern = re.compile(rf"\b{re.escape(name)}\b")
                for other in others:
                    text = read_source(root / other, strict=False)
                    if module in text and pattern.search(text):
                        found.append(f"{path}: you removed `{name}`, but {other} still uses it")
                        break
                else:
                    for other_changed, text in new_text.items():
                        if other_changed != path and pattern.search(text):
                            found.append(
                                f"{path}: you removed `{name}`, but {other_changed} still uses it"
                            )
                            break
    return found[:MAX_PROBLEMS]
