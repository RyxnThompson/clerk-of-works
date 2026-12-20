"""Record what the clerk catches before CI, so its effect can be measured.

Each block or warning from an agent hook, the commit hook or the pre-push check
appends one line to `.clerk/local/caught.jsonl`: rule, severity, file, line,
layer, time and task. Never the message or the text of the line, which could
hold a secret. The commit hook then labels the commit with the blocks caught
since the last one:

    Clerk-Caught: 2 (hook-bypass, secrets)

Recording is best effort: a missing, broken or unwritable log never fails a
commit or an agent's tool call.
"""

from __future__ import annotations

import contextlib
import json
import re
import time
from pathlib import Path

from clerk_of_works import git, guards
from clerk_of_works.findings import Finding

LOG = Path(".clerk") / "local" / "caught.jsonl"
MAX_BYTES = 256 * 1024  # then the log moves to caught.jsonl.1, replacing the older one
COUNTED = LOG.with_name("caught.counted")  # when a commit last counted the log
TRAILER = "Clerk-Caught"


COUNTED_LAYERS = ("agent", "commit")  # where a block stopped the change itself
_RULE = re.compile(r"^[a-z0-9-]+$")


def record(root: Path, findings: list[Finding], layer: str) -> None:
    """Best effort: nothing here may fail a commit, a push or an agent's tool call."""
    if not findings:
        return
    with contextlib.suppress(Exception):  # a bad active-task.json, say
        task, _ = guards.active_scope(root)
        base = {"layer": layer, "time": time.time(), "task": task}
        _append(root, [
            {"rule": f.rule, "severity": f.severity, "path": f.path, "line": f.line, **base}
            for f in findings
        ])  # fmt: skip


def mark_counted(root: Path) -> None:
    """Note that a commit has counted everything so far, so a rebase does not count it again."""
    with contextlib.suppress(OSError):
        (root / COUNTED).write_text(str(time.time()), encoding="utf-8")


def _append(root: Path, entries_: list[dict]) -> None:
    path = root / LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):  # another writer rotated first, or holds the file
        if path.is_file() and path.stat().st_size > MAX_BYTES:
            path.replace(path.with_name(f"{LOG.name}.1"))
    with path.open("a", encoding="utf-8") as handle:
        handle.write("".join(json.dumps(e) + "\n" for e in entries_))


def _counted(root: Path) -> float:
    try:
        return _time({"time": float((root / COUNTED).read_text(encoding="utf-8"))})
    except (OSError, ValueError):
        return 0.0


def _time(entry: dict) -> float:
    value = entry.get("time")
    try:
        return float(value) if isinstance(value, (int, float)) else 0.0
    except OverflowError:
        return 0.0


def entries(root: Path) -> list[dict]:
    """Every readable line of the log, the rotated part first. Broken lines are skipped."""
    found = []
    for name in (f"{LOG.name}.1", LOG.name):
        try:
            text = (root / LOG).with_name(name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            with contextlib.suppress(ValueError, RecursionError):
                entry = json.loads(line)
                if isinstance(entry, dict):
                    found.append(entry)
    return found


def trailer_value(root: Path, accepted: list[dict]) -> str:
    """ "<n> (<rules>)" for distinct blocks logged since the last commit, or "".

    Only blocks from the agent's tool calls and the commit hook count: each stopped
    the change it was raised on. Warnings, the end-of-turn check and pre-push are
    left out, because the clerk cannot tell without checking again whether those
    were fixed. So is a finding a person accepted for this commit.
    """
    head = git.run(root, "log", "-1", "--format=%ct", check=False).strip()
    found = entries(root)
    # Whole seconds: an entry in the same second as the last commit may belong to it.
    start = max(int(head) + 1 if head.isdigit() else 0, _counted(root))
    skip = {(str(a.get("rule", "")), str(a.get("path", ""))) for a in accepted}
    blocks = {
        (str(e.get("rule", "")), str(e.get("path", "")), str(e.get("line", "")))
        for e in found
        if e.get("severity") == "block" and e.get("layer") in COUNTED_LAYERS
        and _time(e) >= start and _RULE.match(str(e.get("rule", "")))
    }  # fmt: skip
    blocks = {b for b in blocks if b[:2] not in skip}
    if not blocks:
        return ""
    return f"{len(blocks)} ({', '.join(sorted({b[0] for b in blocks}))})"
