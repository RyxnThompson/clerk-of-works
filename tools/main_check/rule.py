"""The rule: four answers, or none due. The order of the steps is the first card's, which
`git show 51f30a4:work/364/card.md` prints. The second card, there now, adds a kind to step 5, and
work/398/card.md what is said of cards."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import NamedTuple

from tools.main_check.cards import NO_CARD, Compared, compare
from tools.main_check.change import Change, quoted
from tools.main_check.github import GitHub, Pull, finished
from tools.main_check.settings import Settings, Trouble

PASSES, REFUSED = "passes:", "refused:"
WAITING, COULD_NOT = "waiting for a person:", "could not judge:"
NOTHING = "nothing posted:"  # none was due
AWAITED = "action_required"
# GitHub counts `neutral` and `skipped` as passes, so neither is ever used.
CONCLUSIONS = {PASSES: "success", REFUSED: "failure", WAITING: AWAITED, COULD_NOT: "failure"}
EXITS = {NOTHING: 0, PASSES: 0, REFUSED: 3, WAITING: 4, COULD_NOT: 6}
LONGEST = 60_000  # characters of a summary; GitHub takes 65,535


@dataclass(frozen=True)
class Answer:
    kind: str
    words: str
    more: tuple[str, ...] = ()  # lines, none of which can start with text from the change

    @property
    def title(self) -> str:
        return f"{self.kind} {self.words}"


class Record(NamedTuple):
    """What a check of ours says of the run that made it, beside that the jobs passed."""

    cards: frozenset[str] = frozenset()  # those that were compared
    ticked: str = ""  # by whom


class Rule:
    """One look at one commit. After `answer`, `due` says whether a check is to be posted, even
    for an answer that could not be reached, and `record` is what that check records."""

    def __init__(
        self,
        settings: Settings,
        github: GitHub,
        change: Change,
        env: Mapping[str, str],
        earlier: bool,
    ) -> None:
        self._settings = settings
        self._github = github
        self._change = change
        self._env = env
        self._earlier = earlier
        self._checks: list[dict] = []  # our own on this commit
        self._passed = f"jobs passed at {change.main}"
        self.due = not earlier
        self._cards: frozenset[str] = frozenset()  # those compared now
        self._ticked = "" if earlier else self._tick()
        self.record = "" if earlier or self._jobs() else self._recorded()

    def answer(self) -> Answer:
        pulls = self._github.pulls(self._change.commit, self._settings.branch)
        if not pulls:
            self.due = False
            into = self._settings.branch
            return Answer(NOTHING, f"no open pull request into {into} has this commit")
        if self._earlier:
            if not self._find_earlier():
                return Answer(NOTHING, "no full run has passed its jobs on this commit and main")
        elif bad := self._jobs():
            return bad
        if not self._change.holds_main():
            words = "the change does not hold the commit of main this run started from"
            return Answer(COULD_NOT, words, ("Bring main into the branch, and push.",))
        answer = self._decide(self._change.to_decide(self._settings), pulls)
        # Only now: a check that could not judge showed no card. It names none, so no tick in it
        # counts for one.
        self.record = self._recorded()
        return answer

    # --- the jobs --------------------------------------------------------------------------------

    def _jobs(self) -> Answer | None:
        """What is wrong with the jobs of a full run, or None when every one succeeded."""
        try:
            needs = json.loads(self._env.get("JOBS", ""))
        except (ValueError, RecursionError):
            needs = None
        results = {}
        for name in (*self._settings.reads, *self._settings.runs):
            job = needs.get(name) if isinstance(needs, dict) else None
            results[name] = job.get("result") if isinstance(job, dict) else None
        if failed := [name for name, was in results.items() if was == "failure"]:
            return Answer(REFUSED, f"{', '.join(failed)} failed", ("See the run's log for why.",))
        if missing := [name for name, was in results.items() if was != "success"]:
            return Answer(COULD_NOT, f"{', '.join(missing)} did not run to its end")
        return None

    def _find_earlier(self) -> bool:
        """Whether the newest of our checks here records that the jobs passed at this main."""
        commit, settings = self._change.commit, self._settings
        self._checks = self._github.own_checks(commit, settings.check, settings.app)
        newest = self._read(self._checks[-1]) if self._checks else None
        self.due = newest is not None
        if newest:
            self.record, self._ticked = str(self._checks[-1]["external_id"]), newest.ticked
        return self.due

    def _recorded(self) -> str:
        cards = f", compared with {_and(self._cards)}" if self._cards else ""
        return self._passed + cards + (f", ticked by {self._ticked}" if self._ticked else "")

    def _read(self, check: dict) -> Record | None:
        """What this check records, or None if not that the jobs passed at this main."""
        one = f"(?:#[0-9]+|{NO_CARD})"
        form = rf"(?:, compared with ({one}(?: and {one})*))?(?:, ticked by (\S+))?"
        record = check.get("external_id")
        whole = re.escape(self._passed) + form
        found = re.fullmatch(whole, record) if isinstance(record, str) else None
        if not found:
            return None
        return Record(frozenset(found[1].split(" and ") if found[1] else ()), found[2] or "")

    # --- the cards -------------------------------------------------------------------------------

    def _compare(self, pulls: list[Pull]) -> Compared:
        """What is said of all these pull requests and their cards. A tick is kept only
        if it was given for the same cards."""
        settings = self._settings
        if not settings.cards:
            return Compared()
        each = [compare(settings, settings.cards, self._change, pull) for pull in pulls]
        each = sorted(dict.fromkeys(each), key=lambda one: not one.waits)
        self._cards = frozenset(one.card for one in each if one.card)
        if self._cards and not self._earlier:
            commit = self._change.commit
            self._checks = self._github.own_checks(commit, settings.check, settings.app)
        records = [record for check in self._checks if (record := self._read(check))]
        run = self._env.get("GITHUB_RUN_ID")  # GitHub always gives it
        given = records
        if run and self._ticked and self._cards and not self._earlier:
            # The jobs take long. A tick is for the card on show when they began, not since.
            began = self._github.began(self._change.main, run)
            before = [check for check in self._checks if finished(check) < began]
            given = [record for check in before if (record := self._read(check))]
        if given and not self._covers(given[-1]):
            self._ticked = ""
        words = [one.words for one in each if one.words]
        others = [record.cards for record in records if self._is_other(record)]
        if others:
            changed = f"CARD CHANGED ({_and(others[-1])} before, {_and(self._cards)} now)"
            words.insert(0, changed)
        lines = tuple(line for one in each for line in one.lines)
        waits = bool(others) or any(one.waits for one in each)
        return Compared("; ".join(dict.fromkeys(words)), lines, waits)

    def _covers(self, record: Record) -> bool:
        """Whether every card compared now was on show then. Closing one of two pull requests
        leaves fewer cards, so that is no change."""
        return self._cards <= record.cards

    def _is_other(self, record: Record) -> bool:
        return bool(record.cards) and not self._covers(record)

    # --- a person's decision ---------------------------------------------------------------------

    def _decide(self, changes: dict[str, list[str]], pulls: list[Pull]) -> Answer:
        card = self._compare(pulls)
        fakes = "; ".join(f"`{name}` can fake a pass" for name in self._settings.runs)
        shown = [
            f"Not shown: that the tests are honest. The change's own code runs in them: {fakes}."
        ]
        listed = [line for kind, items in changes.items() for line in _listed(kind, items)]
        if sum(len(line) + 1 for line in (*card.lines, *listed)) > LONGEST:
            raise Trouble("there are more files for a person to decide on than a check can name")
        first = f"{card.words}; " if card.words else ""
        if not changes and not card.waits:
            words = f"{first}the jobs passed, and nothing here needs a person"
            return Answer(PASSES, words, (*shown, *card.lines))
        who = self._ticked_by() or self._approved_by(pulls)
        if who:
            kinds = ", ".join([*["the card"] * card.waits, *changes])
            words = f"{first}the jobs passed, and {who} decided on {kinds}"
            lines = [*card.lines, *listed]
            lines.insert(0 if card.waits else len(card.lines), f"Decided by {who}:")
            return Answer(PASSES, words, (*shown, *lines))
        how = (
            f"One of {', '.join(self._settings.people)} decides. Read the files below, then approve"
            " the pull request; an approval from before this check does not count. For your own"
            " pull request, start this workflow by hand with the box ticked."
        )
        words = "; ".join(part for part in (card.words, ", ".join(changes)) if part)
        return Answer(WAITING, words, (how, *card.lines, *listed))

    def _tick(self) -> str:
        """The listed person who started this run by hand and ticked the box, if one did."""
        env = self._env
        by_hand = (env.get("GITHUB_EVENT_NAME"), env.get("DECIDED")) == (
            "workflow_dispatch",
            "true",
        )
        who = env.get("GITHUB_ACTOR", "")
        # The second is whoever ran it last: a run started again keeps the first one's tick.
        same = who == env.get("GITHUB_TRIGGERING_ACTOR", "")
        return who if by_hand and same and who in self._settings.people else ""

    def _ticked_by(self) -> str:
        """The person whose tick the record holds, now or from the run it was made in."""
        return self._ticked if self._ticked in self._settings.people else ""

    def _approved_by(self, pulls: list[Pull]) -> str:
        """Who approved this commit after we named its files, if no listed person objects."""
        if not self._earlier:
            return ""
        approved = ""
        for number, author, _ in pulls:
            newest: dict[str, tuple[str, str, str]] = {}
            verdicts = self._github.verdicts(number)
            for who, *verdict in sorted(verdicts, key=lambda one: one[3]):
                if who in self._settings.people:
                    newest[who] = tuple(verdict)
            for who, (state, commit, at) in newest.items():
                if state == "CHANGES_REQUESTED":
                    return ""
                right = state == "APPROVED" and commit == self._change.commit and who != author
                if right and self._was_shown(at):
                    approved = who
        return approved

    def _was_shown(self, at: str) -> bool:
        """Whether, going back from this time, a check of ours that awaited a person for this
        commit, main and card comes before any that compared another card."""
        for check in reversed(self._checks):
            record = self._read(check)
            if record is None or finished(check) > at:
                continue
            if self._is_other(record):
                return False
            waited = check.get("conclusion") == AWAITED and self._covers(record)
            if waited and finished(check) < at:
                return True
        return False


def _and(cards: frozenset[str]) -> str:
    return " and ".join(sorted(cards))


def _listed(kind: str, items: list[str]) -> list[str]:
    return [f"- {kind}: {item}" for item in items]


def reason(error: Exception) -> str:
    """Why nothing could be judged. Only our own words are shown, never another program's."""
    if isinstance(error, Trouble):
        return str(error)
    return f"the check itself has a fault ({quoted(type(error).__name__)})"
