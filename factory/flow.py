"""The eight steps of the factory, and where a process stands. Plain code decides this, never an agent.

A step is done only when the thing it makes exists in the lab's own record:
  1 Upload   at least one workflow file is in the process
  2 Read     the inventory exists
  3 Analyze  a run of the analyze agent passed the plan check
  4 Approve  an approval is recorded
  5 Convert  in the latest conversion, the agent wrote a project that passed the shape check and compiled
  6 Test     the latest conversion passed: every model ran, every output matches the expected output in
             every row and column, and the agent's own tests passed
  7 Check in the result of that conversion is pushed to the repository: a check-in of it is recorded as done
  8 Change   the latest change asked for in plain words was made by the change agent, passed the same test
             against the expected outputs of the change, and was checked in

Steps 5 to 7 are about the first result and stay with it. A change has its own expected outputs and its own
runs; it never turns an earlier step back.

A conversion made with the practice stand-ins (no AI, nothing compiled or run) never counts for steps 5
and 6, whatever it reports: it tested no code.
"""
from __future__ import annotations

STEPS = (
    (1, "Upload", "Developer, on the page", "The workflow files and the hand-over note, under a process name"),
    (2, "Read", "Our code, no AI", "The inventory: every tool, switched-off steps, typed-in values, the chain"),
    (3, "Analyze", "Agent", "One plan across all the workflows: rules, traps, what to combine"),
    (4, "Approve", "Developer, a button on the page", "The plan is fixed; who approved and when is recorded"),
    (5, "Convert", "Agent", "A Dataform project and test cases"),
    (6, "Test", "Our code", "The converted code is run in BigQuery and compared with the expected output"),
    (7, "Check in", "Our code", "Plan, code and test report pushed to a private repository"),
    (8, "Change", "Developer types a change in plain words", "The agent edits, the tests run again, a second check-in"),
)
BUILT_UP_TO = 8


def is_practice(conversion: dict | None) -> bool:
    return bool(conversion) and bool((conversion.get("runner") or {}).get("practice"))


def is_change(conversion: dict | None) -> bool:
    return bool(conversion) and conversion.get("kind") == "change"


def change_runs(record: dict, change: dict) -> list[dict]:
    """The real runs of one change, oldest first."""
    return [c for c in record.get("conversions", [])
            if c.get("change_id") == change["change_id"] and not is_practice(c)]


def latest_change(record: dict) -> dict | None:
    """The latest change that was not withdrawn."""
    return next((c for c in reversed(record.get("changes", [])) if c["status"] != "withdrawn"), None)


def is_stale(record: dict, conversion: dict) -> bool:
    """True when the expected outputs or the decisions were changed after this conversion was tested.
    A run of a change is tested with the expected outputs of that change."""
    current = record.get("expected", [])
    if is_change(conversion):
        current = next((c["expected"] for c in record.get("changes", [])
                        if c["change_id"] == conversion.get("change_id")), [])
    now_expected = sorted((e["stands_for"], e["sha256"]) for e in current)
    then_expected = sorted((e["stands_for"], e["sha256"]) for e in conversion.get("expected", []))
    return now_expected != then_expected or \
        (record.get("decisions") or {}).get("sha256") != conversion.get("decisions_sha256")


def _compiled(conversion: dict) -> bool:
    return any((a.get("compile") or {}).get("ok") for a in conversion.get("attempts", []))


def steps_for(record: dict) -> list[dict]:
    """Each step with a status: done, now, running, failed, waiting or not_built."""
    runs = record.get("runs", [])
    last = runs[-1] if runs else None
    everything = record.get("conversions", [])
    running_now = everything[-1] if everything and everything[-1]["status"] == "running" else None
    conversions = [c for c in everything if not is_change(c)]         # steps 5 to 7: the first result only
    conv = conversions[-1] if conversions else None
    converting = bool(conv) and conv["status"] == "running"
    if not converting:
        # A practice conversion tested no code. It neither counts nor hides a real conversion made before it.
        conv = next((c for c in reversed(conversions) if not is_practice(c)), None)
    if conv and conv["status"] == "passed" and is_stale(record, conv):
        conv = None                                       # tested against other expected outputs or decisions
    # Once a result is checked in, steps 5 to 7 are that result. Nothing that happens later turns them back.
    first = next((c for c in record.get("checkins", []) if c["status"] == "done" and not c.get("change_id")), None)
    pinned = next((c for c in conversions if first and c["run_id"] == first["conversion"]), None)
    if pinned is not None:
        conv, converting = pinned, False
    done = {
        1: any(f["kind"] == "workflow" for f in record.get("files", [])),
        2: bool(record.get("inventory")),
        3: bool(last) and last["status"] == "passed",
        4: bool(record.get("approval")),
        5: bool(conv) and not converting and (conv["status"] == "passed" or _compiled(conv)),
        6: bool(conv) and conv["status"] == "passed",
    }
    done[7] = done[6] and any(c["status"] == "done" and c["conversion"] == conv["run_id"]
                              for c in record.get("checkins", []))
    change = latest_change(record)
    made = change_runs(record, change) if change else []
    done[8] = bool(change) and change["status"] == "checked_in"
    changing = is_change(running_now)
    out, earlier_done = [], True
    for number, name, who, makes in STEPS:
        if number > BUILT_UP_TO:
            status = "not_built"
        elif number == 3 and last and last["status"] == "running":
            status = "running"
        elif number == 5 and converting:
            status = "running"
        elif number == 8 and changing:
            status = "running"
        elif number == 8 and not done[8] and made and made[-1]["status"] == "failed" and earlier_done:
            status = "failed"
        elif done[number]:
            status = "done"
        elif number == 3 and last and last["status"] == "failed" and earlier_done:
            status = "failed"
        elif number in (5, 6) and conv and conv["status"] == "failed" and earlier_done:
            status = "failed"
        elif earlier_done:
            status = "now"
        else:
            status = "waiting"
        if number <= BUILT_UP_TO:
            earlier_done = earlier_done and done[number]
        out.append({"number": number, "name": name, "who": who, "makes": makes, "status": status})
    return out


