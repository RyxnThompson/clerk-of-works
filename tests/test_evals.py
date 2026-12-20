"""Runs every eval case as part of the test suite. See evals/runner.py."""

import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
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


if __name__ == "__main__":
    unittest.main()
