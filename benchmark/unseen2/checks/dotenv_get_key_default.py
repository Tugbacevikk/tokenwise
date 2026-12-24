import os
import sys

sys.path.insert(0, os.path.join(os.getcwd(), "src"))
import tempfile
from pathlib import Path

from dotenv import get_key

with tempfile.TemporaryDirectory() as tmp:
    env = Path(tmp) / ".env"
    env.write_text("A=1\nEMPTY=\n", "utf-8")
    assert get_key(env, "A") == "1"
    assert get_key(env, "A", default="x") == "1"
    assert get_key(env, "EMPTY", default="x") == ""
    assert get_key(env, "B", default="x") == "x"
    assert get_key(env, "B") is None
    env.write_bytes("Ş=ğ\n".encode("iso-8859-9"))
    assert get_key(env, "Ş", "iso-8859-9") == "ğ"  # encoding stays the third argument
