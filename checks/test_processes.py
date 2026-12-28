"""Checks of slice 2a that need no AI: upload, the demo button, the inventory, the plan check, the order of
steps, the analyze stage with a stand-in loop, and approval.

Run from the lab folder:  uv run python -m unittest discover -s checks -v
"""
import asyncio
import hashlib
import json
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path

from factory import analyze_stage, flow
from factory.agent_files import load_agent
from factory.loop_practice import PracticeLoop
from factory.plan_check import check_plan
from factory.processes import ProcessStore, Refused

LAB = Path(__file__).resolve().parent.parent
GOOD = (LAB / "demo" / "workflows" / "1 - Select Members.yxmd").read_text(encoding="utf-8")
# Everything that gives away answers and must never be inside an agent's folder.
KEPT_OUT = [LAB / "answer_key", LAB / "maker", LAB / "checks", LAB / "demo" / "data",
            LAB / "README.md", LAB / "STATUS.md", LAB / "STAGE2_BRIEF.md", LAB / "CLAUDE.md",
            LAB / "docs", LAB / "examples"]


def fingerprints(paths) -> set[str]:
    out = set()
    for root in paths:
        for p in ([root] if root.is_file() else root.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                out.add(hashlib.sha256(p.read_bytes()).hexdigest())
    return out


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ProcessStore(Path(self.tmp.name) / "sandbox", LAB / "demo")
        self.pid = self.store.create("Catalogue mailing")["id"]

    def tearDown(self):
        self.tmp.cleanup()

    def run_agent(self, loop):
        agent = load_agent("analyze")
        run = analyze_stage.prepare(self.store, self.pid, agent, loop)
        return asyncio.run(analyze_stage.run(self.store, self.pid, agent, loop, run))


class Upload(StoreCase):
    def test_demo_button_copies_the_three_workflows_and_the_note_and_nothing_else(self):
        self.store.load_demo(self.pid)
        folder = self.store.folder(self.pid)
        self.assertEqual(sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file()),
                         ["input/notes/README.md", "input/workflows/1 - Select Members.yxmd",
                          "input/workflows/2 - Apply Exclusions.yxmd", "input/workflows/3 - Dedupe and Control.yxmd",
                          "inventory.json"])
        self.assertEqual([f["source"] for f in self.store.get(self.pid)["files"]], ["demo"] * 4)

    def test_nothing_that_gives_away_answers_is_in_any_agent_folder(self):
        self.store.load_demo(self.pid)
        self.run_agent(PracticeLoop())
        inside = fingerprints([self.store.sandbox / "workspace"])
        self.assertEqual(inside & fingerprints(KEPT_OUT), set())
        names = {p.name.lower() for p in (self.store.sandbox / "workspace").rglob("*")}
        for word in ("answer_key", "expected", "rules.md", "reference_calc.py", "members.csv", "status.md"):
            self.assertFalse(any(word in n for n in names), word)

    def test_the_labs_record_is_outside_every_agent_folder(self):
        self.assertNotIn(self.store.workspaces, self.store.state_dir(self.pid).parents)
        self.assertNotIn(self.store.folder(self.pid), self.store.state_dir(self.pid).parents)
        self.assertIn(self.store.sandbox, self.store.state_dir(self.pid).parents)

    def test_upload_reads_the_files_and_keeps_the_inventory(self):
        record = self.store.add_files(self.pid, [("one.yxmd", GOOD), ("note.txt", "run it monthly")])
        self.assertEqual(record["inventory"]["workflows"], 1)
        self.assertEqual(record["inventory"]["tools"], 6)
        self.assertEqual(self.store.inventory(self.pid)["workflows"][0]["name"], "one")
        self.assertEqual((self.store.folder(self.pid) / "inventory.json").read_text(),
                         (self.store.state_dir(self.pid) / "inventory.json").read_text())

    def test_refused_uploads(self):
        bad = {
            "a path, not a name": ("../x.yxmd", GOOD),
            "a folder in the name": ("a/b.yxmd", GOOD),
            "a hidden file": (".x.yxmd", GOOD),
            "a kind of file that is not accepted": ("x.py", "print(1)"),
            "a data file": ("members.csv", "a,b"),
            "not XML": ("x.yxmd", "hello"),
            "XML that is not an Alteryx document": ("x.yxmd", "<Other/>"),
            "an entity declaration": ("x.yxmd", '<!DOCTYPE a [<!ENTITY b "c">]>' + GOOD),
            "an empty file": ("x.txt", "  "),
            "a file that is too large": ("x.txt", "x" * 1_000_001),
            "text that is not text": ("x.txt", 5),
        }
        for why, (name, text) in bad.items():
            with self.subTest(why), self.assertRaises(Refused):
                self.store.add_files(self.pid, [(name, text)])
        self.assertEqual(self.store.get(self.pid)["files"], [])
        self.assertEqual([p for p in self.store.folder(self.pid).rglob("*") if p.is_file()], [])

    def test_a_batch_with_one_bad_file_adds_none(self):
        with self.assertRaises(Refused):
            self.store.add_files(self.pid, [("one.yxmd", GOOD), ("two.yxmd", "<Other/>")])
        self.assertEqual(self.store.get(self.pid)["files"], [])

    def test_same_name_twice_is_refused(self):
        self.store.add_files(self.pid, [("one.yxmd", GOOD)])
        with self.assertRaises(Refused):
            self.store.add_files(self.pid, [("ONE.yxmd", GOOD)])

    def test_bad_names_and_ids(self):
        for name in ("", " ", "x" * 81):
            with self.assertRaises(Refused):
                self.store.create(name)
        for pid in ("", "../x", "nope", "A"):
            with self.assertRaises(Refused):
                self.store.get(pid)

    def test_a_changed_or_added_input_file_is_noticed(self):
        self.store.load_demo(self.pid)
        self.assertEqual(self.store.changed_inputs(self.pid), [])
        folder = self.store.folder(self.pid)
        (folder / "input" / "notes" / "README.md").write_text("changed")
        (folder / "input" / "workflows" / "extra.yxmd").write_text(GOOD)
        self.assertEqual(len(self.store.changed_inputs(self.pid)), 2)
        with self.assertRaises(Refused):
            analyze_stage.prepare(self.store, self.pid, load_agent("analyze"), PracticeLoop())


