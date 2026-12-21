"""Code or programs planted in a project never run as the developer (#271).

An agent can write any file in the project, so a `json.py`, a `clerk_of_works/`
folder or a repository's git config must not be what runs when the clerk starts
Python or git.
"""

from __future__ import annotations

import ast
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
from pathlib import Path
from unittest import mock

from clerk_of_works import adapters, git, hooks, update
from tests.helpers import TempRepo, sh_without_clerk

SRC = Path(__file__).resolve().parents[1] / "src" / "clerk_of_works"


def _plant(path: Path, marker: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"open({str(marker)!r}, 'w').close()\n", encoding="utf-8")


def _wait_for(*paths: Path, seconds: float = 30) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end and not any(p.exists() for p in paths):
        time.sleep(0.1)


def _first(node: ast.AST) -> object:
    return node.value if isinstance(node, ast.Constant) else None


class PlantedCodeTest(unittest.TestCase):
    def test_background_refresh_does_not_import_the_projects_json_py(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, marker = Path(tmp, "project"), Path(tmp, "ran")
            _plant(project / "json.py", marker)
            env = {"XDG_CACHE_HOME": str(Path(tmp, "cache"))}
            with mock.patch.dict(os.environ, env), contextlib.chdir(project):
                with warnings.catch_warnings():  # the detached child outlives its Popen
                    warnings.simplefilter("ignore", ResourceWarning)
                    update._refresh_in_background(str(Path(tmp, "none.git")))  # real, not mocked
                _wait_for(update.cache_file(), marker)
                self.assertTrue(update.cache_file().exists(), "the refresher did not finish")
            self.assertFalse(marker.exists(), "the project's json.py ran")

    def test_launcher_fallback_does_not_import_a_planted_package(self):
        sh, env = sh_without_clerk()
        if os.name == "nt":
            self.skipTest("the fallback needs a python3 on PATH")
        os.symlink(sys.executable, Path(env["PATH"], "python3"))
        os.symlink(shutil.which("cat"), Path(env["PATH"], "cat"))
        with tempfile.TemporaryDirectory() as tmp:
            project, marker = Path(tmp), Path(tmp, "ran")
            (project / ".clerk/bin").mkdir(parents=True)
            (project / adapters.LAUNCHER_PATH).write_text(adapters.LAUNCHER)
            _plant(project / "clerk_of_works/__init__.py", marker)
            _plant(project / "clerk_of_works/__main__.py", marker)
            env["HOME"] = str(project / "home")
            proc = subprocess.run(
                [sh, adapters.LAUNCHER_PATH, "pre-tool", "claude"],
                cwd=project, env=env, input="{}", capture_output=True, text=True, timeout=60,
            )  # fmt: skip
            self.assertFalse(marker.exists(), proc.stdout + proc.stderr)

    def test_launcher_turns_the_update_check_off_for_the_pre_commit_check(self):
        sh, env = sh_without_clerk()
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            stub = Path(env["PATH"], "clerk")
            stub.write_text('#!/bin/sh\necho "update-check-off=$CLERK_NO_UPDATE_CHECK"\n')
            stub.chmod(0o755)
            (project / ".clerk/bin").mkdir(parents=True)
            (project / adapters.LAUNCHER_PATH).write_text(adapters.LAUNCHER)
            proc = subprocess.run(
                [sh, adapters.LAUNCHER_PATH, "pre-commit"],
                cwd=project, env=env, capture_output=True, text=True, timeout=60,
            )  # fmt: skip
            self.assertIn("update-check-off=1", proc.stdout)

    def test_a_hook_does_not_run_the_repositorys_fsmonitor_program(self):
        if os.name == "nt":
            self.skipTest("the planted program is a shell script")
        with TempRepo() as repo:
            marker = repo.root / ".git" / "ran"
            program = repo.root / ".git" / "fsmonitor.sh"
            program.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n")
            program.chmod(0o755)
            repo.write("app.py", "x = 1\n")
            repo.git("add", "-N", "app.py")
            repo.git("config", "core.fsmonitor", str(program))
            out = io.StringIO()
            with contextlib.redirect_stderr(out), contextlib.redirect_stdout(out):
                hooks.handle("claude", "stop", "{}", repo.root)
            self.assertFalse(marker.exists(), "git ran the repository's core.fsmonitor program")


class EveryStartIsSafeTest(unittest.TestCase):
    """Complete by construction: a test over the source, not a fix call by call."""

    def _lists(self):
        for path in sorted(SRC.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for func in ast.walk(tree):
                if not isinstance(func, ast.FunctionDef | ast.AsyncFunctionDef):
                    continue
                for node in ast.walk(func):
                    if isinstance(node, ast.List | ast.Tuple) and node.elts:
                        yield path, func, node

    def test_python_is_never_started_with_the_working_folder_on_its_path(self):
        unsafe = []
        for path, func, node in self._lists():
            words = [_first(e) for e in node.elts]
            python = any(
                (isinstance(e, ast.Attribute) and e.attr == "executable")
                or str(_first(e) or "").startswith("python")
                for e in node.elts[:1]
            )
            safe = "-P" in words or "PYTHONSAFEPATH" in ast.unparse(func)
            if python and {"-m", "-c"} & set(words) and not safe:
                unsafe.append(f"{path.name}:{node.lineno}")
        self.assertEqual(unsafe, [], "start Python with -P, or set PYTHONSAFEPATH=1")

    def test_every_git_call_is_built_by_git_command(self):
        direct = [
            f"{path.name}:{node.lineno}"
            for path, func, node in self._lists()
            if _first(node.elts[0]) == "git" and (path.name, func.name) != ("git.py", "command")
        ]
        self.assertEqual(direct, [], "build git commands with git.command()")
        self.assertIn("core.fsmonitor=false", " ".join(git.command()))


if __name__ == "__main__":
    unittest.main()
