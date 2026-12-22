"""Collect the set of changes to check from git."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from clerk_of_works import formats

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
_HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


class GitError(RuntimeError):
    pass


@dataclass
class FileChange:
    path: str
    added: list[tuple[int, str]] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    deleted: bool = False
    # Set when git cannot show the file as text. ``raw`` then holds its lines, read
    # leniently, for the secret scan alone: other checks would only see noise.
    binary: bool = False
    raw: list[tuple[int, str]] = field(default_factory=list)
    # The file was longer than RAW_LIMIT, so ``raw`` is only its start.
    truncated: bool = False
    # Set when such a file is in no format the clerk knows either (see ``formats``), and
    # the project's attributes do not mark it: a hash of its whole content.
    unknown: str = ""
    # Where git saw the file moved from, if it was renamed.
    old_path: str = ""
    # Set when git called the file binary for a NUL byte but it reads as text, so its
    # lines were read as text: the line to report that at (see ``_drop_nul``).
    nul: int = 0
    # Set when the file could not be inspected: "<reason>: <detail>" (see ``inventory``).
    # An empty path then means the whole change. No check reads such a file's lines.
    unchecked: str = ""

    @property
    def size(self) -> int:
        return len(self.added) + len(self.removed)


_TIMEOUT = 30

# What git exports to a hook so that git commands in it find the repository being
# committed or pushed (`git rev-parse --local-env-vars`, plus the quarantine folder
# of a receiving hook). In a linked worktree GIT_DIR is an absolute path, so any git
# command that inherits it acts on that repository, whatever folder it runs in.
# Settings passed with `git -c` (GIT_CONFIG_PARAMETERS, GIT_CONFIG_COUNT) say nothing
# about where the repository is, so they stay.
HOOK_VARIABLES = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_IMPLICIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_PREFIX",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_CONFIG",
    "GIT_GRAFT_FILE",
    "GIT_SHALLOW_FILE",
    "GIT_NO_REPLACE_OBJECTS",
    "GIT_REPLACE_REF_BASE",
    "GIT_QUARANTINE_PATH",
)


def without_hook_variables(environ: Mapping[str, str]) -> dict[str, str]:
    """A copy of ``environ`` in which git finds its repository from the folder it runs in."""
    return {name: value for name, value in environ.items() if name not in HOOK_VARIABLES}


@contextlib.contextmanager
def _hook_variables_removed() -> Iterator[None]:
    """Take git's hook variables out of this process, and put them back afterwards."""
    saved = {name: os.environ.pop(name) for name in HOOK_VARIABLES if name in os.environ}
    try:
        yield
    finally:
        os.environ.update(saved)


# A repository's config can name a program that git runs on its own. core.fsmonitor
# runs on almost any command that reads the working tree, and gpg.program on any
# commit when commit.gpgSign is set, so a project could make Clerk run its code.
# Every git call Clerk makes is built here, with them switched off.
SAFE_SETTINGS = ("-c", "core.fsmonitor=false", "-c", "commit.gpgSign=false")
# diff.external and a diff driver's textconv run programs on `git diff`.
SAFE_DIFF = ("--no-ext-diff", "--no-textconv")


def command(*args: str) -> list[str]:
    """The argument list for a git command, with the settings that run programs off."""
    words = list(args)
    at = 0
    while words[at : at + 1] == ["-c"]:
        at += 2
    if words[at : at + 1] == ["diff"]:
        words[at + 1 : at + 1] = SAFE_DIFF
    return ["git", *SAFE_SETTINGS, *words]


def succeeds(root: Path, *args: str) -> bool:
    """True when the git command exits 0. Output is discarded."""
    try:
        proc = subprocess.run(command(*args), cwd=root, capture_output=True, timeout=_TIMEOUT)
    except subprocess.TimeoutExpired:
        return False
    return proc.returncode == 0


