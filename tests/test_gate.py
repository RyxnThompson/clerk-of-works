import contextlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from clerk_of_works import gate, hooks, team
from clerk_of_works.config import load
from tests.helpers import TempRepo

PY = sys.executable


def _kill_quietly(pid: int) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGKILL)


def _is_gone(pid: int) -> bool:
    """True when the process is dead or a zombie."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    proc_stat = Path(f"/proc/{pid}/stat")
    if proc_stat.exists():
        try:
            return proc_stat.read_text().split(") ", 1)[1].startswith("Z")
        except (IndexError, OSError):
            pass
    try:
        ps = subprocess.run(
            ["ps", "-o", "stat=", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=2,
        )
        return ps.stdout.strip().startswith("Z")
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass
    return False


def _config(repo: TempRepo, commands: list[str]) -> None:
    listed = ", ".join(json.dumps(c) for c in commands)
    repo.write(".clerk/config.toml", f"[team]\ngate_commands = [{listed}]\n")


def _commit(repo: TempRepo, rel: str, text: str, message: str) -> None:
    repo.write(rel, text)
    repo.git("add", rel)
    repo.git("commit", "-q", "-m", message)


class MergeGateTests(unittest.TestCase):
    def test_passes_when_merged_result_is_green(self):
        with TempRepo() as repo:
            _config(repo, [f"{PY} -c pass"])
            repo.git("checkout", "-q", "-b", "feature")
            _commit(repo, "app.py", "x = 1\n", "feature")
            self.assertEqual(gate.run(repo.root, load(repo.root)), [])

    def test_catches_clash_that_each_branch_passes_alone(self):
        with TempRepo() as repo:
            _commit(repo, "lib.py", "def greet():\n    return 'hi'\n", "lib")
            # Double quotes work in both sh and Windows cmd.exe.
            _config(repo, [f'"{PY}" -c "import app"'])
            repo.git("checkout", "-q", "-b", "feature")
            _commit(repo, "app.py", "from lib import greet\n", "use greet")
            repo.git("checkout", "-q", "main")
            _commit(repo, "lib.py", "def welcome():\n    return 'hi'\n", "rename")
            repo.git("checkout", "-q", "feature")
            findings = gate.run(repo.root, load(repo.root))
            self.assertEqual([f.rule for f in findings], ["merge-gate"])
            self.assertEqual(findings[0].severity, "block")
            self.assertIn("ImportError: cannot import name 'greet' from 'lib'", findings[0].message)
            self.assertIn("fails once merged with main (exit 1): ImportError:", findings[0].message)

    def test_reports_conflicting_files(self):
        with TempRepo() as repo:
            _config(repo, [f"{PY} -c pass"])
            repo.git("checkout", "-q", "-b", "feature")
            _commit(repo, "README.md", "# feature\n", "feature")
            repo.git("checkout", "-q", "main")
            _commit(repo, "README.md", "# main\n", "main")
            repo.git("checkout", "-q", "feature")
            findings = gate.run(repo.root, load(repo.root))
            self.assertEqual([(f.path, f.severity) for f in findings], [("README.md", "block")])

    def test_cleans_up_its_worktree(self):
        with TempRepo() as repo:
            _config(repo, [f"{PY} -c 'raise SystemExit(1)'"])
            repo.git("checkout", "-q", "-b", "feature")
            gate.run(repo.root, load(repo.root))
            self.assertEqual(len(repo.git("worktree", "list").splitlines()), 1)

    def test_warns_without_test_command(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "feature")
            findings = gate.run(repo.root, load(repo.root))
            self.assertEqual([f.severity for f in findings], ["warn"])


PYTEST_ASSERT = """\
============================= test session starts ==============================
collected 1 item

tests/test_x.py F                                                        [100%]

=================================== FAILURES ===================================
____________________________________ test_a ____________________________________

    def test_a():
>       assert 1 == 2
E       assert 1 == 2

