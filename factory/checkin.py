"""Step 7 of the factory: check in. Plain code, no AI.

What is checked in for a process, into one folder of the one repository:
  README.md                  what this is, where it came from, and its honest labels
  plan/                      the approved plan (document and data) and the owner's decisions
  dataform/                  the definition files exactly as they were tested, and a settings file made by
                             plain code, so that the folder is a complete Dataform project
  conversion.json            the agent's own account of what each file is for
  test_report.md, .json      every attempt: what compiled, what ran, and the comparison as counts
  changes/                   after a change in plain words: one note per change with the request, who asked,
                             which files differ, and the result. The plan files stay as approved; the README
                             says where the code now departs from the plan.

What is never checked in: the expected outputs, any example row or value from them (the owner's part of the
test reports), the uploaded workflow files, and anything else of the lab.

Rules this file keeps:
  - It pushes to one repository only: the one named in the settings. Nothing else is ever pushed anywhere.
  - Only a conversion that really passed (not a practice one, not one whose expected outputs or decisions
    changed afterwards) can be checked in.
  - The commit carries the name and email the person gives, and no other author, trailer or mention.
  - The token for the push is read from the macOS Keychain at the moment of the push and handed to git
    through that one process's environment. It is never stored in a file, shown, logged or put in a URL.
  - Before a push to GitHub the repository is asked whether it is private. If it is not, or the answer cannot
    be read, nothing is pushed.
  - git runs without the machine's own git settings: no credential helper (so no other sign-in on this
    machine is used or changed), no hooks, no signing.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

from factory import flow
from factory.cloud_dataform import settings_yaml
from factory.conversion_check import DEFINITION, run_parameters
from factory.processes import ProcessStore, Refused, _write, clear, now

GITHUB_REMOTE = re.compile(r"https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9._-]{1,100})\.git")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}")
BRANCH = "main"
# What a GitHub token looks like. Anything else found in the Keychain is not sent anywhere: a person may have
# typed a password there by mistake (seen 2026-12-18).
TOKEN_SHAPE = re.compile(r"github_pat_[A-Za-z0-9_]{20,255}|gh[pousr]_[A-Za-z0-9]{20,255}")
KEYCHAIN_SERVICE = "migration-factory-lab-checkin"
ASKPASS = Path(__file__).resolve().parent / "git_askpass.sh"
GIT_TIMEOUT_SECONDS = 120


class Git:
    """git, cut off from this machine's own git settings, for one working folder."""

    def __init__(self, folder: Path, token: str | None = None):
        self.folder, self.token = Path(folder), token

    def __call__(self, *args: str, check: bool = True) -> str:
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(self.folder.parent),
               "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
               # Never look for a repository above the working folder: the lab folder is one itself, and the
               # check-in step must never act on it.
               "GIT_CEILING_DIRECTORIES": str(self.folder.parent),
               "LC_ALL": "C"}
        if self.token:
            env.update(GIT_ASKPASS=str(ASKPASS), LAB_GIT_TOKEN=self.token)
        done = subprocess.run(["git", "-c", "credential.helper=", "-c", "core.hooksPath=" + os.devnull,
                               "-c", "commit.gpgsign=false", "-c", "protocol.file.allow=always", *args],
                              cwd=self.folder, env=env, capture_output=True, text=True, timeout=GIT_TIMEOUT_SECONDS)
        if check and done.returncode != 0:
            words = (done.stderr or done.stdout).strip()
            if self.token:
                words = words.replace(self.token, "<token>")
            raise Refused("git could not do this: " + words[-400:])
        return done.stdout.strip()


def keychain_token(account: str) -> str:
    """The token for the push, from the macOS Keychain. Raises Refused when there is none."""
    done = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", account, "-w"],
                          capture_output=True, text=True, timeout=30)
    token = done.stdout.strip()
    if done.returncode != 0 or not token:
        raise Refused("No token for the check-in was found in the Keychain. It is put there once, from the "
                      "clipboard; see README.md.")
    return looks_like_a_token(token)


def looks_like_a_token(value: str) -> str:
    """Returns the value when it has the shape of a GitHub token. Otherwise refuses, and the value goes nowhere."""
    if not TOKEN_SHAPE.fullmatch(value):
        raise Refused("What is in the Keychain for the check-in does not look like a GitHub token (a fine-grained "
                      "token starts with github_pat_). It was not sent anywhere. Put the token there again.")
    return value


def model_name(conversion: dict) -> str:
    """The model as the loop's own saved transcript names it, when there is one; else what the loop said."""
    seen = (conversion.get("evidence_from_the_loops_transcript") or {}).get("models") or []
    return ", ".join(seen) if seen else str(conversion.get("model", ""))


