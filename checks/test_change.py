"""Checks of slice 2d: one change in plain words (step 8). No AI, no cloud, no GitHub: the loop and the runner
are stand-ins, and the "repository" is a bare git repository in a temporary folder. The stand-in for the
change agent adds one comment line and changes no logic, so these tests are about the order of the steps
and what is kept apart, never about whether a change is made correctly.

Run from the lab folder:  uv run python -m unittest discover -s checks -v
"""
import asyncio
import json
import re
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path

from factory import checkin, convert_stage, flow
from factory.agent_files import AGENTS, load_agent
from factory.alteryx_reader import inventory
from factory.compare import parse_csv
from factory.loop_practice import PracticeLoop, practice_model_name
from factory.processes import ProcessStore, Refused, sha256

try:
    from test_checkin import WHO, git
    from test_convert import EXPECTED, SOURCE_TABLES, ScriptedRunner, convert, expected_rows_for
    from test_convert import practice_process as plain_process
except ImportError:                                   # when run as checks.test_change
    from checks.test_checkin import WHO, git
    from checks.test_convert import EXPECTED, SOURCE_TABLES, ScriptedRunner, convert, expected_rows_for
    from checks.test_convert import practice_process as plain_process

LAB = Path(__file__).resolve().parent.parent
CHANGE_EXPECTED = LAB / "answer_key" / "expected_change_control_every_10"
DEMO_CHANGE = {"text": "Hold back every 10th member number instead of every 20th.", "expected": CHANGE_EXPECTED}


