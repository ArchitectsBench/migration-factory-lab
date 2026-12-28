"""Checks a grader's table: every line is pass or fail, and every quoted piece of evidence is word for word in the plan.

Run:  python3 -I checks/verify_grade.py <grade.json> <plan.md> <plan.json>
"""
import json, re, sys
from pathlib import Path

grade = json.loads(Path(sys.argv[1]).read_text())
plan = " ".join(Path(p).read_text() for p in sys.argv[2:])
squash = lambda t: re.sub(r"\s+", " ", t).strip()
flat = squash(plan)
points = grade["points"]
print("lines:", len(points), "| numbers:", [p["n"] for p in points] == list(range(1, len(points) + 1)))
bad = 0
for p in points:
    assert p["verdict"] in ("pass", "fail"), p
    quotes = p.get("evidence", [])
    missing = [q for q in quotes if squash(q) not in flat]
    if p["verdict"] == "pass" and not quotes:
        print(f"  point {p['n']}: pass with no quote"); bad += 1
    for q in missing:
        print(f"  point {p['n']}: quote NOT found word for word: {q[:90]!r}"); bad += 1
print("pass:", sum(p["verdict"] == "pass" for p in points), "fail:", sum(p["verdict"] == "fail" for p in points),
      "| quotes checked:", sum(len(p.get("evidence", [])) for p in points), "| problems:", bad)
