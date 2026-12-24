"""What small models answered on the benchmark tasks nobody solved in 1.1.0, and what tokenwise
makes of it now."""

from types import SimpleNamespace

from tokenwise.config import Settings
from tokenwise.editor import parse_edits, propose
from tokenwise.effect import doubts, new_names
from tokenwise.guard import problems
from tokenwise.llm import Reply, Usage


class Model:
    def __init__(self, *answers: str) -> None:
        self.answers, self.prompts = list(answers), []

    def complete(self, *, model, system, prompt, max_tokens):
        self.prompts.append(prompt)
        return Reply(text=self.answers.pop(0), model=model, usage=Usage(1, 1))


def block(path: str, search: str, replace: str) -> str:
    return f"{path}\n<<<<<<< SEARCH\n{search}\n=======\n{replace}\n>>>>>>> REPLACE\n"


def test_an_answer_that_repeats_itself_after_the_change_is_read_up_to_there():
    start = "a.py\n<<<<<<< SEARCH\n    return x\n=======\n    check(x)\n    return x\n"
    for rest in ("=======\n    return x\n=======\n    return x\n====", "=======\n```\n", "======="):
        (edit,) = parse_edits(start + rest)
        assert edit.replace == "    check(x)\n    return x\n", rest
    assert parse_edits(start) == []  # cut off: nobody knows how it would have ended
    (edit,) = parse_edits("a.py\n<<<<<<< SEARCH\nold\n=======\n=======\nnew\n=======\nnew\n")
    assert edit.replace == "new\n"


def test_a_new_function_written_over_an_old_one_is_put_after_it(tmp_path):
    (tmp_path / "q.py").write_text("def report(x):\n    return x\n")
    new = "def word_error_rate(a, b):\n    return 0.0"
    answer = block("q.py", "def report(x):\n    return x", new)
    settings = Settings(root=tmp_path)
    done = propose("add word_error_rate(a, b)", ["q.py"], settings, Model(answer), ["q.py"], ["m"])
    assert done.error is None
    assert "def report" in done.changes[0].new and "def word_error_rate" in done.changes[0].new
    done = propose("replace report with word_error_rate(a, b)", ["q.py"], settings, Model(answer),
                   ["q.py"], ["m"])  # fmt: skip
    assert "def report" not in done.changes[0].new


def test_a_failed_attempt_is_told_which_name_is_missing(tmp_path):
    (tmp_path / "cart.py").write_text("class Cart:\n    def total(self):\n        return 1\n")
    same = block("cart.py", "        return 1", "        return 1")
    model = Model(same, same)
    propose("Add Cart.apply_discount(percent)", ["cart.py"], Settings(root=tmp_path), model,
            ["cart.py"], ["m"])  # fmt: skip
    assert "`apply_discount`, which you have not written" in model.prompts[1]


def test_a_named_parameter_has_to_appear(tmp_path):
    (tmp_path / "g.py").write_text("def greedy(a):\n    return a\n")
    turkish = "greedy isteğe bağlı bir seed parametresi alsın"
    assert new_names(turkish, tmp_path, ["g.py"]) == ["seed"]
    assert new_names("give greedy an optional seed argument", tmp_path, ["g.py"]) == ["seed"]
    assert new_names("add an optional parameter to greedy", tmp_path, ["g.py"]) == []


def test_a_wording_request_needs_a_change_of_words(tmp_path):
    old = "if n <= 0:\n    raise ValueError('Quantiy is wrong')\n"
    request = "Fix the typo in the error message"

    def found(new: str) -> list[str]:
        return doubts(request, tmp_path, [SimpleNamespace(path="a.py", old=old, new=new)], [])

    assert found(old.replace("<=", "<"))
    assert not found(old.replace("Quantiy", "Quantity"))
    assert not found(old.replace("n <=", "count <="))


def test_a_query_with_more_placeholders_than_values(tmp_path):
    def found(path: str, old: str, new: str) -> list[str]:
        return problems(tmp_path, [SimpleNamespace(path=path, old=old, new=new)], [path])

    php = '<?php\n$s = $db->prepare("DELETE FROM t WHERE id = ?");\n$s->bind_param("i", $id);\n'
    wider = php.replace("id = ?", "id = ? AND user = ?")
    assert "2 placeholders but gets 1" in found("a.php", php, wider)[0]
    assert found("a.php", php, wider.replace('"i", $id', '"ii", $id, $user')) == []
    assert found("a.php", wider, wider + "// note\n") == []  # it was like that before
    python = "db.execute('SELECT 1 FROM t WHERE a = ?', (a,))\n"
    assert found("a.py", python, python.replace("a = ?", "a = ? AND b = ?"))
    assert (
        found("a.py", python, python.replace("a = ?", "a = ? AND b = ?").replace("(a,)", "(a, b)"))
        == []
    )
