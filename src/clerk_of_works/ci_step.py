"""The pre-push `ci` step: refuse a push on exactly what CI's clerk job would fail.

A commit fails only on blocks, but CI judges the whole branch against its base, by
the base's config, and fails on warnings too when ci_fail_on = "warn". Without this
step an agent commits through a warning and hears about it from CI. With a coverage
command set, it also runs the coverage gate on the changed lines, from a fresh
report made in a clean copy of the commit being pushed.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from clerk_of_works import accept, checks, coverage, gate, git, team
from clerk_of_works.config import Config, load
from clerk_of_works.findings import Finding


def fail_level(config: Config) -> str:
    """The level CI fails a branch at, as `clerk check --base` does in CI."""
    settings = config.section("checks")
    return "warn" if "warn" in (settings["fail_on"], settings["ci_fail_on"]) else "block"


def run(root: Path, config: Config) -> tuple[list[Finding], str]:
    """Findings CI would report for this branch, and the level that fails it.

    Raises GitError (the step is skipped) on the base branch itself: CI judges a
    branch against its base, and a push to the base, such as the commit that adds
    the clerk or a merge, is not a branch under review.
    """
    current = git.run(root, "rev-parse", "--abbrev-ref", "HEAD", check=False).strip()
    if current and current != "HEAD" and team.is_base_branch(current, root, config):
        raise git.GitError(f"{current} is the base branch; CI judges branches against it")
    base = team.resolve_base(root, None, config)
    judged = load(root, ref=base)  # the base's rules: a branch cannot relax its own
    changes = git.collect(judged.root, "base", base)
    findings, _ = checks.run_all(changes, judged, branch=True)
    findings, _ = accept.apply(findings, accept.accepted_for(root, "base", base, ci=True))
    return findings + coverage_gate(root, judged, changes), fail_level(judged)


def _finding(message: str, fix: str) -> Finding:
    return Finding("diff-coverage", "block", message, fix=fix)


def coverage_gate(root: Path, config: Config, changes: list[git.FileChange]) -> list[Finding]:
    """Run [coverage] command in a clean copy of HEAD and check the changed lines.

    A report already on disk may be from older code, so the copy starts without one:
    the configured report and the usual names are deleted before the command runs.
    """
    command = config.section("coverage")["command"]
    if not command or not changes:
        return []
    timeout = config.section("team")["gate_timeout"]
    with git.temp_worktree(root, "HEAD", "clerk-ci-") as work:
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
