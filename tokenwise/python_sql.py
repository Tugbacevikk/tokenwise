"""SQL put together from values in Python: f-strings, `+`, `%` and `.format()`.

The same idea as lang_security.py for the other languages. A value in a local variable is
followed inside its function, and a query handed to a function that runs it, in the same file
or in one it imports, is reported where it is built. Not reported: constants (names in
capitals), numbers made with int() or len(), names passed through something called
quote/escape/identifier, lists of placeholders (`", ".join("?" * n)`), which is how `IN (...)`
is written safely, and queries already marked as reviewed for ruff or bandit (`noqa: S608`,
`nosec`)."""

from __future__ import annotations

import ast
import re

_SQL_START = re.compile(r"^\W*(select|insert\s+into|update|delete\s+from|merge\s+into)\s", re.I)
_RUNS_SQL = {"execute", "executemany", "executescript", "raw", "read_sql", "read_sql_query",
             "exec_driver_sql", "text", "fetch", "fetchrow", "fetchval", "mogrify"}  # fmt: skip
_CONSTANT = re.compile(r"^_*[A-Z][A-Z0-9_]*$")
_QUOTES = re.compile(r"(?i)quot|escap|ident|placeholder|sanit")
_REVIEWED = re.compile(r"#\s*(noqa: ?.*\bS608\b|nosec\b)")  # someone looked at this query
_NUMBER = {"int", "float", "len", "round", "abs", "bool"}

Function = ast.FunctionDef | ast.AsyncFunctionDef


def _name(node: ast.expr) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


class _Scope:
    """One function (or the module's top level): its parameters and what its names were given."""

    def __init__(self, node: ast.AST) -> None:
        self.node = node
        self.nodes = list(_own_nodes(node))
        self.given: dict[str, list[tuple[int, ast.expr]]] = {}
        for item in self.nodes:
            if isinstance(item, ast.Assign) and len(item.targets) == 1:
                target, value = item.targets[0], item.value
            elif isinstance(item, ast.AnnAssign | ast.AugAssign) and item.value is not None:
                target, value = item.target, item.value
            else:
                continue
            if isinstance(target, ast.Name):
                self.given.setdefault(target.id, []).append((item.lineno, value))
        self.parameters: list[str] = []
        if isinstance(node, Function):
            a = node.args
            self.parameters = [p.arg for p in [*a.posonlyargs, *a.args]]

    def before(self, name: str, line: int) -> list[ast.expr]:
        return [value for at, value in self.given.get(name, []) if at <= line]


def _own_nodes(node: ast.AST):
    """Everything inside, without the bodies of functions defined in it, in source order."""
    for child in ast.iter_child_nodes(node):
        yield child
        if not isinstance(child, Function | ast.Lambda):
            yield from _own_nodes(child)


def _fixed(node: ast.expr, scope: _Scope, depth: int = 0) -> bool:
    """Cannot carry text from outside."""
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.Name | ast.Attribute):
        name = _name(node)
        if _CONSTANT.match(name):
            return True
        values = scope.before(name, node.lineno) if isinstance(node, ast.Name) else []
        return depth < 3 and bool(values) and all(_fixed(v, scope, depth + 1) for v in values)
    if isinstance(node, ast.JoinedStr):
        return all(_fixed(v.value, scope, depth) for v in node.values
                   if isinstance(v, ast.FormattedValue))  # fmt: skip
    if isinstance(node, ast.BinOp):
        if isinstance(node.op, ast.Mult):  # "?, " * n
            return _fixed(node.left, scope, depth) or _fixed(node.right, scope, depth)
        return _fixed(node.left, scope, depth) and _fixed(node.right, scope, depth)
    if isinstance(node, ast.IfExp):
        return _fixed(node.body, scope, depth) and _fixed(node.orelse, scope, depth)
    if isinstance(node, ast.List | ast.Tuple):
        return all(_fixed(e, scope, depth) for e in node.elts)
    if isinstance(node, ast.GeneratorExp | ast.ListComp):
        return _fixed(node.elt, scope, depth)
    if isinstance(node, ast.Call):
        name = _name(node.func)
        if name in _NUMBER or _QUOTES.search(name):
            return True
        if name == "join" and node.args:
            return _fixed(node.args[0], scope, depth)
    return False


