"""A branch that changes its own policy: the clerk config.

A branch is judged by its base's config, so such a change does not take effect for
the branch itself. It is still reported, so a person decides on it explicitly.
"""

from __future__ import annotations

import hashlib

from clerk_of_works.config import CONFIG_PATH, Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange

CONFIG = CONFIG_PATH.as_posix()
_SHOWN = 3
_ACCEPT = "a person reviews it and accepts it with `clerk accept <id>`"


def _settings(lines: list[str]) -> list[str]:
    """Lines that change something: not blank, not a comment."""
    return [s for s in (line.strip() for line in lines) if s and not s.startswith("#")]


def _summary(added: list[str], removed: list[str]) -> str:
    parts = []
    for verb, lines in (("adds", added), ("removes", removed)):
        if lines:
            more = f" and {len(lines) - _SHOWN} more" if len(lines) > _SHOWN else ""
            parts.append(f"{verb} {'; '.join(lines[:_SHOWN])}{more}")
    return ", ".join(parts)


def _whole_change(change: FileChange) -> str:
    """An id for everything the change does to the file, so accepting one edit does
    not also accept a later one."""
    parts = [change.old_path, change.path, *(t for _, t in change.added), "\0", *change.removed]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:10]


def _config_finding(change: FileChange, severity: str) -> Finding | None:
    added = [(n, s) for n, text in change.added for s in _settings([text])]
    removed = _settings(change.removed)
    moved = change.old_path and change.old_path != change.path
    if not added and not removed and not moved:
        return None
    summary = _summary([s for _, s in added], removed)
    if moved:
        what = f"moves {change.old_path} to {change.path}" + (f" and {summary}" if summary else "")
    else:
        what = f"changes its own clerk policy ({summary})"
    # Point at the first setting rather than a table header such as [checks].
    lines = [n for n, s in added if not s.startswith("[")] or [n for n, _ in added] or [0]
    return Finding(
        rule="policy-change",
        severity=severity,
        message=f"branch {what}; it is judged by the base's",
        path=change.path,
        line=lines[0],
        fix=_ACCEPT,
        fingerprint=_whole_change(change),
    )


def check(changes: list[FileChange], config: Config) -> list[Finding]:
    severity = config.severity("policy-change")
    findings = []
    for change in changes:
        if CONFIG in (change.path, change.old_path):
            finding = _config_finding(change, severity)
            if finding is not None:
                findings.append(finding)
    return findings
