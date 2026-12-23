"""Project map: file paths plus function and class signatures, without their bodies."""

from __future__ import annotations

import ast
import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path

from .config import Settings


def list_source_files(settings: Settings) -> list[str]:
    """Source files as root-relative POSIX paths. Respects .gitignore inside a git repo."""
    candidates = _git_files(settings.root)
    if candidates is None:
        candidates = _walk_files(settings.root, settings.ignore_dirs)

    result = []
    for rel in candidates:
        parts = rel.split("/")
        if any(part in settings.ignore_dirs for part in parts[:-1]):
            continue
        if not rel.endswith(settings.extensions):
            continue
        path = settings.root / rel
        if path.is_file() and path.stat().st_size <= settings.max_file_bytes:
            result.append(rel)
    return sorted(result)


def _git_files(root: Path) -> list[str] | None:
    try:
        out = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    return [line for line in out.splitlines() if line]


def _walk_files(root: Path, ignore_dirs: tuple[str, ...]) -> list[str]:
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in ignore_dirs]
        for name in filenames:
            files.append(Path(dirpath, name).relative_to(root).as_posix())
    return files


def outline_python(source: str) -> list[str]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return ["(could not parse)"]

    lines: list[str] = []

    def visit(nodes: list[ast.stmt], depth: int) -> None:
        pad = "  " * depth
        for node in nodes:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                kind = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
                returns = f" -> {ast.unparse(node.returns)}" if node.returns else ""
                lines.append(f"{pad}{kind} {node.name}({ast.unparse(node.args)}){returns}")
            elif isinstance(node, ast.ClassDef):
                bases = ", ".join(ast.unparse(b) for b in node.bases)
                lines.append(f"{pad}class {node.name}" + (f"({bases})" if bases else ""))
                visit(node.body, depth + 1)

    visit(tree.body, 0)
    return lines


_PREFIX = r"^[ \t]*(?:export[ \t]+)?(?:default[ \t]+)?"
_JS_PATTERNS = [
    (
        re.compile(_PREFIX + r"(?:async[ \t]+)?function\s*\*?\s*(\w+)\s*\(([^)]*)\)", re.M),
        "function {0}({1})",
    ),
    (re.compile(_PREFIX + r"(?:abstract[ \t]+)?class[ \t]+(\w+)", re.M), "class {0}"),
    (
        re.compile(
            _PREFIX
            + r"(?:const|let|var)[ \t]+(\w+)[^=\n]*=[ \t]*(?:async[ \t]*)?\(([^)]*)\)[^=\n]*=>",
            re.M,
        ),
        "const {0} = ({1}) =>",
    ),
    (re.compile(_PREFIX + r"(interface|type)[ \t]+(\w+)", re.M), "{0} {1}"),
    # class methods: indented `name(args) {` with optional modifiers and return type
    (
        re.compile(
            r"^[ \t]+(?:(?:public|private|protected|static|async|readonly|override|get|set)[ \t]+)*"
            r"(?!(?:if|for|while|switch|catch|return|function|constructor)\b)(\w+)[ \t]*"
            r"\(([^)]*)\)(?:[ \t]*:[^{;=\n]+)?[ \t]*\{",
            re.M,
        ),
        "  {0}({1})",
    ),
]

