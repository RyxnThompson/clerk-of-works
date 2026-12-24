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
  - id: own-open
    languages: [python]
    severity: ERROR
    message: open $S
    patterns: [{pattern: open($X)}, {pattern-inside: "$S = ...\\n..."},
      {pattern-not-inside: "check($X)\\n..."}]
  - {id: own-text, languages: [regex], severity: ERROR, message: "t $1", pattern-regex: "zq (.*)"}
"""


@unittest.skipIf(shutil.which("semgrep") is None, "Semgrep is not installed")
class OldVersionTests(unittest.TestCase):
    """The scan of the old files judges as the scan of the new ones does."""

    def _repo(self, files: dict[str, str], runs: str = "") -> TempRepo:
        repo = self.enterContext(TempRepo())
        repo.stage("rules/own.yml", OWN_RULES)
        repo.stage(str(CONFIG_PATH), '[security]\nsemgrep_configs = ["rules/own.yml"]\n')
        for name, text in files.items():
            repo.stage(name, text)
        if runs:
            (repo.root / runs).chmod(0o755)
            repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "before")
        return repo

    def _scan(self, repo: TempRepo) -> list[str]:
        """The findings of the last commit."""
        changes = git.collect(repo.root, "base", "HEAD~1")
        return [f"{f.path}:{f.line}" for f in security.scan(load(repo.root), changes)]

    def _lines(self, before: dict[str, str], after: dict[str, str]) -> list[str]:
        repo = self._repo(before)
        for name, text in after.items():
            repo.stage(name, text)
        repo.git("commit", "-q", "-m", "after")
        return self._scan(repo)

    def test_a_comment_that_hid_a_flaw_is_taken_out(self):
        flaw = "x = eval(a)\n"
        for comment in ("# nosemgrep", "# nosemgrep: rules.own-eval", "# nosemgrep: own-eval"):
            with self.subTest(comment):
                self.assertEqual(
                    self._lines({"a.py": f"{comment}\n{flaw}"}, {"a.py": flaw}), ["a.py:1"]
                )

    def test_the_same_words_at_another_column_or_with_another_message(self):
        old = "s = 1\ncheck(a)\nopen(b); open(a)\n"
        self.assertEqual(
            self._lines({"a.py": old}, {"a.py": old.replace("k(a)", "k(b)")}), ["a.py:3"]
        )
        old = "s = 1\nz = 1\nopen(b)\n"
        self.assertEqual(
            self._lines({"a.py": old}, {"a.py": old.replace("s =", "t =")}), ["a.py:3"]
        )

    def test_a_line_taken_out_beside_an_old_flaw(self):
        old = "a = 1\nb = 1\nx = eval(b)\nc = 1\nd = 1\n"
        for gone in ("b = 1\n", "c = 1\n"):
            with self.subTest(gone):
                self.assertEqual(self._lines({"a.py": old}, {"a.py": old.replace(gone, "")}), [])

    def test_a_link_that_becomes_a_file(self):
        repo = self._repo({})
        (repo.root / "a.py").symlink_to("eval(real)")
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "link")
        (repo.root / "a.py").unlink()
        (repo.root / "a.py").write_text("eval(real)", encoding="utf-8")
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "file")
        self.assertEqual(self._scan(repo), ["a.py:1"])

    def test_an_old_flaw_in_an_executable_script(self):
        repo = self._repo({"tool": "#!/usr/bin/env python3\nx = eval(a)\n"}, runs="tool")
        (repo.root / "tool").write_text("#!/usr/bin/env python3\nx = eval(a)\nb = 1\n")
        repo.git("commit", "-q", "-a", "-m", "after")
        self.assertEqual(self._scan(repo), [])

    def test_an_old_flaw_in_a_working_folder_with_windows_line_ends(self):
        old = "# zq a\nb = 1\n"
        repo = self._repo({".gitattributes": "*.py text eol=crlf\n", "a.py": old})
        repo.stage("a.py", old + "c = 1\n")
        repo.git("commit", "-q", "-m", "after")
        (repo.root / "a.py").unlink()
        repo.git("checkout", "--", "a.py")
        self.assertIn(b"\r\n", (repo.root / "a.py").read_bytes())
        self.assertEqual(self._scan(repo), [])

    def test_no_script_the_scanner_passes_over_looks_clean(self):
        flaw = "x = eval(a)\n"
        starts = [
            "env python3",
            "python3\t-u",
            "env -S A=1 python3",
            "env -Spython3 -u",
            "python3.11",
        ]
        starts += ["env -i python3", "a/" * 200 + "python3"]
        files = {f"tool{n}": f"#!/usr/bin/{s}\n{flaw}" for n, s in enumerate(starts)}
        files["latin"] = "#!/usr/bin/python3\n# coding: latin-1\n# caf\xe9\n" + flaw
        repo = self._repo({})
        for name, text in files.items():
            (repo.root / name).write_bytes(text.encode("latin-1"))
            (repo.root / name).chmod(0o755)
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "after")
        found = security.scan(load(repo.root), git.collect(repo.root, "base", "HEAD~1"))
        read = {f.path for f in found if f.rule == "security-issue"}
        named = {f.path: f.severity for f in found if f.rule == "security-scan"}
        self.assertEqual(sorted([*read, *named]), sorted(files))  # each is one or the other
        self.assertEqual(
            named, {"tool1": "notice", "tool4": "notice", "tool6": "notice", "latin": "warn"}
        )

    def test_a_rule_for_some_folders_only(self):
        old = "a = 1\nrun(a)\n"
        files = {"src/a.py": old, "b.py": old}
        self.assertEqual(self._lines(files, {name: "a = 2\nrun(a)\n" for name in files}), [])


class TwoScansTests(unittest.TestCase):
    """What the clerk asks of the scanner and makes of its reports, with a stand-in."""

    def _scan(self, before: dict[str, bytes], after: dict[str, bytes | None], *reports):
        """The findings, and the files each scan was given. A report of None is a failed scan."""
        repo = self.enterContext(TempRepo())
        for files in (before, after):
            for name, data in files.items():
                if data is None:
                    (repo.root / name).unlink()
                else:
                    (repo.root / name).write_bytes(data)
            repo.git("add", "-A")
            repo.git("commit", "-q", "--allow-empty", "-m", "change")
        left, given = list(reports), []

        def run(cmd, **_):
            given.append(cmd[cmd.index("--") + 1 :])
            report = left.pop(0)
            text = "" if report is None else json.dumps(report)
            return subprocess.CompletedProcess(cmd, 2 if report is None else 0, text, "")

        changes = git.collect(repo.root, "base", "HEAD~1")
        return security.scan(load(repo.root), changes, run=run), given

    def test_only_files_with_a_flaw_to_settle_are_scanned_again(self):
        before = {"a.py": b"a\nb\n", "b.py": b"a\nb\n", "c.py": b"a\nb\n"}
        after = dict.fromkeys(before, b"c\nb\n")
        report = {"results": [_result("a.py", 1), _result("b.py", 2)]}
        for old, last in (
            ({"results": [_result("b.py", 2)]}, []),
            ({"results": []}, [("b.py", 2, "security-issue")]),
            (None, [("", 0, "security-scan")]),
        ):
            with self.subTest(old=old):
                found, given = self._scan(before, after, report, old)
                self.assertEqual(given, [["a.py", "b.py", "c.py"], ["b.py"]])
                places = [(f.path, f.line, f.rule) for f in found]
                self.assertEqual(places, [("a.py", 1, "security-issue"), *last])
        self.assertIn(
            "whether these flaws are new: b.py:2",
            self._scan(before, after, report, None)[0][1].message,
        )

    def test_only_the_second_scan_names_a_rule_file_in_full(self):
        repo = self.enterContext(TempRepo())
        repo.write("own.yml", "rules: []\n")
        repo.write(str(CONFIG_PATH), '[security]\nsemgrep_configs = ["own.yml", "p/x"]\n')
        config = load(repo.root)
        own = str((repo.root / "own.yml").resolve())
        for args, rules in (((), "own.yml"), ((False,), "own.yml"), ((True,), own)):
            with self.subTest(args):
                cmd = security.command(config, ["a.py"], *args)
                self.assertEqual(cmd[-6:], ["--config", rules, "--config", "p/x", "--", "a.py"])

    def test_each_old_flaw_answers_for_one(self):
        files = {"a.py": b"a\nb\n"}, {"a.py": b"c\nb\n"}
        one = _result("a.py", 2)
        self.assertEqual(
            self._scan(*files, {"results": [one, one]}, {"results": [one, one]})[0], []
        )
        [_] = self._scan(*files, {"results": [one, one]}, {"results": [one]})[0]
        [_] = self._scan(*files, {"results": [one]}, {"results": [one | {"check_id": "other"}]})[0]

    def test_which_files_are_given(self):
        png = b"\x89PNG\r\n\x1a\n\0" * 9
        before = {
            ".gitattributes": b"*.md binary\n", "old.png": png, "old.md": b"a\n" * 9,
            "cut.py": b"a\nb\n", "cut.yml": b"a\nb\n", "text.md": b"a\n", "gone.py": b"g\n",
        }  # fmt: skip
        after = {
            "old.png": None, "new.png": png, "old.md": None, "new.rst": b"a\n" * 9,
            "cut.py": b"a\n", "cut.yml": b"a\n", "text.md": b"a\nb\n", "gone.py": None,
        }  # fmt: skip
        found, [given] = self._scan(before, after, {"results": []})
        self.assertEqual((found, given), ([], ["cut.py", "cut.yml", "text.md"]))

    def test_the_lines_that_were_not_read(self):
        old = b"a\n" * 9

        def error(*lines: int, key: str = "spans") -> dict:
            spans = [{"start": {"line": n}, "end": {"line": n + 1}} for n in lines]
            more = {"spans": spans} if key == "spans" else {"type": ["PartialParsing", spans]}
            return {"message": "m", "path": "./a.py", **more}

        rewrite = "rewrite those lines in a way the scanner can parse"
        for name, new, errors, expected in (
            ("the line after is taken out", old[:-2], [error(7)], ("warn", 7, rewrite)),
            ("far from the edit", old[:-2], [error(2)], ("notice", 2, "")),
            ("the second is edited", old[:-2] + b"b\n", [error(2), error(8)], ("warn", 8, rewrite)),
            ("listed in its type", old[:-2] + b"b\n", [error(8, key="")], ("warn", 8, rewrite)),
            (
                "one has no lines",
                old + b"b\n",
                [error(2), error()],
                ("warn", 0, "run the scan again"),
            ),
        ):
            with self.subTest(name):
                report = {"results": [], "errors": errors}
                [f] = self._scan({"a.py": old}, {"a.py": new}, report)[0]
                self.assertEqual((f.severity, f.line), expected[:2])
                self.assertEqual(f.fix[: len(expected[2])], expected[2])

    def test_an_odd_report_is_no_crash_and_hides_nothing(self):
        files = {}, {"a.py": b"a\n"}
        [f] = self._scan(*files, {"results": [1]})[0]
        self.assertIn("its output was not a report", f.message)
        [f] = self._scan(*files, {"results": [_result("a.py", 1) | {"extra": None}]})[0]
        self.assertEqual((f.path, f.message), ("a.py", "sql-injection: "))
        [f] = self._scan(*files, {"results": [_result("/elsewhere/b.py", 1)]})[0]
        self.assertEqual(f.path, "/elsewhere/b.py")


if __name__ == "__main__":
    unittest.main()
