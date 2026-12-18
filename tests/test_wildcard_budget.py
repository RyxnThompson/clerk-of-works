"""Wildcards are expanded within a time budget, so the hook always answers."""

from __future__ import annotations

import contextlib
import io
import json
import time
import unittest
from pathlib import Path
from unittest import mock

from clerk_of_works import hooks, shell
from tests.helpers import TempRepo

TOO_WIDE = (
    "/**/zz [block] protected-paths: wildcard is too wide to check against protected files"
    " | fix: name the folder you mean instead of a wildcard across the whole tree,"
    " or ask the user to run it\n"
)


def _decide(repo: TempRepo, command: str) -> tuple[int, str]:
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(repo.root)}
    payload["session_id"] = command[:60]
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code = hooks.handle("claude", "pre-tool", json.dumps(payload), repo.root)
    return code, err.getvalue()


class ExpandTests(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo()
        self.addCleanup(self.repo.__exit__, None, None, None)
        for name in ("AGENTS.md", "src/a.py", "src/pkg/b.py", "src/pkg/deep/c.py", ".clerk/x.toml"):
            self.repo.write(name, "x\n")
        self.root = self.repo.root

    def _names(self, pattern: str) -> list[str]:
        return [p.relative_to(self.root).as_posix() for p in shell.expand(self.root, pattern)]

    def test_a_plain_name_is_itself_whether_or_not_it_exists(self):
        self.assertEqual(self._names("missing.txt"), ["missing.txt"])

    def test_single_level_wildcards(self):
        self.assertEqual(self._names("src/*.py"), ["src/a.py"])
        self.assertEqual(self._names("AGENT?.md"), ["AGENTS.md"])
        self.assertEqual(self._names("[A-B]GENTS.md"), ["AGENTS.md"])
        self.assertEqual(self._names("src/*/b.py"), ["src/pkg/b.py"])

    def test_recursive_wildcards(self):
        self.assertEqual(
            self._names("src/**/*.py"), ["src/a.py", "src/pkg/b.py", "src/pkg/deep/c.py"]
        )
        self.assertEqual(
            self._names("src/pkg/**"),
            ["src/pkg", "src/pkg/b.py", "src/pkg/deep", "src/pkg/deep/c.py"],
        )

    def test_hidden_names_need_a_pattern_that_starts_with_a_dot(self):
        self.assertEqual(self._names("*/x.toml"), [])
        self.assertEqual(self._names(".cler?/x.toml"), [".clerk/x.toml"])

    def test_nothing_matching_gives_nothing(self):
        self.assertEqual(self._names("src/*.rs"), [])
        self.assertEqual(self._names("nowhere/**/*.py"), [])

    def test_a_walk_past_the_budget_raises_instead_of_running_on(self):
        with self.assertRaises(shell.TooWide) as raised:
            list(shell.expand(self.root, "src/**/*.py", shell.Budget(seconds=-1.0)))
        self.assertEqual(str(raised.exception), "src/**/*.py")


class HookBudgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = TempRepo()
        cls.addClassCleanup(cls.repo.__exit__, None, None, None)
        cls.repo.write("AGENTS.md", "# rules\n")
        cls.repo.write("src/a.py", "x = 1\n")

    def test_the_hook_answers_within_its_budget_on_a_walk_from_the_root(self):
        start = time.monotonic()
        with mock.patch.object(shell, "EXPAND_SECONDS", 0.2):
            code, reason = _decide(self.repo, "touch /**/zz && echo x > AGENTS.md")
        self.assertLess(time.monotonic() - start, 5.0)
        self.assertEqual(code, hooks.BLOCK)
        self.assertIn("[block] protected-paths", reason)

    def test_a_write_too_wide_to_check_is_blocked_and_says_why(self):
        with mock.patch.object(shell, "expand", side_effect=shell.TooWide("/**/zz")):
            self.assertEqual(_decide(self.repo, "touch /**/zz"), (hooks.BLOCK, TOO_WIDE))

    def test_text_piped_to_a_shell_gets_the_same_answer(self):
        with mock.patch.object(shell, "expand", side_effect=shell.TooWide("/**/zz")):
            self.assertEqual(
                _decide(self.repo, "echo 'touch /**/zz' | sh"), (hooks.BLOCK, TOO_WIDE)
            )

    def test_a_read_only_command_with_a_wide_wildcard_is_not_walked(self):
        with mock.patch.object(shell, "expand", side_effect=AssertionError("walked")):
            self.assertEqual(_decide(self.repo, "ls /**/zz"), (0, ""))

    def test_wildcards_inside_the_project_still_work(self):
        self.assertEqual(_decide(self.repo, "rm -f src/*.pyc"), (0, ""))
        code, reason = _decide(self.repo, "rm -f AGENT*.md")
        self.assertEqual(code, hooks.BLOCK)
        self.assertIn("AGENTS.md [block] protected-paths", reason)

    def test_one_budget_covers_every_wildcard_in_the_command(self):
        budgets = []

        def record(base, target, budget=None):
            budgets.append(budget)
            return iter(())

        with mock.patch.object(shell, "expand", side_effect=record):
            _decide(self.repo, "touch a/* b/* ; rm c/* > d/*")
        self.assertEqual(len(budgets), 8)  # each mention, redirect and write target
        self.assertEqual(len({id(b) for b in budgets}), 1)
        self.assertIsInstance(budgets[0], shell.Budget)

    def test_the_default_budget_is_well_under_the_shortest_agent_timeout(self):
        self.assertLessEqual(shell.EXPAND_SECONDS, 5.0)
        self.assertEqual(shell.fixed_folder(Path("/**/zz")), Path("/"))


if __name__ == "__main__":
    unittest.main()