def is_private(owner: str, repository: str, token: str, fetch=None) -> bool:
    """Asks GitHub whether the repository is private, with the same token the push will use. One read."""
    def over_the_network(url: str, headers: dict) -> dict:
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=20) as answer:
            return json.loads(answer.read().decode("utf-8"))
    try:
        facts = (fetch or over_the_network)(f"https://api.github.com/repos/{owner}/{repository}", {
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "migration-factory-lab"})
    except urllib.error.HTTPError as err:
        why = {401: "GitHub does not accept the token", 403: "the token may not read this repository",
               404: "the token cannot see this repository"}.get(err.code, f"GitHub answered {err.code}")
        raise Refused(f"GitHub could not be asked whether the repository is private, so nothing was pushed: {why}.") from None
    except (urllib.error.URLError, OSError, ValueError) as err:
        raise Refused("GitHub could not be asked whether the repository is private, so nothing was pushed "
                      f"({type(err).__name__}).") from None
    return facts.get("private") is True


def check_remote(remote: str, allow_local: bool = False) -> tuple[str, str]:
    """Returns (owner, repository) of an accepted remote. Only https to github.com, or, for the unit tests, a
    folder on this machine."""
    found = GITHUB_REMOTE.fullmatch(remote or "")
    if found:
        return found.group(1), found.group(2).removesuffix(".git")
    if allow_local and remote and Path(remote).is_absolute() and Path(remote).is_dir():
        return "local", Path(remote).name
    raise Refused("No repository for check-ins is set up, or its address is not accepted. It must look like "
                  "https://github.com/<account>/<repository>.git")


def passed_conversion(store: ProcessStore, pid: str) -> dict:
    """What may be checked in. While a change is open: its latest real run, passed, tested with the change's
    current expected outputs. Otherwise: the latest real conversion, passed, and still current."""
    record = store.get(pid)
    change = store.open_change(record)
    if change is not None:
        runs = flow.change_runs(record, change)
        if not runs:
            raise Refused(f"There is nothing new to check in: {change['change_id']} is asked for but not made yet.")
        if runs[-1]["status"] != "passed":
            raise Refused(f"There is nothing to check in: the latest run of {change['change_id']} has not passed its test.")
        if flow.is_stale(record, runs[-1]):
            raise Refused("The expected outputs of the change or the decisions were changed after the run passed. "
                          "Start the change again first.")
        return runs[-1]
    if record.get("changes"):
        raise Refused("There is nothing new to check in. Every change that was asked for is checked in.")
    real = [c for c in record["conversions"] if not flow.is_practice(c) and not flow.is_change(c)]
    if not real or real[-1]["status"] != "passed":
        raise Refused("There is nothing to check in: the latest conversion has not passed its test.")
    if flow.is_stale(record, real[-1]):
        raise Refused("The expected outputs or the decisions were changed after the conversion passed. "
                      "Start a new conversion first.")
    if real[-1].get("outputs_not_compared"):
        raise Refused("Some outputs were not compared because no expected file was added for them: "
                      + ", ".join(real[-1]["outputs_not_compared"]) + ". Add them and convert again first.")
    return real[-1]


