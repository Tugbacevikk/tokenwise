"""Changes that apply but do nothing, or leave out what the request names."""

from types import SimpleNamespace

import pytest

from tokenwise import syntax
from tokenwise.config import Settings
from tokenwise.editor import parse_edits, propose
from tokenwise.effect import doubts, new_names
from tokenwise.guard import problems
from tokenwise.llm import ContextTooLongError

OLD = 'import os\n\n\ndef split(data, size=4):\n    """Splits."""\n    return data[:size]\n'


def edit(path, old, new):
    return f"{path}\n<<<<<<< SEARCH\n{old}\n=======\n{new}\n>>>>>>> REPLACE"


@pytest.fixture
def root(tmp_path):
    (tmp_path / "a.py").write_text(OLD)
    return tmp_path


def doubt(root, request, new):
    change = SimpleNamespace(path="a.py", old=OLD, new=new)
    return doubts(request, root, [change], ["a.py"])


def test_a_change_that_does_not_run_differently_is_doubted(root):
    request = "split boş veri için boş liste dönsün"
    for new in (OLD.replace("import os", "import os\nimport random"),
                OLD.replace("size=4)", "size=4) -> list"), OLD.replace("Splits.", "Böler.")):  # fmt: skip
        assert "before" in doubt(root, request, new)[0]
    assert not doubt(root, request, OLD.replace("data[:size]", "data[:size] or []"))
    assert not doubt(root, "split için docstring yaz", OLD.replace("Splits.", "Böler."))


def test_a_new_name_from_the_request_must_be_written(root):
    files = ["a.py"]
    assert new_names("split'e max_size ekle, size 0 ise ValueError fırlat", root, files) == [
        "max_size",
        "ValueError",
    ]
    assert new_names("split(data) daha hızlı olsun, bkz. a/b_c.py", root, files) == []
    new = OLD.replace("data[:size]", "data[:max(1, size)]")
    assert "`ValueError`" in doubt(root, "size 0 ise ValueError fırlat", new)[0]


def test_doubtful_edit_escalates_but_is_kept_when_nobody_does_better(root, fake):
    useless = edit("a.py", "import os", "import os\nimport random")
    good = edit("a.py", "    return data[:size]", "    return data[:size] or []")
    settings, files = Settings(root=root), ["a.py"]
    done = propose("boş liste dönsün", files, settings, fake(useless, useless, good), files,
                   ["small", "big"])  # fmt: skip
    assert done.model == "big" and "or []" in done.changes[0].new
    done = propose("boş liste dönsün", files, settings, fake(*[useless] * 4), files,
                   ["small", "big"])  # fmt: skip
    assert done.error is None and "import random" in done.changes[0].new


def test_removing_a_method_others_call_is_a_problem(tmp_path):
    old = "class Cart:\n    def total(self):\n        return 1\n\n    def spare(self):\n        pass\n"
    (tmp_path / "cart.py").write_text(old)
    (tmp_path / "order.py").write_text("def place(cart):\n    return cart.total()\n")
    files = ["cart.py", "order.py"]
    new = old.replace("def total(self):\n        return 1", "def off(self):\n        return 2")
    (found,) = problems(tmp_path, [SimpleNamespace(path="cart.py", old=old, new=new)], files)
    assert "`Cart.total`" in found and "order.py" in found
    unused = old.replace("\n    def spare(self):\n        pass\n", "")
    assert not problems(tmp_path, [SimpleNamespace(path="cart.py", old=old, new=unused)], files)


def test_a_new_file_is_created_even_with_made_up_search_lines(root, fake):
    reply = edit(
        "money.py", "# This file is intentionally left blank.", "def price():\n    return 1"
    )
    llm = fake(reply)
    done = propose("Add money.py with price()", ["money.py"], Settings(root=root), llm, ["a.py"],
                   ["small"])  # fmt: skip
    assert done.changes[0].old is None and done.changes[0].new.startswith("def price")
    assert llm.calls[0]["prompt"].endswith("money.py\n<<<<<<< SEARCH\n=======")


