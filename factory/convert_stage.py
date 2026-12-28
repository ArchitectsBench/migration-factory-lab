"""Steps 5 and 6 of the factory: one conversion of one process. The order is kept here, in plain code.

Step 5, convert: the convert agent reads the approved plan, the owner's decisions and the workflow files,
and writes the definitions of a Dataform project plus conversion.json, which says what each file is for.
Step 6, test: this code checks what was written, has it compiled and run in BigQuery by the runner, reads
the result tables and compares them with the expected outputs, every row and every column.

What "one conversion" means in this lab: one new conversation with the loop. The code sends the fixed task
message. After each answer it tests what the agent wrote. If the test fails, the agent is told what failed
and tries again, up to the number of attempts its file allows. Then a person takes over.

What the agent is told after a failed test is made by this code and holds only: the findings of the shape
check, Dataform's own compile errors, which action failed in BigQuery and why, which of its tests failed,
and for each compared output the counts and the names of the columns that differ. Never an expected row,
never an expected value, never a key of an expected row. The expected outputs are in the lab's record and
are read only here.

A fault of the lab's own runner or of the cloud set-up (a call that fails, a table that cannot be read) is
not the agent's fault. It stops the conversion with the runner's own words. It is never fed back to the
agent as if its work were wrong, and it does not use up an attempt's feedback.

Step 8, a change in plain words, runs through the same code. The differences: the agent starts from the
files that were tested and checked in (put into its folder from the lab's own copy, fingerprints checked),
it is handed the change request, which goes before the decisions and the plan for the one thing it names,
and the result is compared with the expected outputs of the change. All outputs are compared, also those
the change should not move: that is the check that nothing else was touched. Plain code records which
files differ from the base.

Nobody edits what the agent wrote. The agent never marks its own work as passed.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import time
import uuid
from pathlib import Path

from factory.agent_files import AgentFiles
from factory.compare import compare, feedback_lines
from factory.conversion_check import DEFINITION, check_compiled, check_conversion, run_parameters
from factory.processes import ProcessStore, Refused, _write, clear, read_plain_file, sha256

RUN_TIMEOUT_SECONDS = 45 * 60
NORMAL_STOP = "UNSPECIFIED"
MAX_FILE_BYTES = 300_000
MAX_FEEDBACK_ITEMS = 25
# What plain code puts into the agent's folder before a conversion. The agent reads them; the lab never
# reads them back: it works from its own copies.
HANDED_OVER = ("plan.md", "plan.json", "decisions.json", "sources.json", "inventory.json")


def todays_inputs(store: ProcessStore, pid: str) -> list[dict]:
    """Every table and file today's workflows read that the chain does not write itself."""
    inv = store.inventory(pid) or {"workflows": []}
    written = {o["full_name"] for o in store.todays_outputs(pid)}
    seen, out = set(), []
    for w in inv["workflows"]:
        for kind, names in (("table", w.get("tables_read", [])), ("file", w.get("files_read", []))):
            for full in names:
                if full in written or full in seen:
                    continue
                seen.add(full)
                short = full.replace("\\", "/").rsplit("/", 1)[-1]
                out.append({"today": full, "kind": kind, "read_by": w["name"],
                            "stem": (short.rsplit(".", 1)[0] if kind == "file" else short).lower()})
    return out


def build_sources(store: ProcessStore, pid: str, found: dict, expected: list[dict] | None = None) -> dict:
    """What the agent is told about BigQuery: the source tables with their columns as plain code read them
    from BigQuery itself, which of today's inputs each one stands for, and the outputs to reproduce.
    A file or table today's workflows read that has no table in the source dataset stops the conversion:
    the owner's rule is that the person loads it as a table first."""
    record = store.get(pid)
    tables = {t["name"].lower(): t for t in found.get("tables", [])}
    inputs, missing = [], []
    for entry in todays_inputs(store, pid):
        table = tables.get(entry["stem"])
        if table is None:
            missing.append(entry["today"])
        else:
            inputs.append({"today": entry["today"], "kind": entry["kind"], "read_by": entry["read_by"],
                           "table": table["name"]})
    if missing:
        raise Refused("Today's workflows read " + ", ".join(missing) + f". The source dataset "
                      f"`{found.get('source_dataset', '')}` has no table of that name. Load it as a table first "
                      "(a file is loaded under its name without the ending).")
    stands_for = {i["table"] for i in inputs}
    return {
        # Only what the agent needs. Not the project, not the dataset the results go to, and no table of the
        # source dataset that is not one of today's inputs: a table that happened to hold an output of today's
        # workflows must not be on offer.
        "source_dataset": found.get("source_dataset", ""),
        "tables": [t for t in found.get("tables", []) if t["name"] in stands_for],
        "todays_inputs": inputs,
        "outputs_to_reproduce": [{"today": e["stands_for"], "kind": e["kind"], "written_by": e["workflow"]}
                                 for e in sorted(record["expected"] if expected is None else expected,
                                                 key=lambda e: (e["workflow"], e["stands_for"]))],
        "written_by_plain_code": "The settings file of the Dataform project (project, location, datasets, run "
                                 "parameters). You write the definitions only.",
    }