def test_report(record: dict, conversion: dict) -> tuple[str, dict]:
    """The test report as a document and as data. Counts and names only: never an expected row or value."""
    data = {
        "process": record["name"], "conversion": conversion["run_id"], "result": conversion["status"],
        "started_at": conversion["started_at"], "ended_at": conversion.get("ended_at", ""),
        "attempts_used": len(conversion["attempts"]), "attempts_allowed": conversion["max_attempts"],
        "loop": conversion.get("loop", ""), "model": model_name(conversion),
        "tokens": conversion.get("tokens", {}), "runner": conversion.get("runner", {}),
        "agent_files_fingerprint": conversion.get("agent_files_fingerprint", ""),
        "plan_approved_by": record["approval"]["approved_by"], "plan_approved_at": record["approval"]["approved_at"],
        "attempts": [{
            "number": a["number"], "result": a.get("verdict") or "passed", "shape_check": a["check"],
            "compiled": (a["compile"] or {}).get("ok", False),
            "compile_errors": (a["compile"] or {}).get("errors", []),
            "ran": [{"name": x["canonical"], "kind": "test" if x["kind"] == "assertion" else x["kind"],
                     "ended_as": x["state"], "why_it_failed": x["failure"]} for x in a["actions"]],
            "compared": [{"todays_output": c["today"], "model": c["model"], **(c["result"] or {"ok": False})}
                         for c in a["comparisons"]],
        } for a in conversion["attempts"]],
    }
    lines = [f"# Test report: {record['name']}", "",
             f"Conversion `{conversion['run_id']}`: **{conversion['status']}** after {len(conversion['attempts'])} "
             f"of {conversion['max_attempts']} allowed attempts.", "",
             "Made by plain code. The converted code was compiled by Dataform and run in BigQuery. Every output "
             "was compared with the expected output, every row and every column, as text; a missing value and an "
             "empty text count as the same; the order of rows is not compared. This report holds counts only. "
             "The expected outputs themselves are not in this repository.", ""]
    for attempt in data["attempts"]:
        lines += [f"## Attempt {attempt['number']}: {attempt['result']}", ""]
        if attempt["compared"]:
            lines += ["| Today's output | Model | Rows expected | Rows made | Missing | Extra | Differing | Result |",
                      "|---|---|---|---|---|---|---|---|"]
            for c in attempt["compared"]:
                lines.append(f"| {c['todays_output']} | `{c['model']}` | {c.get('expected_rows', '')} | "
                             f"{c.get('actual_rows', '')} | {c.get('rows_missing', '')} | {c.get('rows_extra', '')} | "
                             f"{c.get('rows_differing', '')} | {'matches' if c['ok'] else 'DOES NOT MATCH'} |")
            lines.append("")
        if attempt["ran"]:
            lines += ["| Model or test | Kind | Ended as | Why it failed |", "|---|---|---|---|"]
            lines += [f"| `{x['name']}` | {x['kind']} | {x['ended_as']} | {' '.join(x['why_it_failed'].split())[:200]} |"
                      for x in attempt["ran"]]
            lines.append("")
        for error in attempt["compile_errors"]:
            lines.append(f"- Compile: {error.get('file', '')} {' '.join(str(error.get('message', '')).split())[:300]}")
        if not attempt["shape_check"]["ok"]:
            lines += [f"- Shape check: {p}" for p in attempt["shape_check"]["problems"]]
        lines.append("")
    return "\n".join(lines), data


def change_note(record: dict, change: dict, run: dict) -> str:
    """The note that is checked in for one change: the request, who asked, what differs, the result."""
    differs = (run["attempts"][-1].get("changed_against_base") or {}) if run.get("attempts") else {}
    lines = [f"# {change['change_id']}", "", "Asked for in plain words:", "", "    " + change["text"], "",
             f"- Asked by {change['requested_by']} on {change['requested_at']}.",
             f"- Made by an AI agent in `{run['run_id']}`, starting from the files tested in `{run.get('based_on', '')}`. "
             "Not edited by hand.",
             f"- Result: **{run['status']}** after {len(run.get('attempts', []))} of {run.get('max_attempts', '')} allowed "
             "attempts. Every output was compared with the expected output of the change, also the outputs the "
             "change should not move.", "",
             "Files that differ from before the change, as plain code found them:", ""]
    for label in ("changed", "added", "removed"):
        lines += [f"- {label}: `{'dataform/' + name if name != 'conversion.json' else name}`" for name in differs.get(label, [])]
    lines += ["", "The approved plan in `plan/` was written before this change and is not edited. Where the plan and "
              "this note disagree, the code follows this note.", ""]
    return "\n".join(lines)


def expected_used(record: dict, conversion: dict) -> list[dict]:
    """The expected outputs the conversion that is being checked in was tested with."""
    if flow.is_change(conversion):
        return next((c["expected"] for c in record.get("changes", [])
                     if c["change_id"] == conversion.get("change_id")), [])
    return record.get("expected", [])


def changes_for_tree(record: dict, conversion: dict) -> list[tuple[dict, dict]]:
    """Every change that is part of what is being checked in: those already checked in, and the open one when
    the conversion is its run. Each with the run that made it."""
    by_id = {c["run_id"]: c for c in record["conversions"]}
    out = []
    for change in record.get("changes", []):
        if change["status"] == "checked_in":
            if change.get("conversion") not in by_id:
                raise Refused(f"The run that made {change['change_id']} is not in the lab's record, so its note "
                              "cannot be written. Nothing was checked in.")
            out.append((change, by_id[change["conversion"]]))
        elif conversion.get("change_id") == change["change_id"]:
            out.append((change, conversion))
    return out


