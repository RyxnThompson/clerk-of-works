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

from clerk_of_works import __version__, caught, cli, hooks, setup
from clerk_of_works.findings import Finding
from tests.helpers import FAKE_AWS_KEY, SH, TempRepo

# Neither a CLERK_ setting, an agent's marker nor a CI variable (CI=true turns manual logging off).
CLEAN_ENV = {
    k: v
    for k, v in os.environ.items()
    if not k.startswith(("CLERK_", "CLAUDECODE")) and k not in cli._CI_VARIABLES
}
CHECKED = f"Clerk-Checked: {__version__}\n"  # the commit-msg hook marks every commit (#214)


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
    empty = mock.patch.object(sys, "stdin", io.StringIO())  # pre-push reads it
    with empty, contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = cli.main(argv)
    return code, out.getvalue()


def _commit_message(repo: TempRepo, text: str = "Add thing\n", *hooks_: str) -> str:
    """Run the clerk's message hooks on a message: prepare-commit-msg, then any others."""
    path = repo.write(".git/COMMIT_EDITMSG_TEST", text)
    for source in ("", *hooks_):
        cli.main(["-C", str(repo.root), "trailers", str(path), *([source] if source else [])])
    return path.read_text(encoding="utf-8")


def _block(repo: TempRepo, rule: str = "secrets", path: str = "app.py", line: int = 1) -> None:
    caught.record(repo.root, [Finding(rule, "block", "m", path, line)], "agent")


