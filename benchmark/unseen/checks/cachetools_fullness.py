import os
import sys

sys.path.insert(0, os.path.join(os.getcwd(), "src"))
from cachetools import Cache, LRUCache

cache = LRUCache(maxsize=4)
assert cache.fullness == 0
cache["a"] = cache["b"] = 1
cache["c"] = 1
assert cache.fullness == 0.75
assert Cache(maxsize=0).fullness == 0.0
sized = Cache(maxsize=10, getsizeof=len)
sized["x"] = "abcde"
assert sized.fullness == 0.5
try:
    cache.fullness = 1
except AttributeError:
    pass
else:
    raise AssertionError("fullness can be written")
