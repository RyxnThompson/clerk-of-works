#!/usr/bin/env python3
"""Replay merged history through today's checks: how often each rule would block.

Usage:
    python scripts/measure_firing_rates.py                # every merged commit on origin/main
    python scripts/measure_firing_rates.py --limit 50     # the last 50
    python scripts/measure_firing_rates.py --base v0.7.0  # commits since a tag
    python scripts/measure_firing_rates.py --ref HEAD     # this branch instead

Each non-merge commit is checked out in a throwaway worktree and its diff
judged by today's checks and this working tree's config, as the commit hook
would judge it now, not as it was judged when it was written.
Merged commits passed review, so each block here is a candidate false block
to read, not a false-block rate on its own, and not a gate. It is not part of `mise run evals`
or CI. Output is a Markdown table for docs/explanation/evidence.md, which
explains how to read it.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from clerk_of_works.checks import CHANGE_CHECKS, run_all
from clerk_of_works.config import Config, load
from clerk_of_works.git import EMPTY_TREE, fill_raw, parse_diff, temp_worktree


@dataclass
class Tally:
    checked: int = 0
    commits_blocked: int = 0
    blocked: Counter[str] = field(default_factory=Counter)  # commits each rule blocked
    fired: Counter[str] = field(default_factory=Counter)  # commits each rule fired on
    skipped: list[str] = field(default_factory=list)  # parent not in a shallow clone


def _git(root: Path, *args: str) -> str:
    # History holds any bytes: a diff that is not UTF-8 must not stop the replay.
    result = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, encoding="utf-8", errors="replace",
        timeout=120, check=False,
    )  # fmt: skip
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def _commit_shas(root: Path, ref: str, base: str | None, limit: int | None) -> list[str]:
    cmd = ["log", "--format=%H", "--no-merges", f"{base}..{ref}" if base else ref]
    if limit:
        cmd.extend(["-n", str(limit)])
    return _git(root, *cmd).split()


def _shallow(root: Path) -> set[str]:
    """Commits at the edge of a shallow clone: git shows them with no parents."""
    path = Path(_git(root, "rev-parse", "--git-path", "shallow").strip())
    path = path if path.is_absolute() else root / path
    return set(path.read_text(encoding="utf-8").split()) if path.is_file() else set()


def _parent(root: Path, sha: str, shallow: set[str]) -> str | None:
    """The first parent, the empty tree for a first commit, or None at the edge of a
    shallow clone, where replaying the whole tree would count every file as added."""
    if sha in shallow:
        return None
    listed = _git(root, "rev-list", "--parents", "-n", "1", sha).split()
    return listed[1] if len(listed) > 1 else EMPTY_TREE


# As the commit hook diffs (git.collect): a user's colour, external diff or textconv
# settings must not rewrite the lines the checks read.
DIFF = ["-c", "core.quotePath=false", "diff", "--no-color", "--no-ext-diff", "--no-textconv",
        "-U0", "--diff-filter=ACMRD"]  # fmt: skip


def replay(root: Path, shas: list[str], config: Config) -> Tally:
    """Checks read whole files from disk as well as the diff, so each commit is judged
    in a throwaway worktree checked out at it, with today's config."""
    tally = Tally()
    shallow = _shallow(root)
    with temp_worktree(root, "HEAD", "clerk-replay-") as work:
        for i, sha in enumerate(shas, 1):
            parent = _parent(root, sha, shallow)
            if parent is None:
                tally.skipped.append(sha)
                continue
            _git(work, "checkout", "-q", "--detach", "--force", sha)
            changes = fill_raw(work, parse_diff(_git(work, *DIFF, parent, sha)), sha)
            _count(tally, run_all(changes, replace(config, root=work))[0])
            if i % 20 == 0:
                print(f"  {i}/{len(shas)} commits...", file=sys.stderr)
    return tally


def _count(tally: Tally, findings: list) -> None:
    tally.checked += 1
    blocked = {f.rule for f in findings if f.severity == "block"}
    tally.blocked.update(blocked)
    tally.fired.update({f.rule for f in findings})
    tally.commits_blocked += bool(blocked)


def _rate(count: int, total: int) -> str:
    return f"{count} ({100 * count / total:.1f}%)" if total else str(count)


def table(tally: Tally, config: Config | None = None) -> str:
    n = tally.checked
    lines = [
        f"### Blocks per rule ({n} merged commits replayed)",
        "",
        "| Check | Commits it would block | Commits it fires on (any severity) |",
        "| --- | --- | --- |",
    ]
    for rule in sorted(tally.fired, key=lambda r: (-tally.blocked[r], -tally.fired[r], r)):
        lines.append(
            f"| {rule} | {_rate(tally.blocked[rule], n)} | {_rate(tally.fired[rule], n)} |"
        )
    if config is not None:
        quiet = [r for r in CHANGE_CHECKS if config.severity(r) != "off" and r not in tally.fired]
        if quiet:
            lines.append(f"| ({len(quiet)} checks enabled but never fired) | 0 | 0 |")
    share = f" ({100 * tally.commits_blocked / n:.1f}%)" if n else ""
    lines += ["", f"{tally.commits_blocked} of {n} commits would have been blocked{share}."]
    if tally.skipped:
        lines.append(f"{len(tally.skipped)} skipped: their parent is not in this shallow clone.")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--ref", default="origin/main", help="history to replay (default: origin/main)"
    )
    parser.add_argument("--base", help="count commits after this ref (default: all history)")
    parser.add_argument("--limit", type=int, help="maximum number of commits to check")
    args = parser.parse_args()

    root = Path.cwd()
    config = load(root)
    shas = _commit_shas(root, args.ref, args.base, args.limit)
    if not shas:
        print("No commits found.", file=sys.stderr)
        sys.exit(1)
    print(table(replay(root, shas, config), config))


if __name__ == "__main__":
    main()
