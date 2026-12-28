"""Checks of the analyze agent's own files and of the settings it runs with. No loop is started.

Run from the lab folder:  uv run python -m unittest discover -s checks -v
"""
import re
import tempfile
import unittest
from pathlib import Path

from factory.agent_files import AGENTS, KNOWN_TOOLS, load_agent
from factory.alteryx_reader import inventory
from factory.loop_antigravity import AntigravityLoop

LAB = Path(__file__).resolve().parent.parent


class AgentFilesCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agent = load_agent("analyze")

    def test_the_agent_is_instructions_skills_tools_and_a_budget(self):
        self.assertTrue(self.agent.instructions.strip())
        self.assertEqual([s.name for s in self.agent.skills],
                         ["alteryx-tool-meaning", "bigquery-target", "find-the-traps", "plan-tests",
                          "read-the-chain", "write-the-plan"])
        for skill in self.agent.skills:
            self.assertTrue(skill.description and skill.content.strip(), skill.name)
            self.assertIn(f"`{skill.name}`", self.agent.instructions)
        self.assertTrue(set(self.agent.tools) <= set(KNOWN_TOOLS))
        self.assertEqual(self.agent.outputs, ("plan.md", "plan.json"))
        self.assertGreater(self.agent.max_model_calls, 0)
        self.assertGreater(self.agent.max_total_tokens, 0)

    def test_the_agents_files_know_nothing_about_any_loop(self):
        text = " ".join(p.read_text(encoding="utf-8") for p in (AGENTS / "analyze").rglob("*")
                        if p.is_file() and not p.name.startswith(".")).lower()
        for word in ("antigravity", "gemini", "view_file", "create_file", "localharness"):
            self.assertNotIn(word, text)

    def test_the_agents_files_hold_nothing_taken_from_the_demo(self):
        """The skills are general method. No table, file, workflow name or typed-in value of the demo is in them."""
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
        words.update(("book club", "bookclub", "catalogue", "do-not-contact", "do_not_contact", "opt-out", "opt_out",
                      "member", "members", "control group", "mailing"))
        # "work" is typed into a demo workflow and is also an everyday word the instructions cannot do without.
        words = {w for w in words if len(w) >= 4} - {"work"}
        self.assertGreater(len(words), 15)
        for path in (AGENTS / "analyze").rglob("*"):
            if path.is_file() and not path.name.startswith("."):
                text = path.read_text(encoding="utf-8").lower()
                for word in sorted(words):
                    found = re.search(r"(?<![a-z0-9_])" + re.escape(word) + r"(?![a-z0-9_])", text)
                    self.assertIsNone(found, f"{path.name} holds the demo's own word {word!r}")


class Settings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sandbox = Path(self.tmp.name).resolve() / "sandbox"
        self.folder = self.sandbox / "workspace" / "processes" / "p1"
        self.folder.mkdir(parents=True)
        self.loop = AntigravityLoop(self.sandbox, "some-project")

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_fence_and_the_budget_are_in_the_settings(self):
        from google.antigravity import BuiltinTools, types

        agent = load_agent("analyze")
        config = self.loop.build_config(agent, self.folder, "analyze-test-" + "0" * 32)
        self.assertEqual(config.workspaces, [str(self.folder)])
        self.assertEqual(set(config.capabilities.enabled_tools),
                         {BuiltinTools.VIEW_FILE, BuiltinTools.CREATE_FILE, BuiltinTools.EDIT_FILE, BuiltinTools.FINISH})
        self.assertIsNone(config.capabilities.disabled_tools)
        self.assertFalse(config.capabilities.enable_subagents)
        self.assertIsNone(config.api_key)
        self.assertTrue(config.vertex)
        for path in (config.save_dir, config.app_data_dir, config.env["TMPDIR"]):
            self.assertIn(self.sandbox, Path(path).parents)
        # Working data and temporary files are this run's own, not shared with other conversations.
        self.assertEqual(Path(config.app_data_dir).parent.name, config.conversation_id)
        self.assertEqual(Path(config.env["TMPDIR"]).parent.name, config.conversation_id)
        for shared in ("appdata", "tmp", "workspace", "state"):        # not inside anything another agent can reach
            self.assertNotIn(self.sandbox / shared, Path(config.app_data_dir).parents)
        self.assertNotIn(Path(config.app_data_dir), self.folder.parents)
        self.assertEqual((config.budget_config.max_model_calls, config.budget_config.max_total_tokens),
                         (agent.max_model_calls, agent.max_total_tokens))
        self.assertEqual(config.session_continuation_mode, types.SessionContinuationMode.CREATE_ONLY)
        self.assertEqual([s.name for s in config.inline_skills], [s.name for s in agent.skills])
        self.assertFalse(config.skills_paths)
        self.assertFalse(config.mcp_servers)
        self.assertFalse(config.tools)
        self.assertFalse(config.subagents)

    def test_a_folder_outside_the_sandbox_workspace_is_refused(self):
        agent = load_agent("analyze")
        for folder in (LAB, LAB / "answer_key", self.sandbox, self.sandbox / "state"):
            with self.assertRaises(ValueError):
                self.loop.build_config(agent, folder, "analyze-test-" + "0" * 32)


if __name__ == "__main__":
    unittest.main()
