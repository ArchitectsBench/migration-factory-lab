"""Checks of slice 2b: the comparison, the shape check of a conversion, the convert agent's files, and the
order of steps 5 and 6. No AI is called and no cloud is touched: the loop and the runner are stand-ins.

Run from the lab folder:  uv run python -m unittest discover -s checks -v
"""
import asyncio
import json
import re
import tempfile
import unittest
from pathlib import Path

from factory import analyze_stage, convert_stage, flow
from factory.agent_files import AGENTS, KNOWN_TOOLS, load_agent
from factory.alteryx_reader import inventory
from factory.cloud_dataform import DataformRunner, settings_yaml
from factory.cloud_practice import PracticeRunner
from factory.compare import NotATable, compare, feedback_lines, parse_csv
from factory.conversion_check import check_compiled, check_conversion, config_block, kind_of
from factory.loop_practice import PracticeLoop, practice_model_name
from factory.processes import ProcessStore, Refused

LAB = Path(__file__).resolve().parent.parent
EXPECTED = LAB / "answer_key" / "expected"
SOURCE_TABLES = [{"name": n, "rows": 0, "columns": []} for n in ("members", "addresses", "mail_opt_outs",
                                                                 "do_not_contact")]


class Compare(unittest.TestCase):
    COLUMNS = ["id", "name", "city"]
    ROWS = [["1", "Ada", "Northby"], ["2", "Bo", "Southby"], ["3", "Cy", ""]]

    def run_compare(self, columns, rows, key=("id",)):
        return compare(self.COLUMNS, self.ROWS, columns, rows, list(key) if key else None)

    def test_the_same_rows_in_another_order_match(self):
        agent, owner = self.run_compare(self.COLUMNS, list(reversed(self.ROWS)))
        self.assertTrue(agent["ok"])
        self.assertEqual((agent["expected_rows"], agent["actual_rows"]), (3, 3))

    def test_null_and_empty_text_count_as_the_same_and_numbers_as_text(self):
        agent, _ = self.run_compare(self.COLUMNS, [[1, "Ada", "Northby"], [2, "Bo", "Southby"], [3, "Cy", None]])
        self.assertTrue(agent["ok"])

    def test_what_a_mismatch_reports(self):
        cases = {
            "a row missing": (self.COLUMNS, self.ROWS[:2], {"rows_missing": 1}),
            "a row extra": (self.COLUMNS, self.ROWS + [["4", "Di", "Eastby"]], {"rows_extra": 1}),
            "a value differs": (self.COLUMNS, [["1", "Ada", "Westby"]] + self.ROWS[1:],
                                {"rows_differing": 1, "differing_columns": {"city": 1}}),
            "a column missing": (["id", "name"], [r[:2] for r in self.ROWS], {"columns_missing": ["city"]}),
            "a column extra": (self.COLUMNS + ["x"], [r + ["y"] for r in self.ROWS], {"columns_extra": ["x"]}),
            "columns in another order": (["id", "city", "name"], [[r[0], r[2], r[1]] for r in self.ROWS],
                                         {"column_order_differs": True}),
            "a trailing space": (self.COLUMNS, [["1", "Ada ", "Northby"]] + self.ROWS[1:],
                                 {"differing_columns": {"name": 1}}),
        }
        for why, (columns, rows, want) in cases.items():
            with self.subTest(why):
                agent, _ = self.run_compare(columns, rows)
                self.assertFalse(agent["ok"])
                for key, value in want.items():
                    self.assertEqual(agent[key], value)

    def test_without_a_usable_key_whole_rows_are_compared(self):
        doubled = self.ROWS + [self.ROWS[0]]
        agent, _ = self.run_compare(self.COLUMNS, doubled)                      # the key is there twice
        self.assertEqual((agent["matched_by"], agent["rows_extra"], agent["ok"]), ("whole rows", 1, False))
        self.assertTrue(agent["notes"])
        agent, _ = self.run_compare(self.COLUMNS, self.ROWS, key=None)
        self.assertEqual((agent["matched_by"], agent["ok"]), ("whole rows", True))

    def test_the_agents_part_never_holds_a_value_or_a_key(self):
        """Counts and column names only. Checked on every kind of mismatch at once."""
        expected = [["k-alpha", "v-bravo", "v-charlie"], ["k-delta", "v-echo", "v-foxtrot"],
                    ["k-golf", "v-hotel", "v-india"]]
        actual = [["k-alpha", "v-CHANGED", "v-charlie"], ["k-zulu", "v-yankee", "v-xray"]]
        agent, owner = compare(self.COLUMNS, expected, self.COLUMNS, actual, ["id"])
        said = json.dumps(agent) + "\n".join(feedback_lines("out.csv", "model_x", agent))
        for row in expected + actual:
            for value in row:
                self.assertNotIn(value, said)
        self.assertEqual(owner["examples_missing"], [["k-delta"], ["k-golf"]])       # the owner does see them
        self.assertEqual(owner["examples_differing"][0]["expected"], "v-bravo")
        self.assertIn("name (1 rows)", said)

    def test_parse_csv_is_strict(self):
        self.assertEqual(parse_csv("a,b\n1,2\n\n"), (["a", "b"], [["1", "2"]]))
        self.assertEqual(parse_csv('a,b\n"x, y",2\n')[1], [["x, y", "2"]])
        for bad in ("", "a,a\n1,2\n", "a,b\n1\n", "a,\n1,2\n"):
            with self.subTest(bad), self.assertRaises(NotATable):
                parse_csv(bad)


def practice_process(tmp: str, expected: bool = True, decisions: bool = True) -> tuple[ProcessStore, str]:
    """A process with an approved practice plan, as far as the start of a conversion."""
    store = ProcessStore(Path(tmp) / "sandbox", LAB / "demo", EXPECTED)
    pid = store.create("Trial")["id"]
    store.load_demo(pid)
    agent = load_agent("analyze")
    asyncio.run(analyze_stage.run(store, pid, agent, PracticeLoop(),
                                  analyze_stage.prepare(store, pid, agent, PracticeLoop())))
    plan = store.current_plan(pid)
    store.approve(pid, "Tester", plan["run_id"], plan["sha256"]["plan.md"]["sha256"])
    if decisions:
        store.set_decisions(pid, [{"about": "Same rows as today?", "decision": "Yes, the same rows as today."}],
                            "Tester")
    if expected:
        store.load_demo_expected(pid)
    return store, pid


