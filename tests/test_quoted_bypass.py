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

    def test_ordinary_commands_are_allowed(self):
        for command in ALLOWED:
            with self.subTest(command):
                self.assertEqual(_decide(self.repo, command), (0, ""))


if __name__ == "__main__":
    unittest.main()
