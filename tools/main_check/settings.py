"""The settings, read from main's copy of config.toml, and the path patterns in them."""

import re
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path


class Trouble(Exception):
    """Something could not be read or trusted. The reason is in our own words."""


@dataclass(frozen=True)
class Settings:
    check: str  # the name of the check
    app: int  # the number of the app that reports it
    branch: str
    people: list[str]  # who decides
    reads: list[str]  # jobs that only read the change
    runs: list[str]  # jobs that run the change's own code
    defining: list[str]  # path patterns: what defines the checks
    judge: list[str]  # the code that judges
    tests: list[str]
    claims: list[str]  # commit trailers that clear a finding


def load(path: Path) -> Settings:
    try:
        found = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Trouble(f"the settings could not be read ({type(error).__name__})") from None
    if set(found) != {field.name for field in fields(Settings)}:
        raise Trouble("the settings lack a name, or hold one that is not known")
    settings = Settings(**found)
    for field in fields(Settings):
        value = found[field.name]
        good = type(value) is field.type  # so that `true` is no number
        if field.type == list[str]:
            good = isinstance(value, list) and all(isinstance(x, str) and x for x in value)
        if not good or value in ("", []):
            raise Trouble(f"the setting `{field.name}` is empty or of the wrong kind")
    if not all(re.fullmatch(r"[A-Za-z0-9-]+", name) for name in settings.claims):
        raise Trouble("a name in `claims` is no trailer's name")
    return settings


def matches(path: str, patterns: list[str]) -> bool:
    """Whether a path fits a pattern: `**` is any depth, `*` and `?` stay in one folder."""
    return any(_pattern(pattern).fullmatch(path) for pattern in patterns)


def _pattern(pattern: str) -> re.Pattern:
    parts = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    split = re.split(r"(\*\*/|\*\*|\*|\?)", pattern)
    # DOTALL, because a file's name may hold a line break.
    return re.compile("".join(parts.get(part, re.escape(part)) for part in split), re.DOTALL)
