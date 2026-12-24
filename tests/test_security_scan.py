import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clerk_of_works import caught, git, security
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


def _fake(output: dict | str, code: int = 0, stderr: str = "boom"):
    text = output if isinstance(output, str) else json.dumps(output)

    def run(cmd, **kwargs):
        run.cmd = cmd
        return subprocess.CompletedProcess(cmd, code, stdout=text, stderr=stderr)

    return run


class ParseTests(unittest.TestCase):
    def setUp(self):
        repo = self.enterContext(TempRepo())
        (repo.root / "app.py").write_text("a\nb\nc\n")
        self.config = load(repo.root)
        self.change = [FileChange("app.py", added=[(2, "b")])]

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


NOT_FINISHED = (
    "security analysis failed: it did not run or did not finish (Semgrep exit code {}): {}"
)


class DidNotRunTests(unittest.TestCase):
    """A scan that did not run, or did not finish, never looks clean."""

    def setUp(self):
        repo = self.enterContext(TempRepo())
        (repo.root / "app.py").write_text("a\nb\nc\n")
        self.config = load(repo.root)
        self.change = [FileChange("app.py", added=[(2, "b")])]

    def _scan(self, output: dict | str, code: int = 0, stderr: str = "", audit: bool = False):
        run = _fake(output, code, stderr)
        findings = security.scan(self.config, self.change, audit=audit, run=run)
        return [(f.rule, f.severity, f.message) for f in findings]

    def _assert_not_finished(self, found: list, code: int, reason: str) -> None:
        self.assertEqual(found, [("security-scan", "warn", NOT_FINISHED.format(code, reason))])

    def test_a_non_zero_exit_is_reported_with_its_code_and_reason(self):
        no_rules = {"results": [], "errors": [{"message": "no such\n  config"}, {"message": "b"}]}
        for output, stderr, reason in (
            ("", "", "no output"),
            ("", "Traceback\ncannot load rules\n\n", "cannot load rules"),
            (no_rules, "boom", "no such config"),
            ({"errors": [{"message": "bad flag"}]}, "boom", "bad flag"),
            ({"results": [], "errors": []}, "", "no reason given"),
        ):
            for audit in (False, True):
                with self.subTest(output=output, stderr=stderr, audit=audit):
                    self._assert_not_finished(self._scan(output, 7, stderr, audit), 7, reason)

    def test_a_non_zero_exit_keeps_the_findings_it_returned(self):
        found = self._scan({"results": [_result("app.py", 2)]}, 2, "stopped early")
        self.assertEqual(
            found,
            [
                ("security-issue", "block", "sql-injection: Untrusted input in a query."),
                ("security-scan", "warn", NOT_FINISHED.format(2, "stopped early")),
            ],
        )

    def test_output_that_is_not_a_report_is_reported_whatever_the_exit_code(self):
        unread = "its output was not a report"
        cut_off = json.dumps({"results": [_result("app.py", 2)]})[:-9]
        for output, reason in (
            ("", "no output"),
            (" \n", "no output"),
            ("null", unread),
            ("[]", unread),
            ("{}", unread),
            ('{"results": null}', unread),
            ('{"results": {}}', unread),
            (cut_off, unread),
            ("[" * 200_000, unread),
        ):
            for code in (0, 1):
                with self.subTest(output=output[:40], code=code):
                    self._assert_not_finished(self._scan(output, code), code, reason)

    def test_errors_beside_results_are_reported(self):
        for errors, reason in (
            ([{"message": "rule x timed out"}], "rule x timed out"),
            (["plain text"], "plain text"),
            ([None], "None"),
            ([{"message": "  "}], "no reason given"),
            ({"code": 2}, "{'code': 2}"),
        ):
            with self.subTest(errors=errors):
                found = self._scan({"results": [_result("app.py", 2)], "errors": errors})
                self.assertEqual([rule for rule, *_ in found], ["security-issue", "security-scan"])
                expected = f"security analysis could not fully run: {reason}"
                self.assertEqual(found[1][1:], ("warn", expected))

    def test_the_reason_is_one_short_line_that_shows_no_password(self):
        self._assert_not_finished(self._scan("", 7, "a\tb  " + "x" * 500), 7, "a b " + "x" * 156)
        # Masked before it is cut: a cut through the user part would hide it from the mask.
        address = "https://user:" + "p" * 200 + "@proxy.example"
        self._assert_not_finished(self._scan("", 7, address), 7, "https://***@proxy.example")

    def test_a_scanner_that_cannot_start_is_reported_not_a_crash(self):
        for error, reason in (
            (FileNotFoundError(2, "No such file"), "[Errno 2] No such file"),
            (PermissionError(13, "Permission denied"), "[Errno 13] Permission denied"),
            (OSError(8, "Exec format error"), "[Errno 8] Exec format error"),
            (OSError(), "OSError"),
        ):
            with self.subTest(error=error):
                run = mock.Mock(side_effect=error)
                [finding] = security.scan(self.config, self.change, run=run)
                self.assertEqual((finding.rule, finding.severity), ("security-scan", "warn"))
                expected = f"security analysis failed: Semgrep could not be started: {reason}"
                self.assertEqual(finding.message, expected)

    def test_a_scan_that_finished_with_no_results_is_clean(self):
        for output in ({"results": []}, {"results": [], "errors": []}):
            for stderr in ("", "a note"):
                with self.subTest(output=output, stderr=stderr):
                    self.assertEqual(self._scan(output, 0, stderr), [])


