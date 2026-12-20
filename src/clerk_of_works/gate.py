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
import signal
import subprocess
import sys
from pathlib import Path

from clerk_of_works import git, stacks, team
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding

OUTPUT_LINES = 8
KILL_WAIT = 5


def run_in_group(
    command: str,
    cwd: Path,
    env: dict[str, str],
    timeout: float,
) -> subprocess.CompletedProcess[str]:
    """Run a shell command in its own process group, killing the tree on timeout or interrupt."""
    kwargs: dict = dict(
        shell=True,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    # Own session so the clerk can kill the tree on timeout or interrupt;
    # the child no longer receives the terminal's Ctrl+C directly.
    if sys.platform != "win32":
        kwargs["start_new_session"] = True
    else:
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    proc = subprocess.Popen(command, **kwargs)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        try:
            stdout, stderr = proc.communicate(timeout=KILL_WAIT)
        except subprocess.TimeoutExpired:
            stdout, stderr = "", ""
        raise subprocess.TimeoutExpired(command, timeout, stdout, stderr) from None
    except BaseException:
        _kill_tree(proc)
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=KILL_WAIT)
        raise
    return subprocess.CompletedProcess(command, proc.returncode, stdout, stderr)


def _kill_tree(proc: subprocess.Popen) -> None:
    if sys.platform != "win32":
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
    else:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=KILL_WAIT,
            )
    with contextlib.suppress(OSError):
        proc.kill()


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


FIRST_LINE_CHARS = 200


def error_line(proc: subprocess.CompletedProcess[str], work: Path | None = None) -> str:
    """The most useful line of a failed command's output.

    The first line that mentions "error" (ignoring ``=== ERRORS ===`` style banners),
    else the last non-empty line. Output is read from stderr, then stdout. ``work`` is
    replaced with ``<work>`` so the same failure in two worktrees reads the same.
    """
    for text in (proc.stderr, proc.stdout):
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines:
            continue
        banners = ("=", "_", "!")
        named = [x for x in lines if "error" in x.lower() and not x.startswith(banners)]
        line = named[0] if named else lines[-1]
        if work is not None:
            line = line.replace(str(work), "<work>")
        return line[:FIRST_LINE_CHARS]
    return "no output"


def _on_base(
    command: str,
    root: Path,
    base: str,
    timeout: int,
    merged_signature: tuple[int, str],
) -> tuple[str, str]:
    """Rerun ``command`` on the base alone and say what that shows.

    Returns ``("same", line)`` when it fails the same way (same exit code and error
    line), ``("unchecked", why)`` when the rerun timed out or could not start, and
    ``("differs", "")`` when it passes or fails differently. A command can fail on the
    base for another reason, for example because it tests a file the branch adds.
    """
    with git.temp_worktree(root, base, "clerk-base-") as work:
        try:
            proc = run_in_group(command, work, environment(work, root), timeout)
        except subprocess.TimeoutExpired:
            return "unchecked", f"took over {timeout}s"
        except OSError as exc:
            return "unchecked", f"cannot start: {exc}"
        line = error_line(proc, work)
    if proc.returncode != 0 and (proc.returncode, line) == merged_signature:
        return "same", line
    return "differs", ""


def run_command(
    command: str,
    work: Path,
    timeout: int,
    base: str,
    root: Path,
) -> list[Finding]:
    """Run one gate command on the merged tree.

    A failure is always a block. It is rerun on the base alone only to explain it:
    the same failure there means a set-up or base problem is the likelier cause.
    """
    try:
        proc = run_in_group(command, work, environment(work, root), timeout)
    except subprocess.TimeoutExpired:
        return [_finding(f"`{command}` took over {timeout}s", "raise [team] gate_timeout")]
    except OSError as exc:
        proc = subprocess.CompletedProcess(command, -1, "", f"cannot start: {exc}")
    if proc.returncode == 0:
        return []
    line = error_line(proc, work)
    kind, detail = _on_base(command, root, base, timeout, (proc.returncode, line))
    if kind == "same":
        return [
            _finding(
                f"`{command}` fails on {base} too, so this is probably a set-up or base "
                f"problem, not a clash (exit {proc.returncode})\n    {line}",
                f"check tool versions and PATH, or fix {base}, then rerun; "
                f"if {base} is green, rebase onto it and fix the clash",
            )
        ]
    tail = (proc.stdout + proc.stderr).strip().splitlines()[-OUTPUT_LINES:]
    detail_lines = "\n    ".join(tail)
    note = f"\n    could not check {base} alone: {detail}" if kind == "unchecked" else ""
    return [
        _finding(
            f"`{command}` fails once merged with {base} (exit {proc.returncode})"
            f"\n    {detail_lines}{note}",
            f"rebase onto {base}, run it locally and fix; another change probably clashes",
        )
    ]


def run(root: Path, config: Config, base: str | None = None) -> list[Finding]:
    base_ref = team.resolve_base(root, base, config)
    head = git.head(root)
    if not head:
        return [_finding("no commits to gate", "commit first")]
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
        timeout = config.section("team")["gate_timeout"]
        for command in commands:
            findings += run_command(command, work, timeout, base_ref, root)
    return findings
