"""Runs a module of the project with Node; exit 77 (skipped) when Node is not installed."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def run(source: str, name: str, script: str) -> None:
    if shutil.which("node") is None:
        print("SKIP: not installed: node")
        sys.exit(77)
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(source, Path(tmp) / name)
        test = Path(tmp) / "test.mjs"
        test.write_text("import assert from 'node:assert/strict';\n" + script, "utf-8")
        node = ["node", "--experimental-strip-types", str(test)]
        assert subprocess.run(node).returncode == 0
