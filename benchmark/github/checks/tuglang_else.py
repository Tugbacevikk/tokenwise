import os, shutil, subprocess, tempfile
import sys

sys.path.insert(0, os.path.dirname(__file__))
from _helpers import require

require("javac", "java")

out = tempfile.mkdtemp()
assert subprocess.run(["javac", "-d", out, "TuglangLexer.java"]).returncode == 0
probe = os.path.join(out, "Probe.java")
with open(probe, "w") as f:
    f.write(
        "public class Probe { public static void main(String[] a) {"
        ' for (String word : new String[] {"degilse", "eger", "x"})'
        ' System.out.print(TuglangLexer.tokenize(word).get(0).tip + " "); } }'
    )
assert subprocess.run(["javac", "-cp", out, "-d", out, probe]).returncode == 0
r = subprocess.run(["java", "-cp", out, "Probe"], capture_output=True, text=True)
kinds = r.stdout.split()
assert kinds[:2] == ["ANAHTAR_KELIME"] * 2 and kinds[2] != "ANAHTAR_KELIME", r.stdout
shutil.rmtree(out)
