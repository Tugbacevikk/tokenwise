"""Does a change do anything the request asked for? Checked without a model.

Seen in real runs: a small model answers with an edit that applies cleanly and does nothing
(an import nobody uses, a new type hint, a reworded docstring), or leaves out the very name the
request gives (`seed`, `RAG_TOP_K`). Such an edit looks like success, so the stronger model was
never asked. These doubts are not proof: they cost another attempt, and when every model gives
the same answer it is shown after all."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from .textio import read_source

# a request about these is allowed to change nothing that runs
_ABOUT_TEXT = re.compile(
    r"(?i)comment|docstring|yorum|açıklama|document|belge|annotat|type hint|tip (?:not|ipuc)|"
    r"\bimport|format|whitespace|boşluk|girinti|indent|lint|style|stil|typo|yazım|spelling|"
    r"rename|adlandır|silin|kaldır|remove|delete|\bsil\b|unused|kullanılmayan"
)
# names only code has: snake_case, camelCase, CONSTANTS, Some.thing, call(), SomeError
_CODE_NAME = re.compile(
    r"(?<![\w/-])(?<!\W\.)(?<!^\.)(?:[A-Za-z]+_\w*[A-Za-z0-9]|[a-z]+[A-Z]\w*|[A-Z]\w+(?:Error|Exception)|"
    r"[A-Za-z_]\w*(?=\())(?![\w/]|\.\w)"
)
# "a seed parameter", "an oxford_comma option", "bir seed parametresi"
_PARAMETER = re.compile(
    r"(?<![\w./-])([a-z]\w{2,})(?: parameter| argument| option| flag|\s+parametre|\s+argüman|"
    r"\s+seçene[kğ])\w*"
)
_NOT_A_NAME = frozenset(
    "the this that an another one two new extra optional second third first last same each every "
    "any no keyword positional boolean bool string integer int number command line cli config "
    "query required default single additional missing with add bir iki yeni ek isteğe bağlı "
    "zorunlu ikinci üçüncü son ilk aynı her bu opsiyonel seçmeli".split()
)
_CODE_FILES = (".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".java", ".php")
_ABOUT_WORDING = re.compile(r"(?i)\btypo|spelling|misspel|yazım (?:hata|yanlış)")
_QUOTED = re.compile(r"\"[^\"\n]*\"|'[^'\n]*'|`[^`\n]*`|(?:#|//|/\*|<!--|^\s*\*).*$", re.M)


class _Strip(ast.NodeTransformer):
    """Removes what does not run: docstrings, annotations and imports."""

    def _body(self, node):
        self.generic_visit(node)
        body = node.body
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            if isinstance(body[0].value.value, str):
                node.body = body[1:]
        return node

    def visit_Module(self, node):
        return self._body(node)

    def visit_ClassDef(self, node):
        return self._body(node)

    def visit_FunctionDef(self, node):
        node.returns = None
        return self._body(node)

    def visit_AsyncFunctionDef(self, node):
        return self.visit_FunctionDef(node)

    def visit_arg(self, node):
        node.annotation = None
        return node

    def visit_Import(self, node):
        return None

    def visit_ImportFrom(self, node):
        return None


def _runs_the_same(old: str, new: str) -> bool:
    try:
        before, after = (ast.dump(_Strip().visit(ast.parse(text))) for text in (old, new))
    except (SyntaxError, ValueError):
        return False
    return before == after


def _added(old: str, new: str) -> str:
    known = set(old.splitlines())
    return "\n".join(line for line in new.splitlines() if line not in known)


def new_names(request: str, root: Path, all_files: list[str]) -> list[str]:
    """Code names in the request that occur nowhere in the project yet: the change has to
    introduce them."""
    named = [n for n in _PARAMETER.findall(request) if n not in _NOT_A_NAME]
    names = list(dict.fromkeys([*_CODE_NAME.findall(request), *named]))
    for path in all_files if names else ():
        text = read_source(root / path, strict=False)
        names = [n for n in names if not re.search(rf"\b{re.escape(n)}\b", text)]
        if not names:
            break
    return names


def _only_code_changed(changes: list) -> bool:
    """Every quoted text and comment of these code files is still what it was. A typo can also
    be in a name, so a name that appears or disappears counts as wording too."""
    for change in changes:
        if change.old is None or not change.path.endswith(_CODE_FILES):
            return False
        for part in (_QUOTED, re.compile(r"\w{3,}")):
            if set(part.findall(change.old)) != set(part.findall(change.new)):
                return False
    return True


def doubts(request: str, root: Path, changes: list, all_files: list[str]) -> list[str]:
    """Reasons to think the change misses the request; [] when there are none."""
    found = []
    python = [c for c in changes if c.path.endswith(".py") and c.old is not None]
    if len(python) == len(changes) and not _ABOUT_TEXT.search(request):
        if all(_runs_the_same(c.old, c.new) for c in python):
            found.append("it only touches comments, docstrings, imports or type hints, so the "
                         "program does exactly what it did before")  # fmt: skip
    added = "\n".join(_added(c.old or "", c.new) for c in changes)
    if _ABOUT_WORDING.search(request) and _only_code_changed(changes):
        found.append("the request is about a mistake in the wording, but no text in quotes and no"
                     " comment changed")  # fmt: skip
    missing = [n for n in new_names(request, root, all_files)
               if not re.search(rf"\b{re.escape(n)}\b", added)]  # fmt: skip
    if missing:
        names = ", ".join(f"`{n}`" for n in missing)
        found.append(f"the request names {names}, new to this project, but the change never writes"
                     " it")  # fmt: skip
    return found