def readme(record: dict, conversion: dict, files: list[str]) -> str:
    tokens = conversion.get("tokens", {}).get("total", 0)
    changes = changes_for_tree(record, conversion)
    after = (["", "## Changes made after the plan was approved", "",
              "The code departs from the approved plan in `plan/` for exactly these. The plan files are left as "
              "approved.", ""]
             + [f"- `changes/{change['change_id']}.md`: `{change['text'].replace('`', chr(39))}`"
                for change, _ in changes]) if changes else []
    return "\n".join([
        f"# {record['name']}", "",
        "Checked in by a migration factory: a small tool that has AI agents turn a set of Alteryx workflows into "
        "SQL for BigQuery, organised as a Dataform project, and that tests the result itself.", "",
        "## What is here", "",
        "| Folder or file | What it is | Who made it |", "|---|---|---|",
        "| `plan/plan.md`, `plan/plan.json` | One plan across all the workflows | An AI agent. Approved by a person |",
        "| `plan/decisions.json` | The person's decisions on what the plan left open | A person |",
        "| `dataform/definitions/` | The converted code and its tests | An AI agent. Not edited by hand |",
        "| `dataform/workflow_settings.yaml` | The settings of the Dataform project | Plain code |",
        "| `conversion.json` | What each file is for, by the agent's own account | An AI agent |",
        "| `test_report.md`, `test_report.json` | What was compiled, run and compared, as counts | Plain code |",
        *(["| `changes/` | One note per change asked for after the plan was approved | Plain code |"] if changes else []),
        "",
        "## Where it came from", "",
        f"- Plan approved by {record['approval']['approved_by']} on {record['approval']['approved_at']}.",
        f"- {'Last changed' if flow.is_change(conversion) else 'Converted'} in `{conversion['run_id']}`, "
        f"{len(conversion['attempts'])} of {conversion['max_attempts']} "
        f"allowed attempts, model `{model_name(conversion)}`, {tokens:,} tokens.",
        f"- {len(files)} files under `dataform/definitions/`.", *after, "",
        "## Honest labels", "",
        "- The test compares with expected outputs that are kept outside this repository. See the test report for "
        "what they are and how many rows matched.",
        "- A pass means the outputs matched on the data that was tested. It says nothing about other data.",
        "- The code was written by an AI agent and was not fixed by hand.",
        *(["- This is the tool's own demo. Everything in it is made up: the business, the workflows, the tables and "
           "the people. The expected outputs were calculated by a hand-written script from the rules in plain "
           "words; they are not the output of an Alteryx run."]
          if (lambda used: used and all(e.get("source") == "demo" for e in used))(expected_used(record, conversion))
          else []), ""])


def build_tree(store: ProcessStore, pid: str, conversion: dict) -> dict[str, bytes]:
    """Everything that is checked in for one process, by path inside the process's folder."""
    record = store.get(pid)
    plan = store.approved_plan(pid)
    # From the lab's own copy, each file checked against the fingerprint taken when it was tested.
    files = {name: data.decode("utf-8") for name, data in
             store.conversion_files_checked(pid, conversion["run_id"]).items()}
    if "conversion.json" not in files:
        raise Refused("The files of the conversion in the lab's record are not complete.")
    tree: dict[str, bytes] = {}
    definitions = sorted(name for name in files if name != "conversion.json")
    for name in definitions:
        if not DEFINITION.fullmatch(name):
            raise Refused(f"A file of the conversion has a name that is not accepted: {name[:80]}")
        tree["dataform/" + name] = files[name].encode("utf-8")
    runner = conversion.get("runner", {})
    tree["dataform/workflow_settings.yaml"] = settings_yaml(
        runner.get("project", ""), runner.get("location", ""), runner.get("target_dataset", ""),
        runner.get("dataform_core_version", ""), run_parameters(files["conversion.json"])).encode("utf-8")
    tree["conversion.json"] = files["conversion.json"].encode("utf-8")
    tree["plan/plan.md"] = plan["document"].encode("utf-8")
    tree["plan/plan.json"] = plan["data_text"].encode("utf-8")
    tree["plan/decisions.json"] = json.dumps({"recorded_by": record["decisions"]["recorded_by"],
                                              "recorded_at": record["decisions"]["recorded_at"],
                                              "how_it_came_in": record["decisions"]["source"],
                                              "decisions": record["decisions"]["entries"]}, indent=1).encode("utf-8")
    document, data = test_report(record, conversion)
    tree["test_report.md"] = document.encode("utf-8")
    tree["test_report.json"] = json.dumps(data, indent=1).encode("utf-8")
    for change, run in changes_for_tree(record, conversion):
        tree[f"changes/{change['change_id']}.md"] = change_note(record, change, run).encode("utf-8")
    tree["README.md"] = readme(record, conversion, definitions).encode("utf-8")
    return tree


