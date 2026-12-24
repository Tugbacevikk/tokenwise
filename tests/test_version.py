"""The version is written in two places; a release must not say two things."""

import tomllib
from pathlib import Path

from tokenwise import __version__

ROOT = Path(__file__).parent.parent


def test_the_package_the_command_and_the_changelog_agree():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
    assert project["version"] == __version__
    changelog = (ROOT / "CHANGELOG.md").read_text("utf-8")
    assert changelog.split("\n## ")[1].startswith(f"{__version__} — ")
