"""Security checks for Go and Java, and SQL and TLS checks they share with JavaScript and
TypeScript. Like the others they read the syntax tree and report only what is visible in one
function, except for SQL: a query built in one function and run by another that takes it as a
parameter, in the same file or in one it uses, is reported where it is built. Fixed text is
never reported.

A value held in a local variable is followed one step (`String q = "SELECT ..." + id;` and
then `executeQuery(q)`). Names in capitals count as constants."""

from __future__ import annotations

import re

from . import syntax
from .js_security import Hit

_SQL_START = re.compile(r"^\W*(select|insert\s+into|update|delete\s+from|merge\s+into)\s", re.I)
_CONSTANT = re.compile(r"^(?:\w+\.)*[A-Z][A-Z0-9_]*$")
_TEXT_VERB = re.compile(r"%[-+# 0]*\d*(?:\.\d+)?[svqx]")  # %d can only be a number
_SHELLS = {"sh", "bash", "zsh", "cmd", "cmd.exe", "powershell", "/bin/sh", "/bin/bash"}
_SHELL_FLAGS = {"-c", "/c", "/C", "-Command", "-lc"}

_SQL_CALLS = {
    "go": set("Query QueryRow Exec QueryContext QueryRowContext ExecContext Prepare"
              " PrepareContext Raw Queryx QueryRowx MustExec NamedExec".split()),
    "java": set("executeQuery executeUpdate execute executeLargeUpdate addBatch prepareStatement"
                " prepareCall createQuery createNativeQuery queryForObject queryForList"
                " nativeQuery".split()),
    "javascript": set("query execute raw $queryRawUnsafe $executeRawUnsafe all get run exec"
                      " prepare".split()),
}  # fmt: skip
_FUNCTIONS = {
    lang.name: lang.functions | lang.anonymous
    for lang in (syntax.GO, syntax.JAVA, syntax.JAVASCRIPT)
}
_STRINGS = ("string", "string_literal", "interpreted_string_literal", "raw_string_literal",
            "template_string")  # fmt: skip


def _args(node) -> list:
    arguments = node.child_by_field_name("arguments")
    return [a for a in arguments.named_children if a.type != "comment"] if arguments else []


def _called(node) -> tuple[str, str]:
    """("db", "Query") for `db.Query(...)`, ("", "eval") for `eval(...)`."""
    if node.type == "method_invocation":
        return (syntax.text(node.child_by_field_name("object")),
                syntax.text(node.child_by_field_name("name")))  # fmt: skip
    func = node.child_by_field_name("function")
    if func is None:
        return "", ""
    for owner, name in (("operand", "field"), ("object", "property")):
        if func.child_by_field_name(name) is not None:
            return (syntax.text(func.child_by_field_name(owner)),
                    syntax.text(func.child_by_field_name(name)))  # fmt: skip
    return "", syntax.text(func)


def _function_of(node, lang: syntax.Lang):
    while node.parent is not None and node.type not in _FUNCTIONS[lang.name]:
        node = node.parent
    return node


def _local_value(name: str, use, lang: syntax.Lang):
    """What the local variable `name` was last given before `use`, in the same function."""
    value = None
    for node in syntax.walk(_function_of(use, lang)):
        if node.start_byte >= use.start_byte:
            break
        if node.type == "variable_declarator":
            left, right = node.child_by_field_name("name"), node.child_by_field_name("value")
        elif node.type in ("short_var_declaration", "assignment_statement",
                           "assignment_expression"):  # fmt: skip
            left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
            if right is not None and right.type == "expression_list":
                right = right.named_children[0] if len(right.named_children) == 1 else None
        else:
            continue
        if left is not None and right is not None and syntax.text(left) == name:
            value = right
    return value


def _is_fixed(node, lang: syntax.Lang) -> bool:
    """A literal, a constant, or an expression made only of those."""
    if node.type == "parenthesized_expression":
        return all(_is_fixed(c, lang) for c in node.named_children)
    if node.type == "binary_expression":
        return all(_is_fixed(node.child_by_field_name(f), lang) for f in ("left", "right"))
    if node.type == "template_string":
        return all(_is_fixed(c.named_children[0], lang) for c in node.named_children
                   if c.type == "template_substitution" and c.named_children)  # fmt: skip
    if node.type in _STRINGS or "literal" in node.type or node.type in ("number", "true", "false"):
        return True
    if _CONSTANT.match(syntax.text(node)):
        return True
    if node.type == "identifier":
        value = _local_value(syntax.text(node), node, lang)
        return value is not None and value.type in _STRINGS and _is_fixed(value, lang)
    return False


