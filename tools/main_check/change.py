"""What a change does, asked of git, which reads commits and never runs or checks out the change."""

import os
import re
import subprocess
from pathlib import Path

from tools.main_check.settings import Settings, Trouble, matches

SECONDS = 120
# The kinds of change that a person decides on, in the order they are shown.
CHECKS, JUDGE = "what defines the checks", "the judge's own code"
TESTS, CLAIMS = "existing tests", "accepted findings"


class Change:
    def __init__(self, checkout: Path, main: str, commit: str) -> None:
        self._checkout = checkout
        self.main = main
        self.commit = commit

    def _git(self, *command: str, fine: tuple[int, ...] = (0,)) -> tuple[int, str]:
        env = os.environ | {"GIT_NO_REPLACE_OBJECTS": "1", "GIT_OPTIONAL_LOCKS": "0"}
        try:
            done = subprocess.run(
                ["git", "--no-pager", *command],
                cwd=self._checkout,
                env=env,
                capture_output=True,
                timeout=SECONDS,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise Trouble(f"git {command[0]} did not run or finish") from None
        if done.returncode not in fine:
            raise Trouble(f"git {command[0]} failed: is the commit in the checkout?")
        return done.returncode, done.stdout.decode("utf-8", "backslashreplace")

    def holds_main(self) -> bool:
        code, _ = self._git("merge-base", "--is-ancestor", self.main, self.commit, fine=(0, 1))
        return code == 0

    def to_decide(self, settings: Settings) -> dict[str, list[str]]:
        """Each kind of change that needs a person, with its files or lines, quoted."""
        found: dict[str, list[str]] = {CHECKS: [], JUDGE: [], TESTS: [], CLAIMS: []}
        for how, path in self._files():
            if matches(path, settings.defining):
                found[CHECKS].append(f"{quoted(path)} ({how})")
            if matches(path, settings.judge):
                found[JUDGE].append(f"{quoted(path)} ({how})")
            if matches(path, settings.tests) and how != "added":
                found[TESTS].append(f"{quoted(path)} ({how})")
        for name in settings.claims:
            found[CLAIMS] += [f"{quoted(name)}: {quoted(line)}" for line in self._trailers(name)]
        return {kind: items for kind, items in found.items() if items}

    def _files(self) -> list[tuple[str, str]]:
        # No renames: a file that moves is one deleted and one added. The last option is against
        # a .gitmodules file, which can hide a submodule's change.
        options = ("-r", "-z", "--name-status", "--no-renames", "--ignore-submodules=none")
        _, out = self._git("diff-tree", *options, self.main, self.commit)
        words = out.split("\0")[:-1]
        how = {"A": "added", "D": "deleted"}
        return [
            (how.get(word, "changed"), path)
            for word, path in zip(words[::2], words[1::2], strict=True)
        ]

    def _trailers(self, name: str) -> list[str]:
        """The values of this trailer in the change's commits, as git and so Clerk reads them."""
        form = f"--format=%(trailers:key={name},valueonly,separator=%x0a)"
        _, out = self._git("log", "-z", form, f"{self.main}..{self.commit}")
        return [line for line in re.split(r"[\0\n]", out) if line.strip()]


def quoted(text: str) -> str:
    """Text from the change as one line of plain characters, in a code span it cannot end."""
    return "`" + text.encode("unicode_escape").decode("ascii").replace("`", "\\x60") + "`"
