import shutil
import subprocess
import sys
from pathlib import Path

if shutil.which("go") is None:
    print("SKIP: not installed: go")
    sys.exit(77)

TEST = """package mux

import (
	"net/http"
	"testing"
)

func TestUnseenMethodSpaces(t *testing.T) {
	for _, name := range []string{"GET", " GET", "get ", " get "} {
		r := NewRouter()
		r.HandleFunc("/x", func(http.ResponseWriter, *http.Request) {}).Methods(name)
		get, _ := http.NewRequest("GET", "/x", nil)
		post, _ := http.NewRequest("POST", "/x", nil)
		if !r.Match(get, &RouteMatch{}) {
			t.Errorf("Methods(%q) does not match GET", name)
		}
		if m := (&RouteMatch{}); r.Match(post, m) && m.MatchErr == nil {
			t.Errorf("Methods(%q) matches POST", name)
		}
	}
}
"""
path = Path("unseen_check_test.go")
path.write_text(TEST, "utf-8")
done = subprocess.run(["go", "test", "-run", "TestUnseenMethodSpaces|TestMethods", "."])
path.unlink()
assert done.returncode == 0
