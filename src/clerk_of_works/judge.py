"""`clerk judge`: does a build pass the approved copy of its tests, with no way to change how it is
judged? So far it finds a changed test file, and tests that cannot be judged (`judge_read`). It runs
nothing, so it never says `passes:`."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

from clerk_of_works import git, judge_read
from clerk_of_works.findings import shown

REFUSED, COULD_NOT_JUDGE = "refused:", "could not judge:"
EXITS = {REFUSED: 3, COULD_NOT_JUDGE: 6}
TOPS = ("tests", "test")  # folders that hold tests alone, so that one can be swapped whole
NOT_THE_BUILD = (
    "This is not the build's fault. Approved tests may import only Python's own modules and their "
    "own folder, and start the build only with subprocess."
)


class Answer(Exception):
    """One of the answers, raised as soon as it is known."""

    def __init__(self, word: str, first: str, *more: str):
        super().__init__(first)
        self.word, self.lines = word, [f"{word} {first}", *more]


class Case:
    """One build, and the approved tests it is judged by."""

    def __init__(self, root: Path, args):
        self.root, self.tests = root, args.tests
        self.until = time.monotonic() + args.limit
        self.top = args.tests.split("/")[0]
        self.approved, self.build = self.find(args.approved), self.find(args.build)
        self.about = f"Build {self.build[:10]}, tests approved in {self.approved[:10]}."
        words = ("merge-base", "--is-ancestor", "--end-of-options", self.approved, args.base)
        if git.run_with_code(root, *words)[0] != 0:
            raise self.unjudged(f"the approved commit is not in {args.base}")
        self.old, self.new = self.list(self.approved), self.list(self.build)
        if self.old.get(self.tests, "")[:3] != "100":
            raise self.unjudged(f"the approved commit has no file {self.tests}")
        self.source = self.read(self.old[self.tests])

    def find(self, name: str) -> str:
        words = ("rev-parse", "--verify", "-q", "--end-of-options", f"{name}^{{commit}}")
        code, said = git.run_with_code(self.root, *words)
        if code != 0:
            raise Answer(COULD_NOT_JUDGE, f"there is no commit {name} here.")
        return said.strip()

    def unjudged(self, why: str, *more: str) -> Answer:
        return Answer(COULD_NOT_JUDGE, f"{why}. {self.about}", *more)

    def git(self, *words: str) -> bytes:
        done = subprocess.run(
            git.command(*words),
            cwd=self.root,
            env={**os.environ, "GIT_NO_REPLACE_OBJECTS": "1"},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=max(0, self.until - time.monotonic()),
        )
        if done.returncode:
            raise git.GitError(done.stderr.decode("utf-8", "replace").strip())
        return done.stdout

    def list(self, commit: str) -> dict[str, str]:
        """The mode and id of every file in a commit, by its name."""
        listed = self.git("ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0")[:-1]
        return {os.fsdecode(x.split(b"\t", 1)[1]): x.split(b"\t")[0].decode() for x in listed}

    def read(self, entry: str) -> bytes:
        return self.git("cat-file", "blob", entry.split()[-1])

    def compare(self) -> None:
        """Refuse a build that changed the approved test file, but for its marks."""
        old, new = self.old[self.tests], self.new.get(self.tests, "")
        if new[:6] == old[:6] and judge_read.only_marks_gone(self.source, self.read(new)):
            return
        how = "changed" if new else "removed"
        raise Answer(REFUSED, f"the build {how} {self.tests}, the approved tests. {self.about}")


def judge(root: Path, args) -> Answer:
    case = Case(root, args)
    case.compare()
    if case.top not in TOPS or not case.tests.endswith(".py"):
        raise case.unjudged(f"{case.tests} is not a Python file in {TOPS[0]}/, at the top")
    _, problem = judge_read.read_tests(case.tests, set(case.old), lambda f: case.read(case.old[f]))
    if problem:
        raise case.unjudged(problem, NOT_THE_BUILD)
    return case.unjudged("this version cannot isolate programs yet, so it ran no test")


def answer(root: Path, args) -> tuple[list[str], int]:
    """What to print, the answer first, and the exit code: 3 refused, 6 could not judge."""
    try:
        said = judge(root, args)
    except Answer as early:
        said = early
    except subprocess.TimeoutExpired:
        said = Answer(COULD_NOT_JUDGE, f"{args.tests} ran out of time ({args.limit} seconds).")
    except (git.GitError, OSError, ValueError, OverflowError) as error:
        said = Answer(COULD_NOT_JUDGE, f"{args.tests}: {error}")
    return [shown(line) for line in said.lines], EXITS[said.word]
