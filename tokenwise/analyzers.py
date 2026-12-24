"""Deterministic checks that turn source files into findings. Each finding has a fingerprint that
does not depend on line numbers, so the same problem keeps its identity while code moves around.
Models never decide what is a finding; they only explain or fix one later."""

from __future__ import annotations

import ast
import hashlib
import re
from dataclasses import dataclass, field

from .config import Settings
from .graph import Graph, is_entry
from .python_sql import sql_hits, sql_passes
from .repo_map import is_support_file, is_test_file
from .sql_flow import Pass, Runners, across_files
from .syntax import language_for
from .textio import read_source

SEVERITIES = ("high", "medium", "low")
CATEGORIES = ("quality", "testing", "security", "architecture", "maintainability")

COMPLEXITY_MEDIUM = 10
COMPLEXITY_HIGH = 20
LONG_FUNCTION = 80
LARGE_FILE = 600
TODO_MIN = 3

_TODO = re.compile(r"\b(TODO|FIXME|XXX|HACK)\b")
_SECRETS = (
    ("aws-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("anthropic-key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}\b")),
    # a password inside an address; the usual ones of a development machine are left alone
    (
        "url-password",
        re.compile(
            r"""\b[a-z][a-z0-9+.\-]*://[^\s:/@'"{}$]+:(?!(?:postgres|password|root|admin|guest|user"""
            r"""|test|sifre|parola|pass)@)[^\s@/'"{}$]{4,}@(?!localhost|127\.|\[::1\]|0\.0\.0\.0"""
            r"""|db[:/]|postgres[:/]|redis[:/]|mongo[:/])[\w.\-]+"""
        ),
    ),
    ("sudo-password", re.compile(r"""\becho\s+['"]?[^\s|'"{}$]+['"]?\s*\|\s*sudo\s+-S\b""")),
    (
        "hardcoded-secret",
        re.compile(
            r"""(?i)\b(api[_-]?key|secret|passw(?:or)?d|token)\b\s*[:=]\s*['"]([^'"\s]{12,})['"]"""
        ),
    ),
)
_PLACEHOLDER = re.compile(r"(?i)(example|changeme|dummy|placeholder|your[_-]|xxx|<|\*\*\*|\$\{)")


@dataclass
class Finding:
    rule: str
    category: str
    severity: str
    file: str
    title: str
    detail: str = ""
    line: int = 0
    key: str = ""  # what identifies this problem inside the file (a function name, a pattern)
    data: dict = field(default_factory=dict)

    @property
    def fingerprint(self) -> str:
        raw = f"{self.rule}|{self.file}|{self.key}"
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def complexity(node: ast.AST) -> int:
    """McCabe-style count: 1 + one per branch point inside the function (nested functions
    are counted on their own)."""
    count = 1
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(child, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.IfExp, ast.Assert)):
            count += 1
        elif isinstance(child, ast.ExceptHandler):
            count += 1
        elif isinstance(child, ast.BoolOp):
            count += len(child.values) - 1
        elif isinstance(child, ast.comprehension):
            count += 1 + len(child.ifs)
        elif isinstance(child, ast.match_case):
            count += 1
        stack.extend(ast.iter_child_nodes(child))
    return count


def _functions(tree: ast.AST):
    """(qualified name, node) for every function, methods as Class.method."""
    stack = [("", tree)]
    while stack:
        prefix, parent = stack.pop()
        for node in ast.iter_child_nodes(parent):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = f"{prefix}{node.name}"
                yield name, node
                stack.append((name + ".", node))
            elif isinstance(node, ast.ClassDef):
                stack.append((f"{prefix}{node.name}.", node))


def _call_name(node: ast.Call) -> str:
    func = node.func
    parts = []
    while isinstance(func, ast.Attribute):
        parts.append(func.attr)
        func = func.value
    # `load(x).eval()` is a method of whatever load gives (PyTorch), not the function eval
    parts.append(func.id if isinstance(func, ast.Name) else "?")
    return ".".join(reversed(parts))


def size_findings(path: str, name: str, score: int, length: int, line: int) -> list[Finding]:
    """Complexity and length findings for one function, in any language."""
    found = []
    if score > COMPLEXITY_MEDIUM:
        found.append(
            Finding(
                "high-complexity",
                "quality",
                "high" if score > COMPLEXITY_HIGH else "medium",
                path,
                f"{name} karmaşık (karmaşıklık {score})",
                f"Dallanma sayısı {score}; sınır {COMPLEXITY_MEDIUM}.",
                line,
                name,
                {"complexity": score, "function": name},
            )
        )
    if length > LONG_FUNCTION:
        found.append(
            Finding(
                "long-function",
                "quality",
                "medium" if length > 2 * LONG_FUNCTION else "low",
                path,
                f"{name} uzun ({length} satır)",
                f"Sınır {LONG_FUNCTION} satır.",
                line,
                name,
                {"lines": length, "function": name},
            )
        )
    return found


