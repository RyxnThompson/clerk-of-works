"""The loop guard's rule: a pull request's recorded blocks in, labels and one comment out.

Nothing here touches the network. Review text is untrusted: it is matched against fixed
patterns, and no part of it reaches a label or comment except whole numbers.
"""

import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

MARKER = "<!-- loop-guard -->"
UNREADABLE = (
    "**Convergence rule:** the newest review has no readable `loop-review` block, so it counts as "
    "not converging. It needs one block with `verdict` exactly `ready` or `changes`, `blocking` a "
    "whole number (0 when ready) and `round`, if given, a whole number. Please edit the review, or "
    "submit a new one, with the corrected block."
)
PREVIOUS_UNREADABLE = (
    "**Convergence rule:** the review before the newest has no readable `loop-review` block, so "
    "nothing shows that the blocking count fell."
)
NOT_FALLING = (
    "**Convergence rule:** a fix round goes ahead only if the blocking count strictly fell. "
    "It went from {before} to {after}."
)
TOO_MANY_ROUNDS = (
    "**Convergence rule:** {changes} reviews have asked for changes. "
    "The limit is {limit} fix rounds."
)
NO_REPORT = (
    "**Brief rule:** no `loop-report` block in the description or a comment, so nothing links to "
    "the brief."
)
BRIEF = "**Brief rule:** the newest `{kind}` block must link to its brief. {why}"
NO_LINK = "Its `brief:` is missing or is not a link to one GitHub comment."
NO_COMMENT = "The linked comment does not exist."
ELSEWHERE = (
    "The linked comment is not on the block's issue or this pull request, in this repository."
)
NOT_A_BRIEF = "The linked comment is not a brief posted by a trusted account."
GUARD = (
    "**Guard rule:** the newest `loop-report` does not say its guard was `installed from main`. "
    "CI still judges this pull request with main's Clerk."
)
MALFORMED = "**Block format:** `{key}` in the newest `{kind}` is missing or malformed. Use {want}."
NEEDS_PERSON = "This pull request needs a person to decide what happens next."
NOTES_ONLY = "Notes only. Nothing is blocked."
CLEARED = "Nothing needs attention now. Earlier notes here are cleared."
FOOTER = (
    "The rules are in `tools/loop_guard/config.toml`. "
    "The guard never removes `loop:escalated`; a person does."
)

BRIEF_HEADER = "**Brief `brief-"
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
_KEY = re.compile(r"[a-z][a-z0-9-]*")
_WHOLE = re.compile(r"[0-9]{1,6}")
_LINK = re.compile(
    r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/(?:issues|pull)/([0-9]{1,9})"
    r"#issuecomment-([0-9]{1,18})"
)
_FROM_MAIN = re.compile(r"(?<!not )\binstalled from main(?![\w/-])", re.IGNORECASE)
_NUMBER = (_WHOLE, "a whole number")
_FINDINGS = re.compile(r"high=[0-9]+ medium=[0-9]+ low=[0-9]+ nit=[0-9]+")
# Fields reported in a comment when malformed. Unknown fields are ignored.
_OTHER_FIELDS = {
    "loop-review": {
        "pr": _NUMBER,
        "issue": _NUMBER,
        "head-reviewed": (re.compile(r"[0-9a-f]{7,40}"), "a commit id"),
        "findings": (_FINDINGS, "`high=0 medium=0 low=0 nit=0`"),
    },
    "loop-report": {"issue": _NUMBER, "round": _NUMBER},
}

Fields = dict[str, str]


@dataclass(frozen=True)
class Config:
    max_fix_rounds: int
    trusted_authors: list[str]
    exempt_authors: list[str]
    former_repositories: list[str]
    comment_author: str
    own_check: str
    exempt_before: dict[str, datetime]
    labels: dict[str, str]


@dataclass(frozen=True)
class Entry:
    """A review or comment. `commit` and `state` are a review's; `issue` is a comment's."""

    author: str
    at: datetime
    body: str
    commit: str = ""
    state: str = ""
    issue: int = 0


@dataclass(frozen=True)
class Pull:
    number: int
    author: str
    created_at: datetime
    head: str
    body: str
    reviews: tuple[Entry, ...]
    comments: tuple[Entry, ...]
    ci_green: bool


