"""The loop guard's rule: a pull request's recorded blocks in, labels and one comment out.

Nothing here touches the network. Review text is untrusted: it is matched against fixed
patterns, and no part of it reaches a label or comment except whole numbers.
"""

import re
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import pairwise

from tools.loop_guard.history import History, Unreadable

MARKER = "<!-- loop-guard -->"
# Before this time agents posted through the owner's account, so a review from then cannot be
# read as the owner's own words.
OWNER_READING_FROM = datetime(2026, 12, 21, 22, 19, tzinfo=UTC)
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
SAME_MODEL = (
    "**Model rule:** the newest `loop-report` and `loop-review` name the same model. "
    "A risky change needs a reviewer on a different one."
)
MODEL_CHANGED = (
    "**Model rule:** the model changed part-way: `model-start` and `model` in the newest "
    "`{kind}` differ."
)
MALFORMED = "**Block format:** `{key}` in the newest `{kind}` is missing or malformed. Use {want}."
MAIN_MOVED = (
    "**Main rule:** main has moved, and the newest commit here does not hold main's newest commit, "
    "so `loop:ready` is off. Bringing main in clashes: {clashes}. The label returns once main is "
    "in and every required check passed, if that added only main and cleanly. If not, it also "
    "needs a new review."
)
MAIN_UNREADABLE = (
    "**Main rule:** main, or how the commits compare with it, could not be read, so `loop:ready` "
    "is off. The next run reads it again."
)
MAIN_NOT_NAMED = (
    "**Main rule:** the newest review says ready, but its `main-reviewed:` is missing or is not "
    "the full id of the newest commit of main that the reviewed commit holds. It needs a new "
    "review that names it."
)
WAITS_FOR_CHECKS = "`loop:ready` waits for the checks: every required one must pass."
WAITS_FOR_REVIEW = "`loop:ready` waits for a review of the newest commit that says ready."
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
LINK = re.compile(
    r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/(?:issues|pull)/([0-9]{1,9})"
    r"#issuecomment-([0-9]{1,18})"
)
_COMMIT = re.compile(r"[0-9a-f]{7,40}")
# A brief's first line: `**Brief `brief-264-engineer-r0`**` or `**brief-264-r1**`.
_BRIEF_ID = re.compile(
    r"\*\*(?:Brief )?(`?)brief-([0-9]{1,9})(?:[a-z][a-z0-9]*)?(?:-[a-z0-9]+)+\1\*\*"
)
_FROM_MAIN = re.compile(r"installed from main [0-9a-f]{7,40}")
# Any maker's model, as an id or a name, with what may stand before it. A maker or a region and a
# maker in front, and a date, a host's own version or `[1m]` at the end, are no part of which it is.
_MODEL = re.compile(
    r"(?:(?P<before>(?:[a-z0-9][a-z0-9 ._:-]*/)*[a-z0-9][a-z0-9 ._:-]*)/)?"
    r"(?P<dotted>(?:[a-z][a-z-]*\.){1,2}(?=[a-z]))?"
    r"(?P<name>[a-z][a-z0-9 ._:-]*?)"
    r"(?:[-_. ]20[0-9]{2}-?[0-9]{2}-?[0-9]{2})?(?:-v[0-9]+:[0-9]+)?(?:\[1m\])?"
)
_MODEL_NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
_LONGEST_MODEL = 100
_MODEL_FORMS = (
    "an id such as `maker/model-1.2` or `model-1-2`, or a name such as `Model 1.2`, with its "
    "number and nothing else"
)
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
    url: str = ""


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

    @property
    def description(self) -> Entry:
        return Entry(self.author, self.created_at, self.body)


