"""One-off, audited exceptions for a finding a person judges wrong.

A person runs `clerk accept <id> --reason "..."` for one finding. The next
commit in this worktree skips it, and the commit records it as a trailer:

    Clerk-Accepted: 3f9a2c1b7e secrets realm/app.json (substitution syntax)

CI reads those trailers, so the same finding passes there. It stays in the report
of every `clerk check`, marked accepted, with what accepted it: a trailer or the local list.
The clerk cannot tell who wrote either, so no output says that a person did.
An agent that runs `clerk accept`, edits the local file or types the trailer into a
`git commit` command is refused (see people.py and hooks.guard_command). That stops one
doing it in passing. It can still write the trailer to a file git reads, so the control
is a person's approval of the pull request.

Red lines (secrets, forbidden files, protected paths, hook bypasses, and any rule a
standards pack the config names makes one: ``Config.red_line``) cannot be accepted
this way. CI cannot tell who wrote a trailer, so a forged one must not
be able to let a secret through. Those need a change a reviewer can see: a
`clerk:allow-secret` comment, or `secrets_allow` / `forbidden_allow` in config.

For the rules in CLAIM_ONLY an acceptance is only a claim: the report shows it, and the
finding's level and the result stay as they were. They say what a branch did to its own
checks, so the branch's word cannot settle them.

The id is a hash of the rule, the file and the text of the line, not its line
number, so it survives lines moving but not the line itself changing. A finding
with no file is named by the files of the change it was found in, and
`change-size` by its size as well, so an acceptance does not carry over to
another change.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import replace
from pathlib import Path

from clerk_of_works import git
from clerk_of_works.config import Config
from clerk_of_works.findings import ACCEPTED, CLAIMED, NOT_CHECKED, Finding
from clerk_of_works.git import FileChange

LOCAL = Path(".clerk") / "local" / "accepted.json"
TRAILER = "Clerk-Accepted"
CLAIM_ONLY = frozenset({"protected-change", "policy-change", "unchecked-commit"})
_ID = re.compile(r"^[0-9a-f]{10}$")
_PLAIN = str.maketrans({'"': "'", "`": "'", "[": "(", "]": ")", "<": "(", ">": ")"})
_LONGEST = 1000  # characters of one trailer that are read


def fingerprint(finding: Finding, changes: list[FileChange]) -> str:
    text = ""
    if not finding.path:
        # No file to name it: the files of this change, so the id is not the same
        # for every change (change-size sets a closer one itself).
        text = "\0".join(sorted(c.path for c in changes))
    elif finding.line:
        for change in changes:
            if change.path == finding.path:
                text = dict(change.added).get(finding.line, "").strip()
                break
    key = "\0".join((finding.rule, finding.path, text))
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]


def label(findings: list[Finding], changes: list[FileChange]) -> list[Finding]:
    # A check may set its own id, when one line cannot say what was accepted.
    return [replace(f, fingerprint=f.fingerprint or fingerprint(f, changes)) for f in findings]


def pending(root: Path) -> list[dict[str, str]]:
    try:
        data = json.loads((root / LOCAL).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [d for d in data if isinstance(d, dict) and _ID.match(str(d.get("id", "")))]


def add(root: Path, finding: Finding, reason: str) -> None:
    entries = [e for e in pending(root) if e["id"] != finding.fingerprint]
    entries.append(
        {"id": finding.fingerprint, "rule": finding.rule, "path": finding.path, "reason": reason}
    )
    path = root / LOCAL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries, indent=2), encoding="utf-8")


def trailer_lines(root: Path) -> list[str]:
    """Trailer values for the next commit, then clears them: one commit only."""
    entries = pending(root)
    (root / LOCAL).unlink(missing_ok=True)
    values = []
    for e in entries:
        reason = " ".join(str(e.get("reason", "")).split())[:120]
        where = f" {e['path']}" if e.get("path") else ""
        values.append(f"{e['id']} {e['rule']}{where} ({reason})")
    return values


def acceptable(rule: str, config: Config) -> bool:
    """Whether an acceptance may clear ``rule`` under ``config``: never a red line, built
    in or a pack's, never a path that was not checked, and never a rule in CLAIM_ONLY: CI
    cannot tell who wrote a trailer. There is no default config, so no caller can leave the
    packs out."""
    return not config.red_line(rule) and rule != NOT_CHECKED and rule not in CLAIM_ONLY


def claimable(rule: str, config: Config) -> bool:
    """Whether an acceptance of ``rule`` is shown as a claim, which changes no result."""
    return rule in CLAIM_ONLY and not config.red_line(rule)


def _because(reason: object) -> str:
    """The reason an acceptance gives, as a report shows it: one line, cut at 120, in
    quotes. A branch can write it, so nothing in it may end the quotes or make a link."""
    text = " ".join(str(reason or "").split())[:120]
    text = "".join(c if c.isprintable() else "?" for c in text).translate(_PLAIN)
    return f' (reason given: "{text}")' if text else ""


def _reason(line: str) -> str:
    """The reason in `<id> <rule> [path] (reason)`: from the first " (" to the last ")"."""
    line = line.rstrip()
    start = line.find(" (")
    return line[start + 2 : -1] if line.endswith(")") and start != -1 else ""


def _trailers(config: Config, base: str, head: str = "HEAD") -> dict[str, tuple[str, str]]:
    """{id: (rule, what accepted it)} from the trailers of the branch's commits,
    ``base..head`` (``head`` is the pushed commit in the pre-push check). A commit is one
    NUL-ended record, its short hash on the first line. As git lists the newest first,
    the oldest commit to name an id is the one kept, with the reason its trailer gives."""
    form = f"--format=%h%n%(trailers:key={TRAILER},valueonly,separator=%x0a)"
    log = git.run(config.root, "log", "-z", form, f"{base}..{head}", check=False)
    accepted = {}
    for record in log.split("\0"):
        commit, _, values = record.strip("\n").partition("\n")
        for line in values.splitlines():
            parts = line.split()
            if len(parts) < 2 or not _ID.match(parts[0]):
                continue
            if acceptable(parts[1], config) or claimable(parts[1], config):
                where = f"commit trailer in {commit}{_because(_reason(line[:_LONGEST]))}"
                accepted[parts[0]] = (parts[1], where)
    return accepted


def _marked(finding: Finding, by: str) -> Finding:
    """An accepted finding that stays in the report: it no longer fails the check, and
    says what accepted it, which is all the clerk knows."""
    message = f"accepted by {by}, and the clerk cannot tell who wrote it; {finding.message}"
    fix = "a reviewer checks this change before merging"
    return replace(finding, severity=ACCEPTED, message=message, fix=fix)


def _claimed(finding: Finding, by: str) -> Finding:
    """The finding as it stands, at its own level, with what claims to accept it."""
    return replace(finding, message=f"{CLAIMED}{by}, which changes no result; {finding.message}")


def apply(
    findings: list[Finding],
    accepted: dict[str, str],
    config: Config,
    by: dict[str, tuple[str, str]] | None = None,
) -> tuple[list[Finding], list[Finding]]:
    """Split findings into those in the report and those an acceptance drops from it.

    An acceptance counts only for the rule it names, and never for a red line of
    ``config``, the one the findings were judged by. Given
    ``by`` (see ``accepted_by``), an accepted finding stays in the report, marked
    accepted with what accepted it, in the place it had. For a rule in CLAIM_ONLY it
    keeps its level too, and only says what is claimed.
    """
    sources = {ident: what for ident, (_, what) in (by or {}).items()}
    standing, skipped = [], []
    for f in findings:
        named = accepted.get(f.fingerprint) == f.rule
        source = sources.get(f.fingerprint)
        if named and source and claimable(f.rule, config):
            standing.append(_claimed(f, source))
        elif not named or not acceptable(f.rule, config):
            standing.append(f)
        elif source:
            standing.append(_marked(f, source))
        else:
            skipped.append(f)
    return standing, skipped


def is_local(path: str) -> bool:
    """True when a committed ``path`` would put LOCAL in a checkout: the file, or
    something that is not a folder where one of its folders goes. Case is ignored,
    as Windows and macOS file systems ignore it."""
    names = (LOCAL.as_posix(), *(p.as_posix() for p in LOCAL.parents[:-1]))
    return path.casefold() in names


def tracked(root: Path) -> str:
    """The path committed at HEAD that supplies LOCAL in a checkout, or "" when git
    does not track it (or there is no commit yet). If git times out, LOCAL itself:
    unknown is not untracked."""
    folders = [""]
    for depth, part in enumerate(LOCAL.parts, start=1):
        inside = []
        for folder in folders:
            code, out = git.run_with_code(root, "ls-tree", "-z", f"HEAD:{folder}")
            if code is None:
                return LOCAL.as_posix()
            for entry in out.split("\0") if code == 0 else []:
                mode, _, name = entry.partition("\t")
                if name.casefold() != part.casefold():
                    continue
                path = f"{folder}/{name}".lstrip("/")
                if depth == len(LOCAL.parts) or not mode.startswith("040000 "):
                    return path
                inside.append(path)
        folders = inside
    return ""


def accepted_by(
    config: Config, mode: str, base: str | None, ci: bool = False, head: str = "HEAD"
) -> dict[str, tuple[str, str]]:
    """{id: (rule, what accepted it)} that count for this check, read from the repository
    at ``config.root``; ``config`` is the one the check judges by. Where a branch is judged
    (against a base, or in CI), a list the branch committed does not: it would be
    accepting itself. ``head`` is the branch's commit (the pushed one in pre-push)."""
    root = config.root
    judged = mode == "base" or ci
    local = [] if judged and tracked(root) else pending(root)
    where = f"the local list {LOCAL.as_posix()}"
    accepted = {e["id"]: (str(e.get("rule", "")), where + _because(e.get("reason"))) for e in local}
    if mode == "base" and base:
        accepted.update(_trailers(config, base, head))
    return accepted


def accepted_for(
    config: Config, mode: str, base: str | None, ci: bool = False, head: str = "HEAD"
) -> dict[str, str]:
    """{id: rule} that count for this check (see ``accepted_by``)."""
    return {ident: rule for ident, (rule, _) in accepted_by(config, mode, base, ci, head).items()}