@dataclass(frozen=True)
class Decision:
    """`problems` need a person. `notes` are for information."""

    labels: frozenset[str]
    problems: tuple[str, ...]
    notes: tuple[str, ...]

    @property
    def comment(self) -> str:
        """The one comment to show, or an empty string for none."""
        lines = [f"- {line}" for line in (*self.problems, *self.notes)]
        if not lines:
            return ""
        return render("\n".join([NEEDS_PERSON if self.problems else NOTES_ONLY, "", *lines]))


@dataclass(frozen=True)
class _Review:
    author: str
    commit: str
    block: Fields | None  # None when the review has no block

    @property
    def readable(self) -> bool:
        block = self.block or {}
        verdict, blocking = block.get("verdict", ""), block.get("blocking", "")
        if verdict not in ("ready", "changes") or not _WHOLE.fullmatch(blocking):
            return False
        if "round" in block and not _WHOLE.fullmatch(block["round"]):
            return False
        return verdict == "changes" or int(blocking) == 0

    @property
    def asks_for_changes(self) -> bool:
        return self.readable and self.block["verdict"] == "changes"

    @property
    def blocking(self) -> int:
        return int(self.block["blocking"])


def render(text: str) -> str:
    return f"{MARKER}\n**Loop guard.** {text}\n\n{FOOTER}"


def load_config(text: str) -> Config:
    return Config(**tomllib.loads(text))


def pull_from_api(pull: dict, reviews: list[dict], comments: list[dict], ci_green: bool) -> Pull:
    """Build a Pull from GitHub's own JSON."""
    return Pull(
        number=pull["number"],
        author=_login(pull),
        created_at=datetime.fromisoformat(pull["created_at"]),
        head=pull["head"]["sha"],
        body=pull["body"] or "",
        reviews=tuple(
            Entry(
                _login(review),
                datetime.fromisoformat(review["submitted_at"]),
                review["body"] or "",
                commit=review["commit_id"] or "",
                state=review["state"],
            )
            for review in reviews
        ),
        comments=tuple(comment_from_api(comment) for comment in comments),
        ci_green=ci_green,
    )


def comment_from_api(comment: dict) -> Entry:
    issue = int(comment.get("issue_url", "/0").rpartition("/")[2])
    at = datetime.fromisoformat(comment["created_at"])
    return Entry(_login(comment), at, comment["body"] or "", issue=issue)


def _login(item: dict) -> str:
    return (item["user"] or {}).get("login", "")  # null when the account was deleted


def decide(
    pull: Pull, config: Config, repository: str, find_comment: Callable[[int], Entry | None]
) -> Decision:
    """What the guard should show. `find_comment` returns a comment of this repository by id."""
    reviews = _reviews(pull, config)
    labels, problems = _convergence(pull, reviews, config)
    notes: list[str] = []
    blocks = {}
    if reviews and reviews[-1].block is not None:
        blocks["loop-review"] = reviews[-1].block
    if pull.author not in config.exempt_authors:
        report = _newest_report(pull, config)
        if report is not None:
            blocks["loop-report"] = report
        elif pull.created_at >= config.exempt_before["brief"]:
            problems.append(NO_REPORT)
            labels.add(config.labels["escalated"])
        if pull.created_at >= config.exempt_before["guard"] and not _FROM_MAIN.search(
            (report or {}).get("guard", "")
        ):
            notes.append(GUARD)
    for kind, block in blocks.items():
        why = _brief_problem(block, pull, config, repository, find_comment)
        if why and pull.created_at >= config.exempt_before["brief"]:
            problems.append(BRIEF.format(kind=kind, why=why))
            labels.add(config.labels["escalated"])
        notes += _malformed(kind, block)
    return Decision(frozenset(labels), tuple(problems), tuple(notes))


def _convergence(pull: Pull, reviews: list[_Review], config: Config) -> tuple[set[str], list[str]]:
    if not reviews:
        return set(), []
    labels, problems = set(), []
    newest = reviews[-1]
    changes = sum(review.asks_for_changes for review in reviews)
    if changes:
        labels.add(f"{config.labels['round']}{changes}")
    if not newest.readable:
        problems.append(UNREADABLE)
    elif newest.asks_for_changes:
        problems += _loop_problems(reviews, changes, config.max_fix_rounds)
    elif pull.ci_green and newest.commit == pull.head:
        labels.add(config.labels["ready"])
    if problems:
        labels.add(config.labels["not_converging"])
    return labels, problems


