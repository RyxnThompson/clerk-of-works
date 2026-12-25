"""The settings, read from main's copy of config.toml, and the path patterns in them."""

import re
import tomllib
from dataclasses import MISSING, dataclass, fields
from pathlib import Path

ISSUE = "{issue}"  # stands for an issue's number, in the settings of cards


class Trouble(Exception):
    """Something could not be read or trusted. The reason is in our own words."""


@dataclass(frozen=True)
class Cards:
    """Only for a project whose builds are held to cards."""

    card: str  # where the card of an issue is
    own: list[str]  # path patterns: all that a pull request which plans may hold
    block: str  # the name of the fenced block with the card's list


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
    cards: Cards | None = None


def load(path: Path) -> Settings:
    try:
        found = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Trouble(f"the settings could not be read ({type(error).__name__})") from None
    cards = found.pop("cards", None)
    _check(Settings, found, "the settings lack")
    if cards is not None:
        if not isinstance(cards, dict):
            raise Trouble("the setting `cards` is empty or of the wrong kind")
        _check(Cards, cards, "the settings of `cards` lack")
        if ISSUE not in cards["card"]:
            raise Trouble(f"the setting `card` does not hold `{ISSUE}`")
        cards = Cards(**cards)
    settings = Settings(**found, cards=cards)
    if not all(re.fullmatch(r"[A-Za-z0-9-]+", name) for name in settings.claims):
        raise Trouble("a name in `claims` is no trailer's name")
    return settings


def _check(kind: type, found: dict, lack: str) -> None:
    """That a table holds every name of its kind that has no default, no other, and none empty."""
    known = [field for field in fields(kind) if field.default is MISSING]
    if set(found) != {field.name for field in known}:
        raise Trouble(f"{lack} a name, or hold one that is not known")
    for field in known:
        value = found[field.name]
        good = type(value) is field.type  # so that `true` is no number
        if field.type == list[str]:
            good = isinstance(value, list) and all(isinstance(x, str) and x for x in value)
        if not good or value in ("", []):
            raise Trouble(f"the setting `{field.name}` is empty or of the wrong kind")


def matches(path: str, patterns: list[str]) -> bool:
    """Whether a path fits a pattern: `**` is any depth, `*` and `?` stay in one folder."""
    return any(_pattern(pattern).fullmatch(path) for pattern in patterns)


def _pattern(pattern: str) -> re.Pattern:
    parts = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    split = re.split(r"(\*\*/|\*\*|\*|\?)", pattern)
    # DOTALL, because a file's name may hold a line break.
    return re.compile("".join(parts.get(part, re.escape(part)) for part in split), re.DOTALL)
