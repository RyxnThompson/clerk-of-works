import os
import unittest
from unittest import mock

from clerk_of_works import adapters, hooks, setup
from clerk_of_works.checks import files
from clerk_of_works.config import load
from clerk_of_works.git import FileChange
from tests.helpers import TempRepo


def _write_blocked(repo: TempRepo, path: str) -> str:
    config = load(repo.root)
    event = hooks.normalise(
        "claude", {"tool_name": "Write", "tool_input": {"file_path": path, "content": "x"}}
    )
    return hooks.on_pre_tool(
        event, config, hooks.SessionState(repo.root / "state.json")
    ).block_reason


class CaseInsensitiveRedLineTests(unittest.TestCase):
    """Windows and macOS disks usually ignore case, so these name the protected file."""

    def test_protected_files_in_any_case(self):
        with TempRepo() as repo:
            for path in (".Clerk/Config.toml", "agents.MD", ".GitHub/Workflows/ci.yml"):
                self.assertIn("protected-paths", _write_blocked(repo, path), path)

    def test_windows_separators_are_protected_too(self):
        with TempRepo() as repo:
            self.assertIn("protected-paths", _write_blocked(repo, ".clerk\\config.toml"))

    def test_forbidden_files_in_any_case_but_examples_allowed(self):
        with TempRepo() as repo:
            config = load(repo.root)
            changes = [
                FileChange(".ENV", added=[(1, "X=1")]),
                FileChange(".env.Example", added=[(1, "X=")]),
            ]
            self.assertEqual([f.path for f in files.check_forbidden(changes, config)], [".ENV"])

    def test_ordinary_files_are_unaffected(self):
        with TempRepo() as repo:
            self.assertEqual(_write_blocked(repo, "src/Clerk/config_loader.py"), "")


class WindowsHookTests(unittest.TestCase):
    def test_kiro_command_works_without_sh(self):
        command = adapters.kiro_command("pre-tool")
        self.assertEqual(command, "clerk hook pre-tool --agent kiro")
        self.assertNotIn("sh ", command)

    def test_doctor_checks_git_bash_only_on_windows(self):
        self.assertEqual(setup._windows_status("posix"), [])
        with (
            mock.patch("shutil.which", return_value=None),
            mock.patch.dict(os.environ, {}, clear=True),
        ):
            [line] = setup._windows_status("nt")
            self.assertTrue(line.startswith("warn"))
            self.assertIn("Git for Windows", line)
        with mock.patch("shutil.which", return_value="C:/Program Files/Git/bin/bash.exe"):
            self.assertTrue(setup._windows_status("nt")[0].startswith("ok"))


if __name__ == "__main__":
    unittest.main()
