"""Puts the JSON files of several `tokenwise benchmark-models` runs together.

python benchmark/merge_models.py <folder with *.json> <model,model,...>     # prints Markdown
"""

import json
import sys
from pathlib import Path

from tokenwise.matrix import matrix_markdown, merge

parts = [json.loads(p.read_text("utf-8")) for p in sorted(Path(sys.argv[1]).rglob("*.json"))]
print(matrix_markdown(merge(parts), sys.argv[2].split(",")))
