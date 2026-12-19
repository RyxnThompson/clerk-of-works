"""Files that configure or instruct an agent are protected by default."""

from __future__ import annotations

import contextlib
import io
import json
import unittest

from clerk_of_works import hooks
from tests.helpers import TempRepo

AGENT_FILES = [
    ".claude/settings.json",
    ".claude/settings.local.json",
    "CLAUDE.md",
    ".kiro/steering/workflow.md",
    ".github/copilot-instructions.md",
    ".mcp.json",
    ".github/dependabot.yml",
]


def _decide(repo: TempRepo, tool: str, tool_input: dict) -> tuple[int, str]:
    payload = {"tool_name": tool, "tool_input": tool_input, "cwd": str(repo.root)}
    payload["session_id"] = json.dumps(tool_input)[:60]
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code = hooks.handle("claude", "pre-tool", json.dumps(payload), repo.root)
    return code, err.getvalue()


class ProtectedDefaultsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = TempRepo()
        cls.addClassCleanup(cls.repo.__exit__, None, None, None)

    def test_an_agent_cannot_write_them_with_an_edit_tool(self):
        for path in AGENT_FILES:
            with self.subTest(path):
                code, reason = _decide(self.repo, "Write", {"file_path": path, "content": "{}"})
                self.assertEqual(code, hooks.BLOCK)
                self.assertIn(f"{path} [block] protected-paths", reason)

    def test_an_agent_cannot_write_them_from_the_shell(self):
        for path in AGENT_FILES:
            with self.subTest(path):
                code, reason = _decide(self.repo, "Bash", {"command": f"echo '{{}}' > {path}"})
                self.assertEqual(code, hooks.BLOCK)
                self.assertIn(f"{path} [block] protected-paths", reason)

    def test_an_agent_can_still_read_them(self):
        for path in AGENT_FILES:
            with self.subTest(path):
                self.assertEqual(_decide(self.repo, "Read", {"file_path": path}), (0, ""))
                self.assertEqual(_decide(self.repo, "Bash", {"command": f"cat {path}"}), (0, ""))

    def test_neighbouring_files_are_not_protected(self):
        for path in (".claude/skills/notes/SKILL.md", "docs/CLAUDE-notes.md", "mcp.json"):
            with self.subTest(path):
                code, reason = _decide(self.repo, "Write", {"file_path": path, "content": "x"})
                self.assertEqual((code, reason), (0, ""))


if __name__ == "__main__":
    unittest.main()
