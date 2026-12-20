"""One-off, audited exceptions for a finding a person judges wrong.

A person runs `clerk accept <id> --reason "..."` for one finding. The next
commit in this worktree skips it, and the commit records it as a trailer:

    Clerk-Accepted: 3f9a2c1b7e secrets realm/app.json (substitution syntax)

CI reads those trailers, so the same finding passes there and the exception
stays in history for reviewers. Agents cannot run `clerk accept`, edit the
local file or write the trailer (see hooks.guard_command).

Red lines (secrets, forbidden files, protected paths, skipped hooks) cannot be
accepted this way. CI cannot tell who wrote a trailer, so a forged one must not
be able to let a secret through. Those need a change a reviewer can see: a
`clerk:allow-secret` comment, or `secrets_allow` / `forbidden_allow` in config.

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
from clerk_of_works.config import RED_LINES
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
    # A check may set its own id, when one line cannot say what was accepted.
    return [replace(f, fingerprint=f.fingerprint or fingerprint(f, changes)) for f in findings]


def pending(root: Path) -> list[dict[str, str]]:
    try:
        data = json.loads((root / LOCAL).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [d for d in data if isinstance(d, dict) and _ID.match(str(d.get("id", "")))]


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


def acceptable(rule: str) -> bool:
    return rule not in RED_LINES


def from_history(root: Path, base: str) -> dict[str, str]:
    """{id: rule} accepted by commits on this branch, read from their trailers."""
    log = git.run(
        root,
        "log",
        f"--format=%(trailers:key={TRAILER},valueonly,separator=%x0a)",
        f"{base}..HEAD",
        check=False,
    )
    accepted = {}
    for line in log.splitlines():
        parts = line.split()
        if len(parts) >= 2 and _ID.match(parts[0]) and acceptable(parts[1]):
            accepted[parts[0]] = parts[1]
    return accepted


def apply(findings: list[Finding], accepted: dict[str, str]) -> tuple[list[Finding], list[Finding]]:
    """Split findings into those still standing and those a person accepted.

    An acceptance counts only for the rule it names, and never for a red line.
    """

    def taken(f: Finding) -> bool:
        return accepted.get(f.fingerprint) == f.rule and acceptable(f.rule)

    return [f for f in findings if not taken(f)], [f for f in findings if taken(f)]


def is_local(path: str) -> bool:
    """True when a committed ``path`` would put LOCAL in a checkout: the file, or
    something that is not a folder where one of its folders goes. Case is ignored,
    as Windows and macOS file systems ignore it."""
    names = (LOCAL.as_posix(), *(p.as_posix() for p in LOCAL.parents[:-1]))
    return path.casefold() in names


def tracked(root: Path) -> str:
    """The path committed at HEAD that supplies LOCAL in a checkout, or "" when git
    does not track it (or there is no commit yet). If git times out, LOCAL itself:
    unknown is not untracked."""
    folders = [""]
    for depth, part in enumerate(LOCAL.parts, start=1):
        inside = []
        for folder in folders:
            code, out = git.run_with_code(root, "ls-tree", "-z", f"HEAD:{folder}")
            if code is None:
                return LOCAL.as_posix()
            for entry in out.split("\0") if code == 0 else []:
                mode, _, name = entry.partition("\t")
                if name.casefold() != part.casefold():
                    continue
                path = f"{folder}/{name}".lstrip("/")
                if depth == len(LOCAL.parts) or not mode.startswith("040000 "):
                    return path
                inside.append(path)
        folders = inside
    return ""


def accepted_for(root: Path, mode: str, base: str | None, ci: bool = False) -> dict[str, str]:
    """{id: rule} that count for this check. Where a branch is judged (against a base,
    or in CI), a list the branch committed does not: it would be accepting itself."""
    judged = mode == "base" or ci
    local = [] if judged and tracked(root) else pending(root)
    accepted = {e["id"]: str(e.get("rule", "")) for e in local}
    if mode == "base" and base:
        accepted.update(from_history(root, base))
    return accepted
