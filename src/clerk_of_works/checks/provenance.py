"""Commits a branch adds that the clerk's commit hook never saw (#214).

The commit-msg hook adds `Clerk-Checked: <version>` to every commit it sees. A
commit without it was made where the hook was not installed or was skipped, so
the local checks probably did not run on it. A signal, not proof: the line can
be typed. Merge commits and `[bot]` accounts are skipped; agent identities are
not, because their commits are the ones most often made without the hooks.
With a squash merge only the pull request's own commits are read, so this runs
on the branch in CI, never on the squashed commit.
"""

from __future__ import annotations

from clerk_of_works import git, trailers
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange

_FORMAT = "--format=%H%x00%an%x00%ae%x00%B%x1e"


def check(changes: list[FileChange], config: Config) -> list[Finding]:
    del changes  # judged by the branch's commits, not its files
    if not config.ref:  # not judged against a base, so there is no range
        return []
    log = git.run(config.root, "log", "--no-merges", _FORMAT, f"{config.ref}..HEAD", check=False)
    findings = []
    for entry in log.split("\x1e"):
        sha, name, email, message = [*entry.strip("\n").split("\0", 3), "", "", ""][:4]
        if not sha or "[bot]" in name or "[bot]" in email or trailers.checked(message):
            continue
        findings.append(
            config.finding(
                "unchecked-commit",
                f"commit {sha[:10]} has no {trailers.CHECKED_TRAILER} line, so the clerk's "
                "commit hook did not check it",
                "install the clerk's git hooks: `clerk init` or `mise run hooks`",
            )
        )
    return findings
