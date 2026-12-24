from _tools import go

go(
    "uuid",
    """
	a, b, c := New(), New(), New()
	ids := UUIDs{a, b}
	if !ids.Contains(a) || !ids.Contains(b) {
		t.Error("an id of the slice is not found")
	}
	if ids.Contains(c) || ids.Contains(Nil) || (UUIDs{}).Contains(a) || UUIDs(nil).Contains(Nil) {
		t.Error("an id is found that is not in the slice")
	}
""",
)
