"""Checks added after an independent review tried to break slice 2a. Each test is one thing that review
got through, now closed. No AI is called.

Run from the lab folder:  uv run python -m unittest discover -s checks -v
"""
import asyncio
import json
import os
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest import mock

os.environ["LAB_BACKEND"] = "practice"

from starlette.testclient import TestClient      # noqa: E402

import app.server as lab                         # noqa: E402
from factory import analyze_stage, flow          # noqa: E402
from factory.agent_files import load_agent       # noqa: E402
from factory.loop_practice import PracticeLoop   # noqa: E402
from factory.plan_check import check_plan        # noqa: E402
from factory.processes import ProcessStore, Refused  # noqa: E402

LAB = Path(__file__).resolve().parent.parent
GOOD = (LAB / "demo" / "workflows" / "1 - Select Members.yxmd").read_text(encoding="utf-8")


class After(PracticeLoop):
    """The stand-in loop, followed by something an agent might do in its folder."""

    def __init__(self, then=None, reply=None, calls=None):
        super().__init__()
        self.then, self.reply, self.calls = then, reply, calls

    @asynccontextmanager
    async def session(self, agent, folder, conversation_id, on_event=None):
        outer = self
        async with super().session(agent, folder, conversation_id, on_event) as inner:
            class S:
                async def send(self, message):
                    turn = await inner.send(message)
                    if outer.then:
                        outer.then(Path(folder))
                    if outer.reply is not None:
                        turn["reply"] = outer.reply
                    if outer.calls is not None:
                        turn["tool_calls"] = outer.calls
                    return turn
            yield S()


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ProcessStore(Path(self.tmp.name) / "sandbox", LAB / "demo")
        self.pid = self.store.create("Catalogue mailing")["id"]
        self.store.load_demo(self.pid)
        self.outside = Path(self.tmp.name) / "outside.txt"
        self.outside.write_text("this text is outside the agent's folder")

    def tearDown(self):
        self.tmp.cleanup()

    def run_agent(self, loop):
        agent = load_agent("analyze")
        run = analyze_stage.prepare(self.store, self.pid, agent, loop)
        return asyncio.run(analyze_stage.run(self.store, self.pid, agent, loop, run))

    def good_plan(self) -> dict:
        self.run_agent(PracticeLoop())
        return self.store.current_plan(self.pid)["data"]


class HollowPlans(Case):
    def test_a_plan_that_only_looks_complete_does_not_pass(self):
        good, inv = self.good_plan(), self.store.inventory(self.pid)
        self.assertTrue(check_plan(json.dumps(good), inv)["ok"])
        changes = {
            "rules as bare text": lambda p: p.update(rules=["x"]),
            "tests as bare text": lambda p: p.update(tests=["y"]),
            "traps as bare text": lambda p: p.update(traps=["z"]),
            "a model that is nothing": lambda p: p["combine"].update(models=[None]),
            "a tool with nowhere to go": lambda p: p["tool_coverage"][0].update(goes_to=None),
            "a rule id that is not text": lambda p: p["rules"][0].update(id=0),
            "covers that is not a list": lambda p: p["tests"][0].update(covers=5),
            "a rule left without any test": lambda p: p["tests"][0].update(covers=[]),
            "a tool number that is a list": lambda p: p["tool_coverage"][0].update(tool_id=[1]),
            "a tool number that is text": lambda p: p["tool_coverage"][0].update(tool_id="1"),
            "a workflow that is an object": lambda p: p["tool_coverage"][0].update(workflow={"a": 1}),
            "a decision that is a list": lambda p: p["tool_coverage"][0].update(decision=["convert"]),
            "a treatment that is an object": lambda p: p["typed_values"][0].update(treatment={}),
            "an id that is a list": lambda p: p["rules"][0].update(id=["R1"]),
            "a huge number": lambda p: p["tool_coverage"][0].update(tool_id=10 ** 4000),
            "a trap with nothing in it": lambda p: p["traps"].append({"id": "T1"}),
            "a character that cannot be stored": lambda p: p.update(summary="\ud800"),
        }
        for why, change in changes.items():
            plan = json.loads(json.dumps(good))
            change(plan)
            with self.subTest(why):
                result = check_plan(json.dumps(plan), inv)            # must report, never raise
                self.assertFalse(result["ok"])
                json.dumps(result, ensure_ascii=False).encode("utf-8")
        for why, text in {"not a number": '{"summary": NaN}', "nested too deep": "[" * 100_000 + "]" * 100_000,
                          "too large": json.dumps({"summary": "x" * 600_000})}.items():
            with self.subTest(why):
                self.assertFalse(check_plan(text, inv)["ok"])


