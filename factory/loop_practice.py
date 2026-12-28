"""A stand-in for the loop that calls no AI. Only for trying the page and for the unit tests.

It writes a plan that passes the shape check by copying from the inventory. The plan says in its first
line that it is not an AI plan. For the convert agent it writes definition files that pass the shape check
and hold no logic at all. Nothing here says anything about how a real agent would do.
"""
from __future__ import annotations

import json
import re
from contextlib import asynccontextmanager
from pathlib import Path

from factory.agent_files import AgentFiles
from factory.processes import clear

LABEL = "PRACTICE MODE. No AI was called. This text was made by plain code from the inventory and is not a plan."


def practice_model_name(today: str) -> str:
    """The name the practice stand-in gives the empty model that stands for one of today's outputs."""
    return "practice_" + (re.sub(r"[^a-z0-9]+", "_", today.lower()).strip("_") or "output")


class PracticeLoop:
    def __init__(self, leave_out_tools: int = 0, leave_out_coverage: int = 0, forget_the_entry: bool = False):
        self.forget_the_entry = forget_the_entry        # the change agent's first answer lacks its `changes` entry
        self.leave_out_tools = leave_out_tools          # lets a test make the first answer incomplete
        self.leave_out_coverage = leave_out_coverage    # the same, for the convert agent's first answer

    def describe(self) -> dict:
        return {"loop": "practice (no AI)", "model": "none", "project": ""}

    def own_folders(self, conversation_id: str) -> list[Path]:
        return []

    def evidence(self, conversation_id: str) -> dict:
        return {"transcript_found": False}

    @asynccontextmanager
    async def session(self, agent: AgentFiles, folder: Path, conversation_id: str, on_event=None):
        if agent.name == "change":
            yield _PracticeChangeSession(Path(folder), on_event or (lambda event: None), self.forget_the_entry)
        elif agent.name == "convert":
            yield _PracticeConvertSession(Path(folder), on_event or (lambda event: None), self.leave_out_coverage)
        else:
            yield _PracticeSession(Path(folder), on_event or (lambda event: None), self.leave_out_tools)


class _PracticeSession:
    def __init__(self, folder: Path, on_event, leave_out_tools: int):
        self.folder, self.on_event, self.leave_out = folder, on_event, leave_out_tools
        self.turn = 0

    async def send(self, message: str) -> dict:
        self.turn += 1
        inv = json.loads((self.folder / "inventory.json").read_text(encoding="utf-8"))
        coverage = [{"workflow": w["name"], "tool_id": t["tool_id"],
                     "decision": "switched_off" if t["disabled"] else "not_logic" if t["where"] == "none" else "convert",
                     "goes_to": "practice"} for w in inv["workflows"] for t in w["tools"]]
        if self.turn == 1 and self.leave_out:
            coverage = coverage[:-self.leave_out]
        plan = {
            "process": "practice", "summary": LABEL,
            "chain": [{"order": i + 1, "workflow": w["name"], "reads": w["tables_read"] + w["files_read"],
                       "writes": w["tables_written"] + w["files_written"], "hands_over_to": "", "through": "none",
                       "name": ""} for i, w in enumerate(inv["workflows"])],
            "done_by_hand": [], "rules": [{"id": "R1", "rule": LABEL, "values": [], "workflow": inv["workflows"][0]["name"], "tool_ids": []}],
            "traps": [], "combine": {"proposal": LABEL, "models": [{"name": "practice", "does": LABEL, "replaces": []}],
                                     "disappears": []},
            "bigquery_changes": [],
            "typed_values": [{"workflow": v["workflow"], "tool_id": v["tool_id"], "values": v["values"],
                              "meaning": "practice", "treatment": "constant", "note": ""} for v in inv["typed_values"]],
            "tests": [{"id": "Q1", "checks": LABEL, "how": "none", "covers": ["R1"]}],
            "open_questions": [], "tool_coverage": coverage,
        }
        document = (f"# Practice plan\n\n**{LABEL}**\n\n## The chain\n\n| Order | Workflow | Tools |\n|---|---|---|\n"
                    + "".join(f"| {i + 1} | {w['name']} | {w['tool_count']} |\n" for i, w in enumerate(inv["workflows"]))
                    + "\n## The rules\n\n- R1: none, this is practice mode.\n")
        for name, text in (("plan.md", document), ("plan.json", json.dumps(plan, indent=1))):
            clear(self.folder / name)                    # never write through a link left at that name
            (self.folder / name).write_text(text, encoding="utf-8")
        calls = [{"name": "create_file", "path": str(self.folder / name), "error": ""} for name in ("plan.md", "plan.json")]
        for call in calls:
            self.on_event({"kind": "tool", "name": call["name"], "path": call["path"]})
        return {"reply": "(practice mode, no AI) Two files written.", "tool_calls": calls,
                "tokens": {"prompt": 0, "cached": 0, "output": 0, "thoughts": 0, "total": 0},
                "stop_reason": "UNSPECIFIED"}


