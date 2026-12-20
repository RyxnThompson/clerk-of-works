"""Record what the clerk catches before CI, so its effect can be measured.

Each block or warning from an agent hook, the commit hook or the pre-push check
appends one line to `.clerk/local/caught.jsonl`: rule, severity, file, line,
layer, time and task. Never the message or the text of the line, which could
hold a secret, and a path that looks like one is withheld. The commit hook then
labels the commit with the blocks caught since the last commit:

    Clerk-Caught: 2 (hook-bypass, secrets)

Recording is best effort: a missing, broken or unwritable log never fails a
commit or an agent's tool call.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import time
from pathlib import Path

from clerk_of_works import git, guards
from clerk_of_works.checks import secrets
from clerk_of_works.findings import Finding

LOG = Path(".clerk") / "local" / "caught.jsonl"
MAX_BYTES = 256 * 1024  # each file; past it the log moves to caught.jsonl.1, replacing that
COUNTED = LOG.with_name("caught.counted")  # what the last commit counted up to
TRAILER = "Clerk-Caught"
COUNTED_LAYERS = ("agent", "commit")  # where a block stopped the change itself
_RULE = re.compile(r"^[a-z0-9-]+$")
# Any case, and space before the colon, as the other labels are read (trailers._LINE).
_LABEL = re.compile(
    rf"^{TRAILER}[ \t]*:[ \t]*(\d+)[ \t]*(?:\(([^)\n]*)\))?[^\n]*$", re.MULTILINE | re.IGNORECASE
)
# Present while a rebase or cherry-pick replays commits that were counted already.
_REPLAYING = ("rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD")


def _withheld(text: str) -> str:
    kind = secrets.scan_line(text) if text else None
    return f"(withheld: {kind})" if kind else text


def record(root: Path, findings: list[Finding], layer: str, subject: str = "") -> None:
    """Best effort: nothing here may fail a commit, a push or an agent's tool call.

    A finding with no file, such as a blocked command, gets ``ref``: a short hash of
    ``subject`` (the command) or of its message, so different ones count apart.
    """
    if not findings:
        return
    with contextlib.suppress(Exception):  # a bad active-task.json, say
        task, _ = guards.active_scope(root)
        base = {"layer": layer, "time": time.time(), "task": _withheld(task)}
        lines = []
        for f in findings:
            entry = {"rule": f.rule, "severity": f.severity, "path": _withheld(f.path)}
            if not f.path:
                digest = hashlib.sha256((subject or f.message).encode("utf-8", "replace"))
                entry["ref"] = digest.hexdigest()[:10]
            lines.append({**entry, "line": f.line, **base})
        _append(root, lines)


def _append(root: Path, entries_: list[dict]) -> None:
    path = root / LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):  # another writer rotated first, or holds the file
        if path.is_file() and path.stat().st_size > MAX_BYTES:
            path.replace(path.with_name(f"{LOG.name}.1"))
    with path.open("a", encoding="utf-8") as handle:
        handle.write("".join(json.dumps(e) + "\n" for e in entries_))


def _time(entry: dict, key: str = "time") -> float:
    value = entry.get(key)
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


def _marker(root: Path) -> dict:
    with contextlib.suppress(OSError, ValueError, RecursionError):
        data = json.loads((root / COUNTED).read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    return {}


def _blocks(root: Path, start: float, accepted: list[dict]) -> set[tuple[str, str]]:
    """Distinct (rule, place) for blocks logged after ``start``.

    Only blocks from the agent's tool calls and the commit hook count: each stopped
    the change it was raised on. Warnings, the end-of-turn check and pre-push are
    left out, because the clerk cannot tell without checking again whether those
    were fixed. So is a finding a person accepted for this commit. The place is the
    file, so one mistake on a moving line counts once, or for a finding with no file
    its ``ref``, so different blocked commands count apart.
    """
    skip = {(str(a.get("rule", "")), str(a.get("path", ""))) for a in accepted}
    found = set()
    for e in entries(root):
        rule, path = str(e.get("rule", "")), str(e.get("path", ""))
        if (
            e.get("severity") == "block" and e.get("layer") in COUNTED_LAYERS
            and _time(e) > start and _RULE.match(rule) and (rule, path) not in skip
        ):  # fmt: skip
            found.add((rule, path or "ref:" + str(e.get("ref", ""))))
    return found


def _merged(existing: re.Match[str], blocks: set[tuple[str, str]]) -> str:
    named = (r.strip() for r in (existing.group(2) or "").split(","))
    rules = {b[0] for b in blocks} | {r for r in named if _RULE.match(r)}
    return f"{TRAILER}: {int(existing.group(1)) + len(blocks)} ({', '.join(sorted(rules))})"


def label(root: Path, message_file: str, accepted: list[dict]) -> None:
    """Add, or add to, the commit message's Clerk-Caught line; record what was counted.

    This runs before the commit exists, so the marker keeps the HEAD it was taken at.
    If HEAD has not moved by the next commit, that commit never happened (a failed
    hook, an empty message) and its blocks are counted again. A rebase or cherry-pick
    replays commits that were counted already, so it adds nothing and moves nothing.
    """
    git_dir = root / git.run(root, "rev-parse", "--git-dir").strip()
    if any((git_dir / name).exists() for name in _REPLAYING):
        return
    head = git.run(root, "rev-parse", "-q", "--verify", "HEAD", check=False).strip()
    marker = _marker(root)
    start = _time(marker, "previous" if marker.get("head") == head else "time")
    blocks = _blocks(root, start, accepted)
    if not blocks:
        return
    path = Path(message_file)
    text = path.read_text(encoding="utf-8")
    if _LABEL.search(text):  # an amend keeps the line it had: add to it
        path.write_text(_LABEL.sub(lambda m: _merged(m, blocks), text, count=1), encoding="utf-8")
    else:
        line = f"{TRAILER}: {len(blocks)} ({', '.join(sorted({b[0] for b in blocks}))})"
        git.run(root, "interpret-trailers", "--in-place", "--trailer", line, message_file)
    (root / COUNTED).write_text(
        json.dumps({"head": head, "time": time.time(), "previous": start}), encoding="utf-8"
    )