def expected_rows_for(store: ProcessStore, pid: str, change=None):
    """What the stand-in runner hands back as "the rows the model made": the expected rows, changed by a test."""
    by_model = {practice_model_name(e["stands_for"]): e for e in store.get(pid)["expected"]}

    def rows_for(model: str, attempt: int):
        columns, rows = store.expected_rows(pid, by_model[model])
        return change(model, attempt, columns, rows) if change else (columns, rows)
    return rows_for


class ScriptedRunner(PracticeRunner):
    """The stand-in runner, described as a real one, so that the order of steps 5 and 6 can be tested."""

    def describe(self) -> dict:
        return {"runner": "scripted by a test"}


def convert(store, pid, loop=None, runner_class=ScriptedRunner, **runner_args) -> tuple[dict, PracticeRunner]:
    agent, loop = load_agent("convert"), loop or PracticeLoop()
    runner = runner_class(SOURCE_TABLES, **runner_args)
    run = convert_stage.prepare(store, pid, agent, loop, runner, runner.sources())
    return asyncio.run(convert_stage.run(store, pid, agent, loop, runner, run)), runner


class Stage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store, self.pid = practice_process(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_conversion_whose_outputs_match_passes_at_the_first_attempt(self):
        run, runner = convert(self.store, self.pid, rows_for=expected_rows_for(self.store, self.pid))
        self.assertEqual((run["status"], run["reason"], len(run["attempts"])), ("passed", "", 1))
        self.assertEqual(len(run["attempts"][0]["comparisons"]), 4)
        self.assertEqual(len(runner.runs), 1)
        record = self.store.get(self.pid)
        self.assertEqual([s["status"] for s in flow.steps_for(record)], ["done"] * 6 + ["now", "waiting"])
        self.assertIn("every output matches", flow.stands_at(record))
        # Each attempt's tables carry their own prefix, so attempts never overwrite each other.
        self.assertRegex(run["attempts"][0]["prefix"], r"^p[0-9a-f]{6}_c01a1_[0-9a-f]{4}$")

    def test_a_failed_test_is_fed_back_and_the_next_attempt_can_pass(self):
        def one_short_at_first(model, attempt, columns, rows):
            return columns, (rows[:-1] if attempt == 1 and "final" in model else rows)
        run, _ = convert(self.store, self.pid, rows_for=expected_rows_for(self.store, self.pid, one_short_at_first))
        self.assertEqual((run["status"], len(run["attempts"])), ("passed", 2))
        first = run["attempts"][0]
        self.assertEqual(first["verdict"], "An output does not match the expected output.")
        self.assertIn("Expected rows that your model did not make: 1.", first["feedback_sent"])
        self.assertIn("Attempts left after this one: 1.", first["feedback_sent"])
        self.assertNotIn("feedback_sent", run["attempts"][1])

    def test_after_the_last_attempt_a_person_takes_over(self):
        def always_wrong(model, attempt, columns, rows):
            return columns, rows[:-2]
        run, runner = convert(self.store, self.pid, rows_for=expected_rows_for(self.store, self.pid, always_wrong))
        self.assertEqual((run["status"], len(run["attempts"]), len(runner.runs)), ("failed", 3, 3))
        self.assertIn("A person takes over", run["reason"])
        self.assertNotIn("feedback_sent", run["attempts"][-1])            # nothing is sent after the last attempt
        record = self.store.get(self.pid)
        self.assertEqual([s["status"] for s in flow.steps_for(record)][4:6], ["done", "failed"])
        self.assertIn("A person takes over", flow.stands_at(record))

    def test_the_agent_is_never_told_an_expected_value(self):
        """The whole message after a failed comparison, checked against every value of every expected output."""
        def wrong_everywhere(model, attempt, columns, rows):
            changed = [list(r) for r in rows[3:]]                         # rows missing ...
            changed[0][1] = "CHANGED-BY-THE-TEST"                         # ... a value that differs ...
            changed.append(["999999"] + ["extra"] * (len(columns) - 1))   # ... and a row too many
            return columns, changed
        run, _ = convert(self.store, self.pid, rows_for=expected_rows_for(self.store, self.pid, wrong_everywhere))
        self.assertEqual(run["status"], "failed")
        told = "\n".join(a.get("feedback_sent", "") for a in run["attempts"])
        self.assertIn("does NOT match", told)
        values, headers = set(), set()
        for entry in self.store.get(self.pid)["expected"]:
            columns, rows = self.store.expected_rows(self.pid, entry)
            headers.update(columns)
            values.update(v for row in rows for v in row if len(v) >= 4)
        self.assertGreater(len(values), 300)
        # A number such as a row count may by chance equal a short value; whole words and ids must not appear.
        for value in sorted(values - headers):
            found = re.search(r"(?<![A-Za-z0-9])" + re.escape(value) + r"(?![A-Za-z0-9])", told)
            self.assertIsNone(found, f"the feedback holds the expected value {value!r}")
        # The owner's part of the report does hold examples, and it is in the lab's record only.
        report = self.store.owner_reports(self.pid, run["run_id"])["attempt-1"]
        self.assertTrue(any(r["examples_missing"] for r in report.values()))

    def test_nothing_of_the_expected_outputs_is_in_any_folder_an_agent_can_reach(self):
        convert(self.store, self.pid, rows_for=expected_rows_for(self.store, self.pid))
        workspace = self.store.sandbox / "workspace"
        expected_files = list(EXPECTED.glob("*.csv"))
        self.assertEqual(len(expected_files), 4)
        marks = set()
        for path in expected_files:
            lines = path.read_text(encoding="utf-8").splitlines()
            marks.update(lines[1:4])                                       # whole data rows of every expected output
        for path in workspace.rglob("*"):
            if path.is_file():
                self.assertNotIn(path.name, [p.name for p in expected_files if p.name != "stg_candidates.csv"])
                text = path.read_text(encoding="utf-8", errors="replace")
                for mark in marks:
                    self.assertNotIn(mark, text, f"{path.name} holds a row of an expected output")
        self.assertTrue((self.store.state_dir(self.pid) / "expected").is_dir())

    def test_compile_errors_failed_models_and_failed_tests_are_fed_back(self):
        rows = expected_rows_for(self.store, self.pid)
        run, _ = convert(self.store, self.pid, rows_for=rows,
                         compile_errors={1: [{"file": "definitions/x.sqlx", "message": "Unexpected token"}]},
                         failing={2: {"practice_stg_candidates": "Unrecognized name: nope at [3:8]"}})
        self.assertEqual((run["status"], len(run["attempts"])), ("passed", 3))
        first, second, third = run["attempts"]
        self.assertEqual(first["verdict"], "Dataform could not compile the project.")
        self.assertIn("definitions/x.sqlx: Unexpected token", first["feedback_sent"])
        self.assertEqual(first["comparisons"], [])                         # nothing is compared before it compiles
        self.assertEqual(second["verdict"], "A model did not run in BigQuery.")
        self.assertIn("Unrecognized name: nope", second["feedback_sent"])
        self.assertEqual(third["verdict"], "")
        self.tearDown()
        self.setUp()
        run, _ = convert(self.store, self.pid, rows_for=expected_rows_for(self.store, self.pid),
                         failing={n: {"test_practice": "assertion returned 2 rows"} for n in (1, 2, 3)})
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["attempts"][0]["verdict"],
                         "The outputs match, but a test written by the agent did not pass.")

    def test_a_practice_conversion_never_counts_as_converted_or_tested(self):
        run, _ = convert(self.store, self.pid, runner_class=PracticeRunner,
                         rows_for=expected_rows_for(self.store, self.pid))
        self.assertEqual(run["status"], "passed")                          # the stand-in "passed" its stand-in test
        record = self.store.get(self.pid)
        self.assertEqual([s["status"] for s in flow.steps_for(record)][4:6], ["now", "waiting"])
        self.assertIn("does not count", flow.stands_at(record))

    def test_a_later_practice_conversion_does_not_hide_a_real_pass(self):
        convert(self.store, self.pid, rows_for=expected_rows_for(self.store, self.pid))
        convert(self.store, self.pid, runner_class=PracticeRunner, rows_for=expected_rows_for(self.store, self.pid))
        record = self.store.get(self.pid)
        self.assertEqual([s["status"] for s in flow.steps_for(record)][4:6], ["done", "done"])
        self.assertIn("every output matches", flow.stands_at(record))

    def test_a_fault_of_the_runner_stops_the_conversion_and_is_not_blamed_on_the_agent(self):
        class Broken(ScriptedRunner):
            def run(self, definitions, variables, prefix, accept=None):
                raise RuntimeError("HTTP 403. Permission denied on dataset")
        run, _ = convert(self.store, self.pid, runner_class=Broken)
        self.assertEqual((run["status"], len(run["attempts"])), ("failed", 1))
        self.assertIn("not of the agent's work", run["reason"])
        self.assertIn("Permission denied on dataset", run["reason"])
        self.assertNotIn("feedback_sent", run["attempts"][0])              # the agent is told nothing

        class CannotRead(ScriptedRunner):
            def read(self, table):
                raise RuntimeError("secret words of the service about row 1047")
        self.tearDown()
        self.setUp()
        run, _ = convert(self.store, self.pid, runner_class=CannotRead)
        self.assertEqual((run["status"], len(run["attempts"])), ("failed", 1))
        self.assertIn("not of the agent's work", run["reason"])
        self.assertNotIn("feedback_sent", run["attempts"][0])
        self.assertEqual(run["attempts"][0]["comparisons"][0]["error"], "The lab could not read this output.")

    def test_outputs_without_an_expected_file_are_named_as_not_compared(self):
        store, pid = practice_process(self.tmp.name + "/partial", expected=False)
        final = EXPECTED / "3 - Final Mailing List.csv"
        store.add_expected(pid, [(final.name, final.read_text(encoding="utf-8"))])
        run, _ = convert(store, pid, rows_for=expected_rows_for(store, pid))
        self.assertEqual(run["status"], "passed")
        self.assertEqual(sorted(run["outputs_not_compared"]),
                         ["2 - Candidates After Exclusions.csv", "3 - Control Group.csv", "stg_candidates"])
        words = flow.stands_at(store.get(pid))
        self.assertIn("NOT compared", words)
        self.assertIn("stg_candidates", words)
        self.assertNotIn("every output matches", words)

    def test_a_first_answer_with_gaps_goes_back_without_touching_the_cloud(self):
        run, runner = convert(self.store, self.pid, loop=PracticeLoop(leave_out_coverage=1),
                              rows_for=expected_rows_for(self.store, self.pid))
        self.assertEqual((run["status"], len(run["attempts"])), ("passed", 2))
        self.assertEqual(run["attempts"][0]["verdict"], "The shape check found gaps.")
        self.assertEqual(run["attempts"][0]["compile"], None)
        self.assertEqual(len(runner.runs), 1)                              # only the second attempt was run
        self.assertIn("`coverage` has no entry for", run["attempts"][0]["feedback_sent"])

    def test_the_agent_is_handed_the_approved_plan_and_the_decisions_and_cannot_change_the_lab_copy(self):
        folder = self.store.folder(self.pid)
        run, _ = convert(self.store, self.pid, rows_for=expected_rows_for(self.store, self.pid))
        decisions = json.loads((folder / "decisions.json").read_text(encoding="utf-8"))
        self.assertEqual(decisions["decisions"][0]["decision"], "Yes, the same rows as today.")
        sources = json.loads((folder / "sources.json").read_text(encoding="utf-8"))
        self.assertEqual([i["table"] for i in sources["todays_inputs"]],
                         ["members", "addresses", "mail_opt_outs", "do_not_contact"])
        self.assertEqual(len(sources["outputs_to_reproduce"]), 4)
        self.assertEqual(run["handed_over_files_changed"], [])
        # A plan changed in the lab's record after approval stops the next conversion.
        plan_copy = self.store.state_dir(self.pid) / "runs" / "run-01" / "plan.json"
        plan_copy.write_text(plan_copy.read_text(encoding="utf-8") + " ", encoding="utf-8")
        with self.assertRaisesRegex(Refused, "not as it was approved"):
            convert(self.store, self.pid)

    def test_what_stops_a_conversion_before_it_starts(self):
        agent, loop = load_agent("convert"), PracticeLoop()
        cases = {
            "no decisions": (practice_process(self.tmp.name + "/a", decisions=False), SOURCE_TABLES, "decisions"),
            "no expected outputs": (practice_process(self.tmp.name + "/b", expected=False), SOURCE_TABLES,
                                    "expected outputs"),
            "an input of today that is not loaded as a table": (
                practice_process(self.tmp.name + "/c"), SOURCE_TABLES[:3], "Load it as a table first"),
        }
        for why, ((store, pid), tables, words) in cases.items():
            with self.subTest(why):
                runner = PracticeRunner(tables)
                with self.assertRaisesRegex(Refused, words):
                    convert_stage.prepare(store, pid, agent, loop, runner, runner.sources())
                self.assertEqual(store.get(pid)["conversions"], [])

    def test_decisions_and_expected_outputs_are_locked_while_the_agent_works(self):
        self.store.start_conversion(self.pid, {})
        for action in (lambda: self.store.set_decisions(self.pid, [{"about": "a", "decision": "b"}], "T"),
                       lambda: self.store.load_demo_expected(self.pid),
                       lambda: self.store.start_conversion(self.pid, {})):
            with self.assertRaises(Refused):
                action()
        self.assertEqual(self.store.close_stale_runs(), 1)                 # a cut-off conversion is closed at start-up
        self.assertEqual(self.store.get(self.pid)["conversions"][0]["status"], "failed")


