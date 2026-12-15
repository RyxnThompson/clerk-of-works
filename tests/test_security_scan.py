import json
import shutil
import subprocess
import unittest
from unittest import mock

from clerk_of_works import security
from clerk_of_works.config import CONFIG_PATH, load
from clerk_of_works.git import FileChange
from tests.helpers import TempRepo

RULES = """rules:
  - id: shell-injection
    languages: [python]
    severity: ERROR
    message: shell=True lets input become commands.
    pattern: subprocess.run(..., shell=True, ...)
"""


def _result(path: str, line: int, severity: str = "ERROR", rule: str = "x.y.sql-injection"):
    return {
        "check_id": rule,
        "path": path,
        "start": {"line": line},
        "extra": {"message": "Untrusted   input in a query.", "severity": severity},
    }


def _fake(output: dict | str, code: int = 1):
    text = output if isinstance(output, str) else json.dumps(output)

    def run(cmd, **kwargs):
        run.cmd = cmd
        return subprocess.CompletedProcess(cmd, code, stdout=text, stderr="boom")

    return run


class ParseTests(unittest.TestCase):
    def setUp(self):
        self._repo = TempRepo()
        root = self._repo.__enter__().root
        (root / "app.py").write_text("a\nb\nc\n")
        self.config = load(root)
        self.change = [FileChange("app.py", added=[(2, "b")])]

    def tearDown(self):
        self._repo.__exit__(None, None, None)

    def test_reports_only_added_lines_and_maps_severity(self):
        run = _fake(
            {
                "results": [
                    _result("app.py", 2),
                    _result("app.py", 3),
                    _result("app.py", 2, "INFO", "a.b.weak"),
                ]
            }
        )
        findings = security.scan(self.config, self.change, run=run)
        self.assertEqual([(f.line, f.severity) for f in findings], [(2, "block"), (2, "warn")])
        self.assertEqual(findings[0].message, "sql-injection: Untrusted input in a query.")
        self.assertIn("--metrics=off", run.cmd)
        self.assertEqual(run.cmd[-1], "app.py")

    def test_audit_scans_everything(self):
        run = _fake({"results": [_result("app.py", 3)]})
        findings = security.scan(self.config, [], audit=True, run=run)
        self.assertEqual([f.line for f in findings], [3])
        self.assertEqual(run.cmd[-1], ".")

    def test_rule_errors_are_reported_not_silent(self):
        run = _fake(
            {"results": [], "errors": [{"message": "Failed to download config from semgrep.dev"}]}
        )
        [finding] = security.scan(self.config, self.change, run=run)
        self.assertEqual((finding.rule, finding.severity), ("security-scan", "warn"))
        self.assertIn("semgrep.dev", finding.message)

    def test_garbage_output_and_timeouts_are_reported(self):
        [garbled] = security.scan(self.config, self.change, run=_fake("not json"))
        self.assertIn("failed", garbled.message)

        def slow(cmd, **kwargs):
            raise subprocess.TimeoutExpired(cmd, 1)

        [timeout] = security.scan(self.config, self.change, run=slow)
        self.assertIn("timed out", timeout.message)

    def test_missing_semgrep_is_a_visible_warning(self):
        with mock.patch("shutil.which", return_value=None):
            [finding] = security.scan(self.config, self.change)
        self.assertEqual(finding.rule, "security-scan")
        self.assertIn("not installed", finding.message)

    def test_nothing_to_scan(self):
        self.assertEqual(security.scan(self.config, [], run=_fake({})), [])

    def test_severity_can_be_lowered(self):
        with TempRepo() as repo:
            repo.write("app.py", "a\nb\n")
            repo.write(str(CONFIG_PATH), '[checks]\nsecurity-issue = "warn"\n')
            run = _fake({"results": [_result("app.py", 2)]})
            [finding] = security.scan(load(repo.root), self.change, run=run)
            self.assertEqual(finding.severity, "warn")


@unittest.skipIf(shutil.which("semgrep") is None, "Semgrep is not installed")
class RealSemgrepTests(unittest.TestCase):
    def test_new_flaw_reported_old_one_left_for_audits(self):
        with TempRepo() as repo:
            repo.write(".clerk/semgrep/rules.yml", RULES)
            repo.write(
                str(CONFIG_PATH), '[security]\nsemgrep_configs = [".clerk/semgrep/rules.yml"]\n'
            )
            old = "import subprocess\n\ndef old(c):\n    subprocess.run(c, shell=True)\n"
            new = old + "\ndef new(c):\n    subprocess.run('ls ' + c, shell=True)\n"
            repo.write("app.py", new)
            change = [
                FileChange("app.py", added=[(6, "def new(c):"), (7, "    subprocess.run(...)")])
            ]
            findings = security.scan(load(repo.root), change)
            self.assertEqual([(f.line, f.severity) for f in findings], [(7, "block")])


if __name__ == "__main__":
    unittest.main()
