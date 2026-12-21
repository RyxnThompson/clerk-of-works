import io
import json
import os
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout, suppress
from unittest.mock import patch

from clerk_of_works import hooks
from clerk_of_works.session import SessionState
from tests.helpers import FAKE_AWS_KEY, TeamRepos, TempRepo


def _run(repo, agent, event, payload):
    out, err = io.StringIO(), io.StringIO()
    payload = {"session_id": "s1", "cwd": str(repo.root), **payload}
    with redirect_stdout(out), redirect_stderr(err):
        code = hooks.handle(agent, event, json.dumps(payload), repo.root)
    return code, out.getvalue(), err.getvalue()


def _write(path, content):
    return {"tool_name": "Write", "tool_input": {"file_path": path, "content": content}}


class PreToolTests(unittest.TestCase):
    def test_writing_a_secret_is_blocked_without_echoing_it(self):
        with TempRepo() as repo:
            code, _, err = _run(repo, "claude", "pre-tool", _write("app.py", f'K="{FAKE_AWS_KEY}"'))
            self.assertEqual(code, 2)
            self.assertIn("secrets", err)
            self.assertNotIn(FAKE_AWS_KEY, err)

    def test_block_survives_save_failure(self):
        with TempRepo() as repo:
            payload = _write("app.py", f'K="{FAKE_AWS_KEY}"')
            with patch.object(SessionState, "save", side_effect=OSError("disk full")):
                code, _, err = _run(repo, "claude", "pre-tool", payload)
            self.assertEqual(code, 2)
            self.assertIn("secrets", err)

    def test_kiro_style_payload_is_understood(self):
        with TempRepo() as repo:
            payload = {"toolName": "fs_write", "toolInput": {"path": ".env", "text": "A=1"}}
            code, _, err = _run(repo, "kiro", "pre-tool", payload)
            self.assertEqual(code, 2)
            self.assertIn("forbidden-files", err)

    def test_editing_protected_files_is_blocked(self):
        with TempRepo() as repo:
            for path in ("AGENTS.md", ".clerk/config.toml", ".github/workflows/ci.yml"):
                with self.subTest(path=path):
                    code, _, err = _run(repo, "claude", "pre-tool", _write(path, "x"))
                    self.assertEqual(code, 2)
                    self.assertIn("protected-paths", err)

    def test_absolute_paths_inside_the_repo_are_resolved(self):
        with TempRepo() as repo:
            path = str(repo.root / "AGENTS.md")
            code, _, _ = _run(repo, "claude", "pre-tool", _write(path, "x"))
            self.assertEqual(code, 2)

    def test_a_force_push_is_not_judged_by_its_text(self):
        # Step 4 of #199: the hosting platform's branch rule refuses it, not the agent hook.
        with TempRepo() as repo:
            for command in (
                "git push --force origin main",
                "git push origin +main",
                "git push --mirror origin",
                "git push -f",
                "git push --force-with-lease origin HEAD:refs/heads/master",
                "git push -f origin fix-main-page",
            ):
                with self.subTest(command=command):
                    payload = {"tool_name": "Bash", "tool_input": {"command": command}}
                    code, _, err = _run(repo, "claude", "pre-tool", payload)
                    self.assertEqual(code, 0)
                    self.assertNotIn("hook-bypass", err)

    def test_a_command_that_skips_git_hooks_is_not_judged_by_its_text(self):
        # Step 3 of #199: `clerk check --base` reports the commit it makes instead.
        with TempRepo() as repo:
            command = 'git commit --no-verify -m "x"'
            payload = {"tool_name": "Bash", "tool_input": {"command": command}}
            code, _, err = _run(repo, "claude", "pre-tool", payload)
            self.assertEqual(code, 0)
            self.assertEqual(err, "")

    def test_shell_writes_to_protected_files_are_blocked(self):
        with TempRepo() as repo:
            payload = {"tool_name": "Bash", "tool_input": {"command": "echo x >> AGENTS.md"}}
            code, _, _ = _run(repo, "claude", "pre-tool", payload)
            self.assertEqual(code, 2)

    def test_ordinary_actions_are_allowed_silently(self):
        with TempRepo() as repo:
            for payload in (
                _write("src/app.py", "def add(a, b):\n    return a + b\n"),
                {"tool_name": "Bash", "tool_input": {"command": "git commit -m 'add'"}},
                {"tool_name": "Bash", "tool_input": {"command": "cat AGENTS.md"}},
            ):
                with self.subTest(payload=payload):
                    self.assertEqual(_run(repo, "claude", "pre-tool", payload), (0, "", ""))

    def test_repeated_identical_calls_are_stopped(self):
        with TempRepo() as repo:
            payload = {"tool_name": "Bash", "tool_input": {"command": "pytest -x"}}
            codes = [_run(repo, "claude", "pre-tool", payload)[0] for _ in range(3)]
            self.assertEqual(codes, [0, 0, 2])
            # After a block the counter resets, so a deliberate retry is possible.
            self.assertEqual(_run(repo, "claude", "pre-tool", payload)[0], 0)


