"""One-off, audited exceptions for a finding a person judges wrong.

A person runs `clerk accept <id> --reason "..."` for one finding. The next
commit in this worktree skips it, and the commit records it as a trailer:

    Clerk-Accepted: 3f9a2c1b7e secrets realm/app.json (substitution syntax)

CI reads those trailers, so the same finding passes there and the exception
stays in history for reviewers. Agents cannot run `clerk accept`, edit the
local file or write the trailer (see hooks.guard_command).

The id is a hash of the rule, the file and the text of the line, not its line
number, so it survives lines moving but not the line itself changing.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import replace
from pathlib import Path

from clerk_of_works import git
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange

LOCAL = Path(".clerk") / "local" / "accepted.json"
TRAILER = "Clerk-Accepted"
_ID = re.compile(r"^[0-9a-f]{10}$")


def fingerprint(finding: Finding, changes: list[FileChange]) -> str:
    text = ""
    if finding.path and finding.line:
        for change in changes:
            if change.path == finding.path:
                text = dict(change.added).get(finding.line, "").strip()
                break
    key = "\0".join((finding.rule, finding.path, text))
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]


def label(findings: list[Finding], changes: list[FileChange]) -> list[Finding]:
    return [replace(f, fingerprint=fingerprint(f, changes)) for f in findings]


def pending(root: Path) -> list[dict[str, str]]:
    try:
        data = json.loads((root / LOCAL).read_text(encoding="utf-8"))
        return [d for d in data if isinstance(d, dict) and _ID.match(str(d.get("id", "")))]
    except (OSError, ValueError):
        return []


def add(root: Path, finding: Finding, reason: str) -> None:
    entries = [e for e in pending(root) if e["id"] != finding.fingerprint]
    entries.append(
        {"id": finding.fingerprint, "rule": finding.rule, "path": finding.path, "reason": reason}
    )
    path = root / LOCAL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries, indent=2), encoding="utf-8")


def trailer_lines(root: Path) -> list[str]:
    """Trailer values for the next commit, then clears them: one commit only."""
    entries = pending(root)
    (root / LOCAL).unlink(missing_ok=True)
    values = []
    for e in entries:
        reason = " ".join(str(e.get("reason", "")).split())[:120]
        where = f" {e['path']}" if e.get("path") else ""
        values.append(f"{e['id']} {e['rule']}{where} ({reason})")
    return values


def from_history(root: Path, base: str) -> set[str]:
    """Ids accepted by commits on this branch, read from their trailers."""
    log = git.run(
        root,
        "log",
        f"--format=%(trailers:key={TRAILER},valueonly,separator=%x0a)",
        f"{base}..HEAD",
        check=False,
    )
    ids = {line.split()[0] for line in log.splitlines() if line.strip()}
    return {i for i in ids if _ID.match(i)}


def apply(findings: list[Finding], accepted: set[str]) -> tuple[list[Finding], list[Finding]]:
    """Split findings into those still standing and those a person accepted."""
    kept = [f for f in findings if f.fingerprint not in accepted]
    skipped = [f for f in findings if f.fingerprint in accepted]
    return kept, skipped


def accepted_for(root: Path, mode: str, base: str | None) -> set[str]:
    ids = {e["id"] for e in pending(root)}
    if mode == "base" and base:
        ids |= from_history(root, base)
    return ids
