"""Read one pull request's reviews and comments, and main, then set the guard's labels and comment.

It only reads, sets labels and writes one comment. The rule itself is in rules.py. When it is asked
to show whose turn it is, which turn.py works out, it also assigns the owner, and can write a
second comment, on a loop that went quiet.
"""

import http.client
import json
import re
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from tools.loop_guard import rules, turn
from tools.loop_guard.history import Absent, History, Unreadable
from tools.main_check import settings

API = "https://api.github.com"
TIMEOUT = 30
PAGE = 100
TRIES = 3  # for a read about main that fails
CLASH_TRIES = 5  # for a merge that GitHub has not worked out yet
PAUSE = 3  # seconds between tries
TOOLS = Path(__file__).parents[1]
ON, STUCK = "on", "stuck"  # show whose turn it is, and also tell the owner of a quiet loop
TELLING, TOLD = "telling", "told"
_MARK = re.compile(r"<!-- loop-turn (telling|told) ([0-9a-f]{40}) -->")


class GitHub:
    def __init__(self, repository: str, token: str) -> None:
        self.repository = repository
        self.token = token

    def call(self, method: str, path: str, payload: dict | None = None):
        url = f"{API}/repos/{self.repository}/{path}"
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "loop-guard"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None if payload is None else json.dumps(payload).encode()
        request = urllib.request.Request(url, data, headers, method=method)
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            if method != "GET" and response.url != url:
                raise urllib.error.URLError("the repository has moved, so nothing was written")
            return json.loads(response.read() or b"null")

    def get_all(self, path: str, key: str = "") -> list[dict]:
        """Every item of a list, from all its pages."""
        items: list[dict] = []
        page = 1
        while True:
            join = "&" if "?" in path else "?"
            answer = self.call("GET", f"{path}{join}per_page={PAGE}&page={page}")
            found = answer[key] if key else answer
            items += found
            if len(found) < PAGE:
                return items
            page += 1

    def get(self, path: str) -> dict:
        """One read about main, tried again when it fails."""
        tried = 0
        while True:
            try:
                return self.call("GET", path)
            # A connection can also end part-way, or the answer not be JSON.
            except (OSError, http.client.HTTPException, ValueError) as error:
                kind = Unreadable
                if isinstance(error, urllib.error.HTTPError):
                    error.close()  # it holds the response open
                    kind = Absent if error.code in (404, 422) else Unreadable
                tried += 1
                if tried == TRIES:
                    raise kind(type(error).__name__) from None
                time.sleep(PAUSE)

    def clashes(self, number: int) -> bool | None:
        """Whether bringing main in clashes. None when GitHub has not worked it out."""
        for left in reversed(range(CLASH_TRIES)):
            try:
                pull = self.get(f"pulls/{number}")
            except Unreadable:
                return None
            if not isinstance(pull, dict):
                return None
            mergeable = pull.get("mergeable")
            if mergeable is not None:
                return mergeable is not True
            if left:
                time.sleep(PAUSE)
        return None

    def open_pulls(self) -> list[int]:
        """The open pull requests into the default branch."""
        bases = [(pull["number"], pull["base"]) for pull in self.get_all("pulls")]
        return [number for number, base in bases if base["ref"] == base["repo"]["default_branch"]]

    def find_comment(self, number: int) -> rules.Entry | None:
        try:
            return rules.comment_from_api(self.call("GET", f"issues/comments/{number}"))
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            error.close()  # it holds the response open
            return None


@dataclass(frozen=True)
class Decider:
    """The check that decides whether an approval counts. Only its own app can report it."""

    name: str
    app: int

    def made(self, check: dict) -> bool:
        return check["name"] == self.name and (check.get("app") or {}).get("id") == self.app

    def left_out(self, checks: Iterable[dict]) -> list[dict]:
        """The others. It may wait for the owner, so what they wait for cannot wait for it."""
        return [check for check in checks if not self.made(check)]


def decider() -> Decider:
    found = settings.load(TOOLS / "main_check/config.toml")
    return Decider(found.check, found.app)


def ci_green(checks: list[dict], own_check: str, required: list[str]) -> bool:
    """True when some check passed, every required one did, and none failed or is unfinished."""
    others = [check for check in checks if check["name"] != own_check]
    passed = {check["name"] for check in others if check["conclusion"] == "success"}
    done = ("success", "neutral", "skipped")
    finished = all(check["conclusion"] in done for check in others)
    return bool(passed) and passed.issuperset(required) and finished


