"""Collect the set of changes to check from git."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

from clerk_of_works import formats

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
_HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


_Item = TypeVar("_Item")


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
    # What git's inventory says of the file: its modes and object ids, before and after.
    # For a file git does not track the ids are "". None in an audit, which has no change.
    entry: Entry | None = field(default=None, compare=False, repr=False)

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


@contextlib.contextmanager
def _environment(**values: str) -> Iterator[None]:
    """Set variables in this process, and put back what was there afterwards."""
    saved = {name: os.environ[name] for name in values if name in os.environ}
    os.environ.update(values)
    try:
        yield
    finally:
        for name in values:
            os.environ.pop(name, None)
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


# For the commands that only read a change. Git runs a post-index-change hook, and with
# core.splitIndex writes a file beside the real index, for any index it writes, a
# throwaway one included. core.safecrlf would refuse a file over its line endings.
_ONLY_READ = ("-c", "core.hooksPath=/dev/null", "-c", "core.splitIndex=false",
              "-c", "core.safecrlf=false")  # fmt: skip


def _reading(*args: str) -> list[str]:
    """``command`` for a git command that must leave no trace in the repository."""
    program, *words = command(*args)
    return [program, *_ONLY_READ, *words]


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


def _has_git_entry(root: Path) -> bool:
    """True when a repository's ``.git`` is here or above, as a file or a folder with a
    HEAD: git should find it, so if it does not, something is wrong with it."""
    entries = [folder / ".git" for folder in (root, *root.parents)]
    return any(os.path.isfile(e) or os.path.lexists(e / "HEAD") for e in entries)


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


def _unborn(root: Path) -> bool:
    """True when HEAD names a branch with no commit yet. Git only warns about a branch it
    cannot read, so anything it says means this is not known."""
    code, ref, _ = _exec(root, "symbolic-ref", "-q", "HEAD")
    listed, found, said = _exec(root, "for-each-ref", ref.strip())
    return code == 0 and listed == 0 and not found and not said


def _reflog(root: Path, *args: str) -> list[tuple[float, str, str]]:
    """HEAD reflog entries, newest first, as (unix time, sha, action). Empty on a
    branch with no commit yet, where git has no log; any other failure is an error."""
    try:
        out = run(root, "reflog", "--format=%gd %H %gs", "--date=unix", *args, "HEAD")
    except GitError:
        if not _unborn(root):
            raise
        return []
    entries = []
    for line in out.splitlines():
        m = _REFLOG_TS.search(line)
        parts = line[m.end() :].split(" ", 2) if m else []
        if len(parts) == 3:
            entries.append((float(m.group(1)), parts[1], parts[2]))
    return entries


def reflog_anchor(root: Path) -> str:
    """Identity of the newest HEAD reflog entry: its time, SHA and action together."""
    try:
        newest = _reflog(root, "-1")
    except GitError:
        return NO_REFLOG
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


def _blob(root: Path, spec: str) -> bytes:
    """A blob such as ``HEAD:path``: one byte past RAW_LIMIT at most, which is enough to
    tell that the file is longer than the limit. The real one, whatever refs/replace says."""
    try:
        with subprocess.Popen(
            command("cat-file", "blob", spec),
            cwd=root,
            env={**os.environ, **_REAL_OBJECTS},
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as proc:
            data = proc.stdout.read(RAW_LIMIT + 1) if proc.stdout else b""
            proc.kill()
    except OSError:
        return b""
    return data


def _marked(root: Path, commit: str, paths: list[str]) -> set[str]:
    """The paths that the git attributes committed at ``commit`` mark not to diff
    (``binary``, ``-diff``). Read through a throwaway index, which any git can do."""
    if not commit or not paths:
        return set()
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, **_REAL_OBJECTS, "GIT_INDEX_FILE": str(Path(tmp) / "index")}

        def git(*args: str, data: str = "") -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                _reading(*args), cwd=root, env=env, input=data, capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=_TIMEOUT,
            )  # fmt: skip

        if git("read-tree", commit).returncode != 0:
            # Unknown is not "no attributes": that would read every hidden file as text.
            raise GitError(f"git read-tree {commit} failed, so its git attributes are unread")
        out = git("check-attr", "--cached", "--stdin", "-z", "diff", data="\0".join(paths)).stdout
    fields = out.split("\0")
    return {fields[i] for i in range(0, len(fields) - 2, 3) if fields[i + 2] == "unset"}


# Settings from outside the repository that change what a diff prints.
_DIFF_VARIABLES = ("GIT_EXTERNAL_DIFF", "GIT_DIFF_OPTS")
# What a commit stores, not what refs/replace/ says to show in its place.
_REAL_OBJECTS = {"GIT_NO_REPLACE_OBJECTS": "1"}
_RAW_ENTRY = re.compile(r"^:(\d{6}) (\d{6}) ([0-9a-f]{40,64}) ([0-9a-f]{40,64}) ([A-Z])\d*$")
_LINK = "120000"
_GITLINK = "160000"
_NOTHING = "000000"  # the mode of a side that is not there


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

    @property
    def added(self) -> bool:
        return self.old_mode == _NOTHING

    @property
    def tracked(self) -> bool:
        return bool(self.new_id)

    @property
    def was_link(self) -> bool:
        """It was a link or a submodule, which can supply a whole folder."""
        return self.old_mode in (_LINK, _GITLINK)

    @property
    def is_link(self) -> bool:
        return self.new_mode in (_LINK, _GITLINK)


class GitTimeout(GitError):
    pass


def _plumb(root: Path, *args: str, data: bytes | None = None, highest: int = 0) -> bytes:
    """Output of a git command the inventory depends on. Any failure is an error, never
    empty output: an exit code over ``highest``, as some commands answer with a 1.
    GIT_INDEX_FILE stays: `git commit <path>` commits a temporary index."""
    env = {name: value for name, value in os.environ.items() if name not in _DIFF_VARIABLES}
    # Optional locks: looking into a submodule must not refresh the index it has.
    env.update(_REAL_OBJECTS, GIT_OPTIONAL_LOCKS="0")
    try:
        proc = subprocess.run(
            _reading(*args), cwd=root, env=env, input=data, capture_output=True, timeout=_TIMEOUT
        )
    except subprocess.TimeoutExpired:
        raise GitTimeout(f"git {args[0]} timed out after {_TIMEOUT}s") from None
    if not 0 <= proc.returncode <= highest:
        lines = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        # A filter's own output comes first; what git says about it is the reason.
        said = [line for line in lines if line.startswith(("fatal:", "error:"))] or lines
        failed = f"git {args[0]} failed with exit code {proc.returncode}"
        raise GitError(": ".join([failed, *said[:1]]))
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


def _empty_tree(root: Path) -> str:
    """The id of a folder with nothing in it, which a SHA-256 repository names its own way."""
    return _plumb(root, "hash-object", "-t", "tree", "--stdin", data=b"").decode().strip()


def _renames(root: Path) -> str:
    """Follow renames as ``git diff`` does here. A person who turned them off is shown the
    file under its new name in full, with what that reports."""
    _, wanted = run_with_code(root, "config", "--type=bool", "--get", "diff.renames")
    return "--no-renames" if wanted.strip() == "false" else "-M"


# A branch's own .gitmodules can tell git to leave a submodule out of what it lists.
_ALL_SUBMODULES = "--ignore-submodules=none"


def _comparison(root: Path, mode: str, base: str | None) -> list[str]:
    """The git command that lists what a commit ("staged"), the working folder
    ("worktree", see ``_all_staged``) or a branch ("base") changes."""
    if mode == "base":
        fork = merge_base(root, str(base), "HEAD")
        return ["diff-tree", "-r", "-M", _ALL_SUBMODULES, fork, "HEAD"]
    start = head(root) or _empty_tree(root)
    renames = _renames(root) if mode == "worktree" else "-M"
    return ["diff-index", "--cached", "--ita-invisible-in-index", _ALL_SUBMODULES, renames, start]


def inventory(root: Path, args: list[str]) -> list[Entry]:
    """Every path that ``args``, a git plumbing command, lists as changed: every status,
    with both object ids. Nothing here depends on how a diff is printed."""
    fields = _plumb(root, *args, "--raw", "-z", "--no-abbrev").decode("utf-8", "replace")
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


# How much is asked of git at once: enough that starting it stops counting, and a bound on
# what is held in memory. A file over the size is a group of its own.
GROUP_FILES = 500
GROUP_BYTES = 32_000_000
# Comparing in one go starts this many processes, so no more pairs than this go one by one.
_FEW_PAIRS = 4

_FOUND = re.compile(rb"([0-9a-f]{40,64}) blob (\d+)")


def _find(root: Path, names: Iterable[str]) -> dict[str, tuple[str, int] | None]:
    """The id and size of each blob, asked for by id or as ``commit:path``: None if git has
    nothing there. A name it was not asked about, or gave another answer to, is left out."""
    # Git reads a name a line, and drops a carriage return at its end.
    asked = [n for n in dict.fromkeys(names) if "\n" not in n and not n.endswith("\r")]
    data = "".join(f"{name}\n" for name in asked).encode("utf-8")
    try:
        said = _plumb(root, "cat-file", "--batch-check", "--buffer", data=data).split(b"\n")[:-1]
    except GitError:
        return {}
    if len(said) != len(asked):
        return {}
    found: dict[str, tuple[str, int] | None] = {}
    for name, line in zip(asked, said, strict=True):
        if blob := _FOUND.fullmatch(line):
            found[name] = (blob[1].decode(), int(blob[2]))
        elif line.endswith(b" missing"):
            found[name] = None
    return found


def _blobs(root: Path, found: Iterable[tuple[str, int] | None]) -> dict[str, bytes]:
    """The contents of these blobs by id, read in one go. One that git cannot read ends the
    batch, and then none is given: whoever needs a blob that is not here reads it alone.
    So is a file too large for a group, as a batch holds everything in memory twice."""
    wanted = dict(blob for blob in found if blob)
    if len(wanted) < 2 or sum(wanted.values()) > GROUP_BYTES:
        return {}
    data = "".join(f"{ident}\n" for ident in wanted).encode()
    try:
        out = _plumb(root, "cat-file", "--batch", "--buffer", data=data)
    except GitError:
        return {}
    blobs, at = {}, 0
    for ident, size in wanted.items():
        header = f"{ident} blob {size}\n".encode()
        start, end = at + len(header), at + len(header) + size
        if out[at:start] != header or out[end : end + 1] != b"\n":
            return {}
        blobs[ident], at = out[start:end], end + 1
    return blobs


def _groups(items: Iterable[_Item], size: Callable[[_Item], int]) -> Iterator[list[_Item]]:
    """``items`` in order, in groups within GROUP_FILES and GROUP_BYTES."""
    group: list[_Item] = []
    held = 0
    for item in items:
        if group and (len(group) == GROUP_FILES or held + size(item) > GROUP_BYTES):
            yield group
            group, held = [], 0
        group.append(item)
        held += size(item)
    if group:
        yield group


@contextlib.contextmanager
def _borrowed_objects(objects: Path) -> Iterator[Path]:
    """A throwaway folder. While in use, new objects go to a store in it that borrows from
    ``objects``, so the repository does not change."""
    folder = tempfile.TemporaryDirectory(prefix="clerk-index-")
    try:
        with folder as tmp:
            store = Path(tmp, "objects")
            (store / "info").mkdir(parents=True)
            # A file, as GIT_ALTERNATE_OBJECT_DIRECTORIES would split a path at a ":".
            (store / "info" / "alternates").write_bytes(
                os.fsencode(objects.resolve().as_posix()) + b"\n"
            )
            with _environment(GIT_OBJECT_DIRECTORY=store.as_posix()):
                yield Path(tmp)
    finally:  # Ctrl+C can stop the removal halfway, and Python does not take it up again
        shutil.rmtree(folder.name, ignore_errors=True)


_Pair = tuple[str, str]
# Without colour or context, under names no setting changes, and as text whatever git thinks.
_PINNED = ("--no-color", "-U0", "--inter-hunk-context=0", "--text", "--src-prefix=a/",
           "--dst-prefix=b/")  # fmt: skip


def _compare_all(root: Path, pairs: list[_Pair]) -> dict[int, FileChange]:
    """The comparison of each pair of blobs, by its place in ``pairs``, from one ``git diff``
    of two throwaway trees that hold the old and the new ones. Any that is not here is to
    be compared alone (see ``_compare``), so a failure costs time and nothing else."""
    if len(pairs) <= _FEW_PAIRS:
        return {}
    # A driver goes by file name, and for a lone blob that is its id. Two of its settings
    # count here: the algorithm, and the pattern for headings, which stops git if it is bad.
    code, _ = run_with_code(root, "config", "--get-regexp", r"^diff\..*\.(algorithm|x?funcname)$")
    if code != 1:  # 1 says that there is none
        return {}
    names = [f"{at:06}" for at in range(len(pairs))]
    trees = (
        "".join(f"100644 blob {pair[side]}\t{n}\n" for n, pair in zip(names, pairs, strict=True))
        for side in (0, 1)
    )
    try:
        out = _plumb(root, "rev-parse", "--git-path", "objects")
        with _borrowed_objects(root / os.fsdecode(out).removesuffix("\n")):
            data = "\n".join(trees).encode()
            made = _plumb(root, "mktree", "--missing", "--batch", data=data).decode().split()
            if len(made) != 2:  # git compares one tree with the working folder
                return {}
            patch = _plumb(root, "diff", *_PINNED, "--no-renames", *made, "--")
    except (GitError, OSError):
        return {}
    # By name: diff.orderFile can change the order.
    return {int(c.path): c for c in parse_diff(patch.decode("utf-8", errors="replace"))}


def _compare(root: Path, pair: _Pair) -> FileChange:
    patch = _plumb(root, "diff", *_PINNED, *pair, "--")
    parsed = parse_diff(patch.decode("utf-8", errors="replace"))
    if len(parsed) != 1:
        raise GitError("git diff printed a patch that cannot be read")
    return parsed[0]


Hunk = tuple[int, int, int, int]
_HUNK_SIZES = re.compile(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)


def hunks(root: Path, old: Path, new: Path) -> list[Hunk]:
    """Where two files differ, whatever git thinks they hold: (first old line, how many,
    first new line, how many). With none on a side, its line is the one before the gap.
    Line ends do not count: a working folder can have others than git stores."""
    if not (old.is_file() and new.is_file()):  # git answers 1 then, as for a difference
        raise GitError("a file to compare is not there")
    same = ("--no-index", "--ignore-cr-at-eol")
    out = _plumb(root, "diff", *_PINNED, *same, "--", str(old), str(new), highest=1)
    found = _HUNK_SIZES.findall(out)
    return [(int(a), int(b or 1), int(c), int(d or 1)) for a, b, c, d in found]


def _object_ids(entry: Entry) -> list[str]:
    """The blobs to read for ``entry``: none for a side that is not there, or a submodule."""
    if entry.status not in "ACDMRT" or entry.old_id == entry.new_id:
        return []
    sides = ((entry.old_mode, entry.old_id), (entry.new_mode, entry.new_id))
    return [ident for mode, ident in sides if int(mode) and mode != _GITLINK]


class _Group:
    """What git says about some changed files, asked for all of them at once. What it does
    not say that way is asked again for the one file, so a failure is that file's alone."""

    def __init__(self, root: Path, entries: list[Entry], blobs: dict[str, bytes]) -> None:
        self.root = root
        self._paths = [entry.path for entry in entries]
        self._blobs = blobs
        self._attributes: dict[str, str] | None = None
        self._drivers: dict[str, bool] = {}

    def blob(self, ident: str) -> bytes:
        data = self._blobs.get(ident)
        return read_blob(self.root, ident) if data is None else data

    def _attribute(self, path: str) -> str:
        """The ``diff`` attribute of ``path``. Few changes need one, so the first asks."""
        if self._attributes is None:
            data = "\0".join(self._paths).encode("utf-8")
            try:
                out = _plumb(self.root, "check-attr", "--stdin", "-z", "diff", data=data)
            except GitError:
                out = b""
            fields = out.decode("utf-8", "replace").split("\0")
            self._attributes = dict(zip(fields[:-1:3], fields[2::3], strict=False))
        if path not in self._attributes:
            out = _plumb(self.root, "check-attr", "-z", "diff", "--", path)
            self._attributes[path] = out.decode("utf-8", "replace").split("\0")[2]
        return self._attributes[path]

    def shown_now(self, path: str, data: bool) -> bool:
        """True when git shows this file's lines by the attributes in force now, which a
        change may bring: they can have more read than the trusted ones do, never less.
        ``data`` says that the file holds binary data, which git shows only when told to."""
        value = self._attribute(path)
        if not data:
            return value != "unset"
        if value in ("set", "unset", "unspecified"):
            return value == "set"
        if value not in self._drivers:
            setting = ("--type=bool", "--get", f"diff.{value}.binary")
            code, binary = run_with_code(self.root, "config", *setting)
            if code is None:  # no answer in time says nothing about the next file
                return False
            self._drivers[value] = binary.strip() == "false"
        return self._drivers[value]


