"""Count a Claude Code session from the files it keeps on its own machine.

Those files hold everything that was said and printed in the session. Only numbers, times and
models' names leave this module, and tokens.py shows a name only if it is on its list.
"""

import json
import os
import re
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path

_ID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_NUMBERS = (
    "input_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "output_tokens",
)
_MOST = 10**12  # no answer has this many tokens, so a larger number is not a count
# What a line raises that is broken, or has not the form that `_add` expects.
_ODD = (ValueError, TypeError, AttributeError, OverflowError, RecursionError)


def read(environment: Mapping[str, str]) -> tuple[str, list[tuple], bool] | None:
    """The session's id, its answers and whether nothing was left out, or None if this process is
    not in a Claude Code session. An answer is its model, its time and its four numbers."""
    session = environment.get("CLAUDE_CODE_SESSION_ID", "")
    if not _ID.fullmatch(session):
        return None
    home = environment.get("CLAUDE_CONFIG_DIR")
    projects = (Path(home) if home else Path.home() / ".claude") / "projects"
    main = list(projects.glob(f"*/{session}.jsonl"))
    found: dict[str, tuple] = {}
    gaps: list = [] if main else ["no main file"]
    for file in [*main, *_of_sub_agents(projects, session, gaps)]:
        for line in _lines(file, gaps):
            try:
                _add(line, found)
            except _ODD:
                gaps.append(file)
    return session, list(found.values()), not gaps


def _of_sub_agents(projects: Path, session: str, gaps: list) -> Iterator[Path]:
    for folder in projects.glob(f"*/{session}"):
        for where, folders, files in os.walk(folder, onerror=gaps.append):
            for name in sorted([*folders, *files]):
                if name.endswith(".jsonl"):
                    yield Path(where, name)


def _lines(file: Path, gaps: list) -> list[bytes]:
    """The whole lines. What follows the last line break is still being written."""
    try:
        if not file.is_file():  # a pipe would never end
            raise OSError
        return [line for line in file.read_bytes().split(b"\n")[:-1] if line.strip()]
    except OSError:
        gaps.append(file)
        return []


def _add(line: bytes, found: dict[str, tuple]) -> None:
    """Add a line's answer, once for each id, with the highest of each number. Raises one of
    `_ODD` if anything is left out."""
    entry = json.loads(line.decode("utf-8"))
    if entry.get("type") == "system" and entry.get("subtype") == "compact_boundary":
        raise ValueError("summarised: the call that did it is not in the file")
    if entry.get("type") != "assistant":
        return
    message = entry.get("message")
    usage = message.get("usage")
    numbers = tuple(usage.get(name) for name in _NUMBERS)
    if not all(type(number) is int and 0 <= number < _MOST for number in numbers):
        raise ValueError("not four whole numbers")
    if any(numbers):  # all noughts is the tool's own message, not a model's answer
        name, at = message.get("id"), datetime.fromisoformat(entry.get("timestamp"))
        if not name or not isinstance(name, str) or at.tzinfo is None:
            raise ValueError("no id, or a time with no zone")
        at = at.astimezone(UTC)
        model, first, highest = found.get(name, (message.get("model"), at, numbers))
        found[name] = model, min(first, at), tuple(map(max, highest, numbers))
    if any(step.get("type") != "message" for step in usage.get("iterations") or []):
        raise ValueError("a step that the four numbers leave out")