def prepare(store: ProcessStore, pid: str, agent: AgentFiles, loop, runner, found_sources: dict) -> dict:
    """Checks that a conversion may start and records it. Raises Refused with a plain reason otherwise."""
    record = store.get(pid)
    if not record["approval"]:
        raise Refused("Approve the plan first.")
    store.approved_plan(pid)                                   # raises when the lab's copy is not as approved
    if not record["decisions"]:
        raise Refused("Record your decisions on what the plan leaves open first. The convert agent is given them.")
    if not record["expected"]:
        raise Refused("Add the expected outputs first. Without them the result cannot be tested.")
    if store.checked_in(record) or record["changes"]:
        raise Refused("A result of this process is checked in. Converting from the plan again would put it "
                      "aside. Ask for a change (step 8), or start a new process to convert from the plan again.")
    changed = store.changed_inputs(pid)
    if changed:
        raise Refused("The uploaded files were changed after upload, so the conversion was not started: "
                      + ", ".join(changed[:5]))
    sources = build_sources(store, pid, found_sources)
    compared = {e["stands_for"] for e in record["expected"]}
    run = store.start_conversion(pid, {
        # An output of today's workflows without an expected file is not compared. Said plainly in the record.
        "outputs_not_compared": [o["name"] for o in store.todays_outputs(pid) if o["name"] not in compared],
        "agent": agent.name, "agent_files_fingerprint": agent.fingerprint,
        "conversation_id": f"{agent.name}-{uuid.uuid4()}", **loop.describe(), "runner": runner.describe(),
        "budget": {"max_model_calls": agent.max_model_calls, "max_total_tokens": agent.max_total_tokens},
        "max_attempts": 1 + agent.repair_turns,
        "plan_run_id": record["approval"]["run_id"], "decisions_sha256": record["decisions"]["sha256"],
        "expected": [{"name": e["name"], "stands_for": e["stands_for"], "sha256": e["sha256"]}
                     for e in record["expected"]],
    })
    run["sources"] = sources                                   # carried to run(); stored with the conversion
    # What plain code needs to check a compiled project. Never handed to the agent.
    run["runner_facts"] = {"project": found_sources.get("project", ""),
                           "source_dataset": sources["source_dataset"],
                           "target_dataset": found_sources.get("target_dataset", ""), "tables": sources["tables"]}
    return run


