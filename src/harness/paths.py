"""Path matching with gitignore-style globs (supports ``**``)."""

from __future__ import annotations

import re
from functools import lru_cache


@lru_cache(maxsize=512)
def _compile(pattern: str) -> re.Pattern[str]:
    regex = ""
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            regex += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            regex += ".*"
            i += 2
        elif pattern[i] == "*":
            regex += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            regex += "[^/]"
            i += 1
        else:
            regex += re.escape(pattern[i])
            i += 1
    return re.compile(f"^{regex}$")


def normalise(path: str) -> str:
    path = path.replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path


def matches(path: str, pattern: str, ignore_case: bool = False) -> bool:
    """Return True if ``path`` matches ``pattern``.

    Patterns without a slash also match against the file name alone,
    so ``*.pem`` matches ``certs/server.pem``. ``ignore_case`` is for red lines:
    Windows and macOS file systems usually ignore case, so `.Harness/Config.toml`
    is the same file as `.harness/config.toml` there.
    """
    path = normalise(path)
    if ignore_case:
        path, pattern = path.lower(), pattern.lower()
    if _compile(pattern).match(path):
        return True
    if "/" not in pattern:
        return bool(_compile(pattern).match(path.rsplit("/", 1)[-1]))
    return False


def matches_any(
    path: str, patterns: list[str] | tuple[str, ...], ignore_case: bool = False
) -> bool:
    return any(matches(path, p, ignore_case) for p in patterns)