def _leading_text(node) -> str:
    """The fixed text an expression starts with."""
    while node.type in ("binary_expression", "parenthesized_expression"):
        node = node.child_by_field_name("left") or node.named_children[0]
    return syntax.text(node)[1:-1] if node.type in _STRINGS else ""


def _built_sql(node, lang: syntax.Lang, follow: bool = True) -> bool:
    """SQL text with a value pasted into it: concatenated, formatted or interpolated."""
    if node.type == "identifier" and follow:
        value = _local_value(syntax.text(node), node, lang)
        return value is not None and _built_sql(value, lang, follow=False)
    if node.type in ("binary_expression", "template_string"):
        text = _leading_text(node)
        return bool(_SQL_START.match(text)) and not _is_fixed(node, lang)
    if node.type in ("call_expression", "method_invocation"):
        owner, name = _called(node)
        args = _args(node)
        if (owner, name) in (("fmt", "Sprintf"), ("String", "format")) and args:
            text = _leading_text(args[0])
            return bool(_SQL_START.match(text) and _TEXT_VERB.search(text)
                        and any(not _is_fixed(a, lang) for a in args[1:]))  # fmt: skip
    return False


def _sql(node, lang: syntax.Lang) -> Hit | None:
    _, name = _called(node)
    if name not in _SQL_CALLS[lang.name]:
        return None
    # Go passes a context first
    if any(_built_sql(arg, lang) for arg in _args(node)[:2]):
        return Hit("sql-injection", f"{name}() SQL'e değer yapıştırıyor",
                   "Değer kullanıcıdan geliyorsa SQL enjeksiyonuna açık; parametreli sorgu"
                   " kullanın.", node.start_point[0] + 1, name)  # fmt: skip
    return None


def _parameters(function) -> list[str]:
    """Parameter names in order; Go's `a, b string` counts as two."""
    found = function.child_by_field_name("parameters")
    names = []
    for part in found.named_children if found is not None else ():
        if part.type == "identifier":  # JavaScript
            names.append(syntax.text(part))
        elif part.type == "parameter_declaration":  # Go
            names += [syntax.text(c) for c in part.children if c.type == "identifier"]
        elif part.type in ("formal_parameter", "required_parameter", "optional_parameter"):
            name = part.child_by_field_name("name") or part.child_by_field_name("pattern")
            names.append(syntax.text(name))
    return names


def _sql_runners(tree, lang: syntax.Lang) -> dict[str, set[int]]:
    """Functions that hand one of their parameters to the database as SQL: name -> positions."""
    found: dict[str, set[int]] = {}
    for node in syntax.walk(tree.root_node):
        if node.type not in ("call_expression", "method_invocation"):
            continue
        if _called(node)[1] not in _SQL_CALLS[lang.name]:
            continue
        function = _function_of(node, lang)
        if function.type not in _FUNCTIONS[lang.name]:
            continue
        holder = function if function.child_by_field_name("name") else function.parent
        name_node = holder.child_by_field_name("name") if holder is not None else None
        parameters = _parameters(function)
        for arg in _args(node)[:2]:
            text = syntax.text(arg)
            if arg.type == "identifier" and text in parameters and name_node is not None:
                if _local_value(text, arg, lang) is None:
                    found.setdefault(syntax.text(name_node), set()).add(parameters.index(text))
    return found


def _passed_sql(node, runners: dict[str, set[int]], lang: syntax.Lang) -> Hit | None:
    if node.type not in ("call_expression", "method_invocation"):
        return None
    name = _called(node)[1]
    args = _args(node)
    for position in runners.get(name, ()):
        if position < len(args) and _built_sql(args[position], lang):
            return Hit("sql-injection", f"{name}() SQL'e yapıştırılmış değerle çağrılıyor",
                       "Bu fonksiyon metni sorgu olarak çalıştırıyor. Değer kullanıcıdan geliyorsa"
                       " SQL enjeksiyonuna açık; parametreli sorgu kullanın.",
                       node.start_point[0] + 1, name)  # fmt: skip
    return None


