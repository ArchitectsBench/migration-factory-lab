"""Step 6 of the factory, the comparison: the rows the converted code made against the expected rows.

Plain code, no AI. Every row and every column is compared. Two results come out of one comparison:

  for the agent   counts and column names only. Never a value from the expected output, never a key of an
                  expected row. The brief's rule: "the agent gets counts and which columns differ, never
                  the expected rows".
  for the owner   the same, plus a few example keys and values. This part is kept in the lab's own record,
                  which no agent can reach, and is shown on the page.

How values are compared: as text. A missing value (NULL) and an empty text count as the same, because
today's outputs are files, where the two cannot be told apart. Nothing is trimmed and nothing is rounded.
The order of rows is not compared: a table has none.
"""
from __future__ import annotations

import csv
import io
import re
from collections import Counter

MAX_ROWS = 200_000
MAX_COLUMNS = 300
EXAMPLES = 10
# Column names are told to the agent when they are missing, extra or differ. So a header line must hold
# names and nothing else: a file without a header line would otherwise leak its first row of values.
COLUMN_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")


class NotATable(Exception):
    """The text is not a table this lab can compare. The message is plain and shown to a person."""


def parse_csv(text: str, strict_header: bool = False) -> tuple[list[str], list[list[str]]]:
    """A comma-separated file with one header line. Strict: every row as wide as the header."""
    try:
        rows = list(csv.reader(io.StringIO(text.removeprefix("\ufeff"), newline="")))
    except csv.Error as err:
        raise NotATable(f"not readable as a comma-separated file ({err})") from None
    rows = [r for r in rows if r]                                  # blank lines at the end of a file
    if not rows:
        raise NotATable("the file is empty")
    header, body = rows[0], rows[1:]
    if len(header) > MAX_COLUMNS or len(body) > MAX_ROWS:
        raise NotATable(f"larger than {MAX_COLUMNS} columns or {MAX_ROWS} rows")
    if any(not name.strip() for name in header) or len(set(header)) != len(header):
        raise NotATable("the first line must name every column, each name once")
    if strict_header and any(not COLUMN_NAME.fullmatch(name) for name in header):
        raise NotATable("the first line must hold column names (letters, digits and underscores, starting with "
                        "a letter). It looks like a row of values, or the file has no header line")
    for number, row in enumerate(body, start=2):
        if len(row) != len(header):
            raise NotATable(f"line {number} has {len(row)} values, the header has {len(header)}")
    return header, body