@dataclass
class _Reading:
    """A change on its way: ``pair`` is still to be compared, and with ``text`` its lines
    are still to be tidied (see ``_tidy``)."""

    change: FileChange
    pair: _Pair | None = None
    text: bool = False
    new: bytes = b""
    data: bool = False


def _inspect(group: _Group, entry: Entry, marked: set[str]) -> _Reading:
    """What ``entry`` changes, read from the two objects it names."""
    gone = entry.status == "D"
    change = FileChange(entry.path, deleted=gone, old_path=entry.old_path, entry=entry)
    if entry.status not in "ACDMRT":
        change.unchecked = f"unknown-git-status: git reports status {entry.status}"
        return _Reading(change)
    if entry.old_id == entry.new_id:  # a mode change or a plain rename adds no content
        return _Reading(change)
    sides = [(entry.old_mode, entry.old_id), (entry.new_mode, entry.new_id)]
    # A submodule's commit is not in this repository: its line reads as git prints it.
    links = [[(1, f"Subproject commit {i}")] if m == _GITLINK else None for m, i in sides]
    old, new = (
        b"" if link or not int(mode) else group.blob(ident)
        for link, (mode, ident) in zip(links, sides, strict=True)
    )
    nul = b"\0" in new[:_SNIFF]
    data = b"\0" in old[:_SNIFF] if change.deleted else nul and not _reads_as_text(new)
    hidden = entry.path in marked and not change.deleted
    if data and nul and not hidden:
        # Also when git is told to show it: a change can bring the attribute that says so.
        _set_unknown(change, new)
    if (hidden or data) and not group.shown_now(entry.path, data):
        _set_raw(change, new)
        return _Reading(change)
    reading = _Reading(change, text=True, new=new, data=data)
    if any(links) or "000000" in (entry.old_mode, entry.new_mode):
        change.added = links[1] or _numbered(new)
        change.removed = [text for _, text in links[0] or _numbered(old)]
    elif old != new:
        reading.pair = (entry.old_id, entry.new_id)
    return reading


