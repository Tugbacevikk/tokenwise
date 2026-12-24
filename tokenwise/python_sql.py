"""SQL put together from values in Python: f-strings, `+`, `%` and `.format()`.

The same idea as lang_security.py for the other languages. A value in a local variable is
followed inside its function. A query handed to a function that runs it, in the same file or in
one it imports, directly or through others (sql_flow.py), is reported where it is built. Not
reported: constants (names in capitals), numbers made with int() or len(), names passed through
something called quote/escape/identifier, lists of placeholders (`", ".join("?" * n)`), which is
how `IN (...)` is written safely, and queries already marked as reviewed for ruff or bandit
(`noqa: S608`, `nosec`)."""

from __future__ import annotations

import ast
import re

from .sql_flow import Pass, Runners, runners

_SQL_START = re.compile(r"^\W*(select|insert\s+into|update|delete\s+from|merge\s+into)\s", re.I)
_RUNS_SQL = {"execute", "executemany", "executescript", "raw", "read_sql", "read_sql_query",
             "exec_driver_sql", "text", "fetch", "fetchrow", "fetchval", "mogrify"}  # fmt: skip
# the last two: the table of a model class
_CONSTANT = re.compile(r"^(?:_*[A-Z][A-Z0-9_]*|__tablename__|db_table)$")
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

    def __init__(self, node) -> None:
        self.node = node
        self.nodes = list(_own_nodes(node))
        self.given: dict[str, list[tuple[int, ast.expr]]] = {}
        for item in self.nodes:
            if isinstance(item, ast.Assign) and len(item.targets) == 1:
                target, value = item.targets[0], item.value
            elif isinstance(item, ast.AnnAssign | ast.AugAssign) and item.value is not None:
                target, value = item.target, item.value
            elif isinstance(item, ast.For | ast.AsyncFor):  # each one of fixed values is fixed
                target, value = item.target, item.iter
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
    rule = _FIXED.get(type(node))
    return rule is not None and rule(node, scope, depth)


def _fixed_name(node, scope: _Scope, depth: int) -> bool:
    if _CONSTANT.match(_name(node)):
        return True
    values = scope.before(node.id, node.lineno) if isinstance(node, ast.Name) else []
    return depth < 3 and bool(values) and all(_fixed(v, scope, depth + 1) for v in values)


def _fixed_operation(node: ast.BinOp, scope: _Scope, depth: int) -> bool:
    sides = (_fixed(side, scope, depth) for side in (node.left, node.right))
    return any(sides) if isinstance(node.op, ast.Mult) else all(sides)  # "?, " * n


def _fixed_call(node: ast.Call, scope: _Scope, depth: int) -> bool:
    name = _name(node.func)
    if name in _NUMBER or _QUOTES.search(name):
        return True
    return name == "join" and bool(node.args) and _fixed(node.args[0], scope, depth)


def _all_fixed(parts):
    """For an expression that is fixed when the parts `parts(node)` gives are."""
    return lambda node, scope, depth: all(_fixed(p, scope, depth) for p in parts(node))


_FIXED: dict = {
    ast.Constant: lambda node, scope, depth: True,
    ast.Name: _fixed_name,
    ast.Attribute: _fixed_name,
    ast.BinOp: _fixed_operation,
    ast.Call: _fixed_call,
    ast.JoinedStr: _all_fixed(lambda n: n.values),
    ast.FormattedValue: _all_fixed(lambda n: [n.value]),
    ast.IfExp: _all_fixed(lambda n: [n.body, n.orelse]),
    ast.List: _all_fixed(lambda n: n.elts),
    ast.Tuple: _all_fixed(lambda n: n.elts),
    ast.GeneratorExp: _all_fixed(lambda n: [n.elt]),
    ast.ListComp: _all_fixed(lambda n: [n.elt]),
}


def _start(node: ast.expr) -> str:
    """The fixed text an expression begins with."""
    if isinstance(node, ast.BinOp):
        return _start(node.left)
    if isinstance(node, ast.JoinedStr):
        return _start(node.values[0]) if node.values else ""
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def _pasted(node: ast.expr, scope: _Scope, depth: int = 0) -> bool:
    """SQL text with a value pasted into it."""
    if isinstance(node, ast.Name):
        return depth < 2 and _pasted_name(node, scope, depth)
    if isinstance(node, ast.JoinedStr) or (
        isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Mod)
    ):
        return bool(_SQL_START.match(_start(node))) and not _fixed(node, scope)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr == "format" and _SQL_START.match(_start(node.func.value)):
            values = [*node.args, *(k.value for k in node.keywords)]
            return not all(_fixed(v, scope) for v in values)
    return False


def _pasted_name(node: ast.Name, scope: _Scope, depth: int) -> bool:
    values = scope.before(node.id, node.lineno)
    if any(_pasted(v, scope, depth + 1) for v in values):
        return True
    if not values or not _SQL_START.match(_start(values[0])):
        return False
    # q = "SELECT ..."; q += " WHERE id = " + value
    return any(isinstance(v, ast.BinOp | ast.JoinedStr) and not _fixed(v, scope)
               for v in values[1:])  # fmt: skip


def _scopes(tree: ast.Module) -> list[_Scope]:
    return [_Scope(tree), *(_Scope(n) for n in ast.walk(tree) if isinstance(n, Function))]


def sql_passes(tree: ast.Module) -> list[Pass]:
    """Every parameter a function of the file gives on as it is, for sql_flow.py."""
    return _passes(_scopes(tree))


def _passes(scopes: list[_Scope]) -> list[Pass]:
    found = []
    for scope in scopes:
        if not scope.parameters:
            continue
        method = scope.parameters[0] in ("self", "cls")
        for node in scope.nodes:
            if not isinstance(node, ast.Call):
                continue
            called = _name(node.func)
            for at, value in enumerate(node.args):
                if (isinstance(value, ast.Name) and value.id in scope.parameters
                        and not scope.before(value.id, node.lineno)):  # fmt: skip
                    position = scope.parameters.index(value.id) - method
                    found.append(Pass(scope.node.name, position, called, at,
                                      called in _RUNS_SQL and at == 0))  # fmt: skip
    return found


def sql_hits(
    tree: ast.Module, lines: list[str], imported: Runners | None = None
) -> list[tuple[int, str, bool]]:
    """(line, name of the called function, True when that function, of this file or in
    `imported` from another, runs the text it is given)."""
    scopes = _scopes(tree)
    known = {**(imported or {}), **runners(_passes(scopes), imported)}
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
                     for n in known.get(name, ())):  # fmt: skip
                found[node.lineno, name] = True
    return sorted((line, name, passed) for (line, name), passed in found.items())
