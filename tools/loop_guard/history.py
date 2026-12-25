"""How main, a pull request and their files relate: what a review can still vouch for.

It asks through a `get` that the caller gives, so it knows no network. `get` returns the answer
to one read, or raises Unreadable. Nothing here turns a failed read into "nothing changed".
"""

import re
import urllib.parse
from collections.abc import Callable

# A review does not judge these, so they may differ from what a clean merge gives.
TASK_NOTES = ".clerk/state/"
_COMMIT = re.compile(r"[0-9a-f]{7,40}")
_FULL = re.compile(r"[0-9a-f]{40}")

Files = dict[str, tuple[str, str]]  # each path's mode and the id of its content


class Unreadable(Exception):
    """Main, or how the commits compare, could not be read."""


class Absent(Unreadable):
    """It was read, and there is no such thing: an answer, and trying again gives no other."""


class History:
    """One main, and the commits compared with it. Nothing is asked for twice, a read that
    failed included: `get` has tried it often enough."""

    def __init__(
        self,
        get: Callable[[str], dict],
        branch: str = "main",
        clashes: Callable[[], bool | None] = lambda: None,
        newest: str = "",
    ) -> None:
        self._get = get
        self._branch = branch
        self._newest = newest  # when the caller has read it already
        self._answers: dict[str, dict | Unreadable] = {}
        # Whether a read failed. Some answers here are then "no", which is safe for a label, but a
        # caller that must not mistake it for a real "no" has to look.
        self.failed = False
        self.clashes = clashes  # whether main can be brought in without a clash; None: not known

    def _read(self, path: str) -> dict:
        if path not in self._answers:
            try:
                self._answers[path] = self._get(path)
            except Unreadable as error:
                self._answers[path] = error
        answer = self._answers[path]
        if isinstance(answer, Unreadable):
            self.failed = self.failed or not isinstance(answer, Absent)
            raise answer
        return answer

    def newest(self) -> str:
        """Main's newest commit."""
        if not self._newest:
            self._newest = self._commit(
                f"git/ref/heads/{urllib.parse.quote(self._branch)}", "object"
            )
        return self._newest

    def merge_base(self, one: str, other: str) -> str:
        """The newest commit that both hold."""
        # An id may come from a review's text, and it becomes part of an address.
        if not (_COMMIT.fullmatch(one) and _COMMIT.fullmatch(other)):
            raise Unreadable("not a commit id")
        return self._commit(f"compare/{one}...{other}?per_page=1", "merge_base_commit")

    def main_held_by(self, commit: str) -> str:
        """The newest commit of main that this commit holds."""
        return self.merge_base(self.newest(), commit)

    def holds(self, commit: str, part: str) -> bool:
        return self.merge_base(part, commit) == part

    def main_came_in_between(self, before: str, after: str) -> bool:
        """True when `after` is shown to hold a newer commit of main than `before` does."""
        try:
            old, new = self.main_held_by(before), self.main_held_by(after)
            return old != new and self.holds(new, old)
        except Unreadable:
            return False

    def only_main_was_added(self, reviewed: str, head: str) -> bool:
        """True when `head` is shown to be `reviewed` with main's newest commit brought in, every
        file as a clean merge leaves it, and no file changed on both sides."""
        newest = self.newest()
        base = self.main_held_by(reviewed)
        if base == newest or not (self.holds(head, newest) and self.holds(head, reviewed)):
            return False
        try:
            before, ours, mains, result = map(self._files, (base, reviewed, newest, head))
        except Unreadable:
            return False
        for path in before.keys() | ours.keys() | mains.keys() | result.keys():
            if path.startswith(TASK_NOTES):
                continue
            was, our, main = before.get(path), ours.get(path), mains.get(path)
            if was not in (our, main):
                return False  # changed on both sides, even if alike
            if result.get(path) != (our if main == was else main):
                return False
        return True

    def _files(self, commit: str) -> Files:
        answer = self._read(f"git/trees/{commit}?recursive=1")
        try:
            if answer["truncated"] is not False:
                raise Unreadable("the list of files is cut short")
            entries = [entry for entry in answer["tree"] if entry["type"] != "tree"]
            return {entry["path"]: (entry["mode"], entry["sha"]) for entry in entries}
        except (KeyError, TypeError) as error:
            self.failed = True
            raise Unreadable("the list of files has an unexpected shape") from error

    def _commit(self, path: str, key: str) -> str:
        """The commit that one read names."""
        answer = self._read(path)
        try:
            commit = answer[key]["sha"]
            if _FULL.fullmatch(commit):
                return commit
        except (KeyError, TypeError) as error:
            self.failed = True
            raise Unreadable("an answer has an unexpected shape") from error
        self.failed = True
        raise Unreadable("an answer names no full commit id")