tests/test_x.py:2: AssertionError
=========================== short test summary info ============================
FAILED tests/test_x.py::test_a - assert 1 == 2
============================== 1 failed in 0.03s ===============================
"""

PYTEST_COLLECT = """\
============================= test session starts ==============================
collected 0 items / 1 error

==================================== ERRORS ====================================
________________________ ERROR collecting tests/test_x.py ______________________
ImportError while importing test module 'tests/test_x.py'.
tests/test_x.py:1: in <module>
    import nope
E   ModuleNotFoundError: No module named 'nope'
=========================== short test summary info ============================
ERROR tests/test_x.py
!!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
=============================== 1 error in 0.05s ===============================
"""

PYTEST_NO_ERROR_WORD = """\
============================= test session starts ==============================
collected 1 item

tests/test_x.py F                                                        [100%]

=========================== short test summary info ============================
FAILED tests/test_x.py::test_a - assert 1 == 2
============================== 1 failed in 0.03s ===============================
"""


def _print_file(name: str) -> str:
    """A command that prints a tracked file and fails; the same on POSIX and Windows."""
    code = f"import sys; sys.stdout.write(open('{name}').read()); sys.exit(1)"
    return f'"{PY}" -c "{code}"'


def _unix(text: str) -> str:
    return text.replace("\r\n", "\n")


def _run(stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess("cmd", 1, stdout, stderr)


class ErrorLineTests(unittest.TestCase):
    def test_pytest_assertion_failure_names_the_failing_assertion_line(self):
        self.assertEqual(gate.error_line(_run(PYTEST_ASSERT)), "tests/test_x.py:2: AssertionError")

    def test_pytest_collection_error_skips_the_banners(self):
        self.assertEqual(
            gate.error_line(_run(PYTEST_COLLECT)),
            "collected 0 items / 1 error",
        )

    def test_falls_back_to_the_last_line_when_none_says_error(self):
        self.assertEqual(
            gate.error_line(_run(PYTEST_NO_ERROR_WORD)),
            "============================== 1 failed in 0.03s ===============================",
        )

    def test_python_traceback_names_the_exception_not_the_header(self):
        trace = "Traceback (most recent call last):\n  File \"a.py\", line 1\nKeyError: 'x'\n"
        self.assertEqual(gate.error_line(_run(stderr=trace)), "KeyError: 'x'")

    def test_uv_version_mismatch_line(self):
        out = "warning: noise\nerror: Required uv version `>=0.13.14` does not match\n"
        want = "error: Required uv version `>=0.13.14` does not match"
        self.assertEqual(gate.error_line(_run(stderr=out)), want)

    def test_limits_the_length(self):
        line = gate.error_line(_run(stderr="error: " + "z" * 500))
        self.assertEqual(len(line), gate.FIRST_LINE_CHARS)

    def test_windows_line_endings_give_the_same_line(self):
        crlf = PYTEST_ASSERT.replace("\n", "\r\n")
        self.assertEqual(gate.error_line(_run(crlf)), "tests/test_x.py:2: AssertionError")
        self.assertEqual(
            gate.error_line(_run(stderr="warning: x\r\nerror: bad tool\r\n")), "error: bad tool"
        )

    def test_no_output(self):
        self.assertEqual(gate.error_line(_run()), "no output")


FIX = (
    "If this is a set-up problem (for example a wrong tool version), fix the environment; "
    "otherwise another change probably clashes: rebase and run it locally."
)


class FailureMessageTests(unittest.TestCase):
    """A failing gate command is a block that shows the command's own error line."""

    def _failing(self, stderr_code: str) -> str:
        return f'"{PY}" -c "{stderr_code}; sys.exit(2)"'

    def _feature_branch(self, repo: TempRepo) -> list:
        repo.git("checkout", "-q", "-b", "feature")
        _commit(repo, "app.py", "x = 1\n", "feature")
        return gate.run(repo.root, load(repo.root))

    def test_message_names_the_command_the_exit_code_and_the_error_line(self):
        with TempRepo() as repo:
            line = "error: Required uv version 0.13.14 does not match the running version 0.9.0"
            command = self._failing(f"import sys; sys.stderr.write('{line}\\n')")
            _config(repo, [command])
            findings = self._feature_branch(repo)
            self.assertEqual([(f.rule, f.severity) for f in findings], [("merge-gate", "block")])
            self.assertEqual(
                findings[0].message, f"`{command}` fails once merged with main (exit 2): {line}"
            )
            self.assertEqual(findings[0].fix, FIX)

    def test_pytest_output_is_summarised_by_its_error_line(self):
        crlf = PYTEST_ASSERT.replace("\n", "\r\n")
        for name, text in (("unix", PYTEST_ASSERT), ("windows", crlf)):
            with self.subTest(name), TempRepo() as repo:
                _commit(repo, "out.txt", text, "recorded pytest output")
                command = _print_file("out.txt")
                _config(repo, [command])
                findings = self._feature_branch(repo)
                self.assertEqual(
                    _unix(findings[0].message),
                    f"`{command}` fails once merged with main (exit 1): "
                    "tests/test_x.py:2: AssertionError",
                )

    def test_command_that_cannot_start_is_a_block_naming_it(self):
        with TempRepo() as repo:
            _config(repo, ["clerk-no-such-tool-239 --version"])
            findings = self._feature_branch(repo)
            self.assertEqual([f.severity for f in findings], ["block"])
            self.assertIn("clerk-no-such-tool-239", findings[0].message)
            self.assertIn("fails once merged with main", findings[0].message)

    def test_non_utf8_output_is_reported_without_crashing(self):
        with TempRepo() as repo:
            code = "import sys; sys.stderr.buffer.write(b'\\xff\\xfe bad bytes\\n')"
            _config(repo, [self._failing(code)])
            findings = self._feature_branch(repo)
            self.assertEqual([f.severity for f in findings], ["block"])
            self.assertTrue(findings[0].message.endswith("bad bytes"))

    def test_guard_timeout_is_still_reported_as_a_timeout(self):
        # Guard: passes on main too.
        with TempRepo() as repo:
            listed = json.dumps(f'"{PY}" -c "import time; time.sleep(60)"')
            config = f"[team]\ngate_commands = [{listed}]\ngate_timeout = 1\n"
            repo.write(".clerk/config.toml", config)
            findings = self._feature_branch(repo)
            self.assertEqual([f.severity for f in findings], ["block"])
            self.assertIn("took over", findings[0].message)