class Change(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store, self.pid = plain_process(self.tmp.name)
        # The same folders, now with the demo's example change known to the store.
        self.store = ProcessStore(store.sandbox, LAB / "demo", EXPECTED, DEMO_CHANGE)
        self.remote = Path(self.tmp.name) / "remote.git"
        self.remote.mkdir()
        git(self.remote, "init", "--quiet", "--bare", "--initial-branch=main")

    def tearDown(self):
        self.tmp.cleanup()

    def check_in(self):
        return checkin.check_in(self.store, self.pid, **WHO, remote=str(self.remote), allow_local=True)

    def checked_in_first_result(self):
        run, _ = convert(self.store, self.pid, rows_for=expected_rows_for(self.store, self.pid))
        self.assertEqual(run["status"], "passed")
        self.check_in()

    def ask(self, text=DEMO_CHANGE["text"]):
        self.store.request_change(self.pid, text, "Test Person")
        return self.store.open_change(self.store.get(self.pid))

    def rows_of_the_change(self, wrong=None):
        """The stand-in runner hands back the expected rows of the open change as "what the models made"."""
        change = self.store.open_change(self.store.get(self.pid))
        by_model = {practice_model_name(e["stands_for"]): e for e in change["expected"]}

        def rows_for(model, attempt):
            columns, rows = self.store.expected_rows(self.pid, by_model[model])
            return wrong(model, attempt, columns, rows) if wrong else (columns, rows)
        return rows_for

    def run_change(self, loop=None, wrong=None):
        agent, loop = load_agent("change"), loop or PracticeLoop()
        runner = ScriptedRunner(SOURCE_TABLES, rows_for=self.rows_of_the_change(wrong))
        run = convert_stage.prepare_change(self.store, self.pid, agent, loop, runner, runner.sources())
        return asyncio.run(convert_stage.run(self.store, self.pid, agent, loop, runner, run))

    def steps(self):
        return [s["status"] for s in flow.steps_for(self.store.get(self.pid))]

    def test_the_whole_of_step_8_and_what_it_never_turns_back(self):
        self.checked_in_first_result()
        self.assertEqual(self.steps(), ["done"] * 7 + ["now"])
        first_expected = json.dumps(self.store.get(self.pid)["expected"], sort_keys=True)
        change = self.ask()
        self.assertEqual((change["change_id"], change["status"], change["expected"]), ("change-01", "open", []))
        self.assertIn("add the expected outputs of the change", flow.stands_at(self.store.get(self.pid)))
        agent, runner = load_agent("change"), ScriptedRunner(SOURCE_TABLES)
        with self.assertRaisesRegex(Refused, "also those the change should not move"):
            convert_stage.prepare_change(self.store, self.pid, agent, PracticeLoop(), runner, runner.sources())
        self.store.load_demo_expected(self.pid, change_id="change-01")
        record = self.store.get(self.pid)
        change = self.store.open_change(record)
        self.assertEqual(sorted((e["stands_for"], e["rows"]) for e in change["expected"]),
                         [("2 - Candidates After Exclusions.csv", 170), ("3 - Control Group.csv", 19),
                          ("3 - Final Mailing List.csv", 145), ("stg_candidates", 189)])
        # The change has a set of expected outputs of its own. The first set is untouched, so nothing is undone.
        self.assertEqual(json.dumps(record["expected"], sort_keys=True), first_expected)
        self.assertTrue((self.store.state_dir(self.pid) / "expected-change-01").is_dir())
        self.assertEqual(self.steps(), ["done"] * 7 + ["now"])

        run = self.run_change()
        self.assertEqual((run["status"], run["kind"], run["change_id"], run["based_on"]),
                         ("passed", "change", "change-01", "convert-01"))
        self.assertEqual(len(run["attempts"][0]["comparisons"]), 4)              # all four, also the two that do not move
        differs = run["attempts"][0]["changed_against_base"]
        self.assertEqual((differs["added"], differs["removed"]), ([], []))
        self.assertEqual(len(differs["changed"]), 2)                             # one model file and conversion.json
        self.assertIn("conversion.json", differs["changed"])
        self.assertEqual(self.steps(), ["done"] * 7 + ["now"])
        self.assertIn("Next: check it in", flow.stands_at(self.store.get(self.pid)))

        entry = self.check_in()
        self.assertEqual((entry["status"], entry["change_id"], entry["conversion"]), ("done", "change-01", run["run_id"]))
        self.assertEqual(git(self.remote, "rev-list", "--count", "main"), "2")   # a second commit on the first
        message = git(self.remote, "log", "-1", "--format=%B", "main")
        self.assertIn("change-01 made and tested", message)
        self.assertIn(DEMO_CHANGE["text"], message)
        note = git(self.remote, "show", f"main:{self.pid}/changes/change-01.md")
        self.assertIn(DEMO_CHANGE["text"], note)
        self.assertIn("changed: `conversion.json`", note)
        readme = git(self.remote, "show", f"main:{self.pid}/README.md")
        self.assertIn("departs from the approved plan", readme)
        first_plan = git(self.remote, "show", f"main~1:{self.pid}/plan/plan.json")
        self.assertEqual(git(self.remote, "show", f"main:{self.pid}/plan/plan.json"), first_plan)   # the plan is not edited
        record = self.store.get(self.pid)
        self.assertEqual(record["changes"][0]["status"], "checked_in")
        self.assertEqual(self.steps(), ["done"] * 8)
        self.assertIn("Step 8 is done", flow.stands_at(record))

    def test_an_output_the_change_should_not_move_is_compared_too(self):
        self.checked_in_first_result()
        self.ask()
        self.store.load_demo_expected(self.pid, change_id="change-01")

        def an_earlier_output_moved(model, attempt, columns, rows):
            return columns, (rows[:-1] if "stg_candidates" in model else rows)
        run = self.run_change(wrong=an_earlier_output_moved)
        self.assertEqual((run["status"], len(run["attempts"])), ("failed", 3))
        self.assertIn("`practice_stg_candidates` (stands for stg_candidates): does NOT match",
                      run["attempts"][0]["feedback_sent"])
        self.assertIn("A person takes over", run["reason"])
        record = self.store.get(self.pid)
        self.assertEqual(self.steps(), ["done"] * 7 + ["failed"])                # the first result stands
        self.assertIn("did not pass within its attempts", flow.stands_at(record))
        with self.assertRaisesRegex(Refused, "has not passed its test"):
            self.check_in()
        self.assertEqual(git(self.remote, "rev-list", "--count", "main"), "1")

    def test_the_agent_must_say_what_it_changed_and_must_change_something(self):
        self.checked_in_first_result()
        self.ask()
        self.store.load_demo_expected(self.pid, change_id="change-01")
        run = self.run_change(loop=PracticeLoop(forget_the_entry=True))
        self.assertEqual((run["status"], len(run["attempts"])), ("passed", 2))
        self.assertIn('`changes` needs an entry with `id` "change-01"', run["attempts"][0]["feedback_sent"])

        class DoesNothing(PracticeLoop):
            @asynccontextmanager
            async def session(self, agent, folder, conversation_id, on_event=None):
                class Session:
                    async def send(self, message):
                        return {"reply": "nothing to do", "tool_calls": [], "stop_reason": "UNSPECIFIED",
                                "tokens": {"prompt": 0, "cached": 0, "output": 0, "thoughts": 0, "total": 0}}
                yield Session()
        self.tearDown()
        self.setUp()
        self.checked_in_first_result()
        self.ask()
        self.store.load_demo_expected(self.pid, change_id="change-01")
        run = self.run_change(loop=DoesNothing())
        self.assertEqual(run["status"], "failed")
        self.assertTrue(any("`changes` needs an entry" in p for p in run["attempts"][0]["check"]["problems"]))

    def test_saying_a_change_was_made_without_touching_a_definition_file_is_not_a_change(self):
        """Only conversion.json differs: the entry is there, the code is as it was."""
        class OnlyClaims(PracticeLoop):
            @asynccontextmanager
            async def session(self, agent, folder, conversation_id, on_event=None):
                class Session:
                    async def send(self, message):
                        path = Path(folder) / "conversion.json"
                        data = json.loads(path.read_text(encoding="utf-8"))
                        data["changes"] = [{"id": "change-01", "what": "done, trust me", "files": []}]
                        path.write_text(json.dumps(data), encoding="utf-8")
                        return {"reply": "done", "tool_calls": [], "stop_reason": "UNSPECIFIED",
                                "tokens": {"prompt": 0, "cached": 0, "output": 0, "thoughts": 0, "total": 0}}
                yield Session()
        self.checked_in_first_result()
        self.ask()
        self.store.load_demo_expected(self.pid, change_id="change-01")
        run = self.run_change(loop=OnlyClaims())
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["attempts"][0]["changed_against_base"]["changed"], ["conversion.json"])
        self.assertIn("No definition file differs", run["attempts"][0]["check"]["problems"][0])
        self.assertEqual(run["attempts"][0]["compile"], None)                    # nothing was sent to be run

    def test_steps_5_to_7_stay_with_the_checked_in_result_whatever_happens_later(self):
        self.checked_in_first_result()
        self.ask()
        with self.assertRaisesRegex(Refused, "they are fixed"):                  # not while a change is open either
            self.store.set_decisions(self.pid, [{"about": "a", "decision": "b"}], "T")
        with self.assertRaisesRegex(Refused, "they are fixed"):
            self.store.load_demo_expected(self.pid)                              # the first set, not the change's
        self.store.load_demo_expected(self.pid, change_id="change-01")
        # A change run that breaks off and can only be closed by the last net keeps what it is.
        agent, loop = load_agent("change"), PracticeLoop()
        runner = ScriptedRunner(SOURCE_TABLES, rows_for=self.rows_of_the_change())
        run = convert_stage.prepare_change(self.store, self.pid, agent, loop, runner, runner.sources())
        closed = self.store.close_conversion(self.pid, run["run_id"], "broke off")
        self.assertEqual((closed["kind"], closed["change_id"], closed["status"]), ("change", "change-01", "failed"))
        self.assertEqual(self.steps(), ["done"] * 7 + ["failed"])
        self.assertIn("Step 8", flow.stands_at(self.store.get(self.pid)))
        with self.assertRaisesRegex(Refused, "already worked on the open change"):
            self.ask("Another wording, after a real run has existed for it.")
        self.run_change()
        self.assertEqual(self.steps(), ["done"] * 7 + ["now"])

    def test_a_pass_of_a_change_stops_counting_when_its_expected_outputs_change(self):
        self.checked_in_first_result()
        self.ask()
        self.store.load_demo_expected(self.pid, change_id="change-01")
        self.run_change()
        final = EXPECTED / "3 - Final Mailing List.csv"                           # another answer, added afterwards
        self.store.add_expected(self.pid, [(final.name, final.read_text(encoding="utf-8"))], change_id="change-01")
        self.assertIn("no longer counts", flow.stands_at(self.store.get(self.pid)))
        with self.assertRaisesRegex(Refused, "changed after the run passed"):
            self.check_in()
        self.assertEqual(self.steps(), ["done"] * 7 + ["now"])

    def test_a_change_can_be_withdrawn_and_the_next_one_asked_for(self):
        self.checked_in_first_result()
        self.ask()
        self.store.load_demo_expected(self.pid, change_id="change-01")
        run = self.run_change(wrong=lambda model, attempt, columns, rows: (columns, rows[:-1]))
        self.assertEqual(run["status"], "failed")
        with self.assertRaises(Refused):
            self.store.withdraw_change(self.pid, " ")
        record = self.store.withdraw_change(self.pid, "Test Person")
        self.assertEqual((record["changes"][0]["status"], record["changes"][0]["withdrawn_by"]), ("withdrawn", "Test Person"))
        self.assertIsNone(self.store.open_change(record))
        self.assertEqual(self.steps(), ["done"] * 7 + ["now"])                   # nothing is stuck
        with self.assertRaisesRegex(Refused, "nothing new to check in"):
            self.check_in()
        with self.assertRaisesRegex(Refused, "no open change to withdraw"):
            self.store.withdraw_change(self.pid, "Test Person")
        self.assertEqual(self.ask()["change_id"], "change-02")
        self.assertEqual(git(self.remote, "rev-list", "--count", "main"), "1")

    def test_a_practice_run_alone_does_not_stop_a_change_from_being_reworded(self):
        from factory.cloud_practice import PracticeRunner

        self.checked_in_first_result()
        self.ask()
        self.store.load_demo_expected(self.pid, change_id="change-01")
        agent, loop = load_agent("change"), PracticeLoop()
        runner = PracticeRunner(SOURCE_TABLES, rows_for=self.rows_of_the_change())
        run = convert_stage.prepare_change(self.store, self.pid, agent, loop, runner, runner.sources())
        asyncio.run(convert_stage.run(self.store, self.pid, agent, loop, runner, run))
        self.assertEqual(self.ask("Hold back every 5th number instead of every 20th.")["change_id"], "change-01")

    def test_a_change_tested_with_uploaded_outputs_is_not_labelled_as_the_demos_own_answer(self):
        self.checked_in_first_result()
        self.ask("Hold back every 5th number instead of every 20th.")
        files = [(p.name, p.read_text(encoding="utf-8")) for p in sorted(CHANGE_EXPECTED.glob("*.csv"))]
        self.store.add_expected(self.pid, files, change_id="change-01")           # uploaded, not the demo button
        self.run_change()
        self.check_in()
        readme = git(self.remote, "show", f"main:{self.pid}/README.md")
        self.assertNotIn("hand-written script", readme)
        self.assertIn("`Hold back every 5th number instead of every 20th.`", readme)
        first = git(self.remote, "show", f"main~1:{self.pid}/README.md")
        self.assertIn("hand-written script", first)                              # the first result was the demo's

    def test_a_checked_in_change_whose_run_is_gone_from_the_record_stops_the_next_check_in(self):
        self.checked_in_first_result()
        self.ask()
        self.store.load_demo_expected(self.pid, change_id="change-01")
        self.run_change()
        self.check_in()
        self.ask("Hold back every 5th number instead of every 10th.")
        files = [(p.name, p.read_text(encoding="utf-8")) for p in sorted(EXPECTED.glob("*.csv"))]
        self.store.add_expected(self.pid, files, change_id="change-02")
        self.run_change()
        record = self.store.get(self.pid)
        record["changes"][0]["conversion"] = "convert-99"
        self.store._save(record)
        with self.assertRaisesRegex(Refused, "its note cannot be written"):
            self.check_in()
        self.assertEqual(git(self.remote, "rev-list", "--count", "main"), "2")   # the earlier note was not dropped

    def test_what_the_agent_is_handed_for_a_change(self):
        self.checked_in_first_result()
        self.ask()
        self.store.load_demo_expected(self.pid, change_id="change-01")
        self.run_change()
        folder = self.store.folder(self.pid)
        request = json.loads((folder / "change.json").read_text(encoding="utf-8"))
        self.assertEqual((request["id"], request["change"]), ("change-01", DEMO_CHANGE["text"]))
        self.assertIn("goes before the decisions", request["what_this_is"])
        self.assertTrue((folder / "dataform" / "definitions" / "sources" / "members.sqlx").is_file())
        # Nothing of the change's expected outputs is in any folder an agent can reach.
        marks = set()
        for path in CHANGE_EXPECTED.glob("3 - *.csv"):
            marks.update(path.read_text(encoding="utf-8").splitlines()[1:4])
        for path in (self.store.sandbox / "workspace").rglob("*"):
            if path.is_file():
                text = path.read_text(encoding="utf-8", errors="replace")
                for mark in marks:
                    self.assertNotIn(mark, text)
        # A base that was altered in the lab's record after it was tested stops the next run of the change.
        copy = self.store.state_dir(self.pid) / "conversions" / "convert-01" / "files" / "conversion.json"
        copy.write_text(copy.read_text(encoding="utf-8") + " ", encoding="utf-8")
        agent, runner = load_agent("change"), ScriptedRunner(SOURCE_TABLES)
        with self.assertRaisesRegex(Refused, "not as it was tested"):
            convert_stage.prepare_change(self.store, self.pid, agent, PracticeLoop(), runner, runner.sources())

    def test_asking_for_a_change_and_what_is_refused(self):
        with self.assertRaisesRegex(Refused, "Check in the result first"):
            self.ask()
        self.checked_in_first_result()
        for text, who in (("too short", "T"), ("x" * 1001, "T"), (DEMO_CHANGE["text"], " ")):
            with self.subTest(text[:12]), self.assertRaises(Refused):
                self.store.request_change(self.pid, text, who)
        self.ask("Hold back every 5th number instead of every 20th.")
        with self.assertRaisesRegex(Refused, "only for its own example change"):
            self.store.load_demo_expected(self.pid, change_id="change-01")       # other words, no ready-made answer
        with self.assertRaisesRegex(Refused, "no open change"):
            self.store.add_expected(self.pid, [("stg_candidates.csv", "a\n1\n")], change_id="change-07")
        change = self.ask()                                                      # reworded before any run: allowed
        self.assertEqual((change["change_id"], change["text"], len(self.store.get(self.pid)["changes"])),
                         ("change-01", DEMO_CHANGE["text"], 1))
        self.store.load_demo_expected(self.pid, change_id="change-01")
        self.assertEqual(len(self.ask()["expected"]), 0)                         # rewording drops the expected outputs
        self.store.load_demo_expected(self.pid, change_id="change-01")
        self.run_change()
        with self.assertRaisesRegex(Refused, "already worked on the open change"):
            self.ask("Something else entirely, after the agent has worked.")
        # Once a change exists, converting from the plan again is refused: it would undo the change.
        with self.assertRaisesRegex(Refused, "would put it aside"):
            convert(self.store, self.pid)
        self.check_in()
        with self.assertRaisesRegex(Refused, "nothing new to check in"):
            self.check_in()
        second = self.ask("Hold back every 5th number instead of every 10th.")
        self.assertEqual(second["change_id"], "change-02")
        self.assertEqual(self.steps(), ["done"] * 7 + ["now"])

    def test_a_second_change_starts_from_the_first_and_both_notes_are_checked_in(self):
        self.checked_in_first_result()
        self.ask()
        self.store.load_demo_expected(self.pid, change_id="change-01")
        first = self.run_change()
        self.check_in()
        self.ask("Hold back every 5th number instead of every 10th.")
        files = [(p.name, p.read_text(encoding="utf-8")) for p in sorted(EXPECTED.glob("*.csv"))]
        self.store.add_expected(self.pid, files, change_id="change-02")           # another answer than change-01's
        second = self.run_change()
        self.assertEqual((second["based_on"], second["change_id"]), (first["run_id"], "change-02"))
        # Each change is compared with its own expected outputs, never with another change's.
        held = lambda run: next(c["result"]["expected_rows"] for c in run["attempts"][-1]["comparisons"]
                                if c["today"] == "3 - Control Group.csv")
        self.assertEqual((held(first), held(second)), (19, 10))
        self.check_in()
        names = git(self.remote, "ls-tree", "-r", "--name-only", "main").splitlines()
        self.assertIn(f"{self.pid}/changes/change-01.md", names)
        self.assertIn(f"{self.pid}/changes/change-02.md", names)
        conversion = json.loads(git(self.remote, "show", f"main:{self.pid}/conversion.json"))
        self.assertEqual([c["id"] for c in conversion["changes"]], ["change-01", "change-02"])
        self.assertEqual(git(self.remote, "rev-list", "--count", "main"), "3")

    def test_a_practice_run_of_a_change_does_not_count(self):
        from factory.cloud_practice import PracticeRunner

        self.checked_in_first_result()
        self.ask()
        self.store.load_demo_expected(self.pid, change_id="change-01")
        agent, loop = load_agent("change"), PracticeLoop()
        runner = PracticeRunner(SOURCE_TABLES, rows_for=self.rows_of_the_change())
        run = convert_stage.prepare_change(self.store, self.pid, agent, loop, runner, runner.sources())
        run = asyncio.run(convert_stage.run(self.store, self.pid, agent, loop, runner, run))
        self.assertEqual(run["status"], "passed")
        self.assertEqual(self.steps(), ["done"] * 7 + ["now"])
        with self.assertRaisesRegex(Refused, "not made yet"):
            self.check_in()


class ChangeAgentFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agent = load_agent("change")

    def test_the_agent_has_its_own_instructions_one_own_skill_and_shares_the_rest(self):
        self.assertEqual([s.name for s in self.agent.skills],
                         ["alteryx-to-bigquery-sql", "apply-a-change", "dataform-definitions", "fix-from-feedback",
                          "same-result-as-today", "write-conversion-json", "write-the-tests"])
        for skill in self.agent.skills:
            self.assertIn(f"`{skill.name}`", self.agent.instructions)
        convert_agent = load_agent("convert")
        shared = {s.name: s.content for s in convert_agent.skills}
        for skill in self.agent.skills:
            if skill.name != "apply-a-change":
                self.assertEqual(skill.content, shared[skill.name])              # one copy of each how-to file
        self.assertNotEqual(self.agent.fingerprint, convert_agent.fingerprint)
        self.assertLessEqual(self.agent.max_total_tokens, 1_200_000)
        self.assertEqual(1 + self.agent.repair_turns, 3)
        for placeholder in ("{process_name}", "{folder}", "{file_list}", "{max_attempts}", "{change_text}", "{change_id}"):
            self.assertIn(placeholder, self.agent.task_template)

    def test_the_fingerprint_covers_the_shared_how_to_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, shared in (("giver", []), ("taker", ["giver/one"])):
                folder = root / name
                (folder / "skills").mkdir(parents=True)
                (folder / "instructions.md").write_text("x", encoding="utf-8")
                (folder / "task.md").write_text("x", encoding="utf-8")
                (folder / "agent.json").write_text(json.dumps({
                    "name": name, "purpose": "x", "tools": ["read_file"], "outputs": [], "shared_skills": shared,
                    "budget": {"max_model_calls": 1, "max_total_tokens": 1}}), encoding="utf-8")
            skill = root / "giver" / "skills" / "one" / "SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("---\nname: one\ndescription: d\n---\nfirst wording\n", encoding="utf-8")
            before = load_agent("taker", root).fingerprint
            skill.write_text("---\nname: one\ndescription: d\n---\nsecond wording\n", encoding="utf-8")
            self.assertNotEqual(load_agent("taker", root).fingerprint, before)

    def test_a_shared_skill_that_does_not_exist_is_an_error_and_names_cannot_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, shared in (("a", ["b/nope"]), ("c", ["../x/y"]), ("d", ["d/own"])):
                folder = root / name
                (folder / "skills").mkdir(parents=True)
                (folder / "instructions.md").write_text("x", encoding="utf-8")
                (folder / "task.md").write_text("x", encoding="utf-8")
                (folder / "agent.json").write_text(json.dumps({
                    "name": name, "purpose": "x", "tools": ["read_file"], "outputs": [], "shared_skills": shared,
                    "budget": {"max_model_calls": 1, "max_total_tokens": 1}}), encoding="utf-8")
                with self.subTest(shared), self.assertRaises(ValueError):
                    load_agent(name, root)

    def test_the_agents_own_files_know_no_loop_and_hold_nothing_of_the_demo(self):
        own = [p for p in (AGENTS / "change").rglob("*") if p.is_file() and not p.name.startswith(".")]
        everything = " ".join(p.read_text(encoding="utf-8") for p in own).lower()
        for word in ("antigravity", "gemini", "view_file", "create_file", "localharness"):
            self.assertNotIn(word, everything)
        inv = inventory(LAB / "demo" / "workflows")
        words = set()
        for w in inv["workflows"]:
            words.add(w["name"].lower())
            for key in ("tables_read", "tables_written", "files_read", "files_written"):
                for thing in w[key]:
                    words.add(thing.lower())
                    words.add(Path(thing.replace("\\", "/")).name.lower())
        for v in inv["typed_values"]:
            words.update(str(x).lower() for x in v["values"])
        for path in list((LAB / "demo" / "data").glob("*.csv")) + list(EXPECTED.glob("*.csv")) \
                + list(CHANGE_EXPECTED.glob("*.csv")):
            columns, rows = parse_csv(path.read_text(encoding="utf-8"))
            words.update(c.lower() for c in columns)
            words.update(v.lower() for row in rows for v in row)
        words.update(("book club", "bookclub", "catalogue", "do-not-contact", "do_not_contact", "opt-out", "opt_out",
                      "member", "members", "control group", "mailing", "staff", "household", "hold back", "held back",
                      "every 10th", "every 20th", "10th", "20th"))
        everyday = {"work", "home", "mail", "active", "standard", "status", "city", "state", "control"}
        words = {w for w in words if len(w) >= 4} - everyday
        for path in own:
            text = path.read_text(encoding="utf-8").lower()
            for word in sorted(words):
                found = re.search(r"(?<![a-z0-9_])" + re.escape(word) + r"(?![a-z0-9_])", text)
                self.assertIsNone(found, f"{path.name} holds the demo's own word {word!r}")


class AnswerKeyOfTheChange(unittest.TestCase):
    """The expected outputs of the demo's example change, as the answer key script worked them out."""

    def rows(self, folder, name):
        return parse_csv((folder / name).read_text(encoding="utf-8"))[1]

    def test_only_the_two_last_outputs_move_and_nobody_is_lost(self):
        for name in ("stg_candidates.csv", "2 - Candidates After Exclusions.csv"):
            self.assertEqual(sha256((EXPECTED / name).read_bytes()), sha256((CHANGE_EXPECTED / name).read_bytes()))
        before = len(self.rows(EXPECTED, "3 - Final Mailing List.csv")) + len(self.rows(EXPECTED, "3 - Control Group.csv"))
        mailed = self.rows(CHANGE_EXPECTED, "3 - Final Mailing List.csv")
        held = self.rows(CHANGE_EXPECTED, "3 - Control Group.csv")
        self.assertEqual((len(mailed), len(held), len(mailed) + len(held)), (145, 19, before))
        self.assertTrue(all(int(r[0]) % 10 == 0 for r in held))
        self.assertTrue(all(int(r[0]) % 10 for r in mailed))


if __name__ == "__main__":
    unittest.main()
