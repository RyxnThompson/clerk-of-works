"""In CI, a security scan that did not run or did not finish fails the job (#131)."""

import contextlib
import io
import itertools
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clerk_of_works import caught, cli, security
from clerk_of_works.config import CONFIG_PATH, load
from clerk_of_works.git import FileChange
from tests.helpers import TempRepo

FLAW = {
    "check_id": "a.b.sql-injection",
    "path": "app.py",
    "start": {"line": 1},
    "extra": {"message": "Untrusted input.", "severity": "WARNING"},
}
BASE = ("--base", "main")
MODES = (BASE, ("--worktree",), ("--all",))
FAILS_THE_JOB = ". This fails the job: in CI, a security scan has to run and finish"
LOCAL_RULES = (
    "if this network blocks semgrep.dev, keep rule files in the repository and list them in "
    "[security] semgrep_configs (with --base, the base branch's config is used)"
)
SEE_WHY = f"run semgrep directly in the job to see why; {LOCAL_RULES}"
NOT_FINISHED = "security analysis failed: it did not run or did not finish (Semgrep exit code {}): "
NO_STAND_IN = "Windows cannot start a script as the scanner"


def _prints(report: object, code: int = 0) -> str:
    text = report if isinstance(report, str) else json.dumps(report)
    return f"#!/bin/sh\necho '{text}'\nexit {code}\n"


CLEAN = _prints({"results": [], "errors": []})


def _ci(value: str | None, name: str = "CI"):
    """The environment with ``name`` as the only CI variable, or with none."""
    env = {k: v for k, v in os.environ.items() if k not in caught.CI_VARIABLES}
    return mock.patch.dict(os.environ, env | ({name: value} if value else {}), clear=True)


@contextlib.contextmanager
def _scanner(script: str | None):
    """A PATH that holds git and, unless ``script`` is None, this stand-in for Semgrep."""
    with tempfile.TemporaryDirectory() as tools:
        if script is not None:
            fake = Path(tools, "semgrep.bat" if os.name == "nt" else "semgrep")
            fake.write_text(script, encoding="utf-8")
            fake.chmod(0o755)
        folders = [tools, os.path.dirname(shutil.which("git"))]
        if script is None and shutil.which("semgrep", path=folders[1]):
            raise unittest.SkipTest("Semgrep is installed beside git, so it cannot be hidden")
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join(folders)}):
            yield


def _clerk(root: Path, *args: str) -> tuple[int, list[str]]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main(["-C", str(root), *args])
    return code, out.getvalue().splitlines()


