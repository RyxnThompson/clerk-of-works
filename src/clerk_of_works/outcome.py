"""What changed, whatever changed it: protected files, git's hooks and ``core.hooksPath``.

The guards in ``hooks`` read a tool call before it runs. This looks at the disk instead, and
compares it with the session's first look. It undoes nothing and does not guess who made a
change: reading git's history to decide that let real edits through (#335).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path

from clerk_of_works import git, paths, setup
from clerk_of_works.checks import files
from clerk_of_works.config import load as load_config
from clerk_of_works.findings import Finding, shown
from clerk_of_works.session import SessionState

RULE = "protected-paths"
SETTING = "core.hooksPath"
# Installed packages: the only folders whose rules files are nobody's business here. A
# protected path written out in full, such as `.venv/bin/clerk`, is watched even there.
PACKAGES = frozenset(("node_modules", ".venv", "site-packages"))
_LOCAL = ".clerk/local"
# Clerk writes the rest of that folder in ordinary work.
_WATCHED_LOCAL = (files.APPROVALS.as_posix(), f"{_LOCAL}/accepted.json")
MAX_HOLDS = 3
MAX_NAMED = 50
_WHOLE_FILE = 10_000_000  # a longer file is compared by its size and times, not its content
_LINKED_FILES = 1000  # more than this in one linked folder is not looked through
_GIT_SECONDS = 5  # an agent stops waiting for a hook, and then hears nothing
_WILD = re.compile(r"[*?\[]")
# What a look finds in a place, beside a file or a link to one. Nothing there is "".
_FOLDER, _UNREAD = "folder", "unread"
_CANNOT = "\0"  # before a path that cannot be read now, among the differences: in no name

# What uv, pip and older pips write at `_CLERK`, letter for letter (#423). An installer that
# changes its text is reported until it is added here.
_CLERK = ".venv/bin/clerk"
_UV = """\
# -*- coding: utf-8 -*-
import sys
from clerk_of_works.cli import main
if __name__ == "__main__":
    if sys.argv[0].endswith("-script.pyw"):
        sys.argv[0] = sys.argv[0][:-11]
    elif sys.argv[0].endswith(".exe"):
        sys.argv[0] = sys.argv[0][:-4]
    sys.exit(main())
"""
_PIP = """\
import sys
from clerk_of_works.cli import main
if __name__ == '__main__':
    sys.argv[0] = sys.argv[0].removesuffix('.exe')
    sys.exit(main())
"""
_OLD_PIP = r"""# -*- coding: utf-8 -*-
import re
import sys
from clerk_of_works.cli import main
if __name__ == '__main__':
    sys.argv[0] = re.sub(r'(-script\.pyw|\.exe)?$', '', sys.argv[0])
    sys.exit(main())
