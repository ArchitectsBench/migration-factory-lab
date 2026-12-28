"""Checks of slice 2c: the check-in step. No GitHub, no network and no token: the "repository" is a bare
git repository made in a temporary folder for each test, and thrown away with it. The identity on the test
commits is made up. Nothing is committed in the lab folder itself.

Run from the lab folder:  uv run python -m unittest discover -s checks -v
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from factory import checkin, flow
from factory.cloud_practice import PracticeRunner
from factory.processes import Refused

try:
    from test_convert import EXPECTED, convert, expected_rows_for, practice_process
except ImportError:                                   # when run as checks.test_checkin
    from checks.test_convert import EXPECTED, convert, expected_rows_for, practice_process

WHO = {"who": "Test Person", "name": "Test Committer", "email": "committer@example.com"}


def git(folder: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=folder, capture_output=True, text=True, check=True,
                          env={"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": os.devnull,
                               "GIT_CONFIG_NOSYSTEM": "1"}).stdout.strip()


class CheckIn(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store, self.pid = practice_process(self.tmp.name)
        self.remote = Path(self.tmp.name) / "remote.git"
        self.remote.mkdir()
        git(self.remote, "init", "--quiet", "--bare", "--initial-branch=main")

    def tearDown(self):
        self.tmp.cleanup()

    def passed(self):
        run, _ = convert(self.store, self.pid, rows_for=expected_rows_for(self.store, self.pid))
        self.assertEqual(run["status"], "passed")
        return run

    def check_in(self, **change):
        return checkin.check_in(self.store, self.pid, **{**WHO, **change}, remote=str(self.remote), allow_local=True)

    def files_in_repository(self) -> list[str]:
        return git(self.remote, "ls-tree", "-r", "--name-only", "main").splitlines()

    def test_a_passed_conversion_is_checked_in_under_the_identity_given_and_no_other(self):
        self.passed()
        entry = self.check_in()
        self.assertEqual((entry["status"], entry["branch"], entry["folder"]), ("done", "main", self.pid))
        self.assertEqual(git(self.remote, "rev-parse", "main"), entry["commit"])
        author = git(self.remote, "log", "-1", "--format=%an <%ae> | %cn <%ce>", "main")
        self.assertEqual(author, "Test Committer <committer@example.com> | Test Committer <committer@example.com>")
        message = git(self.remote, "log", "-1", "--format=%B", "main").lower()
        for word in ("co-authored", "generated with", "claude", "anthropic", "gemini", "signed-off"):
            self.assertNotIn(word, message)
        self.assertIn("convert-01", message)
        record = self.store.get(self.pid)
        self.assertEqual([c["status"] for c in record["checkins"]], ["done"])
        self.assertEqual([s["status"] for s in flow.steps_for(record)], ["done"] * 7 + ["now"])
        self.assertIn("Step 7 is done", flow.stands_at(record))
        self.assertIn("change in plain words can now be asked for", flow.stands_at(record))
        self.assertFalse((self.store.state_dir(self.pid) / "checkin" / "work").exists())   # no working copy is kept

    def test_what_is_checked_in_and_what_never_is(self):
        self.passed()
        self.check_in()
        files = self.files_in_repository()
        base = self.pid + "/"
        self.assertTrue(all(f.startswith(base) for f in files))
        names = {f.removeprefix(base) for f in files}
        for wanted in ("README.md", "plan/plan.md", "plan/plan.json", "plan/decisions.json", "conversion.json",
                       "test_report.md", "test_report.json", "dataform/workflow_settings.yaml",
                       "dataform/definitions/tests/test_practice.sqlx", "dataform/definitions/sources/members.sqlx"):
            self.assertIn(wanted, names)
        self.assertFalse(any("input/" in f or "expected" in f.lower() or f.endswith((".csv", ".yxmd")) for f in files))
        # No row of any expected output is anywhere in the repository, and the report holds counts only.
        everything = "\n".join(git(self.remote, "show", f"main:{f}") for f in files)
        for path in EXPECTED.glob("*.csv"):
            for row in path.read_text(encoding="utf-8").splitlines()[1:6]:
                self.assertNotIn(row, everything)
        report = json.loads(git(self.remote, "show", f"main:{base}test_report.json"))
        self.assertNotIn("examples", json.dumps(report))
        self.assertEqual(report["attempts"][0]["compared"][0]["rows_missing"], 0)
        self.assertEqual(len(report["attempts"][0]["compared"]), 4)
        settings = git(self.remote, "show", f"main:{base}dataform/workflow_settings.yaml")
        self.assertIn("defaultDataset", settings)

    def test_the_same_result_is_not_checked_in_twice_and_a_new_one_makes_a_second_commit(self):
        self.passed()
        self.check_in()
        with self.assertRaisesRegex(Refused, "nothing new"):
            self.check_in()
        # Once a result is checked in, what it was built and tested with is fixed, and steps 5 to 7 stay done.
        with self.assertRaisesRegex(Refused, "they are fixed"):
            self.store.set_decisions(self.pid, [{"about": "a", "decision": "a later decision"}], "T")
        with self.assertRaisesRegex(Refused, "they are fixed"):
            self.store.load_demo_expected(self.pid)
        with self.assertRaisesRegex(Refused, "would put it aside"):
            convert(self.store, self.pid)
        record = self.store.get(self.pid)
        self.assertEqual([s["status"] for s in flow.steps_for(record)][4:7], ["done", "done", "done"])
        self.assertEqual(git(self.remote, "rev-list", "--count", "main"), "1")

    def test_a_result_made_stale_before_any_check_in_cannot_be_checked_in(self):
        self.passed()
        self.store.set_decisions(self.pid, [{"about": "a", "decision": "a later decision"}], "T")
        record = self.store.get(self.pid)
        self.assertEqual([s["status"] for s in flow.steps_for(record)][4:7], ["now", "waiting", "waiting"])
        with self.assertRaisesRegex(Refused, "changed after the conversion passed"):
            self.check_in()
        self.passed()                                                       # converted and tested again
        entry = self.check_in()
        self.assertEqual(entry["conversion"], "convert-02")
        self.assertIn("a later decision", git(self.remote, "show", f"main:{self.pid}/plan/decisions.json"))

    def test_a_push_that_went_through_but_was_not_recorded_is_recorded_on_the_next_try(self):
        self.passed()
        real = self.store.add_checkin
        calls = []

        def fails_once(pid, entry):
            calls.append(entry["status"])
            if len(calls) == 1:
                raise OSError("the disk was full for a moment")
            return real(pid, entry)
        self.store.add_checkin = fails_once
        with self.assertRaises(OSError):
            self.check_in()                                                  # pushed, but the record was not written
        self.assertEqual(git(self.remote, "rev-list", "--count", "main"), "1")
        self.assertEqual(self.store.get(self.pid)["checkins"], [])
        entry = self.check_in()                                              # nothing new is pushed; it is recorded
        self.assertEqual((entry["status"], git(self.remote, "rev-list", "--count", "main")), ("done", "1"))
        self.assertEqual(entry["commit"], git(self.remote, "rev-parse", "main"))
        self.assertIn("recorded without a new commit", entry["reason"])

    def test_a_file_altered_in_the_labs_record_after_the_test_is_never_pushed(self):
        self.passed()
        copy = self.store.state_dir(self.pid) / "conversions" / "convert-01" / "files" / "definitions" / "tests" / "test_practice.sqlx"
        copy.write_text(copy.read_text(encoding="utf-8") + "-- slipped in after the test\n", encoding="utf-8")
        with self.assertRaisesRegex(Refused, "not as it was tested"):
            self.check_in()
        self.assertIsNone(self.files_in_repository_or_none())

    def test_other_folders_of_the_repository_are_left_alone(self):
        seed = Path(self.tmp.name) / "seed"
        git(Path(self.tmp.name), "clone", "--quiet", str(self.remote), "seed")
        (seed / "another-process").mkdir()
        (seed / "another-process" / "keep.txt").write_text("someone else's work\n", encoding="utf-8")
        git(seed, "add", "--all")
        git(seed, "-c", "user.name=Seeder", "-c", "user.email=seed@example.com", "commit", "--quiet", "-m", "seed")
        git(seed, "push", "--quiet", "origin", "HEAD:refs/heads/main")
        self.passed()
        self.check_in()
        self.assertIn("another-process/keep.txt", self.files_in_repository())
        self.assertEqual(git(self.remote, "rev-list", "--count", "main"), "2")

    def test_only_a_real_current_fully_compared_pass_can_be_checked_in(self):
        with self.assertRaisesRegex(Refused, "nothing to check in"):
            self.check_in()                                                  # no conversion at all
        convert(self.store, self.pid, runner_class=PracticeRunner, rows_for=expected_rows_for(self.store, self.pid))
        with self.assertRaisesRegex(Refused, "nothing to check in"):
            self.check_in()                                                  # a practice conversion tested no code
        convert(self.store, self.pid, rows_for=lambda model, attempt: (["x"], []))
        with self.assertRaisesRegex(Refused, "has not passed"):
            self.check_in()                                                  # a failed conversion
        store, pid = practice_process(self.tmp.name + "/partial", expected=False)
        final = EXPECTED / "3 - Final Mailing List.csv"
        store.add_expected(pid, [(final.name, final.read_text(encoding="utf-8"))])
        convert(store, pid, rows_for=expected_rows_for(store, pid))
        with self.assertRaisesRegex(Refused, "were not compared"):
            checkin.check_in(store, pid, **WHO, remote=str(self.remote), allow_local=True)
        self.assertEqual(self.files_in_repository_or_none(), None)

    def files_in_repository_or_none(self):
        try:
            return self.files_in_repository()
        except subprocess.CalledProcessError:
            return None                                                      # nothing was ever pushed

    def test_who_and_which_identity_must_be_given(self):
        self.passed()
        for change, words in (({"who": " "}, "Type your name"), ({"name": ""}, "name the check-in"),
                              ({"name": "A <b@c.de>"}, "name the check-in"), ({"email": "not an address"}, "email"),
                              ({"email": "a@b"}, "email"), ({"email": "a@b.co\nBcc: x@y.zz"}, "email")):
            with self.subTest(change), self.assertRaisesRegex(Refused, words):
                self.check_in(**change)
        self.assertEqual(self.store.get(self.pid)["checkins"], [])

    def test_only_the_one_kind_of_repository_address_is_accepted(self):
        good = "https://github.com/some-account/some-repository.git"
        self.assertEqual(checkin.check_remote(good), ("some-account", "some-repository"))
        for bad in ("", "http://github.com/a/b.git", "https://github.com/a/b", "https://example.com/a/b.git",
                    "https://user:secret@github.com/a/b.git", "git@github.com:a/b.git", "ssh://git@github.com/a/b.git",
                    "https://github.com/a/b.git?x=1", "https://github.com/a/b/c.git", "file:///tmp/x", str(self.remote)):
            with self.subTest(bad), self.assertRaises(Refused):
                checkin.check_remote(bad)                                    # a folder only when a test says so
        self.assertEqual(checkin.check_remote(str(self.remote), allow_local=True)[0], "local")

    def test_nothing_is_pushed_to_a_github_repository_that_is_not_private(self):
        self.passed()
        remote = "https://github.com/some-account/some-repository.git"
        asked = []

        def answers(private):
            def fetch(url, headers):
                asked.append((url, headers["Authorization"]))
                return {"private": private}
            return fetch

        def unreachable(url, headers):
            raise OSError("no network")
        for fetch, words in ((answers(False), "is not private"), (answers(None), "is not private"),
                             (answers("true"), "is not private"), (unreachable, "could not be asked")):
            with self.subTest(words), self.assertRaisesRegex(Refused, words):
                checkin.check_in(self.store, self.pid, **WHO, remote=remote, token="tok-1", fetch=fetch)
        with self.assertRaisesRegex(Refused, "no token"):
            checkin.check_in(self.store, self.pid, **WHO, remote=remote, token=None, fetch=answers(True))
        self.assertEqual(asked[0], ("https://api.github.com/repos/some-account/some-repository", "Bearer tok-1"))
        self.assertEqual(self.store.get(self.pid)["checkins"], [])          # refused before anything was tried

    def test_something_in_the_keychain_that_is_not_a_token_is_sent_nowhere(self):
        for wrong in ("MyDogIsCalledRex", "correct horse battery staple", "", "github_pat_short", "ghp_", "12345678"):
            with self.subTest(wrong), self.assertRaises(Refused) as caught:
                checkin.looks_like_a_token(wrong)
            if wrong:
                self.assertNotIn(wrong, str(caught.exception))               # the refusal never repeats the value
        for right in ("github_pat_" + "A1b2_" * 16, "ghp_" + "a1B2" * 9):
            self.assertEqual(checkin.looks_like_a_token(right), right)

    def test_a_push_that_fails_is_recorded_and_never_shows_the_token(self):
        self.passed()
        gone = Path(self.tmp.name) / "gone.git"
        gone.mkdir()
        token = "tok-THIS-MUST-NEVER-BE-SHOWN-123"
        with self.assertRaises(Refused) as caught:
            checkin.check_in(self.store, self.pid, **WHO, remote=str(gone), token=token, allow_local=True)
        self.assertIn("did not go through", str(caught.exception))
        record = self.store.get(self.pid)
        self.assertEqual([c["status"] for c in record["checkins"]], ["failed"])
        self.assertNotIn(token, str(caught.exception) + json.dumps(record))
        self.assertNotEqual(flow.steps_for(record)[6]["status"], "done")
        for path in self.store.state_dir(self.pid).rglob("*"):
            if path.is_file():
                self.assertNotIn(token.encode(), path.read_bytes())

    def test_git_runs_without_this_machines_own_settings_and_the_token_goes_only_to_the_password_question(self):
        folder = Path(self.tmp.name) / "plain"
        folder.mkdir()
        g = checkin.Git(folder, token="tok-123")
        g("init", "--quiet")
        origins = g("config", "--list", "--show-origin")
        self.assertNotIn("/.gitconfig", origins)                             # nothing from a person's own settings
        self.assertNotIn("osxkeychain", origins)                             # no other sign-in on the machine is used
        self.assertIn("credential.helper=", origins)
        self.assertIn("core.hookspath=" + os.devnull, origins.lower())
        ask = lambda question: subprocess.run([str(checkin.ASKPASS), question], capture_output=True, text=True,
                                              env={"LAB_GIT_TOKEN": "tok-123", "PATH": os.environ["PATH"]}).stdout.strip()
        self.assertEqual(ask("Username for 'https://github.com': "), "x-access-token")
        self.assertEqual(ask("Password for 'https://x-access-token@github.com': "), "tok-123")

    def test_the_check_in_step_never_acts_on_a_repository_above_its_working_folder(self):
        """The lab folder is a git repository of its own since 2026-12-28 (the owner's decision). The check-in
        step works in a folder below it and must never fall back to it."""
        outer = Path(self.tmp.name) / "outer"
        inner = outer / "state" / "work"
        inner.mkdir(parents=True)
        (inner / "a file.txt").write_text("x", encoding="utf-8")
        git(outer, "init", "--quiet", "--initial-branch=main")
        g = checkin.Git(inner)
        self.assertEqual(g("rev-parse", "--is-inside-work-tree", check=False), "")     # it does not see the outer one
        with self.assertRaises(Refused):
            g("status")
        self.assertEqual(git(outer, "status", "--porcelain"), "?? state/")            # and the outer one is untouched


if __name__ == "__main__":
    unittest.main()
