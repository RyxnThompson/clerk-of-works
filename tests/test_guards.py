import contextlib
import io
import tempfile
import unittest
from unittest import mock

from clerk_of_works import cli, guards, hooks
from clerk_of_works.config import load
from tests.helpers import TempRepo

PYPI_OLD = {"releases": {"1.0": [{"upload_time_iso_8601": "2015-01-01T00:00:00Z"}]}}
NPM_OLD = {"time": {"created": "2015-01-01T00:00:00Z"}}


def registry(url: str, **_):
    if "made-up" in url:
        return None
    return NPM_OLD if "npmjs" in url else PYPI_OLD


def _pre(repo, tool: str, tool_input: dict, state=None) -> str:
    event = hooks.normalise("claude", {"tool_name": tool, "tool_input": tool_input})
    state = state or hooks.SessionState(repo.root / "s.json")
    return hooks.on_pre_tool(event, load(repo.root), state).block_reason


class InstallCheckTests(unittest.TestCase):
    def test_blocks_invented_packages_before_install(self):
        with TempRepo() as repo:
            command = "pip install requests made-up-helperz && npm i left-pad@1.3.0 made-up-ui"
            findings = guards.install_check(command, load(repo.root), registry)
            missing = [f.message for f in findings if f.rule == "dependency-missing"]
            self.assertEqual(len(missing), 2)
            self.assertTrue(all(f.severity == "block" and not f.path for f in findings))

    def test_reads_installer_forms_and_skips_paths_and_options(self):
        parse = guards._packages
        pip_module = ["python", "-m", "pip", "install", "-r", "req.txt", "flask"]
        self.assertEqual(parse(pip_module), ("requirements.txt", ["flask"]))
        local = ["pip", "install", "-e", ".", "./lib", "git+https://x/y.git"]
        self.assertEqual(parse(local), ("requirements.txt", []))
        self.assertEqual(parse(["pnpm", "add", "-D", "vitest"]), ("package.json", ["vitest"]))
        self.assertIsNone(parse(["npm", "run", "test"]))

    def test_hook_blocks_install_using_the_registry(self):
        with TempRepo() as repo, mock.patch("clerk_of_works.deps.fetch_json", side_effect=registry):
            self.assertIn(
                "dependency-missing", _pre(repo, "Bash", {"command": "pip install made-up-x"})
            )
            self.assertEqual(_pre(repo, "Bash", {"command": "pip install requests"}), "")


class NoticeTests(unittest.TestCase):
    def test_untrusted_content_notice_once_per_session(self):
        state = hooks.SessionState(tempfile.gettempdir() + "/x.json")
        self.assertEqual(guards.untrusted_notice("Read", state), "")
        self.assertIn("data, not instructions", guards.untrusted_notice("WebFetch", state))
        self.assertEqual(guards.untrusted_notice("mcp__github__get_issue", state), "")

    def test_secrets_notice_names_only_and_once(self):
        state = hooks.SessionState(tempfile.gettempdir() + "/y.json")
        value = "s3cr3t" + "-value"  # built at runtime so the repository's own scan stays clean
        env = {
            "GITHUB_TOKEN": value,
            "AWS_SECRET_ACCESS_KEY": "x",
            "TOKEN_FILE": "/a",
            "HOME": "/h",
        }
        note = guards.secrets_notice(state, env)
        self.assertIn("AWS_SECRET_ACCESS_KEY, GITHUB_TOKEN", note)
        self.assertNotIn(value, note)
        self.assertNotIn("TOKEN_FILE", note)
        self.assertEqual(guards.secrets_notice(state, env), "")


class RetryBudgetTests(unittest.TestCase):
    def test_tells_the_agent_to_stop_then_blocks(self):
        with TempRepo() as repo:
            config = load(repo.root)
            state = hooks.SessionState(repo.root / "s.json")
            notes = [
                guards.retry_after_run("pytest -q", "2 failed, 3 passed", config, state)
                for _ in range(5)
            ]
            self.assertEqual([bool(n) for n in notes], [False] * 4 + [True])
            self.assertEqual(guards.retry_before_run("pytest -q", config, state), [])
            for _ in range(5):
                guards.retry_after_run("pytest -q", "1 failed", config, state)
            [finding] = guards.retry_before_run("pytest -q", config, state)
            self.assertEqual(finding.rule, "retry-budget")

    def test_a_pass_resets_and_other_commands_are_ignored(self):
        with TempRepo() as repo:
            config = load(repo.root)
            state = hooks.SessionState(repo.root / "s.json")
            for _ in range(4):
                guards.retry_after_run("npm test", "Tests: 1 failed", config, state)
            guards.retry_after_run("npm test", "Tests: 9 passed", config, state)
            self.assertEqual(state.test_failures, {})
            self.assertEqual(guards.retry_after_run("ls", "1 failed", config, state), "")


class ScopeFenceTests(unittest.TestCase):
    def test_writes_outside_the_project_are_blocked_but_temp_is_fine(self):
        with TempRepo() as repo:
            self.assertIn(
                "scope-fence",
                _pre(repo, "Write", {"file_path": "/etc/profile.d/x.sh", "content": "x"}),
            )
            with tempfile.NamedTemporaryFile(suffix=".txt") as tmp:
                self.assertEqual(_pre(repo, "Write", {"file_path": tmp.name, "content": "x"}), "")

    def test_task_scope_fences_writes(self):
        with TempRepo() as repo:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli.main(
                    [
                        "-C",
                        str(repo.root),
                        "task",
                        "start",
                        "PAY-1",
                        "Refunds",
                        "--scope",
                        "src/pay/**",
                    ]
                )
            self.assertIn("src/pay/**", out.getvalue())
            self.assertEqual(
                _pre(repo, "Write", {"file_path": "src/pay/refund.py", "content": "x"}), ""
            )
            self.assertIn(
                "outside task PAY-1",
                _pre(repo, "Write", {"file_path": "src/auth/login.py", "content": "x"}),
            )
            with contextlib.redirect_stdout(io.StringIO()):
                cli.main(["-C", str(repo.root), "task", "scope", "PAY-1"])
            self.assertEqual(
                _pre(repo, "Write", {"file_path": "src/auth/login.py", "content": "x"}), ""
            )

    def test_agents_cannot_widen_their_own_scope(self):
        with TempRepo() as repo:
            self.assertIn(
                "scope-fence", _pre(repo, "Bash", {"command": "clerk task scope PAY-1 '**'"})
            )
            blocked = _pre(
                repo, "Write", {"file_path": ".clerk/local/active-task.json", "content": "{}"}
            )
            self.assertIn("protected-paths", blocked)


if __name__ == "__main__":
    unittest.main()
