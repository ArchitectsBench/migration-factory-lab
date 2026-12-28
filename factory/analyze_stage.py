"""Step 3 of the factory: one run of the analyze agent on one process. The order is kept here, in plain code.

What "one run" means in this lab: one new conversation with the loop, in which the code sends the fixed
task message and, only if the plan check finds gaps in shape or coverage, at most the number of repair
messages the agent's file allows. A repair message is made by code from the check's own findings and from
nothing else. Nobody edits what the agent wrote. A run passes only when both files exist, the loop stopped
by itself and not on a budget, and the plan check finds nothing.

The agent never marks its own work as passed: this code copies its files into the lab's record, checks
them, and writes the result.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from pathlib import Path

from factory.agent_files import AgentFiles
from factory.plan_check import check_plan
from factory.processes import ProcessStore, Refused, clear, read_plain_file

RUN_TIMEOUT_SECONDS = 20 * 60
NORMAL_STOP = "UNSPECIFIED"
MAX_OUTPUT_BYTES = 500_000


def _file_list(folder: Path) -> str:
    lines = []
    for path in sorted((folder / "input").rglob("*")):
        if path.is_file():
            what = "a workflow file" if path.parent.name == "workflows" else "a note from the people who run the process"
            lines.append(f"- `{path}` {what}")
    lines.append(f"- `{folder / 'inventory.json'}` the inventory made by plain code from the workflow files")
    return "\n".join(lines)


def _repair_message(problems: list[str], missing: list[str]) -> str:
    lines = ["Plain code checked what you wrote. It is not complete yet. Fix exactly these points, in the files, "
             "and keep the document and the data in step with each other. Do not change anything else.", ""]
    lines += [f"- The file {name} is missing, empty or not plain text." for name in missing]
    lines += [f"- {p}" for p in problems]
    return "\n".join(lines)


def prepare(store: ProcessStore, pid: str, agent: AgentFiles, loop) -> dict:
    """Checks that a run may start and records it. Raises Refused with a plain reason otherwise."""
    record = store.get(pid)
    if not record["inventory"]:
        raise Refused("Upload at least one workflow file first.")
    changed = store.changed_inputs(pid)
    if changed:
        raise Refused("The uploaded files were changed after upload, so the run was not started: "
                      + ", ".join(changed[:5]))
    return store.start_run(pid, {
        "agent": agent.name, "agent_files_fingerprint": agent.fingerprint,
        "conversation_id": f"{agent.name}-{uuid.uuid4()}", **loop.describe(),
        "budget": {"max_model_calls": agent.max_model_calls, "max_total_tokens": agent.max_total_tokens},
    })


def _collect(folder: Path, agent: AgentFiles) -> tuple[dict[str, bytes], list[str]]:
    """Takes what the agent wrote. Only plain files of a sane size count; a link or a folder does not."""
    outputs, unusable = {}, []
    for name in agent.outputs:
        data = read_plain_file(folder / name, MAX_OUTPUT_BYTES)
        if data is None:
            unusable.append(name)
        elif name.endswith(".md") and (not data.strip() or not _is_text(data)):
            unusable.append(name)
        else:
            outputs[name] = data
    return outputs, unusable


def _is_text(data: bytes) -> bool:
    try:
        data.decode("utf-8")
        return True
    except UnicodeError:
        return False


async def run(store: ProcessStore, pid: str, agent: AgentFiles, loop, run: dict, on_event=None) -> dict:
    """Carries out a run that prepare() recorded. Always ends by writing the result into the lab's record."""
    on_event = on_event or (lambda event: None)
    folder = store.folder(pid)
    started = time.monotonic()
    not_yet = {"ok": False, "problems": ["The agent did not get as far as writing a plan."], "counts": {}}
    run.update(turns=[], tokens={"prompt": 0, "cached": 0, "output": 0, "thoughts": 0, "total": 0}, check=not_yet)
    outputs: dict[str, bytes] = {}
    state = {"stopped": "", "unusable": list(agent.outputs)}
    try:
        for name in agent.outputs:                       # what an earlier run left behind is in the record
            clear(folder / name)
        inventory_text = store.refresh_workspace_inventory(pid)
        inventory = store.inventory(pid)
        first_message = agent.task(process_name=store.get(pid)["name"], folder=str(folder),
                                   file_list=_file_list(folder), inventory_json=inventory_text)

        async def conversation() -> None:
            message = first_message
            async with loop.session(agent, folder, run["conversation_id"], on_event) as session:
                for turn_number in range(1 + agent.repair_turns):
                    kind = "task" if turn_number == 0 else "repair"
                    on_event({"kind": "turn", "name": kind})
                    turn = await session.send(message)
                    run["turns"].append({"kind": kind, **turn})
                    for key in run["tokens"]:
                        run["tokens"][key] += turn["tokens"][key]
                    collected, state["unusable"] = _collect(folder, agent)
                    outputs.clear()
                    outputs.update(collected)
                    run["check"] = (check_plan(outputs["plan.json"].decode("utf-8", errors="replace"), inventory)
                                    if "plan.json" in outputs else not_yet)
                    if turn["stop_reason"] != NORMAL_STOP:
                        state["stopped"] = f"The loop stopped the agent: {turn['stop_reason']}."
                        return
                    if not state["unusable"] and run["check"]["ok"]:
                        return
                    message = _repair_message(run["check"]["problems"] if "plan.json" in outputs else [],
                                              state["unusable"])

        await asyncio.wait_for(conversation(), timeout=RUN_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        state["stopped"] = f"Stopped after {RUN_TIMEOUT_SECONDS // 60} minutes."
    except asyncio.CancelledError:
        state["stopped"] = "The server stopped while the agent was working."
    except Exception as err:                              # recorded and shown, never swallowed
        state["stopped"] = f"{type(err).__name__}: {err}"[:500]

    try:
        reason = _judge(store, pid, agent, loop, run, folder, state)
    except Exception as err:                              # the judging itself must never leave a run open
        reason = f"The run could not be judged ({type(err).__name__}: {err})."[:500]
    run.update(status="failed" if reason else "passed", reason=reason, seconds=round(time.monotonic() - started, 1))
    return store.finish_run(pid, run, outputs)            # what was written is kept also when the run fails


def _judge(store: ProcessStore, pid: str, agent: AgentFiles, loop, run: dict, folder: Path, state: dict) -> str:
    """Returns the reason the run fails, or an empty text when it passes."""
    root = folder.resolve()
    allowed = [root] + [p.resolve() for p in loop.own_folders(run["conversation_id"])]

    def inside(path: str) -> bool:
        if "\x00" in path:
            return False
        real = Path(path).resolve()
        return any(real == a or a in real.parents for a in allowed)

    # Every file call the loop reported must be inside the process folder or the run's own two folders.
    strayed = sorted({c["path"] for t in run["turns"] for c in t["tool_calls"]
                      if c["path"].startswith("/") and not inside(c["path"])})
    run["file_calls_outside_its_folders"] = strayed
    run["other_files"] = store.extra_files(pid, agent.outputs)
    try:
        seen = loop.evidence(run["conversation_id"])
        # What the model asked for outside its folders, whether or not the library let it through.
        asked = seen.get("files_viewed", []) + seen.get("files_written", [])
        seen["asked_for_outside_its_folders"] = sorted(x for x in asked if not inside(x))
        for key in ("files_viewed", "files_written"):
            seen[key] = [str(Path(x).resolve().relative_to(root)) if root in Path(x).resolve().parents else x
                         for x in seen.get(key, [])]
        run["evidence_from_the_loops_transcript"] = seen
    except Exception as err:                              # evidence is extra; never fail a run over it
        run["evidence_from_the_loops_transcript"] = {"transcript_found": False,
                                                     "error": f"{type(err).__name__}: {err}"[:200]}
    changed = store.changed_inputs(pid)
    if state["stopped"]:
        return state["stopped"]
    if strayed:
        return "The agent reached files outside its own folders: " + ", ".join(Path(x).name for x in strayed[:5])
    if changed:
        return "The agent's input files are not as uploaded: " + ", ".join(changed[:5])
    if state["unusable"]:
        return "Missing, empty or not a plain text file: " + ", ".join(state["unusable"]) + "."
    if not run["check"]["ok"]:
        return "The plan did not pass the check, also after the allowed repair."
    return ""
