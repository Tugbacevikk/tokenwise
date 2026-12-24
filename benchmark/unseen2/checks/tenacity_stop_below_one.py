import os
import sys

sys.path.insert(0, os.path.join(os.getcwd(), "."))
from tenacity import RetryError, Retrying, stop_after_attempt

for bad in (0, -1, -5):
    try:
        stop_after_attempt(bad)
    except ValueError:
        pass
    else:
        raise AssertionError(f"stop_after_attempt({bad}) is accepted")

for tries in (1, 3):
    calls = []

    def fail(calls=calls):
        calls.append(1)
        raise OSError

    try:
        Retrying(stop=stop_after_attempt(tries))(fail)
    except RetryError:
        pass
    assert len(calls) == tries
