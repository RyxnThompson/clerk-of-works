"""Programs on the shell reader's read-only list that can also write a file."""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path

from clerk_of_works import hooks, shell
from tests.helpers import TempRepo

WRITES = [
    """awk 'BEGIN{print "x" > "AGENTS.md"}'""",
    "awk -i inplace '{print}' AGENTS.md",
    "sed -n 'w AGENTS.md' README.md",
    "sed 's/test/x/w .clerk/config.toml' README.md",
    "sed -e 's/test/x/gw AGENTS.md' README.md",
    "uniq README.md AGENTS.md",
    "uniq -f 1 README.md AGENTS.md",
    "tree -o AGENTS.md",
    "xxd -r dump.hex AGENTS.md",
    "sort -oAGENTS.md README.md",
    "sort -uo AGENTS.md README.md",
    "sort -uoAGENTS.md README.md",
    "sort --output=AGENTS.md README.md",
    "find . -name README.md -fprintf AGENTS.md x",
    "find . -fprint0 AGENTS.md",
    "find . -fls AGENTS.md",
    "less -o AGENTS.md README.md",
    "git diff --output=AGENTS.md HEAD",
    "git log --output=.clerk/config.toml",
    "git show --output AGENTS.md HEAD",
]
READS = [
    "cat AGENTS.md",
    "sed -n '1,20p' AGENTS.md",
    "sed -n '/w/p' AGENTS.md",
    "sed 's/now/then/' AGENTS.md",
    "awk '{print $1}' AGENTS.md",
    "awk -F: 'NR==1' .clerk/config.toml",
    "uniq AGENTS.md",
    "uniq -c -f 1 AGENTS.md",
    "sort -u AGENTS.md",
    "sort -t o -k 2 AGENTS.md",
    "tree .clerk",
    "xxd AGENTS.md",
    "less AGENTS.md",
    "find . -name AGENTS.md -print",
    "git diff HEAD -- AGENTS.md",
    "git log --oneline -- .clerk/config.toml",
    "git show HEAD:AGENTS.md",
]


def _simple(command: str) -> shell.Simple:
    return shell.commands(command, Path("/repo"))[0]


def _decide(repo: TempRepo, command: str) -> tuple[int, str]:
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(repo.root)}
    payload["session_id"] = command[:60]
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code = hooks.handle("claude", "pre-tool", json.dumps(payload), repo.root)
    return code, err.getvalue()


class ReadOnlyListTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = TempRepo()
        cls.addClassCleanup(cls.repo.__exit__, None, None, None)
        cls.repo.write("AGENTS.md", "# rules\n")
        cls.repo.write(".clerk/config.toml", "")
        cls.repo.git("add", "-A")
        cls.repo.git("commit", "-q", "-m", "project")

    def test_write_forms_are_not_read_only(self):
        for command in WRITES:
            with self.subTest(command):
                self.assertFalse(shell.read_only(_simple(command)))

    def test_read_forms_stay_read_only(self):
        for command in READS:
            with self.subTest(command):
                self.assertTrue(shell.read_only(_simple(command)))

    def test_a_write_form_naming_a_protected_file_is_blocked(self):
        for command in WRITES:
            with self.subTest(command):
                code, reason = _decide(self.repo, command)
                self.assertEqual(code, hooks.BLOCK)
                self.assertIn("[block] protected-paths", reason)

    def test_reading_a_protected_file_is_still_allowed(self):
        for command in READS:
            with self.subTest(command):
                self.assertEqual(_decide(self.repo, command), (0, ""))

    def test_a_write_form_on_ordinary_files_is_allowed(self):
        for command in ("sort -o out.txt README.md", "uniq README.md out.txt"):
            with self.subTest(command):
                self.assertEqual(_decide(self.repo, command), (0, ""))

    def test_an_awk_comparison_is_only_blocked_next_to_a_protected_file(self):
        self.assertEqual(_decide(self.repo, "awk '$1 > 5' README.md"), (0, ""))
        self.assertEqual(_decide(self.repo, "awk '$1 > 5' AGENTS.md")[0], hooks.BLOCK)


if __name__ == "__main__":
    unittest.main()