def prepare_change(store: ProcessStore, pid: str, agent: AgentFiles, loop, runner, found_sources: dict) -> dict:
    """Checks that a run of the open change may start and records it. Raises Refused otherwise."""
    record = store.get(pid)
    change = store.open_change(record)
    if change is None:
        raise Refused("Describe the change first.")
    store.approved_plan(pid)
    done = [c for c in record["checkins"] if c["status"] == "done"]
    if not done:
        raise Refused("Check in the result first. A change is made to a result that is checked in.")
    base_id = done[-1]["conversion"]
    base_files = store.conversion_files_checked(pid, base_id)       # raises when the lab's copy is not as tested
    have = {e["stands_for"] for e in change["expected"]}
    missing = [o["name"] for o in store.todays_outputs(pid) if o["name"] not in have]
    if missing:
        raise Refused("Add the expected outputs of the change first, for every output, also those the change "
                      "should not move: " + ", ".join(missing) + ".")
    changed = store.changed_inputs(pid)
    if changed:
        raise Refused("The uploaded files were changed after upload, so the change was not started: "
                      + ", ".join(changed[:5]))
    sources = build_sources(store, pid, found_sources, change["expected"])
    run = store.start_conversion(pid, {
        "kind": "change", "change_id": change["change_id"], "change_text": change["text"], "based_on": base_id,
        "base_files": {name: sha256(data) for name, data in sorted(base_files.items())},
        "outputs_not_compared": [],
        "agent": agent.name, "agent_files_fingerprint": agent.fingerprint,
        "conversation_id": f"{agent.name}-{uuid.uuid4()}", **loop.describe(), "runner": runner.describe(),
        "budget": {"max_model_calls": agent.max_model_calls, "max_total_tokens": agent.max_total_tokens},
        "max_attempts": 1 + agent.repair_turns,
        "plan_run_id": record["approval"]["run_id"], "decisions_sha256": record["decisions"]["sha256"],
        "expected": [{"name": e["name"], "stands_for": e["stands_for"], "sha256": e["sha256"]}
                     for e in change["expected"]],
    })
    run["sources"] = sources
    run["runner_facts"] = {"project": found_sources.get("project", ""),
                           "source_dataset": sources["source_dataset"],
                           "target_dataset": found_sources.get("target_dataset", ""), "tables": sources["tables"]}
    return run


def expected_of(record: dict, run: dict) -> list[dict]:
    """The expected outputs a run is tested with: the change's own set for a change, else the first set."""
    if run.get("kind") == "change":
        return next(c["expected"] for c in record["changes"] if c["change_id"] == run["change_id"])
    return record["expected"]


def changed_against_base(base: dict[str, str], now_files: dict[str, str]) -> dict:
    """Which files differ from the base a change started from. By plain code, from fingerprints."""
    return {"added": sorted(n for n in now_files if n not in base),
            "removed": sorted(n for n in base if n not in now_files),
            "changed": sorted(n for n in now_files if n in base and now_files[n] != base[n])}


def _hand_over(store: ProcessStore, pid: str, sources: dict, run: dict | None = None) -> dict[str, str]:
    """Puts the approved plan, the decisions, the sources and the inventory into the agent's folder, from
    the lab's own copies, and removes what an earlier conversion left there. For a change it also puts
    the change request there and the files the change starts from."""
    folder = store.folder(pid)
    record = store.get(pid)
    plan = store.approved_plan(pid)
    texts = {
        "plan.md": plan["document"], "plan.json": plan["data_text"],
        "decisions.json": json.dumps({
            "what_this_is": "The owner's decisions on what the plan leaves open. Where a decision and the plan "
                            "disagree, the decision wins. The plan was approved as written and is not edited.",
            "recorded_by": record["decisions"]["recorded_by"], "recorded_at": record["decisions"]["recorded_at"],
            "decisions": record["decisions"]["entries"]}, indent=1),
        "sources.json": json.dumps(sources, indent=1),
    }
    # Everything an earlier run or conversion left in the folder goes, except the uploaded files.
    for path in list(folder.iterdir()):
        if path.name != "input":
            clear(path)
    for name, text in texts.items():
        _write(folder / name, text)
    texts["inventory.json"] = store.refresh_workspace_inventory(pid)
    (folder / "dataform" / "definitions").mkdir(parents=True)
    if run is not None and run.get("kind") == "change":
        change = next(c for c in record["changes"] if c["change_id"] == run["change_id"])
        texts["change.json"] = json.dumps({
            "what_this_is": "A change asked for by the owner after the project in this folder was tested and "
                            "checked in. For the one thing it names, it goes before the decisions and before "
                            "the plan. Everything it does not name stays exactly as it is.",
            "id": change["change_id"], "change": change["text"], "asked_by": change["requested_by"],
            "asked_at": change["requested_at"], "the_project_as_it_stands_was_tested_in": run["based_on"]}, indent=1)
        _write(folder / "change.json", texts["change.json"])
        # The starting point: the files as they were tested, from the lab's own copy. The agent edits these,
        # so they are not among the handed-over files whose change would be reported.
        for name, data in store.conversion_files_checked(pid, run["based_on"]).items():
            _write(folder / name if name == "conversion.json" else folder / "dataform" / name, data)
    return texts


