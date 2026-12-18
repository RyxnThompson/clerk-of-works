#!/usr/bin/env python3
"""Measure how often each check fires across the commit history.

Usage:
    python scripts/measure_firing_rates.py                # all non-merge commits on main
    python scripts/measure_firing_rates.py --limit 50     # last 50 commits
    python scripts/measure_firing_rates.py --base v0.7.0  # commits since a tag

Replays each commit's diff through the check suite and counts findings per
rule. Output is a Markdown table sorted by firing rate, suitable for pasting
into docs/evidence.md.

This script uses only the clerk's own Python API, no external dependencies.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from clerk_of_works.checks import CHANGE_CHECKS, run_all
from clerk_of_works.config import Config, load
from clerk_of_works.git import parse_diff


def _git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def _commit_shas(base: str | None, limit: int | None) -> list[str]:
    cmd = ["log", "--format=%H", "--no-merges"]
    if base:
        cmd.append(f"{base}..HEAD")
    if limit:
        cmd.extend(["-n", str(limit)])
    return _git(*cmd).strip().splitlines()


def _count_firings(
    shas: list[str],
    config: Config,
) -> tuple[Counter[str], Counter[str]]:
    commits_with_rule: Counter[str] = Counter()
    findings_per_rule: Counter[str] = Counter()
    total = len(shas)
    for i, sha in enumerate(shas, 1):
        diff = _git("diff", "-U0", f"{sha}~1..{sha}")
        changes = parse_diff(diff)
        if not changes:
            continue
        findings, _ = run_all(changes, config)
        seen: set[str] = set()
        for f in findings:
            findings_per_rule[f.rule] += 1
            if f.rule not in seen:
                commits_with_rule[f.rule] += 1
                seen.add(f.rule)
        if i % 20 == 0:
            print(f"  {i}/{total} commits...", file=sys.stderr)
    return commits_with_rule, findings_per_rule


def _print_table(
    total_commits: int,
    commits_with_rule: Counter[str],
    findings_per_rule: Counter[str],
    config: Config,
) -> None:
    print(f"\n### Firing rates ({total_commits} non-merge commits)\n")
    print("| Check | Commits where it fired | Total findings |")
    print("| --- | --- | --- |")

    all_rules = sorted(
        commits_with_rule.keys(),
        key=lambda r: (-commits_with_rule[r], r),
    )
    for rule in all_rules:
        count = commits_with_rule[rule]
        pct = 100 * count / total_commits
        total = findings_per_rule[rule]
        print(f"| {rule} | {count} ({pct:.1f}%) | {total} |")

    unfired = {
        name
        for name in CHANGE_CHECKS
        if config.severity(name) != "off" and name not in commits_with_rule
    }
    if unfired:
        print(f"| ({len(unfired)} checks enabled but never fired) | 0 | 0 |")

    print(f"\n{total_commits} commits checked.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base",
        help="count commits after this ref (default: all history)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="maximum number of commits to check",
    )
    args = parser.parse_args()

    root = Path.cwd()
    config = load(root)
    shas = _commit_shas(args.base, args.limit)
    if not shas:
        print("No commits found.", file=sys.stderr)
        sys.exit(1)

    commits_with_rule, findings_per_rule = _count_firings(shas, config)
    _print_table(len(shas), commits_with_rule, findings_per_rule, config)


if __name__ == "__main__":
    main()