def tree_findings(path: str, source: str, runners: Runners | None = None) -> list[Finding]:
    """Function size and security, in a Tree-sitter language
    (JavaScript, TypeScript, Go, Java). Nothing when its grammar is not installed."""
    from .callgraph import definitions, enclosing, function_sizes
    from .js_security import security_hits
    from .lang_security import security_hits as shared_hits

    found = []
    for definition, score in function_sizes(path, source):
        length = definition.end - definition.start + 1
        found += size_findings(path, definition.name, score, length, definition.start)
    hits = sorted(
        security_hits(path, source) + shared_hits(path, source, runners), key=lambda h: h.line
    )
    defs = definitions(path, source) if hits else []
    found += [_hit_finding(path, hit, enclosing(defs, hit.line)) for hit in hits]
    return found


def _hit_finding(path: str, hit, function: str) -> Finding:
    return Finding(hit.rule, "security", "medium", path, hit.title, hit.detail, hit.line,
                   f"{hit.call}@{function}")  # fmt: skip


def php_findings(path: str, source: str) -> list[Finding]:
    """Security only. Nothing when tree-sitter-php is not installed."""
    from .php_security import security_hits

    return [_hit_finding(path, hit, function) for hit, function in security_hits(source)]


js_findings = tree_findings  # the name from when only JavaScript was parsed


def _sql_passes(path: str, source: str) -> list[Pass]:
    from . import lang_security

    if path.endswith(".py"):
        return sql_passes(ast.parse(source))
    if language_for(path) is not None and not is_minified(path, source):
        return lang_security.sql_passes(path, source)
    return []


def imported_runners(settings: Settings, graph: Graph) -> dict[str, Runners]:
    """For each file, the functions of the files it imports that run a text they are given as
    SQL. A package entry (`__init__.py`, `index.js`) passes on what it imports itself."""
    passes: dict[str, list[Pass]] = {}
    for path in graph.files:
        if is_test_file(path):
            continue
        try:
            passes[path] = _sql_passes(path, read_source(settings.root / path, strict=False))
        except (OSError, SyntaxError, ValueError):
            continue
    uses: dict[str, set[str]] = {}
    for path in passes:
        used = set(graph.deps.get(path, ()))
        used |= {d for entry in used if is_entry(entry) for d in graph.deps.get(entry, ())}
        uses[path] = used - {path}
    return across_files(passes, uses)


def code_findings(path: str, source: str, runners: Runners | None = None) -> list[Finding]:
    """Function-level findings for a source file in a language we can parse. `runners`: this
    file's part of `imported_runners`."""
    if path.endswith(".py"):
        found = python_findings(path, source, runners)
    elif path.endswith(".php"):
        found = php_findings(path, source)
    elif language_for(path) is not None:
        found = tree_findings(path, source, runners)
    else:
        return []
    if is_test_file(path):  # a test's own queries never see a user's text
        found = [f for f in found if f.rule != "sql-injection"]
    return found


