"""Shared by the check scripts. They run inside a copy of the project (cwd = its root)."""

import ast
import builtins
import importlib
import importlib.util
import shutil
import sys
from pathlib import Path
from unittest.mock import MagicMock


def use_src(path: str = "src") -> None:
    sys.path.insert(0, str(Path.cwd() / path))
    sys.path.insert(0, str(Path.cwd()))


def stub_missing(*names: str) -> None:
    """Third-party packages the checked code imports but the check never exercises."""
    for name in names:
        try:
            importlib.import_module(name)
        except Exception:
            parts = name.split(".")
            for i in range(1, len(parts) + 1):
                sys.modules.setdefault(".".join(parts[:i]), MagicMock())


def load_file(path: str, name: str = "checked"):
    spec = importlib.util.spec_from_file_location(name, Path.cwd() / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def source(path: str) -> str:
    return (Path.cwd() / path).read_text(encoding="utf-8")


def raises(error, fn, *args, **kwargs) -> bool:
    try:
        fn(*args, **kwargs)
    except error:
        return True
    return False


def require(*tools: str) -> None:
    """Skips the check (exit 77, not a failure) when a tool it needs is not installed."""
    missing = [t for t in tools if shutil.which(t) is None]
    if missing:
        print(f"SKIP: not installed: {', '.join(missing)}")
        sys.exit(77)


def functions_of(path: str, **given) -> dict:
    """The file's functions (without decorators) and simple constants, runnable without its
    imports or server: every other name is a MagicMock, except the ones in `given`."""
    tree = ast.parse(source(path))
    body = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            node.decorator_list = []
            node.returns = None
            for arg in ast.walk(node.args):
                if isinstance(arg, ast.arg):
                    arg.annotation = None
            body.append(node)
        elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            body.append(node)
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    space = {n: MagicMock(name=n) for n in names if not hasattr(builtins, n)}
    space.update(given)
    exec(compile(ast.Module(body, []), path, "exec"), space)
    space.update(given)
    return space