def _tidy(reading: _Reading) -> None:
    """Finish a change whose lines were read as text."""
    change, new = reading.change, reading.new
    # As universal newlines read a CRLF file before; a lone carriage return now stays.
    change.added = [(n, text.removesuffix("\r")) for n, text in change.added]
    change.removed = [text.removesuffix("\r") for text in change.removed]
    if b"\0" in new[:_SNIFF]:
        _drop_nul(change)
        new_lines = {number for number, _ in change.added}
        change.raw = [line for line in raw_lines(new[:RAW_LIMIT]) if line[0] not in new_lines]
        if reading.data:  # git shows it all the same, so there is no NUL to report
            change.nul = 0
            shown = set(change.added)
            change.raw = [line for line in raw_lines(new[:RAW_LIMIT]) if line not in shown]


def _read_group(group: _Group, entries: list[Entry], marked: set[str]) -> list[FileChange]:
    def unreadable(path: str, why: GitError) -> _Reading:
        return _Reading(FileChange(path, unchecked=f"unreadable-object: {why}"))

    readings = []
    for entry in entries:
        try:
            readings.append(_inspect(group, entry, marked))
        except GitError as exc:
            readings.append(unreadable(entry.path, exc))
    waiting = [at for at, reading in enumerate(readings) if reading.pair]
    pairs = [reading.pair for reading in readings if reading.pair]
    compared = _compare_all(group.root, pairs)
    for place, (at, pair) in enumerate(zip(waiting, pairs, strict=True)):
        change = readings[at].change
        try:
            lines = compared.get(place) or _compare(group.root, pair)
        except GitError as exc:
            readings[at] = unreadable(change.path, exc)
        else:
            change.added, change.removed = lines.added, lines.removed
    for reading in readings:
        if reading.text:
            _tidy(reading)
    return [reading.change for reading in readings]