"""
# How such a file starts its Python: by its first line, or through a shell when the path is too
# long for one. Each works only for some paths: a first line ends the name at a space.
_SHORT = "#!{python}\n"
_UV_LONG = "#!/bin/sh\n'''exec' '{python}' \"$0\" \"$@\"\n' '''\n"
_PIP_LONG = "#!/bin/sh\n'''exec' {python} \"$0\" \"$@\"\n' '''\n"
_FIRST_LINE = 127  # bytes, with "#!" and the line end: some systems cut a longer one
_PLAIN = re.compile(r"[A-Za-z0-9_@%+=:,./-]+")
_QUOTABLE = re.compile(r"[^'\\\r\n]+")
# How a compiled program begins here. A shell may run a file that begins in another way as a script.
_ON_MACOS = (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")
_COMPILED = _ON_MACOS if sys.platform == "darwin" else (b"\x7fELF",)


@dataclass
class Look:
    root: str  # the repository that is watched, whatever repository a later event is from
    patterns: list[str]  # the protected ones at the first look: a later edit removes none
    folders: list[str] = field(default_factory=list)  # where git has looked for its hooks
    seen: dict[str, str] = field(default_factory=dict)


# --- looking -----------------------------------------------------------------


def _content(path: Path) -> str:
    """A fingerprint of the file ``path`` leads to. Never opens a pipe or a device."""
    info = path.stat()
    if stat.S_ISDIR(info.st_mode):
        return _FOLDER
    mode = "x" if os.access(path, os.X_OK) else "-"
    if not stat.S_ISREG(info.st_mode):
        return f"special:{stat.S_IFMT(info.st_mode)}"
    if info.st_size > _WHOLE_FILE:
        return f"file:{mode}:{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}"
    # Not opened when empty: under /proc such a "file" can keep its reader waiting for ever.
    return _of_bytes(path.read_bytes() if info.st_size else b"", mode)


def _of_bytes(data: bytes, mode: str = "x") -> str:
    return f"file:{mode}:{hashlib.sha256(data).hexdigest()}"


def _within(path: Path, root: Path) -> bool:
    return path.resolve().is_relative_to(root.resolve())


def _linked_folder(path: Path, root: Path) -> str:
    """The files in a folder that a link leads to, as one fingerprint: all of them when it is
    in the repository, else those directly in it."""
    deep = _within(path, root)
    inside, todo = [], [path]
    while todo:
        with os.scandir(todo.pop()) as entries:
            for entry in entries:
                inside.append(Path(entry.path))
                if deep and entry.is_dir(follow_symlinks=False):
                    todo.append(inside[-1])
        if len(inside) > _LINKED_FILES:
            raise OSError("too many files to compare")
    found = sorted((file.relative_to(path).as_posix(), fingerprint(file)) for file in inside)
    if any(there.endswith(_UNREAD) for _, there in found):
        raise OSError("a file in it cannot be read")
    return "folder:" + hashlib.sha256(repr(found).encode()).hexdigest()


def fingerprint(path: Path, root: Path | None = None, linked: bool = False) -> str:
    """What is at ``path``: "" for nothing. What cannot be read is never "nothing". With
    ``root``, a folder that a link leads to is looked through."""
    link = ""
    try:
        if path.is_symlink():
            link = f"link:{os.readlink(path)}|"
        found = _content(path)
        if found == _FOLDER and root and (link or (linked and _within(path, root))):
            found = _linked_folder(path, root)
        return link + found
    except (FileNotFoundError, NotADirectoryError):
        return link
    except OSError:
        return link + _UNREAD


def _matcher(patterns: list[str]) -> re.Pattern[str]:
    """One expression for all the patterns: 100,000 names one by one take over a second."""
    parts = []
    for pattern in patterns:
        regex = paths._compile(pattern.lower()).pattern[1:-1]
        parts.append(regex if "/" in pattern else f"(?:.*/)?{regex}")
    return re.compile("|".join(parts) or r"(?!)", re.DOTALL)


def _walk(root: Path, patterns: list[str]) -> Iterator[tuple[str, str]]:
    """Every protected path on disk, git-ignored or not, with its fingerprint. A folder
    that cannot be listed is given as ``name/``."""
    protected = _matcher(patterns)
    by_name = [p.lower() for p in patterns if "/" not in p]
    wild = [p for p in by_name if _WILD.search(p)]
    names, wild_name = set(by_name).difference(wild), _matcher(wild).fullmatch
    fixed = [_WILD.split(p.lower(), maxsplit=1)[0] for p in patterns if "/" in p]

    def leads_to_protected(rel: str) -> bool:
        return any(f.startswith(f"{rel.lower()}/") for f in fixed)

    todo = [("", False)]
    while todo:
        folder, linked = todo.pop()
        try:
            with os.scandir(root / folder) as listing:
                entries = list(listing)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            yield f"{folder or '.'}/", _UNREAD
            continue
        above = f"{folder}/" if folder else ""
        # Most folders are on no pattern's path, so only a file's own name can match there.
        # Asking that once for the whole folder is most of the speed.
        lowered = [entry.name.lower() for entry in entries]
        near = not above or leads_to_protected(folder) or above.lower().startswith(tuple(fixed))
        near = near or not names.isdisjoint(lowered) or (wild and any(map(wild_name, lowered)))
        for entry in entries:
            is_link = entry.is_symlink() or getattr(entry, "is_junction", bool)()
            if is_link or entry.is_dir():
                # A linked folder is entered only on the way to a protected path: it can lead
                # anywhere, and back to itself.
                rel, by_link = above + entry.name, linked or is_link
                skipped = entry.name in PACKAGES or entry.name == ".git" or rel == _LOCAL
                enter = not skipped and (not by_link or leads_to_protected(rel))
                if enter and os.path.isdir(entry.path):
                    todo.append((rel, by_link))
            if near and protected.fullmatch((above + entry.name).lower()):
                yield above + entry.name, fingerprint(root / folder / entry.name, root, linked)


def _written_out(patterns: list[str]) -> Iterator[str]:
    """Protected paths with no wildcard, in folders the walk leaves out."""
    for pattern in patterns:
        inside = PACKAGES.intersection(pattern.split("/")[:-1])
        if not _WILD.search(pattern) and (inside or pattern in _WATCHED_LOCAL):
            yield pattern


def _name(root: Path, path: Path) -> str:
    try:
        return Path(os.path.relpath(path, root)).as_posix()
    except ValueError:  # another drive on Windows
        return path.as_posix()


def _git_answers(root: Path, known: bool) -> tuple[str, list[Path]]:
    """The hooks setting ("" when unset), and the folders git may run hooks from: its own,
    and the one the setting names. ``known`` when there has been a repository here."""
    try:
        code, value = git.run_with_code(
            root, "config", "--null", "--get", SETTING, timeout=_GIT_SECONDS
        )
        ok, listed = git.run_with_code(
            root, "rev-parse", "--git-common-dir", "--git-path", "hooks", timeout=_GIT_SECONDS
        )
    except OSError:  # no git to run
        code = ok = None
        value = listed = ""
    names = listed.splitlines()
    if code not in (0, 1) or ok != 0 or len(names) != 2 or "\ufffd" in value:
        if not known and not git._has_git_entry(root):
            return "", []  # not a git repository, so it has no hooks
        return _UNREAD, [root / ".git" / "hooks"]
    setting = "" if code else _of_bytes(value.encode())
    return setting, [root / names[0] / "hooks", root / names[1]]


def look(root: Path, patterns: list[str], folders: list[str]) -> Look:
    """What is there now. ``folders`` are hook folders seen before, so that pointing git at
    another one does not look like deleting the hooks in the first."""
    setting, found = _git_answers(root, bool(folders))
    seen = dict(_walk(root, patterns))
    seen |= {rel: fingerprint(root / rel) for rel in _written_out(patterns)}
    names = list(dict.fromkeys([*folders, *(_name(root, path) for path in found)]))
    for name in names:
        try:
            with os.scandir(root / name) as listing:
                hooks = [e.name for e in listing if not e.name.endswith(".sample")]
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            seen[f"{name}/"] = _UNREAD
            continue
        seen |= {f"{name}/{hook}": fingerprint(root / name / hook) for hook in hooks}
    seen[SETTING] = setting
    return Look(str(root), patterns, names, {k: v for k, v in seen.items() if v})


# --- the first look, kept beside the session's state --------------------------


def _record(state: SessionState) -> Path:
    return state.path.with_suffix(".look")


def _load(path: Path) -> Look | None:
    """The first look, or None when it is not there or cannot be trusted to be whole."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        first = Look(**data)
    except (OSError, ValueError, TypeError, RecursionError):
        return None
    lists = (first.patterns, first.folders)
    whole = isinstance(first.root, str) and isinstance(first.seen, dict)
    whole = whole and all(isinstance(v, str) for v in first.seen.values())
    whole = whole and all(isinstance(x, list) and all(isinstance(i, str) for i in x) for x in lists)
    return first if whole else None


