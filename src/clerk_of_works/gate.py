"""Merge gate: test this branch merged onto the latest base before it lands.

Two branches can each pass on their own and still break main together, for
example when one renames a function the other starts calling. The gate
merges the branch onto the base in a throwaway worktree and runs the
project's checks on the combined result. Plain git, so it works locally, in
any CI and with any hosting platform.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
from pathlib import Path

from clerk_of_works import git, stacks, team
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding

OUTPUT_LINES = 8
_IDENTITY = ("-c", "user.name=clerk-of-works", "-c", "user.email=clerk@localhost")


def gate_commands(root: Path, config: Config) -> list[str]:
    configured = config.section("team")["gate_commands"]
    if configured:
        return list(configured)
    found = stacks.detect(root)
    return [c for c in (found.test, found.lint) if c] if found else []


def _finding(message: str, fix: str, severity: str = "block", path: str = "") -> Finding:
    return Finding("merge-gate", severity, message, path=path, fix=fix)


def environment(work: Path, root: Path) -> dict[str, str]:
    """Make the merged copy use its own code, while reusing installed dependencies."""
    env = dict(os.environ)
    extra = [str(p) for p in (work / "src", work) if p.is_dir()]
    if env.get("PYTHONPATH"):
        extra.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(extra)
    modules = root / "node_modules"
    if modules.is_dir() and not (work / "node_modules").exists():
        # Windows allows symlinks only with Developer Mode or admin rights. The gate
        # still runs; commands that need node_modules will say so.
        with contextlib.suppress(OSError):
            (work / "node_modules").symlink_to(modules, target_is_directory=True)
    return env


def merge_onto(work: Path, head: str, base: str) -> list[Finding]:
    try:
        proc = subprocess.run(
            ["git", *_IDENTITY, "merge", "--no-ff", "--no-edit", "-q", head],
            cwd=work,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        return [_finding(f"merging onto {base} timed out after 120s", "retry, or merge by hand")]
    if proc.returncode == 0:
        return []
    out = git.run(work, "diff", "--name-only", "-z", "--diff-filter=U", check=False)
    conflicts = [name for name in out.split("\0") if name]
    if not conflicts:
        return [_finding(f"cannot merge onto {base}: {proc.stderr.strip()}", "rebase and retry")]
    return [
        _finding(
            f"conflicts with {base}",
            f"rebase onto {base} and resolve; regenerate lockfiles rather than hand-merging",
            path=path,
        )
        for path in conflicts
    ]


def run_command(
    command: str,
    work: Path,
    env: dict[str, str],
    timeout: int,
    base: str,
) -> list[Finding]:
    try:
        proc = subprocess.run(
            command,
            shell=True,
            cwd=work,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return [_finding(f"`{command}` took over {timeout}s", "raise [team] gate_timeout")]
    if proc.returncode == 0:
        return []
    tail = (proc.stdout + proc.stderr).strip().splitlines()[-OUTPUT_LINES:]
    detail = "\n    ".join(tail)
    return [
        _finding(
            f"`{command}` fails once merged with {base} (exit {proc.returncode})\n    {detail}",
            f"rebase onto {base}, run it locally and fix; another change probably clashes",
        )
    ]


def run(root: Path, config: Config, base: str | None = None) -> list[Finding]:
    base_ref = team.resolve_base(root, base, config)
    head = git.run(root, "rev-parse", "HEAD").strip()
    findings: list[Finding] = []
    if git.run(root, "status", "--porcelain", "--untracked-files=no").strip():
        findings.append(
            _finding("uncommitted changes are not part of the gate", "commit first", "warn")
        )
    commands = gate_commands(root, config)
    if not commands:
        findings.append(
            _finding("no test command found", "set [team] gate_commands in config", "warn")
        )
    with git.temp_worktree(root, base_ref, "clerk-gate-") as work:
        merged = merge_onto(work, head, base_ref)
        if merged:
            return findings + merged
        env = environment(work, root)
        timeout = config.section("team")["gate_timeout"]
        for command in commands:
            findings += run_command(command, work, env, timeout, base_ref)
    return findings
