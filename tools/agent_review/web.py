"""Requests that carry a key. No redirect is followed, and every failure is in our own words."""

import http.client
import json
import re
import urllib.error
import urllib.request
from collections.abc import Iterator, Mapping
from contextlib import contextmanager

from tools.agent_review import settings


class Trouble(Exception):
    """Something went wrong. The reason is ours, never a server's or Python's.

    `path` names a file in the change, so it is untrusted: post it as such, never log it.
    """

    def __init__(self, reason: str, path: str = "") -> None:
        super().__init__(reason)
        self.path = path


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib sends every header on to the new address, the key too. Fail instead."""

    def redirect_request(self, *_):
        return None


@contextmanager
def ask(
    who: str, method: str, url: str, headers: dict[str, str], payload: object = None
) -> Iterator:
    """The open response. A failure in it becomes a Trouble: Python's errors can quote a header."""
    data = None if payload is None else json.dumps(payload).encode()
    headers = headers | {"Content-Type": "application/json"}
    request = urllib.request.Request(url, data, headers, method=method)
    # An empty ProxyHandler: a proxy named in a variable is not used.
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=settings.CALL_SECONDS) as response:
            yield response
    except urllib.error.HTTPError as error:
        error.close()  # it holds the response open
        raise Trouble(f"{who} answered HTTP {int(error.code)}") from None
    except (OSError, http.client.HTTPException, ValueError):
        raise Trouble(f"{who} could not be reached, or its answer could not be read") from None


def token(env: Mapping[str, str], name: str) -> str:
    """A key that fits in a header. One with a line break would end up in Python's own error."""
    value = env.get(name, "").strip()
    if not re.fullmatch(r"[!-~]{8,}", value):
        raise Trouble(f"{name} is missing or malformed")
    return value


class GitHub:
    def __init__(self, repository: str, key: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", repository):
            raise Trouble("GITHUB_REPOSITORY is not owner/name")
        self.repository = repository
        self.key = key

    def call(self, method: str, path: str, payload: object = None):
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.key}",
            "User-Agent": "agent-review",
        }
        url = f"{settings.GITHUB}/{path}"
        with ask("GitHub", method, url, headers, payload) as response:
            return json.loads(response.read() or b"null")

    def get(self, path: str):
        return self.call("GET", f"repos/{self.repository}/{path}")

    def post(self, path: str, payload: object):
        return self.call("POST", f"repos/{self.repository}/{path}", payload)