def _file_list(folder: Path, change: bool = False) -> str:
    lines = ([
        f"- `{folder / 'change.json'}` the change the owner asks for. For the one thing it names it goes before everything else.",
        f"- `{folder / 'dataform' / 'definitions'}` the project as it stands: the files that were tested and checked in.",
        f"- `{folder / 'conversion.json'}` what each of those files is for.",
    ] if change else []) + [
        f"- `{folder / 'plan.json'}` the approved plan as data. "
        + ("It describes the process before the change. For reference." if change else "This is the plan you build."),
        f"- `{folder / 'plan.md'}` the same plan as a document, with more words. Where the two differ, the data counts.",
        f"- `{folder / 'decisions.json'}` the owner's decisions. They go before the plan.",
        f"- `{folder / 'sources.json'}` the BigQuery tables you read from, with their columns, and the outputs to reproduce.",
        f"- `{folder / 'inventory.json'}` the inventory made by plain code from the workflow files.",
    ]
    for path in sorted((folder / "input").rglob("*")):
        if path.is_file():
            what = "a workflow file" if path.parent.name == "workflows" else "a note from the people who run the process"
            lines.append(f"- `{path}` {what}")
    return "\n".join(lines)


def _collect(folder: Path) -> tuple[dict[str, bytes], list[str]]:
    """What the agent wrote: every plain file under dataform/ and conversion.json. Links and oversized
    files are not taken and are reported."""
    files, unusable = {}, []
    root = folder / "dataform"
    if root.is_dir() and not root.is_symlink():
        for path in sorted(root.rglob("*")):
            rel = str(path.relative_to(root))
            if path.is_dir() and not path.is_symlink():
                continue
            data = read_plain_file(path, MAX_FILE_BYTES)
            if data is None or rel == "conversion.json" or len(rel) > 200:
                unusable.append("dataform/" + rel[:120])     # also: conversion.json belongs beside dataform/, not in it
            else:
                files[rel] = data
    data = read_plain_file(folder / "conversion.json", MAX_FILE_BYTES)
    if data is not None:
        files["conversion.json"] = data
    return files, unusable


def _cut(text: str, limit: int = 600) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit] + " ..."


def _feedback(attempt: dict, attempts_left: int) -> str:
    """The message the agent gets after a failed test. Built from the attempt's own record and nothing else."""
    lines = ["Plain code tested what you wrote. It does not pass yet.", ""]
    if attempt["unusable"]:
        lines += ["These are not plain files of a sane size and were not taken:"]
        lines += [f"- {name}" for name in attempt["unusable"]] + [""]
    if not attempt["check"]["ok"]:
        lines += ["The shape check found:"] + [f"- {p}" for p in attempt["check"]["problems"]] + [""]
    elif attempt["compile"] is not None and not attempt["compile"]["ok"]:
        lines += ["The project compiled, but plain code does not accept what it compiles to, so nothing was run:"
                  if attempt["compile"].get("not_accepted_by_plain_code") else
                  "Dataform could not compile the project:"]
        lines += [f"- {e.get('file') or 'project'}: {_cut(e.get('message', ''))}"
                  for e in attempt["compile"]["errors"][:MAX_FEEDBACK_ITEMS]] + [""]
    else:
        failed = [a for a in attempt["actions"] if a["state"] != "SUCCEEDED" and a["kind"] != "assertion"]
        tests = [a for a in attempt["actions"] if a["state"] != "SUCCEEDED" and a["kind"] == "assertion"]
        if attempt.get("not_run"):
            lines += ["Listed in conversion.json but not run as a model or as a test: "
                      + ", ".join(f"`{n}`" for n in attempt["not_run"][:MAX_FEEDBACK_ITEMS]) + ".", ""]
        if failed:
            lines += ["These models did not run in BigQuery (a model that depends on a failed one is skipped):"]
            lines += [f"- `{a['name']}`: {a['state']}. {_cut(a['failure'])}" for a in failed[:MAX_FEEDBACK_ITEMS]] + [""]
        if tests:
            lines += ["These tests of yours did not pass (a test fails when its query returns rows):"]
            lines += [f"- `{a['name']}`: {a['state']}. {_cut(a['failure'], 300)}" for a in tests[:MAX_FEEDBACK_ITEMS]] + [""]
        if attempt["comparisons"]:
            lines += ["Each output was compared with the expected output, every row and every column. You are "
                      "given counts and column names only:"]
            for c in attempt["comparisons"]:
                if c.get("result") is None:
                    lines.append(f"- `{c['model']}` (stands for {c['today']}): could not be read. {_cut(c['error'], 300)}")
                else:
                    lines += feedback_lines(c["today"], c["model"], c["result"])
            lines.append("")
    lines += ["Find the cause in the workflow files and the plan, then fix the files. Do not guess at values: "
              "you are never shown the expected rows. Keep conversion.json in step with the files.",
              f"Attempts left after this one: {attempts_left}."]
    return "\n".join(lines)


