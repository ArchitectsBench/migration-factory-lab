"""Checks of the page's server in practice mode (no AI), with its record kept in a temporary folder.

Run from the lab folder:  uv run python -m unittest discover -s checks -v
"""
import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ["LAB_BACKEND"] = "practice"

from starlette.testclient import TestClient      # noqa: E402

import app.server as lab                         # noqa: E402
from factory.processes import ProcessStore       # noqa: E402

LAB = Path(__file__).resolve().parent.parent
JSON = {"content-type": "application/json"}


class Page(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.real_store = lab.STORE
        lab.STORE = ProcessStore(Path(self.tmp.name) / "sandbox", LAB / "demo", LAB / "answer_key" / "expected")
        self.client = TestClient(lab.app, base_url="http://127.0.0.1:8850")
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        lab.STORE = self.real_store
        self.tmp.cleanup()

    def post(self, path, body=None, **headers):
        return self.client.post(path, json=body or {}, headers=headers)

    def wait_for_run(self, pid):
        for _ in range(100):
            process = self.client.get(f"/api/processes/{pid}").json()
            if process["runs"] and process["runs"][-1]["status"] != "running":
                return process
            time.sleep(0.05)
        self.fail("the run did not end")

    def test_pages_load(self):
        for path, words in (("/", "Migration factory lab"), ("/chat", "stage 1 chat")):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200)
            self.assertIn(words, r.text)

    def test_the_whole_of_slice_2a_in_practice_mode(self):
        pid = self.post("/api/processes", {"name": "Catalogue mailing"}).json()["id"]
        self.assertEqual([p["id"] for p in self.client.get("/api/processes").json()["processes"]], [pid])
        process = self.post(f"/api/processes/{pid}/demo").json()
        self.assertEqual(len(process["files"]), 4)
        self.assertEqual([w["tool_count"] for w in process["inventory"]["workflows"]], [6, 19, 9])
        self.assertNotIn("tools", process["inventory"]["workflows"][0])
        self.assertEqual([s["status"] for s in process["steps"]][:4], ["done", "done", "now", "waiting"])
        self.assertEqual(self.post(f"/api/processes/{pid}/analyze").status_code, 200)
        process = self.wait_for_run(pid)
        self.assertEqual(process["runs"][-1]["status"], "passed")
        self.assertIn("PRACTICE MODE", process["plan"]["document"])
        self.assertEqual(len(process["plan"]["data"]["tool_coverage"]), 34)
        sha = process["plan"]["sha256"]["plan.md"]["sha256"]
        r = self.post(f"/api/processes/{pid}/approve", {"name": "", "run_id": "run-01", "plan_md_sha256": sha})
        self.assertEqual(r.status_code, 400)
        process = self.post(f"/api/processes/{pid}/approve",
                            {"name": "Test Person", "run_id": "run-01", "plan_md_sha256": sha}).json()
        self.assertEqual(process["approval"]["approved_by"], "Test Person")
        self.assertEqual([s["status"] for s in process["steps"]],
                         ["done"] * 4 + ["now", "waiting", "waiting", "waiting"])
        self.assertEqual(self.post(f"/api/processes/{pid}/analyze").status_code, 400)

    def approved_process(self) -> str:
        pid = self.post("/api/processes", {"name": "Catalogue mailing"}).json()["id"]
        self.post(f"/api/processes/{pid}/demo")
        self.post(f"/api/processes/{pid}/analyze")
        process = self.wait_for_run(pid)
        self.post(f"/api/processes/{pid}/approve", {"name": "Test Person", "run_id": "run-01",
                                                    "plan_md_sha256": process["plan"]["sha256"]["plan.md"]["sha256"]})
        return pid

    def wait_for_conversion(self, pid):
        for _ in range(200):
            process = self.client.get(f"/api/processes/{pid}").json()
            if process["conversions"] and process["conversions"][-1]["status"] != "running":
                return process
            time.sleep(0.05)
        self.fail("the conversion did not end")

    def test_the_whole_of_slice_2b_in_practice_mode(self):
        pid = self.approved_process()
        # Nothing starts before the owner's decisions and the expected outputs are there.
        r = self.post(f"/api/processes/{pid}/convert")
        self.assertEqual(r.status_code, 400)
        self.assertIn("decisions", r.json()["error"])
        r = self.post(f"/api/processes/{pid}/decisions", {"entries": [{"about": "x", "decision": "y"}], "name": ""})
        self.assertEqual(r.status_code, 400)
        process = self.post(f"/api/processes/{pid}/decisions",
                            {"entries": [{"about": "Same rows?", "decision": "Same rows as today."}],
                             "name": "Test Person"}).json()
        self.assertEqual(process["decisions"]["recorded_by"], "Test Person")
        r = self.post(f"/api/processes/{pid}/convert")
        self.assertIn("expected outputs", r.json()["error"])
        process = self.post(f"/api/processes/{pid}/expected-demo").json()
        self.assertEqual(sorted(e["stands_for"] for e in process["expected"]),
                         ["2 - Candidates After Exclusions.csv", "3 - Control Group.csv",
                          "3 - Final Mailing List.csv", "stg_candidates"])
        self.assertEqual(len(process["todays_outputs"]), 4)
        self.assertIn("Ready for step 5", process["stands_at"])
        self.assertEqual(self.post(f"/api/processes/{pid}/convert").status_code, 200)
        process = self.wait_for_conversion(pid)
        conversion = process["conversions"][-1]
        # The practice stand-ins: the first attempt is one row short, the second matches. No code was tested.
        self.assertEqual((conversion["status"], len(conversion["attempts"])), ("passed", 2))
        first, second = conversion["attempts"]
        self.assertEqual(first["verdict"], "An output does not match the expected output.")
        self.assertIn("counts and column names only", first["feedback_sent"])
        self.assertEqual(second["verdict"], "")
        self.assertTrue(all(c["result"]["ok"] for c in second["comparisons"]))
        self.assertIn("examples_missing", first["owner_report"]["stg_candidates"])
        self.assertIn("practice", conversion["runner"]["runner"])
        # A practice conversion tested no code, so it never counts for steps 5 and 6.
        self.assertEqual([s["status"] for s in process["steps"]],
                         ["done"] * 4 + ["now", "waiting", "waiting", "waiting"])
        self.assertIn("does not count", process["stands_at"])
        self.assertNotIn("ran in BigQuery and", process["stands_at"])
        files = self.client.get(f"/api/processes/{pid}/conversions/convert-01/files").json()["files"]
        self.assertIn("conversion.json", files)
        self.assertIn("PRACTICE MODE", files["conversion.json"])
        self.assertEqual(self.client.get(f"/api/processes/{pid}/conversions/nope/files").status_code, 400)
        # Step 7: nothing is checked in without a repository set up, and never a practice conversion.
        r = self.post(f"/api/processes/{pid}/checkin", {"who": "T", "name": "T", "email": "t@example.com"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("No repository", r.json()["error"])
        self.assertEqual(self.client.get(f"/api/processes/{pid}").json()["checkins"], [])
        # Step 8: no change before a result is checked in.
        r = self.post(f"/api/processes/{pid}/change", {"text": "Hold back every 10th instead.", "name": "T"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Check in the result first", r.json()["error"])
        for path in ("/change/expected", "/change/start"):
            self.assertEqual(self.post(f"/api/processes/{pid}{path}", {"demo": True}).status_code, 400)
        process = self.client.get(f"/api/processes/{pid}").json()
        self.assertEqual((process["changes"], process["open_change"], process["can_check_in"]["ok"]), ([], None, False))

    def test_an_expected_output_must_belong_to_an_output_of_todays_workflows(self):
        pid = self.approved_process()
        r = self.post(f"/api/processes/{pid}/expected", {"files": [{"name": "something else.csv", "text": "a\n1\n"}]})
        self.assertEqual(r.status_code, 400)
        self.assertIn("write no table or file of this name", r.json()["error"])
        r = self.post(f"/api/processes/{pid}/expected", {"files": [{"name": "stg_candidates.csv", "text": "a,b\n1\n"}]})
        self.assertIn("line 2", r.json()["error"])
        r = self.post(f"/api/processes/{pid}/expected", {"files": [{"name": "stg_candidates.csv", "text": "a,b\n1,2\n"}]})
        self.assertEqual((r.status_code, r.json()["expected"][0]["rows"]), (200, 1))

    def test_upload_through_the_page(self):
        pid = self.post("/api/processes", {"name": "Mine"}).json()["id"]
        good = (LAB / "demo" / "workflows" / "1 - Select Members.yxmd").read_text(encoding="utf-8")
        r = self.post(f"/api/processes/{pid}/files", {"files": [{"name": "one.yxmd", "text": good}]})
        self.assertEqual((r.status_code, r.json()["inventory_read"]["tools"]), (200, 6))
        r = self.post(f"/api/processes/{pid}/files", {"files": [{"name": "../../x.yxmd", "text": good}]})
        self.assertEqual(r.status_code, 400)
        self.assertIn("not accepted", r.json()["error"])
        for body in ({"files": "x"}, {"files": [5]}, {}):
            self.assertEqual(self.post(f"/api/processes/{pid}/files", body).status_code, 400)

    def test_posts_from_elsewhere_are_refused(self):
        pid = self.post("/api/processes", {"name": "Mine"}).json()["id"]
        for path in ("/api/processes", f"/api/processes/{pid}/files", f"/api/processes/{pid}/demo",
                     f"/api/processes/{pid}/analyze", f"/api/processes/{pid}/approve",
                     f"/api/processes/{pid}/decisions", f"/api/processes/{pid}/expected",
                     f"/api/processes/{pid}/expected-demo", f"/api/processes/{pid}/convert",
                     f"/api/processes/{pid}/checkin", f"/api/processes/{pid}/change",
                     f"/api/processes/{pid}/change/expected", f"/api/processes/{pid}/change/start"):
            with self.subTest(path):
                self.assertEqual(self.post(path, {"name": "x"}, origin="http://other.example").status_code, 403)
                form = self.client.post(path, data={"name": "x"})
                self.assertEqual(form.status_code, 403)
        self.assertEqual(len(self.client.get("/api/processes").json()["processes"]), 1)

    def test_unknown_process(self):
        self.assertEqual(self.client.get("/api/processes/nope-000000").status_code, 400)
        self.assertEqual(self.post("/api/processes/nope-000000/demo").status_code, 400)


if __name__ == "__main__":
    unittest.main()
