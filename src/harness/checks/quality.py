"""Anti-slop quality checks on a set of changes.

Thresholds and their evidence are documented in docs/evidence.md.
"""

from __future__ import annotations

import re

from harness.config import Config
from harness.findings import Finding
from harness.git import FileChange
from harness.paths import matches_any

_ASSERTION = re.compile(
    r"\b(assert\w*|expect\s*\(|should\b|verify\s*\(|\.to(Be|Equal|Have)\w*|def test_|@Test\b"
    r"|\bit\s*\(|\btest\s*\()"
)
_SKIP = re.compile(
    r"(@pytest\.mark\.(skip|xfail)|unittest\.skip|\b(it|describe|test)\.skip\s*\(|\bx(it|describe)\s*\("
    r"|@Disabled\b|@Ignore\b|\bt\.Skip\()"
)
# Only markers inside a comment count, so code and prose that mention the words do not.
_TODO = re.compile(r"(#|//|/\*|^\s*\*|<!--|^\s*--|;)\s*(TODO|FIXME|XXX|HACK)\b")
_DEBUG = re.compile(
    r"(^\s*(print\(|console\.(log|debug)\(|debugger;?\s*$|breakpoint\(\)|pdb\.set_trace\(\)"
    r"|System\.out\.println\(|fmt\.Println\(|var_dump\(|dd\())"
)
_CODE_SUFFIXES = (
    ".py",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".go",
    ".java",
    ".cs",
    ".rb",
    ".php",
    ".kt",
    ".rs",
)


def _is_test(path: str, config: Config) -> bool:
    return matches_any(path, config.section("paths")["tests"])


def _is_code(path: str) -> bool:
    return path.endswith(_CODE_SUFFIXES)


def _finding(config: Config, rule: str, message: str, fix: str, path: str = "", line: int = 0):
    return Finding(rule, config.severity(rule), message, path, line, fix)


def change_size(changes: list[FileChange], config: Config) -> list[Finding]:
    limits = config.section("limits")
    counted = [c for c in changes if not matches_any(c.path, limits["change_exclude"])]
    total = sum(c.size for c in counted)
    if total <= limits["change_warn_lines"]:
        return []
    rule = "change-size"
    severity = config.severity(rule)
    if total > limits["change_block_lines"] and severity != "off":
        severity = "block"
    message = (
        f"{total} changed lines across {len(counted)} files "
        f"(warn above {limits['change_warn_lines']}, block above {limits['change_block_lines']})"
    )
    fix = "split into smaller changes; review effectiveness drops beyond 200 to 400 lines"
    return [Finding(rule, severity, message, fix=fix)]


def test_weakening(changes: list[FileChange], config: Config) -> list[Finding]:
    findings: list[Finding] = []
    source_changed = any(_is_code(c.path) and not _is_test(c.path, config) for c in changes)
    for change in changes:
        if not _is_test(change.path, config):
            continue
        removed = sum(1 for line in change.removed if _ASSERTION.search(line))
        added = sum(1 for _, line in change.added if _ASSERTION.search(line))
        if change.deleted and removed:
            findings.append(
                _finding(
                    config,
                    "test-weakening",
                    f"test file deleted with {removed} assertions",
                    "keep the tests or record why they are obsolete",
                    change.path,
                )
            )
        elif source_changed and removed > added:
            findings.append(
                _finding(
                    config,
                    "test-weakening",
                    f"{removed - added} net assertions removed while source code changed",
                    "do not weaken tests to pass; change tests only when the spec changed",
                    change.path,
                )
            )
        for line_no, line in change.added:
            if _SKIP.search(line):
                findings.append(
                    _finding(
                        config,
                        "test-weakening",
                        "test skipped or disabled",
                        "fix the test or link a ticket explaining the skip",
                        change.path,
                        line_no,
                    )
                )
    return findings


def todo_without_ticket(changes: list[FileChange], config: Config) -> list[Finding]:
    ticket = re.compile(config.section("checks")["ticket_pattern"])
    findings = []
    for change in changes:
        for line_no, line in change.added:
            if _TODO.search(line) and not ticket.search(line):
                findings.append(
                    _finding(
                        config,
                        "todo-without-ticket",
                        "TODO or FIXME without a ticket reference",
                        "link a ticket (e.g. ABC-123 or #42) or do the work now",
                        change.path,
                        line_no,
                    )
                )
    return findings


def debug_statements(changes: list[FileChange], config: Config) -> list[Finding]:
    findings = []
    for change in changes:
        if (
            not _is_code(change.path)
            or _is_test(change.path, config)
            or matches_any(change.path, config.section("paths")["debug_allow"])
        ):
            continue
        for line_no, line in change.added:
            if _DEBUG.search(line):
                findings.append(
                    _finding(
                        config,
                        "debug-statements",
                        "debug output or breakpoint left in source",
                        "remove it or use the project's structured logger",
                        change.path,
                        line_no,
                    )
                )
    return findings


def agents_md_size(config: Config) -> list[Finding]:
    path = config.root / "AGENTS.md"
    if not path.exists():
        return []
    limit = config.section("context")["agents_md_max_lines"]
    count = len(path.read_text(encoding="utf-8").splitlines())
    if count <= limit:
        return []
    return [
        _finding(
            config,
            "agents-md-size",
            f"AGENTS.md is {count} lines (limit {limit})",
            "keep only what agents cannot infer; move detail into skills loaded on demand",
            "AGENTS.md",
        )
    ]