def as_text(value) -> str:
    """One cell as text. NULL becomes empty text; see the note on top."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def compare(expected_columns: list[str], expected_rows: list[list], actual_columns: list[str],
            actual_rows: list[list], key: list[str] | None = None) -> tuple[dict, dict]:
    """Returns (for_agent, for_owner). for_agent["ok"] is the verdict."""
    expected_rows = [[as_text(v) for v in row] for row in expected_rows]
    actual_rows = [[as_text(v) for v in row] for row in actual_rows]
    missing_columns = [c for c in expected_columns if c not in actual_columns]
    extra_columns = [c for c in actual_columns if c not in expected_columns]
    common = [c for c in expected_columns if c in actual_columns]
    order_differs = not missing_columns and not extra_columns and list(expected_columns) != list(actual_columns)
    e_at = {c: i for i, c in enumerate(expected_columns)}
    a_at = {c: i for i, c in enumerate(actual_columns)}
    notes: list[str] = []

    def keyed(rows, at) -> dict | None:
        """Rows by key, or None when the key cannot be used on these rows."""
        if not key or any(k not in at for k in key):
            return None
        out = {}
        for row in rows:
            k = tuple(row[at[c]] for c in key)
            if k in out:
                return None
            out[k] = row
        return out

    e_by, a_by = keyed(expected_rows, e_at), keyed(actual_rows, a_at)
    differing: Counter = Counter()
    examples: list[dict] = []
    if e_by is not None and a_by is not None:
        matched_by = "the key " + ", ".join(key)
        missing_keys = [k for k in e_by if k not in a_by]
        extra_keys = [k for k in a_by if k not in e_by]
        rows_differing = 0
        for k, e_row in e_by.items():
            a_row = a_by.get(k)
            if a_row is None:
                continue
            bad = [c for c in common if e_row[e_at[c]] != a_row[a_at[c]]]
            if bad:
                rows_differing += 1
                differing.update(bad)
                for c in bad:
                    if len(examples) < EXAMPLES:
                        examples.append({"key": list(k), "column": c, "expected": e_row[e_at[c]],
                                         "actual": a_row[a_at[c]]})
        rows_missing, rows_extra = len(missing_keys), len(extra_keys)
        owner_missing = [list(k) for k in missing_keys[:EXAMPLES]]
        owner_extra = [list(k) for k in extra_keys[:EXAMPLES]]
    else:
        if key:
            notes.append("The key named for this output could not be used (a key column is missing, or a key "
                         "value is there twice), so whole rows were compared instead.")
        matched_by = "whole rows"
        e_count = Counter(tuple(r[e_at[c]] for c in common) for r in expected_rows)
        a_count = Counter(tuple(r[a_at[c]] for c in common) for r in actual_rows)
        only_e, only_a = e_count - a_count, a_count - e_count
        rows_missing, rows_extra, rows_differing = sum(only_e.values()), sum(only_a.values()), 0
        owner_missing = [list(k) for k in list(only_e)[:EXAMPLES]]
        owner_extra = [list(k) for k in list(only_a)[:EXAMPLES]]
    ok = not (missing_columns or extra_columns or order_differs or rows_missing or rows_extra or rows_differing)
    for_agent = {
        "ok": ok,
        "expected_rows": len(expected_rows),
        "actual_rows": len(actual_rows),
        "columns_missing": missing_columns,
        "columns_extra": extra_columns,
        "column_order_differs": order_differs,
        "matched_by": matched_by,
        "rows_missing": rows_missing,
        "rows_extra": rows_extra,
        "rows_differing": rows_differing,
        "differing_columns": dict(sorted(differing.items())),
        "notes": notes,
    }
    for_owner = {**for_agent, "expected_columns": list(expected_columns), "actual_columns": list(actual_columns),
                 "examples_missing": owner_missing, "examples_extra": owner_extra, "examples_differing": examples}
    return for_agent, for_owner


def feedback_lines(output_name: str, model: str, result: dict) -> list[str]:
    """What the agent is told about one output. Built only from the agent's part of the result."""
    if result["ok"]:
        return [f"- `{model}` (stands for {output_name}): matches, {result['actual_rows']} rows."]
    lines = [f"- `{model}` (stands for {output_name}): does NOT match. Rows expected: {result['expected_rows']}. "
             f"Rows your model made: {result['actual_rows']}. Rows were matched by {result['matched_by']}."]
    if result["columns_missing"]:
        lines.append("  - Columns that are expected and that your model does not have: "
                     + ", ".join(result["columns_missing"]) + ".")
    if result["columns_extra"]:
        lines.append("  - Columns your model has that are not expected: " + ", ".join(result["columns_extra"]) + ".")
    if result["column_order_differs"]:
        lines.append("  - The columns are the right ones but in a different order than today's output.")
    if result["rows_missing"]:
        lines.append(f"  - Expected rows that your model did not make: {result['rows_missing']}.")
    if result["rows_extra"]:
        lines.append(f"  - Rows your model made that are not expected: {result['rows_extra']}.")
    if result["rows_differing"]:
        per = ", ".join(f"{c} ({n} rows)" for c, n in result["differing_columns"].items())
        lines.append(f"  - Rows found on both sides whose values differ: {result['rows_differing']}. "
                     f"Columns that differ: {per}.")
    lines += [f"  - {note}" for note in result["notes"]]
    return lines
