import importlib.util

spec = importlib.util.spec_from_file_location("lists", "src/humanize/lists.py")
lists = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lists)
f = lists.natural_list

assert f(["a", "b", "c"]) == "a, b and c", "the default must not change"
assert f(["a", "b", "c"], oxford_comma=False) == "a, b and c"
assert f(["a", "b", "c"], oxford_comma=True) == "a, b, and c"
assert f(["a", "b", "c", "d"], oxford_comma=True) == "a, b, c, and d"
assert f(["a", "b"], oxford_comma=True) == "a and b"
assert f(["a"], oxford_comma=True) == "a" and f([], oxford_comma=True) == ""
