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
import time
from pathlib import Path

from clerk_of_works import git, guards
from clerk_of_works.findings import Finding

LOG = Path(".clerk") / "local" / "caught.jsonl"
MAX_BYTES = 256 * 1024  # then the log moves to caught.jsonl.1, replacing the older one
TRAILER = "Clerk-Caught"


def record(root: Path, findings: list[Finding], layer: str) -> None:
    if not findings:
        return
    task, _ = guards.active_scope(root)
    now = time.time()
    base = {"layer": layer, "time": now, "task": task}
    lines = [
        json.dumps({"rule": f.rule, "severity": f.severity, "path": f.path, "line": f.line, **base})
        for f in findings
    ]
    path = root / LOG
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file() and path.stat().st_size > MAX_BYTES:
            path.replace(path.with_name(f"{LOG.name}.1"))
        with path.open("a", encoding="utf-8") as handle:
            handle.write("".join(f"{line}\n" for line in lines))


def _time(entry: dict) -> float:
    value = entry.get("time")
    return float(value) if isinstance(value, (int, float)) else 0.0


def entries(root: Path) -> list[dict]:
    """Every readable line of the log, the rotated part first. Broken lines are skipped."""
    found = []
    for name in (f"{LOG.name}.1", LOG.name):
        try:
            text = (root / LOG).with_name(name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            with contextlib.suppress(ValueError):
                entry = json.loads(line)
                if isinstance(entry, dict):
                    found.append(entry)
    return found


def trailer_value(root: Path, accepted: list[dict]) -> str:
    """ "<n> (<rules>)" for distinct blocks logged since the last commit, or "".

    A block stopped what it was raised on, and the commit now being made has passed
    the commit hook, so each one was dealt with. Warnings are not counted: without
    checking again the clerk cannot tell whether one was fixed. A finding a person
    accepted for this commit was not fixed, so it is left out too.
    """
    head = git.run(root, "log", "-1", "--format=%ct", check=False).strip()
    # Whole seconds: an entry in the same second as the last commit may belong to it.
    start = int(head) + 1 if head.isdigit() else 0
    skip = {(str(a.get("rule", "")), str(a.get("path", ""))) for a in accepted}
    blocks = {
        (str(e.get("rule", "")), str(e.get("path", "")), str(e.get("line", "")))
        for e in entries(root)
        if e.get("severity") == "block" and _time(e) >= start
    }
    blocks = {b for b in blocks if b[:2] not in skip}
    if not blocks:
        return ""
    return f"{len(blocks)} ({', '.join(sorted({b[0] for b in blocks}))})"