def _start(node: ast.expr) -> str:
    """The fixed text an expression begins with."""
    if isinstance(node, ast.BinOp):
        return _start(node.left)
    if isinstance(node, ast.JoinedStr):
        return _start(node.values[0]) if node.values else ""
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def _pasted(node: ast.expr, scope: _Scope, depth: int = 0) -> bool:
    """SQL text with a value pasted into it."""
    if isinstance(node, ast.Name) and depth < 2:
        values = scope.before(node.id, node.lineno)
        if any(_pasted(v, scope, depth + 1) for v in values):
            return True
        # q = "SELECT ..."; q += " WHERE id = " + value
        return bool(values) and bool(_SQL_START.match(_start(values[0]))) and any(
            isinstance(v, ast.BinOp | ast.JoinedStr) and not _fixed(v, scope) for v in values[1:]
        )  # fmt: skip
    if isinstance(node, ast.JoinedStr):
        return bool(_SQL_START.match(_start(node))) and not _fixed(node, scope)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Mod):
        return bool(_SQL_START.match(_start(node))) and not _fixed(node, scope)
    if isinstance(node, ast.Call):
        if _name(node.func) == "text" and node.args:  # execute(text(f"..."))
            return False  # text() itself is reported
        if isinstance(node.func, ast.Attribute) and node.func.attr == "format":
            values = [*node.args, *(k.value for k in node.keywords)]
            return bool(_SQL_START.match(_start(node.func.value))) and not all(
                _fixed(v, scope) for v in values)  # fmt: skip
    return False


def _scopes(tree: ast.Module) -> list[_Scope]:
    return [_Scope(tree), *(_Scope(n) for n in ast.walk(tree) if isinstance(n, Function))]


def sql_runners(tree: ast.Module) -> dict[str, set[int]]:
    """Functions that hand one of their parameters to the database as SQL: name -> positions."""
    return _runners(_scopes(tree))


def _runners(scopes: list[_Scope]) -> dict[str, set[int]]:
    runners: dict[str, set[int]] = {}
    for scope in scopes:
        for node in scope.nodes:
            if isinstance(node, ast.Call) and _name(node.func) in _RUNS_SQL and node.args:
                query = node.args[0]
                if (isinstance(query, ast.Name) and query.id in scope.parameters
                        and not scope.before(query.id, node.lineno)):  # fmt: skip
                    position = scope.parameters.index(query.id)
                    position -= scope.parameters[0] in ("self", "cls")
                    runners.setdefault(getattr(scope.node, "name", ""), set()).add(position)
    return runners


def sql_hits(
    tree: ast.Module, lines: list[str], imported: dict[str, set[int]] | None = None
) -> list[tuple[int, str, bool]]:
    """(line, name of the called function, True when that function, of this file or in
    `imported` from another, runs the text it is given)."""
    scopes = _scopes(tree)
    runners = {**(imported or {}), **_runners(scopes)}
    found: dict[tuple[int, str], bool] = {}
    for scope in scopes:
        for node in scope.nodes:
            if not isinstance(node, ast.Call):
                continue
            if any(map(_REVIEWED.search, lines[node.lineno - 1 : node.end_lineno])):
                continue
            name = _name(node.func)
            if name in _RUNS_SQL and node.args and _pasted(node.args[0], scope):
                found[node.lineno, name] = False
            elif any(n < len(node.args) and _pasted(node.args[n], scope)
                     for n in runners.get(name, ())):  # fmt: skip
                found[node.lineno, name] = True
    return sorted((line, name, passed) for (line, name), passed in found.items())