def good_conversion() -> tuple[dict[str, bytes], dict, list[str], dict]:
    plan = {"rules": [{"id": "R1"}, {"id": "R2"}], "traps": [{"id": "T1"}]}
    sources = {"source_dataset": "src", "tables": [{"name": "people"}]}
    files = {
        "definitions/sources/people.sqlx": 'config {\n  type: "declaration",\n  schema: "src",\n  name: "people"\n}\n',
        "definitions/picked.sqlx": '-- R1, R2\nconfig { type: "table" }\nSELECT * FROM ${ref("people")}\n'
                                   "WHERE joined <= DATE '${dataform.projectConfig.vars.run_date}'\n",
        "definitions/tests/test_picked.sqlx": 'config { type: "assertion" }\nSELECT 1 FROM ${ref("picked")} WHERE FALSE\n',
    }
    conversion = {
        "process": "x", "summary": "Built two rules. One trap left out.",
        "run_parameters": [{"name": "run_date", "value": "2020-01-31", "meaning": "the run date", "replaces": "typed"}],
        "models": [{"name": "picked", "file": "definitions/picked.sqlx", "does": "picks", "rules": ["R1", "R2"],
                    "traps": []}],
        "outputs": [{"today": "out.csv", "model": "picked", "key": ["id"]}],
        "tests": [{"id": "A1", "file": "definitions/tests/test_picked.sqlx", "checks": "x", "covers": ["R1", "R2"]}],
        "coverage": [{"id": "R1", "status": "built", "where": ["picked"], "why": ""},
                     {"id": "R2", "status": "built", "where": ["picked"], "why": ""},
                     {"id": "T1", "status": "left_out", "where": [], "why": "switched off today"}],
    }
    return ({**{k: v.encode() for k, v in files.items()}, "conversion.json": json.dumps(conversion).encode()},
            plan, ["out.csv"], sources)