def _unread(why: Exception) -> FileChange:
    first, _, _ = str(why).partition("\n")
    return FileChange("", unchecked=f"git-failed: {first}")


def _read(root: Path, args: list[str], trusted: str) -> list[FileChange]:
    """The one reader of tracked files: each path that ``args`` lists is inspected from its
    objects, or comes back ``unchecked`` with the reason. It is never dropped and never
    read as empty. The attributes committed at ``trusted`` are the project's policy."""
    entries = inventory(root, args)
    marked = _marked(root, trusted, [e.path for e in entries if e.status != "D"])
    wanted = [ident for entry in entries for ident in _object_ids(entry)]
    found = _find(root, wanted) if len(wanted) > 2 else {}

    def size(entry: Entry) -> int:
        return sum(blob[1] for ident in _object_ids(entry) if (blob := found.get(ident)))

    changes = []
    for part in _groups(entries, size):
        blobs = _blobs(root, [found.get(i) for entry in part for i in _object_ids(entry)])
        changes += _read_group(_Group(root, part, blobs), part, marked)
    return changes


def _collect_objects(root: Path, mode: str, base: str | None = None) -> list[FileChange]:
    try:
        trusted = base if mode == "base" else head(root)
        return _read(root, _comparison(root, mode, base), trusted or "")
    except (GitError, subprocess.TimeoutExpired) as exc:
        return [_unread(exc)]


