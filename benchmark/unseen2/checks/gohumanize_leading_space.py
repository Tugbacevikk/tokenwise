from _tools import go

go(
    "humanize",
    """
	for in, want := range map[string]uint64{
		" 42 MB": 42000000, "   1,024 ": 1024, "42 MB": 42000000, "42mib": 44040192, " 1.5 kB ": 1500,
	} {
		if got, err := ParseBytes(in); err != nil || got != want {
			t.Errorf("ParseBytes(%q) = %d, %v", in, got, err)
		}
	}
	for _, in := range []string{"", " ", " MB", "4 2 MB"} {
		if got, err := ParseBytes(in); err == nil {
			t.Errorf("ParseBytes(%q) = %d", in, got)
		}
	}
""",
)