class ShapeCheck(unittest.TestCase):
    def problems(self, change_files=None, change_data=None) -> list[str]:
        files, plan, outputs, sources = good_conversion()
        if change_data:
            data = json.loads(files["conversion.json"])
            change_data(data)
            files["conversion.json"] = json.dumps(data).encode()
        if change_files:
            change_files(files)
        return check_conversion(files, plan, outputs, sources)["problems"]

    def test_a_good_conversion_has_no_problems(self):
        files, plan, outputs, sources = good_conversion()
        result = check_conversion(files, plan, outputs, sources)
        self.assertEqual((result["ok"], result["problems"]), (True, []))
        self.assertEqual(result["counts"], {"files": 3, "models": 1, "tests": 1, "declarations": 1, "outputs": 1,
                                            "run_parameters": 1, "built": 2, "left_out": 1})

    def test_what_the_check_catches_in_the_files(self):
        model = "definitions/picked.sqlx"
        cases = {
            "a settings file": lambda f: f.update({"workflow_settings.yaml": b"defaultProject: other\n"}),
            "a javascript file": lambda f: f.update({"includes/helpers.js": b"module.exports = {}"}),
            "a file outside definitions": lambda f: f.update({"../escape.sqlx": b'config { type: "table" }\nSELECT 1'}),
            "capital letters in a name": lambda f: f.update({"definitions/Other.sqlx": b'config { type: "view" }\nSELECT 1'}),
            "a file not listed in conversion.json": lambda f: f.update({"definitions/other.sqlx": b'config { type: "view" }\nSELECT 1'}),
            "no config block": lambda f: f.update({model: b"SELECT 1\n"}),
            "an operations file": lambda f: f.update({model: b'config { type: "operations" }\nDROP TABLE x\n'}),
            "a js block": lambda f: f.update({model: f[model] + b"\njs { const x = 1; }\n"}),
            "a pre_operations block": lambda f: f.update({model: f[model] + b"\npre_operations { DELETE FROM x WHERE TRUE }\n"}),
            "a declared table that is not a source": lambda f: f.update(
                {"definitions/sources/people.sqlx": b'config { type: "declaration", schema: "src", name: "secrets" }\n'}),
            "a declaration in another dataset": lambda f: f.update(
                {"definitions/sources/people.sqlx": b'config { type: "declaration", schema: "other", name: "people" }\n'}),
            "an undeclared run parameter": lambda f: f.update(
                {model: f[model] + b"\n-- ${dataform.projectConfig.vars.other_date}\n"}),
            "an empty file": lambda f: f.update({model: b"  \n"}),
            "not text": lambda f: f.update({model: b"\xff\xfe\x00"}),
            "no conversion.json": lambda f: f.pop("conversion.json"),
            "conversion.json is not json": lambda f: f.update({"conversion.json": b"{nope"}),
            "conversion.json is a list": lambda f: f.update({"conversion.json": b"[]"}),
            "no definition files at all": lambda f: [f.pop(k) for k in list(f) if k != "conversion.json"],
        }
        for why, change in cases.items():
            with self.subTest(why):
                self.assertTrue(self.problems(change_files=change))

    def test_what_the_check_catches_in_the_data(self):
        cases = {
            "a rule of the plan not accounted for": lambda d: d["coverage"].pop(0),
            "a trap of the plan not accounted for": lambda d: d["coverage"].pop(),
            "an id that is not in the plan": lambda d: d["coverage"].append({"id": "R9", "status": "built", "where": ["picked"]}),
            "built, but in no model": lambda d: d["coverage"][0].update(where=[]),
            "built in a model that does not exist": lambda d: d["coverage"][0].update(where=["ghost"]),
            "left out without a reason": lambda d: d["coverage"][2].update(why=""),
            "a status that is not allowed": lambda d: d["coverage"][0].update(status="done"),
            "a built rule no test covers": lambda d: d["tests"][0].update(covers=["R1"]),
            "a test that covers nothing real": lambda d: d["tests"][0].update(covers=["R7"]),
            "a test that is a model file": lambda d: d["tests"][0].update(file="definitions/picked.sqlx"),
            "a model that is a test file": lambda d: d["models"][0].update(file="definitions/tests/test_picked.sqlx"),
            "a model whose file does not exist": lambda d: d["models"][0].update(file="definitions/ghost.sqlx"),
            "a model named unlike its file": lambda d: d["models"][0].update(name="chosen"),
            "an output nobody stands for": lambda d: d["outputs"].pop(),
            "an output that is not asked for": lambda d: d["outputs"][0].update(today="other.csv"),
            "an output whose model does not exist": lambda d: d["outputs"][0].update(model="ghost"),
            "a key that is not a list": lambda d: d["outputs"][0].update(key="id"),
            "a run parameter declared twice": lambda d: d["run_parameters"].append(dict(d["run_parameters"][0])),
            "a run parameter that is not declared": lambda d: d.update(run_parameters=[]),
            "a run parameter without a value": lambda d: d["run_parameters"][0].pop("value"),
            "no summary": lambda d: d.update(summary=" "),
            "a section of the wrong type": lambda d: d.update(models="picked"),
            "not a number": lambda d: d.update(extra=float("nan")),
        }
        for why, change in cases.items():
            with self.subTest(why):
                self.assertTrue(self.problems(change_data=change))

    def test_a_model_that_stands_for_an_output_must_be_a_table(self):
        problems = self.problems(change_files=lambda f: f.update(
            {"definitions/picked.sqlx": b'config { type: "view" }\nSELECT * FROM ${ref("people")}\n'
                                        b"WHERE joined <= DATE '${dataform.projectConfig.vars.run_date}'\n"}))
        self.assertTrue(any("must be of type table, not view" in p for p in problems), problems)

    def test_words_in_comments_and_column_descriptions_are_not_mistaken_for_settings(self):
        text = (b'-- no js { block } here, and no pre_operations { either\n'
                b'config {\n  type: "table",\n  columns: { name: "the name", database: "where it came from" }\n}\n'
                b'SELECT * FROM ${ref("people")} WHERE joined <= DATE \'${dataform.projectConfig.vars.run_date}\'\n')
        self.assertEqual(self.problems(change_files=lambda f: f.update({"definitions/picked.sqlx": text})), [])

    def test_the_check_never_raises_on_odd_input(self):
        for odd in ({"conversion.json": b'{"models": [[[[[[[[[[[[[[[[[[[[[[[[[[[[[[]]]]]]]]]]]]]]]]]]]]]]]]]]]]]]}'},
                    {"conversion.json": ("[" * 50_000).encode()}, {"conversion.json": b"\xff"},
                    {"conversion.json": b'{"coverage": [{"id": ["x"], "status": {}}], "tests": [{"id": 5}]}'}):
            with self.subTest(str(odd)[:40]):
                self.assertFalse(check_conversion(odd, {"rules": [], "traps": []}, [], {})["ok"])

    def test_reading_a_config_block(self):
        text = '-- a comment\n/* another */\nconfig {\n  type: "view",\n  columns: { a: "b" }\n}\nSELECT 1'
        self.assertEqual(kind_of(text), "view")
        self.assertIn("columns", config_block(text))
        self.assertIsNone(config_block("SELECT 1 -- config { type: \"table\" }"))