def _stage(root: Path, names: list[bytes], how: str = "--add") -> dict[str, str]:
    """Put these files' content in the index in use, and say why for each that git cannot
    add. Git gives up at the first, so halve the list until the others are in."""
    if not names:
        return {}
    listed = b"".join(name + b"\0" for name in names)
    try:
        _plumb(root, "update-index", how, "--remove", "-z", "--stdin", data=listed)
    except GitTimeout:
        raise  # trying again in halves would wait as long each time
    except GitError as exc:
        if len(names) == 1:
            return {names[0].decode("utf-8", "replace"): str(exc)}
        half = len(names) // 2
        return _stage(root, names[:half], how) | _stage(root, names[half:], how)
    return {}


@contextlib.contextmanager
def _all_staged(root: Path) -> Iterator[dict[str, str]]:
    """While in use, git's index holds every tracked file as it is on disk, so the working
    folder is read as a commit of it all would be. Yields the files git could not add.

    The index is a copy, and new objects go to a folder that borrows from the real one,
    so the repository does not change. The copy keeps the index's time: git takes a file
    changed since then for changed, even when its size and time say otherwise.
    """
    out = _plumb(root, "rev-parse", "--git-path", "index", "--git-path", "objects")
    names = os.fsdecode(out).split("\n")[:-1]
    if len(names) != 2:
        raise GitError("the path of this repository has a line break in it")
    index, objects = (root / name for name in names)
    with _borrowed_objects(objects) as tmp:
        copy = tmp / "index"
        with contextlib.suppress(FileNotFoundError):  # nothing was ever added
            times = index.stat()
            shutil.copyfile(index, copy)
            os.utime(copy, ns=(times.st_atime_ns, times.st_mtime_ns))
        with _environment(GIT_INDEX_FILE=copy.as_posix()):
            try:
                listed = _plumb(root, "diff-files", _ALL_SUBMODULES, "--name-status", "-z")
                fields = listed.split(b"\0")
                changed = dict(zip(fields[1::2], fields[::2], strict=False))
                # By force: git will not look for a file in a folder that is now a link.
                gone = [name for name, status in changed.items() if status == b"D"]
                failed = _stage(root, gone, "--force-remove")
                failed |= _stage(root, [name for name in changed if name not in set(gone)])
            except GitError as exc:  # name the index a person can mend, not the copy
                raise GitError(str(exc).replace(copy.as_posix(), index.as_posix())) from None
            yield failed