class _PracticeConvertSession:
    """Writes source declarations, one empty model per output to reproduce, one test, and conversion.json."""

    def __init__(self, folder: Path, on_event, leave_out: int):
        self.folder, self.on_event, self.leave_out = folder, on_event, leave_out
        self.turn = 0

    async def send(self, message: str) -> dict:
        self.turn += 1
        plan = json.loads((self.folder / "plan.json").read_text(encoding="utf-8"))
        sources = json.loads((self.folder / "sources.json").read_text(encoding="utf-8"))
        files: dict[str, str] = {}
        for table in sources["tables"]:
            files[f"definitions/sources/{table['name'].lower()}.sqlx"] = (
                f'config {{\n  type: "declaration",\n  schema: "{sources["source_dataset"]}",\n'
                f'  name: "{table["name"]}"\n}}\n')
        models, outputs = [], []
        ids = [r["id"] for r in plan.get("rules", [])] + [t["id"] for t in plan.get("traps", [])]
        for number, output in enumerate(sources["outputs_to_reproduce"], start=1):
            name = practice_model_name(output["today"])
            files[f"definitions/{name}.sqlx"] = (f"-- {LABEL}\nconfig {{\n  type: \"table\"\n}}\n\n"
                                                 "SELECT 1 AS practice\n")
            models.append({"name": name, "file": f"definitions/{name}.sqlx", "does": LABEL,
                           "rules": [], "traps": []})
            outputs.append({"today": output["today"], "model": name, "key": []})
        first = models[0]["name"] if models else "practice"
        files["definitions/tests/test_practice.sqlx"] = (
            f"-- {LABEL}\nconfig {{\n  type: \"assertion\"\n}}\n\nSELECT 1 AS practice FROM ${{ref(\"{first}\")}} "
            "WHERE FALSE\n")
        coverage = [{"id": an_id, "status": "built", "where": [first], "why": ""} for an_id in ids]
        if self.turn == 1 and self.leave_out:
            coverage = coverage[:-self.leave_out]
        conversion = {"process": "practice", "summary": LABEL, "run_parameters": [], "models": models,
                      "outputs": outputs,
                      "tests": [{"id": "A1", "file": "definitions/tests/test_practice.sqlx", "checks": LABEL,
                                 "covers": ids}],
                      "coverage": coverage}
        written = []
        for rel, text in files.items():
            path = self.folder / "dataform" / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            clear(path)
            path.write_text(text, encoding="utf-8")
            written.append(path)
        clear(self.folder / "conversion.json")
        (self.folder / "conversion.json").write_text(json.dumps(conversion, indent=1), encoding="utf-8")
        written.append(self.folder / "conversion.json")
        calls = [{"name": "create_file", "path": str(path), "error": ""} for path in written]
        for call in calls:
            self.on_event({"kind": "tool", "name": call["name"], "path": call["path"]})
        return {"reply": f"(practice mode, no AI) {len(written)} files written.", "tool_calls": calls,
                "tokens": {"prompt": 0, "cached": 0, "output": 0, "thoughts": 0, "total": 0},
                "stop_reason": "UNSPECIFIED"}


class _PracticeChangeSession:
    """Stands in for the change agent: adds one comment line to the first model of the project as it stands
    and an entry under `changes`. It changes no logic and understands no request."""

    def __init__(self, folder: Path, on_event, forget_the_entry: bool):
        self.folder, self.on_event, self.forget = folder, on_event, forget_the_entry
        self.turn = 0

    async def send(self, message: str) -> dict:
        self.turn += 1
        request = json.loads((self.folder / "change.json").read_text(encoding="utf-8"))
        conversion = json.loads((self.folder / "conversion.json").read_text(encoding="utf-8"))
        target = conversion["models"][0]["file"]
        path = self.folder / "dataform" / target
        text = path.read_text(encoding="utf-8")
        mark = f"-- {LABEL} ({request['id']})\n"
        if mark not in text:
            path.write_text(mark + text, encoding="utf-8")
        made = [c for c in conversion.get("changes", []) if c.get("id") != request["id"]]
        if not (self.turn == 1 and self.forget):
            made.append({"id": request["id"], "what": LABEL, "files": [target]})
        conversion["changes"] = made
        (self.folder / "conversion.json").write_text(json.dumps(conversion, indent=1), encoding="utf-8")
        calls = [{"name": "edit_file", "path": str(p), "error": ""} for p in (path, self.folder / "conversion.json")]
        for call in calls:
            self.on_event({"kind": "tool", "name": call["name"], "path": call["path"]})
        return {"reply": "(practice mode, no AI) One comment line added; nothing was changed.", "tool_calls": calls,
                "tokens": {"prompt": 0, "cached": 0, "output": 0, "thoughts": 0, "total": 0},
                "stop_reason": "UNSPECIFIED"}