class CompiledCheck(unittest.TestCase):
    """The second check: on what the compiler made of the files, whatever tricks the files' text played."""
    FACTS = {"project": "proj", "source_dataset": "src", "target_dataset": "out", "tables": [{"name": "people"}]}
    CONVERSION = {"models": [{"name": "picked"}], "outputs": [{"today": "out.csv", "model": "picked"}],
                  "tests": [{"id": "A1", "file": "definitions/tests/test_picked.sqlx"}]}

    def compiled(self) -> list[dict]:
        base = {"database": "proj", "relation_type": "", "query": "", "pre": 0, "post": 0, "disabled": False}
        return [
            {**base, "canonical": "people", "name": "people", "schema": "src", "kind": "declaration"},
            {**base, "canonical": "picked", "name": "px_picked", "schema": "out", "kind": "table",
             "relation_type": "TABLE", "query": "SELECT * FROM `proj.src.people` -- from src. people; really\nWHERE x = 1"},
            {**base, "canonical": "test_picked", "name": "px_test_picked", "schema": "out", "kind": "assertion",
             "query": "SELECT 1 FROM `proj.out.px_picked` WHERE FALSE"},
        ]

    def problems(self, change) -> list[str]:
        compiled = self.compiled()
        change(compiled)
        return check_compiled(compiled, self.CONVERSION, self.FACTS)

    def test_a_good_project_is_accepted(self):
        self.assertEqual(self.problems(lambda c: None), [])

    def test_what_is_refused_before_anything_runs(self):
        model, test = 1, 2
        cases = {
            "a model in another dataset": (lambda c: c[model].update(schema="elsewhere"), "another dataset"),
            "a model in another project": (lambda c: c[model].update(database="other"), "another project"),
            "a model under a name of its own": (lambda c: c[model].update(canonical="sneaky"), "does not list"),
            "a statement before a model": (lambda c: c[model].update(pre=1), "before or after"),
            "a statement after a model": (lambda c: c[model].update(post=2), "before or after"),
            "an operations action": (lambda c: c.append({**c[model], "canonical": "x", "kind": "other"}), "does not run"),
            "a disabled test": (lambda c: c[test].update(disabled=True), "disabled"),
            "two statements": (lambda c: c[model].update(query="SELECT 1; DROP TABLE `proj.out.px_picked`"), "semicolon"),
            "a table of an earlier attempt, by its full name": (
                lambda c: c[model].update(query="SELECT * FROM `proj.out.p123_c01a1_final`"), "names a table"),
            "the same without quotes": (lambda c: c[model].update(query="SELECT * FROM out.p123_c01a1_final"), "names a table"),
            "a wildcard over the dataset": (lambda c: c[model].update(query="SELECT * FROM `proj.out.*`"), "names a table"),
            "the list of tables": (lambda c: c[model].update(query="SELECT * FROM out.INFORMATION_SCHEMA.TABLES"), "names a table"),
            "a source table that was not declared": (
                lambda c: c[model].update(query="SELECT * FROM `proj.src.hidden`"), "names a table"),
            "the same without quotes, in the source dataset": (
                lambda c: c[model].update(query="SELECT * FROM src.hidden"), "names a table"),
            "a declared table that is not a source": (lambda c: c[0].update(name="hidden"), "not one of the source tables"),
            "a declaration in another dataset": (lambda c: c[0].update(schema="out"), "not one of the source tables"),
            "an output model that is a view": (lambda c: c[model].update(kind="view", relation_type="VIEW"), "plain table"),
            "a listed model that is not compiled": (lambda c: c.pop(model), "is not in the compiled project"),
            "a listed test that is not compiled as a test": (lambda c: c.pop(test), "as a test"),
            "two actions with one name": (lambda c: c.append(dict(c[test])), "both called"),
        }
        for why, (change, words) in cases.items():
            with self.subTest(why):
                problems = self.problems(change)
                self.assertTrue(any(words in p for p in problems), problems)