def _loop_problems(reviews: list[_Review], changes: int, limit: int) -> list[str]:
    problems = []
    if changes > limit:
        problems.append(TOO_MANY_ROUNDS.format(changes=changes, limit=limit))
    if len(reviews) > 1:
        before, after = reviews[-2:]
        if not before.readable:
            problems.append(PREVIOUS_UNREADABLE)
        elif after.blocking >= before.blocking:
            problems.append(NOT_FALLING.format(before=before.blocking, after=after.blocking))
    return problems


def _reviews(pull: Pull, config: Config) -> list[_Review]:
    """The reviews that count, oldest first, with corrected blocks in place of unreadable ones."""
    found: list[_Review] = []
    for entry in sorted((*pull.reviews, *pull.comments), key=lambda entry: entry.at):
        if entry.author not in config.trusted_authors:
            continue
        block = _only_block(entry.body, "loop-review")
        last = found[-1] if found and not found[-1].readable else None
        if not entry.state:  # a comment: it can only correct its author's unreadable review
            if block is not None and last and last.author == entry.author:
                found[-1] = _Review(last.author, last.commit, block)
            continue
        if block is None and (not entry.body.strip() or entry.state == "APPROVED"):
            continue  # a reply to a review thread, or a person's own approval
        if last and last.commit == entry.commit:
            found.pop()
        found.append(_Review(entry.author, entry.commit, block))
    return found


def _newest_report(pull: Pull, config: Config) -> Fields | None:
    description = Entry(pull.author, pull.created_at, pull.body)
    for entry in (*sorted(pull.comments, key=lambda entry: entry.at, reverse=True), description):
        # A brief shows an empty loop-report for the session to fill in.
        if entry.author in config.trusted_authors and not entry.body.startswith("**Brief"):
            block = _only_block(entry.body, "loop-report")
            if block is not None:
                return block
    return None


def _brief_problem(
    block: Fields,
    pull: Pull,
    config: Config,
    repository: str,
    find_comment: Callable[[int], Entry | None],
) -> str:
    link = _LINK.fullmatch(block.get("brief", ""))
    if not link:
        return NO_LINK
    places = {pull.number}
    if _WHOLE.fullmatch(block.get("issue", "")):
        places.add(int(block["issue"]))
    names = {name.lower() for name in (repository, *config.former_repositories)}
    if link[1].lower() not in names or int(link[2]) not in places:
        return ELSEWHERE
    comment = find_comment(int(link[3]))
    if comment is None:
        return NO_COMMENT
    if comment.issue != int(link[2]):
        return ELSEWHERE
    trusted = comment.author in config.trusted_authors
    return "" if trusted and comment.body.startswith(BRIEF_HEADER) else NOT_A_BRIEF


def _malformed(kind: str, block: Fields) -> list[str]:
    return [
        MALFORMED.format(kind=kind, key=key, want=want)
        for key, (pattern, want) in _OTHER_FIELDS[kind].items()
        if not pattern.fullmatch(block.get(key, ""))
    ]


def _only_block(body: str, kind: str) -> Fields | None:
    """The body's fenced block of this kind. Two or more contradict, so they read as empty."""
    found = _blocks(body, kind)
    if not found:
        return None
    return found[0] if len(found) == 1 else {}


def _blocks(body: str, kind: str) -> list[Fields]:
    """Every fenced block of this kind that is not itself shown inside another fence."""
    found: list[Fields] = []
    fence = ""
    fields: Fields | None = None
    for line in body.splitlines():
        match = _FENCE.fullmatch(line)
        if not fence:
            if match:
                fence = match[1]
                fields = {} if match[2].strip() == kind else None
                if fields is not None:
                    found.append(fields)
        elif match and match[1].startswith(fence) and not match[2].strip():
            fence, fields = "", None
        elif fields is not None:
            _add_field(fields, line)
    return found


def _add_field(fields: Fields, line: str) -> None:
    key, colon, value = line.partition(":")
    if colon and _KEY.fullmatch(key):
        fields[key] = "" if key in fields else value.strip()  # a repeated field is unreadable