def _collect_worktree(root: Path) -> list[FileChange]:
    """Uncommitted work: tracked files through the same reader as a commit, and new files,
    which git holds nothing about, from disk."""
    try:
        with _all_staged(root) as failed:
            changes = [c for c in _collect_objects(root, "worktree") if c.path not in failed]
        changes += [FileChange(p, unchecked=f"git-failed: {why}") for p, why in failed.items()]
    except (GitError, OSError) as exc:
        changes = [_unread(exc)]
    try:
        return changes + _untracked(root)
    except GitError as exc:
        return [*changes, _unread(exc)]


def collect_commit(root: Path, parent: str, sha: str, trusted: str) -> list[FileChange]:
    """What the commit ``sha`` changes compared with ``parent``."""
    try:
        args = ["diff-tree", "-r", _ALL_SUBMODULES, _renames(root), parent, sha]
        return _read(root, args, trusted)
    except (GitError, subprocess.TimeoutExpired) as exc:
        return [_unread(exc)]


def _kept(root: Path, commits: list[str], start: str) -> list[tuple[str, str]]:
    """Those of ``commits`` that are still part of the branch, each with its first parent.

    One that a rebase, `git pull --rebase` or `git am` rewrote is there as a copy, which
    the reflog names in many ways or not at all. A copy keeps its author and the time it
    was written, so it is looked for by those, among the commits made since ``start``.
    """

    def rev_list(*args: str, names: list[str]) -> list[str]:
        data = "\n".join(names).encode() + b"\n"
        return _plumb(root, "rev-list", *args, "--stdin", data=data).decode().splitlines()

    def authors(*args: str, names: list[str]) -> dict[str, str]:
        lines = rev_list("--format=%H %at %ae", *args, names=names)
        pairs = (line.split(" ", 1) for line in lines if not line.startswith("commit "))
        return {sha: author for sha, author in pairs}

    missing = set(rev_list(names=[*commits, "^HEAD"])) if commits else set()
    kept = [sha for sha in commits if sha not in missing]
    if gone := [sha for sha in commits if sha in missing]:
        rewritten = set(authors("--no-walk", names=gone).values())
        since = authors(names=["HEAD", *([f"^{start}"] if start else [])])
        kept += [sha for sha, who in since.items() if who in rewritten and sha not in kept]
    if not kept:
        return []
    lines = [line.split() for line in rev_list("--no-walk", "--parents", names=kept)]
    parents = {sha: before[0] if before else _empty_tree(root) for sha, *before in lines}
    return [(sha, parents[sha]) for sha in kept]


