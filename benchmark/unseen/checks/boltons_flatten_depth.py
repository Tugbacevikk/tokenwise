import os
import sys

sys.path.insert(0, os.getcwd())
from boltons.iterutils import flatten, flatten_iter

nested = [1, [2, [3, [4, "five"]]]]
assert flatten(nested) == [1, 2, 3, 4, "five"]
assert flatten(nested, max_depth=None) == [1, 2, 3, 4, "five"]
assert flatten(nested, max_depth=0) == nested
assert flatten(nested, max_depth=1) == [1, 2, [3, [4, "five"]]]
assert flatten(nested, max_depth=2) == [1, 2, 3, [4, "five"]]
assert list(flatten_iter(nested, max_depth=1)) == [1, 2, [3, [4, "five"]]]
