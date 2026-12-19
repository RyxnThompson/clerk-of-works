"""A write tool is guarded whatever it calls the field that names its file."""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path
from urllib.request import url2pathname

from clerk_of_works import hooks
from tests.helpers import FAKE_AWS_KEY, TempRepo

PROTECTED = "AGENTS.md [block] protected-paths"
CLERK_FOLDER = ".clerk [block] protected-paths"
BLOCKED = [
    (PROTECTED, "FileCreate", {"destination": "AGENTS.md", "content": "x"}),
    (PROTECTED, "MultiWrite", {"paths": ["src/a.py", "AGENTS.md"], "content": "x"}),
    (PROTECTED, "write_files", {"files": [{"path": "AGENTS.md", "content": "x"}]}),
    (PROTECTED, "Write", {"path": "src/ok.py", "file": "AGENTS.md", "content": "x"}),
    (PROTECTED, "write_file", {"uri": "{uri}", "content": "x"}),
    (PROTECTED, "mcp__filesystem__move_file", {"source": "x.md", "destination": "AGENTS.md"}),
    (PROTECTED, "mcp__filesystem__move_file", {"source": "AGENTS.md", "destination": "x.md"}),
    (PROTECTED, "rename_file", {"oldPath": "notes.md", "newPath": "AGENTS.md"}),
    (PROTECTED, "save", {"target_file": "AGENTS.md", "text": "x"}),
    # From review: the path as the key of a map, copy and save tools, whole folders.
    (PROTECTED, "write_files", {"files": {"AGENTS.md": "x"}}),
    (PROTECTED, "write_files", {"files": {"AGENTS.md": {"content": "x"}}}),
    (PROTECTED, "mcp__filesystem__copy_file", {"source": "README.md", "destination": "AGENTS.md"}),
    (PROTECTED, "save_file", {"destination": "AGENTS.md", "data": "x"}),
    (PROTECTED, "rename_file", {"from": "notes.md", "to": "AGENTS.md"}),
    (PROTECTED, "rename_file", {"old_name": "notes.md", "new_name": "AGENTS.md"}),
    (PROTECTED, "write_file", {"location": "AGENTS.md", "content": "x"}),
    (CLERK_FOLDER, "mcp__filesystem__move_file", {"source": ".clerk", "destination": "old"}),
    (CLERK_FOLDER, "delete_directory", {"path": ".clerk"}),
    # Second review: a copy is still a write to its destination, whatever the source is called.
    (PROTECTED, "copy_file", {"path": "README.md", "destination": "AGENTS.md"}),
    (PROTECTED, "copy_file", {"source_file": "README.md", "target_file": "AGENTS.md"}),
    (PROTECTED, "copy_file", {"from_path": "README.md", "to_path": "AGENTS.md"}),
    (PROTECTED, "copy_file", {"path": "AGENTS.md"}),
    # Moving a protected file away, or a folder over one that holds protected files.
    (PROTECTED, "move_file", {"source": "AGENTS.md", "destination": "docs/x.md"}),
    (PROTECTED, "move_file", {"source": "src/a.py", "destination": "AGENTS.md"}),
    (CLERK_FOLDER, "move_file", {"source": "src", "destination": ".clerk"}),
    # One file moved or copied into a folder lands on the file of that name inside it.
    (
        ".clerk/config.toml [block]",
        "move_file",
        {"source": "tmp/config.toml", "destination": ".clerk"},
    ),
    (".git/hooks", "copy_file", {"source": "tmp/pre-commit", "destination": ".git/hooks"}),
    (PROTECTED, "move_file", {"source": "docs/AGENTS.md", "destination": "."}),
    # A field that is not a path does not make `path` a source.
    (PROTECTED, "copy_file", {"path": "AGENTS.md", "from": "README.md", "token": "x"}),
    (PROTECTED, "copy_file", {"path": "AGENTS.md", "from_path": "README.md", "output": "json"}),
    (CLERK_FOLDER, "delete_file", {"target_file": ".clerk"}),
    (". [block] protected-paths", "delete_directory", {"path": "."}),
    (
        "src/a.py:1 [block] secrets: possible AWS access key",
        "write_files",
        {"files": {"src/a.py": f'KEY = "{FAKE_AWS_KEY}"'}},
    ),
    (
        ".env [block] forbidden-files",
        "write_files",
        {"files": [{"path": ".env", "content": "A=1"}]},
    ),
    (
        "src/a.py:1 [block] secrets: possible AWS access key",
        "write_files",
        {"files": [{"path": "src/a.py", "content": f'KEY = "{FAKE_AWS_KEY}"'}]},
    ),
]
ALLOWED = [
    ("Write", {"file_path": "src/a.py", "content": "x = 1\n"}),
    ("write_files", {"files": [{"path": "src/a.py", "content": "x = 1\n"}]}),
    ("mcp__filesystem__move_file", {"source": "src/a.py", "destination": "src/b.py"}),
    ("Read", {"file_path": "AGENTS.md"}),
    ("Grep", {"pattern": "AGENTS.md", "path": "."}),
    ("mcp__files__read_file", {"uri": "{uri}"}),
    ("Edit", {"file_path": "README.md", "old_string": "AGENTS.md", "new_string": "the rules"}),
    ("TodoWrite", {"todos": [{"content": "update AGENTS.md", "status": "pending"}]}),
    ("create_issue", {"title": "AGENTS.md is out of date", "body": "see AGENTS.md"}),
    ("create_report", {"profile": "default", "output": "json", "content": "x"}),
    # From review: tools that write no files, whatever their fields are called.
    ("mcp__slack__send", {"text": "hello", "source": "AGENTS.md"}),
    ("mcp__slack__send", {"text": "hello", "attachment_path": "AGENTS.md"}),
    ("mcp__docs__summarise", {"text": "hi", "files": ["AGENTS.md"]}),
    ("mcp__github__create_issue", {"title": "t", "body": "...", "target": "AGENTS.md"}),
    # Copying from a protected file is reading it.
    ("mcp__filesystem__copy_file", {"source": "AGENTS.md", "destination": "docs/rules.md"}),
    ("delete_directory", {"path": "src/old"}),
    # Second review: the source of a copy is only read, under any name.
    ("copy_file", {"path": "AGENTS.md", "destination": "docs/a.md"}),
    ("copy_file", {"source_file": "AGENTS.md", "destination": "docs/a.md"}),
    ("copy_file", {"src_file": "AGENTS.md", "dest_file": "docs/a.md"}),
    ("copy_file", {"from_path": "AGENTS.md", "to_path": "docs/a.md"}),
    ("copy_file", {"file_path": "AGENTS.md", "new_path": "docs/a.md"}),
    # Moving one file into a folder does not replace what the folder holds.
    ("move_file", {"source": "src/a.py", "destination": "."}),
    ("move_file", {"source": "src/a.py", "destination": ".clerk"}),
    ("move_file", {"source": "src/a.py", "destination": "docs"}),
    # An empty path field names nothing: it must not be read as the project folder.
    ("delete_file", {"path": "src/old.py", "backup_path": ""}),
]


