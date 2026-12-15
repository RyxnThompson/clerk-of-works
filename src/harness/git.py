"""Collect the set of changes to check from git."""

from __future__ import annotations

import contextlib
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


class GitError(RuntimeError):
    pass


@dataclass
class FileChange:
    path: str
    added: list[tuple[int, str]] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    deleted: bool = False

    @property
    def size(self) -> int:
        return len(self.added) + len(self.removed)


def succeeds(root: Path, *args: str) -> bool:
    """True when the git command exits 0. Output is discarded."""
    proc = subprocess.run(["git", *args], cwd=root, capture_output=True)
    return proc.returncode == 0


def run(root: Path, *args: str, check: bool = True) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and proc.returncode != 0:
        raise GitError(proc.stderr.strip() or f"git {' '.join(args)} failed")
    return proc.stdout


def is_repo(root: Path) -> bool:
    proc = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"], cwd=root, capture_output=True, text=True
    )
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def has_head(root: Path) -> bool:
    return bool(run(root, "rev-parse", "--verify", "-q", "HEAD", check=False).strip())


_DIFF_HEADER = re.compile(r"^diff --git a/(.+) b/(.+)$")


def parse_diff(diff: str) -> list[FileChange]:
    """Parse a unified diff (ideally -U0) into per-file added and removed lines."""
    changes: list[FileChange] = []
    current: FileChange | None = None
    in_header = False
    line_no = 0
    for raw in diff.splitlines():
        header = _DIFF_HEADER.match(raw)
        if header:
            current = FileChange(path=header.group(2))
            changes.append(current)
            in_header = True
            continue
        if current is None:
            continue
        if in_header:
            if raw == "+++ /dev/null":
                current.deleted = True
            elif (m := _HUNK.match(raw)) is not None:
                in_header = False
                line_no = int(m.group(1))
            continue
        if (m := _HUNK.match(raw)) is not None:
            line_no = int(m.group(1))
        elif raw.startswith("+"):
            current.added.append((line_no, raw[1:]))
            line_no += 1
        elif raw.startswith("-"):
            current.removed.append(raw[1:])
    return changes


def _untracked(root: Path) -> list[FileChange]:
    changes = []
    for rel in run(root, "ls-files", "--others", "--exclude-standard").splitlines():
        changes.append(_whole_file(root, rel))
    return changes


def _whole_file(root: Path, rel: str) -> FileChange:
    change = FileChange(path=rel)
    try:
        text = (root / rel).read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return change
    change.added = [(i, line) for i, line in enumerate(text.splitlines(), start=1)]
    return change


def collect(root: Path, mode: str, base: str | None = None) -> list[FileChange]:
    """Return file changes for a mode: staged, worktree, base or all."""
    if not is_repo(root):
        raise GitError("this folder is not a git repository yet; run `harness init --init-git`")
    diff_args = ["diff", "--no-color", "--no-ext-diff", "-U0", "--diff-filter=ACMRD"]
    if mode == "staged":
        ref = "HEAD" if has_head(root) else EMPTY_TREE
        return parse_diff(run(root, *diff_args, "--cached", ref))
    if mode == "worktree":
        ref = "HEAD" if has_head(root) else EMPTY_TREE
        return parse_diff(run(root, *diff_args, ref)) + _untracked(root)
    if mode == "base":
        if not base:
            raise GitError("--base needs a ref, for example origin/main")
        return parse_diff(run(root, *diff_args, f"{base}...HEAD"))
    if mode == "all":
        return [_whole_file(root, rel) for rel in run(root, "ls-files").splitlines()]
    raise GitError(f"unknown mode: {mode}")


@contextlib.contextmanager
def temp_worktree(root: Path, ref: str, prefix: str) -> Iterator[Path]:
    """A throwaway detached worktree at ``ref``, always removed afterwards."""
    work = Path(tempfile.mkdtemp(prefix=prefix))
    try:
        run(root, "worktree", "add", "-q", "--detach", str(work), ref)
        yield work
    finally:
        run(root, "worktree", "remove", "--force", str(work), check=False)
        shutil.rmtree(work, ignore_errors=True)
        run(root, "worktree", "prune", check=False)
