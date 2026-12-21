"""Tell people when a newer release is out, the way pip does.

The latest release is the highest `vX.Y.Z` tag on the repository the clerk was
installed from (pip records that in `direct_url.json`), or on the clerk's own
repository when it came from PyPI. That works for GitHub, GitLab or an internal
mirror, over SSH or HTTPS, with whatever access the person already has.

It never slows a command down: commands only read a small cache, and a stale
cache is refreshed by a detached background process, at most once a day. It
never prompts for credentials, stays silent when offline, and is off in CI, in
agent hooks, for editable installs and when CLERK_NO_UPDATE_CHECK is set. In git
hooks it is off because the hook launcher sets CLERK_NO_UPDATE_CHECK=1 for the
pre-commit check (pre-push and trailers are quiet commands).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from importlib import metadata
from pathlib import Path

from clerk_of_works import __version__, git

DIST = "clerk-of-works"
DEFAULT_SOURCE = "https://github.com/clerk-of-works-org/clerk-of-works.git"
# Installed from PyPI rather than git: releases are still read from the tags on
# DEFAULT_SOURCE, but the upgrade command is a plain `pip install --upgrade`.
PYPI = "pypi"
EVERY = 24 * 60 * 60
TIMEOUT = 10
_TAG = re.compile(r"refs/tags/[vV]?(\d+)\.(\d+)\.(\d+)$")
QUIET_COMMANDS = {"hook", "trailers", "pre-push"}
CI_VARS = ("CI", "GITHUB_ACTIONS", "GITLAB_CI", "TF_BUILD", "JENKINS_URL", "BUILDKITE")


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", text)[:3])


def cache_file() -> Path:
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"])
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "clerk-of-works" / "update.json"


def install() -> tuple[str, bool]:
    """Where this copy was installed from, and whether it is an editable checkout."""
    try:
        data = json.loads(metadata.distribution(DIST).read_text("direct_url.json") or "{}")
    except (metadata.PackageNotFoundError, ValueError):
        return PYPI, False
    if data.get("dir_info", {}).get("editable"):
        return "", True
    url = str(data.get("url", ""))
    if "vcs_info" in data and url:
        return url, False
    return PYPI, False


def latest_tag(source: str, run=subprocess.run) -> str:
    """Highest release tag on the source repository, or "" if it cannot be reached."""
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",  # never ask for a password
        "GIT_ASKPASS": "",
        "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o ConnectTimeout=5",
    }
    try:
        proc = run(
            git.command(
                # Programs a repository's config names to fetch passwords are not run.
                *("-c", "credential.helper=", "-c", "core.askPass="),
                *("ls-remote", "--tags", "--refs", DEFAULT_SOURCE if source == PYPI else source),
            ),
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
            env=env,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    versions = [
        tuple(int(n) for n in m.groups())
        for line in proc.stdout.splitlines()
        if (m := _TAG.search(line.strip()))
    ]
    return ".".join(map(str, max(versions))) if versions else ""


def read_cache() -> dict:
    try:
        return json.loads(cache_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def refresh(source: str) -> str:
    latest = latest_tag(source)
    cached = read_cache()
    record = {
        "checked": time.time(),
        "source": source,
        # Keep the last known release if this attempt could not reach the source.
        "latest": latest or (cached.get("latest", "") if cached.get("source") == source else ""),
    }
    with _suppress():
        path = cache_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record), encoding="utf-8")
    return record["latest"]


def upgrade_command(source: str) -> str:
    if "pipx" in Path(sys.prefix).parts:
        return f"pipx upgrade {DIST}"
    if source == PYPI:
        return f"pip install --upgrade {DIST}"
    url = source if source.startswith("git+") else f"git+{source}"
    return f'pip install --upgrade "{DIST} @ {url}"'


def message(latest: str, source: str, current: str = __version__) -> str:
    if not latest or _version(latest) <= _version(current):
        return ""
    return (
        f"clerk: a new release is available: {current} -> {latest}. "
        f"To update, run: {upgrade_command(source)}\n"
        "See what changed in the CHANGELOG. Set CLERK_NO_UPDATE_CHECK=1 to stop these notices."
    )


def enabled(command: str, environ=os.environ, stream=sys.stderr) -> bool:
    if command in QUIET_COMMANDS or environ.get("CLERK_NO_UPDATE_CHECK"):
        return False
    if any(environ.get(name) for name in CI_VARS):
        return False
    return stream.isatty()


def notice(command: str) -> str:
    """Called after a command. Reads the cache; refreshes it in the background."""
    with _suppress():
        if not enabled(command):
            return ""
        source, editable = install()
        if editable:
            return ""
        cached = read_cache()
        fresh = cached.get("source") == source and time.time() - cached.get("checked", 0) < EVERY
        if not fresh:
            _refresh_in_background(source)
        return message(cached.get("latest", ""), source) if cached.get("source") == source else ""
    return ""


def status() -> str:
    """One line for `clerk doctor`. Checks now, with a short timeout."""
    source, editable = install()
    if editable:
        return f"info clerk {__version__} (editable install, so no update check)"
    latest = refresh(source)
    if not latest:
        return f"info clerk {__version__} (could not reach {source} to check for updates)"
    if _version(latest) > _version(__version__):
        return f"warn clerk {__version__}, {latest} is available | fix: {upgrade_command(source)}"
    return f"ok   clerk {__version__} is the latest release"


def _refresh_in_background(source: str) -> None:
    flags = 0
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    # -P and the cache folder as the working folder: the project's own files (a
    # json.py, a clerk_of_works/ folder, its git config) must not be what runs.
    folder = cache_file().parent
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.Popen(
        [sys.executable, "-P", "-m", "clerk_of_works.update", source],
        cwd=folder,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=os.name != "nt",
        creationflags=flags,
    )


class _suppress:
    """An update notice must never break or slow down real work."""

    def __enter__(self) -> None:
        return None

    def __exit__(self, kind, exc, tb) -> bool:
        return kind is not None and issubclass(kind, Exception)


if __name__ == "__main__":
    refresh(sys.argv[1] if len(sys.argv) > 1 else install()[0] or DEFAULT_SOURCE)