@dataclass(frozen=True)
class Decision:
    """`problems` need a person. `notes` are for information. `waits_for` is what keeps the ready
    label off, if a person is not needed for that. It is never a reason to post a comment. `blocks`
    are the newest ones, by kind, when their models are to be judged."""

    labels: frozenset[str]
    problems: tuple[str, ...]
    notes: tuple[str, ...]
    waits_for: str = field(default="", compare=False)
    blocks: dict[str, Fields] = field(default_factory=dict, compare=False)

    @property
    def comment(self) -> str:
        """The one comment to show, or an empty string for none."""
        if not self.problems and not self.notes:
            return ""
        waits = [self.waits_for] if self.waits_for else []
        lines = [f"- {line}" for line in (*self.problems, *self.notes, *waits)]
        return render("\n".join([NEEDS_PERSON if self.problems else NOTES_ONLY, "", *lines]))

    @property
    def cleared(self) -> str:
        """What a comment that is already there says once there is nothing else to show."""
        return render(f"{CLEARED} {self.waits_for}".rstrip())


@dataclass(frozen=True)
class Review:
    at: datetime
    commit: str
    state: str  # empty for a comment
    block: Fields | None  # None when the review has no block
    url: str = ""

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

    @property
    def stands(self) -> bool:
        """True when the review passes the commit it was posted on."""
        return self.says_ready_for(self.commit)

    def says_ready_for(self, head: str) -> bool:
        """True when the review passes this commit, by GitHub's record and by its own block.
        A comment never is: GitHub records no commit for it."""
        if self.state in ("", "DISMISSED") or not self.readable or self.asks_for_changes:
            return False
        return self.commit == head and same_commit(self.block.get("head-reviewed", ""), head)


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
        reviews=tuple(review_from_api(review) for review in reviews),
        comments=tuple(comment_from_api(comment) for comment in comments),
        ci_green=ci_green,
    )


def review_from_api(review: dict) -> Entry:
    return Entry(
        _login(review),
        datetime.fromisoformat(review["submitted_at"]),
        review["body"] or "",
        commit=review["commit_id"] or "",
        state=review["state"],
        url=review.get("html_url", ""),
    )


def comment_from_api(comment: dict) -> Entry:
    issue = int(comment.get("issue_url", "/0").rpartition("/")[2])
    at = datetime.fromisoformat(comment["created_at"])
    url = comment.get("html_url", "")
    return Entry(_login(comment), at, comment["body"] or "", issue=issue, url=url)


def _login(item: dict) -> str:
    return (item["user"] or {}).get("login", "")  # null when the account was deleted


def decide(
    pull: Pull,
    config: Config,
    repository: str,
    find_comment: Callable[[int], Entry | None],
    history: History,
) -> Decision:
    """What the guard should show. `find_comment` returns a comment of this repository by id."""
    entries, requests = _set_owner_reviews_apart((*pull.reviews, *pull.comments), config)
    reviews = counted_reviews(entries, config.trusted_authors)
    report = _newest_report(pull, config)
    by_agent = pull.author in config.agent_authors
    if not by_agent and report is None and all(review.block is None for review in reviews):
        return Decision(frozenset(), (), ())  # a person's own pull request, outside the loop
    found = _convergence(pull, reviews, requests, config, history)
    labels, problems, notes = set(found.labels), list(found.problems), list(found.notes)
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
    if pull.created_at >= config.exempt_before["model"]:
        notes += _model_notes(blocks)
    else:
        blocks = {}
    return Decision(frozenset(labels), tuple(problems), tuple(notes), found.waits_for, blocks)


def is_ready(pull: Pull, config: Config, history: History) -> bool:
    """Whether the reviews and checks give this commit the ready label now, whatever it shows."""
    entries, requests = _set_owner_reviews_apart((*pull.reviews, *pull.comments), config)
    reviews = counted_reviews(entries, config.trusted_authors)
    found = _convergence(pull, reviews, requests, config, history)
    return config.labels["ready"] in found.labels


def _set_owner_reviews_apart(
    entries: Iterable[Entry], config: Config
) -> tuple[list[Entry], list[Entry]]:
    """Split off an owner's own reviews: returns what is left to count, and the owner's requests.

    An owner is a trusted account that agents do not use. Their Request changes is a request,
    whatever it holds. So is a dismissed review of theirs with no block, as GitHub no longer says
    what it was. Any other review of theirs with no block changes nothing.
    """
    owners = set(config.trusted_authors) - set(config.agent_authors)
    others, requests = [], []
    for entry in entries:
        own = entry.author in owners and entry.state and entry.at >= OWNER_READING_FROM
        asks = entry.state == "CHANGES_REQUESTED"
        if not own or (not asks and _only_block(entry.body, "loop-review") is not None):
            others.append(entry)
        elif asks or entry.state == "DISMISSED":
            requests.append(entry)
    return others, requests


