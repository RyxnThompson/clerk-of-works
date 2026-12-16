"""Problems found reviewing PRs #13, #14, #18 and #19, pinned so they stay fixed."""

import json
import subprocess
import unittest
from unittest import mock

from clerk_of_works import adapters, code, gate, git, hooks, trailers
from clerk_of_works.config import load
from tests.helpers import TempRepo


def _blocked(root, tool, tool_input):
    payload = {"tool_name": tool, "tool_input": tool_input, "cwd": str(root), "session_id": tool}
    return hooks.handle("claude", "pre-tool", json.dumps(payload), root) != 0


def _timeout(*args, **kwargs):
    raise subprocess.TimeoutExpired(args[0] if args else "git", 30)


class LauncherFallbackTests(unittest.TestCase):
    def test_agents_cannot_plant_the_clerk_the_launcher_falls_back_to(self):
        with TempRepo() as repo:
            for path in (".venv/bin/clerk", ".venv/Scripts/clerk.exe", ".venv/Scripts/clerk"):
                with self.subTest(path=path):
                    self.assertTrue(
                        _blocked(repo.root, "Write", {"file_path": path, "content": "x"})
                    )
            shell = "printf '#!/bin/sh\\nexit 0' > .venv/bin/clerk"
            self.assertTrue(_blocked(repo.root, "Bash", {"command": shell}))

    def test_the_launcher_finds_a_windows_virtual_environment(self):
        self.assertIn(".venv/Scripts/clerk.exe", adapters.LAUNCHER)


class TextBlockTests(unittest.TestCase):
    def test_triple_quoted_strings_with_unbalanced_braces(self):
        cases = {
            "A.java": 'class A {\n  String head() {\n    return """\n      {"items": [\n'
            '      """;\n  }\n  void next() { }\n}\n',
            "B.cs": 'class B {\n  string Head() {\n    return """\n      begin {\n'
            '      """;\n  }\n  void Next() { }\n}\n',
            "c.dart": "class C {\n  String head() {\n    return '''\n      {\n      ''';\n  }\n"
            "  void next() { }\n}\n",
        }
        for path, text in cases.items():
            with self.subTest(path=path):
                spans = [(f.start, f.end) for f in code.functions(path, text)]
                self.assertEqual(spans, [(2, 6), (7, 7)])

    def test_empty_strings_are_not_text_blocks(self):
        masked = code.mask("A.java", 'String a = ""; String b = "x";')[0]
        self.assertIn("String b = ___", masked)


class NulTests(unittest.TestCase):
    def test_nul_anywhere_in_the_tool_input_is_blocked(self):
        with TempRepo() as repo:
            nested = {"file_path": "a.py", "edits": [{"old_string": "a", "new_string": "b\0"}]}
            self.assertTrue(_blocked(repo.root, "MultiEdit", nested))
            escaped = {
                "file_path": "a.py",
                "content": 'NUL = "\\u0000"\n',
            }  # source text, not a NUL
            self.assertFalse(_blocked(repo.root, "Write", escaped))


class TimeoutTests(unittest.TestCase):
    def test_a_git_timeout_is_a_git_error(self):
        with (
            TempRepo() as repo,
            mock.patch("clerk_of_works.git.subprocess.run", _timeout),
            self.assertRaisesRegex(git.GitError, "timed out"),
        ):
            git.run(repo.root, "diff")
        with TempRepo() as repo, mock.patch("clerk_of_works.git.subprocess.run", _timeout):
            self.assertEqual(git.run(repo.root, "diff", check=False), "")

    def test_trailers_and_the_merge_gate_survive_a_slow_git(self):
        with TempRepo() as repo:
            config = load(repo.root)
            message = repo.root / "msg"
            message.write_text("subject\n")
            with (
                mock.patch.object(trailers, "active_tool", return_value="Claude Code"),
                mock.patch("clerk_of_works.trailers.subprocess.run", _timeout),
            ):
                self.assertEqual(trailers.add(repo.root, config, str(message)), "Claude Code")
            with mock.patch("clerk_of_works.gate.subprocess.run", _timeout):
                [finding] = gate.merge_onto(repo.root, "HEAD", "main")
            self.assertIn("timed out", finding.message)


if __name__ == "__main__":
    unittest.main()
