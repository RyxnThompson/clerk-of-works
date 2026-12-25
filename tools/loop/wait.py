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
from datetime import UTC, datetime, timedelta

from tools.loop_guard import guard, rules
from tools.loop_guard.history import History, Unreadable

# Exit codes. 1 and 2 are left to Python and to wrong arguments.
FOUND, NOT_YET, STOPPED, UNREADABLE, COULD_NOT_READ = 0, 3, 4, 5, 6

FURTHEST = timedelta(minutes=8)  # so the wait ends before a tool call times out
EVERY = 60  # seconds between reads
IN_A_ROW = 3  # failed reads of one kind in the last turns, before "not yet" cannot be said
GRACE = timedelta(seconds=25)  # reads may run this far past the deadline
CALL = 20  # seconds one read may take
PAGE = 100
EVER = datetime.min.replace(tzinfo=UTC)  # before anything on GitHub
STOP = "LOOP STOPPED"
NO_GH = "gh is not installed"  # trying again cannot help
WHOLE = re.compile(r"0|[1-9][0-9]{0,8}")
FULL = re.compile(r"[0-9a-f]{40}")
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


def find_stop(
    reader: Reader,
    config: rules.Config,
    issue: int,
    since: datetime,
    asked_at: datetime = EVER,
) -> str:
    """The link to a stop on the issue that is newer than the brief and not older than the owner's
    newest request, or an empty string."""
    for comment in reader.get_all(f"issues/{issue}/comments"):
        entry = rules.comment_from_api(comment)
        trusted = entry.author in config.trusted_authors
        current = entry.at > since and entry.at >= asked_at
        if trusted and current and entry.body.startswith(STOP):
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


# region After `ready`


@dataclass(frozen=True)
class HandOver:
    """What the engineer handed over last. `answered` is the number of the owner's request that
    it answered, or 0."""

    issue: int
    since: datetime
    pull: int
    commit: str
    answered: int = 0


def check_after(reader: Reader, config: rules.Config, over: HandOver) -> Result:
    """Everything that has happened since `ready`, on one line. Any failed read raises, unless
    the pull request is merged or closed: that is the whole answer, whatever else is true."""
    # Main comes before the pull request: read after it, main could already hold a merge of this
    # pull request, which would then be reported as main having moved.
    newest: str | ReadError
    try:
        newest = _read(lambda: _commit_id(reader.get("commits/main")))
    except ReadError as error:
        newest = error
    pull = reader.get(f"pulls/{over.pull}")
    if pull["merged"]:
        return Result(FOUND, "found: merged")
    if pull["state"] != "open":
        return Result(FOUND, "found: closed")
    if isinstance(newest, ReadError):
        raise newest
    return _while_open(reader, config, over, pull, newest)


def _while_open(
    reader: Reader, config: rules.Config, over: HandOver, pull: dict, newest: str
) -> Result:
    head = _commit_id(pull["head"])
    behind = reader.get(f"compare/{head}...{newest}?per_page=1")["ahead_by"] > 0
    reviews = reader.get_all(f"pulls/{over.pull}/reviews")
    requests, still_open = _owner_requests(reviews, config, over.answered)
    # A stop from before the owner's newest request is over: they have seen it.
    asked_at = max((entry.at for entry in requests), default=EVER)
    if link := find_stop(reader, config, over.issue, over.since, asked_at):
        return Result(STOPPED, f"stopped: {link}")
    found = []
    if still_open:
        found.append(f"asks for changes {' '.join(entry.url for entry in still_open)}")
    link = _not_ready(reviews, config, over.commit, pull["html_url"])
    if link and not _only_main_was_added(reader, config, over, (pull, reviews), newest):
        found.append(f"not ready {link}")
    if head != over.commit:
        found.append(f"another commit {head}")
    if behind:
        found.append(f"main has moved {newest}")
    if found:
        return Result(FOUND, f"found: {'; '.join(found)}")
    return Result(NOT_YET, f"not yet: nothing new on PR {over.pull} at {over.commit}")


