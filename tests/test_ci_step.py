"""The pre-push `ci` step refuses a push on exactly what CI's clerk job would fail."""

import json
import os
import sys
import unittest
from unittest import mock

from clerk_of_works import caught
from clerk_of_works.config import load
from tests.helpers import TempRepo
from tests.test_cli_commands import _run

POLICY = '[checks]\nci_fail_on = "{level}"\n[team]\npre_push = ["ci"]\n{extra}'
DEBUG = "def pay(amount):\n    print(amount)\n    return amount\n"
CLEAN = "def pay(amount):\n    return amount\n"
TEST = "from app.pay import pay\n\n\ndef test_pay():\n    assert pay(3) == 3\n"
# Writes a Cobertura report saying the first file's lines 1-3 never ran.
WRITER = (
    "import pathlib\n"
    "pathlib.Path('coverage.xml').write_text(\n"
    "    '<coverage><packages><package><classes>'\n"
    "    '<class filename=\"app/pay.py\"><lines>'\n"
    "    + ''.join(f'<line number=\"{n}\" hits=\"0\"/>' for n in range(1, 4))\n"
    "    + '</lines></class></classes></package></packages></coverage>'\n"
    ")\n"
)
FULL = (
    '<coverage><packages><package><classes><class filename="app/pay.py"><lines>'
    + "".join(f'<line number="{n}" hits="1"/>' for n in range(1, 4))
    + "</lines></class></classes></package></packages></coverage>"
)


def _setup(repo: TempRepo, level: str = "warn", extra: str = "") -> None:
    repo.write(".clerk/config.toml", POLICY.format(level=level, extra=extra))
    repo.write("write_report.py", WRITER)
    repo.git("add", "-A")
    repo.git("commit", "-q", "-m", "policy")


def _branch(repo: TempRepo, files: dict[str, str]) -> None:
    repo.git("checkout", "-q", "-b", "feature")
    for rel, text in files.items():
        repo.write(rel, text)
    repo.git("add", "-A", "-f")
    repo.git("commit", "-q", "-m", "change")


def _command(script: str) -> str:
    command = json.dumps(f'"{sys.executable}" {script}')
    return f"[coverage]\ncommand = {command}\nmin_lines = 1\n"


class CiStepTests(unittest.TestCase):
    def test_refuses_a_push_ci_would_fail_with_the_same_findings(self):
        with TempRepo() as repo:
            _setup(repo)
            _branch(repo, {"app/pay.py": DEBUG, "tests/test_pay.py": TEST})
            code, out, _ = _run(repo, "pre-push")
            with mock.patch.dict(os.environ, {"CI": "true"}):
                ci_code, ci_out, _ = _run(repo, "check", "--base", "main", "--format", "json")
            self.assertEqual((code, ci_code), (1, 1))
            self.assertIn("push refused: CI fails on warnings", out)
            ci = json.loads(ci_out)["findings"]
            self.assertIn("debug-statements", [f["rule"] for f in ci])
            for f in ci:
                where = f"{f['path']}:{f['line']}" if f.get("line") else f["path"]
                self.assertIn(f"{where} [{f['severity']}] {f['rule']}:", out)
                self.assertIn(f"| fix: {f['fix']}", out)

    def test_a_clean_branch_pushes(self):
        with TempRepo() as repo:
            _setup(repo)
            _branch(repo, {"app/pay.py": CLEAN, "tests/test_pay.py": TEST})
            self.assertEqual(_run(repo, "pre-push")[:2], (0, ""))

    def test_warnings_pass_when_ci_fails_only_on_blocks(self):
        with TempRepo() as repo:
            _setup(repo, level="block")
            _branch(repo, {"app/pay.py": DEBUG, "tests/test_pay.py": TEST})
            code, out, _ = _run(repo, "pre-push")
            self.assertEqual(code, 0)
            self.assertIn("[warn] debug-statements", out)

    def test_a_branch_cannot_relax_the_level_it_is_pushed_at(self):
        with TempRepo() as repo:
            _setup(repo)
            relaxed = POLICY.format(level="block", extra="")
            _branch(repo, {".clerk/config.toml": relaxed, "app/pay.py": DEBUG,
                           "tests/test_pay.py": TEST})  # fmt: skip
            code, out, _ = _run(repo, "pre-push")
            self.assertEqual(code, 1)
            self.assertIn("debug-statements", out)

    def test_findings_go_to_the_catch_log_as_push(self):
        with TempRepo() as repo:
            _setup(repo)
            _branch(repo, {"app/pay.py": DEBUG, "tests/test_pay.py": TEST})
            _run(repo, "pre-push")
            entries = [e for e in caught.entries(repo.root) if e["rule"] == "debug-statements"]
            self.assertEqual([(e["severity"], e["layer"]) for e in entries], [("warn", "push")])

    def test_pushing_the_base_branch_itself_is_not_judged_as_a_branch(self):
        # CI judges pull requests against their base. A push to the base itself, such
        # as the commit that adds the clerk, is not one, so the step leaves it alone.
        with TempRepo() as repo:
            _setup(repo)
            repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
            repo.write("app/pay.py", DEBUG)
            repo.git("add", "-A")
            repo.git("commit", "-q", "-m", "on main")
            code, out, err = _run(repo, "pre-push")
            self.assertEqual((code, out), (0, ""))
            self.assertIn("ci skipped: main is the base branch", err)

    def test_on_by_default_for_new_projects(self):
        with TempRepo() as repo:
            _run(repo, "init", "--agents", "claude")
            self.assertIn("ci", load(repo.root).section("team")["pre_push"])


class CiStepCoverageTests(unittest.TestCase):
    def test_a_fresh_report_refuses_untested_lines_and_ignores_a_stale_one(self):
        with TempRepo() as repo:
            _setup(repo, extra=_command("write_report.py"))
            _branch(repo, {"app/pay.py": CLEAN + "\n\nX = 1\n", "tests/test_pay.py": TEST})
            repo.write("coverage.xml", FULL)  # left over from an earlier run: not trusted
            code, out, _ = _run(repo, "pre-push")
            self.assertEqual(code, 1)
            self.assertIn("app/pay.py:1 [block] diff-coverage: 0% of changed lines", out)

    def test_a_command_that_writes_no_report_does_not_reuse_a_committed_one(self):
        with TempRepo() as repo:
            _setup(repo, extra=_command("-c pass"))
            _branch(repo, {"app/pay.py": CLEAN, "tests/test_pay.py": TEST, "coverage.xml": FULL})
            code, out, _ = _run(repo, "pre-push")
            self.assertEqual(code, 1)
            self.assertIn("[block] diff-coverage: `", out)
            self.assertIn("wrote no coverage report", out)

    def test_a_failing_command_refuses_the_push_with_its_output(self):
        with TempRepo() as repo:
            _setup(repo, extra=_command("-c \"import sys; print('3 tests failed'); sys.exit(4)\""))
            _branch(repo, {"app/pay.py": CLEAN, "tests/test_pay.py": TEST})
            code, out, _ = _run(repo, "pre-push")
            self.assertEqual(code, 1)
            self.assertIn("(exit 4)", out)
            self.assertIn("3 tests failed", out)

    def test_no_command_means_no_coverage_gate(self):
        with TempRepo() as repo:
            _setup(repo)
            _branch(repo, {"app/pay.py": CLEAN + "\n\nX = 1\n", "tests/test_pay.py": TEST})
            repo.write("coverage.xml", FULL.replace('hits="1"', 'hits="0"'))
            self.assertEqual(_run(repo, "pre-push")[0], 0)


if __name__ == "__main__":
    unittest.main()
