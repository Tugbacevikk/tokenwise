"""Runs a test with Node, Go or Java inside the project; exit 77 (skipped) when it is missing."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def need(*names: str) -> None:
    for name in names:
        if shutil.which(name) is None:
            print("SKIP: not installed:", name)
            sys.exit(77)


def node(script: str, module: bool = False) -> None:
    need("node")
    path = Path("unseen_check.mjs" if module else "unseen_check.cjs")
    start = (
        "import assert from 'node:assert/strict';\n"
        if module
        else "const assert = require('node:assert/strict');\n"
    )
    path.write_text(start + script, "utf-8")
    done = subprocess.run(["node", "--experimental-strip-types", str(path)])
    path.unlink()
    assert done.returncode == 0


def go(package: str, body: str) -> None:
    need("go")
    path = Path("unseen_check_test.go")
    path.write_text(
        f'package {package}\n\nimport "testing"\n\nfunc TestUnseen(t *testing.T) {{\n{body}}}\n',
        "utf-8",
    )
    # the project's own tests may need packages that are not installed
    away = [p for p in Path(".").glob("*_test.go") if p != path]
    for p in away:
        p.rename(p.with_suffix(".away"))
    done = subprocess.run(["go", "test", "-run", "TestUnseen", "."])
    path.unlink()
    for p in away:
        p.with_suffix(".away").rename(p)
    assert done.returncode == 0


def java(sources: str, body: str) -> None:
    """`body` runs in main() of a class in the package of commons-cli."""
    need("javac", "java")
    with tempfile.TemporaryDirectory() as tmp:
        test = Path(tmp) / "UnseenCheck.java"
        test.write_text(
            "package org.apache.commons.cli;\n\npublic class UnseenCheck {\n"
            "  static void check(boolean ok, String what) {\n"
            "    if (!ok) throw new AssertionError(what);\n  }\n"
            f"  public static void main(String[] args) throws Exception {{\n{body}  }}\n}}\n",
            "utf-8",
        )
        files = [str(p) for p in Path(sources).rglob("*.java")]
        built = subprocess.run(["javac", "-nowarn", "-d", tmp, *files, str(test)])
        assert built.returncode == 0
        run = ["java", "-cp", tmp, "org.apache.commons.cli.UnseenCheck"]
        assert subprocess.run(run).returncode == 0
