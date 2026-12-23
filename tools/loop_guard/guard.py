"""Read one pull request's reviews and comments, and main, then set the guard's labels and comment.

It only reads, sets labels and writes one comment. The rule itself is in rules.py.
"""

import http.client
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from tools.loop_guard import rules
from tools.loop_guard.history import History, Unreadable

API = "https://api.github.com"
TIMEOUT = 30
PAGE = 100
TRIES = 3  # for a read about main that fails
CLASH_TRIES = 5  # for a merge that GitHub has not worked out yet
PAUSE = 3  # seconds between tries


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
            answer = self.call("GET", f"{path}?per_page={PAGE}&page={page}")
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
                if isinstance(error, urllib.error.HTTPError):
                    error.close()  # it holds the response open
                tried += 1
                if tried == TRIES:
                    raise Unreadable(type(error).__name__) from None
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


def ci_green(checks: list[dict], own_check: str, required: list[str]) -> bool:
    """True when some check passed, every required one did, and none failed or is unfinished."""
    others = [check for check in checks if check["name"] != own_check]
    passed = {check["name"] for check in others if check["conclusion"] == "success"}
    done = ("success", "neutral", "skipped")
    finished = all(check["conclusion"] in done for check in others)
    return bool(passed) and passed.issuperset(required) and finished


def run(github: GitHub, number: int, config: rules.Config, dry_run: bool) -> str:
    """Update the pull request, unless this is a dry run, and return what was decided."""
    data = github.call("GET", f"pulls/{number}")
    reviews = github.get_all(f"pulls/{number}/reviews")
    comments = github.get_all(f"issues/{number}/comments")
    checks = github.get_all(f"commits/{data['head']['sha']}/check-runs", "check_runs")
    green = ci_green(checks, config.own_check, config.required_checks)
    pull = rules.pull_from_api(data, reviews, comments, green)
    history = History(github.get, data["base"]["ref"], lambda: github.clashes(number))
    decision = rules.decide(pull, config, github.repository, github.find_comment, history)

    current = {label["name"] for label in data["labels"]}
    writes = [
        *_label_writes(number, current, decision.labels, config),
        *_comment_writes(number, comments, decision, config),
    ]
    if not dry_run:
        for method, path, payload in writes:
            github.call(method, path, payload)
    return "\n".join(
        [
            f"pull request {number}: {'dry run, nothing written' if dry_run else 'updated'}",
            f"add labels: {', '.join(sorted(decision.labels - current)) or 'none'}",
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