def collect_session(root: Path, start_ts: float, start_head: str, anchor: str) -> list[FileChange]:
    """What the commits a session made (see ``session_commits``) change, for each that is
    still part of the branch. The attributes trusted are those it started from."""
    trusted = "" if start_head == EMPTY_TREE else start_head
    changes = []
    try:
        commits = _kept(root, session_commits(root, start_ts, start_head, anchor), trusted)
        # diff-tree reads the index, which a commit does not depend on: give it none, so
        # that one git cannot read does not hide the commits.
        with (
            tempfile.TemporaryDirectory() as empty,
            _environment(GIT_INDEX_FILE=str(Path(empty, "index"))),
        ):
            for sha, parent in commits:
                changes += collect_commit(root, parent, sha, trusted)
    except (GitError, OSError) as exc:
        changes.append(_unread(exc))
    return changes


def old_marked(
    root: Path, base: str | None, changes: list[FileChange], marker: str
) -> Callable[[FileChange], list[tuple[int, str]]]:
    """Looks up the lines with ``marker`` in them that a binary file among ``changes`` had
    before, read as ``raw`` is; none if it is new. Read in groups, keeping only those lines."""
    kept: dict[str, list[tuple[int, str]]] = {}

    def lines(change: FileChange) -> list[tuple[int, str]]:
        return kept.get(change.old_path or change.path, [])

    # By name, not by the ids of the inventory: a file git no longer tracks, or tracks under
    # a name that is not UTF-8, is looked for in the same place as any other.
    names = dict.fromkeys(c.old_path or c.path for c in changes if c.binary)
    if not names:
        return lines
    try:
        start = merge_base(root, base, "HEAD") if base else head(root)
    except GitError:
        start = ""
    if not start:
        return lines
    found = _find(root, [f"{start}:{name}" for name in names])
    # Git says None where there is no such file. A name it gave no answer to is read alone.
    before = {name: found.get(f"{start}:{name}", ("", 0)) for name in names}
    there = {name: blob for name, blob in before.items() if blob}
    for part in _groups(there, lambda name: there[name][1]):
        blobs = _blobs(root, [there[name] for name in part if there[name][0]])
        for name in part:
            data = blobs.get(there[name][0])
            data = _blob(root, f"{start}:{name}") if data is None else data[: RAW_LIMIT + 1]
            kept[name] = [line for line in raw_lines(data) if marker in line[1]]
    return lines


