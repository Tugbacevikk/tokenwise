"""Security checks for PHP: SQL built from values, commands run through a shell, request data
written into the page or into an include, `eval` and `unserialize`.

Like the others they read the syntax tree. A variable is followed through its assignments in
the same function (or the same page, outside functions). SQL and shell commands are reported
for any value that is not known to be fixed; output and includes only when the value comes
straight from the request ($_GET, $_POST, $_REQUEST, $_COOKIE), because printing variables is
what a PHP page does all day.

PHP has its own parser here instead of an entry in syntax.py: only its security is read."""

from __future__ import annotations

import re
from functools import cache

from .js_security import Hit
from .sql_flow import Pass, Runners, runners
from .syntax import text, walk

_SQL_START = re.compile(r"^\W*(select|insert\s+into|update|delete\s+from|replace\s+into)\s", re.I)
_SQL_FUNCTIONS = {
    "mysqli_query", "mysqli_real_query", "mysqli_multi_query", "mysqli_prepare", "mysql_query",
    "pg_query", "pg_prepare", "sqlsrv_query", "query", "exec", "prepare", "multi_query",
    "real_query", "executequery", "executestatement", "get_results", "get_row", "get_var",
    "get_col", "select", "statement", "unprepared", "raw",
}  # fmt: skip
_SHELL = {"exec", "shell_exec", "system", "passthru", "popen", "proc_open"}
_FUNCTIONS = {"function_definition", "method_declaration", "anonymous_function",
              "anonymous_function_creation_expression", "arrow_function"}  # fmt: skip
_CALLS = {"function_call_expression", "member_call_expression", "scoped_call_expression",
          "nullsafe_member_call_expression"}  # fmt: skip
_REQUEST = {"$_GET", "$_POST", "$_REQUEST", "$_COOKIE"}
_LITERALS = {"string", "integer", "float", "boolean", "null", "nowdoc", "name", "qualified_name",
             "class_constant_access_expression"}  # fmt: skip
_TEXT_PARTS = {"string_content", "escape_sequence", "heredoc_start", "heredoc_end"}
_NUMBERS = {"intval", "floatval", "absint", "count", "strlen", "time", "date", "abs", "round",
            "floor", "ceil", "max", "min", "mktime", "strtotime", "number_format"}  # fmt: skip
_SAFE_IN = {
    "sql": re.compile(r"(?i)escape|quote|^esc_sql$|identifier|^sanitize_key$|^prepare$"),
    "shell": re.compile(r"(?i)^escapeshell(arg|cmd)$"),
}
# give back their argument, more or less
_PASS_ON = {"trim", "rtrim", "ltrim", "implode", "join", "str_repeat", "array_fill", "strtolower",
            "strtoupper", "ucfirst", "nl2br", "urldecode", "stripslashes", "substr", "strval",
            "str_replace", "sprintf"}  # fmt: skip
# $table, $this->prefix: what a program calls the names it chose itself
_OWN_NAMES = re.compile(r"(?i)table|tablo|prefix")
_EACH = {"array_map", "array_filter"}  # fmt: skip


@cache
def _parser():
    try:
        import tree_sitter_php as php
        from tree_sitter import Language, Parser

        return Parser(Language(php.language_php()))
    except ImportError:
        return None


def available() -> bool:
    return _parser() is not None


def _args(node) -> list:
    arguments = node.child_by_field_name("arguments")
    found = []
    for part in arguments.named_children if arguments is not None else ():
        if part.type == "argument" and part.named_children:
            found.append(part.named_children[-1])  # the last: `name: value` has two
    return found


def _called(node) -> str:
    """The function's or method's own name, without object, class or namespace."""
    name = node.child_by_field_name("function") or node.child_by_field_name("name")
    return text(name).rsplit("\\", 1)[-1]


def _own(node):
    """Everything inside a function or page, without the functions defined in it."""
    for child in node.children:
        yield child
        if child.type not in _FUNCTIONS:
            yield from _own(child)