def run(github: GitHub, number: int, config: rules.Config, dry_run: bool, shown: str = "") -> str:
    """Update the pull request, unless this is a dry run, and return what was decided. `shown` is
    ON or STUCK to show whose turn it is; without it the ready label waits for every check."""
    data = github.call("GET", f"pulls/{number}")
    if shown and data["state"] != "open":
        return f"pull request {number}: not open, nothing written"
    reviews = github.get_all(f"pulls/{number}/reviews")
    comments = github.get_all(f"issues/{number}/comments")
    checks = github.get_all(f"commits/{data['head']['sha']}/check-runs", "check_runs")
    counted = decider().left_out(checks) if shown else checks
    green = ci_green(counted, config.own_check, config.required_checks)
    pull = rules.pull_from_api(data, reviews, comments, green)
    history = History(github.get, data["base"]["ref"], lambda: github.clashes(number))
    decision = rules.decide(pull, config, github.repository, github.find_comment, history)
    signs = None
    if shown:
        look = Look(github, config, data, reviews, comments, checks, pull, history)
        now = turn.work_out(look.facts(decision, shown == STUCK), datetime.now(UTC))
        ready = {config.labels["ready"]}
        labels = (decision.labels - ready) | (ready if now.his else set())
        decision = replace(decision, labels=labels, waits_for="")
        if pull.author in config.agent_authors:
            signs = Signs(look, now, decision.comment)

    current = {label["name"] for label in data["labels"]}
    if not dry_run:
        writes = [*_label_writes(number, current, decision.labels, config)]
        if not signs:
            writes += _comment_writes(number, comments, decision, config)
        for method, path, payload in writes:
            github.call(method, path, payload)
        if signs:
            signs.show()
    return "\n".join(
        [
            f"pull request {number}: {'dry run, nothing written' if dry_run else 'updated'}",
            f"add labels: {', '.join(sorted(decision.labels - current)) or 'none'}",
            *([signs.turn.line] if signs else []),
            decision.comment or "no comment needed",
        ]
    )


def _label_writes(number: int, current: set[str], wanted: frozenset[str], config: rules.Config):
    path = f"issues/{number}/labels"
    if wanted - current:
        yield "POST", path, {"labels": sorted(wanted - current)}
    # `escalated` is left out: a person decides when that is over.
    names = config.labels
    kept_in_step = re.compile(
        f"{re.escape(names['round'])}[0-9]+"
        f"|{re.escape(names['not_converging'])}|{re.escape(names['ready'])}"
    )
    for name in sorted(current - wanted):
        if kept_in_step.fullmatch(name):
            yield "DELETE", f"{path}/{urllib.parse.quote(name, safe='')}", None


def _comment_writes(
    number: int, comments: list[dict], decision: rules.Decision, config: rules.Config
):
    text = decision.comment
    for comment in comments:
        author = (comment["user"] or {}).get("login")
        if author == config.comment_author and comment["body"].startswith(rules.MARKER):
            text = text or decision.cleared
            if comment["body"] != text:
                yield "PATCH", f"issues/comments/{comment['id']}", {"body": text}
            return
    if text:
        yield "POST", f"issues/{number}/comments", {"body": text}


# region Whose turn it is


@dataclass(frozen=True)
class Look:
    """What was read of one pull request, and the facts in it that say whose turn it is."""

    github: GitHub
    config: rules.Config
    data: dict
    reviews: list[dict]
    comments: list[dict]
    checks: list[dict]
    pull: rules.Pull
    history: History

    @property
    def owner(self) -> str:
        return tomllib.loads((TOOLS / "loop/gates.toml").read_text(encoding="utf-8"))["owner"]

    def is_owner(self, user: dict | None) -> bool:
        return _login(user).lower() == self.owner.lower()

    def facts(self, decision: rules.Decision, quiet: bool) -> turn.Facts:
        """All of them, or Unreadable: none is guessed from a read that failed."""
        head, newest = self.pull.head, self.history.newest()
        held = self.history.main_held_by(head)
        # Judged by the main that it holds, so that a review is not called missing because main
        # moved: that is told apart below.
        before = History(self.github.get, newest=held)
        reviewed = rules.is_ready(replace(self.pull, ci_green=True), self.config, before)
        if self.history.failed or before.failed:
            raise Unreadable("a read failed")
        answers = self._answers()
        title = (answers[-1]["output"]["title"] or "") if answers else ""
        said = next((kind for kind in turn.KINDS if title.startswith(kind)), "")
        others = decider().left_out(self.checks)
        return turn.Facts(
            version=head,
            decider=decider().name,
            said=said,
            reviewed=reviewed,
            holds_main=held == newest,
            checks_passed=ci_green(others, self.config.own_check, self.config.required_checks),
            approved=self._approved(answers, said),
            draft=self.data["draft"],
            question=self._question_waits(),
            decision=bool(decision.problems),
            news=self._news() if quiet else None,
            main_moved=self._main_moved(newest) if quiet and held != newest else None,
        )

    def _answers(self) -> list[dict]:
        """The deciding check's on this commit, oldest first. Of each check GitHub gives only the
        latest unless asked for all, and an approval counts from the first one that asked."""
        name = urllib.parse.quote(decider().name)
        path = f"commits/{self.pull.head}/check-runs?check_name={name}&filter=all"
        found = self.github.get_all(path, "check_runs")
        done = [one for one in found if decider().made(one) and one["status"] == "completed"]
        return sorted(done, key=lambda one: (_moment(one["completed_at"]), one["id"]))

    def _approved(self, answers: list[dict], said: str) -> bool:
        """Whether the owner's newest verdict approves this commit, in time to count."""
        verdicts = [
            (_moment(one["submitted_at"]), one["id"], one["state"], one["commit_id"])
            for one in self.reviews
            if self.is_owner(one["user"])
            and one["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")
        ]
        at, _, state, commit = max(verdicts, default=(None, 0, "", ""))
        if (state, commit) != ("APPROVED", self.pull.head):
            return False
        asked = [
            _moment(one["completed_at"])
            for one in answers
            if (one["output"]["title"] or "").startswith(turn.WAITING)
        ]
        return said != turn.WAITING or at > asked[0]

    def _question_waits(self) -> bool:
        # It imports this file, by way of wait.py.
        from tools.loop import ask

        by_loop = [_login(one["user"]) in self.config.agent_authors for one in self.comments]
        loops = {
            one["id"] for one, is_loops in zip(self.comments, by_loop, strict=True) if is_loops
        }
        desk = SimpleNamespace(is_owner=self.is_owner, by_loop=lambda one: one["id"] in loops)
        return ask.waiting(desk, sorted(self.comments, key=ask.when)) is not None

    def _news(self) -> datetime:
        """When something last happened here. What a workflow's account writes is no news."""
        commit = self.github.get(f"commits/{self.pull.head}")
        times = [commit["commit"]["committer"]["date"]]
        times += [one[key] for one in self.checks for key in ("started_at", "completed_at")]
        times += [one["submitted_at"] for one in self.reviews]
        times += [
            one["created_at"]
            for one in self.comments
            if _login(one["user"]) != self.config.comment_author
        ]
        return max(_moment(at) for at in times if at)

    def _main_moved(self, newest: str) -> datetime:
        """When main got the oldest commit that this one lacks: a newer one is no news."""
        answer = self.github.get(f"compare/{self.pull.head}...{newest}?per_page=1")
        return _moment(answer["commits"][0]["commit"]["committer"]["date"])


