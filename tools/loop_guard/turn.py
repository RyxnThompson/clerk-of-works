"""Whose turn it is on one pull request, from facts that the caller has read.

It knows no network and no source control. The answer is a sign for people: nothing may read it
in order to allow something. The card says what must be true: work/410/card.md.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from tools.main_check.rule import COULD_NOT, PASSES, REFUSED, WAITING

QUIET = timedelta(hours=4)
KINDS = (PASSES, WAITING, REFUSED, COULD_NOT)  # how the deciding check's answer can start
HIS, NOT_HIS = "**Your turn:**", "**Not your turn:**"
NEEDED = "**Your answer is needed:**"
REVIEW, MAIN, CHECKS = "a review", "bring main in", "the checks"
QUESTION, DECISION = "a question", "a decision"
APPROVAL_READ = "the approval to be read"


@dataclass(frozen=True)
class Facts:
    version: str  # the commit that all the others are about
    decider: str  # the name of the check that decides whether an approval counts
    said: str  # how its newest answer starts, one of KINDS, or nothing
    reviewed: bool  # the newest review says ready, for this version
    holds_main: bool
    checks_passed: bool  # every other required one
    approved: bool  # an approval of the owner's counts
    draft: bool
    question: bool  # one waits for the owner
    decision: bool  # a problem needs a person
    news: datetime | None = None  # when something last happened, if the caller asks about quiet
    main_moved: datetime | None = None  # when main first got a commit that this version lacks


@dataclass(frozen=True)
class Turn:
    his: bool  # the owner can act on this version now
    awaited: str  # what comes next if it is not theirs, or if their approval waits to be read
    line: str
    stuck: bool  # nothing has happened for too long, and the owner has nothing to do


def work_out(facts: Facts, now: datetime) -> Turn:
    awaited = _first_lacking(facts)
    his = not awaited
    if his:
        line = f"{HIS} {_steps(facts)}"
        if facts.approved and facts.said == WAITING:
            awaited = APPROVAL_READ
    elif awaited == QUESTION:
        line = f"{NEEDED} {QUESTION} on this page waits for you"
    elif awaited == DECISION:
        line = f"{NEEDED} {DECISION}, on what the guard's comment lists"
    else:
        line = f"{NOT_HIS} waiting for {_waiting_for(awaited, facts)}"
    # A question is never quiet: the owner was told of it when it was asked.
    quiet = awaited not in ("", QUESTION) and _is_quiet(facts, awaited, now)
    return Turn(his, awaited, f"{line} ({facts.version[:7]}).", quiet)


def _first_lacking(facts: Facts) -> str:
    """What keeps it from being the owner's turn, the first of them, or nothing."""
    lacking = (
        (QUESTION, facts.question),  # the answer may change the version
        (DECISION, facts.decision),
        (REVIEW, not facts.reviewed),
        (MAIN, not facts.holds_main),
        (CHECKS, not facts.checks_passed),
        (facts.decider, facts.said not in (PASSES, WAITING)),
    )
    return next((name for name, lacks in lacking if lacks), "")


def _steps(facts: Facts) -> str:
    """What the owner does next, and what must be true before a merge."""
    passes = facts.said == PASSES
    first = f"the {facts.decider} check says `{PASSES}`" + (", as it does now" if passes else "")
    if facts.draft:
        first += ", and once you have ended the draft"
    merge = f"merge once {first}"
    if not facts.approved:
        return f"approve this version, then {merge}"
    return merge if passes else f"{facts.decider} is reading your approval; {merge}"


def _waiting_for(awaited: str, facts: Facts) -> str:
    if awaited == MAIN:
        return f"an agent to {MAIN}"
    if awaited == facts.decider:
        said = f", which said `{facts.said}`" if facts.said else " to answer"
        return f"{awaited}{said}"
    return awaited


def _is_quiet(facts: Facts, awaited: str, now: datetime) -> bool:
    if facts.news is None:
        return False
    newest = facts.news
    if awaited == MAIN and facts.main_moved:
        newest = max(newest, facts.main_moved)
    return now - newest >= QUIET