class ScanInCITests(unittest.TestCase):
    """`clerk scan` on a branch that adds app.py, with a stand-in scanner."""

    def _repo(self, config: str = "", path: str = "app.py", commit: bool = True) -> TempRepo:
        """``config`` is on main; ``path`` is added on a branch, committed or only staged."""
        repo = self.enterContext(TempRepo())
        if config:
            repo.stage(str(CONFIG_PATH), config)
            repo.git("commit", "-q", "-m", "config")
        repo.git("checkout", "-q", "-b", "feature")
        repo.stage(path, "x = 1\n")
        if commit:
            repo.git("commit", "-q", "-m", "change")
        return repo

    def _scan(self, repo: TempRepo, script: str | None, mode=BASE, ci: str | None = "true"):
        with _scanner(script), _ci(ci):
            return _clerk(repo.root, "scan", *mode)

    def _assert_fails_only_in_ci(self, says: str, *scripts: str | None, config: str = "") -> None:
        """Each script ends in the finding that ``says`` so: a block in CI, a warning elsewhere."""
        places = (("true", (1, "[block]")), (None, (0, "[warn]")))
        for mode in MODES:
            repo = self._repo(config, commit=mode == BASE)
            for script, (ci, expected) in itertools.product(scripts, places):
                with self.subTest(script=script, mode=mode, ci=ci):
                    code, [line] = self._scan(repo, script, mode, ci)
                    level, message = line.split(" security-scan: ")
                    self.assertEqual((code, level), expected, line)
                    self.assertEqual(message[: len(says)], says)

    def test_a_missing_scanner(self):
        self._assert_fails_only_in_ci("Semgrep is not installed", None)

    def test_a_scanner_that_cannot_start(self):
        says = "security analysis failed: Semgrep could not be started: "
        self._assert_fails_only_in_ci(says, "#!/no/such/interpreter\n")

    @unittest.skipIf(os.name == "nt", NO_STAND_IN)
    def test_a_scanner_that_times_out(self):
        slow = "#!/bin/sh\nexec /bin/sleep 30\n"  # by its path: only git's folder is on the PATH
        says = "security analysis timed out"
        self._assert_fails_only_in_ci(says, slow, config="[security]\ntimeout = 1\n")

    @unittest.skipIf(os.name == "nt", NO_STAND_IN)
    def test_a_scanner_that_exits_with_an_error_or_prints_no_report(self):
        self._assert_fails_only_in_ci(
            NOT_FINISHED.split("(")[0],
            _prints("", 1),
            _prints("", 2),
            _prints({"results": [], "errors": []}, 7),
            "#!/bin/sh\nkill -9 $$\n",
            _prints(""),
            _prints("not a report"),
            _prints({"errors": []}),
            _prints({"results": {}}),
        )

    @unittest.skipIf(os.name == "nt", NO_STAND_IN)
    def test_a_finding_returned_before_the_failure_is_kept(self):
        code, lines = self._scan(self._repo(), _prints({"results": [FLAW]}, 2))
        self.assertEqual(code, 1)
        self.assertEqual(
            [line.split(" | fix: ")[0] for line in lines],
            [
                "app.py:1 [warn] security-issue: sql-injection: Untrusted input.",
                f"[block] security-scan: {NOT_FINISHED.format(2)}no reason given{FAILS_THE_JOB}",
            ],
        )

    def test_nothing_on_the_branch_turns_it_off(self):
        off = (
            '[checks]\nsecurity-scan = "off"\nsecurity-issue = "off"\n'
            'fail_on = "block"\nci_fail_on = "block"\n[security]\nsemgrep_configs = []\n'
        )
        for config in ("", off):  # on main too: no setting there does either
            repo = self._repo(config)
            repo.stage(str(CONFIG_PATH), off + "timeout = 5\n")
            repo.stage(".semgrepignore", "*\n")
            message = "Turn it off\n\nClerk-Accepted: security-scan"
            repo.git("commit", "-q", "-m", message)
            for mode in (BASE, ("--all",)):
                with self.subTest(config=config, mode=mode):
                    code, [line] = self._scan(repo, None, mode)
                    self.assertEqual((code, line[:24]), (1, "[block] security-scan: S"))

    def test_every_ci_platform_counts(self):
        repo = self._repo()
        for name in caught.CI_VARIABLES:
            with self.subTest(name), _scanner(None), _ci("1", name):
                self.assertEqual(_clerk(repo.root, "scan", *BASE)[0], 1)

    @unittest.skipIf(os.name == "nt", NO_STAND_IN)
    def test_a_scan_that_finished_passes(self):
        clean = "clerk: no security issues found in the changed code"
        for path in ("app.py", "notes.md"):
            for mode in MODES:
                with self.subTest(path=path, mode=mode):
                    repo = self._repo(path=path, commit=mode == BASE)
                    self.assertEqual(self._scan(repo, CLEAN, mode), (0, [clean]))

    @unittest.skipIf(os.name == "nt", NO_STAND_IN)
    def test_a_scan_that_finished_and_lists_errors_still_only_warns(self):
        script = _prints({"results": [], "errors": [{"message": "cannot parse x.py"}]})
        expected = (
            "[warn] security-scan: security analysis could not fully run: cannot parse x.py"
            " | fix: check network access to semgrep.dev, or use local rule files"
        )
        repo = self._repo()
        for ci in ("true", None):
            with self.subTest(ci=ci):
                self.assertEqual(self._scan(repo, script, ci=ci), (0, [expected]))

    def test_nothing_to_scan_passes_in_ci_without_a_scanner(self):
        empty, deleted, renamed = self._repo(), self._repo(), self._repo()
        for repo in (empty, deleted, renamed):
            repo.git("reset", "-q", "--hard", "main")
        deleted.git("rm", "-q", "README.md")
        deleted.git("commit", "-q", "-m", "delete")
        renamed.git("mv", "README.md", "ABOUT.md")
        renamed.git("commit", "-q", "-m", "rename")
        clean = "clerk: no security issues found in the changed code"
        for name, repo, mode in (
            ("no commits", empty, BASE),
            ("clean worktree", empty, ("--worktree",)),
            ("only a deletion", deleted, BASE),
            ("only a rename", renamed, BASE),
        ):
            with self.subTest(name):
                self.assertEqual(self._scan(repo, None, mode), (0, [clean]))
                code, [line] = self._scan(repo, None, mode, ci=None)
                self.assertEqual(code, 0)
                self.assertIn("[warn] security-scan: Semgrep is not installed", line)

    def test_a_docs_only_change_needs_the_scanner(self):
        code, [line] = self._scan(self._repo(path="notes.md"), None)
        self.assertEqual((code, line[:24]), (1, "[block] security-scan: S"))

    def test_the_push_hook_still_only_warns_where_ci_is_set(self):
        repo = self._repo('[team]\npre_push = ["scan"]\n')
        with _scanner(None), _ci("true"), mock.patch("sys.stdin", io.StringIO("")):
            code, [line] = _clerk(repo.root, "pre-push")
        self.assertEqual(code, 0)
        self.assertIn("[warn] security-scan: Semgrep is not installed", line)


