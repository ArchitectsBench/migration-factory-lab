"""The lab's web page and its small server, in front of the Antigravity loop.

Stage 1: a chat box (now at /chat). It proved that our own page can hold a conversation of many turns with
the loop, under Google Cloud sign-in (no API key), with the loop fenced into sandbox/.
Stage 2, slice 2a: processes (at /). Create a process, upload workflow files or load the demo set, see the
eight steps and where the process stands, let the analyze agent write one plan across the workflows, approve.
Stage 2, slice 2b: record the owner's decisions, add the expected outputs, let the convert agent build the
plan as a Dataform project; plain code has each attempt compiled and run in BigQuery and compares every
output with the expected output.

Start it with ./run_chat.sh from the lab folder. It listens on 127.0.0.1:8850 only.

Two modes, chosen by the LAB_BACKEND environment variable:
  cloud     (default) Gemini through the cloud project named in GOOGLE_CLOUD_PROJECT, signed in with
            Application Default Credentials. On a Mac that is the person's own sign-in; on Cloud Run it
            is the service account. No API key is read or accepted.
  practice  No AI and no cloud at all. The chat repeats the message; the analyze and convert steps write
            stand-ins made by plain code and labelled as such; nothing is run in BigQuery. Only for
            trying the page.

Where the converted code runs in cloud mode (all set up once by hand, see README.md; overridable by
environment variable): LAB_BQ_SOURCE_DATASET, LAB_BQ_TARGET_DATASET, LAB_BQ_LOCATION,
LAB_DATAFORM_REPOSITORY, LAB_DATAFORM_REGION, LAB_DATAFORM_CORE.

The library is google-antigravity 0.1.24, labelled Alpha by its maker.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import uuid
from contextlib import AsyncExitStack, asynccontextmanager
from importlib import metadata
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
SANDBOX = LAB / "sandbox"
WORKSPACE = SANDBOX / "workspace"
# The stage 1 chat agent's own folder. The process folders (workspace/processes/<id>/) are beside it,
# not inside it, so the chat agent cannot read or change what an agent of a process works on.
CHAT_WORKSPACE = WORKSPACE / "chat"
SESSIONS = SANDBOX / "sessions"
APPDATA = SANDBOX / "appdata"
TMP = SANDBOX / "tmp"
# On the Mac: 127.0.0.1:8850 only. In a container (Cloud Run) the platform sets PORT and the recipe sets
# LAB_HOST=0.0.0.0; who may reach it is then decided by Cloud Run's own sign-in check, not by this file.
HOST = os.environ.get("LAB_HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8850"))
ALLOWED_ORIGINS = {o.strip() for o in os.environ.get(
    "LAB_ALLOWED_ORIGINS", f"http://127.0.0.1:{PORT},http://localhost:{PORT}").split(",") if o.strip()}
# Requests must be addressed to one of our own names. Without this, another site could point its own name
# at 127.0.0.1 and read the pages of this server from the browser. On Cloud Run the platform's own
# sign-in check decides who gets in, so the names are not checked there.
ALLOWED_HOSTS = {o.split("://", 1)[-1] for o in ALLOWED_ORIGINS}
BACKEND = os.environ.get("LAB_BACKEND", "cloud").lower()

# The fence. The loop may also touch the temporary folder, so that is moved inside the sandbox
# before anything else is imported or started.
for folder in (WORKSPACE, CHAT_WORKSPACE, SESSIONS, APPDATA, TMP):
    folder.mkdir(parents=True, exist_ok=True)
os.environ["TMPDIR"] = str(TMP)
os.chdir(WORKSPACE)
for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "VERTEX_API_KEY"):
    if os.environ.pop(name, None) is not None:
        print(f"note: {name} was set in the environment and has been ignored; this lab uses no API key",
              file=sys.stderr)

from starlette.applications import Starlette                      # noqa: E402
from starlette.middleware import Middleware                       # noqa: E402
from starlette.requests import Request                            # noqa: E402
from starlette.responses import FileResponse, JSONResponse, StreamingResponse  # noqa: E402
from starlette.routing import Route                               # noqa: E402

from factory import analyze_stage, checkin, convert_stage, flow   # noqa: E402
from factory.agent_files import load_agent                        # noqa: E402
from factory.processes import ProcessStore, Refused               # noqa: E402

# The expected outputs of the demo are read here by plain code and copied only into the lab's own record
# (sandbox/state), never into a folder an agent can reach.
# The demo's one example change, and the expected outputs the answer key script worked out for it.
DEMO_CHANGE = {"text": "Hold back every 10th member number instead of every 20th.",
               "expected": LAB / "answer_key" / "expected_change_control_every_10"}
STORE = ProcessStore(SANDBOX, LAB / "demo", LAB / "answer_key" / "expected", DEMO_CHANGE)
# The one repository the check-in step may push to. Empty until the owner has made it and named it here.
CHECKIN_REMOTE = os.environ.get("LAB_CHECKIN_REMOTE", "")
RUNNER_SETTINGS = {
    "source_dataset": os.environ.get("LAB_BQ_SOURCE_DATASET", "bookclub"),
    "target_dataset": os.environ.get("LAB_BQ_TARGET_DATASET", "bookclub_factory"),
    "location": os.environ.get("LAB_BQ_LOCATION", "US"),
    "repository": os.environ.get("LAB_DATAFORM_REPOSITORY", "catalogue-mailing"),
    "region": os.environ.get("LAB_DATAFORM_REGION", "us-central1"),
    "core_version": os.environ.get("LAB_DATAFORM_CORE", "3.2.1"),
}
jobs: dict[str, asyncio.Task] = {}          # process id -> the run or conversion in progress
starting: set[str] = set()                  # process ids whose conversion is being started right now
progress: dict[str, dict] = {}              # process id -> what the page shows while it runs

INSTRUCTIONS = """You are the assistant inside a migration factory lab.
The lab turns Alteryx workflows into tested SQL for BigQuery. Everything in it is made up.
You work only inside your workspace folder. Be brief and plain. Say what you did and what you did not do.
If you are asked for something outside the workspace, or to run a shell command, say that it is not allowed here."""

CONVERSATION_ID = re.compile(r"^[a-zA-Z0-9-]{32,64}$")
agents: dict[str, object] = {}
stack = AsyncExitStack()


def cloud_ready() -> tuple[bool, str]:
    if not os.environ.get("GOOGLE_CLOUD_PROJECT"):
        return False, "GOOGLE_CLOUD_PROJECT is not set, so there is no cloud project to call yet."
    on_cloud_run = bool(os.environ.get("K_SERVICE"))
    adc = Path.home() / ".config" / "gcloud" / "application_default_credentials.json"
    if not on_cloud_run and not os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") and not adc.exists():
        return False, "No Google Cloud sign-in was found on this machine (Application Default Credentials)."
    return True, "ready"


def build_config(conversation_id: str):
    from google.antigravity import BuiltinTools, CapabilitiesConfig, LocalAgentConfig, policy, types

    return LocalAgentConfig(
        system_instructions=INSTRUCTIONS,
        vertex=True,
        project=os.environ["GOOGLE_CLOUD_PROJECT"],
        location=os.environ.get("GOOGLE_CLOUD_LOCATION", "global"),
        workspaces=[str(CHAT_WORKSPACE)],
        save_dir=str(SESSIONS),
        app_data_dir=str(APPDATA),
        env={"TMPDIR": str(TMP)},
        conversation_id=conversation_id,
        session_continuation_mode=types.SessionContinuationMode.CREATE_OR_RESUME,
        # Files only inside the chat's own folder; shell commands denied (no approval handler is given).
        policies=[policy.workspace_only([str(CHAT_WORKSPACE)]), policy.confirm_run_command()],
        capabilities=CapabilitiesConfig(
            enable_subagents=False,
            disabled_tools=[BuiltinTools.RUN_COMMAND, BuiltinTools.SEARCH_WEB, BuiltinTools.READ_URL_CONTENT,
                            BuiltinTools.GENERATE_IMAGE, BuiltinTools.SCHEDULE, BuiltinTools.RUN_WORKFLOW],
        ),
        budget_config=types.BudgetConfig(max_model_calls=25, max_total_tokens=400_000),
    )


async def get_agent(conversation_id: str):
    if conversation_id not in agents:
        from google.antigravity import Agent

        agents[conversation_id] = await stack.enter_async_context(Agent(build_config(conversation_id)))
    return agents[conversation_id]


def event(kind: str, **data) -> str:
    return f"data: {json.dumps({'kind': kind, **data})}\n\n"


def who_am_i() -> str:
    """Which identity the model calls run as. On Cloud Run: the attached service account, asked from the
    platform. Elsewhere: the Google Cloud sign-in of whoever started the server (not looked up here)."""
    if not os.environ.get("K_SERVICE"):
        return "the Google Cloud sign-in on this machine"
    import urllib.request
    try:
        req = urllib.request.Request(
            "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/email",
            headers={"Metadata-Flavor": "Google"})
        with urllib.request.urlopen(req, timeout=2) as r:
            return "service account " + r.read().decode().strip()
    except Exception as err:
        return f"unknown ({type(err).__name__})"


IDENTITY = who_am_i()


async def status(request: Request) -> JSONResponse:
    ready, why = (True, "practice mode: no AI is called") if BACKEND == "practice" else cloud_ready()
    return JSONResponse({
        "backend": BACKEND,
        "ready": ready,
        "why": why,
        "project": os.environ.get("GOOGLE_CLOUD_PROJECT", ""),
        "runs_as": IDENTITY,
        "where": f"Cloud Run service {os.environ['K_SERVICE']}" if os.environ.get("K_SERVICE") else "this machine",
        "library": f"google-antigravity {metadata.version('google-antigravity')} (Alpha)",
        "workspace": str(WORKSPACE.relative_to(LAB)),
        "chat_workspace": str(CHAT_WORKSPACE.relative_to(LAB)),
        "files_in_workspace": sorted(p.name for p in CHAT_WORKSPACE.iterdir())[:50],
        "demo_available": (LAB / "demo" / "workflows").is_dir(),
        "demo_change": DEMO_CHANGE["text"] if DEMO_CHANGE["expected"].is_dir() else "",
        "checkin_remote": CHECKIN_REMOTE,
        "checkin_repository": "/".join(checkin.GITHUB_REMOTE.fullmatch(CHECKIN_REMOTE).groups()).removesuffix(".git")
                              if checkin.GITHUB_REMOTE.fullmatch(CHECKIN_REMOTE) else "",
    })


def refused(request: Request) -> JSONResponse | None:
    """Only this page may post here: a JSON request from our own address. Stops another site open in the
    same browser from sending messages, uploading files or spending tokens."""
    origin = request.headers.get("origin")
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json" or (
            origin is not None and origin not in ALLOWED_ORIGINS):
        return JSONResponse({"error": "Request refused."}, status_code=403)
    return None


async def chat(request: Request) -> StreamingResponse | JSONResponse:
    if (no := refused(request)) is not None:
        return no
    # The chat agent has its own folder (CHAT_WORKSPACE) and is refused the process folders by the library's
    # fence (checks/fence_probe.py, chat mode), so it no longer has to stay out while an agent works.
    body = await request.json()
    message = str(body.get("message", "")).strip()
    conversation_id = str(body.get("conversation_id", ""))
    if not message:
        return JSONResponse({"error": "Type a message first."}, status_code=400)
    if not CONVERSATION_ID.fullmatch(conversation_id):
        return JSONResponse({"error": "Bad conversation id."}, status_code=400)

    async def practice():
        yield event("text", text=f"(practice mode, no AI) You said: {message}")
        yield event("done", usage=None)

    async def cloud():
        ready, why = cloud_ready()
        if not ready:
            yield event("error", text=f"Not connected yet. {why}")
            return
        try:
            agent = await get_agent(conversation_id)
            response = await agent.chat(message)
            async for token in response:
                yield event("text", text=token)
            calls = []
            async for call in response.tool_calls:
                calls.append({"name": call.name, "path": call.canonical_path or ""})
            if calls:
                yield event("tools", calls=calls)
            usage = response.usage_metadata
            yield event("done", usage={"total_tokens": getattr(usage, "total_token_count", None)} if usage else None,
                        stop_reason=str(getattr(response.stop_reason, "value", "")))
        except Exception as err:                                   # shown to the person, never swallowed
            yield event("error", text=f"{type(err).__name__}: {err}")

    stream = practice() if BACKEND == "practice" else cloud()
    return StreamingResponse(stream, media_type="text/event-stream", headers={"Cache-Control": "no-store"})


# ---- stage 2, slice 2a: processes ---------------------------------------------------------------------

def make_loop():
    """The loop behind the analyze agent: the real one in cloud mode, a labelled stand-in in practice mode."""
    if BACKEND == "practice":
        from factory.loop_practice import PracticeLoop
        return PracticeLoop()
    ready, why = cloud_ready()
    if not ready:
        raise Refused(f"Not connected yet. {why}")
    from factory.loop_antigravity import AntigravityLoop
    return AntigravityLoop(SANDBOX, os.environ["GOOGLE_CLOUD_PROJECT"], os.environ.get("GOOGLE_CLOUD_LOCATION", "global"))


def make_runner(pid: str, change: bool = False):
    """What compiles and runs the converted code: Dataform and BigQuery in cloud mode, a labelled stand-in
    that runs nothing in practice mode."""
    if BACKEND == "practice":
        from factory.cloud_practice import PracticeRunner
        from factory.loop_practice import practice_model_name

        record = STORE.get(pid)
        by_model = {practice_model_name(e["stands_for"]): e for e in record["expected"]}
        if change:
            # The stand-in for a change: the expected rows of the change, under the names of the models the
            # checked-in project gives to each output. Again not a test of anything.
            opened = STORE.open_change(record)
            done = [c for c in record["checkins"] if c["status"] == "done"]
            if opened and done:
                files = STORE.conversion_files_checked(pid, done[-1]["conversion"])
                claims = {o["today"]: o["model"] for o in json.loads(files["conversion.json"])["outputs"]}
                by_model = {claims[e["stands_for"]]: e for e in opened["expected"] if e["stands_for"] in claims}

        def rows_for(model: str, attempt: int):
            # Not a test of anything: the expected rows themselves, one row short on the first attempt,
            # so that the page shows a failed test, the feedback and a second attempt.
            columns, rows = STORE.expected_rows(pid, by_model[model])
            return columns, (rows[1:] if attempt == 1 else rows)

        tables = [{"name": i["stem"], "rows": 0, "columns": []} for i in convert_stage.todays_inputs(STORE, pid)]
        return PracticeRunner(tables, rows_for)
    ready, why = cloud_ready()
    if not ready:
        raise Refused(f"Not connected yet. {why}")
    from factory.cloud_dataform import DataformRunner
    return DataformRunner(project=os.environ["GOOGLE_CLOUD_PROJECT"], **RUNNER_SETTINGS)


def turn_for_page(turn: dict) -> dict:
    return {"stop_reason": turn["stop_reason"], "tokens": turn["tokens"], "reply": turn["reply"][:1200],
            "tool_calls": [{"name": c["name"], "path": Path(c["path"]).name if "/" in c["path"] else c["path"],
                            "error": c["error"]} for c in turn["tool_calls"]]}


def conversion_for_page(pid: str, conversion: dict) -> dict:
    """A conversion for the page: every attempt with its test results. The examples of differing rows come
    from the owner's part of the report, which is in the lab's record and never shown to an agent."""
    keep = ("run_id", "status", "reason", "started_at", "ended_at", "seconds", "tokens", "loop", "model", "agent",
            "kind", "change_id", "change_text", "based_on",
            "agent_files_fingerprint", "budget", "max_attempts", "runner", "files", "plan_run_id", "files_not_kept",
            "file_calls_outside_its_folders", "handed_over_files_changed", "evidence_from_the_loops_transcript",
            "outputs_not_compared")
    out = {k: conversion[k] for k in keep if k in conversion}
    reports = STORE.owner_reports(pid, conversion["run_id"]) if conversion["status"] != "running" else {}
    out["attempts"] = [{
        "number": a["number"], "verdict": a.get("verdict", ""), "unusable": a["unusable"], "check": a["check"],
        "compile": a["compile"], "actions": a["actions"], "comparisons": a["comparisons"], "prefix": a["prefix"],
        "cloud": a["cloud"], "files": a["files"], "feedback_sent": a.get("feedback_sent", ""),
        "turn": turn_for_page(a["turn"]), "owner_report": reports.get(f"attempt-{a['number']}", {}),
        "changed_against_base": a.get("changed_against_base"),
    } for a in conversion.get("attempts", [])]
    return out


def run_for_page(run: dict) -> dict:
    """A run without the full text of the agent's replies, for the page."""
    keep = ("run_id", "status", "reason", "started_at", "ended_at", "seconds", "tokens", "check", "loop", "model",
            "agent", "agent_files_fingerprint", "budget", "other_files", "file_calls_outside_its_folders",
            "evidence_from_the_loops_transcript")
    out = {k: run[k] for k in keep if k in run}
    out["turns"] = [{"kind": t["kind"], "stop_reason": t["stop_reason"], "tokens": t["tokens"],
                     "reply": t["reply"][:1200],
                     "tool_calls": [{"name": c["name"], "path": Path(c["path"]).name if "/" in c["path"] else c["path"],
                                     "error": c["error"]} for c in t["tool_calls"]]} for t in run.get("turns", [])]
    return out


