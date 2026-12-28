"""Checks that the lab's reader recovers what was put into the demo workflow files.

Run from the lab folder:  uv run python -m unittest discover -s checks -v
"""
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from factory.alteryx_reader import inventory, read_workflow

LAB = Path(__file__).resolve().parent.parent
FLOWS = LAB / "demo" / "workflows"


class ReaderOnDemoFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inv = inventory(FLOWS)
        cls.by_name = {w["name"]: w for w in cls.inv["workflows"]}

    def test_three_files_parse_as_alteryx_documents(self):
        files = sorted(FLOWS.glob("*.yxmd"))
        self.assertEqual(len(files), 3)
        for f in files:
            root = ET.parse(f).getroot()
            self.assertEqual(root.tag, "AlteryxDocument")
            self.assertEqual([c.tag for c in root], ["Nodes", "Connections", "Properties"])

    def test_tool_counts(self):
        self.assertEqual({n: w["tool_count"] for n, w in self.by_name.items()},
                         {"1 - Select Members": 6, "2 - Apply Exclusions": 19, "3 - Dedupe and Control": 9})

    def test_every_link_points_at_a_tool_that_exists(self):
        for f in FLOWS.glob("*.yxmd"):
            wf = read_workflow(f)
            ids = {t.tool_id for t in wf.tools}
            for link in wf.links:
                self.assertIn(link.src, ids)
                self.assertIn(link.dst, ids)

    def test_every_kind_of_tool_is_understood(self):
        for w in self.inv["workflows"]:
            self.assertEqual(w["unread_kinds"], [], w["name"])

    def test_where_the_work_happens(self):
        self.assertEqual((self.by_name["1 - Select Members"]["in_database"],
                          self.by_name["1 - Select Members"]["in_alteryx"]), (5, 0))
        self.assertEqual((self.by_name["2 - Apply Exclusions"]["in_database"],
                          self.by_name["2 - Apply Exclusions"]["in_alteryx"]), (10, 4))
        self.assertEqual((self.by_name["3 - Dedupe and Control"]["in_database"],
                          self.by_name["3 - Dedupe and Control"]["in_alteryx"]), (0, 8))

    def test_trap_a_switched_off_step_is_marked(self):
        off = self.by_name["2 - Apply Exclusions"]["switched_off"]
        self.assertEqual([(o["tool_id"], o["kind"]) for o in off],
                         [(12, "ToolContainer"), (13, "Filter"), (14, "Sort"), (19, "DbFileOutput")])
        self.assertEqual(self.by_name["1 - Select Members"]["switched_off"], [])
        self.assertEqual(self.by_name["3 - Dedupe and Control"]["switched_off"], [])

    def test_trap_b_hand_typed_member_is_found(self):
        hits = [v for v in self.inv["typed_values"] if "1047" in v["values"]]
        self.assertEqual([(h["workflow"], h["tool_id"], h["switched_off"]) for h in hits],
                         [("2 - Apply Exclusions", 7, False)])

    def test_run_date_is_typed_in_two_places(self):
        hits = [(v["workflow"], v["tool_id"]) for v in self.inv["typed_values"] if "2026-12-01" in v["values"]]
        self.assertEqual(hits, [("1 - Select Members", 4), ("2 - Apply Exclusions", 6)])

    def test_chain_is_found_from_shared_table_and_file(self):
        chain = [(c["from"], c["to"], c["through"]) for c in self.inv["chain"]]
        self.assertEqual(chain, [("1 - Select Members", "2 - Apply Exclusions", "table"),
                                 ("2 - Apply Exclusions", "3 - Dedupe and Control", "file")])

    def test_switched_off_writer_does_not_count_as_a_write(self):
        # The file holds two writers of the hand-over file: tool 18 (live) and tool 19 (switched off).
        wf = read_workflow(FLOWS / "2 - Apply Exclusions.yxmd")
        writers = [t for t in wf.tools if t.kind == "DbFileOutput"]
        self.assertEqual([(t.tool_id, t.disabled) for t in writers], [(18, False), (19, True)])
        self.assertEqual(writers[0].settings["file"], writers[1].settings["file"])
        w2 = self.by_name["2 - Apply Exclusions"]
        self.assertEqual(len(w2["files_written"]), 1)
        self.assertEqual(w2["tables_read"], ["addresses", "mail_opt_outs", "stg_candidates"])


if __name__ == "__main__":
    unittest.main()
