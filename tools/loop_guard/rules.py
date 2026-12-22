"""The loop guard's rule: a pull request's recorded blocks in, labels and one comment out.

Nothing here touches the network. Review text is untrusted: it is matched against fixed
patterns, and no part of it reaches a label or comment except whole numbers.
"""

import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise

MARKER = "<!-- loop-guard -->"
UNREADABLE = (
    "**Convergence rule:** the newest review has no readable `loop-review` block, so it counts as "
    "not converging. It needs one block with `verdict` exactly `ready` or `changes`, `blocking` a "
    "whole number (0 when ready) and `round`, if given, a whole number. Please edit the review, or "
    "submit a new one of the same commit, with the corrected block."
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
    "the brief or names the guard."
)
BRIEF = "**Brief rule:** the newest `{kind}` block must link to its brief. {why}"
NO_LINK = "Its `brief:` is missing or is not a link to one GitHub comment."
NO_COMMENT = "The linked comment does not exist."
ELSEWHERE = (
    "The linked comment is not on the block's issue or this pull request, in this repository."
)
NOT_TRUSTED = "The linked comment was not posted by a trusted account."
OTHER_ISSUE = "The linked brief's id is for a different issue from the block's `issue:`."
NOT_A_BRIEF = (
    "The linked comment's first line does not start with a brief id in bold, such as "
    "`**brief-264-r1**`."
)
GUARD = (
    "**Guard rule:** the `guard:` line of the newest `loop-report` must be `installed from main` "
    "and the commit, and nothing else. CI still judges this pull request with main's Clerk."
)
MALFORMED = "**Block format:** `{key}` in the newest `{kind}` is missing or malformed. Use {want}."
NEEDS_PERSON = "This pull request needs a person to decide what happens next."
NOTES_ONLY = "Notes only. Nothing is blocked."
CLEARED = "No problem found now. Earlier notes here are cleared."
FOOTER = (
    "The rules are in `tools/loop_guard/config.toml`. "
    "The guard never removes `loop:escalated`; a person does."
)

# A backtick fence's opening line holds no other backtick, so inline code is not a fence.
_FENCE = re.compile(r" {0,3}(?:(`{3,})([^`]*)|(~{3,})(.*))")
_HTML_COMMENT = re.compile(r" {0,3}<!--")
_KEY = re.compile(r"[a-z][a-z0-9-]*")
_WHOLE = re.compile(r"0|[1-9][0-9]{0,5}")
_LINK = re.compile(
    r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/(?:issues|pull)/([0-9]{1,9})"
    r"#issuecomment-([0-9]{1,18})"
)
_COMMIT = re.compile(r"[0-9a-f]{7,40}")
# A brief's first line: `**Brief `brief-264-engineer-r0`**` or `**brief-264-r1**`.
_BRIEF_ID = re.compile(
    r"\*\*(?:Brief )?(`?)brief-([0-9]{1,9})(?:[a-z][a-z0-9]*)?(?:-[a-z0-9]+)+\1\*\*"
)
_FROM_MAIN = re.compile(r"installed from main [0-9a-f]{7,40}")
_NUMBER = (_WHOLE, "a whole number")
_FINDINGS = re.compile(r"high=[0-9]+ medium=[0-9]+ low=[0-9]+ nit=[0-9]+")
# Fields reported in a comment when malformed. Unknown fields are ignored.
_OTHER_FIELDS = {
    "loop-review": {
        "pr": _NUMBER,
        "issue": _NUMBER,
        "head-reviewed": (_COMMIT, "a commit id"),
        "findings": (_FINDINGS, "`high=0 medium=0 low=0 nit=0`"),
    },
    "loop-report": {"issue": _NUMBER, "round": _NUMBER},
}

Fields = dict[str, str]


