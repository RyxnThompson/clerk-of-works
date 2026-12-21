"""Installing or removing the clerk is not blocked before it runs; people-only commands are.

The own-package guard (#154) read package-manager commands for the clerk's name and
blocked ordinary work (#173, #174). It was removed in #199; a required mode and
`clerk doctor` checks (#142, #194) are to cover the concern it addressed (#147). These tests
go through `clerk hook pre-tool --agent claude`, as the agent's hook does, and fail
if the guard comes back.
"""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from unittest import mock

from clerk_of_works import cli, hooks
from tests.helpers import TempRepo

# Blocked by #154 and allowed before it: the tables in #173 and #174.
FALSE_BLOCKS_173 = [
    "cd clerk-of-works && pip uninstall -y requests",
    "cd clerk-of-works && uv remove requests",
    "pip show clerk-of-works; pip uninstall -y requests",
    "git clone https://github.com/clerk-of-works-org/clerk-of-works && pip uninstall -y requests",
    "pip install -e clerk-of-works",
    "uv --directory clerk-of-works add requests",
    "poetry -C clerk-of-works add requests",
    "uv python uninstall --all",
    "uv run python manage.py remove --all",
]
FALSE_BLOCKS_174 = [
    "python3 -m venv /tmp/smoke && /tmp/smoke/bin/pip install"
    " dist/clerk_of_works-0.7.2-py3-none-any.whl",
    "python3 -m venv /tmp/smoke && /tmp/smoke/bin/pip install clerk-of-works",
    "docker run --rm python:3.12 pip install clerk-of-works",
    "uv add --dev clerk-of-works",
]
# Without an argument, `clerk accept` and `clerk approve` only list, so they are allowed.
PEOPLE_ONLY = {
    "clerk uninstall": "[block] hook-bypass: only a person can run `clerk uninstall`"
    " | fix: fix the finding, or ask the user\n",
    "clerk accept 3f2a9c1e --reason 'false positive'": "[block] hook-bypass: only a person"
    " can run `clerk accept` | fix: fix the finding, or ask the user\n",
    "clerk approve src/core/payments.py": "[block] shared-core: agents cannot approve their"
    " own edits to shared files | fix: ask a person to run `clerk approve` if the change"
    " is needed\n",
}


def _pre_tool(repo: TempRepo, command: str) -> tuple[int, str, str]:
    payload = {
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "cwd": str(repo.root),
        "session_id": command[:60],
    }
    out, err = io.StringIO(), io.StringIO()
    with (
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(err),
        mock.patch("sys.stdin", io.StringIO(json.dumps(payload))),
        mock.patch("clerk_of_works.deps.fetch_json", return_value={}),
    ):
        code = cli.main(["-C", str(repo.root), "hook", "pre-tool", "--agent", "claude"])
    return code, out.getvalue(), err.getvalue()


class OwnPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = TempRepo()
        cls.addClassCleanup(cls.repo.__exit__, None, None, None)

    def assert_allowed(self, commands: list[str]) -> None:
        for command in commands:
            with self.subTest(command):
                self.assertEqual(_pre_tool(self.repo, command), (0, "", ""))

    def test_commands_from_173_are_allowed(self):
        self.assert_allowed(FALSE_BLOCKS_173)

    def test_installs_elsewhere_from_174_are_allowed(self):
        self.assert_allowed(FALSE_BLOCKS_174)

    def test_people_only_clerk_commands_are_still_blocked(self):
        for command, reason in PEOPLE_ONLY.items():
            with self.subTest(command):
                self.assertEqual(_pre_tool(self.repo, command), (hooks.BLOCK, "", reason))

    def test_a_plain_listing_is_allowed(self):
        self.assert_allowed(["ls"])


if __name__ == "__main__":
    unittest.main()
