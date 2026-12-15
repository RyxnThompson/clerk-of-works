"""Test helpers. Fake secrets are assembled at runtime so this repository's
own secret scanning does not flag the test suite."""

from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

FAKE_AWS_KEY = "AKIA" + "Q7RZ3MXK2LPV9NWT"
FAKE_GITHUB_TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
PRIVATE_KEY_HEADER = "-----BEGIN " + "RSA PRIVATE KEY-----"
TODO_WORD = "TO" + "DO"


class TempRepo:
    """A throwaway git repository with one initial commit."""

    def __init__(self, init_git: bool = True) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        if init_git:
            self.git("init", "-q", "-b", "main")
            self.git("config", "user.email", "test@example.com")
            self.git("config", "user.name", "Test")
            self.write("README.md", "# test\n")
            self.git("add", ".")
            self.git("commit", "-q", "-m", "init")

    def __enter__(self) -> TempRepo:
        return self

    def __exit__(self, *exc: object) -> None:
        self._tmp.cleanup()

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=self.root, check=True, capture_output=True, text=True
        ).stdout

    def write(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def stage(self, rel: str, text: str) -> None:
        self.write(rel, text)
        self.git("add", "-f", rel)


# The hook launcher is a POSIX shell script. On Windows, `sh` comes with Git for
# Windows, but it may not be on PATH where Python runs the tests.
SH = shutil.which("sh") or ("/bin/sh" if os.path.exists("/bin/sh") else None)


def sh_without_harness() -> tuple[str, dict[str, str]]:
    """The shell, and an environment where the harness looks uninstalled.

    On Linux and macOS, PATH holds only a folder with a link to `sh`, because the
    shell's own folder (/usr/bin) may hold a Python that can import the harness.
    On Windows, Git's `sh` needs the files beside it, and that folder holds no
    Python. Skips the test if there is no shell.
    """
    if SH is None:
        raise unittest.SkipTest("no POSIX shell available")
    if os.name == "nt":
        folder = os.path.dirname(SH)
    else:
        folder = tempfile.mkdtemp(prefix="harness-sh-")
        atexit.register(shutil.rmtree, folder, ignore_errors=True)
        os.symlink(SH, os.path.join(folder, "sh"))
    env = {"PATH": folder}
    if "SYSTEMROOT" in os.environ:  # Windows processes need it to start
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    return SH, env