def _is_text(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _risky_call(node: ast.Call) -> tuple[str, str]:
    """(rule, title), or two empty texts."""
    call = _call_name(node)
    if call in ("eval", "exec"):
        return "dynamic-code", f"{call}() çağrısı"
    if call in ("pickle.loads", "pickle.load", "marshal.loads"):
        return "unsafe-deserialize", f"{call}() güvenilmeyen veride tehlikeli"
    if call == "yaml.load" and not any(k.arg == "Loader" for k in node.keywords):
        return "unsafe-yaml", "yaml.load Loader olmadan çağrılıyor"
    if node.args and _is_text(node.args[0]):
        return "", ""  # always the same command: nothing from outside can get into it
    shell = (
        call in ("os.system", "os.popen")
        or call.startswith("subprocess.")
        and any(
            k.arg == "shell" and isinstance(k.value, ast.Constant) and k.value.value is True
            for k in node.keywords
        )
    )
    return ("shell-command", f"{call} kabukla komut çalıştırıyor") if shell else ("", "")


def python_findings(path: str, source: str, runners: Runners | None = None) -> list[Finding]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as exc:
        return [
            Finding(
                "syntax-error",
                "quality",
                "high",
                path,
                "Dosya ayrıştırılamıyor",
                str(exc),
                getattr(exc, "lineno", 0) or 0,
            )
        ]
    found = []
    for name, node in _functions(tree):
        length = (node.end_lineno or node.lineno) - node.lineno + 1
        found += size_findings(path, name, complexity(node), length, node.lineno)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        rule, title = _risky_call(node)
        if rule:
            place = f"{_call_name(node)}@{_enclosing(tree, node.lineno)}"
            detail = "Girdi kullanıcıdan geliyorsa komut ya da kod enjeksiyonuna açık."
            found.append(
                Finding(rule, "security", "medium", path, title, detail, node.lineno, place)
            )
    for line, call, passed_on in sql_hits(tree, source.splitlines(), runners):
        title = f"{call}() SQL'e değer yapıştırıyor"
        detail = "Değer kullanıcıdan geliyorsa SQL enjeksiyonuna açık; parametreli sorgu kullanın."
        if passed_on:
            title = f"{call}() SQL'e yapıştırılmış değerle çağrılıyor"
            detail = "Bu fonksiyon metni sorgu olarak çalıştırıyor. " + detail
        found.append(Finding("sql-injection", "security", "medium", path, title, detail, line,
                             f"{call}@{_enclosing(tree, line)}"))  # fmt: skip
    return found


def _enclosing(tree: ast.AST, line: int) -> str:
    best = "<module>"
    for name, node in _functions(tree):
        if node.lineno <= line <= (node.end_lineno or node.lineno):
            best = name
    return best


def text_findings(path: str, source: str) -> list[Finding]:
    found = []
    lines = source.splitlines()
    if len(lines) > LARGE_FILE and not is_test_file(path):
        found.append(
            Finding(
                "large-file",
                "quality",
                "medium" if len(lines) > 2 * LARGE_FILE else "low",
                path,
                f"Büyük dosya ({len(lines)} satır)",
                f"Sınır {LARGE_FILE} satır; birden fazla sorumluluk taşıyor olabilir.",
                1,
                data={"lines": len(lines)},
            )
        )
    todos = [i for i, line in enumerate(lines, 1) if _TODO.search(line)]
    if len(todos) >= TODO_MIN:
        found.append(
            Finding(
                "todo-density",
                "maintainability",
                "low",
                path,
                f"{len(todos)} TODO/FIXME notu",
                "Ertelenmiş işler birikiyor.",
                todos[0],
                data={"count": len(todos)},
            )
        )
    if not is_test_file(path):
        for i, line in enumerate(lines, 1):
            for rule, pattern in _SECRETS:
                match = pattern.search(line)
                if not match or _PLACEHOLDER.search(match.group(0)):
                    continue
                digest = hashlib.sha1(match.group(0).encode()).hexdigest()[:8]
                found.append(
                    Finding(
                        "secret",
                        "security",
                        "high",
                        path,
                        f"Kodda gizli anahtar olabilir ({rule})",
                        "Anahtarı koddan çıkarıp ortam değişkenine taşıyın ve iptal edin.",
                        i,
                        f"{rule}:{digest}",
                    )
                )
    return found


def graph_findings(
    graph: Graph, complex_files: set[str], behaviour: set[str] | None = None
) -> list[Finding]:
    """`behaviour`: files that define a function or class. A module of constants or generated
    tables has nothing to test, so only these can be "missing tests" (None = every file)."""
    found = []
    for group in graph.cycles():
        if all(is_support_file(f) for f in group):  # an example app's own cycle
            continue
        found.append(
            Finding(
                "import-cycle",
                "architecture",
                "medium",
                group[0],
                f"{len(group)} dosya birbirini içe aktarıyor",
                " → ".join(group),
                key="|".join(group),
                data={"files": group},
            )
        )
    for path in graph.files:
        if is_test_file(path) or graph.tested(path):
            continue
        if is_support_file(path) or (behaviour is not None and path not in behaviour):
            continue
        fan_in = graph.fan_in(path)
        risky = fan_in >= 3 or path in complex_files
        found.append(
            Finding(
                "missing-tests",
                "testing",
                "medium" if risky else "low",
                path,
                "Test yok" + (f" ({fan_in} dosya buna bağlı)" if fan_in else ""),
                "Hiçbir test dosyası bu dosyayı içe aktarmıyor ya da adını taşımıyor.",
                key="",
                data={"fan_in": fan_in},
            )
        )
    return found


def is_minified(path: str, source: str) -> bool:
    """A bundled or minified script: someone else's code in a form nobody edits."""
    if not path.endswith((".js", ".mjs", ".cjs")):
        return False
    return ".min." in path or len(source) > 5000 and len(source) / (source.count("\n") + 1) > 400


def analyze(settings: Settings, graph: Graph) -> list[Finding]:
    """Every finding in the project, in file order."""
    from .repo_map import outline

    found: list[Finding] = []
    behaviour: set[str] = set()
    runners = imported_runners(settings, graph)
    for path in graph.files:
        try:
            source = read_source(settings.root / path, strict=False)
        except OSError:
            continue
        if is_minified(path, source):
            continue
        if outline(path, source):
            behaviour.add(path)
        support = is_support_file(path)
        if not is_test_file(path):
            # documentation snippets and scripts: their security still matters, their style less
            found.extend(f for f in code_findings(path, source, runners.get(path))
                         if not support or f.category == "security")  # fmt: skip
        found.extend(
            f
            for f in text_findings(path, source)
            # a large module of data (generated tables) has no responsibilities to split
            if not (f.rule == "large-file" and (support or path not in behaviour))
        )
    complex_files = {f.file for f in found if f.rule == "high-complexity"}
    found.extend(graph_findings(graph, complex_files, behaviour))
    order = {s: i for i, s in enumerate(SEVERITIES)}
    return sorted(found, key=lambda f: (f.file, order[f.severity], f.line, f.rule))
