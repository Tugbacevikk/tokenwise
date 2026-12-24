import os
import sys

sys.path.insert(0, os.getcwd())
from boltons.strutils import a10n

for word in ("", "a", "ab", "cat"):
    assert a10n(word) == word, a10n(word)
assert a10n("cats") == "c2s"
assert a10n("internationalization") == "i18n"
