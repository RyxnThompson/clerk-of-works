"""A branch that changes its own policy: the clerk config, or git attributes that hide a diff.

A branch is judged by its base's config, so such a change does not take effect for
the branch itself. It is still reported, so a person decides on it explicitly.
"""

from __future__ import annotations

import hashlib
import json
import tomllib
from pathlib import PurePosixPath
from typing import Any

from clerk_of_works import accept, git
from clerk_of_works.config import CONFIG_PATH, Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange

CONFIG = CONFIG_PATH.as_posix()
_SHOWN = 3
_ACCEPT = "a person reviews it and accepts it with `clerk accept <id>`"


def _settings(lines: list[str]) -> list[str]:
    """Lines that change something: not blank, not a comment."""
    return [s for s in (line.strip() for line in lines) if s and not s.startswith("#")]


def _hides_diff(line: str) -> bool:
    """True when an attributes line stops git showing a file's lines: ``binary`` or
    ``-diff``. The clerk ignores diff drivers, and ``!diff`` leaves git to judge."""
    return any(a in ("binary", "-diff") for a in line.split()[1:])


def _listed(items: list[str]) -> str:
    more = f" and {len(items) - _SHOWN} more" if len(items) > _SHOWN else ""
    return "; ".join(items[:_SHOWN]) + more


def _summary(added: list[str], removed: list[str]) -> str:
    parts = [f"{verb} {_listed(lines)}" for verb, lines in (("adds", added), ("removes", removed))]
    return ", ".join(p for p, lines in zip(parts, (added, removed), strict=True) if lines)


def _parsed(config: Config, commit: str) -> dict[str, Any] | None:
    """The config committed at ``commit`` as flat settings, or None if not TOML."""
    code, text = git.run_with_code(config.root, "show", f"{commit}:{CONFIG}")
    if code != 0:
        return {}  # no config there
    try:
        return _flat(tomllib.loads(text.removeprefix("\ufeff")))
    except (ValueError, RecursionError):
        return None


def _flat(table: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in table.items():
        if isinstance(value, dict):
            out.update(_flat(value, f"{prefix}{key}."))
        else:
            out[f"{prefix}{key}"] = value
    return out


def _settings_changed(config: Config) -> list[str] | None:
    """Settings that differ between where the branch left its base and HEAD, or None
    when either side cannot be read, so the caller falls back to the changed lines."""
    if not config.ref:
        return None
    code, start = git.run_with_code(config.root, "merge-base", config.ref, "HEAD")
    if code != 0:
        return None
    before, after = _parsed(config, start.strip()), _parsed(config, "HEAD")
    if before is None or after is None:
        return None

    def shown(settings: dict[str, Any], key: str) -> str:
        # As text, so true and 1, or 1 and 1.0, still differ.
        return json.dumps(settings[key], default=str) if key in settings else "unset"

    keys = sorted(k for k in before.keys() | after.keys() if shown(before, k) != shown(after, k))
    return [f"{k}: {shown(before, k)} to {shown(after, k)}" for k in keys]


def _whole_change(change: FileChange) -> str:
    """An id for everything the change does to the file, so accepting one edit does
    not also accept a later one."""
    parts = [change.old_path, change.path, *(t for _, t in change.added), "\0", *change.removed]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:10]


def _config_finding(change: FileChange, config: Config) -> Finding | None:
    added = [(n, s) for n, text in change.added for s in _settings([text])]
    removed = _settings(change.removed)
    moved = change.old_path and change.old_path != change.path
    if not added and not removed and not moved:
        return None
    changed = None if moved or change.deleted else _settings_changed(config)
    if changed == []:
        return None
    summary = _listed(changed) if changed else _summary([s for _, s in added], removed)
    if moved:
        what = f"moves {change.old_path} to {change.path}" + (f" and {summary}" if summary else "")
    else:
        what = f"changes its own clerk policy ({summary})"
    # Point at the first setting rather than a table header such as [checks].
    lines = [n for n, s in added if not s.startswith("[")] or [n for n, _ in added] or [0]
    return Finding(
        rule="policy-change",
        severity=config.severity("policy-change"),
        message=f"branch {what}; it is judged by the base's",
        path=change.path,
        line=lines[0],
        fix=_ACCEPT,
        fingerprint=_whole_change(change),
    )


def _attributes_finding(change: FileChange, severity: str) -> Finding | None:
    hiding = [(n, s) for n, text in change.added for s in _settings([text]) if _hides_diff(s)]
    if not hiding:
        return None
    return Finding(
        rule="policy-change",
        severity=severity,
        message="branch adds git attributes that hide changed lines"
        f" ({_summary([s for _, s in hiding], [])})",
        path=change.path,
        line=hiding[0][0],
        fix=f"remove them, or {_ACCEPT}",
        fingerprint=_whole_change(change),
    )


def _acceptance_finding(change: FileChange, severity: str) -> Finding | None:
    if change.deleted:
        return None
    return Finding(
        rule="policy-change",
        severity=severity,
        message=f"branch commits {change.path}, the local list of accepted findings;"
        " it is ignored here",
        path=change.path,
        line=change.added[0][0] if change.added else 1,
        fix="take it out of git with `git rm --cached`;"
        " a person accepts a finding with `clerk accept`",
        fingerprint=_whole_change(change),
    )


def check(changes: list[FileChange], config: Config) -> list[Finding]:
    findings = []
    for change in changes:
        if CONFIG in (change.path, change.old_path):
            finding = _config_finding(change, config)
        elif accept.is_local(change.path):
            finding = _acceptance_finding(change, config.severity("policy-change"))
        elif PurePosixPath(change.path).name == ".gitattributes":
            finding = _attributes_finding(change, config.severity("policy-change"))
        else:
            continue
        if finding is not None:
            findings.append(finding)
    return findings