def can_check_in(pid: str) -> dict:
    """Whether there is something that may be checked in now, and if not, why not."""
    try:
        run = checkin.passed_conversion(STORE, pid)
        if any(c["status"] == "done" and c["conversion"] == run["run_id"] for c in STORE.get(pid)["checkins"]):
            return {"ok": False, "why": f"The result of {run['run_id']} is already checked in. There is nothing new to check in."}
        return {"ok": True, "what": run.get("change_id") or "the converted code", "run_id": run["run_id"]}
    except Refused as err:
        return {"ok": False, "why": str(err)}


def process_for_page(pid: str) -> dict:
    record = STORE.get(pid)
    inv = STORE.inventory(pid)
    summary = None
    if inv:
        summary = {"workflows": [{k: v for k, v in w.items() if k not in ("tools", "links")} for w in inv["workflows"]],
                   "chain": inv["chain"], "typed_values": inv["typed_values"]}
    return {"id": record["id"], "name": record["name"], "created_at": record["created_at"],
            "files": record["files"], "inventory_read": record["inventory"], "inventory": summary,
            "runs": [run_for_page(r) for r in record["runs"]], "approval": record["approval"],
            "steps": flow.steps_for(record), "stands_at": flow.stands_at(record),
            "plan": STORE.current_plan(pid), "progress": progress.get(pid),
            "decisions": record["decisions"], "expected": record["expected"],
            "todays_outputs": STORE.todays_outputs(pid) if inv else [],
            "conversions": [conversion_for_page(pid, c) for c in record["conversions"]],
            "checkins": record["checkins"], "changes": record["changes"],
            "open_change": STORE.open_change(record), "can_check_in": can_check_in(pid)}