class PostToolTests(unittest.TestCase):
    def test_context_warning_fires_once_per_level(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", "[context]\nwindow_tokens = 20000\n")
            big = {
                "tool_name": "Read",
                "tool_input": {"file_path": "a"},
                "tool_response": "x" * 8000,
            }
            _, first, _ = _run(repo, "claude", "post-tool", big)
            _, second, _ = _run(repo, "claude", "post-tool", big)
            context = json.loads(first)["hookSpecificOutput"]["additionalContext"]
            self.assertIn("context about", context)
            self.assertEqual(second, "")

    def test_transcript_usage_is_preferred_when_available(self):
        with TempRepo() as repo:
            transcript = repo.write(
                "t.jsonl",
                json.dumps(
                    {"message": {"usage": {"input_tokens": 10, "cache_read_input_tokens": 150_000}}}
                )
                + "\n",
            )
            payload = {"tool_name": "Read", "tool_input": {}, "transcript_path": str(transcript)}
            _, out, _ = _run(repo, "kiro", "post-tool", payload)
            self.assertIn("75%", out)
            self.assertIn("Write progress", out)

    def test_high_risk_zone_is_noted_once(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", '[paths]\nhigh_risk = ["src/auth/**"]\n')
            payload = _write("src/auth/login.py", "x = 1")
            _, first, _ = _run(repo, "kiro", "post-tool", payload)
            _, second, _ = _run(repo, "kiro", "post-tool", payload)
            self.assertIn("high-risk", first)
            self.assertEqual(second, "")


class StopTests(unittest.TestCase):
    def test_stop_is_blocked_while_blocking_checks_fail(self):
        with TempRepo() as repo:
            repo.write("app.py", f'K = "{FAKE_AWS_KEY}"\n')
            code, _, err = _run(repo, "claude", "stop", {})
            self.assertEqual(code, 2)
            self.assertIn("Not done", err)

    def test_stop_gives_up_after_the_retry_limit(self):
        with TempRepo() as repo:
            repo.write("app.py", f'K = "{FAKE_AWS_KEY}"\n')
            codes = [_run(repo, "claude", "stop", {})[0] for _ in range(4)]
            self.assertEqual(codes, [2, 2, 2, 0])

    def test_clean_worktree_allows_stop(self):
        with TempRepo() as repo:
            repo.write("app.py", "def add(a, b):\n    return a + b\n")
            self.assertEqual(_run(repo, "claude", "stop", {}), (0, "", ""))

    def test_committed_secret_is_caught_on_stop(self):
        with TempRepo() as repo:
            _run(repo, "claude", "pre-tool", _write("x.py", "1"))
            repo.stage("app.py", f'K = "{FAKE_AWS_KEY}"\n')
            _run(repo, "claude", "pre-tool", _bash('git commit -q -m "oops"'))
            repo.git("commit", "-q", "-m", "oops")
            _run(repo, "claude", "post-tool", _bash('git commit -q -m "oops"'))
            code, _, err = _run(repo, "claude", "stop", {})
            self.assertEqual(code, 2)
            self.assertIn("secrets", err)

    def test_committed_clean_code_allows_stop(self):
        with TempRepo() as repo:
            _run(repo, "claude", "pre-tool", _write("x.py", "1"))
            repo.stage("app.py", "def add(a, b):\n    return a + b\n")
            _run(repo, "claude", "pre-tool", _bash('git commit -q -m "good"'))
            repo.git("commit", "-q", "-m", "good")
            _run(repo, "claude", "post-tool", _bash('git commit -q -m "good"'))
            code, _out, err = _run(repo, "claude", "stop", {})
            self.assertEqual(code, 0)
            self.assertEqual(err, "")

    def test_direct_commit_with_secret_is_caught_on_stop(self):
        """A direct commit (no hook events) is still caught by the reflog scan."""
        with TempRepo() as repo:
            _run(repo, "claude", "pre-tool", _write("x.py", "1"))
            repo.stage("app.py", f'K = "{FAKE_AWS_KEY}"\n')
            repo.git("commit", "-q", "-m", "bad secret")
            code, _out, err = _run(repo, "claude", "stop", {})
            self.assertEqual(code, 2)
            self.assertIn("secrets", err)

    def test_root_commit_secret_is_caught_on_stop(self):
        with TempRepo(init_git=False) as repo:
            repo.git("init", "-q", "-b", "main")
            repo.git("config", "user.email", "test@example.com")
            repo.git("config", "user.name", "Test")
            _run(repo, "claude", "pre-tool", _write("x.py", "1"))
            repo.stage("app.py", f'K = "{FAKE_AWS_KEY}"\n')
            _run(repo, "claude", "pre-tool", _bash('git commit -q -m "first"'))
            repo.git("commit", "-q", "-m", "first")
            _run(repo, "claude", "post-tool", _bash('git commit -q -m "first"'))
            code, _, err = _run(repo, "claude", "stop", {})
            self.assertEqual(code, 2)
            self.assertIn("secrets", err)

    def test_amend_with_secret_is_caught_on_stop(self):
        with TempRepo() as repo:
            _run(repo, "claude", "pre-tool", _write("x.py", "1"))
            repo.stage("app.py", "x = 1\n")
            _run(repo, "claude", "pre-tool", _bash('git commit -q -m "clean"'))
            repo.git("commit", "-q", "-m", "clean")
            _run(repo, "claude", "post-tool", _bash('git commit -q -m "clean"'))
            repo.stage("secret.py", f'K = "{FAKE_AWS_KEY}"\n')
            _run(repo, "claude", "pre-tool", _bash('git commit -q --amend -m "oops"'))
            repo.git("commit", "-q", "--amend", "-m", "oops")
            _run(repo, "claude", "post-tool", _bash('git commit -q --amend -m "oops"'))
            code, _, err = _run(repo, "claude", "stop", {})
            self.assertEqual(code, 2)
            self.assertIn("secrets", err)

    def test_fast_forward_pull_with_secret_does_not_block_stop(self):
        """A fast-forward pull with a secret does not block stop."""
        with TeamRepos() as repos:
            _run(repos.alice, "claude", "pre-tool", _write("x.py", "1"))
            repos.bob.stage("leak.py", f'K = "{FAKE_AWS_KEY}"\n')
            repos.bob.git("commit", "-q", "-m", "bob leaked")
            repos.bob.git("push", "-q", "origin", "main")
            repos.alice.git("pull", "-q", "--ff-only", "origin", "main")
            code, _out, err = _run(repos.alice, "claude", "stop", {})
            self.assertEqual(code, 0)
            self.assertEqual(err, "")

    def test_interleaved_non_commit_is_still_caught(self):
        """A commit made between interleaved tool calls is caught at stop."""
        with TempRepo() as repo:
            _run(repo, "claude", "pre-tool", _write("x.py", "1"))
            repo.stage("app.py", f'K = "{FAKE_AWS_KEY}"\n')
            _run(repo, "claude", "pre-tool", _bash('git commit -q -m "secret"'))
            _run(repo, "claude", "pre-tool", _bash("cat foo.py"))
            _run(repo, "claude", "post-tool", _bash("cat foo.py"))
            repo.git("commit", "-q", "-m", "secret")
            _run(repo, "claude", "post-tool", _bash('git commit -q -m "secret"'))
            code, _, err = _run(repo, "claude", "stop", {})
            self.assertEqual(code, 2)
            self.assertIn("secrets", err)

    def test_failed_commit_does_not_block_stop(self):
        """A failed commit (nothing staged) does not block stop."""
        with TempRepo() as repo:
            _run(repo, "claude", "pre-tool", _write("x.py", "1"))
            _run(repo, "claude", "pre-tool", _bash('git commit -q -m "empty"'))
            _run(repo, "claude", "pre-tool", _bash("cat foo.py"))
            _run(repo, "claude", "post-tool", _bash('git commit -q -m "empty"'))
            code, _, err = _run(repo, "claude", "stop", {})
            self.assertEqual(code, 0)
            self.assertEqual(err, "")

    def test_merge_commit_secret_is_caught_on_stop(self):
        """A resolved merge conflict that introduces a secret is caught."""
        with TempRepo() as repo:
            _run(repo, "claude", "pre-tool", _write("x.py", "1"))
            repo.git("checkout", "-q", "-b", "topic")
            repo.stage("shared.py", "x = 'topic'\n")
            repo.git("commit", "-q", "-m", "topic change")
            repo.git("checkout", "-q", "main")
            repo.stage("shared.py", "x = 'main'\n")
            repo.git("commit", "-q", "-m", "main change")
            with suppress(subprocess.CalledProcessError):
                repo.git("merge", "topic", "--no-edit")
            repo.stage("shared.py", f'x = "{FAKE_AWS_KEY}"\n')
            repo.git("commit", "-q", "--no-edit")
            code, _, err = _run(repo, "claude", "stop", {})
            self.assertEqual(code, 2)
            self.assertIn("secrets", err)

    def test_cherry_pick_secret_is_caught_on_stop(self):
        """A cherry-picked commit containing a secret is caught."""
        with TempRepo() as repo:
            _run(repo, "claude", "pre-tool", _write("x.py", "1"))
            repo.git("checkout", "-q", "-b", "side")
            repo.stage("leak.py", f'K = "{FAKE_AWS_KEY}"\n')
            repo.git("commit", "-q", "-m", "has secret")
            sha = repo.git("rev-parse", "HEAD").strip()
            repo.git("checkout", "-q", "main")
            repo.git("cherry-pick", sha)
            code, _, err = _run(repo, "claude", "stop", {})
            self.assertEqual(code, 2)
            self.assertIn("secrets", err)

    def test_backdated_commit_secret_is_caught_on_stop(self):
        """A past committer date must not hide a session commit from Stop."""
        with TempRepo() as repo:
            _run(repo, "claude", "pre-tool", _write("x.py", "1"))
            repo.stage("leak.py", f'K = "{FAKE_AWS_KEY}"\n')
            with patch.dict(os.environ, {"GIT_COMMITTER_DATE": "2020-01-01T00:00:00 +0000"}):
                repo.git("commit", "-q", "-m", "has secret")
            code, _, err = _run(repo, "claude", "stop", {})
            self.assertEqual(code, 2)
            self.assertIn("secrets", err)

    def test_revert_is_tracked_on_stop(self):
        """A revert commit is tracked and checked."""
        with TempRepo() as repo:
            _run(repo, "claude", "pre-tool", _write("x.py", "1"))
            repo.stage("app.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "add app")
            repo.git("revert", "--no-edit", "HEAD")
            code, _, err = _run(repo, "claude", "stop", {})
            self.assertEqual(code, 0)
            self.assertEqual(err, "")

    def test_pre_session_commit_is_not_caught(self):
        """A commit made before the session started is not caught."""
        with TempRepo() as repo:
            repo.stage("leak.py", f'K = "{FAKE_AWS_KEY}"\n')
            repo.git("commit", "-q", "-m", "before session")
            _run(repo, "claude", "pre-tool", _write("x.py", "1"))
            code, _, err = _run(repo, "claude", "stop", {})
            self.assertEqual(code, 0)
            self.assertEqual(err, "")

    def test_stop_without_pre_tool_reports_nothing(self):
        """Stop with no prior pre-tool must not scan the entire history."""
        with TempRepo() as repo:
            repo.stage("leak.py", f'K = "{FAKE_AWS_KEY}"\n')
            repo.git("commit", "-q", "-m", "old secret")
            code, _, err = _run(repo, "claude", "stop", {})
            self.assertEqual(code, 0)
            self.assertEqual(err, "")


def _bash(command):
    return {"tool_name": "Bash", "tool_input": {"command": command}}


class TaskReminderTests(unittest.TestCase):
    def test_no_reminder_without_state_dir(self):
        with TempRepo() as repo:
            _, out, _ = _run(repo, "claude", "post-tool", _write("app.py", "x = 1"))
            self.assertNotIn("task", out)

    def test_no_task_reminder_when_task_is_active(self):
        with TempRepo() as repo:
            (repo.root / ".clerk" / "state" / "t1").mkdir(parents=True)
            (repo.root / ".clerk" / "local").mkdir(parents=True)
            (repo.root / ".clerk" / "local" / "active-task.json").write_text(
                '{"task": "t1", "scope": []}', encoding="utf-8"
            )
            _, out, _ = _run(repo, "claude", "post-tool", _write("app.py", "x = 1"))
            self.assertNotIn("no active task", out)

    def test_task_reminder_fires_once(self):
        with TempRepo() as repo:
            (repo.root / ".clerk" / "state" / "t1").mkdir(parents=True)
            _, first, _ = _run(repo, "claude", "post-tool", _write("app.py", "x = 1"))
            _, second, _ = _run(repo, "claude", "post-tool", _write("app.py", "x = 2"))
            self.assertIn("no active task", _claude_context(first))
            self.assertNotIn("no active task", second)

    def test_task_reminder_suppressed_after_clerk_command(self):
        with TempRepo() as repo:
            (repo.root / ".clerk" / "state" / "t1").mkdir(parents=True)
            _run(repo, "claude", "post-tool", _bash("clerk task start t2 'title'"))
            _, out, _ = _run(repo, "claude", "post-tool", _write("app.py", "x = 1"))
            self.assertNotIn("no active task", out)

    def test_log_reminder_suppressed_without_commits(self):
        """No log reminder when the session has not committed anything."""
        with TempRepo() as repo:
            (repo.root / ".clerk" / "state" / "t1").mkdir(parents=True)
            (repo.root / ".clerk" / "local").mkdir(parents=True)
            (repo.root / ".clerk" / "local" / "active-task.json").write_text(
                '{"task": "t1", "scope": []}', encoding="utf-8"
            )
            _run(repo, "claude", "pre-tool", _write("x.py", "1"))
            _, out, _ = _run(repo, "claude", "stop", {})
            self.assertNotIn("log progress", out)

    def test_log_reminder_on_stop(self):
        with TempRepo() as repo:
            (repo.root / ".clerk" / "state" / "t1").mkdir(parents=True)
            (repo.root / ".clerk" / "local").mkdir(parents=True)
            (repo.root / ".clerk" / "local" / "active-task.json").write_text(
                '{"task": "t1", "scope": []}', encoding="utf-8"
            )
            _run(repo, "claude", "pre-tool", _write("x.py", "1"))
            repo.stage("app.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "progress")
            _, first, _ = _run(repo, "claude", "stop", {})
            _, second, _ = _run(repo, "claude", "stop", {})
            self.assertIn("log progress", first)
            self.assertNotIn("log progress", second)

    def test_log_reminder_retriggers_after_new_commit(self):
        with TempRepo() as repo:
            (repo.root / ".clerk" / "state" / "t1").mkdir(parents=True)
            (repo.root / ".clerk" / "local").mkdir(parents=True)
            (repo.root / ".clerk" / "local" / "active-task.json").write_text(
                '{"task": "t1", "scope": []}', encoding="utf-8"
            )
            _run(repo, "claude", "pre-tool", _write("x.py", "1"))
            repo.stage("app.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "first")
            _, first, _ = _run(repo, "claude", "stop", {})
            self.assertIn("log progress", first)
            repo.stage("b.py", "y = 2\n")
            repo.git("commit", "-q", "-m", "second")
            _, second, _ = _run(repo, "claude", "stop", {})
            self.assertIn("log progress", second)

    def test_log_reminder_suppressed_until_new_commit(self):
        with TempRepo() as repo:
            (repo.root / ".clerk" / "state" / "t1").mkdir(parents=True)
            (repo.root / ".clerk" / "local").mkdir(parents=True)
            (repo.root / ".clerk" / "local" / "active-task.json").write_text(
                '{"task": "t1", "scope": []}', encoding="utf-8"
            )
            _run(repo, "claude", "pre-tool", _write("x.py", "1"))
            repo.stage("app.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "progress")
            _run(repo, "claude", "post-tool", _bash("clerk task log t1 'done'"))
            _, quiet, _ = _run(repo, "claude", "stop", {})
            self.assertNotIn("log progress", quiet)
            repo.stage("b.py", "y = 2\n")
            repo.git("commit", "-q", "-m", "more work")
            _, again, _ = _run(repo, "claude", "stop", {})
            self.assertIn("log progress", again)


def _claude_context(output):
    """Extract additionalContext from Claude Code's JSON output."""
    try:
        return json.loads(output)["hookSpecificOutput"]["additionalContext"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return output


if __name__ == "__main__":
    unittest.main()