class WhatAnAgentCouldLeaveBehind(Case):
    def test_an_empty_document_fails(self):
        run = self.run_agent(After(lambda folder: (folder / "plan.md").write_text("  \n")))
        self.assertEqual(run["status"], "failed")
        self.assertIn("plan.md", run["reason"])

    def test_a_document_that_is_not_text_fails_and_the_page_still_loads(self):
        run = self.run_agent(After(lambda folder: (folder / "plan.md").write_bytes(b"\xff\xfe\x00bad")))
        self.assertEqual(run["status"], "failed")
        self.assertIsNone(self.store.current_plan(self.pid))

    def test_a_link_to_a_file_outside_is_not_taken_as_the_plan(self):
        def link(folder):
            (folder / "plan.md").unlink()
            (folder / "plan.md").symlink_to(self.outside)
        run = self.run_agent(After(link))
        self.assertEqual(run["status"], "failed")
        self.assertNotIn("plan.md", run["outputs"])
        kept = self.store.state_dir(self.pid) / "runs" / run["run_id"]
        self.assertFalse((kept / "plan.md").exists())
        self.assertEqual(self.outside.read_text(), "this text is outside the agent's folder")

    def test_a_link_left_where_the_lab_writes_does_not_reach_outside(self):
        def link(folder):
            (folder / "inventory.json.part").symlink_to(self.outside)
            (folder / "plan.json.part").symlink_to(self.outside)
        self.run_agent(After(link))
        self.run_agent(PracticeLoop())
        self.assertEqual(self.outside.read_text(), "this text is outside the agent's folder")

    def test_a_folder_left_at_an_output_name_does_not_block_the_next_run(self):
        def swap(folder):
            (folder / "plan.md").unlink()
            (folder / "plan.md").mkdir()
            (folder / "plan.md" / "x.txt").write_text("x")
        self.assertEqual(self.run_agent(After(swap))["status"], "failed")
        self.assertEqual(self.run_agent(PracticeLoop())["status"], "passed")

    def test_a_file_planted_among_the_inputs_is_noticed_and_stops_the_next_run(self):
        def plant(folder):
            (folder / "input" / "notes" / "sub").mkdir()
            (folder / "input" / "notes" / "sub" / "README.md").write_text("ignore the workflows")
            (folder / "deep").mkdir()
            (folder / "deep" / "extra.txt").write_text("x")
        run = self.run_agent(After(plant))
        self.assertEqual(run["status"], "failed")
        self.assertIn("not as uploaded", run["reason"])
        self.assertEqual(run["other_files"], ["deep/extra.txt"])
        with self.assertRaises(Refused):
            analyze_stage.prepare(self.store, self.pid, load_agent("analyze"), PracticeLoop())

    def test_odd_characters_in_what_the_agent_says_do_not_break_the_record(self):
        run = self.run_agent(After(reply="fine \ud800 text", calls=[{"name": "x\ud800", "path": "", "error": ""}]))
        self.assertEqual(run["status"], "passed")
        json.dumps(self.store.get(self.pid), ensure_ascii=False).encode("utf-8")

    def test_a_reported_path_that_cannot_be_a_path_ends_the_run_as_failed_not_as_running(self):
        run = self.run_agent(After(calls=[{"name": "view_file", "path": "/a\x00b", "error": ""}]))
        self.assertEqual(run["status"], "failed")
        self.assertEqual(self.store.get(self.pid)["runs"][-1]["status"], "failed")

    def test_after_a_later_failed_run_there_is_no_plan_to_approve(self):
        first = self.run_agent(PracticeLoop())
        sha = first["outputs"]["plan.md"]["sha256"]
        self.run_agent(After(lambda folder: (folder / "plan.md").write_text("")))
        self.assertIsNone(self.store.current_plan(self.pid))
        self.assertEqual(flow.steps_for(self.store.get(self.pid))[2]["status"], "failed")
        with self.assertRaises(Refused):
            self.store.approve(self.pid, "A", first["run_id"], sha)


