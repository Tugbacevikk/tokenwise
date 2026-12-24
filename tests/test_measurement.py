"""Selection recall, NEED_FILES, dropped attempts, the model matrix and the check mutations."""

import importlib.util
import shutil
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tokenwise import cli
from tokenwise.benchmark import load_tasks, run_task, selection_markdown, selection_stats
from tokenwise.config import Settings
from tokenwise.lookup import named_files
from tokenwise.matrix import matrix_json, matrix_markdown, merge, wilson
from tokenwise.repo_map import build_map

BENCH = Path(__file__).resolve().parent.parent / "benchmark"
FIX = (
    'cart.py\n<<<<<<< SEARCH\n            raise ValueError("Quantiy must be positive")\n=======\n'
    '            raise ValueError("Quantity must be positive")\n>>>>>>> REPLACE\n'
)


def typo_task():
    return replace(
        load_tasks(BENCH / "tasks.toml")[0], suite="", request="Fix the typo in a message"
    )


def outcome(fake, *replies, model=""):
    settings = Settings(root=BENCH, models=["small", "big"], router="simple")
    return run_task(typo_task(), "tokenwise", settings, fake(*replies), BENCH / "checks", model)


def test_a_missed_file_shows_in_recall_and_need_files_recovers_it(fake):
    missed = outcome(fake, '["users.py"]', "NEED_FILES: cart.py", FIX)
    found = outcome(fake, '["cart.py"]', FIX)
    assert missed.passed and missed.asked == ["cart.py"]
    assert missed.recall(missed.result.selected) == 0 and missed.recall(missed.result.files) == 1
    stats = selection_stats([missed, found])
    assert stats["recall_selector"] == 0.5 and stats["recall_final"] == 1
    assert stats["need_files_runs"] == stats["need_files_granted"] == 1
    assert stats["solved_after_asking"] == [1, 1] and stats["solved_when_missed"] == [1, 1]
    assert "| Recall, selector model alone | 50% |" in selection_markdown(
        selection_stats([missed, found])
    )


def test_attempts_of_a_model_that_was_replaced_are_counted(fake):
    up = outcome(fake, '["cart.py"]', "no idea", "no idea", FIX)
    assert up.escalated and up.passed
    cheap = [r for r in up.result.replies if r.role == "editor" and r.model == "small"]
    assert len(cheap) == 2
    assert up.cost_before_escalation <= up.result.cost
    assert outcome(fake, '["cart.py"]', FIX).cost_before_escalation == 0


def test_a_file_named_in_the_request_is_selected_whatever_the_model_says(fake):
    files = ["app.py", "web/app.py", "static/widget.js", "a/x.py", "b/x.py", "c/x.py", "d/x.py"]
    assert named_files("static/widget.js: Escape kapatsın", files) == ["static/widget.js"]
    assert named_files("app.py'ye GET /api/health ekle", files) == ["app.py"]  # the exact path
    assert named_files("widget.js'i düzelt.", files) == ["static/widget.js"]
    assert named_files("x.py değişsin, sürüm 1.5 olsun", files) == []  # four files: a guess
    task = replace(typo_task(), request="Fix the typo in cart.py")
    settings = Settings(root=BENCH, models=["small"], router="simple")
    done = run_task(task, "tokenwise", settings, fake('["users.py"]', FIX), BENCH / "checks")
    assert done.passed and done.recall(done.result.picked) == 0
    assert done.recall(done.result.selected) == 1


def test_wilson_interval():
    low, high = wilson(9, 9)
    assert 0.6 < low < 0.75 and high == 1
    assert wilson(0, 0) == (0.0, 1.0)


def test_matrix_shows_tasks_solved_only_sometimes(fake):
    good, bad = outcome(fake, '["cart.py"]', FIX), outcome(fake, '["cart.py"]', *["no"] * 4)
    text = matrix_markdown(
        merge(
            [
                matrix_json({"small": [good], "ladder": [good]}),
                matrix_json({"small": [bad], "ladder": [good]}),
            ]
        ),
        ["small", "big"],
    )
    assert "| typo | 1/2 | 2/2 |" in text and "small → big" in text


def test_benchmark_models_command(fake, tmp_path, monkeypatch):
    # two models alone, then the ladder, each: selector + edit
    llm = fake(*['["cart.py"]', FIX] * 3)
    monkeypatch.setattr(cli, "make_llm", lambda s: llm)
    out = tmp_path / "m.md"
    done = CliRunner().invoke(cli.app, [
        "benchmark-models", str(BENCH / "tasks.toml"), "--models", "small,big", "--repeat", "1",
        "--only", "typo", "-o", str(out), "--json-out", str(tmp_path / "m.json")])  # fmt: skip
    shutil.rmtree(BENCH / ".tokenwise", ignore_errors=True)  # its ledger
    assert done.exit_code == 0, done.output
    assert "| typo | 1/1 | 1/1 | 1/1 |" in out.read_text("utf-8")


def test_the_map_notices_a_changed_file(tmp_path):
    (tmp_path / "a.py").write_text("def one():\n    pass\n")
    settings = Settings(root=tmp_path)
    assert "one" in build_map(settings, ["a.py"])
    (tmp_path / "a.py").write_text("def second():\n    pass\n")
    assert "second" in build_map(settings, ["a.py"])


@pytest.fixture
def quality(monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location("check_quality", BENCH / "check_quality.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_mutants_break_only_added_lines_and_still_parse(quality):
    old = "def f(n):\n    return n < 3\n"
    new = 'def f(n):\n    if n <= 8:\n        raise ValueError("n <= 8")\n    return n < 3\n'
    found = quality.mutants("a.py", old, new)
    lines = {line.strip() for _, line, _ in found}
    assert {"if n < 8:", "if n <= 9:"} <= lines
    assert all(number in (2, 3) for number, _, _ in found)
    assert 'raise ValueError("n < 8")' not in lines  # text in quotes is left alone


def test_a_model_that_never_stops_fails_its_run_and_not_the_benchmark(monkeypatch, tmp_path):
    from tokenwise.llm import NoAnswerInTimeError

    class Endless:
        def complete(self, **call):
            raise NoAnswerInTimeError("server did not answer in time (model 'small')")

    monkeypatch.setattr(cli, "make_llm", lambda s: Endless())
    out = tmp_path / "m.md"
    done = CliRunner().invoke(cli.app, ["benchmark-models", str(BENCH / "tasks.toml"), "--models",
                                        "small", "--repeat", "1", "-o", str(out)])  # fmt: skip
    shutil.rmtree(BENCH / ".tokenwise", ignore_errors=True)
    assert done.exit_code == 0, done.output
    assert "| typo | 0/1 |" in out.read_text("utf-8")