def _verdict(attempt: dict) -> str:
    """Why this attempt fails, in one sentence, or empty when it passes."""
    if attempt["unusable"]:
        return "Some of what was written is not a plain file."
    if not attempt["check"]["ok"]:
        return "The shape check found gaps."
    if attempt["compile"] is None:
        return "The project was not sent to BigQuery."
    if not attempt["compile"]["ok"]:
        return "Dataform could not compile the project."
    if any(a["state"] != "SUCCEEDED" and a["kind"] != "assertion" for a in attempt["actions"]):
        return "A model did not run in BigQuery."
    if attempt.get("not_run") or any(a["kind"] not in ("table", "assertion") for a in attempt["actions"]):
        return "Not everything that conversion.json lists was run as a model or as a test."
    if any(c.get("result") is None or not c["result"]["ok"] for c in attempt["comparisons"]) \
            or not attempt["comparisons"]:
        return "An output does not match the expected output."
    if any(a["state"] != "SUCCEEDED" for a in attempt["actions"]):
        return "The outputs match, but a test written by the agent did not pass."
    return ""


async def run(store: ProcessStore, pid: str, agent: AgentFiles, loop, runner, run: dict, on_event=None) -> dict:
    """Carries out a conversion that prepare() recorded. Always ends by writing the result into the record."""
    on_event = on_event or (lambda event: None)
    folder = store.folder(pid)
    started = time.monotonic()
    sources = run["sources"]
    tag = hashlib.sha256(pid.encode()).hexdigest()[:6]
    run.update(attempts=[], tokens={"prompt": 0, "cached": 0, "output": 0, "thoughts": 0, "total": 0})
    files: dict[str, bytes] = {}
    owner_reports: dict = {}
    state = {"stopped": "", "handed_over": {}}
    max_attempts = run["max_attempts"]
    try:
        record = store.get(pid)
        is_change = run.get("kind") == "change"
        expected = expected_of(record, run)
        expected_names = [e["stands_for"] for e in expected]
        plan = store.approved_plan(pid)["data"]
        state["handed_over"] = _hand_over(store, pid, sources, run)
        message = agent.task(process_name=record["name"], folder=str(folder),
                             file_list=_file_list(folder, is_change), max_attempts=str(max_attempts),
                             change_id=run.get("change_id", ""), change_text=run.get("change_text", ""))

        async def conversation() -> None:
            nonlocal message
            async with loop.session(agent, folder, run["conversation_id"], on_event) as session:
                for number in range(1, max_attempts + 1):
                    on_event({"kind": "turn", "name": f"attempt {number}: the agent writes"})
                    turn = await session.send(message)
                    for key in run["tokens"]:
                        run["tokens"][key] += turn["tokens"][key]
                    collected, unusable = _collect(folder)
                    files.clear()
                    files.update(collected)
                    attempt = {"number": number, "turn": turn, "unusable": unusable, "compile": None,
                               "actions": [], "comparisons": [], "prefix": "", "cloud": {},
                               "files": {name: sha256(data) for name, data in sorted(collected.items())},
                               "check": check_conversion(collected, plan, expected_names, sources,
                                                         run.get("change_id"))}
                    if is_change:
                        attempt["changed_against_base"] = changed_against_base(run["base_files"], attempt["files"])
                        differs = attempt["changed_against_base"]
                        if attempt["check"]["ok"] and not any(
                                n != "conversion.json" for names in differs.values() for n in names):
                            attempt["check"] = {"ok": False, "counts": attempt["check"]["counts"], "problems": [
                                "No definition file differs from the project as it stood, so the change was not "
                                "made. If the change cannot be carried out in this project, say why in your reply; "
                                "a person will read it."]}
                    run["attempts"].append(attempt)
                    # Kept for the record: only files whose names the shape check accepts.
                    keep = {n: d for n, d in collected.items() if n == "conversion.json" or DEFINITION.fullmatch(n)}
                    files.clear()
                    files.update(keep)
                    store.save_attempt_files(pid, run["run_id"], number, keep)
                    if turn["stop_reason"] != NORMAL_STOP:
                        attempt["verdict"] = "The loop stopped the agent."
                        state["stopped"] = f"The loop stopped the agent: {turn['stop_reason']}."
                        return
                    if attempt["check"]["ok"] and not unusable:
                        on_event({"kind": "turn", "name": f"attempt {number}: compiled and run in BigQuery"})
                        attempt["prefix"] = f"p{tag}_{run['run_id'].replace('convert-', 'c')}a{number}_{secrets.token_hex(2)}"
                        await asyncio.to_thread(_test, store, pid, runner, attempt, collected, expected,
                                                owner_reports, run["runner_facts"])
                        if attempt.get("runner_error"):
                            attempt["verdict"] = "The test could not be run. This is not the agent's fault."
                            state["stopped"] = ("The test could not be run, so the conversion was stopped. This is a "
                                                "fault of the lab's runner or of the cloud set-up, not of the agent's "
                                                "work: " + attempt["runner_error"])
                            return
                    attempt["verdict"] = _verdict(attempt)
                    if not attempt["verdict"]:
                        return
                    if number < max_attempts:
                        message = _feedback(attempt, max_attempts - number - 1)
                        attempt["feedback_sent"] = message

        await asyncio.wait_for(conversation(), timeout=RUN_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        state["stopped"] = f"Stopped after {RUN_TIMEOUT_SECONDS // 60} minutes."
    except asyncio.CancelledError:
        state["stopped"] = "The server stopped while the agent was working."
    except Exception as err:                              # recorded and shown, never swallowed
        state["stopped"] = f"{type(err).__name__}: {err}"[:500]

    try:
        reason = _judge(store, pid, loop, run, folder, state)
    except Exception as err:                              # the judging itself must never leave a run open
        reason = f"The conversion could not be judged ({type(err).__name__}: {err})."[:500]
    run.update(status="failed" if reason else "passed", reason=reason, seconds=round(time.monotonic() - started, 1))
    try:
        return store.finish_conversion(pid, run, files, owner_reports)
    except Exception as err:                              # whatever happens, the conversion does not stay open
        return store.close_conversion(pid, run["run_id"], f"The conversion could not be stored "
                                      f"({type(err).__name__}: {err})."[:300])


# Words of a failed action that mean the cloud set-up is at fault, not the agent's SQL.
SET_UP_FAULT = ("permission to generate tokens", "iam.serviceaccounts.actas", "serviceaccounttokencreator",
                "service account user")


def _test(store: ProcessStore, pid: str, runner, attempt: dict, collected: dict[str, bytes], expected: list[dict],
          owner_reports: dict, facts: dict) -> None:
    """Step 6 for one attempt: compile, run, read, compare. Blocking; called off the event loop."""
    conversion_text = collected["conversion.json"].decode("utf-8")
    conversion = json.loads(conversion_text)
    definitions = {name: data.decode("utf-8") for name, data in collected.items() if name != "conversion.json"}
    try:
        result = runner.run(definitions, run_parameters(conversion_text), attempt["prefix"],
                            accept=lambda compiled: check_compiled(compiled, conversion, facts))
    except Exception as err:
        attempt["runner_error"] = f"{type(err).__name__}: {err}"[:600]
        return
    attempt["cloud"] = result.get("refs", {})
    attempt["compile"] = {"ok": bool(result.get("compiled")), "errors": result.get("compile_errors", []),
                          "not_accepted_by_plain_code": bool(result.get("not_accepted"))}
    attempt["actions"] = result.get("actions", [])
    if not attempt["compile"]["ok"]:
        return
    for action in attempt["actions"]:
        if any(words in action["failure"].lower() for words in SET_UP_FAULT):
            attempt["runner_error"] = f"{action['canonical']}: {action['failure']}"[:600]
            return
    # Everything conversion.json lists must really have run: every model, and every test as a test.
    ran_as = {a["canonical"]: a["kind"] for a in attempt["actions"]}
    tests = {str(t["file"]).rsplit("/", 1)[-1].removesuffix(".sqlx") for t in conversion["tests"]}
    attempt["not_run"] = sorted([m["name"] for m in conversion["models"] if ran_as.get(m["name"]) != "table"]
                                + [t for t in tests if ran_as.get(t) != "assertion"])
    ran = {a["canonical"]: a for a in attempt["actions"]}
    by_output = {o["today"]: o for o in conversion["outputs"]}
    reports = owner_reports.setdefault(f"attempt-{attempt['number']}", {})
    for entry in sorted(expected, key=lambda e: (e["workflow"], e["stands_for"])):
        claim = by_output[entry["stands_for"]]
        comparison = {"today": entry["stands_for"], "model": claim["model"], "result": None, "error": ""}
        attempt["comparisons"].append(comparison)
        action = ran.get(claim["model"])
        if action is None or action["state"] != "SUCCEEDED":
            comparison["error"] = "The model did not run." if action else "No such model was run."
            continue
        try:
            expected_columns, expected_rows = store.expected_rows(pid, entry)
            actual_columns, actual_rows = runner.read(action["name"])
            for_agent, for_owner = compare(expected_columns, expected_rows, actual_columns, actual_rows,
                                           claim.get("key") or None)
        except Exception as err:
            # Reading a table that ran, or reading the lab's own expected file, failed. Not the agent's doing,
            # and the words of such an error are never passed on to the agent.
            comparison["error"] = "The lab could not read this output."
            attempt["runner_error"] = f"{entry['stands_for']}: {type(err).__name__}: {err}"[:600]
            return
        comparison["result"] = for_agent
        reports[entry["stands_for"]] = {"model": claim["model"], "table": action["name"], **for_owner}


def _judge(store: ProcessStore, pid: str, loop, run: dict, folder: Path, state: dict) -> str:
    """Returns the reason the conversion fails, or an empty text when it passes."""
    root = folder.resolve()
    allowed = [root] + [p.resolve() for p in loop.own_folders(run["conversation_id"])]

    def inside(path: str) -> bool:
        if "\x00" in path:
            return False
        real = Path(path).resolve()
        return any(real == a or a in real.parents for a in allowed)

    strayed = sorted({c["path"] for a in run["attempts"] for c in a["turn"]["tool_calls"]
                      if c["path"].startswith("/") and not inside(c["path"])})
    run["file_calls_outside_its_folders"] = strayed
    # The files plain code handed over. A change is recorded and does not matter for the test: the lab
    # works from its own copies. Reported so that it is seen.
    run["handed_over_files_changed"] = sorted(
        name for name, text in state["handed_over"].items()
        if (read_plain_file(folder / name, 5_000_000) or b"") != text.encode("utf-8"))
    try:
        seen = loop.evidence(run["conversation_id"])
        asked = seen.get("files_viewed", []) + seen.get("files_written", [])
        seen["asked_for_outside_its_folders"] = sorted(x for x in asked if not inside(x))
        for key in ("files_viewed", "files_written"):
            seen[key] = [str(Path(x).resolve().relative_to(root)) if root in Path(x).resolve().parents else x
                         for x in seen.get(key, [])]
        run["evidence_from_the_loops_transcript"] = seen
    except Exception as err:                              # evidence is extra; never fail a conversion over it
        run["evidence_from_the_loops_transcript"] = {"transcript_found": False,
                                                     "error": f"{type(err).__name__}: {err}"[:200]}
    changed = store.changed_inputs(pid)
    last = run["attempts"][-1] if run["attempts"] else None
    if state["stopped"]:
        return state["stopped"]
    if strayed:
        return "The agent reached files outside its own folders: " + ", ".join(Path(x).name for x in strayed[:5])
    if changed:
        return "The agent's input files are not as uploaded: " + ", ".join(changed[:5])
    if last is None:
        return "The agent did not get as far as writing anything."
    if last["verdict"]:
        return (f"Not passed after {len(run['attempts'])} of {run['max_attempts']} attempts. Last attempt: "
                f"{last['verdict']} A person takes over from here.")
    return ""
