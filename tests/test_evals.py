"""Runs every eval case as part of the test suite. See evals/runner.py."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest import mock

from evals import runner

import clerk_of_works


class EvalTests(unittest.TestCase):
    def test_every_case(self):
        cases = runner.load_cases()
        self.assertTrue(any(c.expect and not c.known_gap for c in cases), "no problem cases")
        self.assertTrue(any(not c.expect for c in cases), "no clean cases")
        workers = max(1, os.cpu_count() or 1)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            outcomes = list(pool.map(runner.run_case, cases))
        for outcome in outcomes:
            case = outcome.case
            with self.subTest(case.name):
                if case.known_gap:
                    self.assertFalse(
                        outcome.passed,
                        f"{case.name} is now caught: remove its known_gap note",
                    )
                else:
                    self.assertTrue(
                        outcome.passed,
                        f"{case.description}: expected {sorted(case.expect)}, "
                        f"fired {sorted(outcome.fired)}",
                    )

    def test_branch_cases_judge_with_the_clerk_the_runner_imported(self):
        probe = "import clerk_of_works; print(clerk_of_works.__file__)"
        with tempfile.TemporaryDirectory() as elsewhere:
            out = subprocess.run(
                [sys.executable, "-c", probe],
                cwd=elsewhere,
                env=runner._clerk_env(),
                capture_output=True,
                text=True,
                check=True,
            )
        here = Path(clerk_of_works.__file__).resolve()
        self.assertEqual(Path(out.stdout.strip()).resolve(), here)

    def test_the_runners_clerk_comes_before_another_on_the_path(self):
        with mock.patch.dict(os.environ, {"PYTHONPATH": "elsewhere"}):
            path = runner._clerk_env()["PYTHONPATH"].split(os.pathsep)
        source = str(Path(clerk_of_works.__file__).resolve().parents[1])
        self.assertEqual(path, [source, "elsewhere"])

    def test_a_false_alarm_fails_a_case(self):
        case = runner.Case("x", "clean", "commit", expect=[], after={"app/a.py": "print(1)\n"})
        self.assertFalse(runner.run_case(case).passed)

    def test_branch_before_is_refused_outside_commit_cases(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "bad.toml").write_text(
                'description = "x"\nkind = "branch"\nexpect = []\n[branch_before]\n"a.py" = "1"\n',
                encoding="utf-8",
            )
            with self.assertRaises(ValueError) as caught:
                runner.load_cases(Path(folder))
        expected = "bad.toml: [branch_before] is for commit cases only"
        self.assertEqual(str(caught.exception), expected)

    def test_a_pinned_severity_must_match(self):
        case = runner.Case(
            "x", "pin", "commit", expect=["secrets"], pins={"secrets": {"severity": "warn"}}
        )
        found = [("secrets", "block", "a GitHub token is committed")]
        self.assertFalse(runner.Outcome(case, ["secrets"], found).passed)
        warned = [("secrets", "warn", "a GitHub token is committed")]
        self.assertTrue(runner.Outcome(case, ["secrets"], warned).passed)

    def test_a_pinned_message_must_appear(self):
        pin = {"merge-gate": {"message_contains": "not tested"}}
        case = runner.Case("x", "pin", "commit", expect=["merge-gate"], pins=pin)
        clash = [("merge-gate", "block", "`make test` fails once merged")]
        self.assertFalse(runner.Outcome(case, ["merge-gate"], clash).passed)
        said = [("merge-gate", "warn", "so the combined code was not tested")]
        self.assertTrue(runner.Outcome(case, ["merge-gate"], said).passed)

    def _load(self, text: str) -> list:
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "c.toml").write_text(text, encoding="utf-8")
            return runner.load_cases(Path(folder))

    def test_expect_can_pin_severity_and_message_per_rule(self):
        (case,) = self._load(
            'description = "x"\nexpect = ["todo-without-ticket", '
            '{ rule = "secrets", severity = "block", message_contains = "token" }]\n'
        )
        self.assertEqual(case.expect, ["todo-without-ticket", "secrets"])
        self.assertEqual(case.pins, {"secrets": {"severity": "block", "message_contains": "token"}})

    def test_a_mistyped_pin_is_refused_not_ignored(self):
        bad = {
            'expect = [{ rule = "secrets", severty = "block" }]': "unknown key severty",
            'expect = [{ rule = "secrets", severity = "error" }]': "severity must be block or warn",
            'expect = [{ severity = "warn" }]': "each expected entry needs a rule",
            'expect = [{ rule = "x", severity = "block" }, { rule = "x" }]': "x is pinned twice",
            'expect = [{ rule = "x", message_contains = "" }]': "message_contains must be text",
            'expect = [{ rule = "x", message_contains = 5 }]': "message_contains must be text",
            'kind = "push"\nexpect = [{ rule = "x", message_contains = "y" }]': (
                "push cases cannot pin a message: the catch log keeps none"
            ),
        }
        for line, reason in bad.items():
            with self.subTest(line), self.assertRaises(ValueError) as caught:
                self._load(f'description = "x"\n{line}\n')
            self.assertEqual(str(caught.exception), f"c.toml: {reason}")

    def test_a_cannot_check_case_must_pin_what_clerk_says(self):
        with self.assertRaises(ValueError) as caught:
            self._load(
                'description = "x"\ncannot_check = "no scanner"\nexpect = ["security-scan"]\n'
            )
        expected = "c.toml: a cannot_check case must pin message_contains on a rule"
        self.assertEqual(str(caught.exception), expected)

    def test_hidden_tools_leave_the_path_and_other_folders_stay(self):
        with tempfile.TemporaryDirectory() as has, tempfile.TemporaryDirectory() as other:
            tool = Path(has, "semgrep.exe" if os.name == "nt" else "semgrep")
            tool.write_text("", encoding="utf-8")
            tool.chmod(0o755)
            path = os.pathsep.join([has, other])
            self.assertEqual(runner._path_without(["semgrep"], path), other)

    def test_a_scan_case_hides_a_semgrep_that_is_installed(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder, "semgrep.bat" if os.name == "nt" else "semgrep")
            fake.write_text("#!/bin/sh\necho '{\"results\": []}'\n", encoding="utf-8")
            fake.chmod(0o755)
            path = os.pathsep.join([folder, os.environ.get("PATH", "")])
            try:  # Windows cannot start the script, so neither can `clerk scan` (#131)
                subprocess.run(["semgrep", "--version"], env={"PATH": path}, capture_output=True)
            except OSError:
                self.skipTest("the fake semgrep cannot be started on this platform")
            case = {c.name: c for c in runner.load_cases()}["must-report-scan-without-semgrep"]
            with mock.patch.dict(os.environ, {"PATH": path}):
                self.assertTrue(runner.run_case(case).passed)
                unhidden = runner.run_case(replace(case, hide_tools=[]))
        self.assertEqual(unhidden.found, [])

    def test_hiding_a_tool_that_shares_a_folder_with_git_is_refused(self):
        git = shutil.which("git")
        with self.assertRaises(RuntimeError) as caught:
            runner._path_without(["git"], os.path.dirname(git))
        self.assertEqual(str(caught.exception), "hiding ['git'] also hides git")


if __name__ == "__main__":
    unittest.main()
