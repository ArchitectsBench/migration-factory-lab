"""Checks the plan data an agent wrote against the inventory. Plain code, no AI.

This is what makes "nothing can be skipped silently" more than a request: every tool the reader found must
have exactly one entry in the plan, and every value typed in by hand must have one too. The check looks at
shape and coverage only. It does not judge whether the plan is right; that is for the person who approves it.

The plan is text written by a model from uploaded files, so nothing about it is trusted: wrong types, odd
characters and deep nesting are reported as problems, never raised as errors.
"""
from __future__ import annotations

import json

DECISIONS = {"convert", "drop", "not_logic", "switched_off"}
TREATMENTS = {"run_parameter", "constant", "reference_data", "one_off_patch", "not_carried_over"}
# section -> the fields every entry must have as text that is not empty
SECTIONS = {
    "chain": ("workflow",),
    "rules": ("id", "rule", "workflow"),
    "traps": ("id", "what", "risk", "proposal", "test"),
    "bigquery_changes": ("topic", "today", "on_bigquery"),
    "typed_values": ("workflow", "meaning", "treatment"),
    "tests": ("id", "checks"),
    "open_questions": ("question",),
    "tool_coverage": ("workflow", "decision", "goes_to"),
}
MUST_HAVE_ENTRIES = ("chain", "rules", "tests", "tool_coverage")
MAX_PROBLEMS = 40
MAX_BYTES = 500_000


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _number(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and abs(value) < 10**9


def _no_constants(name: str):
    raise ValueError(f"{name} is not allowed in the plan data")


def check_plan(plan_text: str, inventory: dict) -> dict:
    """Returns {"ok": bool, "problems": [...], "counts": {...}}. Problems are plain sentences. Never raises."""
    try:
        return _check(plan_text, inventory)
    except RecursionError:
        return {"ok": False, "problems": ["plan.json is nested too deeply to read."], "counts": {}}
    except Exception as err:
        return {"ok": False, "counts": {},
                "problems": [f"plan.json could not be checked ({type(err).__name__}). Keep to the shape in the skill."]}


def _check(plan_text: str, inventory: dict) -> dict:
    fail = lambda why: {"ok": False, "problems": [why], "counts": {}}
    if len(plan_text.encode("utf-8", errors="replace")) > MAX_BYTES:
        return fail(f"plan.json is larger than {MAX_BYTES // 1000} KB.")
    try:
        plan = json.loads(plan_text, parse_constant=_no_constants)
        json.dumps(plan, ensure_ascii=False).encode("utf-8")           # refuses characters that cannot be stored
    except json.JSONDecodeError as err:
        return fail(f"plan.json is not valid JSON: {err.msg} at line {err.lineno}.")
    except (ValueError, UnicodeError) as err:
        return fail(f"plan.json holds a value that cannot be stored ({type(err).__name__}).")
    if not isinstance(plan, dict):
        return fail("plan.json must be one JSON object.")

    problems: list[str] = []
    for key in ("process", "summary"):
        if not _text(plan.get(key)):
            problems.append(f'"{key}" is missing or empty.')
    if not isinstance(plan.get("done_by_hand"), list) or any(not _text(x) for x in plan.get("done_by_hand") or []):
        problems.append('"done_by_hand" must be a list of sentences (it may be empty).')

    rows: dict[str, list[dict]] = {}
    for key, needed in SECTIONS.items():
        value = plan.get(key)
        if not isinstance(value, list):
            problems.append(f'"{key}" is missing or is not a list.')
            rows[key] = []
            continue
        if key in MUST_HAVE_ENTRIES and not value:
            problems.append(f'"{key}" has no entries.')
        rows[key] = [r for r in value if isinstance(r, dict)]
        if len(rows[key]) != len(value):
            problems.append(f'"{key}": every entry must be an object with the fields named in the skill.')
        for n, row in enumerate(rows[key], 1):
            missing = [f for f in needed if not _text(row.get(f))]
            if missing:
                problems.append(f'{key}: entry {n} has no text in {", ".join(missing)}.')

    combine = plan.get("combine")
    models = combine.get("models") if isinstance(combine, dict) else None
    if not isinstance(combine, dict) or not _text(combine.get("proposal")):
        problems.append('"combine" is missing, or has no "proposal".')
    if not isinstance(models, list) or not models or any(
            not isinstance(m, dict) or not _text(m.get("name")) or not _text(m.get("does")) for m in models):
        problems.append('"combine.models" must list at least one model, each with "name" and "does".')

    def key_of(row: dict):
        workflow, tool_id = row.get("workflow"), row.get("tool_id")
        return (workflow, tool_id) if isinstance(workflow, str) and _number(tool_id) else None

    # Every tool exactly once.
    expected = {(w["name"], t["tool_id"]) for w in inventory["workflows"] for t in w["tools"]}
    seen: dict[tuple, int] = {}
    for row in rows["tool_coverage"]:
        key = key_of(row)
        if key is None:
            problems.append("tool_coverage: an entry has no workflow name or no tool number (a number, not text).")
            continue
        seen[key] = seen.get(key, 0) + 1
        if not isinstance(row.get("decision"), str) or row["decision"] not in DECISIONS:
            problems.append(f"tool_coverage: {key[0]} tool {key[1]} has a decision that is not one of {sorted(DECISIONS)}.")
    for name, tool_id in sorted(expected - set(seen)):
        problems.append(f"tool_coverage: {name} tool {tool_id} is in the inventory but not in the plan.")
    for name, tool_id in sorted(set(seen) - expected):
        problems.append(f"tool_coverage: {name[:60]} tool {tool_id} is in the plan but not in the inventory.")
    for (name, tool_id), n in sorted(seen.items()):
        if n > 1 and (name, tool_id) in expected:
            problems.append(f"tool_coverage: {name} tool {tool_id} appears {n} times; once is needed.")

    # Every hand-typed value.
    typed_expected = {(v["workflow"], v["tool_id"]) for v in inventory.get("typed_values", [])}
    typed_seen = set()
    for row in rows["typed_values"]:
        key = key_of(row)
        if key is None:
            problems.append("typed_values: an entry has no workflow name or no tool number (a number, not text).")
            continue
        typed_seen.add(key)
        if not isinstance(row.get("treatment"), str) or row["treatment"] not in TREATMENTS:
            problems.append(f"typed_values: {key[0][:60]} tool {key[1]} has a treatment that is not one of {sorted(TREATMENTS)}.")
    for name, tool_id in sorted(typed_expected - typed_seen):
        problems.append(f"typed_values: the values typed into {name} tool {tool_id} are not in the plan.")

    # Ids, and tests that point at rules and traps that exist.
    ids: set[str] = set()
    for key in ("rules", "traps", "tests"):
        for row in rows[key]:
            if _text(row.get("id")):
                if row["id"] in ids:
                    problems.append(f'{key}: the id "{row["id"][:20]}" is used twice.')
                ids.add(row["id"])
    covered: set[str] = set()
    for row in rows["tests"]:
        covers = row.get("covers")
        if not isinstance(covers, list) or any(not _text(c) for c in covers):      # a general test may cover none
            problems.append(f'tests: {str(row.get("id"))[:20]} needs "covers": a list of rule and trap ids.')
            continue
        for target in covers:
            covered.add(target)
            if target not in ids:
                problems.append(f'tests: {str(row.get("id"))[:20]} covers "{target[:20]}", which is not a rule or trap in the plan.')
    for key in ("rules", "traps"):
        for row in rows[key]:
            if _text(row.get("id")) and row["id"] not in covered:
                problems.append(f'{key}: {row["id"][:20]} is not covered by any test.')

    counts = {key: len(value) for key, value in rows.items()}
    counts["models"] = len(models) if isinstance(models, list) else 0
    counts["tools_in_inventory"] = len(expected)
    extra = len(problems) - MAX_PROBLEMS
    if extra > 0:
        problems = problems[:MAX_PROBLEMS] + [f"... and {extra} more."]
    return {"ok": not problems, "problems": problems, "counts": counts}