def test_a_file_too_large_to_add_is_taken_back(root, fake):
    (root / "big.py").write_text("x = 1\n" * 50)
    good = edit("a.py", "    return data[:size]", "    return data[:size] or []")
    inner = fake("NEED_FILES: big.py", "NEED_FILES: big.py", good)

    class Limited:
        def complete(self, **call):
            if "x = 1" in call["prompt"]:
                raise ContextTooLongError("too long")
            return inner.complete(**call)

    done = propose("boş liste dönsün", ["a.py"], Settings(root=root), Limited(),
                   ["a.py", "big.py"], ["small", "big"])  # fmt: skip
    assert done.changes and done.files_sent == ["a.py"]


def test_a_whole_file_inside_a_block_is_understood(root, fake):
    changed = OLD.replace("data[:size]", "data[:size] or []")
    settings, files = Settings(root=root), ["a.py"]
    replies = [
        f"a.py\n<<<<<<< SEARCH\n{changed}",
        f"a.py\n<<<<<<< SEARCH\n{changed}>>>>>>> REPLACE\n",
        f"a.py\n<<<<<<< SEARCH\n=======\n{changed}>>>>>>> REPLACE",
    ]
    for reply in replies:
        done = propose("boş liste dönsün", files, settings, fake(reply), files, ["small"])
        assert [c.new for c in done.changes] == [changed], reply
    cut = f"a.py\n<<<<<<< SEARCH\n{OLD.splitlines()[0]}\n"  # stopped after the first line
    done = propose("boş liste dönsün", files, settings, fake(cut, cut), files, ["small"])
    assert not done.changes


def test_a_doubled_divider_is_not_code():
    twice = "a.py\n<<<<<<< SEARCH\nx = 1\n=======\nx = 2\n=======\n"
    assert parse_edits(twice + ">>>>>>> REPLACE")[0].replace == "x = 2\n"
    assert parse_edits(twice + "x = 2\n>>>>>>> REPLACE")[0].replace == "x = 2\n"
    heading = "a.rst\n<<<<<<< SEARCH\nTitle\n=====\n=======\nNew\n=======\n>>>>>>> REPLACE"
    assert parse_edits(heading)  # only read, never raises


def change(path, old, new):
    return SimpleNamespace(path=path, old=old, new=new)


def test_markers_lost_files_and_broken_syntax_are_problems(tmp_path):
    long = "".join(f"const a{n} = {n};\n" for n in range(40))

    def found(old, new, request="add a check", path="a.js"):
        return problems(tmp_path, [change(path, old, new)], [path], request)

    assert "marker" in found(long, long + "=======\n")[0]
    assert "removes" in found(long, "const a0 = 0;\n")[0]
    assert not found(long, "const a0 = 0;\n", "remove the constants we do not use")
    if syntax.available(syntax.JAVASCRIPT):
        assert "line 41" in found(long, long + "if (a1 { }\n")[0]
        assert not found(long, long + "if (a1) { }\n")


def test_an_attribute_the_class_never_sets_is_a_problem(tmp_path):
    old = "class Cart:\n    def total(self):\n        return 1\n"
    new = old.replace("return 1", "return 1 - self.discount")

    def found(text, before=old):
        return problems(tmp_path, [change("c.py", before, text)], ["c.py"])

    assert "`self.discount`" in found(new)[0]
    assert not found(new + "\n    def off(self, d):\n        self.discount = d\n")
    assert not found(new.replace("class Cart:", "class Cart(Base):"))
    assert not found(new.replace("class Cart:", "class Cart:\n    discount = 0\n"))


def test_a_block_closed_with_the_divider_is_complete_but_a_cut_one_is_not():
    block = "a.py\n<<<<<<< SEARCH\nx = 1\n=======\nx = 2\n"
    for end in ("=======", "=======\n", "=======\n```\n"):
        assert [e.replace for e in parse_edits(block + end)] == ["x = 2\n"], end
    assert parse_edits(block) == []
    assert parse_edits("a.py\n<<<<<<< SEARCH\nx = 1\n=======\n") == []
