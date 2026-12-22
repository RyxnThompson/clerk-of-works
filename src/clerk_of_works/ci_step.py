"""The pre-push `ci` step: refuse a push on exactly what CI's clerk job would fail.

A commit fails only on blocks, but CI judges the whole branch against its base, by
the base's config, and fails on warnings too when ci_fail_on = "warn". Without this
step an agent commits through a warning and hears about it from CI. With a coverage
command set, it also runs the coverage gate on the changed lines, from a fresh
report made in a clean copy of the commit being pushed. Each pushed
branch is judged on its own, from the refs git passes the hook, not from HEAD.
"""

from __future__ import annotations

import contextlib
import subprocess
from pathlib import Path

from clerk_of_works import accept, checks, coverage, gate, git, team
from clerk_of_works.checks import secrets
from clerk_of_works.config import Config, load, merged
from clerk_of_works.findings import Finding, render_markers

BRANCH = "refs/heads/"


def fail_level(config: Config) -> str:
    """The level CI fails a branch at, as `clerk check --base` does in CI."""
    settings = config.section("checks")
    return "warn" if "warn" in (settings["fail_on"], settings["ci_fail_on"]) else "block"


def pushed_branches(text: str) -> list[tuple[str, str]]:
    """(remote ref, local sha) for each branch in git's pre-push input.

    Git sends one line per ref: ``<local ref> <local sha> <remote ref> <remote sha>``.
    Deletions (an all-zero local sha) and tags push no new branch code, so they are
    left out.
    """
    pushes = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) != 4 or set(parts[1]) == {"0"} or not parts[2].startswith(BRANCH):
            continue
        pushes.append((parts[2], parts[1]))
    return pushes


def checked_out(root: Path) -> list[tuple[str, str]]:
    """The push to judge when `clerk pre-push` is run by hand: the current branch."""
    name = git.run(root, "rev-parse", "--abbrev-ref", "HEAD", check=False).strip()
    sha = git.head(root)
    return [(BRANCH + name if name != "HEAD" else "HEAD", sha)] if sha else []


def run(
    root: Path, config: Config, pushes: list[tuple[str, str]]
) -> tuple[list[tuple[str, list[Finding], str]], list[str]]:
    """Judge each pushed branch on its own: (ref, findings, fail level) for each, and
    notes on the ones skipped.

    A push to the base branch itself is skipped: CI judges a branch against its
    base, and a push to the base, such as the commit that adds the clerk or a merge,
    is not a branch under review.
    """
    results, notes = [], []
    for ref, sha in pushes:
        if ref.startswith(BRANCH) and team.is_base_branch(ref[len(BRANCH) :], root, config):
            notes.append(f"{ref} is the base branch; CI judges branches against it")
            continue
        try:
            base = team.resolve_base(root, None, config)
            level = fail_level(load(root, ref=base))
        except git.GitError as exc:  # no base to judge against: CI cannot judge it either
            notes.append(f"{ref} skipped: {exc}")
            continue
        try:
            results.append((ref, *judge(root, base, sha, notes)))
        except git.GitError as exc:  # never pass a branch unjudged
            results.append((ref, [_not_checked(ref, sha, exc, level)], level))
    return results, notes


class NotCopied(git.GitError):
    """The clean copy of a pushed commit could not be made."""


def _not_checked(ref: str, sha: str, exc: git.GitError, level: str) -> Finding:
    reason = str(exc) if isinstance(exc, NotCopied) else f"could not judge it ({exc})"
    message = f"{ref} ({sha[:10]}) was not checked: {reason}"
    return Finding(
        "ci-step", level, message, fix="retry; if it keeps failing, run `git worktree prune`"
    )


def judge(
    root: Path, base: str, sha: str, notes: list[str] | None = None
) -> tuple[list[Finding], str]:
    """Findings CI would report for the branch at ``sha``, and the level that fails it.
    Allow markers the branch adds go into ``notes``: information, never a finding.

    Judged in a clean copy of ``sha``, as CI checks out the branch: checks read whole
    files, and the working tree may hold another branch or uncommitted work.
    """
    # Read from the real repository before the copy hides git's hook variables from git.
    policy = load(root, ref=base)  # the base's rules, which say what no trailer can clear
    by = accept.accepted_by(policy, "base", base, ci=True, head=sha)  # as CI applies them
    with contextlib.ExitStack() as stack:
        try:
            work = stack.enter_context(git.temp_worktree(root, sha, "clerk-ci-"))
        except git.GitError as exc:
            raise NotCopied(f"could not make a clean copy of it ({exc})") from exc
        judged = load(work, ref=base)  # the base's rules: a branch cannot relax its own
        changes = git.collect(work, "base", base)
        findings, _ = checks.run_all(changes, judged, branch=True)
        old = git.old_marked(work, base, changes, secrets.ALLOW_MARKER)
        markers = secrets.added_markers(changes, old)
        if markers and notes is not None:
            notes.append(render_markers(markers).removeprefix("clerk: "))
        accepted = {ident: rule for ident, (rule, _) in by.items()}
        findings, _ = accept.apply(findings, accepted, judged, by)
        findings = checks.with_config(findings, merged(judged))
        return findings + coverage_gate(work, root, judged, changes), fail_level(judged)


def _finding(message: str, fix: str) -> Finding:
    return Finding("diff-coverage", "block", message, fix=fix)


def coverage_gate(
    work: Path, root: Path, config: Config, changes: list[git.FileChange]
) -> list[Finding]:
    """Run [coverage] command in the clean copy ``work`` and check the changed lines.

    A report already on disk may be from older code, so the copy starts without one:
    the configured report and the usual names are deleted before the command runs.
    """
    command = config.section("coverage")["command"]
    if not command or not changes:
        return []
    timeout = config.section("team")["gate_timeout"]
    configured = config.section("coverage")["report"]
    reports = [work / rel for rel in ([configured] if configured else coverage.DEFAULT_REPORTS)]
    if not all(p.resolve().is_relative_to(work.resolve()) for p in reports):
        fix = "set [coverage] report to a path inside the project"
        return [_finding(f"coverage report {configured} is outside the project", fix)]
    for path in reports:
        path.unlink(missing_ok=True)
    try:
        proc = gate.run_in_group(command, work, gate.environment(work, root), timeout)
    except subprocess.TimeoutExpired:
        return [_finding(f"`{command}` took over {timeout}s", "raise [team] gate_timeout")]
    if proc.returncode != 0:
        tail = (proc.stdout + proc.stderr).strip().splitlines()[-gate.OUTPUT_LINES :]
        detail = "\n    ".join(tail)
        message = f"`{command}` fails (exit {proc.returncode})\n    {detail}"
        return [_finding(message, "run it locally and fix the failing tests")]
    try:
        report = coverage.load_report(coverage.find_report(work, config))
    except coverage.ReportError as exc:
        fix = "make [coverage] command write the report, or set [coverage] report"
        return [_finding(f"`{command}` wrote no coverage report ({exc})", fix)]
    return coverage.diff_coverage(changes, report, config)