def _decide(repo: TempRepo, tool: str, tool_input: dict) -> tuple[int, str]:
    # as_uri() gives forward slashes on every platform, so it is safe inside JSON text.
    text = json.dumps(tool_input).replace("{uri}", (repo.root / "AGENTS.md").as_uri())
    payload = {"tool_name": tool, "tool_input": json.loads(text), "cwd": str(repo.root)}
    payload["session_id"] = f"{tool}-{text}"[:70]
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code = hooks.handle("claude", "pre-tool", json.dumps(payload), repo.root)
    return code, err.getvalue()


class WriteToolFieldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = TempRepo()
        cls.addClassCleanup(cls.repo.__exit__, None, None, None)
        cls.repo.write("AGENTS.md", "# rules\n")
        cls.repo.write("src/a.py", "x = 1\n")
        cls.repo.write(".clerk/config.toml", "")

    def test_every_field_that_names_a_file_is_checked(self):
        for expected, tool, tool_input in BLOCKED:
            with self.subTest(tool=tool, input=tool_input):
                code, reason = _decide(self.repo, tool, tool_input)
                self.assertEqual(code, hooks.BLOCK)
                self.assertIn(expected, reason)
                self.assertNotIn(FAKE_AWS_KEY, reason)

    def test_ordinary_writes_reads_and_text_fields_are_allowed(self):
        for tool, tool_input in ALLOWED:
            with self.subTest(tool=tool, input=tool_input):
                self.assertEqual(_decide(self.repo, tool, tool_input), (0, ""))

    def test_paths_lists_the_primary_path_first_and_each_file_once(self):
        event = hooks.Event(
            "claude",
            "Write",
            {"files": [{"path": "b.py"}, {"path": "a.py"}], "file_path": "a.py", "dest": "c.py"},
        )
        self.assertEqual(event.paths, ["a.py", "b.py", "c.py"])

    def test_a_file_uri_becomes_a_local_path(self):
        event = hooks.Event("claude", "write_file", {"uri": "file:///srv/my%20app/AGENTS.md"})
        self.assertEqual(
            [Path(p).as_posix() for p in event.paths],
            [Path(url2pathname("/srv/my%20app/AGENTS.md")).as_posix()],
        )
        self.assertEqual(
            hooks.Event("claude", "write_file", {"uri": "https://e.org/a"}).paths,
            ["https://e.org/a"],
        )

    def test_only_a_tool_that_moves_or_deletes_acts_on_a_whole_folder(self):
        self.assertIs(hooks.Event("claude", "delete_directory", {"path": "x"}).tree, True)
        self.assertIs(hooks.Event("claude", "write_file", {"path": "x"}).tree, False)
        self.assertIs(hooks.Event("claude", "find_deleted_files", {"path": "x"}).tree, False)

    def test_nested_content_is_joined_once(self):
        event = hooks.Event(
            "claude",
            "MultiEdit",
            {"file_path": "a.py", "edits": [{"new_string": "one"}, {"new_string": "two"}]},
        )
        self.assertEqual([line for line in event.content.splitlines() if line], ["one", "two"])


if __name__ == "__main__":
    unittest.main()