def _convergence(
    pull: Pull, reviews: list[Review], requests: list[Entry], config: Config, history: History
) -> Decision:
    labels, problems = set(), []
    rounds = sum(review.asks_for_changes for review in reviews)
    if rounds:
        labels.add(f"{config.labels['round']}{rounds}")
    # Counting starts again at the owner's newest request: a person has seen what came before.
    asked_at = max((request.at for request in requests), default=None)
    since = [review for review in reviews if asked_at is None or review.at > asked_at]
    if not since:
        return Decision(frozenset(labels), (), (), WAITS_FOR_REVIEW)
    newest = since[-1]
    changes = sum(review.asks_for_changes for review in since)
    # These two stay, even if a later review says ready: a person should see them.
    if changes > config.max_fix_rounds:
        problems.append(TOO_MANY_ROUNDS.format(changes=changes, limit=config.max_fix_rounds))
    problems += _latest_rise(since, history)
    if not newest.readable:
        problems.append(UNREADABLE)
    elif newest.asks_for_changes and len(since) > 1 and not since[-2].readable:
        problems.append(PREVIOUS_UNREADABLE)
    notes, waits_for = _what_keeps_it_off(pull, newest, requests, history)
    if problems:
        labels.add(config.labels["not_converging"])
        waits_for = ""  # a person, as the comment's first line says
    elif not notes and not waits_for:
        labels.add(config.labels["ready"])
    return Decision(frozenset(labels), tuple(problems), tuple(notes), waits_for)


def _what_keeps_it_off(
    pull: Pull, newest: Review, requests: list[Entry], history: History
) -> tuple[list[str], str]:
    """Why the newest review does not make this commit ready: notes, and what it waits for.
    Both are empty when it does. There is a note only if the review still counts."""
    # A review of a commit the owner asked changes on may have been under way when they asked.
    asked_on = any(same_commit(newest.commit, request.commit) for request in requests)
    if not newest.stands or asked_on:
        return [], WAITS_FOR_REVIEW
    reviewed, head, notes = newest.commit, pull.head, []
    try:
        # So may one of a commit that was already part of the one they asked changes on.
        if reviewed != head and any(history.holds(one.commit, reviewed) for one in requests):
            return [], WAITS_FOR_REVIEW
        moved = not history.holds(head, history.newest())
        if moved:
            words = {True: "yes", False: "no", None: "unknown"}
            notes.append(MAIN_MOVED.format(clashes=words[history.clashes()]))
        if newest.block.get("main-reviewed") != history.main_held_by(reviewed):
            notes.append(MAIN_NOT_NAMED)
        if notes:
            return notes, "" if moved else WAITS_FOR_REVIEW
        if reviewed != head and not history.only_main_was_added(reviewed, head):
            return [], WAITS_FOR_REVIEW
    except Unreadable:
        return notes or [MAIN_UNREADABLE], ""
    return [], "" if pull.ci_green else WAITS_FOR_CHECKS


def _latest_rise(reviews: list[Review], history: History) -> list[str]:
    """The last time a round's blocking count did not strictly fall, if it ever happened.

    A fault found after `ready` is not that, if main was brought in between the two reviews.
    """
    failed = [
        NOT_FALLING.format(before=before.blocking, after=after.blocking)
        for before, after in pairwise(reviews)
        if before.readable
        and after.asks_for_changes
        and after.blocking >= before.blocking
        and not (before.stands and history.main_came_in_between(before.commit, after.commit))
    ]
    return failed[-1:]