class Steps(StoreCase):
    def status(self):
        return [s["status"] for s in flow.steps_for(self.store.get(self.pid))]

    def test_eight_steps_and_where_the_process_stands(self):
        not_built = ["waiting"] * 4                          # steps 5 to 8 wait
        self.assertEqual(self.status(), ["now", "waiting", "waiting", "waiting"] + not_built)
        self.store.load_demo(self.pid)
        self.assertEqual(self.status(), ["done", "done", "now", "waiting"] + not_built)
        self.run_agent(PracticeLoop())
        self.assertEqual(self.status(), ["done", "done", "done", "now"] + not_built)
        plan = self.store.current_plan(self.pid)
        self.store.approve(self.pid, "Test Person", plan["run_id"], plan["sha256"]["plan.md"]["sha256"])
        self.assertEqual(self.status(), ["done"] * 4 + ["now", "waiting", "waiting", "waiting"])
        self.assertIn("approved", flow.stands_at(self.store.get(self.pid)))
        self.assertEqual([s["name"] for s in flow.steps_for(self.store.get(self.pid))],
                         ["Upload", "Read", "Analyze", "Approve", "Convert", "Test", "Check in", "Change"])

    def test_a_failed_run_shows_as_failed(self):
        self.store.load_demo(self.pid)
        self.run_agent(_Stubborn())
        self.assertEqual(self.status()[:4], ["done", "done", "failed", "waiting"])
        self.assertIn("did not produce a plan", flow.stands_at(self.store.get(self.pid)))