@dataclass(frozen=True)
class Config:
    max_fix_rounds: int
    trusted_authors: list[str]
    agent_authors: list[str]
    former_repositories: list[str]
    comment_author: str
    own_check: str
    required_checks: list[str]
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
    at: datetime
    commit: str
    state: str  # empty for a comment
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

    @property
    def caution(self) -> tuple[bool, bool, int]:
        """Orders reviews of the same second, as GitHub's times are whole seconds: ready first,
        then changes by blocking count, then unreadable, so the safest counts as the newest."""
        readable = self.readable
        return not readable, self.asks_for_changes, self.blocking if readable else 0

    def says_ready_for(self, head: str) -> bool:
        """True when the review passes this commit, by GitHub's record and by its own block.
        A comment never is: GitHub records no commit for it."""
        if self.state in ("", "DISMISSED") or not self.readable or self.asks_for_changes:
            return False
        return self.commit == head and _same_commit(self.block.get("head-reviewed", ""), head)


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
    report = _newest_report(pull, config)
    by_agent = pull.author in config.agent_authors
    if not by_agent and report is None and all(review.block is None for review in reviews):
        return Decision(frozenset(), (), ())  # a person's own pull request, outside the loop
    labels, problems = _convergence(pull, reviews, config)
    notes: list[str] = []
    blocks = {}
    if reviews and reviews[-1].block is not None:
        blocks["loop-review"] = reviews[-1].block
    if report is not None:
        blocks["loop-report"] = report
        from_main = _FROM_MAIN.fullmatch(report.get("guard", ""))
        if not from_main and pull.created_at >= config.exempt_before["guard"]:
            notes.append(GUARD)
    elif by_agent and pull.created_at >= config.exempt_before["brief"]:
        problems.append(NO_REPORT)
        labels.add(config.labels["escalated"])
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
    # These two stay, even if a later review says ready: a person should see them.
    if changes > config.max_fix_rounds:
        problems.append(TOO_MANY_ROUNDS.format(changes=changes, limit=config.max_fix_rounds))
    problems += _latest_rise(reviews)
    if not newest.readable:
        problems.append(UNREADABLE)
    elif newest.asks_for_changes and len(reviews) > 1 and not reviews[-2].readable:
        problems.append(PREVIOUS_UNREADABLE)
    elif not problems and pull.ci_green and newest.says_ready_for(pull.head):
        labels.add(config.labels["ready"])
    if problems:
        labels.add(config.labels["not_converging"])
    return labels, problems


def _latest_rise(reviews: list[_Review]) -> list[str]:
    """The last time a round's blocking count did not strictly fall, if it ever happened."""
    failed = [
        NOT_FALLING.format(before=before.blocking, after=after.blocking)
        for before, after in pairwise(reviews)
        if before.readable and after.asks_for_changes and after.blocking >= before.blocking
    ]
    return failed[-1:]


def _reviews(pull: Pull, config: Config) -> list[_Review]:
    """The reviews that count, oldest first, with corrected blocks in place of unreadable ones."""
    given = []
    for entry in (*pull.reviews, *pull.comments):
        block = _only_block(entry.body, "loop-review")
        if entry.author in config.trusted_authors and _is_review(entry, block):
            # A comment has no commit of its own, so its block has to name one.
            commit = entry.commit or (block or {}).get("head-reviewed", "")
            given.append(_Review(entry.at, commit, entry.state, block))
    given.sort(key=lambda review: (review.at, review.caution))
    found: list[_Review] = []
    for review in given:
        if found and not found[-1].readable and _same_commit(found[-1].commit, review.commit):
            found.pop()
        found.append(review)
    return found


def _is_review(entry: Entry, block: Fields | None) -> bool:
    if block is not None:
        return bool(entry.state) or not _is_brief(entry)
    if not entry.state or entry.state == "APPROVED":
        return False  # a plain comment, or a person's own approval
    # GitHub records a reply to a review thread as a review with no text.
    return bool(entry.body.strip()) or entry.state == "CHANGES_REQUESTED"


def _is_brief(entry: Entry) -> bool:
    """True for a brief in any style. Briefs show empty blocks for the session to fill in."""
    return entry.body.lower().startswith(("**brief", "**`brief"))


def _same_commit(one: str, other: str) -> bool:
    """Compare commit ids when either may be shortened."""
    if not (_COMMIT.fullmatch(one) and _COMMIT.fullmatch(other)):
        return False
    return one.startswith(other) or other.startswith(one)


def _newest_report(pull: Pull, config: Config) -> Fields | None:
    description = Entry(pull.author, pull.created_at, pull.body)
    for entry in (*sorted(pull.comments, key=lambda entry: entry.at, reverse=True), description):
        if entry.author in config.trusted_authors and not _is_brief(entry):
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
    if comment.author not in config.trusted_authors:
        return NOT_TRUSTED
    brief = _BRIEF_ID.match(comment.body)
    if not brief:
        return NOT_A_BRIEF
    return "" if brief[2] == block.get("issue") else OTHER_ISSUE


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
    """Every fenced block of this kind that a reader sees: none in a comment or another fence."""
    found: list[Fields] = []
    fence, hidden = "", False
    fields: Fields | None = None
    for line in body.splitlines():
        # As on GitHub, an HTML comment starts a line, hides whole lines, and is text in a fence.
        if hidden or (not fence and _HTML_COMMENT.match(line)):
            hidden = "-->" not in line
            continue
        match = _FENCE.fullmatch(line)
        marks, info = ((match[1] or match[3]), (match[2] or match[4] or "")) if match else ("", "")
        if not fence:
            if marks:
                fence = marks
                fields = {} if info.strip() == kind else None
                if fields is not None:
                    found.append(fields)
        elif marks.startswith(fence) and not info.strip():
            fence, fields = "", None
        elif fields is not None:
            _add_field(fields, line)
    return found


def _add_field(fields: Fields, line: str) -> None:
    key, colon, value = line.partition(":")
    if colon and _KEY.fullmatch(key):
        fields[key] = "" if key in fields else value.strip()  # a repeated field is unreadable
