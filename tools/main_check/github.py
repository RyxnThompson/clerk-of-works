"""What is asked of GitHub: three lists, and one check posted.

Every answer is checked here, never trusted because of a filter in the address. No redirect is
followed, as it would take a token to another address. Every failure is a Trouble, in our words.
"""

import http.client
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import NamedTuple

from tools.main_check.settings import Trouble

PAGE = 100
TRIES = 3  # for a read; the one post is never repeated
PAUSE = 0.5  # seconds between tries
CALL_SECONDS = 30
MOST_PAGES = 200
COMMIT = re.compile(r"[0-9a-f]{40}")
_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


class Pull(NamedTuple):
    number: int
    author: str
    first: str  # the first line of its description


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


def variable(env: Mapping[str, str], name: str, form: str) -> str:
    value = env.get(name, "")
    if not re.fullmatch(form, value):
        raise Trouble(f"{name} is missing or malformed")
    return value


class GitHub:
    def __init__(self, env: Mapping[str, str]) -> None:
        self._env = env

    def _call(
        self, method: str, path: str, token: str, payload: dict | None = None
    ) -> tuple[object, bool]:
        """The answer, and whether GitHub says that another page follows it."""
        api = variable(self._env, "GITHUB_API_URL", r"https?://[!-~]+")
        repository = variable(self._env, "GITHUB_REPOSITORY", r"[\w-]+/[\w.-]+")
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {variable(self._env, token, '[!-~]{8,}')}",
            "Content-Type": "application/json",
            "User-Agent": "main-check",
        }
        data = None if payload is None else json.dumps(payload).encode()
        url = f"{api}/repos/{repository}/{path}"
        request = urllib.request.Request(url, data, headers, method=method)
        what = path.partition("?")[0]
        try:
            opener = urllib.request.build_opener(_NoRedirect)
            with opener.open(request, timeout=CALL_SECONDS) as response:
                link = response.headers.get("Link") or ""
                return json.loads(response.read()), 'rel="next"' in link
        except urllib.error.HTTPError as error:
            error.close()  # it holds the response open
            raise Trouble(f"GitHub answered HTTP {int(error.code)} for {what}") from None
        except (OSError, http.client.HTTPException, ValueError):
            raise Trouble(f"GitHub's answer for {what} could not be read") from None

    def _page(self, path: str) -> tuple[object, bool]:
        for _ in range(TRIES - 1):
            try:
                return self._call("GET", path, "GITHUB_TOKEN")
            except Trouble:
                time.sleep(PAUSE)
        return self._call("GET", path, "GITHUB_TOKEN")

    def _list(self, path: str, query: str, key: str = "") -> list[dict]:
        """Every item of a list, from all its pages, and no fewer than GitHub says there are."""
        items: list[dict] = []
        for page in range(1, MOST_PAGES + 1):
            answer, more = self._page(f"{path}?{query}per_page={PAGE}&page={page}")
            found = answer.get(key) if key and isinstance(answer, dict) else answer
            if not isinstance(found, list) or not all(isinstance(item, dict) for item in found):
                raise Trouble(f"GitHub's answer for {path} has an unexpected shape")
            items += found
            if more or len(found) == PAGE:  # a page may be short and not the last
                continue
            if key:
                with _shape(path):
                    if int(answer["total_count"]) > len(items):
                        raise Trouble(f"GitHub's list for {path} is cut short")
            return items
        raise Trouble(f"GitHub's list for {path} does not end")

    def pulls(self, commit: str, branch: str) -> list[Pull]:
        """The open pull requests of this commit into `branch`."""
        found = []
        for pull in self._list("pulls", f"state=open&base={urllib.parse.quote(branch, safe='')}&"):
            with _shape("a pull request"):
                where = (pull["state"], pull["base"]["ref"], pull["head"]["sha"])
                if where == ("open", branch, commit):
                    first = re.split(r"\r\n?|\n", pull.get("body") or "")[0]
                    found.append(Pull(int(pull["number"]), _login(pull), first))
        return found

    def verdicts(self, number: int) -> list[tuple[str, str, str, str]]:
        """Who, state, commit and time of each review but comments, in the order given."""
        found = []
        for review in self._list(f"pulls/{number}/reviews", ""):
            with _shape("a review"):
                if review["state"] in ("COMMENTED", "PENDING"):
                    continue
                if review["state"] not in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
                    raise Trouble("GitHub gave a review a state that is not known")
                at = _time(review["submitted_at"])
                found.append((_login(review), review["state"], str(review["commit_id"]), at))
        return found

    def own_checks(self, commit: str, name: str, app: int) -> list[dict]:
        """The checks of this name that our app itself put on this commit, oldest first."""
        found = []
        for check in self._list(f"commits/{commit}/check-runs", "filter=all&", "check_runs"):
            with _shape("a check"):
                its_app = check["app"]["id"] if check["app"] is not None else None
                if (its_app, check["name"], check["head_sha"]) == (app, name, commit):
                    found.append((int(check["id"]), check))
        return [check for _, check in sorted(found, key=lambda pair: pair[0])]

    def began(self, main: str, run: str) -> str:
        """When the first job of this run began. A run by hand has its jobs on main's commit."""
        times = []
        for job in self._list(f"commits/{main}/check-runs", "filter=all&", "check_runs"):
            with _shape("a job"):
                if f"/actions/runs/{run}/" in str(job["details_url"]):
                    times.append(_time(job["started_at"]))
        if not times:
            raise Trouble("GitHub does not say when this run began")
        return min(times)

    def post(self, check: dict) -> None:
        with _shape("the check that was posted"):
            int(self._call("POST", "check-runs", "CHECK_TOKEN", check)[0]["id"])


@contextmanager
def _shape(what: str) -> Iterator[None]:
    """Reading an answer of another shape than GitHub documents is a Trouble."""
    try:
        yield
    except (KeyError, TypeError, ValueError, AttributeError):
        raise Trouble(f"GitHub's answer for {what} has an unexpected shape") from None


def _login(item: dict) -> str:
    """Who, or nobody when the account is gone."""
    return str(item["user"]["login"]) if item["user"] is not None else ""


def _time(value: object) -> str:
    if not isinstance(value, str) or not _TIME.fullmatch(value):
        raise ValueError
    return value


def finished(check: dict) -> str:
    """When one of our own checks was completed. The form sorts as text."""
    with _shape("a check"):
        return _time(check["completed_at"])