def _set_raw(change: FileChange, data: bytes) -> None:
    change.binary = True
    change.truncated = len(data) > RAW_LIMIT
    change.raw = raw_lines(data[:RAW_LIMIT])


def _set_unknown(change: FileChange, data: bytes) -> None:
    """Note a binary file in no known format. ``data`` is its whole content."""
    if not formats.known(change.path, data):
        change.unknown = hashlib.sha256(data).hexdigest()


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
    # Not ls_files, which reads a git failure as no files.
    names = run(root, "ls-files", "-z", "--others", "--exclude-standard").split("\0")
    changes = [_whole_file(root, rel) for rel in names if rel]
    try:
        kept = _marked(root, head(root), [c.path for c in changes if c.unknown])
    except (GitError, subprocess.TimeoutExpired) as exc:  # what was read is still checked
        return [*changes, _unread(exc)]
    for change in changes:
        link = (root / change.path).is_symlink()
        # Git lists a repository inside this one as a folder, and adds it as a submodule.
        mode = _LINK if link else _GITLINK if change.path.endswith("/") else "100644"
        change.entry = Entry("A", change.path.rstrip("/"), _NOTHING, mode, "", "")
        # A link is not the file it names: git stores its target's name, which is text.
        if change.path in kept or link:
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
    """Return file changes for a mode: staged, worktree, base or all.

    An error means there is no repository to read, or a wrong call. Any other failure of
    git in the first three modes comes back as a change marked ``unchecked``."""
    if not is_repo(root):
        if mode == "worktree" and _has_git_entry(root):
            try:
                _plumb(root, "rev-parse", "--is-inside-work-tree")
            except GitError as exc:
                return [_unread(exc)]
        raise GitError("this folder is not a git repository yet; run `clerk init --init-git`")
    if mode == "worktree":
        return _collect_worktree(root)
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
