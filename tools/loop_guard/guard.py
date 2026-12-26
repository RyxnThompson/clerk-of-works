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
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from types import SimpleNamespace

from tools.loop_guard import roles, rules, turn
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
_MARK = re.compile(rf"{rules.MARKER}\s+<!-- loop-turn (telling|told) ([0-9a-f]{{40}}) -->")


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


def chosen_models() -> roles.Settings | roles.Unusable:
    """The settings beside this file: main's, as the guard runs from main."""
    try:
        return roles.load((TOOLS.parent / roles.FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return roles.Unusable("it cannot be read")
    except roles.Unusable as why:
        return why


def model_notes(
    blocks: dict[str, rules.Fields],
    config: rules.Config,
    find_comment: Callable[[int], rules.Entry | None],
) -> list[str]:
    def brief(block: rules.Fields) -> str:
        """The text of the block's brief, or nothing when it is no trusted account's."""
        link = rules.LINK.fullmatch(block.get("brief", ""))
        found = find_comment(int(link[3])) if link else None
        return found.body if found and found.author in config.trusted_authors else ""

    return roles.notes(blocks, chosen_models(), brief)


def decider() -> settings.Settings:
    """The check that decides whether an approval counts, and the only app that can report it."""
    return settings.load(TOOLS / "main_check/config.toml")


def is_decider(check: dict) -> bool:
    found = decider()
    return (check["name"], (check.get("app") or {}).get("id")) == (found.check, found.app)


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
    counted = [one for one in checks if not (shown and is_decider(one))]
    green = ci_green(counted, config.own_check, config.required_checks)
    pull = rules.pull_from_api(data, reviews, comments, green)
    history = History(github.get, data["base"]["ref"], lambda: github.clashes(number))
    find = cache(github.find_comment)
    decision = rules.decide(pull, config, github.repository, find, history)
    more = model_notes(decision.blocks, config, find)
    decision = replace(decision, notes=(*decision.notes, *more))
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
        reviewed = any(
            rules.is_ready(replace(self.pull, ci_green=True, reviews=some), self.config, before)
            for some in (self.pull.reviews, self._without_closed_requests())
        )
        if self.history.failed or before.failed:
            raise Unreadable("a read failed")
        answers = self._answers()
        title = (answers[-1]["output"]["title"] or "") if answers else ""
        said = next((kind for kind in turn.KINDS if title.startswith(kind)), "")
        return turn.Facts(
            version=head,
            decider=decider().check,
            said=said,
            reviewed=reviewed,
            holds_main=held == newest,
            checks_passed=self.pull.ci_green,
            approved=self._approved(answers, said),
            draft=self.data["draft"],
            question=self._question_waits(),
            decision=bool(decision.problems),
            news=self._news() if quiet else None,
            main_moved=self._main_moved(newest) if quiet and held != newest else None,
        )

    def _without_closed_requests(self) -> tuple[rules.Entry, ...]:
        """The reviews but for the owner's own from before they approved: that closes a request."""
        own = [one for one in self.pull.reviews if one.author.lower() == self.owner.lower()]
        approved = max((one.at for one in own if one.state == "APPROVED"), default=None)
        return tuple(
            one for one in self.pull.reviews if one not in own or not approved or one.at > approved
        )

    def _answers(self) -> list[dict]:
        """The deciding check's on this commit, oldest first. Of each check GitHub gives only the
        latest unless asked for all, and an approval counts from the first one that asked."""
        name = urllib.parse.quote(decider().check)
        path = f"commits/{self.pull.head}/check-runs?check_name={name}&filter=all"
        found = self.github.get_all(path, "check_runs")
        done = [one for one in found if is_decider(one) and one["status"] == "completed"]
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

        agents = self.config.agent_authors
        desk = SimpleNamespace(
            is_owner=self.is_owner, by_loop=lambda one: _login(one["user"]) in agents
        )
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
        author = look.config.comment_author
        self._ours = [one for one in look.comments if _login(one["user"]) == author]
        mine = self._starting(rules.MARKER) or {"id": 0, "body": ""}
        self._id, self._body = mine["id"], mine["body"]
        found = _MARK.match(self._body)
        self._mark = found.groups() if found else None

    def _starting(self, mark: str) -> dict | None:
        return next((one for one in self._ours if (one["body"] or "").startswith(mark)), None)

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
        if self._starting(mark):
            return
        words = f"Stuck: nothing to approve or merge yet. @{self.look.owner} {self.turn.line}"
        self.look.github.call("POST", f"{self._path}/comments", {"body": f"{mark}\n{words}"})


def _login(user: dict | None) -> str:
    return (user or {}).get("login", "")  # null when the account was deleted


def _moment(text: str) -> datetime:
    return datetime.fromisoformat(text)


# endregion
