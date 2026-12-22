"""Commits a branch adds that the clerk's commit hook never saw (#214).

The commit-msg hook adds `Clerk-Checked: <version>` to every commit it sees. A
commit without it was made where the hook was not installed or was skipped, so
the local checks probably did not run on it. A signal, not proof: the line can
be typed. Merge commits and `[bot]` accounts are skipped; agent identities are
not, because their commits are the ones most often made without the hooks.
A commit that changes no files, or whose committer is a hosting platform's web
address, is not a finding but is named in a note (#305): anyone can set a
committer address, so the note keeps those commits visible.
With a squash merge only the pull request's own commits are read, so this runs
on the branch in CI, never on the squashed commit.
"""

from __future__ import annotations

from clerk_of_works import git, trailers
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange

# With `-z` every field ends in NUL, which no commit can hold, so a message cannot
# pass for another commit.
_LOG = ("log", "-z", "--no-merges", "--no-show-signature")
_FORMAT = "--format=%H%x00%an%x00%ae%x00%ce%x00%B"
_FIELDS = 5


def check(changes: list[FileChange], config: Config) -> list[Finding]:
    del changes  # judged by the branch's commits, not its files
    return [
        config.finding(
            "unchecked-commit",
            f"commit {sha[:10]} has no {trailers.CHECKED_TRAILER} line, so the clerk's "
            "commit hook did not check it",
            "install the clerk's git hooks: `clerk init` or `mise run hooks`",
        )
        for sha, skipped in _unmarked(config)
        if not skipped
    ]


def skipped_note(config: Config) -> str:
    """One line naming each unmarked commit that is not reported, and why, or ""."""
    if config.severity("unchecked-commit") == "off":
        return ""
    skipped = [f"{sha[:10]} ({why})" for sha, why in _unmarked(config) if why]
    if not skipped:
        return ""
    noun = "commit" if len(skipped) == 1 else "commits"
    return (
        f"clerk: {len(skipped)} {noun} without a {trailers.CHECKED_TRAILER} line not reported: "
        + ", ".join(skipped)
    )


def _unmarked(config: Config) -> list[tuple[str, str]]:
    """The branch's commits with no mark, each with why it is not reported, or ""."""
    if not config.ref:  # not judged against a base, so there is no range
        return []
    log = git.run(config.root, *_LOG, _FORMAT, f"{config.ref}..HEAD", check=False)
    fields = iter(log.split("\0"))
    platforms = {str(a).lower() for a in config.section("provenance")["platform_committers"]}
    out = []
    for sha, name, email, committer, message in zip(*[fields] * _FIELDS, strict=False):
        if "[bot]" in name or "[bot]" in email or trailers.checked(message):
            continue
        why = ""
        if not _changes_files(config, sha):
            why = "changes no files"
        elif committer.lower() in platforms:
            why = f"platform committer {committer.lower()}, not checked locally"
        out.append((sha, why))
    return out


def _changes_files(config: Config, sha: str) -> bool:
    """Whether a commit differs from its parent, or, for a first commit, has any files.
    Git settings cannot hide a change here, and a commit git cannot read counts as one."""
    code, out = git.run_with_code(
        config.root, "diff-tree", "--root", "--no-commit-id", "--ignore-submodules=none", sha
    )
    return code != 0 or bool(out.strip())