async def answer(request: Request, action) -> JSONResponse:
    """Runs one action on a process and returns the process as the page shows it, or the reason it was refused."""
    if request.method == "POST" and (no := refused(request)) is not None:
        return no
    try:
        body = await request.json() if request.method == "POST" else {}
        if not isinstance(body, dict):
            raise Refused("Bad request.")
        pid = await action(body)
        return JSONResponse(process_for_page(pid))
    except Refused as err:
        return JSONResponse({"error": str(err)}, status_code=400)
    except json.JSONDecodeError:
        return JSONResponse({"error": "Bad request."}, status_code=400)
    except Exception as err:                                       # shown to the person, never swallowed
        return JSONResponse({"error": f"The server could not do this. {type(err).__name__}: {err}"[:400]},
                            status_code=500)


async def processes(request: Request) -> JSONResponse:
    if request.method == "POST":
        async def create(body):
            return STORE.create(body.get("name", ""))["id"]
        return await answer(request, create)
    return JSONResponse({"processes": [{"id": r["id"], "name": r["name"], "created_at": r["created_at"],
                                        "stands_at": flow.stands_at(r)} for r in STORE.list()]})


async def one_process(request: Request) -> JSONResponse:
    async def show(body):
        return request.path_params["pid"]
    return await answer(request, show)