class _Stubborn(PracticeLoop):
    """A stand-in that leaves tools out every time, or stops on its budget."""

    def __init__(self, stop_reason="UNSPECIFIED", write=True):
        super().__init__()
        self.stop_reason, self.write = stop_reason, write

    @asynccontextmanager
    async def session(self, agent, folder, conversation_id, on_event=None):
        outer = self

        class S:
            async def send(self, message):
                if outer.write:
                    inv = json.loads((folder / "inventory.json").read_text())
                    (folder / "plan.md").write_text("# incomplete")
                    (folder / "plan.json").write_text(json.dumps({"process": "x", "tool_coverage": [
                        {"workflow": inv["workflows"][0]["name"], "tool_id": 1, "decision": "convert", "goes_to": "m"}]}))
                return {"reply": "", "tool_calls": [], "stop_reason": outer.stop_reason,
                        "tokens": {"prompt": 10, "cached": 0, "output": 5, "thoughts": 0, "total": 15}}
        yield S()


class AnalyzeStage(StoreCase):
    def setUp(self):
        super().setUp()
        self.store.load_demo(self.pid)

    def test_a_complete_plan_passes_in_one_turn(self):
        run = self.run_agent(PracticeLoop())
        self.assertEqual((run["status"], len(run["turns"]), run["reason"]), ("passed", 1, ""))
        self.assertEqual(run["check"]["counts"]["tool_coverage"], 34)
        self.assertEqual(sorted(run["outputs"]), ["plan.json", "plan.md"])
        self.assertTrue(run["agent_files_fingerprint"])

    def test_a_gap_in_coverage_gets_one_repair_turn_made_from_the_check(self):
        run = self.run_agent(PracticeLoop(leave_out_tools=2))
        self.assertEqual((run["status"], [t["kind"] for t in run["turns"]]), ("passed", ["task", "repair"]))

    def test_still_incomplete_after_the_repair_turn_fails(self):
        run = self.run_agent(_Stubborn())
        self.assertEqual((run["status"], len(run["turns"])), ("failed", 2))
        self.assertEqual(run["tokens"]["total"], 30)
        self.assertIsNone(self.store.current_plan(self.pid))
        with self.assertRaises(Refused):
            self.store.approve(self.pid, "Test Person", run["run_id"], "x")

    def test_a_run_stopped_on_its_budget_fails_without_a_repair_turn(self):
        run = self.run_agent(_Stubborn(stop_reason="MAX_TOTAL_TOKENS_EXCEEDED"))
        self.assertEqual((run["status"], len(run["turns"])), ("failed", 1))
        self.assertIn("MAX_TOTAL_TOKENS_EXCEEDED", run["reason"])

    def test_a_run_that_reached_files_outside_its_folders_fails(self):
        class Strays(PracticeLoop):
            @asynccontextmanager
            async def session(self, agent, folder, conversation_id, on_event=None):
                async with super().session(agent, folder, conversation_id, on_event) as inner:
                    class S:
                        async def send(self, message):
                            turn = await inner.send(message)
                            turn["tool_calls"].append({"name": "view_file", "path": str(LAB / "README.md"), "error": ""})
                            return turn
                    yield S()
        run = self.run_agent(Strays())
        self.assertEqual(run["status"], "failed")
        self.assertIn("outside its own folders", run["reason"])
        self.assertEqual(self.run_agent(PracticeLoop())["file_calls_outside_its_folders"], [])

    def test_no_files_written_fails(self):
        run = self.run_agent(_Stubborn(write=False))
        self.assertEqual(run["status"], "failed")
        self.assertIn("plan.md", run["reason"])

    def test_the_task_message_holds_the_inventory_and_only_paths_inside_the_folder(self):
        agent, folder = load_agent("analyze"), self.store.folder(self.pid)
        message = agent.task(process_name="x", folder=str(folder), file_list=analyze_stage._file_list(folder),
                             inventory_json=self.store.refresh_workspace_inventory(self.pid))
        self.assertIn('"typed_values"', message)
        self.assertNotIn("{inventory_json}", message)
        for word in ("answer_key", "expected", "STATUS", "maker/"):
            self.assertNotIn(word, message)

    def test_the_plan_shown_and_approved_is_the_labs_copy_not_the_agents_file(self):
        self.run_agent(PracticeLoop())
        before = self.store.current_plan(self.pid)
        (self.store.folder(self.pid) / "plan.md").write_text("changed afterwards")
        self.assertEqual(self.store.current_plan(self.pid), before)