def _commit(repo: TempRepo, name: str) -> str:
    """Commit a new file the way git does: label the message, then commit with it."""
    repo.write(name, "x = 1\n")
    repo.git("add", name)
    message = _commit_message(repo, f"Add {name}\n")
    repo.git("commit", "-q", "-F", ".git/COMMIT_EDITMSG_TEST")
    return message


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

    def test_stop_hook_logs_a_finding_once_per_session_not_every_turn(self):
        with TempRepo() as repo:
            repo.write("app.py", f'KEY = "{FAKE_AWS_KEY}"\n')
            repo.git("add", "-N", "app.py")
            payload = json.dumps({"session_id": "s1"})
            for _ in range(3):
                with contextlib.redirect_stderr(io.StringIO()):
                    code = hooks.handle("claude", "stop", payload, repo.root)
                self.assertEqual(code, hooks.BLOCK)
            self.assertEqual([(e["rule"], e["layer"]) for e in _log(repo)], [("secrets", "stop")])
            self.assertNotIn(FAKE_AWS_KEY, (repo.root / caught.LOG).read_text(encoding="utf-8"))
            with contextlib.redirect_stderr(io.StringIO()):  # a new session sees it afresh
                hooks.handle("claude", "stop", json.dumps({"session_id": "s2"}), repo.root)
            self.assertEqual(len(_log(repo)), 2)

    def test_stop_findings_never_count_in_the_commit_label(self):
        with TempRepo() as repo:
            repo.write("app.py", f'KEY = "{FAKE_AWS_KEY}"\n')
            repo.git("add", "-N", "app.py")
            with contextlib.redirect_stderr(io.StringIO()):
                hooks.handle("claude", "stop", "{}", repo.root)
            repo.git("reset", "-q")
            repo.write("app.py", "x = 1\n")
            repo.git("add", "app.py")
            self.assertNotIn("Clerk-Caught", _commit_message(repo))

    def test_manual_check_logs_blocks_and_warnings_once_per_session(self):
        with TempRepo() as repo:
            repo.write(".clerk/local/agent-activity.json", json.dumps({"session": "s1", "time": 1}))
            repo.write("app.py", f'KEY = "{FAKE_AWS_KEY}"\n')
            for _ in range(2):
                code, _ = _quiet(["-C", str(repo.root), "check", "--worktree"])
            self.assertEqual(code, 1)
            self.assertEqual([(e["rule"], e["layer"]) for e in _log(repo)], [("secrets", "manual")])

    def test_stop_hook_in_ci_logs_nothing(self):
        with TempRepo() as repo:
            repo.write("app.py", f'KEY = "{FAKE_AWS_KEY}"\n')
            repo.git("add", "-N", "app.py")
            with (
                mock.patch.dict(os.environ, {"CI": "true"}),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                code = hooks.handle("claude", "stop", "{}", repo.root)
            self.assertEqual(code, hooks.BLOCK)
            self.assertFalse((repo.root / caught.LOG).exists())

    def test_manual_check_in_ci_logs_nothing(self):
        with TempRepo() as repo:
            repo.write("app.py", f'KEY = "{FAKE_AWS_KEY}"\n')
            with mock.patch.dict(os.environ, {"CI": "true"}):
                _quiet(["-C", str(repo.root), "check", "--worktree"])
            self.assertFalse((repo.root / caught.LOG).exists())

    def test_bad_active_task_file_never_fails_the_commit_check(self):
        with TempRepo() as repo:
            repo.write(".clerk/local/active-task.json", "[]")
            repo.stage("app.py", f'KEY = "{FAKE_AWS_KEY}"\n')
            code, _ = _quiet(["-C", str(repo.root), "check", "--staged"])
            self.assertEqual(code, 1)

    def test_warning_from_an_allowed_tool_call_is_logged(self):
        with TempRepo() as repo:
            warning = [Finding("retry-loop", "warn", "m")]
            with mock.patch.object(hooks.guards, "retry_before_run", return_value=warning):
                self.assertEqual(_pre_tool(repo, {"command": "make test"}, tool="Bash"), 0)
            self.assertEqual(
                [(e["rule"], e["severity"], e["layer"]) for e in _log(repo)],
                [("retry-loop", "warn", "agent")],
            )

    def test_secret_in_a_file_name_is_withheld(self):
        with TempRepo() as repo:
            _block(repo, path=f"cfg/{FAKE_AWS_KEY}.py")
            text = (repo.root / caught.LOG).read_text(encoding="utf-8")
            self.assertNotIn(FAKE_AWS_KEY, text)
            self.assertEqual(_log(repo)[0]["path"], "(withheld: AWS access key)")
            _block(repo, path=f"cfg/{FAKE_AWS_KEY} clerk:allow-secret.py")  # a source-line marker
            self.assertNotIn(FAKE_AWS_KEY, (repo.root / caught.LOG).read_text(encoding="utf-8"))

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
    def test_blocks_are_counted_once_per_place(self):
        with TempRepo() as repo:
            _block(repo)
            _block(repo)  # the same block raised again
            _block(repo, line=2)  # the same mistake, moved down a line
            caught.record(repo.root, [Finding("todo-left", "warn", "m", "app.py", 2)], "commit")
            self.assertEqual(_commit_message(repo), "Add thing\n\nClerk-Caught: 1 (secrets)\n")

    def test_different_blocked_commands_count_apart(self):
        with TempRepo() as repo:
            bypass = [Finding("hook-bypass", "block", "skipping hooks")]
            for command in ("git commit --no-verify", "git -c core.hooksPath=x commit"):
                caught.record(repo.root, bypass, "agent", command)
            caught.record(repo.root, bypass, "agent", "git commit --no-verify")
            body = _commit_message(repo)
            self.assertEqual(body, "Add thing\n\nClerk-Caught: 2 (hook-bypass)\n")

    def test_block_in_the_same_second_as_the_last_commit_counts(self):
        with TempRepo() as repo:
            for name in ("one", "two", "three"):  # no pauses between commits
                _block(repo, path=f"{name}.py")
                self.assertIn("Clerk-Caught: 1 (secrets)", _commit(repo, f"{name}.py"))

    def test_block_still_counts_after_pulling_a_newer_commit(self):
        with TempRepo() as repo:
            _block(repo)
            later = {**os.environ, "GIT_COMMITTER_DATE": f"{int(time.time()) + 3600} +0000"}
            repo.write("mate.py", "y = 2\n")
            repo.git("add", "mate.py")
            subprocess.run(["git", "commit", "-q", "-m", "mate"], cwd=repo.root, env=later)
            self.assertIn("Clerk-Caught: 1 (secrets)", _commit_message(repo))

    def test_counted_blocks_are_not_counted_by_the_next_commit(self):
        with TempRepo() as repo:
            _block(repo)
            self.assertIn("Clerk-Caught: 1 (secrets)", _commit(repo, "app.py"))
            self.assertEqual(_commit_message(repo), "Add thing\n")

    def test_commit_dated_before_its_hooks_ran_still_counts_as_landed(self):
        with TempRepo() as repo:  # git takes the date when `git commit` starts
            _block(repo)
            repo.write("a.py", "x = 1\n")
            repo.git("add", "a.py")
            _commit_message(repo)
            early = {**os.environ, "GIT_COMMITTER_DATE": f"{int(time.time()) - 60} +0000"}
            commit = ["git", "commit", "-q", "-F", ".git/COMMIT_EDITMSG_TEST"]
            subprocess.run(commit, cwd=repo.root, env=early, check=True)
            self.assertEqual(_commit_message(repo), "Add thing\n")

    def test_blocks_counted_on_another_branch_are_not_counted_again(self):
        with TempRepo() as repo:
            repo.git("switch", "-q", "-c", "a")
            _block(repo)
            self.assertIn("Clerk-Caught: 1 (secrets)", _commit(repo, "a.py"))
            repo.git("switch", "-q", "-c", "b", "main")  # the same HEAD the count was taken at
            _block(repo, path="b.py")
            self.assertIn("\nClerk-Caught: 1 (secrets)\n", _commit(repo, "b.py"))

    def test_failed_commit_keeps_its_count_when_head_moves_before_the_retry(self):
        with TempRepo() as repo:
            repo.git("switch", "-q", "-c", "other")
            repo.git("commit", "-q", "--allow-empty", "-m", "pulled")
            repo.git("switch", "-q", "main")
            _block(repo)
            self.assertIn("Clerk-Caught: 1 (secrets)", _commit_message(repo))  # then it fails
            repo.git("merge", "-q", "--ff-only", "other")
            self.assertIn("Clerk-Caught: 1 (secrets)", _commit_message(repo))

    def test_moving_to_an_older_commit_with_the_same_line_is_not_a_landing(self):
        with TempRepo() as repo:
            _block(repo)
            self.assertIn("Clerk-Caught: 1 (secrets)", _commit(repo, "a.py"))
            _block(repo, path="b.py")
            self.assertIn("Clerk-Caught: 1 (secrets)", _commit_message(repo))  # then it fails
            repo.git("reset", "-q", "--hard", "HEAD")  # git stash does this
            self.assertIn("Clerk-Caught: 1 (secrets)", _commit_message(repo))

    def test_both_message_hooks_give_one_line(self):
        with TempRepo() as repo:
            _block(repo)
            body = _commit_message(repo, "Add thing\n", caught.FINAL)
            self.assertEqual(body, f"Add thing\n\nClerk-Caught: 1 (secrets)\n{CHECKED}")
            repo.git("commit", "-q", "--amend", "-m", "first\n\nClerk-Caught: 1 (secrets)")
            _block(repo, "hook-bypass", "")
            message = repo.git("log", "-1", "--format=%B")
            edited = _commit_message(repo, message, caught.FINAL).replace("first", "first, edited")
            self.assertIn("Clerk-Caught: 2 (hook-bypass, secrets)", edited)
            # The editor changed the subject before commit-msg ran: it is still an amend.
            again = _commit_message(repo, edited, caught.FINAL)
            self.assertIn("Clerk-Caught: 2 (hook-bypass, secrets)", again)

    def test_subject_starting_with_hash_counts_as_text_without_an_editor(self):
        with TempRepo() as repo:
            _block(repo)
            with mock.patch.dict(os.environ, {"GIT_EDITOR": ":"}):  # how git runs -m
                self.assertIn("Clerk-Caught: 1", _commit_message(repo, "#42 fix the parser\n"))
            self.assertEqual(_commit_message(repo, "# a comment\n"), "# a comment\n")

    def test_accepted_id_in_the_message_is_not_counted(self):
        with TempRepo() as repo:  # by commit-msg, clerk accept has moved it into the message
            found = Finding("todo-left", "block", "m", "app.py", 1, fingerprint="abcdef0123")
            caught.record(repo.root, [found], "commit")
            message = "Add thing\n\nClerk-Accepted: abcdef0123 todo-left app.py (r)\n"
            self.assertEqual(_commit_message(repo, message, caught.FINAL), message + CHECKED)

    def test_expired_reflog_entry_counts_as_landed(self):
        with TempRepo() as repo:
            _block(repo)
            self.assertIn("Clerk-Caught: 1 (secrets)", _commit(repo, "a.py"))
            repo.git("reflog", "expire", "--expire=now", "--all")
            self.assertEqual(_commit_message(repo), "Add thing\n")

    def test_retry_with_the_saved_message_does_not_count_twice(self):
        with TempRepo() as repo:
            _block(repo)
            saved = _commit_message(repo)  # this attempt fails; git keeps the message
            self.assertEqual(_commit_message(repo, saved), saved)

    def test_message_with_nothing_of_its_own_gets_no_line(self):
        with TempRepo() as repo:
            _block(repo)
            empty = "\n# Please enter the commit message.\nSigned-off-by: A <a@example.com>\n"
            self.assertEqual(_commit_message(repo, empty), empty)
            self.assertFalse((repo.root / caught.COUNTED).exists())
            self.assertIn("Clerk-Caught: 1 (secrets)", _commit_message(repo))

    def test_a_commit_that_never_happened_does_not_use_up_the_count(self):
        with TempRepo() as repo:
            _block(repo)
            self.assertIn("Clerk-Caught: 1 (secrets)", _commit_message(repo))
            # HEAD has not moved: that commit failed, so the retry counts the block again.
            self.assertIn("Clerk-Caught: 1 (secrets)", _commit_message(repo))

    def test_amend_adds_to_the_line_it_has(self):
        with TempRepo() as repo:
            labelled = "first\n\nclerk-caught : 1 (secrets)\nOther: x"
            repo.git("commit", "-q", "--amend", "-m", labelled)
            _block(repo, "hook-bypass", "")
            body = _commit_message(repo, repo.git("log", "-1", "--format=%B"))
            self.assertEqual(body, "first\n\nClerk-Caught: 2 (hook-bypass, secrets)\nOther: x\n\n")

    def test_reused_message_of_an_older_commit_has_its_line_replaced(self):
        with TempRepo() as repo:  # git commit -C <older commit>, or a template with a line
            _block(repo, "hook-bypass", "")
            body = _commit_message(repo, "older\n\nClerk-Caught: 5 (secrets)\n")
            self.assertEqual(body, "older\n\nClerk-Caught: 1 (hook-bypass)\n")

    def test_rebase_and_cherry_pick_add_nothing_and_keep_the_count(self):
        for state in ("rebase-merge", "CHERRY_PICK_HEAD", "MERGE_HEAD", "SQUASH_MSG"):
            with self.subTest(state), TempRepo() as repo:
                _block(repo)
                replaying = repo.write(f".git/{state}", "x")
                self.assertEqual(_commit_message(repo), "Add thing\n")
                replaying.unlink()
                self.assertIn("Clerk-Caught: 1 (secrets)", _commit_message(repo))

    def test_only_blocks_that_stopped_the_change_count(self):
        with TempRepo() as repo:
            caught.record(repo.root, [Finding("merge-conflict", "block", "m", "a.py")], "push")
            caught.record(repo.root, [Finding("x\nClerk-Accepted: 1", "block", "m")], "agent")
            self.assertEqual(_commit_message(repo), "Add thing\n")

    def test_nothing_caught_adds_no_line(self):
        with TempRepo() as repo:
            self.assertEqual(_commit_message(repo), "Add thing\n")

    def test_accepted_finding_is_not_counted_as_caught(self):
        with TempRepo() as repo:
            for line, ident in ((1, "0123456789"), (2, "abcdef0123")):  # one fixed, one accepted
                found = Finding("todo-left", "block", "m", "app.py", line, fingerprint=ident)
                caught.record(repo.root, [found], "commit")
            caught.record(repo.root, [Finding("todo-left", "block", "m", "b.py", 1)], "commit")
            accepted = [{"id": "abcdef0123", "rule": "todo-left", "path": "app.py", "reason": "r"}]
            repo.write(".clerk/local/accepted.json", json.dumps(accepted))
            self.assertIn("\nClerk-Caught: 2 (todo-left)\n", _commit_message(repo))
            self.assertEqual([e.get("id") for e in _log(repo)], ["0123456789", "abcdef0123", None])

    def test_merge_commit_gets_no_line(self):
        with TempRepo() as repo:
            _block(repo)
            path = repo.write(".git/COMMIT_EDITMSG_TEST", "Merge\n")
            cli.main(["-C", str(repo.root), "trailers", str(path), "merge"])
            self.assertEqual(path.read_text(encoding="utf-8"), "Merge\n")

    def test_broken_log_never_fails_a_commit(self):
        with TempRepo() as repo:
            good = {"rule": "secrets", "severity": "block", "layer": "agent", "time": time.time()}
            huge = {**good, "rule": "huge", "time": int("1" * 400)}
            broken = ["not json", "[1]", '{"time": "x"}', "\xff", "[" * 100000, json.dumps(huge)]
            repo.write(str(caught.LOG), "\n".join([*broken, json.dumps(good)]) + "\n")
            repo.write(str(caught.COUNTED), "[" * 100000)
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

    def _hooked(self, repo: TempRepo, fail_once: bool = True) -> dict:
        setup.apply(repo.root, setup.plan(repo.root, [], None, False))
        if fail_once:
            hook = repo.write(".git/hooks/commit-msg", "#!/bin/sh\n[ -f .git/once ] && exit 0\n")
            hook.write_text(hook.read_text() + "touch .git/once\nexit 1\n", encoding="utf-8")
            hook.chmod(0o755)
        _block(repo)
        repo.write("app.py", "x = 1\n")
        repo.git("add", "app.py")
        path = os.pathsep.join((os.path.dirname(sys.executable), "/usr/bin", "/bin"))
        return {**os.environ, "PATH": path}

    def _commit(self, repo: TempRepo, env: dict, *args: str) -> int:
        command = ["git", "commit", "-q", *args]
        return subprocess.run(command, cwd=repo.root, env=env, capture_output=True).returncode

    def test_commit_msg_hook_failure_keeps_the_count_for_the_retry(self):
        for retry in (["-m", "Add app"], ["-F", ".git/COMMIT_EDITMSG"]):
            with self.subTest(retry[0]), TempRepo() as repo:
                env = self._hooked(repo)
                self.assertEqual(self._commit(repo, env, "-m", "Add app"), 1)
                self.assertEqual(self._commit(repo, env, *retry), 0)
                message = repo.git("log", "-1", "--format=%B")
                self.assertEqual(message.count("Clerk-Caught"), 1)
                self.assertIn("Clerk-Caught: 1 (secrets)", message)

    def test_editor_and_message_commits_each_get_one_line(self):
        with TempRepo() as repo:
            env = self._hooked(repo, fail_once=False)
            writes = 'sh -c \'printf "written in the editor\\n" > "$1"\' --'
            self.assertEqual(self._commit(repo, {**env, "GIT_EDITOR": writes}), 0)
            body = repo.git("log", "-1", "--format=%B")
            self.assertTrue(body.startswith("written in the editor\n\nClerk-Caught: 1 (secrets)\n"))
            _block(repo, path="b.py")
            repo.write("b.py", "y = 2\n")
            repo.git("add", "b.py")
            self.assertEqual(self._commit(repo, env, "-m", "#42 fix"), 0)
            body = repo.git("log", "-1", "--format=%B")
            self.assertEqual(body.count("Clerk-Caught"), 1)
            self.assertTrue(body.startswith("#42 fix\n\nClerk-Caught: 1 (secrets)\n"))

    def test_empty_message_still_aborts_the_commit(self):
        with TempRepo() as repo:
            env = {**self._hooked(repo, fail_once=False), "GIT_EDITOR": "true"}
            self.assertEqual(self._commit(repo, env), 1)  # the editor saved nothing
            self.assertEqual(repo.git("log", "-1", "--format=%s"), "init\n")


@mock.patch.dict(os.environ, CLEAN_ENV, clear=True)
class SummaryTests(unittest.TestCase):
    def test_counts_by_layer_rule_and_severity_as_a_pasteable_table(self):
        with TempRepo() as repo:
            for layer, rule, severity in [
                ("agent", "secrets", "block"), ("agent", "secrets", "block"),
                ("manual", "change-size", "warn"), ("stop", "change-size", "warn"),
            ]:  # fmt: skip
                caught.record(repo.root, [Finding(rule, severity, "m", "a.py", 1)], layer)
            code, out = _quiet(["-C", str(repo.root), "caught"])
            self.assertEqual(code, 0)
            self.assertIn("4 findings (2 block, 2 warn)", out)
            self.assertIn("by layer: agent 2, manual 1, stop 1", out)
            self.assertIn("| agent | secrets | block | 2 |", out)
            self.assertIn("| manual | change-size | warn | 1 |", out)
            self.assertNotIn("a.py", out)

    def test_since_a_ref_leaves_out_older_lines(self):
        with TempRepo() as repo:
            old = {"rule": "old-rule", "severity": "warn", "layer": "agent", "time": 1.0}
            repo.write(str(caught.LOG), json.dumps(old) + "\n")
            caught.record(repo.root, [Finding("new-rule", "warn", "m", "a.py", 1)], "manual")
            _, out = _quiet(["-C", str(repo.root), "caught", "--since", "HEAD"])
            self.assertIn("new-rule", out)
            self.assertNotIn("old-rule", out)
            self.assertIn("since HEAD", out)

    def test_since_the_base_keeps_the_branch_catches_when_the_base_moves_on(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "work")
            caught.record(repo.root, [Finding("change-size", "warn", "m")], "manual")
            repo.git("checkout", "-q", "main")
            later = {"GIT_COMMITTER_DATE": f"@{int(time.time()) + 3600} +0000"}
            with mock.patch.dict(os.environ, later):  # a commit newer than the catch
                repo.write("other.txt", "x\n")
                repo.git("add", "other.txt")
                repo.git("commit", "-q", "-m", "newer work on main")
            repo.git("checkout", "-q", "work")
            _, out = _quiet(["-C", str(repo.root), "caught", "--since", "main"])
            self.assertIn("| manual | change-size | warn | 1 |", out)

    def test_empty_log_and_unreadable_lines(self):
        with TempRepo() as repo:
            self.assertIn("nothing logged", _quiet(["-C", str(repo.root), "caught"])[1])
            forged = {"rule": "Bad Rule\n!", "severity": "x", "layer": "evil\x1b[2J", "time": 5}
            newline = {**forged, "rule": "secrets\n", "layer": "agent\n", "severity": "warn"}
            lines = ["not json", json.dumps(forged), json.dumps(newline)]
            repo.write(str(caught.LOG), "\n".join(lines) + "\n")
            self.assertIn("nothing logged", _quiet(["-C", str(repo.root), "caught"])[1])

    def test_a_ref_that_looks_like_an_option_is_a_clean_error(self):
        with TempRepo() as repo:
            self.assertEqual(_quiet(["-C", str(repo.root), "caught", "--since=--all"])[0], 2)

    def test_bad_ref_is_a_clean_error(self):
        with TempRepo() as repo:
            self.assertEqual(_quiet(["-C", str(repo.root), "caught", "--since", "nope"])[0], 2)


if __name__ == "__main__":
    unittest.main()
