"""Ranking files by a request's words, and the map of a project too large for more than paths."""

from tokenwise.config import Settings
from tokenwise.relevance import ranked_files, words
from tokenwise.repo_map import estimate_tokens, fit_map, list_source_files


def test_words_split_code_names_and_ignore_filler():
    assert words("getUserNames() for HTTPServer") == ["get", "user", "nam", "http", "serv"]


def test_files_are_ranked_by_path_and_defined_names():
    files = [
        ("shop/cart.py", ("class Cart", "  def total(self)")),
        ("shop/discount.py", ("def apply(cart)",)),
        ("web/session.py", ("def refresh_token(user)",)),
    ]
    assert ranked_files("refresh the session token", files) == ["web/session.py"]
    assert ranked_files("discount in the cart", files)[0] in ("shop/discount.py", "shop/cart.py")
    assert ranked_files("hiçbiri", files) == []


def test_large_projects_show_the_likely_files_in_detail(tmp_path):
    for n in range(300):
        folder = tmp_path / f"package{n % 10}" / "inner"
        folder.mkdir(parents=True, exist_ok=True)
        names = "\n".join(f"def helper_{n}_{k}():\n    pass" for k in range(5))
        (folder / f"module_number_{n}.py").write_text(names)
    (tmp_path / "billing").mkdir()
    (tmp_path / "billing" / "invoice.py").write_text(
        "class Invoice:\n    def void(self):\n        pass\n"
    )
    settings = Settings(root=tmp_path, map_max_tokens=600)
    files = list_source_files(settings)
    plain, level = fit_map(settings, files)
    assert level == "paths only" and "class Invoice" not in plain
    text, level = fit_map(settings, files, "void an invoice twice should fail")
    assert "likely" in level and "class Invoice" in text and "package3/" in text
    assert estimate_tokens(text) <= 600
