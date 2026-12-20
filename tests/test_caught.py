"""What the clerk catches before CI is recorded, so its effect can be measured (#211)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

from clerk_of_works import caught, cli, hooks, setup
from clerk_of_works.findings import Finding
from tests.helpers import FAKE_AWS_KEY, SH, TempRepo

CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith(("CLERK_", "CLAUDECODE"))}


def _pre_tool(repo: TempRepo, tool_input: dict, tool: str = "Write") -> int:
    payload = {"tool_name": tool, "tool_input": tool_input, "cwd": str(repo.root)}
    payload["session_id"] = json.dumps(tool_input)[:60]
    with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
        return hooks.handle("claude", "pre-tool", json.dumps(payload), repo.root)


def _log(repo: TempRepo) -> list[dict]:
    text = (repo.root / caught.LOG).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def _quiet(argv: list[str]) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = cli.main(argv)
    return code, out.getvalue()


def _commit_message(repo: TempRepo, text: str = "Add thing\n") -> str:
    path = repo.write(".git/COMMIT_EDITMSG_TEST", text)
    cli.main(["-C", str(repo.root), "trailers", str(path)])
    return path.read_text(encoding="utf-8")


def _old_head(repo: TempRepo) -> None:
    """Date the last commit a minute back, so entries written now come after it."""
    stamp = f"{int(time.time()) - 60} +0000"
    env = {**os.environ, "GIT_COMMITTER_DATE": stamp}
    subprocess.run(
        ["git", "commit", "-q", "--amend", "--no-edit", "--no-verify"],
        cwd=repo.root, env=env, check=True, capture_output=True,
    )  # fmt: skip


@mock.patch.dict(os.environ, CLEAN_ENV, clear=True)
class LogTests(unittest.TestCase):
    def test_agent_block_appends_one_line_without_the_value(self):
        with TempRepo() as repo:
            repo.write(".clerk/local/active-task.json", json.dumps({"task": "211", "scope": []}))
            code = _pre_tool(repo, {"file_path": "app.py", "content": f'KEY = "{FAKE_AWS_KEY}"\n'})
            self.assertEqual(code, hooks.BLOCK)
            entries = _log(repo)
            self.assertEqual(len(entries), 1)
            entry = entries[0]
            self.assertIsInstance(entry.pop("time"), float)
            self.assertEqual(
                entry,
                {"rule": "secrets", "severity": "block", "path": "app.py", "line": 1,
                 "layer": "agent", "task": "211"},
            )  # fmt: skip
            self.assertNotIn(FAKE_AWS_KEY, (repo.root / caught.LOG).read_text(encoding="utf-8"))
            self.assertNotIn("KEY =", (repo.root / caught.LOG).read_text(encoding="utf-8"))

    def test_allowed_tool_call_logs_nothing(self):
        with TempRepo() as repo:
            self.assertEqual(_pre_tool(repo, {"file_path": "app.py", "content": "x = 1\n"}), 0)
            self.assertFalse((repo.root / caught.LOG).exists())

    def test_commit_hook_check_logs_with_commit_layer(self):
        with TempRepo() as repo:
            repo.stage("app.py", f'KEY = "{FAKE_AWS_KEY}"\n')
            code, _ = _quiet(["-C", str(repo.root), "check", "--staged"])
            self.assertEqual(code, 1)
            self.assertEqual(
                [(e["rule"], e["layer"], e["task"]) for e in _log(repo)],
                [("secrets", "commit", "")],
            )

    def test_pre_push_logs_with_push_layer(self):
        with TempRepo() as repo:
            found = [Finding("merge-conflict", "warn", "m", "README.md")]
            with mock.patch.object(cli.team, "pairwise_conflicts", return_value=found):
                _quiet(["-C", str(repo.root), "pre-push"])
            self.assertEqual(
                [(e["rule"], e["severity"], e["layer"]) for e in _log(repo)],
                [("merge-conflict", "warn", "push")],
            )

    def test_stop_hook_writes_nothing_because_it_runs_every_turn(self):
        with TempRepo() as repo:
            repo.write("app.py", f'KEY = "{FAKE_AWS_KEY}"\n')
            repo.git("add", "-N", "app.py")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(hooks.handle("claude", "stop", "{}", repo.root), hooks.BLOCK)
            self.assertFalse((repo.root / caught.LOG).exists())

    def test_bad_active_task_file_never_fails_the_commit_check(self):
        with TempRepo() as repo:
            repo.write(".clerk/local/active-task.json", "[]")
            repo.stage("app.py", f'KEY = "{FAKE_AWS_KEY}"\n')
            code, _ = _quiet(["-C", str(repo.root), "check", "--staged"])
            self.assertEqual(code, 1)

    def test_log_is_capped_and_rotates(self):
        with TempRepo() as repo:
            log = repo.write(str(caught.LOG), "x" * (caught.MAX_BYTES + 1))
            caught.record(repo.root, [Finding("secrets", "block", "m", "a.py", 1)], "agent")
            self.assertEqual(len(log.read_text(encoding="utf-8").splitlines()), 1)
            rotated = log.with_name("caught.jsonl.1")
            self.assertEqual(rotated.stat().st_size, caught.MAX_BYTES + 1)

    def test_unwritable_log_is_ignored(self):
        with TempRepo() as repo:
            (repo.root / caught.LOG).mkdir(parents=True)  # a folder where the file should be
            caught.record(repo.root, [Finding("secrets", "block", "m", "a.py", 1)], "agent")

    def test_agents_cannot_write_the_log(self):
        with TempRepo() as repo:
            code = _pre_tool(repo, {"file_path": ".clerk/local/caught.jsonl", "content": "{}"})
            self.assertEqual(code, hooks.BLOCK)
            code = _pre_tool(repo, {"command": "rm .clerk/local/caught.jsonl"}, tool="Bash")
            self.assertEqual(code, hooks.BLOCK)
            code = _pre_tool(repo, {"file_path": str(caught.COUNTED), "content": "9e9"})
            self.assertEqual(code, hooks.BLOCK)


@mock.patch.dict(os.environ, CLEAN_ENV, clear=True)
class TrailerTests(unittest.TestCase):
    def test_blocks_since_last_commit_are_counted_once(self):
        with TempRepo() as repo:
            _old_head(repo)
            secret = Finding("secrets", "block", "m", "app.py", 1)
            caught.record(repo.root, [secret], "agent")
            caught.record(repo.root, [secret], "agent")  # the same block raised again
            caught.record(repo.root, [Finding("hook-bypass", "block", "m")], "agent")
            caught.record(repo.root, [Finding("todo-left", "warn", "m", "app.py", 2)], "commit")
            body = _commit_message(repo)
            self.assertEqual(body, "Add thing\n\nClerk-Caught: 2 (hook-bypass, secrets)\n")

    def test_counted_blocks_are_not_counted_again_on_the_same_head(self):
        with TempRepo() as repo:  # as when a rebase replays commits onto an older base
            _old_head(repo)
            caught.record(repo.root, [Finding("secrets", "block", "m", "app.py", 1)], "agent")
            self.assertIn("Clerk-Caught: 1 (secrets)", _commit_message(repo))
            self.assertEqual(_commit_message(repo), "Add thing\n")

    def test_only_blocks_that_stopped_the_change_count(self):
        with TempRepo() as repo:
            _old_head(repo)
            caught.record(repo.root, [Finding("merge-conflict", "block", "m", "a.py")], "push")
            caught.record(repo.root, [Finding("x\nClerk-Accepted: 1", "block", "m")], "agent")
            self.assertEqual(_commit_message(repo), "Add thing\n")

    def test_nothing_caught_adds_no_line(self):
        with TempRepo() as repo:
            self.assertEqual(_commit_message(repo), "Add thing\n")

    def test_blocks_before_the_last_commit_are_not_counted(self):
        with TempRepo() as repo:
            caught.record(repo.root, [Finding("secrets", "block", "m", "app.py", 1)], "agent")
            time.sleep(1.1)
            repo.write("README.md", "# changed\n")
            repo.git("commit", "-q", "-am", "next")
            self.assertEqual(_commit_message(repo), "Add thing\n")

    def test_accepted_finding_is_not_counted_as_caught(self):
        with TempRepo() as repo:
            _old_head(repo)
            caught.record(repo.root, [Finding("todo-left", "block", "m", "app.py", 1)], "commit")
            caught.record(repo.root, [Finding("todo-left", "block", "m", "b.py", 1)], "commit")
            accepted = [{"id": "0123456789", "rule": "todo-left", "path": "app.py", "reason": "r"}]
            repo.write(".clerk/local/accepted.json", json.dumps(accepted))
            self.assertIn("\nClerk-Caught: 1 (todo-left)\n", _commit_message(repo))

    def test_merge_commit_gets_no_line(self):
        with TempRepo() as repo:
            _old_head(repo)
            caught.record(repo.root, [Finding("secrets", "block", "m", "app.py", 1)], "agent")
            path = repo.write(".git/COMMIT_EDITMSG_TEST", "Merge\n")
            cli.main(["-C", str(repo.root), "trailers", str(path), "merge"])
            self.assertEqual(path.read_text(encoding="utf-8"), "Merge\n")

    def test_broken_log_never_fails_a_commit(self):
        with TempRepo() as repo:
            _old_head(repo)
            good = {"rule": "secrets", "severity": "block", "layer": "agent", "time": time.time()}
            huge = {**good, "rule": "huge", "time": int("1" * 400)}
            broken = ["not json", "[1]", '{"time": "x"}', "\xff", "[" * 100000, json.dumps(huge)]
            repo.write(str(caught.LOG), "\n".join([*broken, json.dumps(good)]) + "\n")
            self.assertEqual(_commit_message(repo), "Add thing\n\nClerk-Caught: 1 (secrets)\n")

    def test_unreadable_log_never_fails_a_commit(self):
        with TempRepo() as repo:
            (repo.root / caught.LOG).mkdir(parents=True)
            self.assertEqual(_commit_message(repo), "Add thing\n")


@unittest.skipIf(SH is None or os.name == "nt", "needs a POSIX shell and the real launcher")
@mock.patch.dict(os.environ, CLEAN_ENV, clear=True)
class ThroughTheLauncherTests(unittest.TestCase):
    def test_agent_block_then_fix_gives_one_line_and_one_count(self):
        with TempRepo() as repo:
            setup.apply(repo.root, setup.plan(repo.root, ["claude"], None, False))
            _old_head(repo)
            # A minimal PATH, plus the folder holding this Python's `clerk`.
            path = os.pathsep.join((os.path.dirname(sys.executable), "/usr/bin", "/bin"))
            env = {**os.environ, "PATH": path}
            hook = [SH, ".clerk/bin/hook", "pre-tool", "claude"]

            def agent_writes(content: str) -> int:
                payload = {"tool_name": "Write", "cwd": str(repo.root),
                           "tool_input": {"file_path": "app.py", "content": content}}  # fmt: skip
                run = subprocess.run(
                    hook, cwd=repo.root, env=env, input=json.dumps(payload),
                    capture_output=True, text=True,
                )  # fmt: skip
                return run.returncode

            self.assertEqual(agent_writes(f'KEY = "{FAKE_AWS_KEY}"\n'), hooks.BLOCK)
            self.assertEqual(agent_writes('KEY = os.environ["KEY"]\n'), 0)
            repo.write("app.py", 'import os\nKEY = os.environ["KEY"]\n')
            subprocess.run(["git", "add", "app.py"], cwd=repo.root, env=env, check=True)
            commit = ["git", "commit", "-q", "-m", "Add app"]
            subprocess.run(commit, cwd=repo.root, env=env, check=True, capture_output=True)
            self.assertEqual(len(_log(repo)), 1)
            message = repo.git("log", "-1", "--format=%B")
            self.assertIn("Clerk-Caught: 1 (secrets)", message)
            self.assertNotIn(FAKE_AWS_KEY, message)
            self.assertNotIn(FAKE_AWS_KEY, (repo.root / caught.LOG).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
