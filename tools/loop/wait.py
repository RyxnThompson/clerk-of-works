"""Wait for one step of an engineer and reviewer loop, then say what was found.

It reads GitHub through `gh` and writes nothing. The last line holds links, numbers and check
names only, never text from a comment. Blocks are read by the loop guard's own parser.
The arguments are in cli.py. Run it with: python3 -m tools.loop.wait --help
"""

import json
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from tools.loop_guard import rules

# Exit codes. 1 and 2 are left to Python and to wrong arguments.
FOUND, NOT_YET, STOPPED, UNREADABLE, COULD_NOT_READ = 0, 3, 4, 5, 6

FURTHEST = timedelta(minutes=8)  # so the wait ends before a tool call times out
EVERY = 60  # seconds between reads
IN_A_ROW = 3  # failed reads of one kind in the last turns, before "not yet" cannot be said
GRACE = timedelta(seconds=25)  # reads may run this far past the deadline
CALL = 20  # seconds one read may take
PAGE = 100
STOP = "LOOP STOPPED"
NO_GH = "gh is not installed"  # trying again cannot help
WHOLE = re.compile(r"0|[1-9][0-9]{0,8}")
PASSED = ("success", "neutral", "skipped")


@dataclass(frozen=True)
class Result:
    code: int
    line: str


class ReadError(Exception):
    """GitHub could not be read. The message is ours, never GitHub's."""


class Reader:
    """Reads one repository through `gh`. No read runs past `give_up_at`."""

    def __init__(self, repository: str, give_up_at: datetime, clock: Callable[[], datetime]):
        self.repository = repository
        self.give_up_at = give_up_at
        self.clock = clock

    def get(self, path: str):
        left = (self.give_up_at - self.clock()).total_seconds()
        if left <= 0:
            raise ReadError("out of time")
        command = ["gh", "api", f"repos/{self.repository}/{path}"]
        try:
            done = subprocess.run(
                command, capture_output=True, stdin=subprocess.DEVNULL, timeout=min(CALL, left)
            )
        except subprocess.TimeoutExpired:
            raise ReadError("gh took too long") from None
        except FileNotFoundError:
            raise ReadError(NO_GH) from None
        except OSError:
            raise ReadError("gh did not start") from None
        if done.returncode:
            status = re.search(rb"HTTP ([0-9]{3})", done.stderr)
            raise ReadError(f"HTTP {int(status[1])}" if status else "gh failed")
        try:
            return json.loads(done.stdout)
        except ValueError:
            raise ReadError("gh's answer was not JSON") from None

    def get_all(self, path: str, key: str = "") -> list[dict]:
        """Every item, from every page. `gh --paginate` can stop early without saying so."""
        items: list[dict] = []
        page = 1
        while True:
            join = "&" if "?" in path else "?"
            answer = self.get(f"{path}{join}per_page={PAGE}&page={page}")
            found = answer.get(key) if key and isinstance(answer, dict) else answer
            if not isinstance(found, list):
                raise ReadError("gh's answer was not a list")
            items += found
            if len(found) < PAGE:
                return items
            page += 1


def find_stop(reader: Reader, config: rules.Config, issue: int, since: datetime) -> str:
    """The link to a stop on the issue that is newer than the brief, or an empty string."""
    for comment in reader.get_all(f"issues/{issue}/comments"):
        entry = rules.comment_from_api(comment)
        trusted = entry.author in config.trusted_authors
        if trusted and entry.at > since and entry.body.startswith(STOP):
            return entry.url
    return ""


def check_ci(reader: Reader, config: rules.Config, commit: str) -> Result:
    checks = reader.get_all(f"commits/{commit}/check-runs", "check_runs")
    checks = [check for check in checks if check["name"] != config.own_check]
    names = {check["name"] for check in checks}
    waiting = {check["name"] for check in checks if check["status"] != "completed"}
    waiting |= set(config.required_checks) - names
    if waiting:
        return Result(NOT_YET, f"not yet: CI on {commit} waits for {_listed(waiting)}")
    failed = {check["name"] for check in checks if check["conclusion"] not in PASSED}
    # A required check that was skipped did not pass.
    passed = {check["name"] for check in checks if check["conclusion"] == "success"}
    failed |= set(config.required_checks) - passed
    if failed:
        return Result(FOUND, f"found: CI on {commit} finished, FAILED: {_listed(failed)}")
    return Result(FOUND, f"found: CI on {commit} finished, all passed")