def _keep(path: Path, first: Look) -> None:
    """Write the first look, unless another call has: of two that run at once, only the look
    that was there first is sure to be from before either call."""
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(asdict(first), handle)
            try:
                os.link(tmp, path)
            except FileExistsError:
                pass
            except OSError:  # a disk with no hard links
                with path.open("x", encoding="utf-8") as handle:
                    json.dump(asdict(first), handle)
        finally:
            os.unlink(tmp)


def _start(state: SessionState, root: Path) -> Look:
    first = look(root, list(load_config(root).section("paths")["protected"]), [])
    _keep(_record(state), first)
    state.changes_said, state.changes_held, state.clerk_hooks = {}, {}, {}
    state.record_lost = state.record_lost or state.watching
    state.watching = True
    return first


# --- comparing ---------------------------------------------------------------


def _clerk_installed(root: Path, key: str, first: str, now: str) -> bool:
    """Whether the difference is exactly what `clerk init` makes: its own hook where there
    was none, or its own block, in its own place, added to a hook that is otherwise as it was."""
    folder, _, name = key.rpartition("/")
    link, _, now = now.rpartition("|")
    link_before, _, first = first.rpartition("|")
    # Husky runs a hook that is not executable; git does not.
    can_run = now.startswith("file:x:") or (first and folder == ".husky")
    if name not in setup.GIT_HOOKS or link != link_before or not can_run:
        return False
    own, mode = setup.hook_script(name).encode(), now[5:6]
    if not first:
        return now == _of_bytes(own)
    block = own.split(b"\n", 2)[2]
    try:
        text = (root / key).read_bytes()
    except OSError:
        return False
    if text.startswith(block):
        before = text[len(block) :]
        return not before.startswith(b"#!") and _of_bytes(before, mode) == first
    top, _, rest = text.partition(b"\n")
    if not top.startswith(b"#!"):
        return False
    if rest == block[:-1]:  # the hook was one line with no line ending
        return _of_bytes(top, mode) == first
    before = top + b"\n" + rest[len(block) :]
    return rest.startswith(block) and _of_bytes(before, mode) == first