def _scope_of(node):
    while node.parent is not None and node.type not in _FUNCTIONS:
        node = node.parent
    return node


def _operator(node) -> str:
    return text(node.child_by_field_name("operator"))


def _cast(node) -> str:
    return text(node.child_by_field_name("type")).lower()


def _own_name(node, use: str) -> bool:
    return use == "sql" and bool(_OWN_NAMES.search(text(node)))


def _fields(*names: str):
    return lambda node: [node.child_by_field_name(name) for name in names]


def _choices(node) -> list:
    """What `a ? b : c` can give; `a ?: c` gives its condition."""
    body = node.child_by_field_name("body") or node.child_by_field_name("condition")
    return [body, node.child_by_field_name("alternative")]


def _children(node) -> list:
    return node.named_children


_NUMBER_CASTS = {"int", "integer", "float", "double", "bool", "boolean"}
# expressions that carry what their parts carry
_PARTS = {
    "cast_expression": _fields("value"),
    "binary_expression": _fields("left", "right"),
    "assignment_expression": _fields("right"),
    "conditional_expression": _choices,
    "encapsed_string": _children,
    "heredoc": _children,
    "heredoc_body": _children,
    "parenthesized_expression": _children,
    "array_creation_expression": _children,
    "array_element_initializer": _children,
}


class _Page:
    """One file: what each variable was given, per function."""

    def __init__(self, root) -> None:
        self.root = root
        self._given: dict[int, dict[str, list]] = {}

    def values(self, variable) -> list:
        """What the variable was given before this place, in the same function."""
        scope = _scope_of(variable)
        if scope.id not in self._given:
            given: dict[str, list] = {}
            for node in _own(scope):
                if node.type in ("assignment_expression", "augmented_assignment_expression"):
                    left, right = (node.child_by_field_name(f) for f in ("left", "right"))
                    if left is not None and right is not None and left.type == "variable_name":
                        given.setdefault(text(left), []).append((node.start_byte, right))
            self._given[scope.id] = given
        found = self._given[scope.id].get(text(variable), [])
        return [value for at, value in found if at < variable.start_byte]

    def fixed(self, node, use: str, depth: int = 0) -> bool:
        """Cannot carry text from outside into `use` ("sql" or "shell")."""
        if node is None or depth > 6:
            return False
        kind = node.type
        if kind in _LITERALS or kind in _TEXT_PARTS:
            return True
        if kind == "variable_name":
            values = self.values(node)
            return self._all_fixed(values, use, depth) if values else _own_name(node, use)
        if kind == "member_access_expression":
            wordpress = text(node.child_by_field_name("object")) == "$wpdb"  # its table names
            return wordpress or _own_name(node.child_by_field_name("name"), use)
        if kind == "subscript_expression":  # $config['prefix'], but not $_GET['table']
            return _own_name(node.named_children[-1], use) and not self.from_request(node)
        if kind == "cast_expression" and _cast(node) in _NUMBER_CASTS:
            return True
        if kind == "binary_expression" and _operator(node) not in (".", "??"):
            return True  # arithmetic and comparisons give numbers
        if kind in _CALLS:
            return self._fixed_call(node, use, depth)
        return kind in _PARTS and self._all_fixed(_PARTS[kind](node), use, depth)

    def _all_fixed(self, nodes, use: str, depth: int) -> bool:
        return all(self.fixed(n, use, depth + 1) for n in nodes)

    def _fixed_call(self, node, use: str, depth: int) -> bool:
        name, args = _called(node), _args(node)
        if name.lower() in _NUMBERS or _SAFE_IN[use].search(name):
            return True
        if name.lower() in _EACH:
            return any(self._cleans(a, use) for a in args)
        return name.lower() in _PASS_ON and bool(args) and self._all_fixed(args, use, depth)

    @staticmethod
    def _cleans(node, use: str) -> bool:
        """`'intval'` in array_map('intval', $ids)"""
        name = text(node).strip("'\"").lower() if node.type in ("string", "encapsed_string") else ""
        return name in _NUMBERS or bool(name and _SAFE_IN[use].search(name))

    def from_request(self, node, depth: int = 0) -> bool:
        """The value is (part of) what the visitor sent, unescaped."""
        if node is None or depth > 6:
            return False
        kind = node.type

        def any_of(nodes) -> bool:
            return any(self.from_request(n, depth + 1) for n in nodes)

        if kind == "subscript_expression":
            base = node.named_children[0]
            return text(base) in _REQUEST or (
                base.type == "subscript_expression" and self.from_request(base, depth + 1)
            )
        if kind == "variable_name":
            return any_of(self.values(node))
        if kind == "binary_expression":
            if text(node.child_by_field_name("operator")) not in (".", "??"):
                return False
            return any_of([node.child_by_field_name(f) for f in ("left", "right")])
        if kind == "conditional_expression":
            return any_of([node.child_by_field_name(f) for f in ("body", "alternative")])
        if kind == "assignment_expression":
            return self.from_request(node.child_by_field_name("right"), depth + 1)
        if kind in _CALLS:
            return _called(node).lower() in _PASS_ON and any_of(_args(node))
        if kind in ("encapsed_string", "heredoc", "heredoc_body", "parenthesized_expression",
                    "sequence_expression", "argument"):  # fmt: skip
            return any_of(node.named_children)
        return False

    def built_sql(self, node, depth: int = 0) -> bool:
        """SQL text with a value pasted into it."""
        if node.type == "variable_name" and depth < 3:
            values = self.values(node)
            if any(self.built_sql(v, depth + 1) for v in values):
                return True
            # $q = "SELECT ..."; $q .= " WHERE id = " . $id;
            return (bool(values) and bool(_SQL_START.match(_leading_text(values[0])))
                    and not all(self.fixed(v, "sql") for v in values[1:]))  # fmt: skip
        return bool(_SQL_START.match(_leading_text(node))) and not self.fixed(node, "sql")


