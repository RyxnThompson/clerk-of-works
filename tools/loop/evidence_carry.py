"""When a result from an earlier commit still holds: only main was added since.

Git alone answers, and whatever it cannot give is a reason to run every step. The rule itself is
the loop guard's, in history.py, and every name is in carry.toml. This file must not import
evidence.py, which `python -m` loads a second time.
"""

import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from tools.loop_guard.history import History, Unreadable
from tools.main_check.settings import matches

from clerk_of_works import git

FILE = Path(__file__).with_name("carry.toml")
NOTHING = "nothing is carried, run every step: "
CI, CARRIED = "ci", "carried"  # what a kept result says when its step did not run on its commit
FULL = re.compile(r"[0-9a-f]{40}")
_COMPARE = re.compile(r"compare/([0-9a-f]+)\.\.\.([0-9a-f]+)\?per_page=1")
_TREE = re.compile(r"git/trees/([0-9a-f]+)\?recursive=1")


class CannotCarry(Exception):
    """The settings cannot be used. The message is ours."""


@dataclass(frozen=True)
class Settings:
    carried: list[str]  # steps whose result is kept
    defining: list[str]  # path patterns: what defines the checks
    ci: dict[str, list[str]]  # each gate that is left to CI, and the checks that show it

    def field(self, source: str) -> str:
        """What the block says under `carried:`."""
        return ", ".join(f"{step} from {source}" for step in self.carried)


def settings() -> Settings:
    try:
        found = Settings(**tomllib.loads(FILE.read_text(encoding="utf-8")))
        lists = (found.carried, found.defining, *found.ci.values())
    except (OSError, ValueError, TypeError, AttributeError) as error:
        raise CannotCarry(f"{FILE.name} could not be read ({type(error).__name__})") from None
    # No check at all would count as "every check passed", and a word is read letter by letter.
    good = found.ci and all(isinstance(names, list) and names for names in lists)
    if not good or not all(isinstance(name, str) and name for names in lists for name in names):
        raise CannotCarry(f"{FILE.name} holds a setting that is empty or of the wrong kind")
    return found


def objection(names: Settings, root: Path, source: str, commit: str, base: str) -> str:
    """Why a result from `source` does not hold for `commit`, or an empty string if it does.
    `base` is the newest commit of main that `commit` holds."""
    if not FULL.fullmatch(source):
        return "it takes a full commit id"
    history = History(_from_git(root), newest=base)
    try:
        if not history.only_main_was_added(source, commit):
            return f"git does not show that only main was added since {source}, in other files"
        # Without renames, a moved file is here by both its names.
        words = ("diff-tree", "-r", "-z", "--no-renames", "--ignore-submodules=none", "--name-only")
        changed = git.run(root, "--no-replace-objects", *words, base, commit).split("\0")[:-1]
    except (Unreadable, git.GitError) as error:
        return f"git could not show what was added since {source}: {error}"
    # With the slash, a link that stands where such a folder would be counts too.
    own = [path for path in changed if matches(path, names.defining)
           or matches(f"{path}/", names.defining)]  # fmt: skip
    if own:
        return f"the branch changes what defines the checks: {', '.join(map(repr, own))}"
    return ""


def _from_git(root: Path) -> Callable[[str], dict]:
    """Answers the reads of `History` from this checkout, in the shape that it knows."""

    def get(path: str) -> dict:
        try:
            if asked := _COMPARE.fullmatch(path):
                return {"merge_base_commit": {"sha": git.merge_base(root, *asked.groups())}}
            if asked := _TREE.fullmatch(path):
                return {"truncated": False, "tree": _tree(root, asked[1])}
        except git.GitError as error:
            raise Unreadable(str(error)) from None
        raise Unreadable("git has no answer to this")

    return get


def _tree(root: Path, commit: str) -> list[dict[str, str]]:
    listed = git.run(root, "--no-replace-objects", "ls-tree", "-r", "-z", "--full-tree", commit)
    if "\ufffd" in listed or "\n" in listed:  # two such names could read alike
        raise Unreadable("a file's name is not UTF-8, or holds a line break")
    found = []
    for line in listed.split("\0")[:-1]:
        about, _, path = line.partition("\t")
        mode, kind, sha = about.split()
        found.append({"path": path, "mode": mode, "type": kind, "sha": sha})
    return found