def stands_at(record: dict) -> str:
    """One sentence on where the process stands."""
    steps = steps_for(record)
    by = {s["number"]: s["status"] for s in steps}
    conversions = [c for c in record.get("conversions", []) if not is_change(c)]
    last_conversion = conversions[-1] if conversions else None
    if by[7] == "done":
        last = [c for c in record["checkins"] if c["status"] == "done"][-1]
        change = latest_change(record)
        if by[8] == "running":
            running = record["conversions"][-1]
            return f"Step 8: the change agent is working on {running.get('change_id', 'a change')}, and each attempt is tested."
        if by[8] == "done":
            return (f"Step 8 is done: {change['change_id']} was made, passed its test and is checked in to "
                    f"{last['repository']} (commit {last['commit'][:10]}). Another change can be asked for.")
        if change and change["status"] == "open":
            runs = change_runs(record, change)
            if by[8] == "failed":
                return (f"Step 8: the last run of {change['change_id']} did not pass within its attempts. A person "
                        "takes over: look at the test report, then start the change again.")
            if runs and runs[-1]["status"] == "passed" and not is_stale(record, runs[-1]):
                return f"Step 8: {change['change_id']} was made and passed its test. Next: check it in."
            if runs and runs[-1]["status"] == "passed":
                return (f"Step 8: {change['change_id']} passed its test, but its expected outputs were changed "
                        "afterwards, so that pass no longer counts. Start the change again.")
            if len(change["expected"]) < len({e["stands_for"] for e in record.get("expected", [])}) or not change["expected"]:
                return (f"Step 8: {change['change_id']} is asked for. Before it starts: add the expected outputs of "
                        "the change, for every output.")
            return f"Step 8: {change['change_id']} is asked for and its expected outputs are there. Start the change."
        return (f"Step 7 is done: the plan, the converted code and the test report are checked in to "
                f"{last['repository']} (commit {last['commit'][:10]}). A change in plain words can now be asked "
                "for (step 8).")
    if by[6] == "done":
        skipped = next(c for c in reversed(conversions) if not is_practice(c)).get("outputs_not_compared", [])
        if skipped:
            return ("Step 6 is done for the outputs that have an expected file: the converted code ran in "
                    "BigQuery and they match. NOT compared, because no expected file was added: "
                    + ", ".join(skipped) + ". They have to be compared before step 7 (check in).")
        return ("Step 6 is done: the converted code ran in BigQuery and every output matches the expected "
                "output. Next is step 7: check in.")
    if last_conversion and last_conversion["status"] == "passed" and not is_practice(last_conversion) \
            and is_stale(record, last_conversion):
        return ("The expected outputs or your decisions were changed after the last conversion passed, so that "
                "pass no longer counts. Start a new conversion.")
    if is_practice(last_conversion) and last_conversion["status"] != "running" and by[5] == "now":
        return ("A practice conversion ran: no AI was called and nothing was compiled or run in BigQuery, so "
                "it does not count. Steps 5 and 6 are still to do, in cloud mode.")
    if by[5] == "running":
        return "Steps 5 and 6: the convert agent is working, and each attempt is tested."
    if by[5] == "failed" or by[6] == "failed":
        return ("Steps 5 and 6: the last conversion did not pass within its attempts. A person takes over: "
                "look at the test report, then start a new conversion or change a decision.")
    if by[4] == "done":
        if not record.get("decisions"):
            return "Step 4 is done: the plan is approved and fixed. Before step 5: record your decisions on what the plan leaves open."
        if not record.get("expected"):
            return "Step 4 is done. Before step 5: add the expected outputs the result will be compared with."
        return "Ready for step 5: start the conversion."
    if by[3] == "running":
        return "Step 3: the analyze agent is working."
    if by[3] == "failed":
        return "Step 3: the last run of the analyze agent did not produce a plan that passed the check."
    for s in steps:
        if s["status"] == "now":
            return f"Waiting at step {s['number']}: {s['name'].lower()}."
    return "Nothing to do."