def _installers_texts(python: str) -> Iterator[str]:
    """Every text an installer writes at `_CLERK` that really starts ``python``."""
    plain, short = _PLAIN.fullmatch(python), _SHORT.format(python=python)
    for text, long, fits in (
        (_UV, _UV_LONG, _QUOTABLE.fullmatch(python)),
        (_PIP, _PIP_LONG, plain),
        (_OLD_PIP, _PIP_LONG, plain),
    ):
        if plain and len(short) <= _FIRST_LINE:
            yield short + text
        if fits:
            yield long.format(python=python) + text


def _real_python(path: Path, root: Path) -> bool:
    """Whether ``path`` leads to what looks like an installed Python: a compiled program of that
    name, outside the project. What it then loads is not looked at."""
    try:
        # ``path`` itself is asked, since the system follows fewer links than ``resolve`` does. A
        # pipe is never opened: it would keep the hook waiting for ever.
        if not stat.S_ISREG(path.stat().st_mode) or not os.access(path, os.X_OK):
            return False
        hop = str(path)
        while os.path.islink(hop):
            hop = os.path.join(os.path.dirname(hop), os.readlink(hop))
            # /proc/self/exe is this Python here, and another program for whoever starts the file.
            if f"{os.path.realpath(os.path.dirname(hop))}/".startswith(("/proc/", "/dev/")):
                return False
        program = path.resolve(strict=True)
        if not program.name.startswith("python") or _within(program, root):
            return False
        with path.open("rb") as file:
            return file.read(4) in _COMPILED
    except (OSError, RuntimeError):  # RuntimeError: a link to itself, before Python 3.13
        return False


def _clerk_set_up(root: Path, now: str) -> bool:
    """Whether ``now`` is the fingerprint of `_CLERK` as an ordinary set-up leaves it: an
    installer's own text, which starts the real Python beside it."""
    folder = root / ".venv" / "bin"
    if os.path.islink(folder) or os.path.islink(folder.parent):
        return False
    for name in ("python", "python3"):
        texts = _installers_texts(str(folder / name))
        if any(now == _of_bytes(os.fsencode(text)) for text in texts):
            return _real_python(folder / name, root)
    return False


def _is_hook(key: str, folders: list[str]) -> bool:
    return key.rpartition("/")[0] in (*folders, ".husky")