class Signs:
    """Shows whose turn it is: the line in the guard's comment, and the owner's assignment, which
    is the notice. A mark in the comment says how far a run came, so that one cut short tells the
    owner twice and never not at all."""

    def __init__(self, look: Look, now: turn.Turn, notes: str) -> None:
        self.look, self.turn = look, now
        self._path = f"issues/{look.pull.number}"
        self._notes = notes.removeprefix(rules.MARKER).strip() or rules.FOOTER
        by_us = [
            one
            for one in look.comments
            if _login(one["user"]) == look.config.comment_author and one["body"]
        ]
        self._ours = [one["body"] for one in by_us]
        mine = next((one for one in by_us if one["body"].startswith(rules.MARKER)), None)
        self._id = mine["id"] if mine else 0
        self._body = mine["body"] if mine else ""
        lines = self._body.splitlines()
        found = _MARK.fullmatch(lines[1]) if len(lines) > 1 else None
        self._mark = (found[1], found[2]) if found else None

    def show(self) -> None:
        head = self.look.pull.head
        if self.turn.his:
            if self._mark != (TOLD, head):
                self._write(TELLING)
                self._assign("DELETE")  # assigning someone who is on already sends no notice
                self._assign("POST")
            self._write(TOLD)
        elif self.turn.awaited == turn.QUESTION:
            # The owner stays on for the question, and is told of this version once it is answered.
            self._write(TELLING if self._mark else "")
        else:
            if self._mark:  # without it, someone else assigned the owner, for a reason of theirs
                self._write(TELLING)
                self._assign("DELETE")
            self._write("")
        if self.turn.stuck:
            self._say_stuck()

    def _write(self, mark: str) -> None:
        marks = [f"<!-- loop-turn {mark} {self.look.pull.head} -->"] if mark else []
        body = "\n".join([rules.MARKER, *marks, self.turn.line, "", self._notes])
        if body == self._body:
            return
        call = self.look.github.call
        if self._id:
            call("PATCH", f"issues/comments/{self._id}", {"body": body})
        else:
            self._id = call("POST", f"{self._path}/comments", {"body": body})["id"]
        self._body = body

    def _assign(self, method: str) -> None:
        look = self.look
        if method == "DELETE" and not any(map(look.is_owner, look.data["assignees"])):
            return
        made = look.github.call(method, f"{self._path}/assignees", {"assignees": [look.owner]})
        # GitHub answers as if all were well when it will not assign someone.
        if method == "POST" and not any(map(look.is_owner, made["assignees"])):
            raise Unreadable("the owner could not be assigned")

    def _say_stuck(self) -> None:
        """One new comment, as an edit sends no notice, for each commit and thing awaited."""
        mark = f"<!-- loop-stuck {self.look.pull.head} {self.turn.awaited} -->"
        if any(body.startswith(mark) for body in self._ours):
            return
        words = f"Stuck: nothing to approve or merge yet. @{self.look.owner} {self.turn.line}"
        self.look.github.call("POST", f"{self._path}/comments", {"body": f"{mark}\n{words}"})


def _login(user: dict | None) -> str:
    return (user or {}).get("login", "")  # null when the account was deleted


def _moment(text: str) -> datetime:
    return datetime.fromisoformat(text)


# endregion
