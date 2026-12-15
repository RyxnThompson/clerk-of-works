"""Anti-slop quality checks on a set of changes.

Thresholds and their evidence are documented in docs/evidence.md.
"""

from __future__ import annotations

import re

from clerk_of_works.code import mask
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange
from clerk_of_works.paths import matches_any

_ASSERTION = re.compile(
    r"\b(assert\w*|expect\s*\(|should\b|verify\s*\(|\.to(Be|Equal|Have)\w*|def test_|@Test\b"
    r"|\bit\s*\(|\btest\s*\()"
)
# Unconditional skips only: skipIf, skipUnless and pytest's skipif skip for a reason
# the code states (a missing tool, another platform), which is not weakening.
_SKIP = re.compile(
    r"(@pytest\.mark\.(skip|xfail)(?!\w)|unittest\.skip(?!\w)|\b(it|describe|test)\.skip\s*\("
    r"|\bx(it|describe)\s*\(|@Disabled\b|@Ignore\b|\bt\.Skip\()"
)
# Only markers inside a comment count, so code and prose that mention the words do not.
_TODO = re.compile(r"(#|//|/\*|^\s*\*|<!--|^\s*--|;)\s*(TODO|FIXME|XXX|HACK)\b")
_DEBUG = re.compile(
    r"(^\s*(print\(|console\.(log|debug)\(|debugger;?\s*$|breakpoint\(\)|pdb\.set_trace\(\)"
    r"|System\.out\.println\(|fmt\.Println\(|var_dump\(|dd\())"
)
CODE_SUFFIXES = (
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
    ".tf",
    ".hcl",
)


def _is_test(path: str, config: Config) -> bool:
    return matches_any(path, config.section("paths")["tests"])


def _is_code(path: str) -> bool:
    return path.endswith(CODE_SUFFIXES)


def _finding(config: Config, rule: str, message: str, fix: str, path: str = "", line: int = 0):
    return Finding(rule, config.severity(rule), message, path, line, fix)


def change_size(changes: list[FileChange], config: Config) -> list[Finding]:
    limits = config.section("limits")
    kept = [c for c in changes if not matches_any(c.path, limits["change_exclude"])]
    # Removing a whole file is reviewed in seconds, not line by line, so it does
    # not count. Lines removed from files that remain still count.
    counted = [c for c in kept if not c.deleted]
    removed_files = len(kept) - len(counted)
    total = sum(c.size for c in counted)
    if total <= limits["change_warn_lines"]:
        return []
    rule = "change-size"
    # "block" (the default) warns above the warn limit and blocks above the block
    # limit. "warn" only ever warns.
    severity = config.severity(rule)
    if severity == "block" and total <= limits["change_block_lines"]:
        severity = "warn"
    deleted = f", not counting {removed_files} deleted files" if removed_files else ""
    message = (
        f"{total} changed lines across {len(counted)} files{deleted} "
        f"(warn above {limits['change_warn_lines']}, block above {limits['change_block_lines']})"
    )
    fix = "split into smaller changes; review effectiveness drops beyond 200 to 400 lines"
    return [Finding(rule, severity, message, fix=fix)]


def _assertion_counts(change: FileChange) -> tuple[int, int]:
    removed = sum(1 for line in change.removed if _ASSERTION.search(line))
    added = sum(1 for _, line in change.added if _ASSERTION.search(line))
    return removed, added


def _skips(change: FileChange, config: Config) -> list[Finding]:
    return [
        _finding(
            config,
            "test-weakening",
            "test skipped or disabled",
            "fix the test or link a ticket explaining the skip",
            change.path,
            line_no,
        )
        for line_no, line in change.added
        if _SKIP.search(line)
    ]


def test_weakening(changes: list[FileChange], config: Config) -> list[Finding]:
    """Assertions removed and not replaced, deleted test files, and skipped tests.

    Counts across every test file in the change, so moving assertions from one
    test file to another is not flagged, but deleting them is, whether or not
    source code changed in the same commit (an agent often deletes the failing
    assertion on its own).
    """
    tests = [c for c in changes if _is_test(c.path, config)]
    findings: list[Finding] = []
    total_removed = total_added = 0
    for change in tests:
        removed, added = _assertion_counts(change)
        total_removed, total_added = total_removed + removed, total_added + added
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
        findings.extend(_skips(change, config))
    net = total_removed - total_added
    if net > 0 and not any("deleted" in f.message for f in findings):
        worst = max(tests, key=lambda c: _assertion_counts(c)[0] - _assertion_counts(c)[1])
        findings.append(
            _finding(
                config,
                "test-weakening",
                f"{net} assertion{'s' if net > 1 else ''} removed and not replaced",
                "do not weaken tests to make code pass; change tests only when the spec changed",
                worst.path,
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


def _code_view(config: Config, path: str) -> list[str]:
    """The file with strings and comments blanked, so an example in a docstring or a
    commented-out line is not mistaken for live code."""
    try:
        return mask(path, (config.root / path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return []


def debug_statements(changes: list[FileChange], config: Config) -> list[Finding]:
    findings = []
    for change in changes:
        if (
            not _is_code(change.path)
            or _is_test(change.path, config)
            or matches_any(change.path, config.section("paths")["debug_allow"])
        ):
            continue
        view = _code_view(config, change.path)
        for line_no, line in change.added:
            code_only = view[line_no - 1] if line_no <= len(view) else line
            if _DEBUG.search(code_only):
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


_COMMENT_ONLY = re.compile(r"^\s*(#|//|/\*|\*|--|<!--)")


def untested_change(changes: list[FileChange], config: Config) -> list[Finding]:
    """New code with no test change at all. One warning for the whole change."""
    if any(_is_test(c.path, config) for c in changes):
        return []
    optional = config.section("paths")["tests_optional"]
    counted = {}
    for change in changes:
        if change.deleted or not _is_code(change.path) or matches_any(change.path, optional):
            continue
        lines = [t for _, t in change.added if re.search(r"\w", t) and not _COMMENT_ONLY.match(t)]
        if lines:
            counted[change.path] = len(lines)
    total, limit = sum(counted.values()), config.section("limits")["untested_lines"]
    if total < limit:
        return []
    biggest = max(counted, key=counted.get)
    return [
        _finding(
            config,
            "untested-change",
            f"{total} lines of new code and no test changed",
            "add or update a test that would fail without this change; if existing tests "
            "already cover it, say which in the commit message",
            biggest,
        )
    ]
