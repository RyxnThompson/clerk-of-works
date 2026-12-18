"""Hook-bypass patterns must match the command as the shell reads it, not only as typed."""

from __future__ import annotations

import contextlib
import io
import json
import unittest

from clerk_of_works import hooks
from tests.helpers import TempRepo

SKIP = "[block] hook-bypass: skipping or redirecting git hooks is not allowed"
FORGE = "[block] hook-bypass: agents cannot record that a finding was accepted"
PEOPLE = "[block] hook-bypass: only a person can run `clerk accept`"

BLOCKED = [
    (SKIP, 'git commit --no-"verify" -m x'),
    (SKIP, 'git commit "--no-ver"ify -m x'),
    (SKIP, "git commit --no-'veri'fy -m x"),
    (SKIP, "git commit --no-ver\\ify -m x"),
    (SKIP, 'git push --no-"verify" origin work'),
    (SKIP, 'git config core.hooks"Path" /tmp/hooks'),
    (SKIP, "git -c 'core.hooks''Path=/dev/null' commit -m x"),
    (SKIP, "git config alias.ci 'commit -n'"),
    (SKIP, "git config --global alias.ci 'commit -an -m'"),
    (SKIP, "git config alias.ci '!git commit -n'"),
    (SKIP, "git -c alias.ci='commit -n' ci -m x"),
    (SKIP, "git config include.path /tmp/extra.cfg"),
    (SKIP, "git config --local includeIf.gitdir:/work/.path /tmp/extra.cfg"),
    # A read elsewhere in the command does not excuse a write.
    (SKIP, "git config --list; git config core.hooksPath /tmp"),
    (SKIP, "git config --get user.name && git config core.hooksPath /tmp"),
    (SKIP, "git config --get core.hooksPath; git -c core.hooksPath=/tmp commit -m x"),
    (
        SKIP,
        "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/t git commit -m x",
    ),
    # The shell joins a backslash-newline before git sees the option.
    (SKIP, "git commit --no-ver\\\nify -m x"),
    (SKIP, "git commit \\\n  --no-verify -m x"),
    # An alias that is a shell function, and an alias for commit used with -n.
    (SKIP, """git config alias.ci '!f(){ git commit -n "$@"; }; f'"""),
    (SKIP, """git config alias.ci 'commit --no-"verify"'"""),
    (SKIP, "git config alias.a commit; git a -n -m x"),
    (SKIP, "git config alias.a 'commit -v' && git a --no-verify -m x"),
    (FORGE, 'git commit -m "x" -m "Clerk-Acc""epted: 0123456789 change-size (ok)"'),
    (FORGE, "git commit -m x --trailer 'Clerk-Acc''epted=0123456789 change-size'"),
    (FORGE, 'git interpret-"trailers" --in-place msg.txt'),
    (PEOPLE, 'clerk acc"ept" 0123456789 --reason x'),
    (PEOPLE, "python -m clerk_of_works 'acc'ept 0123456789 --reason x"),
]
ALLOWED = [
    "git commit -m 'add the verify step'",
    "git commit -m 'explain aliases' -v",
    "git config --get core.hooksPath",
    "git config --get include.path",
    "git config get core.hooksPath",
    "git config --list && git status",
    "grep -rn core.hooksPath docs",
    "grep -rn 'include.path' src",
    "rg include.path",
    "git log --grep=include.path",
    "git commit -m 'fix: document include.path in tsconfig'",
    "python tool.py --set include.path=src",
    "git log -n 5",
    "git config alias.a commit; git a -m x",
    "git config alias.st status",
    "git config alias.ci 'commit -v'",
    "git config alias.lg 'log --oneline -n 5'",
    "git log --grep 'no-verify'",
    "clerk accept",
]


def _decide(repo: TempRepo, command: str) -> tuple[int, str]:
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(repo.root)}
    payload["session_id"] = command[:60]
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code = hooks.handle("claude", "pre-tool", json.dumps(payload), repo.root)
    return code, err.getvalue()


class QuotedBypassTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = TempRepo()
        cls.addClassCleanup(cls.repo.__exit__, None, None, None)

    def test_quoted_and_aliased_spellings_are_blocked(self):
        for expected, command in BLOCKED:
            with self.subTest(command):
                code, reason = _decide(self.repo, command)
                self.assertEqual(code, hooks.BLOCK)
                self.assertIn(expected, reason)

    def test_an_alias_already_configured_for_commit_cannot_carry_the_skip(self):
        repo = TempRepo()
        self.addCleanup(repo.__exit__, None, None, None)
        repo.git("config", "alias.a", "commit")
        code, reason = _decide(repo, "git a -n -m x")
        self.assertEqual(code, hooks.BLOCK)
        self.assertIn(SKIP, reason)
        self.assertEqual(_decide(repo, "git a -m x"), (0, ""))
        self.assertEqual(_decide(repo, "git log -n 3"), (0, ""))

    def test_an_alias_lookup_in_a_folder_that_is_gone_does_not_crash_the_hook(self):
        self.assertEqual(_decide(self.repo, "cd /nonexistent-folder && git a -n -m x"), (0, ""))

    def test_ordinary_commands_are_allowed(self):
        for command in ALLOWED:
            with self.subTest(command):
                self.assertEqual(_decide(self.repo, command), (0, ""))


if __name__ == "__main__":
    unittest.main()