class CommandLineTests(unittest.TestCase):
    """The real `clerk scan` outside CI, with a stand-in scanner first on the PATH."""

    def _scan(self, script: str) -> subprocess.CompletedProcess[str]:
        with TempRepo() as repo, tempfile.TemporaryDirectory() as tools:
            repo.stage("app.py", "x = 1\n")
            fake = Path(tools, "semgrep.bat" if os.name == "nt" else "semgrep")
            fake.write_text(script, encoding="utf-8")
            fake.chmod(0o755)
            # Only git's folder beside it, so no real Semgrep is found instead.
            path = os.pathsep.join([tools, os.path.dirname(shutil.which("git"))])
            env = {k: v for k, v in os.environ.items() if k not in caught.CI_VARIABLES}
            return subprocess.run(
                [sys.executable, "-m", "clerk_of_works", "scan", "--worktree"],
                cwd=repo.root,
                env={**env, "PATH": path},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
            )

    def _assert_warned(self, script: str, start: str) -> None:
        proc = self._scan(script)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(proc.stdout.splitlines()), 1, proc.stdout)
        expected = f"[warn] security-scan: security analysis failed: {start}"
        self.assertEqual(proc.stdout[: len(expected)], expected)

    def test_a_scanner_that_cannot_start(self):
        # Windows cannot start a .bat by the name `semgrep`; elsewhere the interpreter is missing.
        self._assert_warned("#!/no/such/interpreter\n", "Semgrep could not be started: ")

    @unittest.skipIf(os.name == "nt", "Windows cannot start a script as the scanner")
    def test_a_scanner_that_fails_or_prints_bytes_that_are_not_utf_8(self):
        failed = "it did not run or did not finish (Semgrep exit code {}): {} | fix: "
        for body, start in (
            ("exit 7", failed.format(7, "no output")),
            ("printf 'bad \\377 byte' >&2; exit 7", failed.format(7, r"bad \xff byte")),
            (
                """printf '{"results": [], "x": "\\377"}'""",
                failed.format(0, "its output was not a report"),
            ),
        ):
            with self.subTest(body):
                self._assert_warned(f"#!/bin/sh\n{body}\n", start)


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

    def test_rules_that_cannot_be_loaded_are_reported(self):
        with TempRepo() as repo:
            repo.write(str(CONFIG_PATH), '[security]\nsemgrep_configs = ["missing.yml"]\n')
            repo.write("app.py", "x = 1\n")
            change = [FileChange("app.py", added=[(1, "x = 1")])]
            [finding] = security.scan(load(repo.root), change)
            self.assertEqual((finding.rule, finding.severity), ("security-scan", "warn"))
            self.assertIn("(Semgrep exit code 7): ", finding.message)
            self.assertIn("missing.yml", finding.message)


OWN_RULES = """rules:
  - {id: own-eval, languages: [python], severity: ERROR, message: e, pattern: eval(...)}
  - {id: own-src, languages: [python], severity: ERROR, message: s, pattern: run(...),
     paths: {include: ["/src/*.py"]}}
"""


@unittest.skipIf(shutil.which("semgrep") is None, "Semgrep is not installed")
class OldVersionTests(unittest.TestCase):
    """The scan of the old files judges as the scan of the new ones does."""

    def _lines(self, before: dict[str, str], after: dict[str, str]) -> list[str]:
        repo = self.enterContext(TempRepo())
        repo.stage("rules/own.yml", OWN_RULES)
        repo.stage(str(CONFIG_PATH), '[security]\nsemgrep_configs = ["rules/own.yml"]\n')
        for files, message in ((before, "before"), (after, "after")):
            for name, text in files.items():
                repo.stage(name, text)
            repo.git("commit", "-q", "-m", message)
        changes = git.collect(repo.root, "base", "HEAD~1")
        return [f"{f.path}:{f.line}" for f in security.scan(load(repo.root), changes)]

    def test_a_comment_that_hid_a_flaw_is_taken_out(self):
        flaw = "x = eval(a)\n"
        for comment in ("# nosemgrep", "# nosemgrep: rules.own-eval", "# nosemgrep: own-eval"):
            with self.subTest(comment):
                self.assertEqual(
                    self._lines({"a.py": f"{comment}\n{flaw}"}, {"a.py": flaw}), ["a.py:1"]
                )

    def test_a_rule_for_some_folders_only(self):
        old = "a = 1\nrun(a)\n"
        files = {"src/a.py": old, "b.py": old}
        self.assertEqual(self._lines(files, {name: "a = 2\nrun(a)\n" for name in files}), [])


if __name__ == "__main__":
    unittest.main()