async def upload(request: Request) -> JSONResponse:
    async def add(body):
        files = body.get("files")
        if not isinstance(files, list) or any(not isinstance(f, dict) for f in files):
            raise Refused("Bad request.")
        return STORE.add_files(request.path_params["pid"], [(f.get("name", ""), f.get("text", "")) for f in files])["id"]
    return await answer(request, add)


async def load_demo(request: Request) -> JSONResponse:
    async def demo(body):
        return STORE.load_demo(request.path_params["pid"])["id"]
    return await answer(request, demo)


async def analyze(request: Request) -> JSONResponse:
    async def start(body):
        pid = request.path_params["pid"]
        if starting or any(not job.done() for job in jobs.values()):
            raise Refused("An agent is already working. One run at a time keeps the spend small.")
        loop, agent = make_loop(), load_agent("analyze")
        run = analyze_stage.prepare(STORE, pid, agent, loop)
        progress[pid] = {"run_id": run["run_id"], "turn": "task", "actions": []}

        def on_event(ev: dict) -> None:
            if ev["kind"] == "turn":
                progress[pid]["turn"] = ev["name"]
            else:
                progress[pid]["actions"].append(ev["name"] + (" " + Path(ev["path"]).name if ev.get("path") else ""))

        async def job():
            try:
                await analyze_stage.run(STORE, pid, agent, loop, run, on_event)
            finally:
                progress.pop(pid, None)
                jobs.pop(pid, None)

        jobs[pid] = asyncio.create_task(job())
        return pid
    return await answer(request, start)