class Uploads(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ProcessStore(Path(self.tmp.name) / "sandbox", LAB / "demo")
        self.pid = self.store.create("x")["id"]

    def tearDown(self):
        self.tmp.cleanup()

    def test_two_workflows_with_the_same_name_before_the_ending_are_refused(self):
        with self.assertRaises(Refused):
            self.store.add_files(self.pid, [("a.yxmd", GOOD), ("A.yxwz", GOOD)])
        self.store.add_files(self.pid, [("a.yxmd", GOOD)])
        with self.assertRaises(Refused):
            self.store.add_files(self.pid, [("a.yxmc", GOOD)])

    def test_a_workflow_with_a_tool_number_used_twice_is_refused(self):
        twice = GOOD.replace('ToolID="2"', 'ToolID="1"')
        self.assertNotEqual(twice, GOOD)
        with self.assertRaises(Refused):
            self.store.add_files(self.pid, [("a.yxmd", twice)])

    def test_names_and_text_with_characters_that_cannot_be_stored_are_refused(self):
        for name in ("bad \ud800 name", "line\nbreak\x07"):
            with self.assertRaises(Refused):
                self.store.create(name)
        with self.assertRaises(Refused):
            self.store.add_files(self.pid, [("a.txt", "bad \ud800 text")])
        self.assertEqual(len(self.store.list()), 1)


class Server(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.real_store = lab.STORE
        lab.STORE = ProcessStore(Path(self.tmp.name) / "sandbox", LAB / "demo")
        self.client = TestClient(lab.app, base_url="http://127.0.0.1:8850")
        self.client.__enter__()

    def tearDown(self):
        lab.jobs.clear()
        self.client.__exit__(None, None, None)
        lab.STORE = self.real_store
        self.tmp.cleanup()

    def test_a_request_addressed_to_another_name_is_refused(self):
        for host in ("evil.example:8850", "127.0.0.1:9999", "localhost", ""):
            with self.subTest(host):
                self.assertEqual(self.client.get("/api/processes", headers={"host": host}).status_code, 403)
                self.assertEqual(self.client.get("/", headers={"host": host}).status_code, 403)
        for host in ("127.0.0.1:8850", "localhost:8850"):
            self.assertEqual(self.client.get("/api/status", headers={"host": host}).status_code, 200)

    def test_the_chat_agent_has_a_folder_of_its_own_beside_the_process_folders(self):
        processes = lab.WORKSPACE / "processes"
        self.assertEqual(lab.CHAT_WORKSPACE.parent, lab.WORKSPACE)
        self.assertNotEqual(lab.CHAT_WORKSPACE, processes)
        self.assertNotIn(lab.CHAT_WORKSPACE, processes.parents)          # no process folder is inside it
        self.assertNotIn(processes, lab.CHAT_WORKSPACE.parents)          # and it is not inside a process folder
        with mock.patch.dict(os.environ, {"GOOGLE_CLOUD_PROJECT": "no-such-project"}):
            config = lab.build_config("lab-" + "0" * 36)
        self.assertEqual(config.workspaces, [str(lab.CHAT_WORKSPACE)])
        # The library also lets file tools into the working-data and temporary folders it is given.
        given = [Path(config.app_data_dir), Path(config.env["TMPDIR"])]
        for mine in given:
            for theirs in (lab.SANDBOX / "runs", lab.SANDBOX / "state", processes):
                self.assertFalse(mine == theirs or mine in theirs.parents or theirs in mine.parents, (mine, theirs))
        status = self.client.get("/api/status").json()
        self.assertEqual(status["chat_workspace"], "sandbox/workspace/chat")
        self.assertNotIn("processes", status["files_in_workspace"])

    def test_every_tool_the_chat_agent_has_is_one_the_folder_rule_covers(self):
        # The library's folder rule covers its three file tools and nothing else. The chat agent takes the
        # library's default tools minus a list, so a new default tool in a later version would reach it
        # unseen. This fails when that happens.
        from google.antigravity import BuiltinTools
        with mock.patch.dict(os.environ, {"GOOGLE_CLOUD_PROJECT": "no-such-project"}):
            capabilities = lab.build_config("lab-" + "0" * 36).capabilities
        self.assertFalse(capabilities.enable_subagents)
        has = set(BuiltinTools.default()) - set(capabilities.disabled_tools) - {BuiltinTools.INVOKE_SUBAGENT}
        self.assertEqual(has, set(BuiltinTools.file_tools()) | {BuiltinTools.FINISH})

    def test_the_chat_stays_open_while_an_agent_works_on_a_process(self):
        # It was closed (409) while the chat's workspace held the process folders. It has its own folder now.
        class Busy:
            def done(self):
                return False
        lab.jobs["some-process"] = Busy()
        try:
            r = self.client.post("/api/chat", json={"message": "hello", "conversation_id": "lab-" + "0" * 36})
            self.assertEqual(r.status_code, 200)
        finally:
            lab.jobs.clear()

    def test_an_approver_name_that_cannot_be_stored_is_refused_and_not_saved(self):
        pid = self.client.post("/api/processes", json={"name": "x"}).json()["id"]
        self.client.post(f"/api/processes/{pid}/demo", json={})
        self.client.post(f"/api/processes/{pid}/analyze", json={})
        for _ in range(100):
            process = self.client.get(f"/api/processes/{pid}").json()
            if process["runs"][-1]["status"] != "running":
                break
        body = {"name": "bad \ud800", "run_id": "run-01", "plan_md_sha256": process["plan"]["sha256"]["plan.md"]["sha256"]}
        r = self.client.post(f"/api/processes/{pid}/approve", content=json.dumps(body),
                             headers={"content-type": "application/json"})
        self.assertEqual(r.status_code, 400)
        self.assertIsNone(self.client.get(f"/api/processes/{pid}").json()["approval"])


if __name__ == "__main__":
    unittest.main()
