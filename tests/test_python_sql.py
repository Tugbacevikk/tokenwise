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