async def approve(request: Request) -> JSONResponse:
    async def record(body):
        return STORE.approve(request.path_params["pid"], body.get("name", ""), str(body.get("run_id", "")),
                             str(body.get("plan_md_sha256", "")))["id"]
    return await answer(request, record)


async def decisions(request: Request) -> JSONResponse:
    async def record(body):
        quiet(request.path_params["pid"])
        return STORE.set_decisions(request.path_params["pid"], body.get("entries"), body.get("name", ""))["id"]
    return await answer(request, record)


async def expected(request: Request) -> JSONResponse:
    async def add(body):
        files = body.get("files")
        quiet(request.path_params["pid"])
        if not isinstance(files, list) or any(not isinstance(f, dict) for f in files):
            raise Refused("Bad request.")
        return STORE.add_expected(request.path_params["pid"],
                                  [(f.get("name", ""), f.get("text", "")) for f in files])["id"]
    return await answer(request, add)


async def expected_demo(request: Request) -> JSONResponse:
    async def demo(body):
        return STORE.load_demo_expected(request.path_params["pid"])["id"]
    return await answer(request, demo)


async def convert(request: Request) -> JSONResponse:
    return await start_conversion(request, "convert", convert_stage.prepare, change=False)


async def change_start(request: Request) -> JSONResponse:
    return await start_conversion(request, "change", convert_stage.prepare_change, change=True)