def _leading_text(node) -> str:
    """The fixed text an expression starts with."""
    while node is not None:
        if node.type in ("binary_expression", "parenthesized_expression"):
            node = node.child_by_field_name("left") or node.named_children[0]
        elif node.type == "function_call_expression" and _called(node) == "sprintf" and _args(node):
            node = _args(node)[0]
        elif node.type == "heredoc":
            node = node.child_by_field_name("value")
        elif node.type in ("string", "encapsed_string", "heredoc_body") and node.named_children:
            first = node.named_children[0]
            return text(first) if first.type == "string_content" else ""
        else:
            return ""
    return ""


def _function_name(node) -> str:
    scope = _scope_of(node)
    return text(scope.child_by_field_name("name")) or "<module>"


def _passes(page: _Page) -> list[Pass]:
    """Every parameter a function of the file gives on as it is, for sql_flow.py."""
    found = []
    for node in walk(page.root):
        if node.type not in _CALLS:
            continue
        scope = _scope_of(node)
        parameters, name = (scope.child_by_field_name(f) for f in ("parameters", "name"))
        if parameters is None or name is None:
            continue
        names = [text(p.child_by_field_name("name")) for p in parameters.named_children]
        called = _called(node)
        for at, arg in enumerate(_args(node)):
            if arg.type == "variable_name" and text(arg) in names and not page.values(arg):
                database = called.lower() in _SQL_FUNCTIONS and at < 2
                found.append(Pass(text(name), names.index(text(arg)), called, at, database))
    return found


