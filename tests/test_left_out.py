"""An edit of a test or document that does not fit must not cost the change of the code."""

import pytest

from tokenwise.config import Settings
from tokenwise.editor import Edit, EditError, plan_code_first, propose
from tokenwise.llm import Reply, Usage


class Model:
    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)

    def complete(self, *, model, system, prompt, max_tokens):
        return Reply(text=self.answers.pop(0), model=model, usage=Usage(1, 1))


@pytest.fixture
def root(tmp_path):
    for path, text in {"src/a.js": "let a = 1;\n", "src/b.js": "let b = 1;\n",
                       "test/a.js": "check(a);\n", "README.md": "# A\n"}.items():  # fmt: skip
        (tmp_path / path).parent.mkdir(exist_ok=True)
        (tmp_path / path).write_text(text)
    return tmp_path


CODE = Edit("src/a.js", "let a = 1;\n", "let a = 2;\n")
TEST = Edit("test/a.js", "not there\n", "x\n")


def test_the_code_is_kept_and_the_test_named(root):
    fits = Edit("README.md", "# A\n", "# B\n")
    changes, left_out = plan_code_first(root, [CODE, TEST, fits], "make a two")
    assert [c.path for c in changes] == ["src/a.js", "README.md"] and left_out == ["test/a.js"]


@pytest.mark.parametrize(
    ("edits", "request_text"),
    [
        ([CODE, TEST], "make a two and add a test"),
        ([TEST], "make a two"),
        ([CODE, Edit("src/b.js", "not there\n", "x\n"), TEST], "make a two"),
        ([Edit("src/a.js", "let a = 1;\n", "let a = 1;\n"), TEST], "make a two"),
        ([Edit("src/a.js", "let a = 1;\n", "let a = 1;\n"), TEST,
          Edit("README.md", "# A\n", "# B\n")], "make a two"),
    ],
)  # fmt: skip
def test_nothing_is_left_out_when_it_matters(root, edits, request_text):
    with pytest.raises(EditError):
        plan_code_first(root, edits, request_text)


def test_the_user_is_told(root):
    answer = "".join(
        f"{e.path}\n<<<<<<< SEARCH\n{e.search}=======\n{e.replace}>>>>>>> REPLACE\n"
        for e in (CODE, TEST)
    )
    files = ["src/a.js", "test/a.js"]
    done = propose("make a two", files, Settings(root=root), Model(answer), files, ["m"])
    assert done.error is None and done.left_out == ["test/a.js"]
