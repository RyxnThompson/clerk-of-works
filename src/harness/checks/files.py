"""Red lines for files: forbidden files and protected paths."""

from __future__ import annotations

from harness.config import Config
from harness.findings import Finding
from harness.git import FileChange
from harness.paths import matches_any


def is_forbidden(path: str, config: Config) -> bool:
    paths = config.section("paths")
    return matches_any(path, paths["forbidden"]) and not matches_any(path, paths["forbidden_allow"])


def is_protected(path: str, config: Config) -> bool:
    return matches_any(path, config.section("paths")["protected"])


def forbidden_finding(path: str) -> Finding:
    return Finding(
        rule="forbidden-files",
        severity="block",
        message="file type that holds secrets or state must not be committed",
        path=path,
        fix="remove it from the commit, add it to .gitignore, commit a .example version instead",
    )


def protected_finding(path: str) -> Finding:
    return Finding(
        rule="protected-paths",
        severity="block",
        message="agents may not edit harness rules, hooks, CI or AGENTS.md",
        path=path,
        fix="ask a human to make this change through review",
    )


def check_forbidden(changes: list[FileChange], config: Config) -> list[Finding]:
    return [
        forbidden_finding(c.path) for c in changes if not c.deleted and is_forbidden(c.path, config)
    ]
