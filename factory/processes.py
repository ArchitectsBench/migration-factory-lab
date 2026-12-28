"""Processes: a named set of uploaded workflow files and everything the factory makes from them.

Two places on disk, both under sandbox/:

  sandbox/workspace/processes/<id>/   what an agent may see and write: the uploaded files, the inventory,
                                      and the plan it writes. The agent's fence is this one folder.
  sandbox/state/processes/<id>/       the lab's own record: who uploaded what (with a fingerprint of every
                                      file), the inventory as first read, every run of an agent, the copy of
                                      the plan taken when the run ended, the approval, the owner's decisions,
                                      the expected outputs, and every conversion with its test reports. No
                                      agent has this folder in its workspace, so no agent can change it.
                                      The expected outputs are here and nowhere else: never in an agent's folder.

What the page shows, what is graded and what is approved all come from the state folder.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

from factory.alteryx_reader import inventory as read_inventory
from factory.alteryx_reader import read_workflow
from factory.compare import NotATable, parse_csv

WORKFLOW_ENDINGS = (".yxmd", ".yxwz", ".yxmc")
NOTE_ENDINGS = (".md", ".txt")
MAX_FILE_BYTES = 1_000_000
MAX_FILES = 30
MAX_EXPECTED_BYTES = 5_000_000
MAX_DECISIONS = 30
FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._()\-]{0,118}")
PROCESS_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
# The demo button copies these and nothing else. demo/data and everything outside demo/ stay out.
DEMO_ALLOWED = ("workflows/*.yxmd", "README.md")


class Refused(Exception):
    """Something a person asked for that the store will not do. The message is shown on the page."""


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def clear(path: Path) -> None:
    """Removes whatever sits at a path, without following a link. Nothing there is fine."""
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _write(path: Path, data: bytes | str) -> None:
    """Writes through a temporary file beside the target, so a crash never leaves half a file.
    A link or a folder sitting at either name is removed first and never written through."""
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_name(path.name + ".part")
    clear(scratch)
    if path.is_symlink() or path.is_dir():
        clear(path)
    scratch.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    os.replace(scratch, path)


def read_plain_file(path: Path, limit: int) -> bytes | None:
    """The bytes of a regular file, or None when the path is missing, a link, a folder or too large."""
    try:
        info = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        return None
    return path.read_bytes()


def scrub(value):
    """A copy in which every text can be stored and sent to the page. Text written by a model can hold
    characters that cannot; they are replaced, so that one odd character never makes a record unreadable."""
    if isinstance(value, str):
        return value.encode("utf-8", errors="replace").decode("utf-8")
    if isinstance(value, dict):
        return {scrub(k): scrub(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub(v) for v in value]
    return value


def storable(text: str) -> bool:
    """False for text with characters that cannot be written to a file or sent to the page."""
    try:
        text.encode("utf-8")
        return True
    except UnicodeError:
        return False


class ProcessStore:
    def __init__(self, sandbox: Path, demo: Path, demo_expected: Path | None = None,
                 demo_change: dict | None = None):
        self.sandbox = Path(sandbox)
        self.demo = Path(demo)
        # Where the demo's expected outputs are. Read by this code only, copied into the state folder only.
        self.demo_expected = Path(demo_expected) if demo_expected else None
        # The demo's one example change: its text and the folder with the expected outputs worked out for it.
        self.demo_change = demo_change
        self.workspaces = self.sandbox / "workspace" / "processes"
        self.states = self.sandbox / "state" / "processes"

    # ---- where things are -------------------------------------------------------------------------
    def _check_id(self, pid: str) -> str:
        if not PROCESS_ID.fullmatch(pid or ""):
            raise Refused("No such process.")
        return pid

    def folder(self, pid: str) -> Path:
        """The folder an agent works in for this process."""
        return self.workspaces / self._check_id(pid)

    def state_dir(self, pid: str) -> Path:
        return self.states / self._check_id(pid)

    def _record_path(self, pid: str) -> Path:
        return self.state_dir(pid) / "process.json"

    # ---- the record -------------------------------------------------------------------------------
    def get(self, pid: str) -> dict:
        path = self._record_path(pid)
        if not path.exists():
            raise Refused("No such process.")
        record = json.loads(path.read_text(encoding="utf-8"))
        record.setdefault("decisions", None)             # records made before slice 2b do not have these
        record.setdefault("expected", [])
        record.setdefault("conversions", [])
        record.setdefault("checkins", [])                # records made before slice 2c do not have this
        record.setdefault("changes", [])                 # nor this, before slice 2d
        return record

    def _save(self, record: dict) -> None:
        _write(self._record_path(record["id"]), json.dumps(record, indent=2))

    def list(self) -> list[dict]:
        if not self.states.exists():
            return []
        records = [json.loads(p.read_text(encoding="utf-8")) for p in self.states.glob("*/process.json")]
        return sorted(records, key=lambda r: r["created_at"], reverse=True)

    def create(self, name: str) -> dict:
        name = " ".join(str(name).split())
        if not 1 <= len(name) <= 80 or not storable(name) or not name.isprintable():
            raise Refused("Give the process a name of 1 to 80 characters.")
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "process"
        pid = f"{slug}-{secrets.token_hex(3)}"
        record = {"id": pid, "name": name, "created_at": now(), "files": [], "inventory": None, "runs": [],
                  "approval": None, "decisions": None, "expected": [], "conversions": [], "checkins": [],
                  "changes": []}
        (self.folder(pid) / "input" / "workflows").mkdir(parents=True)
        (self.folder(pid) / "input" / "notes").mkdir(parents=True)
        self._save(record)
        return record

    # ---- step 1: upload ---------------------------------------------------------------------------
    def add_files(self, pid: str, files: list[tuple[str, str]], source: str = "upload") -> dict:
        """Adds text files to a process, then reads them again (step 2). All of them or none."""
        record = self.get(pid)
        if record["runs"]:
            raise Refused("An agent has already worked on these files. Start a new process to change them.")
        if not files:
            raise Refused("Choose at least one file.")
        if len(record["files"]) + len(files) > MAX_FILES:
            raise Refused(f"A process holds at most {MAX_FILES} files.")
        checked = []
        for name, text in files:
            name = str(name)
            if not FILE_NAME.fullmatch(name):
                raise Refused(f"File name not accepted: {name[:60]!r}. Letters, digits, spaces and . _ - ( ) only.")
            ending = Path(name).suffix.lower()
            if ending in WORKFLOW_ENDINGS:
                kind = "workflow"
            elif ending in NOTE_ENDINGS:
                kind = "note"
            else:
                raise Refused(f"{name}: only Alteryx workflow files ({', '.join(WORKFLOW_ENDINGS)}) "
                              f"and notes ({', '.join(NOTE_ENDINGS)}) are accepted.")
            if not isinstance(text, str) or not storable(text):
                raise Refused(f"{name}: the content must be text.")
            data = text.encode("utf-8")
            if not data.strip():
                raise Refused(f"{name}: the file is empty.")
            if len(data) > MAX_FILE_BYTES:
                raise Refused(f"{name}: larger than {MAX_FILE_BYTES // 1000} KB.")
            if any(f["name"].lower() == name.lower() for f in record["files"]) or \
                    any(c[0].lower() == name.lower() for c in checked):
                raise Refused(f"{name}: a file with this name is already in the process.")
            if kind == "workflow":
                # The inventory names a workflow by its file name without the ending, so that must be unique.
                stems = [Path(f["name"]).stem.lower() for f in record["files"] if f["kind"] == "workflow"] + \
                        [Path(c[0]).stem.lower() for c in checked if c[1] == "workflow"]
                if Path(name).stem.lower() in stems:
                    raise Refused(f"{name}: another workflow in the process has the same name before the ending.")
                self._check_workflow(pid, name, text)
            checked.append((name, kind, data))
        for name, kind, data in checked:
            _write(self.folder(pid) / "input" / (kind + "s") / name, data)
            record["files"].append({"name": name, "kind": kind, "bytes": len(data), "sha256": sha256(data),
                                    "added_at": now(), "source": source})
        record["inventory"] = self._read(pid)
        self._save(record)
        return record

    def _check_workflow(self, pid: str, name: str, text: str) -> None:
        upper = text.upper()
        if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
            raise Refused(f"{name}: document type and entity declarations are not accepted.")
        scratch = self.state_dir(pid) / "incoming" / name
        _write(scratch, text)
        try:
            ids = [t.tool_id for t in read_workflow(scratch).tools]
        except (ET.ParseError, ValueError, AttributeError, TypeError) as err:
            raise Refused(f"{name}: not readable as an Alteryx workflow ({type(err).__name__}).") from None
        finally:
            shutil.rmtree(scratch.parent, ignore_errors=True)
        if not ids:
            raise Refused(f"{name}: the workflow holds no tools.")
        if len(ids) != len(set(ids)):
            raise Refused(f"{name}: a tool number is used twice in this workflow, so its tools cannot be told apart.")

    def load_demo(self, pid: str) -> dict:
        """The demo button: the three demo workflows and the hand-over note, and nothing else."""
        files = []
        for pattern in DEMO_ALLOWED:
            for path in sorted(self.demo.glob(pattern)):
                files.append((path.name, path.read_text(encoding="utf-8")))
        return self.add_files(pid, files, source="demo")

    # ---- step 2: read -----------------------------------------------------------------------------
    def _read(self, pid: str) -> dict | None:
        flows = self.folder(pid) / "input" / "workflows"
        if not any(flows.iterdir()):
            return None
        inv = read_inventory(flows)
        text = json.dumps(inv, indent=1)
        _write(self.state_dir(pid) / "inventory.json", text)
        _write(self.folder(pid) / "inventory.json", text)
        return {"read_at": now(), "sha256": sha256(text.encode("utf-8")),
                "workflows": len(inv["workflows"]), "tools": sum(w["tool_count"] for w in inv["workflows"])}

    def inventory(self, pid: str) -> dict | None:
        path = self.state_dir(pid) / "inventory.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def changed_inputs(self, pid: str) -> list[str]:
        """Names of files in the agent's folder that no longer match what was uploaded. Empty means intact."""
        record, folder, changed = self.get(pid), self.folder(pid), []
        known = {Path("input") / (f["kind"] + "s") / f["name"]: f for f in record["files"]}
        for rel, f in known.items():
            data = read_plain_file(folder / rel, MAX_FILE_BYTES)
            if data is None or sha256(data) != f["sha256"]:
                changed.append(f["name"])
        # Anything else under input/ was not uploaded through the page: a file, a link, or an extra folder.
        folders = {Path("input"), Path("input/workflows"), Path("input/notes")}
        for path in (folder / "input").rglob("*"):
            rel = path.relative_to(folder)
            if rel not in known and not (rel in folders and path.is_dir() and not path.is_symlink()):
                changed.append(str(rel) + " (not uploaded through the page)")
        for rel in folders:
            if (folder / rel).is_symlink() or not (folder / rel).is_dir():
                changed.append(str(rel) + " (the folder was replaced)")
        return changed

    def extra_files(self, pid: str, expected: tuple[str, ...]) -> list[str]:
        """Everything in the agent's folder that is neither an uploaded file nor an expected output."""
        folder = self.folder(pid)
        return sorted(str(p.relative_to(folder)) for p in folder.rglob("*")
                      if (p.is_symlink() or not p.is_dir()) and p.relative_to(folder).parts[0] != "input"
                      and str(p.relative_to(folder)) not in (*expected, "inventory.json"))

    def refresh_workspace_inventory(self, pid: str) -> str:
        """Puts the lab's own copy of the inventory back into the agent's folder and returns its text."""
        text = (self.state_dir(pid) / "inventory.json").read_text(encoding="utf-8")
        _write(self.folder(pid) / "inventory.json", text)
        return text

    # ---- step 3: runs of an agent -----------------------------------------------------------------
    def start_run(self, pid: str, fields: dict) -> dict:
        record = self.get(pid)
        if record["approval"]:
            raise Refused("The plan is approved and fixed. Start a new process for a new plan.")
        if any(r["status"] == "running" for r in record["runs"]):
            raise Refused("An agent is already working on this process.")
        run = {"run_id": f"run-{len(record['runs']) + 1:02d}", "status": "running", "started_at": now(), **fields}
        record["runs"].append(run)
        self._save(record)
        return run

    def finish_run(self, pid: str, run: dict, outputs: dict[str, bytes]) -> dict:
        """Stores the run and the lab's own copy of what the agent wrote."""
        run_dir = self.state_dir(pid) / "runs" / run["run_id"]
        for name, data in outputs.items():
            _write(run_dir / name, data)
        run = scrub(run)
        run["ended_at"] = now()
        run["outputs"] = {name: {"sha256": sha256(data), "bytes": len(data)} for name, data in outputs.items()}
        _write(run_dir / "run.json", json.dumps(run, indent=2))
        record = self.get(pid)
        record["runs"] = [run if r["run_id"] == run["run_id"] else r for r in record["runs"]]
        self._save(record)
        return run

    def close_stale_runs(self) -> int:
        """A run still marked as running when the server starts was cut off. Mark it as failed."""
        closed = 0
        for record in self.list():
            stale = [run for run in record["runs"] + record.get("conversions", []) if run["status"] == "running"]
            for run in stale:
                run.update(status="failed", reason="The server stopped while the agent was working.",
                           ended_at=now())
            if stale:
                self._save(record)
                closed += len(stale)
        return closed

    def current_plan(self, pid: str) -> dict | None:
        """The plan of the latest run, if that run passed the check, read from the lab's own copy.
        After a later run fails there is no current plan: what is approved is always the newest work."""
        record = self.get(pid)
        if not record["runs"] or record["runs"][-1]["status"] != "passed":
            return None
        run = record["runs"][-1]
        run_dir = self.state_dir(pid) / "runs" / run["run_id"]
        return {"run_id": run["run_id"],
                "document": (run_dir / "plan.md").read_text(encoding="utf-8"),
                "data": json.loads((run_dir / "plan.json").read_text(encoding="utf-8")),
                "sha256": run["outputs"]}

    # ---- step 4: approve --------------------------------------------------------------------------
    def approve(self, pid: str, who: str, run_id: str, document_sha256: str) -> dict:
        record = self.get(pid)
        who = " ".join(str(who).split())
        if not 1 <= len(who) <= 80 or not storable(who) or not who.isprintable():
            raise Refused("Type your name to approve.")
        if record["approval"]:
            raise Refused("This plan is already approved.")
        if any(r["status"] == "running" for r in record["runs"]):
            raise Refused("An agent is still working. Wait for it to finish.")
        plan = self.current_plan(pid)
        if plan is None:
            raise Refused("There is no plan that passed the check yet.")
        if plan["run_id"] != run_id or plan["sha256"]["plan.md"]["sha256"] != document_sha256:
            raise Refused("The plan on your page is not the current one. Reload the page and read it again.")
        record["approval"] = {"approved_by": who, "approved_at": now(), "run_id": run_id,
                              "plan_md_sha256": plan["sha256"]["plan.md"]["sha256"],
                              "plan_json_sha256": plan["sha256"]["plan.json"]["sha256"],
                              "note": "One local user. The name is typed in and not verified."}
        self._save(record)
        return record

    # ---- between steps 4 and 5: what the owner decided ---------------------------------------------
    def _person(self, who: str, what: str) -> str:
        who = " ".join(str(who).split())
        if not 1 <= len(who) <= 80 or not storable(who) or not who.isprintable():
            raise Refused(f"Type your name to {what}.")
        return who

    def _converting(self, record: dict) -> bool:
        return any(c["status"] == "running" for c in record["conversions"])

    @staticmethod
    def checked_in(record: dict) -> bool:
        """True once any result of this process is pushed. From then on the first result is fixed."""
        return any(c["status"] == "done" for c in record.get("checkins", []))

    def set_decisions(self, pid: str, entries: list, who: str, source: str = "typed on the page") -> dict:
        """The owner's answers to what the plan leaves open. They are handed to the convert agent as data and
        go before the plan where the two disagree. The approved plan itself is never edited."""
        record = self.get(pid)
        if not record["approval"]:
            raise Refused("Approve the plan first. Decisions are about an approved plan.")
        if self._converting(record):
            raise Refused("The convert agent is working. Wait for it to finish.")
        if self.checked_in(record):
            raise Refused("A result built on these decisions is checked in, so they are fixed. Ask for a change "
                          "(step 8), or start a new process.")
        who = self._person(who, "record decisions")
        if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_DECISIONS:
            raise Refused(f"Give 1 to {MAX_DECISIONS} decisions.")
        clean = []
        for entry in entries:
            if not isinstance(entry, dict):
                raise Refused("Bad request.")
            about = " ".join(str(entry.get("about", "")).split())
            decision = " ".join(str(entry.get("decision", "")).split())
            if not 1 <= len(about) <= 400 or not 1 <= len(decision) <= 1000 or not storable(about + decision) \
                    or not (about + decision).isprintable():
                raise Refused("Each decision needs what it is about (up to 400 characters) and the decision itself "
                              "(up to 1000 characters).")
            clean.append({"about": about, "decision": decision})
        text = json.dumps(clean, indent=1)
        record["decisions"] = {"entries": clean, "recorded_by": who, "recorded_at": now(), "source": str(source)[:200],
                               "sha256": sha256(text.encode("utf-8")),
                               "note": "One local user. The name is typed in and not verified."}
        self._save(record)
        return record

    # ---- what the result is compared with: the expected outputs -----------------------------------
    def todays_outputs(self, pid: str) -> list[dict]:
        """Every table and file today's workflows write, by the name the inventory gives it."""
        inv = self.inventory(pid) or {"workflows": []}
        out = []
        for w in inv["workflows"]:
            for table in w.get("tables_written", []):
                out.append({"name": table, "kind": "table", "workflow": w["name"], "full_name": table})
            for path in w.get("files_written", []):
                out.append({"name": re.split(r"[\\/]", path)[-1], "kind": "file", "workflow": w["name"],
                            "full_name": path})
        return out

    def add_expected(self, pid: str, files: list[tuple[str, str]], source: str = "upload",
                     change_id: str | None = None) -> dict:
        """Adds expected outputs as comma-separated files with a header line. A file stands for the output of
        today's workflows that has the same name before the ending. All of them or none.
        With change_id they are the expected outputs of that change: a set of its own, in a folder of its own,
        so that the result that was tested and checked in before the change stays what it was."""
        record = self.get(pid)
        change = None
        if change_id is not None:
            change = self.open_change(record)
            if change is None or change["change_id"] != change_id:
                raise Refused("There is no open change of this name.")
        elif self.checked_in(record):
            raise Refused("A result tested with these expected outputs is checked in, so they are fixed. A change "
                          "(step 8) has expected outputs of its own.")
        if not record["inventory"]:
            raise Refused("Upload the workflow files first.")
        if self._converting(record):
            raise Refused("The convert agent is working. Wait for it to finish.")
        if not files:
            raise Refused("Choose at least one file.")
        outputs, twice = {}, set()
        for o in self.todays_outputs(pid):
            stem = Path(o["name"]).stem.lower() if o["kind"] == "file" else o["name"].lower()
            if stem in outputs and outputs[stem]["full_name"] != o["full_name"]:
                twice.add(stem)                      # two outputs a file name cannot tell apart
            outputs[stem] = o
        checked = []
        for name, text in files:
            name = str(name)
            if not FILE_NAME.fullmatch(name) or Path(name).suffix.lower() != ".csv":
                raise Refused(f"File name not accepted: {name[:60]!r}. An expected output is a .csv file.")
            if not isinstance(text, str) or not storable(text):
                raise Refused(f"{name}: the content must be text.")
            data = text.encode("utf-8")
            if len(data) > MAX_EXPECTED_BYTES:
                raise Refused(f"{name}: larger than {MAX_EXPECTED_BYTES // 1_000_000} MB.")
            if Path(name).stem.lower() in twice:
                raise Refused(f"{name}: today's workflows write more than one table or file of this name, so the "
                              "lab cannot tell which one this file stands for.")
            output = outputs.get(Path(name).stem.lower())
            if output is None:
                raise Refused(f"{name}: today's workflows write no table or file of this name. They write: "
                              + ", ".join(sorted(o["name"] for o in outputs.values())) + ".")
            try:
                columns, rows = parse_csv(text, strict_header=True)
            except NotATable as err:
                raise Refused(f"{name}: {err}.") from None
            checked.append({"name": name, "stands_for": output["name"], "kind": output["kind"],
                            "column_names": columns,
                            "workflow": output["workflow"], "bytes": len(data), "sha256": sha256(data),
                            "rows": len(rows), "columns": len(columns), "added_at": now(), "source": source,
                            "_data": data})
        holder = change if change is not None else record
        folder = "expected" if change is None else f"expected-{change['change_id']}"
        for entry in checked:
            _write(self.state_dir(pid) / folder / entry["name"], entry.pop("_data"))
            entry["folder"] = folder
            holder["expected"] = [e for e in holder["expected"] if e["stands_for"] != entry["stands_for"]] + [entry]
        self._save(record)
        return record

    def load_demo_expected(self, pid: str, change_id: str | None = None) -> dict:
        """The demo button for expected outputs. They go into the lab's record, never into an agent's folder.
        For a change, the demo has expected outputs for its one example change and for no other text."""
        folder = self.demo_expected
        if change_id is not None:
            change = self.open_change(self.get(pid))
            if not self.demo_change or change is None or change["change_id"] != change_id:
                raise Refused("No expected outputs for a change of the demo are on this machine.")
            if " ".join(change["text"].split()).lower() != " ".join(self.demo_change["text"].split()).lower():
                raise Refused("The demo has expected outputs only for its own example change, word for word: \""
                              + self.demo_change["text"] + "\". For any other change, add the expected outputs "
                              "yourself.")
            folder = Path(self.demo_change["expected"])
        if folder is None or not folder.is_dir():
            raise Refused("No expected outputs for the demo are on this machine.")
        files = [(p.name, p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.csv"))]
        return self.add_expected(pid, files, source="demo", change_id=change_id)

    def expected_rows(self, pid: str, entry: dict) -> tuple[list[str], list[list[str]]]:
        """The expected rows of one output, checked against the fingerprint taken when they were added."""
        folder = entry.get("folder", "expected")
        if not isinstance(folder, str) or not re.fullmatch(r"expected(-change-[0-9]{2,4})?", folder):
            raise Refused("The expected output is not where the lab keeps such files.")
        data = read_plain_file(self.state_dir(pid) / folder / entry["name"], MAX_EXPECTED_BYTES)
        if data is None or sha256(data) != entry["sha256"]:
            raise Refused(f"The expected output {entry['name']} is not as it was added.")
        return parse_csv(data.decode("utf-8"))

    def approved_plan(self, pid: str) -> dict:
        """The approved plan, read from the lab's own copy and checked against the approval's fingerprints."""
        record = self.get(pid)
        approval = record["approval"]
        if not approval:
            raise Refused("There is no approved plan.")
        run_dir = self.state_dir(pid) / "runs" / approval["run_id"]
        document = read_plain_file(run_dir / "plan.md", 2_000_000)
        data = read_plain_file(run_dir / "plan.json", 2_000_000)
        if document is None or data is None or sha256(document) != approval["plan_md_sha256"] \
                or sha256(data) != approval["plan_json_sha256"]:
            raise Refused("The approved plan in the lab's record is not as it was approved.")
        return {"document": document.decode("utf-8"), "data_text": data.decode("utf-8"),
                "data": json.loads(data.decode("utf-8"))}

    # ---- steps 5 and 6: conversions ----------------------------------------------------------------
    def start_conversion(self, pid: str, fields: dict) -> dict:
        record = self.get(pid)
        if not record["approval"]:
            raise Refused("Approve the plan first.")
        if self._converting(record) or any(r["status"] == "running" for r in record["runs"]):
            raise Refused("An agent is already working on this process.")
        run = {"run_id": f"convert-{len(record['conversions']) + 1:02d}", "status": "running",
               "started_at": now(), **fields}
        record["conversions"].append(run)
        self._save(record)
        return run

    def finish_conversion(self, pid: str, run: dict, files: dict[str, bytes], owner_reports: dict) -> dict:
        """Stores the conversion, the lab's own copy of what the agent wrote, and the owner's part of the
        test reports (which may hold expected values and so never leaves the state folder for an agent)."""
        run_dir = self.state_dir(pid) / "conversions" / run["run_id"]
        run = scrub(run)
        run["ended_at"] = now()
        kept, not_kept = {}, []
        for name, data in sorted(files.items()):
            try:                                          # one file that cannot be stored never leaves a run open
                _write(run_dir / "files" / name, data)
                kept[name] = {"sha256": sha256(data), "bytes": len(data)}
            except OSError:
                not_kept.append(name[:120])
        run["files"] = kept
        if not_kept:
            run["files_not_kept"] = not_kept
        try:
            _write(run_dir / "owner_reports.json", json.dumps(scrub(owner_reports), indent=1))
            _write(run_dir / "run.json", json.dumps(run, indent=2))
        except (OSError, TypeError, ValueError) as err:
            run["record_problem"] = f"{type(err).__name__}: {err}"[:200]
        record = self.get(pid)
        record["conversions"] = [run if c["run_id"] == run["run_id"] else c for c in record["conversions"]]
        self._save(record)
        return run

    def save_attempt_files(self, pid: str, run_id: str, number: int, files: dict[str, bytes]) -> None:
        """Keeps what the agent had written at each attempt, so that every attempt can be looked at later."""
        base = self.state_dir(pid) / "conversions" / self._check_run_id(run_id) / "attempts" / f"{int(number):02d}"
        for name, data in files.items():
            try:
                _write(base / name, data)
            except OSError:                               # a name the disk will not take; the attempt goes on
                pass

    def close_conversion(self, pid: str, run_id: str, reason: str) -> dict:
        """Last resort: marks a conversion as failed in the record when it could not be stored in full."""
        record = self.get(pid)
        closed = {}
        for c in record["conversions"]:
            if c["run_id"] == run_id:
                kept = {k: c[k] for k in ("kind", "change_id", "change_text", "based_on", "runner", "started_at",
                                          "agent", "max_attempts", "expected", "decisions_sha256") if k in c}
                c.clear()
                c.update(run_id=run_id, status="failed", reason=reason, ended_at=now(), attempts=[], **scrub(kept))
                closed = c
        self._save(record)
        return closed

    # ---- step 7: check-ins --------------------------------------------------------------------------
    def add_checkin(self, pid: str, entry: dict) -> dict:
        """Records one check-in, also one that did not go through. A change whose result is pushed is closed."""
        record = self.get(pid)
        record["checkins"].append(scrub(entry))
        if entry.get("status") == "done" and entry.get("change_id"):
            for change in record["changes"]:
                if change["change_id"] == entry["change_id"]:
                    change.update(status="checked_in", checked_in_at=now(), conversion=entry["conversion"])
        self._save(record)
        return record

    # ---- step 8: a change in plain words -----------------------------------------------------------
    @staticmethod
    def open_change(record: dict) -> dict | None:
        """The change that is asked for and not yet checked in, if there is one. At most one at a time."""
        changes = record.get("changes", [])
        return changes[-1] if changes and changes[-1]["status"] == "open" else None

    def withdraw_change(self, pid: str, who: str) -> dict:
        """Gives up the open change. Nothing of it was checked in; the project stays as it is in the repository.
        The change and its runs stay in the record, marked as withdrawn."""
        record = self.get(pid)
        if self._converting(record):
            raise Refused("An agent is working. Wait for it to finish.")
        who = self._person(who, "withdraw the change")
        change = self.open_change(record)
        if change is None:
            raise Refused("There is no open change to withdraw.")
        change.update(status="withdrawn", withdrawn_by=who, withdrawn_at=now())
        self._save(record)
        return record

    def request_change(self, pid: str, text: str, who: str) -> dict:
        """Records a change asked for in plain words. It can be reworded until an agent has worked on it."""
        record = self.get(pid)
        if not any(c["status"] == "done" for c in record["checkins"]):
            raise Refused("Check in the result first. A change is made to a result that is checked in.")
        if self._converting(record):
            raise Refused("An agent is working. Wait for it to finish.")
        who = self._person(who, "ask for a change")
        text = " ".join(str(text).split())
        if not 10 <= len(text) <= 1000 or not storable(text) or not text.isprintable():
            raise Refused("Describe the change in plain words, in 10 to 1000 characters.")
        change = self.open_change(record)
        if change is not None:
            if any(c.get("change_id") == change["change_id"] and not (c.get("runner") or {}).get("practice")
                   for c in record["conversions"]):
                raise Refused("An agent has already worked on the open change. Start it again as it is, check it "
                              "in, or withdraw it; then ask for the next change.")
            clear(self.state_dir(pid) / f"expected-{change['change_id']}")
            change.update(text=text, requested_by=who, requested_at=now(), expected=[])   # other words, other outputs
        else:
            record["changes"].append({"change_id": f"change-{len(record['changes']) + 1:02d}", "text": text,
                                      "requested_by": who, "requested_at": now(), "expected": [], "status": "open",
                                      "note": "One local user. The name is typed in and not verified."})
        self._save(record)
        return record

    def conversion_files_checked(self, pid: str, run_id: str) -> dict[str, bytes]:
        """The files of one conversion from the lab's own copy, each checked against the fingerprint taken when
        the conversion ended. Raises Refused when anything is missing or different."""
        record = self.get(pid)
        run = next((c for c in record["conversions"] if c["run_id"] == run_id), None)
        if run is None or not run.get("files"):
            raise Refused("No such conversion.")
        out = {}
        for name, facts in run["files"].items():
            data = read_plain_file(self.state_dir(pid) / "conversions" / self._check_run_id(run_id) / "files" / name,
                                   1_000_000)
            if data is None or sha256(data) != facts["sha256"]:
                raise Refused(f"The lab's copy of {name} from {run_id} is not as it was tested.")
            out[name] = data
        return out

    def conversion_files(self, pid: str, run_id: str) -> dict[str, str]:
        """The text of the files of one conversion, from the lab's own copy."""
        record = self.get(pid)
        run = next((c for c in record["conversions"] if c["run_id"] == run_id), None)
        if run is None:
            raise Refused("No such conversion.")
        run_dir = self.state_dir(pid) / "conversions" / run_id / "files"
        out = {}
        for name in run.get("files", {}):
            data = read_plain_file(run_dir / name, 1_000_000)
            if data is not None:
                out[name] = data.decode("utf-8", errors="replace")
        return out

    def owner_reports(self, pid: str, run_id: str) -> dict:
        path = self.state_dir(pid) / "conversions" / self._check_run_id(run_id) / "owner_reports.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    @staticmethod
    def _check_run_id(run_id: str) -> str:
        if not re.fullmatch(r"convert-[0-9]{2,4}", run_id or ""):
            raise Refused("No such conversion.")
        return run_id
