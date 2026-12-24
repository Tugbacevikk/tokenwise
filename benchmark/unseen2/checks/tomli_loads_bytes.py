import os
import sys

sys.path.insert(0, os.path.join(os.getcwd(), "src"))
import tomli

assert tomli.loads('a = "ş"\r\nb = 2') == {"a": "ş", "b": 2}
assert tomli.loads('a = "ş"\r\nb = 2'.encode()) == {"a": "ş", "b": 2}
assert tomli.loads(b"") == {}
assert tomli.loads(b"x = 1.5", parse_float=str) == {"x": "1.5"}
for bad in (5, None, ["a = 1"]):
    try:
        tomli.loads(bad)
    except TypeError:
        pass
    else:
        raise AssertionError(f"{bad!r} is accepted")