_MOD = (
    r"(?:(?:public|private|protected|internal|static|final|abstract|sealed|partial|open|data"
    r"|override|virtual|async|synchronized|suspend|inline|readonly)[ \t]+)"
)
_TYPE_DECL = (
    re.compile(rf"^[ \t]*{_MOD}*(class|interface|enum|record|struct|object)[ \t]+(\w+)", re.M),
    "{0} {1}",
)
_LANG_PATTERNS = {
    # Java and C#: a method needs at least one modifier, which keeps out calls and statements
    (".java", ".cs"): [
        _TYPE_DECL,
        (
            re.compile(rf"^[ \t]+{_MOD}+[\w<>\[\],.? ]+?[ \t]+(\w+)[ \t]*\(([^)]*)\)", re.M),
            "  {0}({1})",
        ),
    ],
    (".kt", ".kts"): [
        _TYPE_DECL,
        (
            re.compile(
                rf"^[ \t]*{_MOD}*fun[ \t]+(?:<[^>]*>[ \t]*)?(?:[\w.<>?, ]+\.)?"
                r"(\w+)[ \t]*\(([^)]*)\)",
                re.M,
            ),
            "fun {0}({1})",
        ),
    ],
    (".go",): [
        (
            re.compile(r"^func[ \t]+(?:\(([^)]*)\)[ \t]*)?(\w+)[ \t]*\(([^)]*)\)", re.M),
            "func ({0}) {1}({2})",
        ),
        (re.compile(r"^type[ \t]+(\w+)[ \t]+(struct|interface)", re.M), "type {0} {1}"),
    ],
    (".rs",): [
        (
            re.compile(
                r"^[ \t]*(?:pub(?:\([^)]*\))?[ \t]+)?(?:async[ \t]+)?(?:unsafe[ \t]+)?"
                r"fn[ \t]+(\w+)[ \t]*(?:<[^>]*>)?\(([^)]*)\)",
                re.M,
            ),
            "fn {0}({1})",
        ),
        (
            re.compile(r"^[ \t]*(?:pub(?:\([^)]*\))?[ \t]+)?(struct|enum|trait)[ \t]+(\w+)", re.M),
            "{0} {1}",
        ),
        (re.compile(r"^[ \t]*impl(?:<[^>]*>)?[ \t]+([^{\n]+?)[ \t]*\{", re.M), "impl {0}"),
    ],
    (".php",): [
        _TYPE_DECL,
        (
            re.compile(
                r"^[ \t]*(?:(?:public|private|protected|static|abstract|final)[ \t]+)*"
                r"function[ \t]+(\w+)[ \t]*\(([^)]*)\)",
                re.M,
            ),
            "function {0}({1})",
        ),
    ],
}


def _outline_with(patterns: list, source: str) -> list[str]:
    found: dict[int, str] = {}
    for pattern, template in patterns:
        for match in pattern.finditer(source):
            groups = [" ".join((g or "").split()) for g in match.groups()]
            text = template.format(*groups).replace("func () ", "func ")
            found.setdefault(match.start(), text)
    return [text for _, text in sorted(found.items())]


def outline_js(source: str) -> list[str]:
    return _outline_with(_JS_PATTERNS, source)


def outline(path: str, source: str) -> list[str]:
    if path.endswith(".py"):
        return outline_python(source)
    for extensions, patterns in _LANG_PATTERNS.items():
        if path.endswith(extensions):
            return _outline_with(patterns, source)
    return outline_js(source)


_TEST_DIRS = {
    "test", "tests", "__tests__", "spec", "specs", "testing", "typing_tests", "fixtures",
    "__fixtures__", "__mocks__",
}  # fmt: skip
_TEST_FILE = re.compile(r"(^test[_-].*|.*_test\.\w+|.*\.(test|spec)\.\w+|.*Tests?\.\w+)$")
_NAME_ONLY = re.compile(r"\(.*$")

# Map detail levels, most detailed first. A large repository gets the first one that fits
# `map_max_tokens`, so its map still fits a small local model's context window.
PATHS_ONLY = "paths only"
LEVELS = (
    "full",  # every file with signatures
    "tests as paths",  # test files listed without their symbols
    "names only",  # signatures shortened to names; tests as paths
    "top-level names",  # no methods; tests left out
    PATHS_ONLY,  # just the file list, tests left out
)


# Code that ships with a project but is not the product: documentation snippets, examples,
# maintenance scripts, benchmarks and tool configuration. It needs no tests of its own.
_SUPPORT_DIRS = {
    "docs", "doc", "docs_src", "documentation", "examples", "example", "samples", "sample",
    "demo", "demos", "scripts", "script", "tools", "benchmarks", "benchmark", "bench",
    ".vitepress", ".storybook", ".github", "sandbox", "playground",
}  # fmt: skip
_SUPPORT_FILE = re.compile(
    r"^(setup\.py|conftest\.py|conf\.py|noxfile\.py|manage\.py|"
    r".*\.config\.(js|cjs|mjs|ts)|\..*rc\.(js|cjs)|[gG]ulpfile\.\w+|Gruntfile\.\w+|.*\.d\.ts)$"
)


def is_support_file(rel: str) -> bool:
    parts = rel.split("/")
    return any(p in _SUPPORT_DIRS for p in parts[:-1]) or bool(_SUPPORT_FILE.match(parts[-1]))


def is_test_file(rel: str) -> bool:
    parts = rel.split("/")
    return any(p in _TEST_DIRS for p in parts[:-1]) or bool(_TEST_FILE.match(parts[-1]))