def counted_reviews(entries: Iterable[Entry], trusted_authors: list[str]) -> list[Review]:
    """The reviews that count, oldest first, with corrected blocks in place of unreadable ones."""
    given = []
    for entry in entries:
        block = _only_block(entry.body, "loop-review")
        if entry.author in trusted_authors and _is_review(entry, block):
            # A comment has no commit of its own, so its block has to name one.
            commit = entry.commit or (block or {}).get("head-reviewed", "")
            given.append(Review(entry.at, commit, entry.state, block, entry.url))
    given.sort(key=lambda review: (review.at, review.caution))
    found: list[Review] = []
    for review in given:
        if found and not found[-1].readable and same_commit(found[-1].commit, review.commit):
            found.pop()
        found.append(review)
    return found


def _is_review(entry: Entry, block: Fields | None) -> bool:
    if block is not None:
        return bool(entry.state) or not is_brief(entry)
    if not entry.state or entry.state == "APPROVED":
        return False  # a plain comment, or a person's own approval
    # GitHub records a reply to a review thread as a review with no text.
    return bool(entry.body.strip()) or entry.state == "CHANGES_REQUESTED"


def is_brief(entry: Entry) -> bool:
    """True for a brief in any style. Briefs show empty blocks for the session to fill in."""
    return entry.body.lower().startswith(("**brief", "**`brief"))


def brief_id(text: str) -> str:
    """The bold id that a brief starts with, or nothing."""
    found = _BRIEF_ID.match(text)
    return found[0] if found else ""


def same_commit(one: str, other: str) -> bool:
    """Compare commit ids when either may be shortened."""
    if not (_COMMIT.fullmatch(one) and _COMMIT.fullmatch(other)):
        return False
    return one.startswith(other) or other.startswith(one)


def _newest_report(pull: Pull, config: Config) -> Fields | None:
    comments = sorted(pull.comments, key=lambda entry: entry.at, reverse=True)
    for entry in (*comments, pull.description):
        if entry.author in config.trusted_authors and not is_brief(entry):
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
    link = LINK.fullmatch(block.get("brief", ""))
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


def _model_notes(blocks: dict[str, Fields]) -> list[str]:
    """Notes on the models the newest blocks name. No part of a block's text is in them."""
    notes, models = [], []
    for kind, block in blocks.items():
        start, model = (model_of(block.get(key, "")) for key in ("model-start", "model"))
        for key, found in (("model-start", start), ("model", model)):
            if found is None:
                notes.append(MALFORMED.format(kind=kind, key=key, want=_MODEL_FORMS))
        if start and model and start != model:
            notes.append(MODEL_CHANGED.format(kind=kind))
        models.append(block.get("model", ""))
    if len(models) == 2 and may_be_one(*models):
        notes.append(SAME_MODEL)
    return notes


def maker_and_model(text: str) -> tuple[str, str] | None:
    """The maker, if it is given, and which model it is, the same for every spelling of it. None
    if unreadable: so is a name with no number, or the latest, which can become another model."""
    if not text.isascii() or len(text) > _LONGEST_MODEL:
        return None
    found = _MODEL.fullmatch(text.lower())
    if not found:
        return None
    name = re.sub(r"(?:-0)+$", "", re.sub(r"[ ._:]", "-", found["name"]))
    if not _MODEL_NAME.fullmatch(name) or not re.search("[0-9]", name) or name.endswith("latest"):
        return None
    dotted = (found["dotted"] or "").rstrip(".").rpartition(".")[2]
    return dotted or (found["before"] or "").rpartition("/")[2], name


def model_of(text: str) -> str | None:
    """Which model it is, without its maker: "is it the chosen one?" is yes only for equal ones."""
    found = maker_and_model(text)
    return found and found[1]


def may_be_one(one: str, other: str) -> bool:
    """Whether two names may be one model: also when one stands whole inside the other, but not at
    its start, where more words make a version or a size of it."""
    names = [model_of(one), model_of(other)]
    if None in names:
        return False
    short, long = sorted(names, key=len)
    return short == long or f"-{short}-" in f"{long}-"


def _only_block(body: str, kind: str) -> Fields | None:
    """The body's fenced block of this kind. Two or more contradict, so they read as empty."""
    found = blocks_in(body, kind)
    if not found:
        return None
    return found[0] if len(found) == 1 else {}


def blocks_in(body: str, kind: str) -> list[Fields]:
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