def _call_hit(node, page: _Page, known: Runners, line: int) -> Hit | None:
    name, args = _called(node), _args(node)
    lower = name.lower()
    if lower in _SQL_FUNCTIONS and any(page.built_sql(a) for a in args[:2]):
        return Hit("sql-injection", f"{name}() SQL'e değer yapıştırıyor",
                   "Değer kullanıcıdan geliyorsa SQL enjeksiyonuna açık; parametreli sorgu"
                   " kullanın.", line, name)  # fmt: skip
    if any(n < len(args) and page.built_sql(args[n]) for n in known.get(name, ())):
        return Hit("sql-injection", f"{name}() SQL'e yapıştırılmış değerle çağrılıyor",
                   "Bu fonksiyon metni sorgu olarak çalıştırıyor. Değer kullanıcıdan geliyorsa"
                   " SQL enjeksiyonuna açık; parametreli sorgu kullanın.", line, name)  # fmt: skip
    if node.type != "function_call_expression" or not args:
        return None
    if lower in _SHELL and not page.fixed(args[0], "shell"):
        if args[0].type != "array_creation_expression":  # proc_open([...]) uses no shell
            return Hit("shell-command", f"{name} kabukla komut çalıştırıyor",
                       "Girdi kullanıcıdan geliyorsa komut enjeksiyonuna açık; her argümanı"
                       " escapeshellarg() ile geçirin.", line, name)  # fmt: skip
    if lower in ("eval", "create_function"):
        return Hit("dynamic-code", f"{name}() çağrısı",
                   "Girdi kullanıcıdan geliyorsa komut ya da kod enjeksiyonuna açık.",
                   line, name)  # fmt: skip
    if lower == "unserialize" and "allowed_classes" not in text(node):
        if not page.fixed(args[0], "sql"):
            return Hit("unsafe-deserialize", f"{name}() güvenilmeyen veride tehlikeli",
                       "Okunan veri dışarıdan geliyorsa kod çalıştırmaya açık.",
                       line, name)  # fmt: skip
    return None


def _hit(node, page: _Page, known: Runners) -> Hit | None:
    line = node.start_point[0] + 1
    if node.type in _CALLS:
        return _call_hit(node, page, known, line)
    if node.type == "shell_command_expression":
        if all(page.fixed(c, "shell") for c in node.named_children):
            return None
        return Hit("shell-command", "Ters tırnak kabukla komut çalıştırıyor",
                   "Girdi kullanıcıdan geliyorsa komut enjeksiyonuna açık; her argümanı"
                   " escapeshellarg() ile geçirin.", line, "backtick")  # fmt: skip
    if node.type in ("echo_statement", "print_intrinsic") or _short_echo(node):
        if any(page.from_request(c) for c in node.named_children):
            return Hit("unsafe-html", "İstekten gelen değer sayfaya olduğu gibi yazılıyor",
                       "Ziyaretçinin gönderdiği metin HTML olarak çalışır (XSS);"
                       " htmlspecialchars() ile yazın.", line, "echo")  # fmt: skip
    if node.type in ("include_expression", "include_once_expression", "require_expression",
                     "require_once_expression"):  # fmt: skip
        if any(page.from_request(c) for c in node.named_children):
            return Hit("unsafe-include", "İstekten gelen değer include ile açılıyor",
                       "Ziyaretçi hangi dosyanın çalışacağını seçebilir; izin verilen adların"
                       " listesinden seçin.", line, "include")  # fmt: skip
    return None


def _short_echo(node) -> bool:
    """`<?= $value ?>`"""
    before = node.prev_sibling
    return node.type == "expression_statement" and before is not None and text(before) == "<?="


def security_hits(source: str) -> list[tuple[Hit, str]]:
    """The risky places of a PHP file with the function each is in, in source order."""
    parser = _parser()
    if parser is None:
        return []
    root = parser.parse(source.encode("utf-8")).root_node
    page = _Page(root)
    known = runners(_passes(page))
    found = ((_hit(node, page, known), node) for node in walk(root))
    return [(hit, _function_name(node)) for hit, node in found if hit is not None]