def check_in(store: ProcessStore, pid: str, who: str, name: str, email: str, remote: str,
             token: str | None = None, allow_local: bool = False, fetch=None) -> dict:
    """Checks one process in. Returns the record of the check-in. Raises Refused with a plain reason."""
    owner, repository = check_remote(remote, allow_local)
    on_github = bool(GITHUB_REMOTE.fullmatch(remote))
    if on_github and not token:
        raise Refused("There is no token for the push.")
    who = store._person(who, "check in")
    name = " ".join(str(name).split())
    email = str(email).strip()
    if not 1 <= len(name) <= 80 or not name.isprintable() or "<" in name or ">" in name:
        raise Refused("Give the name the check-in is made under.")
    if not EMAIL.fullmatch(email):
        raise Refused("Give the email address the check-in is made under.")
    conversion = passed_conversion(store, pid)
    record = store.get(pid)
    tree = build_tree(store, pid, conversion)
    if on_github and not is_private(owner, repository, token, fetch):
        raise Refused(f"The repository {owner}/{repository} is not private, so nothing was pushed.")
    digest = hashlib.sha256()
    for path in sorted(tree):
        digest.update(path.encode() + b"\0" + tree[path] + b"\0")
    fingerprint = digest.hexdigest()
    if any(c["status"] == "done" and c["tree_sha256"] == fingerprint for c in record.get("checkins", [])):
        raise Refused("This result is already checked in. There is nothing new to check in.")

    base = store.state_dir(pid) / "checkin"
    work = base / "work"
    clear(work)
    base.mkdir(parents=True, exist_ok=True)
    entry = {"checkin_id": f"checkin-{len(record.get('checkins', [])) + 1:02d}", "status": "failed", "reason": "",
             "conversion": conversion["run_id"], "change_id": conversion.get("change_id", ""), "remote": remote, "repository": f"{owner}/{repository}",
             "branch": BRANCH, "folder": pid, "files": len(tree), "tree_sha256": fingerprint,
             "repository_was_private": True if on_github else None,
             "checked_in_by": who, "commit_name": name, "commit_email": email, "at": now(), "commit": ""}
    try:
        git = Git(base, token)
        git("clone", "--quiet", "--no-tags", remote, "work")
        git = Git(work, token)
        if git("rev-parse", "--verify", "--quiet", "HEAD", check=False):
            git("checkout", "--quiet", "-B", BRANCH, f"origin/{BRANCH}")
        else:
            git("checkout", "--quiet", "--orphan", BRANCH)           # a repository with nothing in it yet
        clear(work / pid)                                             # the folder of this process, and only it
        for path, data in tree.items():
            _write(work / pid / path, data)
        git("add", "--all", "--", pid)
        if not git("status", "--porcelain", "--", pid):
            # The repository already holds exactly this, and the lab has no record of having pushed it: an
            # earlier push went through but could not be recorded. Record it now; nothing new is pushed.
            entry.update(status="done", commit=git("rev-parse", "HEAD"),
                         reason="The repository already held exactly these files; recorded without a new commit.")
            store.add_checkin(pid, entry)
            return entry
        if flow.is_change(conversion):
            message = (f"{record['name']}: {conversion['change_id']} made and tested ({conversion['run_id']})\n\n"
                       f"Change asked for: {conversion['change_text']}\n"
                       f"Run {conversion['run_id']}: {conversion['status']} after {len(conversion['attempts'])} of "
                       f"{conversion['max_attempts']} allowed attempts.\n"
                       f"Checked in by {who} through the factory's check-in step.")
        else:
            message = (f"{record['name']}: plan, converted code and test report ({conversion['run_id']})\n\n"
                       f"Plan approved by {record['approval']['approved_by']} on {record['approval']['approved_at']}.\n"
                       f"Conversion {conversion['run_id']}: {conversion['status']} after {len(conversion['attempts'])} of "
                       f"{conversion['max_attempts']} allowed attempts.\n"
                       f"Checked in by {who} through the factory's check-in step.")
        git("-c", f"user.name={name}", "-c", f"user.email={email}", "commit", "--quiet", "-m", message)
        entry["commit"] = git("rev-parse", "HEAD")
        git("push", "--quiet", "origin", f"HEAD:refs/heads/{BRANCH}")
        entry["status"] = "done"
    except Refused as err:
        entry["reason"] = str(err)
    except subprocess.TimeoutExpired:
        entry["reason"] = f"git did not answer within {GIT_TIMEOUT_SECONDS} seconds."
    finally:
        shutil.rmtree(work, ignore_errors=True)                       # the working copy is not kept
    store.add_checkin(pid, entry)
    if entry["status"] != "done":
        raise Refused("The check-in did not go through: " + entry["reason"])
    return entry