def _shell_args(args: list, lang: syntax.Lang) -> bool:
    """("sh", "-c", <a value>)"""
    if len(args) < 3:
        return False
    program, flag = (syntax.string_value(a) for a in args[:2])
    return (program in _SHELLS and flag in _SHELL_FLAGS
            and any(not _is_fixed(a, lang) for a in args[2:]))  # fmt: skip


def _shell_hit(name: str, line: int) -> Hit:
    return Hit("shell-command", f"{name} kabukla komut çalıştırıyor",
               "Girdi kullanıcıdan geliyorsa komut enjeksiyonuna açık; programı ve"
               " argümanlarını ayrı ayrı verin.", line, name)  # fmt: skip


def _go_hit(node, lang: syntax.Lang) -> Hit | None:
    line = node.start_point[0] + 1
    if node.type == "keyed_element":
        parts = [syntax.text(c) for c in node.named_children]
        if parts == ["InsecureSkipVerify", "true"]:
            return _tls_hit("InsecureSkipVerify", line)
    if node.type != "call_expression":
        return None
    owner, name = _called(node)
    args = _args(node)
    if owner == "exec" and name in ("Command", "CommandContext"):
        if _shell_args(args[1:] if name == "CommandContext" else args, lang):
            return _shell_hit(f"exec.{name}", line)
    if owner == "template" and name in ("HTML", "JS", "HTMLAttr") and args:
        if not _is_fixed(args[0], lang):
            return Hit("unsafe-html", f"template.{name}() kaçış işlemini atlıyor",
                       "Değer kullanıcıdan geliyorsa XSS'e açık.", line, name)  # fmt: skip
    return _sql(node, lang)


def _java_hit(node, lang: syntax.Lang) -> Hit | None:
    line = node.start_point[0] + 1
    if node.type == "object_creation_expression":
        name = syntax.text(node.child_by_field_name("type")).rsplit(".", 1)[-1]
        if name == "ObjectInputStream" and node.child_by_field_name("arguments") is not None:
            return Hit("unsafe-deserialize", "ObjectInputStream güvenilmeyen veride tehlikeli",
                       "Okunan veri dışarıdan geliyorsa kod çalıştırmaya açık.",
                       line, name)  # fmt: skip
        if name == "ProcessBuilder" and _shell_args(_args(node), lang):
            return _shell_hit(name, line)
        return None
    if node.type != "method_invocation":
        return None
    owner, name = _called(node)
    if name == "exec" and "untime" in owner:
        args = _args(node)
        first = args[0] if args else None
        if first is not None and first.type == "identifier":
            first = _local_value(syntax.text(first), first, lang) or first
        if first is not None and first.type == "binary_expression" and not _is_fixed(first, lang):
            return _shell_hit("Runtime.exec", line)
    return _sql(node, lang)


def _tls_hit(name: str, line: int) -> Hit:
    return Hit("tls-disabled", f"{name} sertifika denetimini kapatıyor",
               "Bağlantı araya giren birine karşı korunmaz.", line, name)  # fmt: skip


def _js_hit(node, lang: syntax.Lang) -> Hit | None:
    if node.type == "pair":
        key = syntax.text(node.child_by_field_name("key")).strip("\"'")
        value = node.child_by_field_name("value")
        if key == "rejectUnauthorized" and value is not None and value.type == "false":
            return _tls_hit(key, node.start_point[0] + 1)
    return _sql(node, lang) if node.type == "call_expression" else None


_CHECKS = {"go": _go_hit, "java": _java_hit, "javascript": _js_hit}


def sql_runners(path: str, source: str) -> dict[str, set[int]]:
    """Functions of the file that run one of their parameters as SQL: name -> positions."""
    lang = syntax.language_for(path)
    if lang is None or not any(name in source for name in _SQL_CALLS[lang.name]):
        return {}
    tree = syntax.parse(path, source)
    return _sql_runners(tree, lang) if tree is not None else {}


def security_hits(path: str, source: str, imported: dict[str, set[int]] | None = None) -> list[Hit]:
    """The risky calls of a Go, Java, JavaScript or TypeScript file, in source order.
    `imported`: what `sql_runners` found in the files this one uses."""
    lang, tree = syntax.language_for(path), syntax.parse(path, source)
    if lang is None or tree is None:
        return []
    runners = {**(imported or {}), **_sql_runners(tree, lang)}
    found = (
        _CHECKS[lang.name](node, lang) or _passed_sql(node, runners, lang)
        for node in syntax.walk(tree.root_node)
    )
    return [hit for hit in found if hit is not None]