class MessageTests(unittest.TestCase):
    """What each finding says, where a scan is required and where it is not."""

    def setUp(self):
        repo = self.enterContext(TempRepo())
        repo.write("app.py", "x = 1\n")
        self.config = load(repo.root)
        self.change = [FileChange("app.py", added=[(1, "x = 1")])]

    def _assert_says(self, run, message: str, fix: str, fix_in_ci: str) -> None:
        for required, expected in (
            (True, ("security-scan", "block", message + FAILS_THE_JOB, fix_in_ci)),
            (False, ("security-scan", "warn", message, fix)),
        ):
            with self.subTest(required=required):
                args = {"run": run} if run else {}
                [f] = security.scan(self.config, self.change, required=required, **args)
                self.assertEqual((f.rule, f.severity, f.message, f.fix), expected)

    def test_missing(self):
        with mock.patch("shutil.which", return_value=None):
            self._assert_says(
                None,
                "Semgrep is not installed, so no security analysis ran",
                "pip install semgrep (or pipx install semgrep), or run CodeQL in CI",
                "add `pip install semgrep` to the job, before `clerk scan`",
            )

    def test_cannot_start(self):
        self._assert_says(
            mock.Mock(side_effect=OSError(8, "Exec format error")),
            "security analysis failed: Semgrep could not be started: [Errno 8] Exec format error",
            "run `semgrep --version` to see why, then reinstall it, or run CodeQL in CI",
            "run `semgrep --version` in the job to see why, then reinstall it",
        )

    def test_timed_out(self):
        self._assert_says(
            mock.Mock(side_effect=subprocess.TimeoutExpired("semgrep", 1)),
            "security analysis timed out",
            "raise [security] timeout",
            f"raise [security] timeout; {LOCAL_RULES}",
        )

    def test_exited_with_an_error(self):
        self._assert_says(
            mock.Mock(return_value=subprocess.CompletedProcess([], 2, stdout="", stderr="")),
            f"{NOT_FINISHED.format(2)}no output",
            "run semgrep directly to see why; if it cannot reach semgrep.dev, use local rule files",
            SEE_WHY,
        )


if __name__ == "__main__":
    unittest.main()
