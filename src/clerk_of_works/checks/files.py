"""Red lines for files: forbidden files and protected paths."""

from __future__ import annotations

import json
import re
from pathlib import Path

from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange
from clerk_of_works.paths import matches_any, normalise


def is_forbidden(path: str, config: Config) -> bool:
    paths = config.section("paths")
    # Case-insensitive: these are red lines, and most Windows and macOS disks ignore case.
    return matches_any(path, paths["forbidden"], ignore_case=True) and not matches_any(
        path, paths["forbidden_allow"], ignore_case=True
    )


def is_protected(path: str, config: Config) -> bool:
    return matches_any(path, config.section("paths")["protected"], ignore_case=True)


def covers_protected(path: str, config: Config) -> bool:
    """True when deleting or moving everything under ``path`` would touch a protected file.

    So `rm -rf .clerk` counts as editing `.clerk/config.toml`.
    """
    path = normalise(path).rstrip("/").lower()
    if path in ("", "."):
        return True
    for pattern in config.section("paths")["protected"]:
        fixed = re.split(r"[*?\[]", pattern, maxsplit=1)[0].rstrip("/").lower()
        if fixed and (fixed == path or fixed.startswith(path + "/")):
            return True
    return False


def forbidden_finding(path: str) -> Finding:
    return Finding(
        rule="forbidden-files",
        severity="block",
        message="file type that holds secrets or state must not be committed",
        path=path,
        fix="remove it from the commit, add it to .gitignore, commit a .example version instead",
    )


_CONTROL_FLOW = frozenset(("for", "while", "if", "case", "until", "do", "done", "then", "else"))


def protected_finding(path: str, *, reading_hint: str = "") -> Finding:
    fix = "ask a human to make this change through review"
    if reading_hint and reading_hint in _CONTROL_FLOW:
        fix = (
            "loops that mention protected files are blocked;"
            " to read one, run `cat <file>` on its own or use the Read tool"
        )
    elif reading_hint:
        fix = (
            f"the command `{reading_hint}` is not recognised as read-only"
            f" and mentions a protected file; use the Read tool, `cat`, `grep`"
            f" or `git show` instead, or ask a human to make this change"
        )
    return Finding(
        rule="protected-paths",
        severity="block",
        message="agents may not edit clerk rules, hooks, CI or AGENTS.md",
        path=path,
        fix=fix,
    )


def check_forbidden(changes: list[FileChange], config: Config) -> list[Finding]:
    return [
        forbidden_finding(c.path) for c in changes if not c.deleted and is_forbidden(c.path, config)
    ]


# --- shared core and lockfiles (team mode) -------------------------------------

APPROVALS = Path(".clerk") / "local" / "approvals.json"


def approvals(root: Path) -> list[str]:
    try:
        data = json.loads((root / APPROVALS).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return [str(p) for p in data] if isinstance(data, list) else []


def set_approval(root: Path, path: str, approved: bool = True) -> list[str]:
    """Record a person's approval for agents to edit a shared-core path (glob allowed)."""
    current = [p for p in approvals(root) if p != path]
    if approved:
        current.append(path)
    target = root / APPROVALS
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(sorted(current), indent=2) + "\n", encoding="utf-8")
    return current


def guard_team_files(path: str, config: Config) -> list[Finding]:
    """Agent-time guard for shared-core files and lockfiles."""
    paths = config.section("paths")
    if matches_any(path, paths["lockfiles"]) and config.severity("lockfile-edit") != "off":
        return [
            Finding(
                "lockfile-edit",
                config.severity("lockfile-edit"),
                "lockfiles are generated; hand edits and hand merges break installs",
                path=path,
                fix="change the manifest and run the package manager to regenerate it",
            )
        ]
    severity = config.severity("shared-core")
    if severity == "off" or not matches_any(path, paths["shared_core"]):
        return []
    if matches_any(path, approvals(config.root)):
        return []
    return [
        Finding(
            "shared-core",
            severity,
            "shared file other branches depend on; a person must approve agent edits",
            path=path,
            fix=f"ask a person to run `clerk approve {path}`, or make the change yourself",
        )
    ]