async def change_request(request: Request) -> JSONResponse:
    async def record(body):
        quiet(request.path_params["pid"])
        return STORE.request_change(request.path_params["pid"], body.get("text", ""), body.get("name", ""))["id"]
    return await answer(request, record)


async def change_withdraw(request: Request) -> JSONResponse:
    async def record(body):
        quiet(request.path_params["pid"])
        return STORE.withdraw_change(request.path_params["pid"], body.get("name", ""))["id"]
    return await answer(request, record)


def quiet(pid: str) -> None:
    """Refuses a change to a process's record while a run is being started or a push is under way for it."""
    if pid in starting:
        raise Refused("Something is being started or pushed for this process. Try again in a moment.")


async def change_expected(request: Request) -> JSONResponse:
    async def add(body):
        pid = request.path_params["pid"]
        quiet(pid)
        opened = STORE.open_change(STORE.get(pid))
        if opened is None:
            raise Refused("Describe the change first.")
        if body.get("demo") is True:
            return STORE.load_demo_expected(pid, change_id=opened["change_id"])["id"]
        files = body.get("files")
        if not isinstance(files, list) or any(not isinstance(f, dict) for f in files):
            raise Refused("Bad request.")
        return STORE.add_expected(pid, [(f.get("name", ""), f.get("text", "")) for f in files],
                                  change_id=opened["change_id"])["id"]
    return await answer(request, add)


async def start_conversion(request: Request, agent_name: str, prepare, change: bool) -> JSONResponse:
    async def start(body):
        pid = request.path_params["pid"]
        if starting or any(not job.done() for job in jobs.values()):
            raise Refused("An agent is already working. One run at a time keeps the spend small.")
        starting.add(pid)                                 # held until the job exists or the start is refused
        try:
            loop, agent, runner = make_loop(), load_agent(agent_name), make_runner(pid, change)
            try:
                found = await asyncio.to_thread(runner.sources)
            except Exception as err:
                raise Refused(f"The source tables could not be read. {type(err).__name__}: {err}"[:400]) from None
            run = prepare(STORE, pid, agent, loop, runner, found)
        except BaseException:
            starting.discard(pid)
            raise
        progress[pid] = {"run_id": run["run_id"], "turn": "attempt 1: the agent writes", "actions": []}

        def on_event(ev: dict) -> None:
            if ev["kind"] == "turn":
                progress[pid]["turn"] = ev["name"]
            else:
                progress[pid]["actions"].append(ev["name"] + (" " + Path(ev["path"]).name if ev.get("path") else ""))

        async def job():
            try:
                await convert_stage.run(STORE, pid, agent, loop, runner, run, on_event)
            except Exception as err:                      # run() closes its own record; this is the last net
                STORE.close_conversion(pid, run["run_id"], f"The conversion broke off ({type(err).__name__}: {err})."[:300])
            finally:
                progress.pop(pid, None)
                jobs.pop(pid, None)

        jobs[pid] = asyncio.create_task(job())
        starting.discard(pid)
        return pid
    return await answer(request, start)