def _commit_id(item: dict) -> str:
    if not FULL.fullmatch(item["sha"]):
        raise ValueError("not a full commit id")
    return item["sha"]


def _owner_requests(
    reviews: list[dict], config: rules.Config, answered: int
) -> tuple[list[rules.Entry], list[rules.Entry]]:
    """Every request for changes by an owner, and those still open, both oldest first.

    An owner is a trusted account that no agent uses. A request is closed by their own later
    approval, or when it or a newer one is the request that was answered.
    """
    owners = set(config.trusted_authors) - set(config.agent_authors)
    requests, still_open = [], []
    # A draft has no time yet, so it goes before the sort. Times are whole seconds; ids rise.
    posted = [review for review in reviews if review["state"] != "PENDING"]
    for review in sorted(posted, key=lambda one: (one["submitted_at"], one["id"])):
        entry = rules.review_from_api(review)
        if entry.author not in owners:
            continue
        asked = entry.state == "CHANGES_REQUESTED"
        # GitHub no longer says what a dismissed review was, but only a request is ever answered.
        is_answered = review["id"] == answered and (asked or entry.state == "DISMISSED")
        if asked or is_answered:
            requests.append(entry)
            still_open.append(entry)
            if is_answered:
                still_open.clear()
        elif entry.state == "APPROVED":
            still_open.clear()
    return requests, still_open


def _not_ready(reviews: list[dict], config: rules.Config, commit: str, pull_url: str) -> str:
    """The link to the loop's newest review unless it says ready for this commit. The pull
    request's own link when there is no review at all."""
    newest = _newest_of_the_loop(reviews, config)
    if newest is None:
        return pull_url
    return "" if newest.says_ready_for(commit) else newest.url


def _newest_of_the_loop(reviews: list[dict], config: rules.Config) -> rules.Review | None:
    entries = [rules.review_from_api(one) for one in reviews if one["state"] != "PENDING"]
    entries = [entry for entry in entries if not rules.is_brief(entry)]
    return next(reversed(rules.counted_reviews(entries, config.agent_authors)), None)


def _only_main_was_added(
    reader: Reader,
    config: rules.Config,
    over: HandOver,
    read: tuple[dict, list[dict]],
    newest: str,
) -> bool:
    """Whether the guard's own rule passes the commit handed over, although no review is of it:
    it adds only main to a reviewed one. The label is not asked, as it can be a run behind.
    A read that fails shows nothing, so the answer is then no."""

    def get(path: str) -> dict:
        try:
            return reader.get(path)
        except ReadError as error:
            raise Unreadable(str(error)) from None

    pull, reviews = read
    loops = _newest_of_the_loop(reviews, config)
    if loops is None or not loops.stands or loops.commit == over.commit:
        return False
    pull = pull | {"head": {"sha": over.commit}}
    reviews = [one for one in reviews if one["state"] != "PENDING"]
    try:
        comments = reader.get_all(f"issues/{over.pull}/comments")
        given = rules.pull_from_api(pull, reviews, comments, ci_green=True)
        if not rules.is_ready(given, config, History(get, newest=newest)):
            return False
        checks = reader.get_all(f"commits/{over.commit}/check-runs", "check_runs")
        # It can wait for the owner, and whether a review is needed does not wait for them.
        checks = [one for one in checks if not guard.is_decider(one)]
        return guard.ci_green(checks, config.own_check, config.required_checks)
    except (ReadError, KeyError, TypeError, ValueError, AttributeError):
        return False


def wait_after(
    until: datetime,
    look: Callable[[], Result],
    clock: Callable[[], datetime],
    sleep: Callable[[float], None],
) -> Result:
    """Look until something is found or the deadline passes. The last look is the answer, so if
    it failed, no earlier look can make it "not yet"."""
    while True:
        try:
            result = _read(look)
        except ReadError as error:
            result = Result(COULD_NOT_READ, f"could not read: {error}")
        left = (until - clock()).total_seconds()
        if result.code in (FOUND, STOPPED) or left <= 0 or NO_GH in result.line:
            return result
        sleep(min(EVERY, left))


# endregion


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
