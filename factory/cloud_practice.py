"""A stand-in for the runner that touches no cloud. Only for trying the page and for the unit tests.

It compiles nothing and runs nothing. What it returns as "the rows the model made" is whatever it was
given when it was built: by a test, or in practice mode the expected rows themselves, with one row left
out on the first attempt so that the page shows a failed test and a second attempt. Nothing here says
anything about converted code.
"""
from __future__ import annotations

LABEL = "PRACTICE MODE. Nothing was compiled or run in BigQuery. The comparison below is not a test of any code."


class PracticeRunner:
    def __init__(self, tables: list[dict], rows_for=None, compile_errors=None, failing=None,
                 source_dataset: str = "practice_source", target_dataset: str = "practice_target"):
        """tables: the source tables to report. rows_for(canonical_name, attempt_number) -> (columns, rows).
        compile_errors and failing: per attempt number, what to report as broken."""
        self.tables = tables
        self.rows_for = rows_for or (lambda name, attempt: ([], []))
        self.compile_errors = compile_errors or {}
        self.failing = failing or {}
        self.source_dataset, self.target_dataset = source_dataset, target_dataset
        self.attempt = 0
        self.compiled = None                              # a test may script what "the compiler made"
        self.runs: list[dict] = []
        self._names: dict[str, str] = {}

    def describe(self) -> dict:
        return {"runner": "practice (no cloud)", "practice": True, "note": LABEL}

    def sources(self) -> dict:
        return {"project": "", "location": "", "source_dataset": self.source_dataset,
                "target_dataset": self.target_dataset, "tables": self.tables}

    def run(self, definitions: dict[str, str], variables: dict[str, str], prefix: str, accept=None) -> dict:
        from factory.conversion_check import kind_of

        self.attempt += 1
        self.runs.append({"definitions": dict(definitions), "variables": dict(variables), "prefix": prefix})
        errors = self.compile_errors.get(self.attempt, [])
        if errors:
            return {"compiled": False, "compile_errors": errors, "actions": [], "refs": {"note": LABEL}}
        if accept:                                        # the same check the real runner applies before a run
            compiled = self.compiled if self.compiled is not None else self._compiled(definitions, prefix)
            problems = accept(compiled)
            if problems:
                return {"compiled": False, "actions": [], "refs": {"note": LABEL}, "not_accepted": True,
                        "compile_errors": [{"file": "", "message": p} for p in problems]}
        actions = []
        for path, text in sorted(definitions.items()):
            kind = kind_of(text)
            if kind == "declaration":
                continue
            canonical = path.rsplit("/", 1)[-1].removesuffix(".sqlx")
            failure = self.failing.get(self.attempt, {}).get(canonical, "")
            actions.append({"canonical": canonical, "name": f"{prefix}_{canonical}",
                            "kind": "assertion" if kind == "assertion" else "table",
                            "state": "FAILED" if failure else "SUCCEEDED", "failure": failure})
            self._names[f"{prefix}_{canonical}"] = canonical
        return {"compiled": True, "compile_errors": [], "actions": actions, "refs": {"note": LABEL}}

    def _compiled(self, definitions: dict[str, str], prefix: str) -> list[dict]:
        """What a compiler would make of the stand-in's own files: nothing is really compiled."""
        import re

        from factory.conversion_check import kind_of

        out = []
        for path, text in sorted(definitions.items()):
            kind = kind_of(text)
            stem = path.rsplit("/", 1)[-1].removesuffix(".sqlx")
            if kind == "declaration":
                named = re.search(r"\bname\s*:\s*[\"']([^\"']*)[\"']", text)
                out.append({"canonical": named.group(1) if named else stem, "name": named.group(1) if named else stem,
                            "database": "", "schema": self.source_dataset, "kind": "declaration",
                            "relation_type": "", "query": "", "pre": 0, "post": 0, "disabled": False})
            else:
                out.append({"canonical": stem, "name": f"{prefix}_{stem}", "database": "",
                            "schema": self.target_dataset, "kind": kind if kind in ("table", "view", "assertion") else "other",
                            "relation_type": "TABLE" if kind == "table" else "VIEW" if kind == "view" else "",
                            "query": "", "pre": 0, "post": 0, "disabled": False})
        return out

    def read(self, table: str) -> tuple[list[str], list[list]]:
        return self.rows_for(self._names[table], self.attempt)