def _render(entries: list[tuple[str, str, list[str], bool]], level: int) -> str:
    blocks, skipped = [], 0
    for _rel, title, symbols, test in entries:
        if test and level >= 3:
            skipped += 1
            continue
        if level >= 4 or (test and level >= 1):
            blocks.append(title)
            continue
        shown = symbols
        if level >= 2:
            shown = [_NAME_ONLY.sub("", s).replace(" =", "").rstrip() for s in shown]
        if level >= 3:
            shown = [s for s in shown if not s.startswith(" ")]
        blocks.append("\n".join([title, *("  " + s for s in shown)]))
    if skipped:
        blocks.append(f"({skipped} test files not listed)")
    return "\n".join(blocks)


@lru_cache(maxsize=20_000)
def _read_outline(path: Path, rel: str, mtime_ns: int, size: int) -> tuple[int, tuple[str, ...]]:
    source = path.read_text("utf-8", errors="replace")
    return source.count("\n") + 1, tuple(outline(rel, source))


def file_outline(root: Path, rel: str) -> tuple[int, tuple[str, ...]]:
    """A file's line count and outline, read again only when the file has changed. The map is
    built for every request, and on a project of thousands of files that took seconds."""
    path = root / rel
    stat = path.stat()
    return _read_outline(path, rel, stat.st_mtime_ns, stat.st_size)


LIKELY_FILES = 40  # that many files keep their names in a map of paths
LIKELY_SHARE = 0.5  # ...within this share of the map's budget


def _likely_map(settings: Settings, entries: list[tuple[str, str, list[str], bool]],
                request: str) -> str:  # fmt: skip
    """For a project too large for more than paths: the files that match the request with
    their functions and classes, then the paths of the others, then folders with a count
    when even the paths do not fit."""
    from .relevance import ranked_files

    code = [e for e in entries if not e[3]]
    by_path = {e[0]: e for e in code}
    budget = settings.map_max_tokens * 4  # characters
    top, used = [], 0
    for rel in ranked_files(request, [(e[0], tuple(e[2])) for e in code])[:LIKELY_FILES]:
        block = _render([by_path[rel]], 2)
        if used + len(block) > budget * LIKELY_SHARE:
            continue
        top.append(block)
        used += len(block) + 1
    if not top:
        return ""
    shown = {block.split("\n")[0].split(" [")[0] for block in top}
    head = ["Files that match the request best, with what they define:", *top, "", "Other files:"]
    rest = [e[1] for e in code if e[0] not in shown]
    room = budget - used - 200
    if sum(len(r) + 1 for r in rest) > room:
        rest = _folders([e[0] for e in code if e[0] not in shown], room)
    return "\n".join(head + rest)


def _folders(paths: list[str], room: int) -> list[str]:
    """`a/b/ (12 files)`, from the deepest folders that fit in `room` characters."""
    for depth in range(8, 0, -1):
        counts: dict[str, int] = {}
        for path in paths:
            folder = "/".join(path.split("/")[:-1][:depth])
            counts[folder] = counts.get(folder, 0) + 1
        lines = [f"{f}/ ({n} files)" if f else f"({n} files at the top)" for f, n in counts.items()]
        if sum(len(line) + 1 for line in lines) <= room:
            return lines
    return []


def fit_map(settings: Settings, files: list[str], request: str = "") -> tuple[str, str]:
    """The most detailed map within settings.map_max_tokens, and the name of its level. When
    only paths would fit, the files that match `request` keep their functions and classes."""
    entries = []
    for rel in files:
        lines, symbols = file_outline(settings.root, rel)
        title = f"{rel} [large: {lines} lines]" if lines > settings.focus_lines else rel
        entries.append((rel, title, list(symbols), is_test_file(rel)))
    text = ""
    for level, name in enumerate(LEVELS):
        if name == PATHS_ONLY and request and settings.map_max_tokens:
            likely = _likely_map(settings, entries, request)
            if likely:
                return likely, "paths, likely files in detail"
        text = _render(entries, level)
        if not settings.map_max_tokens or estimate_tokens(text) <= settings.map_max_tokens:
            return text, name
    return text, LEVELS[-1]


def build_map(settings: Settings, files: list[str], request: str = "") -> str:
    return fit_map(settings, files, request)[0]


def estimate_tokens(text: str) -> int:
    """Rough estimate (about 4 characters per token); good enough for comparisons."""
    return max(1, len(text) // 4) if text else 0


def source_tokens(settings: Settings, files: list[str]) -> int:
    total = sum((settings.root / rel).stat().st_size for rel in files)
    return total // 4