def _exec(root: Path, *args: str, timeout: int = _TIMEOUT) -> tuple[int | None, str, str]:
    """Run a git command and return ``(returncode, stdout, stderr)``.

    Returns ``None`` as the return code on timeout (not ``-1``, which
    is a real exit code on POSIX: killed by signal 1 / SIGHUP).
    """
    try:
        proc = subprocess.run(
            command(*args),
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return None, "", ""
    return proc.returncode, proc.stdout, proc.stderr


def run_with_code(root: Path, *args: str, timeout: int = _TIMEOUT) -> tuple[int | None, str]:
    """Run a git command and return ``(returncode, stdout)``.

    The return code is ``None`` on timeout.
    """
    code, out, _ = _exec(root, *args, timeout=timeout)
    return code, out


def run(root: Path, *args: str, check: bool = True, timeout: int = _TIMEOUT) -> str:
    code, out, err = _exec(root, *args, timeout=timeout)
    if code is None:
        if not check:
            return ""
        raise GitError(f"git {' '.join(args[:2])} timed out after {timeout}s")
    if check and code != 0:
        raise GitError(err.strip() or f"git {' '.join(args)} failed")
    return out


def is_repo(root: Path) -> bool:
    try:
        proc = subprocess.run(
            command("rev-parse", "--is-inside-work-tree"),
            cwd=root,
            capture_output=True,
            text=True,
            timeout=_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return False
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def head(root: Path) -> str:
    """The current HEAD SHA, or empty string when there is no commit yet."""
    return run(root, "rev-parse", "--verify", "-q", "HEAD", check=False).strip()


def parent(root: Path, sha: str) -> str:
    """The first parent of *sha*, or empty string for root commits."""
    return run(root, "rev-parse", "--verify", "-q", f"{sha}~1", check=False).strip()


def has_head(root: Path) -> bool:
    return bool(head(root))


_LOCAL_ACTIONS = re.compile(
    r"^commit|^cherry-pick|^revert|^rebase \((pick|reword|edit|squash|fixup)\)"
)

_REFLOG_TS = re.compile(r"\{(\d+)\}")

# Recorded as the anchor when HEAD had no reflog entries at session start.
NO_REFLOG = "none"


def _reflog(root: Path, *args: str) -> list[tuple[float, str, str]]:
    """HEAD reflog entries, newest first, as (unix time, sha, action)."""
    out = run(root, "reflog", "--format=%gd %H %gs", "--date=unix", *args, "HEAD", check=False)
    entries = []
    for line in out.splitlines():
        m = _REFLOG_TS.search(line)
        parts = line[m.end() :].split(" ", 2) if m else []
        if len(parts) == 3:
            entries.append((float(m.group(1)), parts[1], parts[2]))
    return entries


def reflog_anchor(root: Path) -> str:
    """Identity of the newest HEAD reflog entry: its time, SHA and action together."""
    newest = _reflog(root, "-1")
    return "{:.0f} {} {}".format(*newest[0]) if newest else NO_REFLOG


def session_commits(
    root: Path, start_ts: float, start_head: str = "", anchor: str = ""
) -> list[str]:
    """SHAs of commits the current session created, from the reflog.

    Entries written after *anchor* (from ``reflog_anchor`` at session start) are
    the session's, whatever their date: git stamps an entry with the committer
    date, which ``GIT_COMMITTER_DATE`` can set to the past. With no anchor, or
    one that has since expired, entries older than *start_ts* are dropped.
    """
    entries = _reflog(root)
    names = ["{:.0f} {} {}".format(*entry) for entry in entries]
    if anchor == NO_REFLOG:
        pass
    elif anchor in names:
        entries = entries[: len(names) - 1 - names[::-1].index(anchor)]
    else:
        entries = [
            (ts, sha, action)
            for ts, sha, action in entries
            if ts > start_ts or (ts == start_ts and sha != start_head)
        ]
    shas: list[str] = []
    for _, sha, action in entries:
        if _LOCAL_ACTIONS.match(action) and sha not in shas:
            shas.append(sha)
    return shas


_DIFF_HEADER = re.compile(r"^diff --git a/(.+) b/(.+)$")
_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def unquote(name: str) -> str:
    """Decode a file name git quoted, such as "caf\\303\\251.py" -> café.py."""
    if not (len(name) >= 2 and name[0] == name[-1] == '"'):
        return name
    out, i, body = bytearray(), 0, name[1:-1]
    while i < len(body):
        char = body[i]
        if char == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            if re.fullmatch(r"[0-7]{3}", body[i + 1 : i + 4]):
                out.append(int(body[i + 1 : i + 4], 8) & 0xFF)
                i += 4
                continue
            out.append(_ESCAPES.get(nxt, ord(nxt)))
            i += 2
            continue
        out += char.encode("utf-8")
        i += 1
    return out.decode("utf-8", errors="replace")


def _header_path(raw: str) -> str | None:
    """The new path in a `diff --git` line, decoding quoted names."""
    rest = raw[len("diff --git ") :]
    if '"' not in rest:
        match = _DIFF_HEADER.match(raw)
        return match.group(2) if match else None
    second = rest.rfind(' "b/') if rest.endswith('"') else rest.rfind(" b/")
    if second < 0:
        return None
    return unquote(rest[second + 1 :])[2:]


def _named(raw: str) -> str:
    """The path in a `--- a/x`, `+++ b/x` or `rename to x` line, decoding quotes."""
    if raw.startswith("rename to "):
        return unquote(raw[len("rename to ") :])
    name = unquote(raw[4:].rstrip("\t"))  # git adds a tab after names with spaces
    return name[2:] if name.startswith(("a/", "b/")) else name


def _header_line(raw: str, current: FileChange, old: list[str]) -> bool:
    """Read one line of a file's diff header. Returns True when the first hunk starts.

    The ---, +++ and rename lines name the file unambiguously, so they win over
    the `diff --git` line, which cannot tell where a name containing ` b/` ends.
    """
    if raw == "+++ /dev/null":
        current.deleted = True
        current.path = old[0] if old else current.path
    elif raw.startswith("--- ") and raw != "--- /dev/null":
        old[:] = [_named(raw)]
    elif raw.startswith(("+++ ", "rename to ")):
        current.path = _named(raw)
    elif raw.startswith("rename from "):
        current.old_path = unquote(raw[len("rename from ") :])
    return raw.startswith("@@")


_BINARY = re.compile(r"^Binary files .* and (.*) differ$")
# Bytes of a binary file read for the secret scan: enough for any config or key
# file, and a bound on the time spent on a large image or archive.
RAW_LIMIT = 5_000_000
# git calls a file binary when a NUL byte appears in its first 8000 bytes.
_SNIFF = 8000


def raw_lines(data: bytes) -> list[tuple[int, str]]:
    """Lines of a file that is not plain UTF-8 text, decoded as far as possible.

    NUL bytes are dropped, which turns unmarked UTF-16 and a source file with a stray
    NUL back into text. A file with a UTF-16 byte-order mark is read that way as well,
    before the other reading: the mark is only a claim, and plain ASCII behind one
    would be noise if it were believed. A line number can therefore appear twice.
    """
    readings = [data.replace(b"\0", b"").decode("utf-8", errors="replace")]
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        readings.insert(0, data.decode("utf-16", errors="replace"))
    return [
        (i, line) for text in readings for i, line in enumerate(text.split("\n"), start=1) if line
    ]


def mostly_text(lines: list[tuple[int, str]]) -> bool:
    """True when under 1% of the characters are undecodable or control characters."""
    total = sum(len(text) for _, text in lines)
    odd = sum(
        1 for _, text in lines for c in text if c == "\ufffd" or (c < " " and c not in "\t\r")
    )
    return odd * 100 < total


def _reads_as_text(data: bytes) -> bool:
    """True when a file with a NUL byte is text all the same: a stray NUL in source,
    or UTF-16. Judged on the reading the checks would get, with the NUL bytes dropped."""
    data = data[:RAW_LIMIT].removeprefix(b"\xff\xfe").removeprefix(b"\xfe\xff")  # UTF-16 marks
    text = data.replace(b"\0", b"").decode("utf-8", errors="replace")
    return mostly_text(list(enumerate(text.split("\n"))))


def _drop_nul(change: FileChange) -> None:
    """Drop the NUL bytes from a file read as text though git calls it binary, and note
    where to report it: its first added line holding one, else its first added line."""
    holding = [n for n, text in change.added if "\0" in text] or [n for n, _ in change.added]
    change.nul = holding[0] if holding else 1
    change.added = [(n, text.replace("\0", "")) for n, text in change.added]
    change.removed = [text.replace("\0", "") for text in change.removed]


def _blob(root: Path, spec: str, limit: int | None = None) -> bytes:
    """A blob such as ``:path`` (staged) or ``HEAD:path``: one byte past RAW_LIMIT at
    most, which is enough to tell that the file is longer than the limit."""
    try:
        with subprocess.Popen(
            command("cat-file", "blob", spec),
            cwd=root,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as proc:
            size = RAW_LIMIT + 1 if limit is None else limit
            data = proc.stdout.read(size) if proc.stdout else b""
            proc.kill()
    except OSError:
        return b""
    return data


def fill_raw(root: Path, changes: list[FileChange], source: str) -> list[FileChange]:
    """Read the files git reported as binary, so the secret scan still sees them.

    ``source`` says where the new content is: "worktree", "index", or a commit.
    """
    for change in changes:
        if not change.binary or change.deleted or change.raw:
            continue
        _set_raw(change, _content(root, change.path, source))
    return changes


def _content(root: Path, path: str, source: str, limit: int | None = None) -> bytes:
    """A file's new content (one byte past RAW_LIMIT at most), from ``source``."""
    if source == "worktree":
        try:
            with (root / path).open("rb") as handle:
                return handle.read(RAW_LIMIT + 1 if limit is None else limit)
        except OSError:
            return b""
    return _blob(root, f"{'' if source == 'index' else source}:{path}", limit)


def _marked(root: Path, commit: str, paths: list[str]) -> set[str]:
    """The paths that the git attributes committed at ``commit`` mark not to diff
    (``binary``, ``-diff``). Read through a throwaway index, which any git can do."""
    if not commit or not paths:
        return set()
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, **_REAL_OBJECTS, "GIT_INDEX_FILE": str(Path(tmp) / "index")}

        def git(*args: str, data: str = "") -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                command(*args), cwd=root, env=env, input=data, capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=_TIMEOUT,
            )  # fmt: skip

        if git("read-tree", commit).returncode != 0:
            # Unknown is not "no attributes": that would read every hidden file as text.
            raise GitError(f"git read-tree {commit} failed, so its git attributes are unread")
        out = git("check-attr", "--cached", "--stdin", "-z", "diff", data="\0".join(paths)).stdout
    fields = out.split("\0")
    return {fields[i] for i in range(0, len(fields) - 2, 3) if fields[i + 2] == "unset"}


def _unhide(
    root: Path, changes: list[FileChange], diff: list[str], source: str, trusted: str
) -> list[FileChange]:
    """Diff again, as text, the files git called binary though they are text, so a
    change cannot hide its own lines: a git attribute (``binary``, ``-diff``) the change
    itself brings said so, or a NUL byte is in the first 8000 bytes of a file that still
    reads as text. Attributes already committed at ``trusted`` (the base, or HEAD for a
    commit) are the project's policy, like its config, and still apply.

    ``diff`` is the git command that produced ``changes``. Real binary data stays
    binary, and keeps what was read of it for the secret scan.
    """
    hidden = [c.path for c in changes if c.binary and not c.deleted]
    kept = _marked(root, trusted, hidden)
    result = []
    for change in changes:
        if change.path not in hidden or change.path in kept:
            result.append(change)
            continue
        data = _content(root, change.path, source)
        nul = b"\0" in data[:_SNIFF]
        if nul and not _reads_as_text(data):
            _set_raw(change, data)
            _set_unknown(change, data, root / change.path if source == "worktree" else None)
            result.append(change)
            continue
        # Literal: a file name such as ":(glob)*" must not be read as a pattern.
        redone = parse_diff(run(root, "--literal-pathspecs", *diff, "--text", "--", change.path))
        for again in redone if nul else []:
            _drop_nul(again)
            # The secret scan read all of such a file before, so it keeps the other lines.
            new = {number for number, _ in again.added}
            again.raw = [line for line in raw_lines(data[:RAW_LIMIT]) if line[0] not in new]
        result.extend(redone or [change])
    return result


# Settings from outside the repository that change what a diff prints.
_DIFF_VARIABLES = ("GIT_EXTERNAL_DIFF", "GIT_DIFF_OPTS")
# What a commit stores, not what refs/replace/ says to show in its place.
_REAL_OBJECTS = {"GIT_NO_REPLACE_OBJECTS": "1"}
_RAW_ENTRY = re.compile(r"^:(\d{6}) (\d{6}) ([0-9a-f]{40,64}) ([0-9a-f]{40,64}) ([A-Z])\d*$")
_GITLINK = "160000"


@dataclass(frozen=True)
class Entry:
    """One changed path in git's raw inventory: what it was and what it becomes."""

    status: str
    path: str
    old_mode: str
    new_mode: str
    old_id: str
    new_id: str
    old_path: str = ""


def _plumb(root: Path, *args: str) -> bytes:
    """Output of a git command the inventory depends on. Any failure is an error, never
    empty output. GIT_INDEX_FILE stays: `git commit <path>` commits a temporary index."""
    env = {name: value for name, value in os.environ.items() if name not in _DIFF_VARIABLES}
    env.update(_REAL_OBJECTS)
    try:
        proc = subprocess.run(
            command(*args), cwd=root, env=env, capture_output=True, timeout=_TIMEOUT
        )
    except subprocess.TimeoutExpired:
        raise GitError(f"git {args[0]} timed out after {_TIMEOUT}s") from None
    if proc.returncode != 0:
        said = proc.stderr.decode("utf-8", "replace").strip().splitlines()[:1]
        failed = f"git {args[0]} failed with exit code {proc.returncode}"
        raise GitError(": ".join([failed, *said]))
    return proc.stdout


def tree_entry(root: Path, ref: str, path: str) -> tuple[str, str] | None:
    """(mode, object id) of ``path`` in the commit ``ref``, or None if it is not there.
    Any git failure is an error, so "not there" is never a guess."""
    out = _plumb(root, "ls-tree", "-z", "--full-tree", ref, "--", path).decode("utf-8", "replace")
    if not out:
        return None
    mode, _, ident = out.partition("\t")[0].split(" ")
    return mode, ident


def read_blob(root: Path, ident: str) -> bytes:
    return _plumb(root, "cat-file", "blob", ident)


def merge_base(root: Path, base: str, head: str) -> str:
    return _plumb(root, "merge-base", base, head).decode().strip()


def inventory(root: Path, mode: str, base: str | None = None) -> list[Entry]:
    """Every path a commit ("staged") or a branch ("base") changes, from git's plumbing:
    every status, with both object ids. Nothing here depends on how a diff is printed."""
    if mode == "staged":
        args = ["diff-index", "--cached", "--ita-invisible-in-index", head(root) or EMPTY_TREE]
    else:
        start = merge_base(root, str(base), "HEAD")
        args = ["diff-tree", "-r", start, "HEAD"]
    fields = _plumb(root, *args, "--raw", "-z", "--no-abbrev", "-M").decode("utf-8", "replace")
    names = iter(fields.split("\0")[:-1])
    entries = []
    for meta in names:
        match = _RAW_ENTRY.match(meta)
        paths = [next(names, ""), *([next(names, "")] if match and match[5] in "RC" else [])]
        if match is None or "" in paths:
            raise GitError(f"git {args[0]} printed an entry that cannot be read")
        old_mode, new_mode, old_id, new_id, status = match.groups()
        old_path = paths[0] if len(paths) == 2 else ""
        entries.append(Entry(status, paths[-1], old_mode, new_mode, old_id, new_id, old_path))
    return entries


def _numbered(data: bytes) -> list[tuple[int, str]]:
    """A blob's lines as a diff against nothing would give them."""
    lines = data.decode("utf-8", errors="replace").split("\n")
    return list(enumerate(lines[:-1] if lines[-1] == "" else lines, start=1))


def _inspect(root: Path, entry: Entry, marked: set[str]) -> FileChange:
    """The lines ``entry`` changes, read from the two objects it names."""
    change = FileChange(entry.path, deleted=entry.status == "D", old_path=entry.old_path)
    if entry.status not in "ACDMRT":
        change.unchecked = f"unknown-git-status: git reports status {entry.status}"
        return change
    if entry.old_id == entry.new_id:  # a mode change or a plain rename adds no content
        return change
    sides = [(entry.old_mode, entry.old_id), (entry.new_mode, entry.new_id)]
    # A submodule's commit is not in this repository: its line reads as git prints it.
    links = [[(1, f"Subproject commit {i}")] if m == _GITLINK else None for m, i in sides]
    old, new = (
        b"" if link or not int(mode) else _plumb(root, "cat-file", "blob", ident)
        for link, (mode, ident) in zip(links, sides, strict=True)
    )
    nul = b"\0" in new[:_SNIFF]
    gone_binary = change.deleted and b"\0" in old[:_SNIFF]
    if entry.path in marked or gone_binary or (nul and not _reads_as_text(new)):
        change.binary = True
        if not change.deleted:
            _set_raw(change, new)
            if entry.path not in marked:
                _set_unknown(change, new)
        return change
    if any(links) or "000000" in (entry.old_mode, entry.new_mode):
        change.added = links[1] or _numbered(new)
        change.removed = [text for _, text in links[0] or _numbered(old)]
    elif old != new:
        pinned = ("--no-color", "-U0", "--inter-hunk-context=0", "--text", "--src-prefix=a/")
        patch = _plumb(root, "diff", *pinned, "--dst-prefix=b/", entry.old_id, entry.new_id, "--")
        parsed = parse_diff(patch.decode("utf-8", errors="replace"))
        if len(parsed) != 1:
            raise GitError("git diff printed a patch that cannot be read")
        change.added, change.removed = parsed[0].added, parsed[0].removed
    # As universal newlines read a CRLF file before; a lone carriage return now stays.
    change.added = [(n, text.removesuffix("\r")) for n, text in change.added]
    change.removed = [text.removesuffix("\r") for text in change.removed]
    if nul:
        _drop_nul(change)
        new_lines = {number for number, _ in change.added}
        change.raw = [line for line in raw_lines(new[:RAW_LIMIT]) if line[0] not in new_lines]
    return change


def _collect_objects(root: Path, mode: str, base: str | None) -> list[FileChange]:
    """Staged and base modes: each inventoried path is inspected from its objects, or
    comes back ``unchecked`` with the reason. It is never dropped and never read as empty."""
    try:
        entries = inventory(root, mode, base)
        trusted = base if mode == "base" else head(root)
        marked = _marked(root, trusted or "", [e.path for e in entries if e.status != "D"])
    except (GitError, subprocess.TimeoutExpired) as exc:
        return [FileChange("", unchecked=f"git-failed: {exc}")]
    changes = []
    for entry in entries:
        try:
            changes.append(_inspect(root, entry, marked))
        except GitError as exc:
            changes.append(FileChange(entry.path, unchecked=f"unreadable-object: {exc}"))
    return changes


def old_raw(root: Path, mode: str, base: str | None, change: FileChange) -> list[tuple[int, str]]:
    """The lines a binary file had before the change, read as ``raw`` is; none if new."""
    if mode == "all":
        return []
    start = run(root, "merge-base", base, "HEAD", check=False).strip() if base else head(root)
    return raw_lines(_blob(root, f"{start}:{change.old_path or change.path}")) if start else []


def _set_raw(change: FileChange, data: bytes) -> None:
    change.binary = True
    change.truncated = len(data) > RAW_LIMIT
    change.raw = raw_lines(data[:RAW_LIMIT])


def _set_unknown(change: FileChange, data: bytes, file: Path | None = None) -> None:
    """Note a binary file in no known format. ``data`` is its content, or the start of
    the content of ``file``: the hash covers all of it, however long."""
    if formats.known(change.path, data):
        return
    digest = hashlib.sha256(data)
    if file is not None and len(data) > RAW_LIMIT:
        with contextlib.suppress(OSError), file.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256")
    change.unknown = digest.hexdigest()


def parse_diff(diff: str) -> list[FileChange]:
    """Parse a unified diff (ideally -U0) into per-file added and removed lines."""
    changes: list[FileChange] = []
    current: FileChange | None = None
    in_header, line_no, old = False, 0, []
    # Split on newlines only: splitlines() also breaks on form feeds and other
    # separators inside a line, which would drop the rest of an added line.
    for raw in diff.split("\n"):
        if raw.startswith("diff --git "):
            # A header we cannot read must not let its lines join the previous file.
            current = FileChange(path=_header_path(raw) or "(unreadable file name)")
            changes.append(current)
            in_header, old = True, []
            continue
        if current is None:
            continue
        if in_header and (binary := _BINARY.match(raw)) is not None:
            current.binary = True
            current.deleted = binary.group(1) == "/dev/null"
            continue
        if in_header and not _header_line(raw, current, old):
            continue
        in_header = False
        if (m := _HUNK.match(raw)) is not None:
            line_no = int(m.group(2))
        elif raw.startswith("+"):
            current.added.append((line_no, raw[1:]))
            line_no += 1
        elif raw.startswith("-"):
            current.removed.append(raw[1:])
    return changes


def _untracked(root: Path) -> list[FileChange]:
    names = ls_files(root, "--others", "--exclude-standard")
    changes = [_whole_file(root, rel) for rel in names]
    kept = _marked(root, head(root), [c.path for c in changes if c.unknown])
    for change in changes:
        # A link is not the file it names: git stores its target's name, which is text.
        if change.path in kept or (root / change.path).is_symlink():
            change.unknown = ""
    return changes


def ls_files(root: Path, *args: str) -> list[str]:
    """File names exactly as stored, however unusual: -z output is never quoted."""
    return [name for name in run(root, "ls-files", "-z", *args, check=False).split("\0") if name]


def _whole_file(root: Path, rel: str) -> FileChange:
    change = FileChange(path=rel)
    try:
        data = (root / rel).read_bytes()
    except OSError:
        return change
    nul = b"\0" in data[:_SNIFF] and _reads_as_text(data)
    binary = b"\0" in data[:_SNIFF] and not nul
    try:
        # Valid UTF-8 goes through every check, a stray NUL byte or not, as it always has.
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        if binary:
            _set_raw(change, data)
            _set_unknown(change, data)
            return change
        # One byte that is not UTF-8 (a Latin-1 accent, say) must not hide the whole file.
        text = data.decode("utf-8", errors="replace")
    change.added = [(i, line) for i, line in enumerate(text.split("\n"), start=1) if line]
    if nul:  # git would call it binary: the same reading, and report, as a tracked file
        _drop_nul(change)
    return change


def collect(root: Path, mode: str, base: str | None = None) -> list[FileChange]:
    """Return file changes for a mode: staged, worktree, base or all."""
    if not is_repo(root):
        raise GitError("this folder is not a git repository yet; run `clerk init --init-git`")
    # --no-textconv: a diff driver must not rewrite the lines the checks read.
    diff_args = ["-c", "core.quotePath=false", "diff", "--no-color", "--no-ext-diff",
                 "--no-textconv", "-U0", "--diff-filter=ACMRD"]  # fmt: skip

    def _diff(source: str, trusted: str, *spec: str) -> list[FileChange]:
        command = [*diff_args, *spec]
        changes = _unhide(root, parse_diff(run(root, *command)), command, source, trusted)
        return fill_raw(root, changes, source)

    if mode == "worktree":
        return _diff("worktree", head(root), head(root) or EMPTY_TREE) + _untracked(root)
    if mode == "base" and not base:
        raise GitError("--base needs a ref, for example origin/main")
    if mode in ("staged", "base"):
        return _collect_objects(root, mode, base)
    if mode == "all":
        # Not ls_files, which reads a git failure as no files: an audit of nothing passes.
        names = run(root, "ls-files", "-z").split("\0")
        return [_whole_file(root, rel) for rel in names if rel]
    raise GitError(f"unknown mode: {mode}")


@contextlib.contextmanager
def temp_worktree(root: Path, ref: str, prefix: str) -> Iterator[Path]:
    """A throwaway detached worktree at ``ref``, always removed afterwards.

    Inside a git hook, the variables git sets name the repository being pushed. While
    the copy is in use they are removed, so that the clerk's own git commands and the
    project's commands act on the copy they run in, not on that repository.
    """
    work = Path(tempfile.mkdtemp(prefix=prefix))
    try:
        run(root, "worktree", "add", "-q", "--detach", str(work), ref)
        with _hook_variables_removed():
            yield work
    finally:
        run(root, "worktree", "remove", "--force", str(work), check=False)
        shutil.rmtree(work, ignore_errors=True)
        run(root, "worktree", "prune", check=False)
