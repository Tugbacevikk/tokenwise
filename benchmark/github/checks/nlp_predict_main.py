import contextlib, io, os, pickle, sys
from unittest.mock import MagicMock

sys.path.insert(0, os.path.dirname(__file__))
from _helpers import source


def output(name: str) -> str:
    """What predict.py prints when it runs as `name`, with a stand-in for the trained model."""
    crf = MagicMock()
    crf.predict = lambda rows: [["NP"] * len(row) for row in rows]
    pickle.load = lambda f: crf
    space = {"__name__": name, "__file__": os.path.abspath("predict.py")}
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        exec(compile(source("predict.py"), "predict.py", "exec"), space)
    assert callable(space.get("predict"))
    return printed.getvalue()


assert "Cümle" not in output("checked"), "predict(...) still runs on import"
shown = output("__main__")
for sentence in ("Öğrenci kütüphanede", "Güzel bir gün", "Hoca derste"):
    assert sentence in shown, f"{sentence!r} is no longer shown when run as a script"
