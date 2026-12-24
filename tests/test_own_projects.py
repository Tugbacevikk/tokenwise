"""What scanning the author's own projects with 1.2.0 got wrong."""

import pytest

from tokenwise.analyzers import code_findings, text_findings


def rules(path: str, source: str) -> list[str]:
    return [f.rule for f in code_findings(path, source)]


def test_eval_of_a_model_is_not_the_function():
    assert rules("a.py", "m = Model.from_pretrained(k).eval()\nm.eval()\n") == []
    assert rules("a.py", "eval(x)\n") == ["dynamic-code"]


def test_a_command_that_never_changes_is_not_reported():
    fixed = "import os\nos.popen('lscpu | grep Model')\nsubprocess.run('ls | wc', shell=True)\n"
    assert rules("a.py", fixed) == []
    risky = "import os\nos.popen(f'ls {x}')\nsubprocess.run('ls ' + x, shell=True)\n"
    assert rules("a.py", risky) == ["shell-command"] * 2


def test_table_names_of_the_program_itself():
    source = (
        "TABLES = ['a', 'b']\n"
        "def f(db, model, names):\n"
        "    for table in TABLES:\n"
        "        db.execute(f'SELECT id FROM {table}')\n"
        "    own = model.__tablename__\n"
        "    db.execute(f'SELECT id FROM {own}')\n"
        "    for name in names:\n"
        "        db.execute(f'SELECT id FROM {name}')\n"
    )
    assert [f.line for f in code_findings("a.py", source)] == [8]


@pytest.mark.parametrize(
    ("line", "found"),
    [
        ("URI = 'mongodb+srv://team1:Kx82hsQp1@iot.abc12.mongodb.net/?app=x'", True),
        ("run(f\"echo hunter22 | sudo -S date -s '{t}'\", shell=True)", True),
        ("URI = 'postgresql://postgres:postgres@db.example.org/x'", False),
        ("URI = 'postgresql://asr:asr12345@localhost:5432/asr'", False),
        ("URI = f'postgresql://{user}:{password}@host/x'", False),
        ("URI = 'postgresql://user:***@host.net/x'", False),
        ("URI = 'https://example.org:8080/a@b'", False),
        ("run(f'echo {password} | sudo -S date')", False),
    ],
)
def test_passwords_in_addresses_and_commands(line, found):
    hits = [f for f in text_findings("a.py", line + "\n") if f.rule == "secret"]
    assert bool(hits) is found
    assert not any("Kx82" in f"{f}" or "hunter22" in f"{f}" for f in hits)  # never repeated


def test_the_pages_own_markup_is_not_reported():
    pytest.importorskip("tree_sitter_javascript")
    safe = """
const WIDGET_HTML = `<div>${ICON}</div>`;
const ICON = '<i></i>';
document.body.insertAdjacentHTML('beforeend', WIDGET_HTML);
function f(b, on) {
  const old = b.innerHTML;
  b.innerHTML = on ? '<i class="a"></i>' : '<i class="b"></i>';
  b.innerHTML = old;
}
"""
    assert rules("a.js", safe) == []
    risky = """
function g(b, user, html) {
  b.innerHTML = `<b>${user.name}</b>`;
  b.innerHTML = html;
  let row = '';
  row += user.name;
  b.innerHTML = row;
  b.innerHTML = on ? user.name : '';
  b.insertAdjacentHTML('beforeend', user.name);
  users.forEach((OLD) => { b.innerHTML = OLD; });
}
"""
    assert [f.line for f in code_findings("a.js", risky)] == [3, 4, 7, 8, 9, 10]


def test_nothing_to_read_is_not_a_perfect_score(tmp_path):
    from typer.testing import CliRunner

    from tokenwise.cli import app

    (tmp_path / "main.c").write_text("int main() { return 0; }\n")
    output = CliRunner().invoke(app, ["scan", "-r", str(tmp_path)]).output
    assert "No file here" in output and "100" not in output
