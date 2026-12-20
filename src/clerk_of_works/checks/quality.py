"""Anti-slop quality checks on a set of changes.

Thresholds and their evidence are documented in docs/explanation/evidence.md.
"""

from __future__ import annotations

import hashlib
import re

from clerk_of_works import git, team
from clerk_of_works.code import read_masked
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


def is_test(path: str, config: Config) -> bool:
    return matches_any(path, config.section("paths")["tests"])


def _is_code(path: str) -> bool:
    return path.endswith(CODE_SUFFIXES)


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
    # The finding has no file or line to name it, so its id names this change: the files
    # counted, and the size in steps of the warn limit. An acceptance then stays through
    # a small edit, a rebase or an amend, and ends when the change grows or differs.
    steps = -(-total // max(1, limits["change_warn_lines"]))
    key = "\0".join((rule, severity, str(steps), *sorted(c.path for c in counted)))
    ident = hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]
    return [Finding(rule, severity, message, fix=fix, fingerprint=ident)]


def _assertion_counts(
    change: FileChange, ours: frozenset[int] = frozenset()
) -> tuple[int, int, int]:
    """Assertions removed, added, and discounted: removed from a line number in ``ours``,
    a line the branch added. By position, not text, so a branch line reading the same
    as one on the base does not hide that line's removal."""
    removed = discounted = 0
    for i, line in enumerate(change.removed):
        if not _ASSERTION.search(line):
            continue
        if i < len(change.removed_at) and change.removed_at[i] in ours:
            discounted += 1
        else:
            removed += 1
    added = sum(1 for _, line in change.added if _ASSERTION.search(line))
    return removed, added, discounted


def _unreplaced(counts: tuple[int, int, int]) -> int:
    removed, added, discounted = counts
    return removed - max(0, added - discounted)


def _own_lines(change: FileChange) -> frozenset[int] | None:
    """The lines a branch's change to one file added that are the branch's own: all but
    those added where it removed an assertion (the same diff hunk), which stand in for
    that assertion. None when fewer assertions were added there than removed: a line
    added somewhere else may then stand in for one."""
    owed: dict[int, int] = {}
    for hunk, line in zip(change.removed_hunk, change.removed, strict=True):
        if _ASSERTION.search(line):
            owed[hunk] = owed.get(hunk, 0) + 1
    own = set()
    for hunk, (line_no, line) in zip(change.added_hunk, change.added, strict=True):
        if hunk not in owed:
            own.add(line_no)
        elif _ASSERTION.search(line):
            owed[hunk] -= 1
    return None if any(left > 0 for left in owed.values()) else frozenset(own)


def _branch_lines(tests: list[FileChange], config: Config) -> dict[str, frozenset[int]]:
    """Per test file, the HEAD line numbers that are this branch's own: added since it
    left its base, and not in place of an assertion on the base. Empty (compare with
    the last commit) when judged against a base already, when no base is found, or
    when the branch removed an assertion from the base without replacing it in place."""
    if config.ref is not None or not any(_assertion_counts(c)[0] for c in tests):
        return {}
    try:
        base = team.resolve_base(config.root, None, config)
    except git.GitError:
        return {}
    code, start = git.run_with_code(config.root, "merge-base", base, "HEAD")
    if code != 0:
        return {}
    # The whole tree, so git can follow a test file renamed on the branch.
    code, diff = git.run_with_code(config.root, "-c", "core.quotePath=false", "diff",
                                   "--no-color", "--no-ext-diff", "--no-textconv", "-U0",
                                   "-M", start.strip(), "HEAD")  # fmt: skip
    if code != 0:
        return {}
    own = {
        c.path: _own_lines(c)
        for c in git.parse_diff(diff)
        if is_test(c.path, config) or is_test(c.old_path, config)
    }
    return {} if None in own.values() else own


def _skips(change: FileChange, config: Config) -> list[Finding]:
    return [
        config.finding(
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
    assertion on its own). Without a base ref (the commit hook, --staged, --worktree),
    removing a line that is the branch's own does not count.
    """
    tests = [c for c in changes if is_test(c.path, config)]
    ours = _branch_lines(tests, config)
    counts = {
        id(c): _assertion_counts(c, ours.get(c.old_path or c.path, frozenset())) for c in tests
    }
    findings: list[Finding] = []
    total_removed = total_added = total_discounted = 0
    for change in tests:
        removed, added, discounted = counts[id(change)]
        total_removed, total_added = total_removed + removed, total_added + added
        total_discounted += discounted
        if change.deleted and removed:
            findings.append(
                config.finding(
                    "test-weakening",
                    f"test file deleted with {removed} assertions",
                    "keep the tests or record why they are obsolete",
                    change.path,
                )
            )
        findings.extend(_skips(change, config))
    # Added assertions replace the branch's own removed lines first, so a tightening
    # cannot pay for an assertion removed from the base in the same commit.
    net = total_removed - max(0, total_added - total_discounted)
    if net > 0 and not any("deleted" in f.message for f in findings):
        worst = max(tests, key=lambda c: _unreplaced(counts[id(c)]))
        findings.append(
            config.finding(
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
                    config.finding(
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
            or is_test(change.path, config)
            or matches_any(change.path, config.section("paths")["debug_allow"])
        ):
            continue
        # Strings and comments blanked, so an example in a docstring is not live code.
        view = read_masked(config.root, change.path) or []
        for line_no, line in change.added:
            code_only = view[line_no - 1] if line_no <= len(view) else line
            if _DEBUG.search(code_only):
                findings.append(
                    config.finding(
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
        config.finding(
            "agents-md-size",
            f"AGENTS.md is {count} lines (limit {limit})",
            "keep only what agents cannot infer; move detail into skills loaded on demand",
            "AGENTS.md",
        )
    ]


_COMMENT_ONLY = re.compile(r"^\s*(#|//|/\*|\*|--|<!--)")


def untested_change(changes: list[FileChange], config: Config) -> list[Finding]:
    """New code with no test change at all. One warning for the whole change."""
    if any(is_test(c.path, config) for c in changes):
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
        config.finding(
            "untested-change",
            f"{total} lines of new code and no test changed",
            "add or update a test that would fail without this change; if existing tests "
            "already cover it, say which in the commit message",
            biggest,
        )
    ]
