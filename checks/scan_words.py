"""Keyword scan: fails if any word from a block list appears anywhere in this folder.

The block list is kept OUTSIDE this folder, on purpose, so the words themselves never sit here.
One word or phrase per line; lines starting with # are ignored; matching ignores case.

Run from the lab folder:  python3 -I checks/scan_words.py /path/to/blocklist.txt
"""
import os
import re
import sys
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".venv", "__pycache__", ".git"}
SKIP_FILES = {"uv.lock"}


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    words = [w.strip().lower() for w in Path(argv[1]).read_text(encoding="utf-8").splitlines()
             if w.strip() and not w.startswith("#")]
    patterns = [(w, re.compile(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])")) for w in words]
    hits, scanned = [], 0
    for root, dirs, files in os.walk(LAB):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if name in SKIP_FILES:
                continue
            path = Path(root) / name
            rel = str(path.relative_to(LAB))
            try:
                text = path.read_text(encoding="utf-8").lower()
            except (UnicodeDecodeError, OSError):
                text = ""
            scanned += 1
            for word, pattern in patterns:
                if pattern.search(text) or pattern.search(rel.lower()):
                    hits.append((rel, word))
    print(f"{scanned} files scanned against {len(words)} blocked words")
    for rel, _ in sorted(set(hits)):
        print("  BLOCKED WORD FOUND in", rel)          # the word itself is not printed
    print("clean" if not hits else f"{len(set(hits))} hit(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