def _listed(names: set[str]) -> str:
    text = ", ".join(sorted(names))
    return "".join(letter if letter.isprintable() else "?" for letter in text)


def check_review(
    reader: Reader, config: rules.Config, pull: int, commit: str, round_number: int
) -> Result:
    entries = [
        rules.review_from_api(review)
        for review in reader.get_all(f"pulls/{pull}/reviews")
        # A draft is not posted yet, but its own account can see it, and sessions share one.
        if review["state"] not in ("PENDING", "DISMISSED") and review["commit_id"] == commit
    ]
    entries = [entry for entry in entries if not rules.is_brief(entry)]
    reviews = rules.counted_reviews(entries, config.agent_authors)
    if reviews and not _usable(reviews[-1], commit):
        return Result(UNREADABLE, f"unreadable: the block of review {reviews[-1].url}")
    for review in reversed(reviews):
        if review.readable and review.block.get("round") == str(round_number):
            return Result(FOUND, f"found: review {review.url}")
    return Result(NOT_YET, f"not yet: no review of {commit} for round {round_number}")


def _usable(review: rules.Review, commit: str) -> bool:
    """True when the block can be read, gives its round, and names the commit it was posted on."""
    if not review.readable or "round" not in review.block:
        return False
    return rules.same_commit(review.block.get("head-reviewed", ""), commit)


def check_head(reader: Reader, config: rules.Config, issue: int, round_number: int) -> Result:
    ready, broken = [], []
    for pull in reader.get_all("pulls?state=open"):
        entry = rules.pull_from_api(pull, [], [], ci_green=False).description
        if entry.author not in config.agent_authors or rules.is_brief(entry):
            continue
        blocks = rules.blocks_in(entry.body, "loop-report")
        if all(block.get("issue") != str(issue) for block in blocks):
            continue
        head, block = pull["head"]["sha"], blocks[0]
        if len(blocks) > 1 or not _report_readable(block):
            broken.append(pull["html_url"])
        elif block["round"] == str(round_number) and rules.same_commit(block["head"], head):
            ready.append(f"PR {int(pull['number'])} head {head} {pull['html_url']}")
    if ready:
        return Result(FOUND, f"found: {'; '.join(ready)}")
    if broken:
        return Result(UNREADABLE, f"unreadable: the block of {' '.join(broken)}")
    return Result(NOT_YET, f"not yet: no head for issue {issue}, round {round_number}")


def _report_readable(block: rules.Fields) -> bool:
    head = block.get("head", "")
    known = head == "pending" or rules.same_commit(head, head)
    return known and bool(WHOLE.fullmatch(block.get("round", "")))


def wait(
    until: datetime,
    stop: Callable[[], str],
    answer: Callable[[], Result],
    clock: Callable[[], datetime],
    sleep: Callable[[float], None],
) -> Result:
    """Read both until there is an answer or the deadline passes. A stop comes first.

    "Not yet" is never said of a read that failed in each of the last turns. An answer that was
    found before the stops could be read is shown, but not as found.
    """
    never = {"stops", "answer"}  # not read even once, so no answer can be given yet
    failed: dict[str, list[str]] = {"stops": [], "answer": []}  # since the last good read
    latest = Result(NOT_YET, "")
    turns = 0
    while True:
        turns += 1
        try:
            link = _read(stop)
            _good("stops", never, failed)
            if link:
                return Result(STOPPED, f"stopped: {link}")
        except ReadError as error:
            failed["stops"].append(str(error))
        try:
            latest = _read(answer)
            _good("answer", never, failed)
        except ReadError as error:
            failed["answer"].append(str(error))
        if latest.code != NOT_YET and not never:
            return latest
        left = (until - clock()).total_seconds()
        if left <= 0 or any(NO_GH in failed[name] for name in never):
            break
        sleep(min(EVERY, left))
    enough = min(IN_A_ROW, turns)
    lost = [(name, errors[-1]) for name, errors in failed.items() if len(errors) >= enough]
    if lost:
        why = "; ".join(f"the {name} ({reason})" for name, reason in lost)
        if latest.code == FOUND:
            why += f"; seen but not confirmed: {latest.line.removeprefix('found: ')}"
        return Result(COULD_NOT_READ, f"could not read: {why}")
    return latest


def _read(read: Callable):
    try:
        return read()
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ReadError("GitHub's answer had an unexpected shape") from None


def _good(name: str, never: set[str], failed: dict[str, list[str]]) -> None:
    never.discard(name)
    failed[name].clear()


if __name__ == "__main__":
    from tools.loop import cli

    sys.exit(cli.main())
