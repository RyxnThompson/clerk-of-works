"""Test helpers. Fake secrets are assembled at runtime so this repository's
own secret scanning does not flag the test suite."""

from __future__ import annotations

import atexit
import functools
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

__all__ = [
    "FAKE_ANTHROPIC_KEY",
    "FAKE_AWS_KEY",
    "FAKE_GITHUB_TOKEN",
    "FAKE_NPM_TOKEN",
    "FAKE_OPENAI_KEY",
    "PRIVATE_KEY_HEADER",
    "TODO_WORD",
    "TeamRepos",
    "TempRepo",
]

FAKE_AWS_KEY = "AKIA" + "Q7RZ3MXK2LPV9NWT"
FAKE_GITHUB_TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
# Built at runtime so the repository's own secret scan stays clean (see AGENTS.md).
FAKE_ANTHROPIC_KEY = "sk-ant-" + "api03-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0"
FAKE_OPENAI_KEY = "sk-proj-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0U1v2"
FAKE_NPM_TOKEN = "npm_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6q7R8"
PRIVATE_KEY_HEADER = "-----BEGIN " + "RSA PRIVATE KEY-----"
TODO_WORD = "TO" + "DO"


def quiet_git(root: Path) -> None:
    """Stop git starting a `git maintenance` process after every commit, merge and fetch:
    a throwaway repository never needs one, and a process is slow to start on Windows."""
    git_dir = root / ".git" if (root / ".git").is_dir() else root
    with (git_dir / "config").open("a", encoding="utf-8", newline="\n") as config:
        config.write("[maintenance]\n\tauto = false\n")


def _scratch(prefix: str) -> Path:
    """A folder that lasts until the test process ends."""
    folder = tempfile.mkdtemp(prefix=prefix)
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    return Path(folder).resolve()


@functools.cache
def _get_template() -> Path:
    root = _scratch("clerk-template-")

    def _run(*args: str) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)

    _run("init", "-q", "-b", "main")
    quiet_git(root)
    for sample in (root / ".git" / "hooks").glob("*.sample"):  # fewer files in every copy
        sample.unlink()
    _run("config", "user.email", "test@example.com")
    _run("config", "user.name", "Test")
    (root / "README.md").write_text("# test\n", encoding="utf-8")
    _run("add", ".")
    _run("commit", "-q", "-m", "init")
    return root


class TempRepo:
    """A throwaway git repository with one initial commit, or a copy of ``like``.

    A copy costs no git process, so a class whose tests change the repository can
    prepare it once in ``setUpClass`` and give each test its own copy.
    """

    def __init__(self, init_git: bool = True, like: TempRepo | None = None) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        if like is not None or init_git:
            source = like.root if like is not None else _get_template()
            shutil.copytree(source, self.root, dirs_exist_ok=True, symlinks=True)

    def __enter__(self) -> TempRepo:
        return self

    def __exit__(self, *exc: object) -> None:
        self._tmp.cleanup()

    def git(self, *args: str, data: str | None = None) -> str:
        if data is not None:  # as bytes: text mode would turn "\n" into "\r\n" on Windows
            done = subprocess.run(
                ["git", *args], cwd=self.root, check=True, capture_output=True, input=data.encode()
            )
            return done.stdout.decode()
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


def _clone(base: Path, who: str) -> TempRepo:
    subprocess.run(["git", "clone", "-q", str(base / "origin.git"), str(base / who)], check=True)
    repo = TempRepo(init_git=False)
    repo.root = base / who
    quiet_git(repo.root)
    repo.git("config", "user.email", f"{who}@example.com")
    repo.git("config", "user.name", who)
    return repo


@functools.cache
def _get_team_template() -> Path:
    """The folder TeamRepos copies: a bare origin and two clones that share one commit."""
    base = _scratch("clerk-team-template-")
    origin = base / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    quiet_git(origin)
    alice, bob = _clone(base, "alice"), _clone(base, "bob")
    alice.write("README.md", "# test\n")
    alice.git("add", ".")
    alice.git("commit", "-q", "-m", "init")
    alice.git("push", "-q", "origin", "main")
    bob.git("pull", "-q", "origin", "main")
    for sample in base.glob("*/**/hooks/*.sample"):  # fewer files in every copy
        sample.unlink()
    return base


class TeamRepos:
    """A bare origin with two clones, so tests see remote-only branches."""

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name).resolve()
        shutil.copytree(_get_team_template(), base, dirs_exist_ok=True)
        self.origin = base / "origin.git"
        self.alice = self._opened(base / "alice")
        self.bob = self._opened(base / "bob")

    def _opened(self, root: Path) -> TempRepo:
        """The copied clone at ``root``, with its remote pointing at this copy's origin."""
        repo = TempRepo(init_git=False)
        repo.root = root
        repo.git("config", "remote.origin.url", str(self.origin))
        return repo

    def bob_pushes(self, branch: str, files: dict[str, str]) -> None:
        """Create a branch from bob with the given files and push it."""
        self.bob.git("checkout", "-q", "-B", branch, "origin/main")
        for rel, text in files.items():
            self.bob.write(rel, text)
        self.bob.git("add", ".")
        self.bob.git("commit", "-q", "-m", branch)
        self.bob.git("push", "-q", "origin", branch)
        self.alice.git("fetch", "-q")

    def __enter__(self) -> TeamRepos:
        return self

    def __exit__(self, *exc: object) -> None:
        self._tmp.cleanup()


# The hook launcher is a POSIX shell script. On Windows, `sh` comes with Git for
# Windows, but it may not be on PATH where Python runs the tests.
SH = shutil.which("sh") or ("/bin/sh" if os.path.exists("/bin/sh") else None)


def sh_without_clerk() -> tuple[str, dict[str, str]]:
    """The shell, and an environment where the clerk looks uninstalled.

    On Linux and macOS, PATH holds only a folder with a link to `sh`, because the
    shell's own folder (/usr/bin) may hold a Python that can import the clerk.
    On Windows, Git's `sh` needs the files beside it, and that folder holds no
    Python. Skips the test if there is no shell.
    """
    if SH is None:
        raise unittest.SkipTest("no POSIX shell available")
    if os.name == "nt":
        folder = os.path.dirname(SH)
    else:
        folder = tempfile.mkdtemp(prefix="clerk-sh-")
        atexit.register(shutil.rmtree, folder, ignore_errors=True)
        os.symlink(SH, os.path.join(folder, "sh"))
    env = {"PATH": folder}
    if "SYSTEMROOT" in os.environ:  # Windows processes need it to start
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    return SH, env
