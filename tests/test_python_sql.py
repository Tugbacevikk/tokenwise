"""SQL built from values in Python, and the ways of building it that are safe."""

import ast

import pytest

from tokenwise.python_sql import sql_hits


def hits(body: str, head: str = "") -> list[tuple[int, str, bool]]:
    lines = "".join(f"    {line}\n" for line in body.splitlines())
    source = f"{head}def f(db, name, ids):\n{lines}"
    return sql_hits(ast.parse(source), source.splitlines())


@pytest.mark.parametrize(
    "body",
    [
        "db.execute(f\"SELECT * FROM t WHERE a = '{name}'\")",
        "db.execute('SELECT * FROM t WHERE a = ' + name)",
        "db.execute('SELECT * FROM t WHERE a = %s' % name)",
        "db.execute('DELETE FROM t WHERE a = {}'.format(name))",
        "q = f'UPDATE t SET a = {name}'\ndb.execute(q)",
        "q = 'SELECT * FROM t'\nq += f' WHERE a = {name}'\ndb.execute(q)",
        "pd.read_sql(f'SELECT * FROM t WHERE a = {name}', db)",
        "db.execute(text(f'SELECT * FROM t WHERE a = {name}'))",
    ],
)
def test_pasted_values_are_found_once(body):
    assert len(hits(body)) == 1


@pytest.mark.parametrize(
    "body",
    [
        "db.execute('SELECT * FROM t WHERE a = ?', (name,))",
        "db.execute(f'SELECT * FROM {TABLE} WHERE a = ?', (name,))",
        "db.execute(f'SELECT * FROM t LIMIT {int(name)}')",
        "marks = ', '.join('?' * len(ids))\ndb.execute(f'SELECT * FROM t WHERE a IN ({marks})', ids)",
        "marks = ','.join('?' for _ in ids)\ndb.execute('SELECT 1 FROM t WHERE a IN (%s)' % marks, ids)",
        "db.execute('SELECT * FROM %s' % quote_name(name))",
        "order = 'a' if ids else 'b'\ndb.execute(f'SELECT * FROM t ORDER BY {order}')",
        "print(f'Select a file from {name}')",
        "db.execute(f'PRAGMA user_version = {name}')",
        "db.execute(name)",
        "db.execute(f'SELECT * FROM t WHERE a = {name}')  # noqa: S608",
    ],
)
def test_safe_ways_are_not_reported(body):
    assert hits(body) == []


def test_a_query_run_by_another_function_is_reported_where_it_is_built():
    head = "class R:\n    def run(self, q, args=()):\n        self.db.execute(q, args)\n\n"
    found = hits("db.run(f'SELECT * FROM t WHERE a = {name}')\ndb.run('SELECT 1')", head)
    assert found == [(6, "run", True)]


def test_the_rule_is_part_of_the_scan_but_not_for_tests():
    from tokenwise.analyzers import code_findings

    source = "def f(db, x):\n    db.execute(f'DELETE FROM t WHERE a = {x}')\n"
    assert [f.rule for f in code_findings("app/db.py", source)] == ["sql-injection"]
    assert code_findings("tests/test_db.py", source) == []


def test_sql_built_in_one_file_and_run_in_another(tmp_path):
    from tokenwise.analyzers import analyze
    from tokenwise.config import Settings
    from tokenwise.graph import build_graph
    from tokenwise.repo_map import list_source_files
    from tokenwise.syntax import language_for, parse

    files = {
        "app/db.py": "def run(conn, sql, args=()):\n    return conn.execute(sql, args)\n",
        "app/__init__.py": "from .db import run\n",
        "app/users.py": (
            "from app import run\n\n\ndef find(conn, name):\n"
            "    return run(conn, f\"SELECT * FROM users WHERE name = '{name}'\")\n"
        ),
        "app/safe.py": (
            "from .db import run\n\n\ndef find(conn, name):\n"
            '    return run(conn, "SELECT * FROM users WHERE name = ?", (name,))\n'
        ),
        # the same name, but not the function above: this file does not import it
        "app/other.py": "def find(tool, name):\n    return tool.run(1, f'SELECT x FROM {name}')\n",
        "web/db.js": "export function run(sql) {\n  return pool.query(sql);\n}\n",
        "web/users.js": (
            "import { run } from './db.js';\nexport function find(name) {\n"
            "  return run(`SELECT * FROM users WHERE name = '${name}'`);\n}\n"
        ),
    }
    for path, text in files.items():
        (tmp_path / path).parent.mkdir(exist_ok=True)
        (tmp_path / path).write_text(text, "utf-8")
    settings = Settings(root=tmp_path)
    graph = build_graph(settings)
    assert set(list_source_files(settings)) == set(files)
    found = [(f.file, f.line) for f in analyze(settings, graph) if f.rule == "sql-injection"]
    expected = [("app/users.py", 5)]
    if language_for("a.js") and parse("a.js", "1"):  # Tree-sitter is an extra
        expected.append(("web/users.js", 3))
    assert found == expected
