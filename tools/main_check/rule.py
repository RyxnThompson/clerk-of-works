"""The rule: four answers, or none due. The order of the steps is the first card's, which
`git show 51f30a4:work/364/card.md` prints. The second card, there now, adds a kind to step 5."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass

from tools.main_check.change import Change, quoted
from tools.main_check.github import GitHub, finished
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
        self.record = "" if earlier or self._jobs() else self._passed + self._tick()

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
        return self._decide(self._change.to_decide(self._settings), pulls)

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
        newest = self._checks[-1].get("external_id") if self._checks else None
        self.due = self._records_a_pass(newest)
        self.record = str(newest) if self.due else ""
        return self.due

    def _records_a_pass(self, record: object) -> bool:
        form = re.escape(self._passed) + r"(, ticked by \S+)?"
        return isinstance(record, str) and re.fullmatch(form, record) is not None

    # --- a person's decision ---------------------------------------------------------------------

    def _decide(self, changes: dict[str, list[str]], pulls: list[tuple[int, str]]) -> Answer:
        fakes = "; ".join(f"`{name}` can fake a pass" for name in self._settings.runs)
        shown = [
            f"Not shown: that the tests are honest. The change's own code runs in them: {fakes}."
        ]
        if not changes:
            return Answer(PASSES, "the jobs passed, and nothing here needs a person", tuple(shown))
        listed = [line for kind, items in changes.items() for line in _listed(kind, items)]
        if sum(len(line) + 1 for line in listed) > LONGEST:
            raise Trouble("there are more files for a person to decide on than a check can name")
        who = self._ticked_by() or self._approved_by(pulls)
        if who:
            words = f"the jobs passed, and {who} decided on {', '.join(changes)}"
            return Answer(PASSES, words, (*shown, f"Decided by {who}:", *listed))
        how = (
            f"One of {', '.join(self._settings.people)} decides. Read the files below, then approve"
            " the pull request; an approval from before this check does not count. For your own"
            " pull request, start this workflow by hand with the box ticked."
        )
        return Answer(WAITING, ", ".join(changes), (how, *listed))

    def _tick(self) -> str:
        """What a full run records when a listed person started it by hand and ticked the box."""
        env = self._env
        by_hand = (env.get("GITHUB_EVENT_NAME"), env.get("DECIDED")) == (
            "workflow_dispatch",
            "true",
        )
        who = env.get("GITHUB_ACTOR", "")
        # The second is whoever ran it last: a run started again keeps the first one's tick.
        same = who == env.get("GITHUB_TRIGGERING_ACTOR", "")
        return f", ticked by {who}" if by_hand and same and who in self._settings.people else ""

    def _ticked_by(self) -> str:
        """The person whose tick the record holds, now or from the run it was made in."""
        who = self.record.removeprefix(self._passed).removeprefix(", ticked by ")
        return who if who in self._settings.people else ""

    def _approved_by(self, pulls: list[tuple[int, str]]) -> str:
        """Who approved this commit after we first named its files, if no listed person objects."""
        if not self._earlier:
            return ""
        named = self._first_named()
        approved = ""
        for number, author in pulls:
            newest: dict[str, tuple[str, str, str]] = {}
            verdicts = self._github.verdicts(number)
            for who, *verdict in sorted(verdicts, key=lambda one: one[3]):
                if who in self._settings.people:
                    newest[who] = tuple(verdict)
            for who, (state, commit, at) in newest.items():
                if state == "CHANGES_REQUESTED":
                    return ""
                right = state == "APPROVED" and commit == self._change.commit and who != author
                if right and named and at > named:
                    approved = who
        return approved

    def _first_named(self) -> str:
        """When a check of ours first said that this commit, at this main, awaits a person."""
        for check in self._checks:
            waited = check.get("conclusion") == AWAITED
            if waited and self._records_a_pass(check.get("external_id")):
                return finished(check)
        return ""


def _listed(kind: str, items: list[str]) -> list[str]:
    return [f"- {kind}: {item}" for item in items]


def reason(error: Exception) -> str:
    """Why nothing could be judged. Only our own words are shown, never another program's."""
    if isinstance(error, Trouble):
        return str(error)
    return f"the check itself has a fault ({quoted(type(error).__name__)})"