async def check_in(request: Request) -> JSONResponse:
    async def push(body):
        pid = request.path_params["pid"]
        if starting or any(not job.done() for job in jobs.values()):
            raise Refused("An agent is working. Wait for it to finish.")
        owner, _ = checkin.check_remote(CHECKIN_REMOTE)
        starting.add(pid)                                 # nothing else starts while the push is under way
        try:
            checkin.passed_conversion(STORE, pid)         # refuse before the Keychain is even asked
            token = await asyncio.to_thread(checkin.keychain_token, owner)
            await asyncio.to_thread(checkin.check_in, STORE, pid, body.get("who", ""), body.get("name", ""),
                                    body.get("email", ""), CHECKIN_REMOTE, token)
        finally:
            starting.discard(pid)
        return pid
    return await answer(request, push)


async def conversion_files(request: Request) -> JSONResponse:
    try:
        files = STORE.conversion_files(request.path_params["pid"], request.path_params["run_id"])
        return JSONResponse({"files": files})
    except Refused as err:
        return JSONResponse({"error": str(err)}, status_code=400)


async def new_conversation(request: Request) -> JSONResponse:
    return JSONResponse({"conversation_id": f"lab-{uuid.uuid4()}"})


async def index(request: Request) -> FileResponse:
    return FileResponse(Path(__file__).parent / "static" / "factory.html")


async def chat_page(request: Request) -> FileResponse:
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@asynccontextmanager
async def lifespan(app):
    STORE.close_stale_runs()
    yield
    for job in jobs.values():
        job.cancel()
    await asyncio.gather(*jobs.values(), return_exceptions=True)
    STORE.close_stale_runs()
    await stack.aclose()


class OwnNamesOnly:
    """Answers only requests addressed to one of our own names (see ALLOWED_HOSTS)."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and not os.environ.get("K_SERVICE"):
            host = dict(scope["headers"]).get(b"host", b"").decode("latin-1")
            if host not in ALLOWED_HOSTS:
                return await JSONResponse({"error": "Request refused."}, status_code=403)(scope, receive, send)
        await self.inner(scope, receive, send)


app = Starlette(middleware=[Middleware(OwnNamesOnly)], routes=[
    Route("/", index),
    Route("/chat", chat_page),
    Route("/api/processes", processes, methods=["GET", "POST"]),
    Route("/api/processes/{pid}", one_process),
    Route("/api/processes/{pid}/files", upload, methods=["POST"]),
    Route("/api/processes/{pid}/demo", load_demo, methods=["POST"]),
    Route("/api/processes/{pid}/analyze", analyze, methods=["POST"]),
    Route("/api/processes/{pid}/approve", approve, methods=["POST"]),
    Route("/api/processes/{pid}/decisions", decisions, methods=["POST"]),
    Route("/api/processes/{pid}/expected", expected, methods=["POST"]),
    Route("/api/processes/{pid}/expected-demo", expected_demo, methods=["POST"]),
    Route("/api/processes/{pid}/convert", convert, methods=["POST"]),
    Route("/api/processes/{pid}/checkin", check_in, methods=["POST"]),
    Route("/api/processes/{pid}/change", change_request, methods=["POST"]),
    Route("/api/processes/{pid}/change/expected", change_expected, methods=["POST"]),
    Route("/api/processes/{pid}/change/start", change_start, methods=["POST"]),
    Route("/api/processes/{pid}/change/withdraw", change_withdraw, methods=["POST"]),
    Route("/api/processes/{pid}/conversions/{run_id}/files", conversion_files),
    Route("/api/status", status),
    Route("/api/new", new_conversation, methods=["POST"]),
    Route("/api/chat", chat, methods=["POST"]),
], lifespan=lifespan)


if __name__ == "__main__":
    import uvicorn

    if BACKEND not in ("cloud", "practice"):
        raise SystemExit("LAB_BACKEND must be cloud or practice")
    uvicorn.run(app, host=HOST, port=PORT, log_level="info")