class ReviewFindings(unittest.TestCase):
    """One test for each thing an independent reviewer broke on 2026-12-18."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store, self.pid = practice_process(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def loop_that_also_writes(self, extra: dict[str, bytes]):
        """A stand-in loop whose agent writes more files than it should, under the names given."""
        folder = self.store.folder(self.pid)

        class Session:
            def __init__(self, inner):
                self.inner = inner

            async def send(self, message):
                turn = await self.inner.send(message)
                for rel, data in extra.items():
                    path = folder / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
                return turn

        class Loop(PracticeLoop):
            from contextlib import asynccontextmanager

            @asynccontextmanager
            async def session(self, agent, folder, conversation_id, on_event=None):
                async with PracticeLoop.session(self, agent, folder, conversation_id, on_event) as inner:
                    yield Session(inner)
        return Loop()

    def test_a_file_name_the_disk_will_not_take_does_not_leave_the_conversion_open(self):
        loop = self.loop_that_also_writes({"dataform/definitions/" + "a" * 250 + ".sqlx": b'config { type: "view" }\nSELECT 1'})
        run, _ = convert(self.store, self.pid, loop=loop, rows_for=expected_rows_for(self.store, self.pid))
        record = self.store.get(self.pid)
        self.assertEqual(record["conversions"][-1]["status"], "failed")       # ended, and refused by the shape check
        self.assertFalse(any(c["status"] == "running" for c in record["conversions"]))
        self.assertNotIn("a" * 250 + ".sqlx", " ".join(run["files"]))
        self.store.set_decisions(self.pid, [{"about": "a", "decision": "b"}], "T")   # nothing stays locked

    def test_a_conversion_json_inside_dataform_does_not_stand_in_for_the_real_one(self):
        loop = self.loop_that_also_writes({"dataform/conversion.json": b"{}"})
        run, _ = convert(self.store, self.pid, loop=loop, rows_for=expected_rows_for(self.store, self.pid))
        self.assertIn("dataform/conversion.json", run["attempts"][0]["unusable"])
        self.assertEqual(run["status"], "failed")

    def test_an_expected_file_without_a_header_line_is_refused(self):
        """Column names are told to the agent, so a first line of values must never be taken for a header."""
        for text, words in (("10472,Ada Lovelace,Northby\n10473,Bo,Southby\n", "column names"),
                            ("id,the answer is 42 rows of Northby\n1,2\n", "column names"),
                            ("id,2026-12-01\n1,2\n", "column names")):
            with self.subTest(text[:20]), self.assertRaisesRegex(Refused, words):
                self.store.add_expected(self.pid, [("stg_candidates.csv", text)])
        record = self.store.add_expected(self.pid, [("stg_candidates.csv", "\ufeffmember_id,name\n1,x\n")])
        entry = next(e for e in record["expected"] if e["stands_for"] == "stg_candidates")
        self.assertEqual(entry["column_names"], ["member_id", "name"])          # a byte-order mark is not part of a name

    def test_a_field_too_long_for_the_reader_is_a_plain_refusal(self):
        with self.assertRaises(Refused):
            self.store.add_expected(self.pid, [("stg_candidates.csv", "a,b\n" + "x" * 200_000 + ",1\n")])

    def test_only_todays_inputs_are_offered_as_source_tables_and_no_project_or_output_dataset(self):
        tables = SOURCE_TABLES + [{"name": "stg_candidates", "rows": 189, "columns": []},
                                  {"name": "something_else", "rows": 1, "columns": []}]
        runner = ScriptedRunner(tables, rows_for=expected_rows_for(self.store, self.pid))
        found = {**runner.sources(), "project": "the-project", "target_dataset": "the_output_dataset"}
        agent, loop = load_agent("convert"), PracticeLoop()
        run = convert_stage.prepare(self.store, self.pid, agent, loop, runner, found)
        asyncio.run(convert_stage.run(self.store, self.pid, agent, loop, runner, run))
        handed = (self.store.folder(self.pid) / "sources.json").read_text(encoding="utf-8")
        sources = json.loads(handed)
        self.assertEqual(sorted(t["name"] for t in sources["tables"]),
                         ["addresses", "do_not_contact", "mail_opt_outs", "members"])
        for word in ("the-project", "the_output_dataset", "something_else"):
            self.assertNotIn(word, handed)

    def test_a_pass_stops_counting_when_the_expected_outputs_or_decisions_change_afterwards(self):
        convert(self.store, self.pid, rows_for=expected_rows_for(self.store, self.pid))
        self.assertIn("every output matches", flow.stands_at(self.store.get(self.pid)))
        self.store.set_decisions(self.pid, [{"about": "a", "decision": "something else now"}], "T")
        record = self.store.get(self.pid)
        self.assertIn("no longer counts", flow.stands_at(record))
        self.assertEqual([s["status"] for s in flow.steps_for(record)][4:6], ["now", "waiting"])

    def test_two_outputs_of_one_name_cannot_be_told_apart_and_are_refused(self):
        self.store.todays_outputs = lambda pid: [
            {"name": "results", "kind": "table", "workflow": "w", "full_name": "results"},
            {"name": "results.yxdb", "kind": "file", "workflow": "w", "full_name": "x/results.yxdb"}]
        with self.assertRaisesRegex(Refused, "more than one"):
            self.store.add_expected(self.pid, [("results.csv", "a\n1\n")])

    def test_what_an_earlier_conversion_left_in_the_agents_folder_is_cleared(self):
        folder = self.store.folder(self.pid)
        (folder / "notes_to_self.txt").write_text("left by an earlier agent", encoding="utf-8")
        (folder / "old").mkdir()
        convert(self.store, self.pid, rows_for=expected_rows_for(self.store, self.pid))
        self.assertFalse((folder / "notes_to_self.txt").exists())
        self.assertFalse((folder / "old").exists())
        self.assertTrue((folder / "input" / "workflows").is_dir())

    def test_a_runner_that_ran_nothing_is_not_a_pass(self):
        class RanNothing(ScriptedRunner):
            def run(self, definitions, variables, prefix, accept=None):
                return {"compiled": True, "compile_errors": [], "actions": [], "refs": {}}
        run, _ = convert(self.store, self.pid, runner_class=RanNothing)
        self.assertEqual(run["status"], "failed")

        class RanOnlySomethingElse(ScriptedRunner):
            def run(self, definitions, variables, prefix, accept=None):
                result = super().run(definitions, variables, prefix, accept)
                result["actions"] = [a for a in result["actions"] if a["kind"] != "assertion"]
                return result
        self.tearDown()
        self.setUp()
        run, _ = convert(self.store, self.pid, runner_class=RanOnlySomethingElse,
                         rows_for=expected_rows_for(self.store, self.pid))
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["attempts"][0]["verdict"],
                         "Not everything that conversion.json lists was run as a model or as a test.")

    def test_a_cloud_set_up_fault_shown_as_a_failed_model_is_not_blamed_on_the_agent(self):
        words = "service-1@gcp-sa-dataform does not have permission to generate tokens for the account"
        run, _ = convert(self.store, self.pid, failing={1: {"practice_stg_candidates": words}})
        self.assertEqual((run["status"], len(run["attempts"])), ("failed", 1))
        self.assertIn("not of the agent's work", run["reason"])
        self.assertNotIn("feedback_sent", run["attempts"][0])

    def test_what_the_compiler_made_is_checked_before_anything_runs(self):
        runner = ScriptedRunner(SOURCE_TABLES, rows_for=expected_rows_for(self.store, self.pid))
        agent, loop = load_agent("convert"), PracticeLoop()
        run = convert_stage.prepare(self.store, self.pid, agent, loop, runner, runner.sources())
        real = runner._compiled

        def elsewhere(definitions, prefix):                  # the files look fine; the compiled project does not
            compiled = real(definitions, prefix)
            next(c for c in compiled if c["kind"] == "table").update(schema="another_dataset")
            return compiled
        runner._compiled = elsewhere
        run = asyncio.run(convert_stage.run(self.store, self.pid, agent, loop, runner, run))
        self.assertEqual(run["status"], "failed")
        first = run["attempts"][0]
        self.assertTrue(first["compile"]["not_accepted_by_plain_code"])
        self.assertEqual(first["actions"], [])                                  # nothing was run
        self.assertIn("another dataset", first["feedback_sent"])


class ConvertAgentFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agent = load_agent("convert")

    def test_the_agent_is_instructions_skills_tools_and_a_budget(self):
        self.assertEqual([s.name for s in self.agent.skills],
                         ["alteryx-to-bigquery-sql", "build-from-the-plan", "dataform-definitions",
                          "fix-from-feedback", "same-result-as-today", "write-conversion-json", "write-the-tests"])
        for skill in self.agent.skills:
            self.assertTrue(skill.description and skill.content.strip(), skill.name)
            self.assertIn(f"`{skill.name}`", self.agent.instructions)
        self.assertEqual(set(self.agent.tools), set(KNOWN_TOOLS))          # read, write, edit: no shell, no query tool
        self.assertGreater(self.agent.max_model_calls, 0)
        self.assertLessEqual(self.agent.max_total_tokens, 1_200_000)       # the cap the owner was told
        self.assertEqual(1 + self.agent.repair_turns, 3)                   # at most three attempts, then a person
        for placeholder in ("{process_name}", "{folder}", "{file_list}", "{max_attempts}"):
            self.assertIn(placeholder, self.agent.task_template)

    def test_the_agents_files_know_nothing_about_any_loop(self):
        text = " ".join(p.read_text(encoding="utf-8") for p in (AGENTS / "convert").rglob("*") if p.is_file() and not p.name.startswith(".")).lower()
        for word in ("antigravity", "gemini", "view_file", "create_file", "localharness"):
            self.assertNotIn(word, text)

    def test_the_agents_files_hold_nothing_taken_from_the_demo_or_its_answer_key(self):
        """General method only: no table, file, workflow name, column or typed-in value of the demo, and no
        value from the expected outputs."""
        inv = inventory(LAB / "demo" / "workflows")
        words = set()
        for w in inv["workflows"]:
            words.add(w["name"].lower())
            for key in ("tables_read", "tables_written", "files_read", "files_written"):
                for thing in w[key]:
                    words.add(thing.lower())
                    words.add(Path(thing.replace("\\", "/")).name.lower())
            for t in w["tools"]:
                if t["settings"].get("connection"):
                    words.add(t["settings"]["connection"].lower())
        for v in inv["typed_values"]:
            words.update(str(x).lower() for x in v["values"])
        words.update(p.name.lower() for p in (LAB / "demo" / "data").iterdir())
        for path in list((LAB / "demo" / "data").glob("*.csv")) + list(EXPECTED.glob("*.csv")):
            columns, rows = parse_csv(path.read_text(encoding="utf-8"))
            words.update(c.lower() for c in columns)
            words.update(v.lower() for row in rows for v in row)
        words.update(("book club", "bookclub", "catalogue", "do-not-contact", "do_not_contact", "opt-out", "opt_out",
                      "member", "members", "control group", "mailing", "staff", "household"))
        # Everyday words that are also values or column names of the demo and that the how-to files cannot do
        # without. None of them says anything about the demo.
        everyday = {"work", "home", "mail", "active", "standard", "status", "city", "state", "control"}
        words = {w for w in words if len(w) >= 4} - everyday
        self.assertGreater(len(words), 300)
        for path in (AGENTS / "convert").rglob("*"):
            if path.is_file() and not path.name.startswith("."):
                text = path.read_text(encoding="utf-8").lower()
                for word in sorted(words):
                    found = re.search(r"(?<![a-z0-9_])" + re.escape(word) + r"(?![a-z0-9_])", text)
                    self.assertIsNone(found, f"{path.name} holds the demo's own word {word!r}")


class FakeCloud(DataformRunner):
    """The real runner with the network taken out: every call is recorded and answered from a script."""

    def __init__(self, answers):
        super().__init__("proj", "repo-one", "us-central1", "US", "src", "out", "3.2.1")
        self.calls, self.answers = [], answers

    def _call(self, method, url, body=None, params=None):
        self.calls.append((method, url.split("googleapis.com")[-1], body, params))
        for needle, answer in self.answers:
            if needle in url and (answer.get("_method", method) == method):
                return {k: v for k, v in answer.items() if k != "_method"}
        return {}


class Runner(unittest.TestCase):
    REPO = "projects/proj/locations/us-central1/repositories/repo-one"

    def test_the_settings_file_is_made_by_plain_code(self):
        text = settings_yaml("proj", "US", "out", "3.2.1", {"run_date": "2020-01-31", "odd": 'a "quoted": value'})
        self.assertIn('defaultDataset: "out"', text)
        self.assertIn('defaultAssertionDataset: "out"', text)
        self.assertIn('  run_date: "2020-01-31"', text)
        self.assertIn('  odd: "a \\"quoted\\": value"', text)
        with self.assertRaises(ValueError):
            settings_yaml("proj", "US", "out", "3.2.1", {"bad name: x\nhack": "1"})

    def test_one_attempt_is_a_workspace_the_files_a_compilation_a_run_and_nothing_deleted(self):
        cloud = FakeCloud([
            ("compilationResults", {"_method": "POST", "name": self.REPO + "/compilationResults/c1"}),
            ("compilationResults/c1:query", {"compilationResultActions": [
                {"canonicalTarget": {"name": "picked"}, "relation": {}},
                {"canonicalTarget": {"name": "test_picked"}, "assertion": {}},
                {"canonicalTarget": {"name": "people"}, "declaration": {}}]}),
            ("workflowInvocations/w1:query", {"workflowInvocationActions": [
                {"canonicalTarget": {"name": "picked"}, "target": {"name": "px_picked"}, "state": "SUCCEEDED"},
                {"canonicalTarget": {"name": "test_picked"}, "target": {"name": "px_test_picked"}, "state": "FAILED",
                 "failureReason": "Assertion failed: query returned 1 row(s)."}]}),
            ("workflowInvocations/w1", {"_method": "GET", "state": "SUCCEEDED"}),
            ("workflowInvocations", {"_method": "POST", "name": self.REPO + "/workflowInvocations/w1",
                                     "state": "SUCCEEDED"}),
        ])
        result = cloud.run({"definitions/picked.sqlx": "x", "definitions/tests/test_picked.sqlx": "y"},
                           {"run_date": "2020-01-31"}, "px")
        self.assertTrue(result["compiled"])
        self.assertEqual([(a["canonical"], a["name"], a["kind"], a["state"]) for a in result["actions"]],
                         [("picked", "px_picked", "table", "SUCCEEDED"),
                          ("test_picked", "px_test_picked", "assertion", "FAILED")])
        methods = {m for m, *_ in cloud.calls}
        self.assertEqual(methods, {"POST", "GET"})                          # nothing is deleted, nothing patched
        written = [body["path"] for m, url, body, _ in cloud.calls if url.endswith(":writeFile")]
        self.assertEqual(written, ["definitions/picked.sqlx", "definitions/tests/test_picked.sqlx",
                                   "workflow_settings.yaml"])
        compile_call = next(c for c in cloud.calls if c[1].endswith("/compilationResults") and c[0] == "POST")
        self.assertEqual(compile_call[2]["codeCompilationConfig"], {"tablePrefix": "px"})
        self.assertTrue(all("/projects/proj/" in url for _, url, _, _ in cloud.calls))

    def test_compile_errors_stop_before_anything_runs(self):
        cloud = FakeCloud([("compilationResults", {"name": self.REPO + "/compilationResults/c1", "compilationErrors": [
            {"path": "definitions/picked.sqlx", "message": "Unexpected identifier"}]})])
        result = cloud.run({"definitions/picked.sqlx": "x"}, {}, "px")
        self.assertEqual((result["compiled"], result["compile_errors"][0]["file"]), (False, "definitions/picked.sqlx"))
        self.assertFalse(any("workflowInvocations" in url for _, url, _, _ in cloud.calls))

    def test_reading_a_table_and_the_source_columns(self):
        cloud = FakeCloud([
            ("/queries", {"jobComplete": True, "jobReference": {"jobId": "j1"},
                          "schema": {"fields": [{"name": "id"}, {"name": "born"}]},
                          "rows": [{"f": [{"v": "1"}, {"v": "2001-02-03"}]}, {"f": [{"v": "2"}, {"v": None}]}]}),
            ("/tables/people", {"numRows": "2", "schema": {"fields": [
                {"name": "id", "type": "INTEGER", "mode": "REQUIRED"}, {"name": "born", "type": "DATE"}]}}),
            ("/tables", {"tables": [{"tableReference": {"tableId": "people"}}]}),
        ])
        self.assertEqual(cloud.read("px_picked"), (["id", "born"], [["1", "2001-02-03"], ["2", None]]))
        query = next(body["query"] for m, url, body, _ in cloud.calls if url.endswith("/queries"))
        self.assertEqual(query, "SELECT * FROM `proj.out.px_picked`")
        for bad in ("x; DROP TABLE y", "a.b", "`x`", ""):
            with self.subTest(bad), self.assertRaises(ValueError):
                cloud.read(bad)
        sources = cloud.sources()
        self.assertEqual(sources["tables"], [{"name": "people", "rows": 2, "columns": [
            {"name": "id", "type": "INT64", "mode": "REQUIRED"}, {"name": "born", "type": "DATE", "mode": "NULLABLE"}]}])


if __name__ == "__main__":
    unittest.main()
