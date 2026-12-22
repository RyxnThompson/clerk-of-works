"""Anti-slop quality checks on a set of changes.

Thresholds and their evidence are documented in docs/explanation/evidence.md.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import replace

from clerk_of_works import git, team
from clerk_of_works.checks.files import is_forbidden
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


def _left_out(changes: list[FileChange], config: Config) -> str:
    """What the line counts leave out, so that none of them reads as zero unexplained."""
    excluded = config.section("limits")["change_exclude"]
    gone, hidden = 0, 0
    for change in changes:
        if not matches_any(change.path, excluded):
            gone += change.deleted
        elif not change.deleted:
            hidden += is_test(change.path, config)
    note = f", not counting {gone} deleted files" if gone else ""
    if hidden:
        note += f", leaving out {hidden} test files matched by change_exclude"
    return note


def change_size(changes: list[FileChange], config: Config) -> list[Finding]:
    limits = config.section("limits")
    kept = [c for c in changes if not matches_any(c.path, limits["change_exclude"])]
    # Removing a whole file is reviewed in seconds, not line by line, so it does
    # not count. Lines removed from files that remain still count.
    counted = [c for c in kept if not c.deleted]
    tests = sum(c.size for c in counted if is_test(c.path, config))
    source = sum(c.size for c in counted) - tests
    # The files whose lines are judged against the limits.
    source_only = limits["change_count"] == "source"
    judged = [c for c in counted if not (source_only and is_test(c.path, config))]
    total = sum(c.size for c in judged)
    if total <= limits["change_warn_lines"]:
        return []
    rule = "change-size"
    # "block" (the default) warns above the warn limit and blocks above the block
    # limit. "warn" only ever warns.
    severity = config.severity(rule)
    if severity == "block" and total <= limits["change_block_lines"]:
        severity = "warn"
    left_out = _left_out(changes, config)
    message = (
        f"{source} source lines and {tests} test lines across {len(counted)} files{left_out} "
        f"(warn above {limits['change_warn_lines']}, block above {limits['change_block_lines']}; "
        f"tests {'not counted' if source_only else 'counted'})"
    )
    fix = "split into smaller changes; review effectiveness drops beyond 200 to 400 lines"
    # The finding has no file or line to name it, so its id names this change: the files
    # judged, and their size in steps of the warn limit. An acceptance then stays through
    # a small edit, a rebase or an amend, and ends when the change grows or differs. When
    # tests are not counted, adding or editing them does not end it.
    steps = -(-total // max(1, limits["change_warn_lines"]))
    key = "\0".join((rule, severity, str(steps), *sorted(c.path for c in judged)))
    ident = hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]
    return [Finding(rule, severity, message, fix=fix, fingerprint=ident)]


def _assertion_counts(change: FileChange) -> tuple[int, int]:
    """Assertions removed and added."""
    removed = sum(1 for line in change.removed if _ASSERTION.search(line))
    added = sum(1 for _, line in change.added if _ASSERTION.search(line))
    return removed, added


def _on_branch(config: Config) -> tuple[int, str, dict[str, str]] | None:
    """What the branch has committed in tests since it left its base: assertions
    removed less those added, the commit it left the base at, and the old name of
    each test file it renamed. None when there is no merge base to compare with."""
    try:
        base = team.resolve_base(config.root, None, config)
    except git.GitError:
        return None
    code, start = git.run_with_code(config.root, "merge-base", base, "HEAD")
    if code != 0:
        return None
    start = start.strip()
    # The whole tree, so git can follow a test file renamed on the branch.
    code, diff = git.run_with_code(config.root, "-c", "core.quotePath=false", "diff",
                                   "--no-color", "--no-ext-diff", "--no-textconv", "-U0",
                                   "-M", start, "HEAD")  # fmt: skip
    if code != 0:
        return None
    net, renamed = 0, {}
    for change in git.parse_diff(diff):
        # By the name the file has now, as `--base` counts it.
        if is_test(change.path, config):
            removed, added = _assertion_counts(change)
            net += removed - added
            renamed[change.path] = change.old_path or change.path
            if change.old_path and not is_test(change.old_path, config):
                # Moved into the tests: every assertion it arrived with is new to them.
                was = git.run(config.root, "show", f"{start}:{change.old_path}", check=False)
                net -= sum(1 for line in was.split("\n") if _ASSERTION.search(line))
    return net, start, renamed


def _on_base(config: Config, start: str, renamed: dict[str, str], path: str) -> bool:
    """False only for a file that was not a test file at ``start``, where the branch left
    its base: one the branch added, or renamed into the tests."""
    name = renamed.get(path, path)
    if not start:
        return True
    return is_test(name, config) and git.succeeds(config.root, "cat-file", "-e", f"{start}:{name}")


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

    One rule wherever it runs: the tests are left with fewer assertions than the
    base has. Counts across every test file, so moving assertions from one test
    file to another is not flagged, but deleting them is, whether or not source
    code changed in the same commit (an agent often deletes the failing assertion
    on its own). Without a base ref (the commit hook, --staged, --worktree) what
    the branch has already committed is counted with the change, so the total is
    the one `--base` would count. With no merge base, the change is counted alone.
    """
    tests = [c for c in changes if is_test(c.path, config)]
    counts = {id(c): _assertion_counts(c) for c in tests}
    net, start, renamed = sum(removed - added for removed, added in counts.values()), "", {}
    # A change that removes no assertion cannot weaken anything, so the branch is
    # only read when it does.
    if config.ref is None and any(removed for removed, _ in counts.values()):
        branch_net, start, renamed = _on_branch(config) or (0, "", {})
        net += branch_net
    findings: list[Finding] = []
    for change in tests:
        removed, _ = counts[id(change)]
        # A test file the branch added is not on the base, so deleting it is not a
        # deletion from the base: its assertions are in the net count like any others.
        if change.deleted and removed and _on_base(config, start, renamed, change.path):
            findings.append(
                config.finding(
                    "test-weakening",
                    f"test file deleted with {removed} assertions",
                    "keep the tests or record why they are obsolete",
                    change.path,
                )
            )
        findings.extend(_skips(change, config))
    if net > 0 and not any("deleted" in f.message for f in findings):
        worst = max(tests, key=lambda c: counts[id(c)][0] - counts[id(c)][1])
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


def binary_text(changes: list[FileChange], config: Config) -> list[Finding]:
    """Text files git shows as binary because of a NUL byte, whose lines were read as text."""
    return [
        config.finding(
            "binary-text",
            "git treats this file as binary because of a NUL byte, so a review shows none "
            "of its lines; they were checked as text",
            "remove the NUL byte, or save the file as UTF-8, so its changes show in review",
            change.path,
            change.nul,
        )
        for change in changes
        if change.nul
    ]


def unknown_binary(changes: list[FileChange], config: Config) -> list[Finding]:
    """Changed files no check could read: not text, and in no format the clerk knows."""
    findings = []
    for change in changes:
        if not change.unknown or is_forbidden(change.path, config):
            continue
        # There is no line to name what was accepted, so the id names the content: an
        # acceptance ends when the file changes.
        key = "\0".join(("unknown-binary", change.path, change.unknown))
        found = config.finding(
            "unknown-binary",
            "the clerk cannot read this file as text or match it to a known binary format that "
            "suits its name, so it was not checked, apart from the secret scan",
            "save it as UTF-8 text without the control bytes; or a person accepts this finding, "
            "or marks the path `binary` in .gitattributes on the main branch",
            change.path,
        )
        ident = hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]
        findings.append(replace(found, fingerprint=ident))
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