class Approve(StoreCase):
    def setUp(self):
        super().setUp()
        self.store.load_demo(self.pid)
        self.run_agent(PracticeLoop())
        self.plan = self.store.current_plan(self.pid)
        self.sha = self.plan["sha256"]["plan.md"]["sha256"]

    def test_records_who_and_when_and_which_plan(self):
        approval = self.store.approve(self.pid, "  Test   Person ", self.plan["run_id"], self.sha)["approval"]
        self.assertEqual(approval["approved_by"], "Test Person")
        self.assertRegex(approval["approved_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual((approval["run_id"], approval["plan_md_sha256"]), ("run-01", self.sha))
        self.assertEqual(json.loads((self.store.state_dir(self.pid) / "process.json").read_text())["approval"], approval)

    def test_needs_a_name_and_the_plan_that_is_current(self):
        for who, run_id, sha in (("", "run-01", self.sha), ("A", "run-01", "0" * 64), ("A", "run-09", self.sha)):
            with self.assertRaises(Refused):
                self.store.approve(self.pid, who, run_id, sha)
        self.assertIsNone(self.store.get(self.pid)["approval"])

    def test_after_approval_the_plan_is_fixed(self):
        self.store.approve(self.pid, "A", self.plan["run_id"], self.sha)
        with self.assertRaises(Refused):
            self.store.approve(self.pid, "B", self.plan["run_id"], self.sha)
        with self.assertRaises(Refused):
            analyze_stage.prepare(self.store, self.pid, load_agent("analyze"), PracticeLoop())

    def test_files_cannot_change_once_an_agent_has_run(self):
        with self.assertRaises(Refused):
            self.store.add_files(self.pid, [("late.txt", "x")])


class PlanCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        store = ProcessStore(Path(cls.tmp.name) / "sandbox", LAB / "demo")
        pid = store.create("x")["id"]
        store.load_demo(pid)
        agent = load_agent("analyze")
        asyncio.run(analyze_stage.run(store, pid, agent, PracticeLoop(),
                                      analyze_stage.prepare(store, pid, agent, PracticeLoop())))
        cls.inv = store.inventory(pid)
        cls.good = store.current_plan(pid)["data"]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def problems(self, change) -> list[str]:
        plan = json.loads(json.dumps(self.good))
        change(plan)
        return check_plan(json.dumps(plan), self.inv)["problems"]

    def test_good_plan_has_no_problems(self):
        self.assertEqual(self.problems(lambda p: None), [])

    def test_what_the_check_catches(self):
        cases = {
            "a tool left out": lambda p: p["tool_coverage"].pop(),
            "a tool twice": lambda p: p["tool_coverage"].append(dict(p["tool_coverage"][0])),
            "a tool that is not in the inventory": lambda p: p["tool_coverage"].append(
                {"workflow": "nope", "tool_id": 1, "decision": "drop", "goes_to": "x"}),
            "a decision that is not allowed": lambda p: p["tool_coverage"][0].update(decision="maybe"),
            "a typed-in value left out": lambda p: p["typed_values"].pop(),
            "a treatment that is not allowed": lambda p: p["typed_values"][0].update(treatment="ignore"),
            "a test that covers nothing real": lambda p: p["tests"][0].update(covers=["R9"]),
            "a rule no test covers": lambda p: p["rules"].append({"id": "R2", "rule": "x"}),
            "no models": lambda p: p["combine"].update(models=[]),
            "a missing section": lambda p: p.pop("traps"),
            "no rules": lambda p: p.update(rules=[]),
        }
        for why, change in cases.items():
            with self.subTest(why):
                self.assertTrue(self.problems(change))

    def test_not_json(self):
        self.assertFalse(check_plan("{not json", self.inv)["ok"])
        self.assertFalse(check_plan("[]", self.inv)["ok"])


if __name__ == "__main__":
    unittest.main()
