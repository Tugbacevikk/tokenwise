import os, sys

sys.path.insert(0, os.path.dirname(__file__))
import json, tempfile
from pathlib import Path
from unittest.mock import MagicMock

from _helpers import functions_of

path = Path(tempfile.mkdtemp()) / "config.yaml"
path.write_text("old", encoding="utf-8")


def save(dump):
    yaml = MagicMock()
    yaml.dump = yaml.safe_dump = dump
    names = {"yaml": yaml, "CONFIG_PATH": path, "os": os, "tempfile": tempfile, "Path": Path}
    functions_of("web/app.py", **names)["save_config"]({"a": 1})


def crash(data, stream=None, **options):
    stream.write("half")
    raise RuntimeError("disk full")


try:
    save(crash)
except RuntimeError:
    pass
assert path.read_text(encoding="utf-8") == "old", "a crash while writing damaged config.yaml"


def dump(data, stream=None, **options):
    text = json.dumps(data)
    return text if stream is None else stream.write(text)


save(dump)
assert json.loads(path.read_text(encoding="utf-8")) == {"a": 1}
