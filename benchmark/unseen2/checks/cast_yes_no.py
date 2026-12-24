from _tools import go

go(
    "cast",
    """
	for in, want := range map[string]bool{
		"yes": true, "on": true, "YES": true, "On": true, "no": false, "off": false, "NO": false,
		"Off": false, "true": true, "false": false, "1": true, "0": false, "T": true,
	} {
		if got, err := ToBoolE(in); err != nil || got != want {
			t.Errorf("ToBoolE(%q) = %v, %v", in, got, err)
		}
	}
	for _, in := range []string{"", "maybe", "yess", "offf"} {
		if _, err := ToBoolE(in); err == nil {
			t.Errorf("ToBoolE(%q) is accepted", in)
		}
	}
""",
)
