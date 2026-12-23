import os
import sys

sys.path.insert(0, os.getcwd())
from slugify import slugify

for algorithm in ("legacy", "modern"):
    for length in (-1, -10):
        try:
            slugify("hello world", max_length=length, algorithm=algorithm)
        except ValueError:
            continue
        raise AssertionError((algorithm, length))
    assert slugify("hello world", max_length=5, algorithm=algorithm) == "hello"
    assert slugify("hello world", max_length=0, algorithm=algorithm) == "hello-world"
    assert slugify("hello world", algorithm=algorithm) == "hello-world"
