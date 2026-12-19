"""An agent must not remove, downgrade or replace the clerk with a package manager."""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from unittest import mock

from clerk_of_works import hooks
from tests.helpers import TempRepo

REASON = (
    "[block] hook-bypass: only a person can install, upgrade or remove the clerk"
    " | fix: carry on without changing it, or ask the user\n"
)
BLOCKED = [
    "pip uninstall -y clerk-of-works",
    "pip3 uninstall clerk_of_works",
    "python -m pip uninstall -y clerk-of-works",
    "python3 -m pip install --force-reinstall clerk-of-works==0.1.0",
    "pip install 'clerk-of-works<0.5'",
    "pip install --upgrade clerk-of-works",
    "pip install git+https://github.com/someone/clerk-of-works.git@fork",
    "uv pip uninstall clerk-of-works",
    "uv tool uninstall clerk-of-works",
    "uv tool install clerk-of-works==0.1.0",
    "pipx uninstall clerk-of-works",
    "pipx install --force clerk-of-works==0.1.0",
    "sudo pip uninstall clerk-of-works",
    "cd /tmp && pip uninstall -y clerk-of-works",
    "sh -c 'pip uninstall -y clerk-of-works'",
    # From review. pip treats any run of - _ . as one separator.
    "pip uninstall -y clerk--of--works",
    "pip uninstall Clerk_Of.Works",
    "pip install 'clerk-of-works[dev]==0.1.0'",
    # Second review: a requirement may have spaces around its parts.
    "pip install 'clerk-of-works ==0.1.0'",
    "pip install --force-reinstall 'clerk-of-works @ https://x.test/f.whl'",
    "pip install ' clerk-of-works [dev] >= 0.1'",
    "pip install 'clerk-of-works (>=0.1)'",
    # A built file of the clerk is the package, wherever it is kept.
    "pip install dist/clerk_of_works-0.1.0-py3-none-any.whl",
    "pip install --force-reinstall /tmp/clerk-of-works-0.1.0.tar.gz",
    # Every tool at once includes the clerk.
    "pipx uninstall-all",
    "pipx reinstall-all",
    "uv tool uninstall --all",
    # The name arrives another way, or the manager is run by another tool.
    "echo clerk-of-works | xargs pip uninstall -y",
    "brew uninstall clerk-of-works",
    "hatch run pip uninstall -y clerk-of-works",
    "poetry run pip uninstall -y clerk-of-works",
]
ALLOWED = [
    "pip install -e .",
    "pip show clerk-of-works",
    # A checkout folder with the project's name is not the package.
    "pip install -e /home/me/clerk-of-works",
    "pip install -e ../clerk-of-works",
    "uv --directory /home/me/clerk-of-works add requests",
    "pip install -r ../clerk-of-works/requirements.txt",
    "pip uninstall -y requests",
    # Second review: --all means every tool only for uv and pipx.
    "conda remove -n old --all",
    "mamba remove --all -n scratch",
    "pip install ./clerk-of-works",
    "pip install dist/clerk_of_works_plugin-0.1.0-py3-none-any.whl",
    "pipx uninstall ruff",
    "uv tool uninstall ruff",
    "echo pip uninstall clerk-of-works",
    "cat notes.txt | xargs pip uninstall -y",
    "pip index versions clerk-of-works",
    "pip list",
    "pipx list",
    "grep -rn clerk-of-works pyproject.toml",
    "git commit -m 'remove the clerk-of-works install note'",
    "python -m clerk_of_works check --worktree",
]


def _decide(repo: TempRepo, command: str) -> tuple[int, str]:
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(repo.root)}
    payload["session_id"] = command[:60]
    err = io.StringIO()
    with (
        contextlib.redirect_stderr(err),
        contextlib.redirect_stdout(io.StringIO()),
        mock.patch("clerk_of_works.deps.fetch_json", return_value={}),
    ):
        code = hooks.handle("claude", "pre-tool", json.dumps(payload), repo.root)
    return code, err.getvalue()


class OwnPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = TempRepo()
        cls.addClassCleanup(cls.repo.__exit__, None, None, None)

    def test_changing_the_clerk_package_is_blocked(self):
        for command in BLOCKED:
            with self.subTest(command):
                self.assertEqual(_decide(self.repo, command), (hooks.BLOCK, REASON))

    def test_queries_and_the_project_install_are_allowed(self):
        for command in ALLOWED:
            with self.subTest(command):
                self.assertEqual(_decide(self.repo, command), (0, ""))


if __name__ == "__main__":
    unittest.main()