def _differences(first: Look, now: Look, state: SessionState) -> dict[str, str]:
    """What differs from the first look, or cannot be compared with it, and what is there."""
    root = Path(first.root)
    before = first.seen | state.clerk_hooks
    unlisted = tuple("" if k == "./" else k for k in now.seen if k.endswith("/"))
    found = {}
    for key in before.keys() | now.seen.keys():
        old, new = before.get(key, ""), now.seen.get(key, "")
        if not new and key.startswith(unlisted):
            continue  # its folder could not be listed, and that is said instead
        if _is_hook(key, now.folders) and old != new and _clerk_installed(root, key, old, new):
            state.clerk_hooks[key] = old = new  # so that deleting it later is said
        if key == _CLERK and not old and _clerk_set_up(root, new):
            new = ""  # as if still not there. Not kept: a later look asks again
        if new.endswith(_UNREAD):
            found[_CANNOT + key] = new  # apart, so that what was said of a change is kept
            continue
        settled = [_CANNOT + key]
        if old == new or {old, new} <= {"", _FOLDER}:
            settled.append(key)
        else:
            found[key] = new
        for told in (state.changes_said, state.changes_held):
            for name in settled:
                told.pop(name, None)
    return found


def _described(key: str, old: str, new: str) -> str:
    if old.endswith(_UNREAD):
        how = " (could not be read before, so it may have changed)"
    elif key == SETTING:
        how = ""
    elif not new:
        how = " (deleted)"
    elif not old or old == _FOLDER:
        how = " (new)"
    elif new == _FOLDER:
        how = " (now a folder)"
    elif new.startswith("link:") and not old.startswith("link:"):
        how = " (now a link)"
    else:
        how = ""
    return shown(key) + how


def _listed(names: list[str], total: int) -> str:
    more = f"; and {total - len(names)} more" if total > len(names) else ""
    return "; ".join(names) + more


def _report(
    first: Look, found: dict[str, str], told: dict[str, str]
) -> tuple[str, dict[str, str], bool]:
    """The words for what is in ``found`` and not in ``told``, what they name, and whether
    any of it is a change."""
    fresh = [k for k, v in found.items() if told.get(k) != v]
    # The top of the repository first, so that many new files deep down cannot hide it.
    fresh.sort(key=lambda key: (key != SETTING, key.count("/"), key))
    unread = [k for k in fresh if k.startswith(_CANNOT)]
    changed = [k for k in fresh if not k.startswith(_CANNOT)]
    parts = []
    if changed:
        named = [_described(k, first.seen.get(k, ""), found[k]) for k in changed[:MAX_NAMED]]
        finding = Finding(
            RULE,
            "block",
            f"changed since this session began: {_listed(named, len(changed))}",
            fix="do not undo this, tell the user; Clerk does not know who or what changed it",
        )
        parts.append(finding.render())
    if unread:
        listed = _listed([shown(k.removeprefix(_CANNOT)) for k in unread[:MAX_NAMED]], len(unread))
        parts.append(
            f"clerk: {RULE}: could not read {listed}, so a change there would not be seen."
            " Tell the user."
        )
    said = {k: found[k] for k in (*changed[:MAX_NAMED], *unread[:MAX_NAMED])}
    return "\n".join(parts), said, bool(changed)


LOST = (
    f"clerk: {RULE}: there is no record from before to compare with, so a change to a protected"
    " file or a git hook before now cannot be ruled out. Tell the user."
)


def watch(event_name: str, state: SessionState, root: Path) -> tuple[str, bool]:
    """What to say about changes at this event, and whether to say it as a block. ``root`` is
    the repository to watch when the session has not looked at one yet."""
    if event_name == "pre-tool":
        if not _record(state).exists():
            _start(state, root)
        return "", False
    first = _load(_record(state))
    if first is None:
        with contextlib.suppress(OSError):  # a damaged one
            _record(state).unlink()
        # Before any call there was nothing to record; after one, there should have been.
        state.watching = state.watching or event_name == "post-tool"
        first = now = _start(state, root)
    else:
        now = look(Path(first.root), first.patterns, first.folders)
    found = _differences(first, now, state)
    stopping = event_name == "stop"
    told = state.changes_held if stopping else state.changes_said
    said, named, blocks = _report(first, found, told)
    state.changes_said.update(named)  # what there was no room for is named after a later call
    if state.record_lost:
        said, state.record_lost = "\n".join(filter(None, (LOST, said))), False
    if not stopping or not said:
        return said, blocks
    state.changes_held.update(found)
    if state.holds >= MAX_HOLDS:  # someone keeps changing it: the agent must be able to stop
        return said, False
    state.holds += 1
    return said, True