class RunInGroupTests(unittest.TestCase):
    def _assert_gone(self, pid: int, timeout: float = 5.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if _is_gone(pid):
                return
            time.sleep(0.05)
        self.fail(f"process {pid} still running")

    def test_returns_completed_process_on_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = gate.run_in_group("echo hello", Path(tmp), dict(os.environ), timeout=10)
            self.assertEqual(result.returncode, 0)
            self.assertIn("hello", result.stdout)

    @unittest.skipIf(sys.platform == "win32", "process group test requires POSIX")
    @patch.object(gate, "KILL_WAIT", 0.5)
    def test_kills_child_processes_on_timeout(self):
        """Child processes in the group are killed, not just the shell."""
        with tempfile.TemporaryDirectory() as tmp:
            pid_file = os.path.join(tmp, "child.pid")
            command = f"sleep 300 & echo $! > {pid_file}; wait"
            with self.assertRaises(subprocess.TimeoutExpired):
                gate.run_in_group(command, Path(tmp), dict(os.environ), timeout=0.5)
            self.assertTrue(os.path.exists(pid_file), "child PID file should exist")
            with open(pid_file) as f:
                child_pid = int(f.read().strip())
            self._assert_gone(child_pid)

    @unittest.skipIf(sys.platform == "win32", "process group test requires POSIX")
    @patch.object(gate, "KILL_WAIT", 0.5)
    def test_kills_child_processes_on_keyboard_interrupt(self):
        """Ctrl+C kills the process group, not just the parent."""
        with tempfile.TemporaryDirectory() as tmp:
            pid_file = os.path.join(tmp, "child.pid")
            command = f"sleep 300 & echo $! > {pid_file}; wait"
            original_communicate = subprocess.Popen.communicate

            def raise_after_child_starts(self_proc, *a, **kw):
                for _ in range(100):
                    if os.path.exists(pid_file):
                        break
                    time.sleep(0.05)
                subprocess.Popen.communicate = original_communicate
                raise KeyboardInterrupt

            with (
                patch.object(subprocess.Popen, "communicate", raise_after_child_starts),
                self.assertRaises(KeyboardInterrupt),
            ):
                gate.run_in_group(command, Path(tmp), dict(os.environ), timeout=30)
            self.assertTrue(os.path.exists(pid_file), "child PID file should exist")
            with open(pid_file) as f:
                child_pid = int(f.read().strip())
            self._assert_gone(child_pid)

    @unittest.skipIf(sys.platform == "win32", "process group test requires POSIX")
    @unittest.skipUnless(
        subprocess.run(["which", "setsid"], capture_output=True).returncode == 0,
        "setsid not available",
    )
    @patch.object(gate, "KILL_WAIT", 0.5)
    def test_does_not_hang_when_orphan_holds_pipes(self):
        """A process outside the group (via setsid) must not block communicate."""
        with tempfile.TemporaryDirectory() as tmp:
            pid_file = os.path.join(tmp, "orphan.pid")
            command = (
                f"setsid sh -c 'echo $$ > {pid_file}; exec sleep 300' & echo started; sleep 300"
            )
            started = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                gate.run_in_group(command, Path(tmp), dict(os.environ), timeout=0.5)
            if os.path.exists(pid_file):
                with open(pid_file) as f:
                    self.addCleanup(_kill_quietly, int(f.read().strip()))
            self.assertLess(time.monotonic() - started, 5)

    @patch.object(gate, "KILL_WAIT", 0.5)
    def test_timeout_raises_with_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            command = f"{PY} -u -c \"import time; print('started'); time.sleep(300)\""
            with self.assertRaises(subprocess.TimeoutExpired) as ctx:
                gate.run_in_group(command, Path(tmp), dict(os.environ), timeout=0.5)
            self.assertIn("started", ctx.exception.stdout or "")


class StaleContextTests(unittest.TestCase):
    def test_warns_once_when_agents_md_changes_on_main(self):
        with TempRepo() as repo:
            _commit(repo, "AGENTS.md", "# rules\n", "rules")
            repo.write(".clerk/config.toml", "[team]\ncontext_check_every = 1\n")
            repo.git("checkout", "-q", "-b", "feature")
            config = load(repo.root)
            state = hooks.SessionState(repo.root / "state.json")
            self.assertEqual(hooks.stale_context_advice(config, state), "")
            self.assertEqual(hooks.stale_context_advice(config, state), "")
            repo.git("checkout", "-q", "main")
            _commit(repo, "AGENTS.md", "# new rules\n", "change rules")
            repo.git("checkout", "-q", "feature")
            self.assertIn("AGENTS.md", hooks.stale_context_advice(config, state))
            self.assertEqual(hooks.stale_context_advice(config, state), "")

    def test_fingerprint_is_stable_across_processes(self):
        # Each hook call is a new process, so the fingerprint must not vary between them.
        with TempRepo() as repo:
            _commit(repo, "AGENTS.md", "# rules\n", "rules")
            code = (
                "import sys; from clerk_of_works import team; "
                "from clerk_of_works.config import load; "
                "c = load(sys.argv[1]); print(team.context_fingerprint(c.root, c))"
            )
            runs = {
                subprocess.run(
                    [PY, "-c", code, str(repo.root)], capture_output=True, text=True
                ).stdout.strip()
                for _ in range(2)
            }
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs.pop(), team.context_fingerprint(repo.root, load(repo.root)))


if __name__ == "__main__":
    unittest.main()
