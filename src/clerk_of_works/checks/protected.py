"""Changes to the files that decide how work is checked or what agents are told (#133).

``protected-paths`` stops an agent editing one in its session. This names every one that a
change touches, at commit, before push and in CI, whoever made the change. It is only a
report: a person's approval is the gate, so it fails nothing.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator

from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange
from clerk_of_works.paths import matches_any

RULE = "protected-change"
REVIEW = "a person reviews this change before it is merged"
_LOCAL = ".clerk/local/"  # Clerk writes its own records here, and git does not track them


def whole_change(rule: str, change: FileChange) -> str:
    """An id for everything the change does to the file, so a claim on one edit does not
    also name a later one."""
    parts = [rule, change.old_path, change.path]
    if e := change.entry:
        parts += [e.old_mode, e.new_mode, e.old_id, e.new_id]
    parts += [*(text for _, text in change.added), "\0", *change.removed]
    return hashlib.sha256("\n".join(parts).encode("utf-8", "replace")).hexdigest()[:10]


def _folders(patterns: list[str]) -> set[str]:
    """Each folder that is written out in a pattern, without a wildcard: for
    ``.github/workflows/**``, both ``.github`` and ``.github/workflows``."""
    found = set()
    for pattern in patterns:
        fixed = re.split(r"[*?]", pattern.lower(), maxsplit=1)[0].split("/")[:-1]
        found |= {"/".join(fixed[:depth]) for depth in range(1, len(fixed) + 1)}
    return found


def _ends(change: FileChange) -> Iterator[tuple[str, bool, str]]:
    """(path, whether a link or a submodule is or was there, what happened) for each path
    the change touches: both ends of a move."""
    entry = change.entry
    was, now = (entry.was_link, entry.is_link) if entry else (False, False)
    path = entry.path if entry else change.path
    if change.old_path and change.old_path != change.path:
        yield change.old_path, was, f"moves this file to {path}"
        yield path, now, f"moves {change.old_path} here"
    elif change.deleted:
        yield path, was, "takes away a link or a submodule here" if was else "deletes this file"
    elif now and not was:
        yield path, now, "puts a link or a submodule here"
    else:
        yield path, was or now, "adds this file" if entry and entry.added else "changes this file"


def check(changes: list[FileChange], config: Config) -> list[Finding]:
    paths = config.section("paths")
    patterns = [*paths["protected"], *paths["reported"]]
    folders = _folders(patterns)
    found: dict[str, Finding] = {}
    for change in changes:
        for path, link, what in _ends(change):
            own = path.lower().startswith(_LOCAL) and change.entry and not change.entry.tracked
            # A pattern's `**` stops at a line break, which a file name may hold.
            named = matches_any(path.replace("\n", " "), patterns, ignore_case=True)
            if own or path in found or not (named or (link and path.lower() in folders)):
                continue
            message = f"{what}, which can change how work is checked or what agents are told"
            ident = whole_change(f"{RULE}\0{path}", change)
            found[path] = Finding(
                RULE, config.severity(RULE), message, path, fix=REVIEW, fingerprint=ident
            )
    return list(found.values())
