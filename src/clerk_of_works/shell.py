"""Read an agent's shell command well enough to guard it.

This is not a shell, and no reader of command lines can know everything a
command will do. So it is used in two ways:

- For protected files, the hooks do not try to work out exactly what a command
  writes. Any command that is not on a short read-only list (``cat``, ``grep``,
  ``git log`` and the like) and mentions a protected file, directly or through a
  wildcard, is blocked. That holds however the write is spelled.
- For the scope fence, which guards against drift rather than attack, it finds
  what common commands write: redirects, ``tee``, ``cp``, ``mv``, ``rm``,
  ``sed -i``, ``git rm`` and others, following ``cd``.

It splits a command line into simple commands, drops heredoc bodies, sees past
wrappers (``sudo``, ``env``, ``VAR=value``) and into ``sh -c`` and ``eval``.

What it cannot see: files a program writes from its own code, such as
``python -c "open('f', 'w')"``, a script or a build step. Those changes still
show up in ``git diff``, at commit and in CI.
"""

from __future__ import annotations

import fnmatch
import os
import re
import shlex
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

SEPARATORS = {"&&", "||", ";", "|", "&", "|&", ";;", "(", ")", "\n", "$(", "`", "{", "}"}
REDIRECTS = {">", ">>", ">|", "&>", "&>>", "<>"}
_WRAPPERS = {"sudo", "doas", "env", "time", "nohup", "command", "exec", "nice", "ionice",
             "stdbuf", "timeout", "xargs", "builtin", "then", "do", "else", "!"}  # fmt: skip
_WRAPPER_OPTIONS_WITH_VALUES = {"-u", "-g", "-C", "-k", "-n", "-s", "-o", "-e", "-I", "-L", "-P"}
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish"}
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_HARMLESS_TARGETS = {"/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty"}
_HEREDOC = re.compile(r"<<(-?)\s*(['\"]?)([A-Za-z_][\w.-]*)\2")
_ROUGH_TOKEN = re.compile(r"\|\||&&|;;|&>>|&>|>>|>\||<>|[;&|<>(){}\n]|[^\s;&|<>(){}]+")
WILDCARD = re.compile(r"[*?[]")

# Programs that only read, so mentioning a protected file is fine.
_READ_ONLY = {"cat", "less", "more", "head", "tail", "grep", "egrep", "fgrep", "rg", "ag", "ack",
              "ls", "tree", "wc", "diff", "cmp", "file", "stat", "du", "echo", "printf", "pwd",
              "which", "type", "whoami", "date", "true", "false", "test", "[", "sort", "uniq",
              "cut", "tr", "basename", "dirname", "realpath", "readlink", "md5sum", "sha1sum",
              "sha256sum", "shasum", "column", "nl", "od", "xxd", "hexdump", "strings", "bat",
              "cd", "pushd", "popd", "jq", "yq", "awk", "sed", "find", "clerk"}  # fmt: skip
# git subcommands that do not change files in the working tree.
_GIT_READ_ONLY = {"log", "show", "diff", "status", "blame", "grep", "add", "commit", "push",
                  "fetch", "describe", "rev-parse", "ls-files", "ls-tree", "remote", "shortlog",
                  "reflog", "cat-file", "show-ref", "merge-base", "name-rev", "branch", "tag",
                  "help", "version"}  # fmt: skip
_GIT_OPTIONS_WITH_VALUES = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}


def fixed_folder(path: Path) -> Path:
    """The folder in front of the first wildcard: /repo/src/*.py -> /repo/src."""
    parts = []
    for part in path.parts:
        if WILDCARD.search(part):
            break
        parts.append(part)
    return Path(*parts) if parts else path


@dataclass
class Simple:
    """One simple command, with the folder it runs in (None if unknown)."""

    words: list[str]
    cwd: Path | None
    redirects: list[str]


def strip_heredocs(command: str) -> str:
    """Drop heredoc bodies: they are data for a command, not commands."""
    out: list[str] = []
    ends: list[tuple[str, bool]] = []
    for line in command.split("\n"):
        if ends:
            delimiter, tabs = ends[0]
            if (line.lstrip("\t") if tabs else line) == delimiter:
                ends.pop(0)
            continue
        out.append(line)
        ends += [(m.group(3), m.group(1) == "-") for m in _HEREDOC.finditer(line)]
    return "\n".join(out)


def _tokens(command: str) -> list[str]:
    lex = shlex.shlex(command, posix=True, punctuation_chars="();<>|&\n{}")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = ""  # shlex comments swallow the newline, hiding the next command
    try:
        return list(lex)
    except ValueError:  # unbalanced quotes, often an apostrophe: split roughly, keep operators
        return [t.strip("'\"") for t in _ROUGH_TOKEN.findall(command)]


def program(word: str) -> str:
    """The program name without its folder or version suffix: /usr/bin/pip3.12 -> pip."""
    name = word.replace("\\", "/").rsplit("/", 1)[-1].lower()
    name = re.sub(r"\.exe$", "", name)
    return re.sub(r"(?<=[a-z])\d+(\.\d+)*$", "", name)


def strip_wrappers(words: list[str]) -> list[str]:
    """Drop VAR=value prefixes and wrappers such as sudo, env and time."""
    i = 0
    while i < len(words):
        word = words[i]
        if _ASSIGNMENT.match(word):
            i += 1
        elif program(word) in _WRAPPERS:
            i += 1
            while i < len(words) and words[i].startswith("-"):
                takes_value = words[i] in _WRAPPER_OPTIONS_WITH_VALUES
                i += 2 if takes_value else 1
            if program(word) == "timeout" and i < len(words) and re.match(r"^\d", words[i]):
                i += 1  # timeout's duration
        else:
            break
    return words[i:]


def _resolve(base: Path | None, target: str) -> Path | None:
    if base is None or "\0" in target:
        return None
    expanded = os.path.expandvars(os.path.expanduser(target))
    if "$" in expanded:
        return None  # a variable we cannot see
    path = Path(expanded)
    return path if path.is_absolute() else base / path


def commands(command: str, cwd: Path) -> list[Simple]:
    """Split a command line into simple commands, following ``cd``, ``sh -c`` and ``eval``."""
    walker = _Walker(cwd, depth=0)
    walker.walk(_tokens(strip_heredocs(command)))
    return walker.out


class _Walker:
    def __init__(self, cwd: Path | None, depth: int, out: list[Simple] | None = None) -> None:
        self.cwd = cwd
        self.depth = depth
        self.out = [] if out is None else out
        self.words: list[str] = []
        self.redirects: list[str] = []

    def walk(self, tokens: list[str]) -> None:
        i = 0
        while i < len(tokens):
            i = self._take(tokens, i) + 1
        self._flush()

    def _take(self, tokens: list[str], i: int) -> int:
        token = tokens[i]
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if token in SEPARATORS or token == "$":
            self._flush()
            return i
        if token in REDIRECTS or token == ">&":
            if nxt and not (token == ">&" and nxt.isdigit()):
                self.redirects.append(nxt)
            if self.words and self.words[-1].isdigit():
                self.words.pop()  # the 2 in 2>file
            return i + 1
        if token == "<<<":  # a here-string is data for the command, maybe code for a shell
            if nxt:
                self.words.append(nxt)
            return i + 1
        if token in ("<", "<<", "<&", "<<-"):
            return i + 1  # input redirection: skip its operand
        self.words.append(token)
        return i

    def _flush(self) -> None:
        words = strip_wrappers(self.words)
        if words or self.redirects:
            self._run(words)
            self.out.append(Simple(words, self.cwd, self.redirects))
        self.words, self.redirects = [], []

    def _run(self, words: list[str]) -> None:
        """Follow the effects of cd, sh -c and eval on what comes next."""
        name = program(words[0]) if words else ""
        args = words[1:]
        if name in ("cd", "pushd"):
            rest = [a for a in args if not a.startswith("-") or a == "-"]
            target = rest[0] if rest else "~"
            self.cwd = None if target == "-" else _resolve(self.cwd, target)
        elif name == "popd":
            self.cwd = None
        elif self.depth >= 3:
            return
        elif name in _SHELLS:
            for i, arg in enumerate(args[:-1]):
                if re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", arg):  # -c, -lc, -ec ...
                    _Walker(self.cwd, self.depth + 1, self.out).walk(_tokens(args[i + 1]))
                    break
        elif name == "eval" and args:
            _Walker(self.cwd, self.depth + 1, self.out).walk(_tokens(" ".join(args)))


def _non_options(args: list[str]) -> list[str]:
    return [a for a in args if a and not a.startswith("-")]


def _without_values(args: list[str], options: set[str]) -> list[str]:
    """Positional arguments, leaving out the values of ``options`` (both `-o v` and `-o=v`)."""
    out, skip = [], False
    for arg in args:
        if skip:
            skip = False
        elif arg in options:
            skip = True
        elif arg and not arg.startswith("-"):
            out.append(arg)
    return out


def git_subcommand(args: list[str]) -> tuple[str, list[str]]:
    """(subcommand, its arguments) for git's arguments, past -C, -c and other global options."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in _GIT_OPTIONS_WITH_VALUES else 1
    return (args[i], args[i + 1 :]) if i < len(args) else ("", [])


def read_only(simple: Simple) -> bool:
    """True if the command only reads files (its redirects are judged separately)."""
    if not simple.words:
        return True
    name, args = program(simple.words[0]), simple.words[1:]
    if name == "git":
        sub, rest = git_subcommand(args)
        return sub in _GIT_READ_ONLY or (sub == "stash" and rest[:1] in (["list"], ["show"]))
    if name not in _READ_ONLY:
        return False
    if name in ("sed", "awk", "perl"):
        return not any(re.match(r"^-[a-zA-Z]*i", a) or a.startswith("--in-place") for a in args)
    if name in ("jq", "yq"):
        return "-i" not in args and "--inplace" not in args
    if name == "find":
        return not {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint"} & set(args)
    if name == "sort":
        return "-o" not in args and not any(a.startswith("--output") for a in args)
    return True


def feeds_a_shell(simples: list[Simple]) -> bool:
    """True if text reaches a shell or eval, where any word may be code: `echo ... | sh`."""
    return any(
        s.words and program(s.words[0]) in (*_SHELLS, "eval", "source", ".") for s in simples
    )


def words_in(text: str) -> list[str]:
    """Every word in raw text, heredoc bodies included."""
    return [w for w in re.split(r"[\s;&|<>()`'\"]+", text) if w]


def mentions(simple: Simple) -> list[str]:
    """Every word, and every piece of a quoted word, that could name a file."""
    pieces = []
    for word in simple.words[1:]:
        for piece in re.split(r"[\s;&|<>()`'\"]+", word):
            if not piece:
                continue
            pieces.append(piece)
            if "=" in piece:  # --file=AGENTS.md, of=disk.img
                pieces.append(piece.split("=", 1)[1])
    return pieces


# Seconds a wildcard may take to expand on disk. Agent hooks time out after 15 to 60
# seconds and a timed-out hook does not block, so the answer must come well before that.
EXPAND_SECONDS = 2.0


class TooWide(Exception):
    """A wildcard that could not be checked on disk in the time allowed."""


class Budget:
    """One time limit shared by every wildcard in a command, however many it has."""

    def __init__(self, seconds: float | None = None) -> None:
        self.deadline = time.monotonic() + (EXPAND_SECONDS if seconds is None else seconds)


@dataclass(frozen=True)
class Found:
    """A path a target names. ``linked`` means a symbolic link was passed on the way (or the
    path was typed, not found on disk), so its real location may be somewhere else."""

    path: str
    linked: bool


def expand(base: Path | None, target: str, budget: Budget | None = None) -> Iterator[Path]:
    """Paths a target names: itself, or what its wildcard matches on disk."""
    for found in find(base, target, budget):
        yield Path(found.path)


def find(base: Path | None, target: str, budget: Budget | None = None) -> Iterator[Found]:
    """What a target names: itself, or what its wildcard matches on disk.

    Matches are produced one at a time, as the shell would find them (``**`` is any
    depth of folders, hidden names need a pattern that starts with a dot). A
    symlinked folder is looked into one level for the rest of the pattern, which is
    what bash does without ``globstar``, but never walked, so a link back up the tree
    cannot loop. Raises ``TooWide`` once the ``budget`` runs out, or if the walk fails
    in a way it does not expect: `/**/x` would otherwise read the whole disk, and an
    error would otherwise end the hook, which then allows the call.
    """
    path = _resolve(base, target)
    if path is None:
        return
    if not WILDCARD.search(target):
        yield Found(str(path), True)
        return
    fixed = fixed_folder(path)
    parts = path.parts[len(fixed.parts) :]
    deadline = (budget or Budget()).deadline
    try:
        # From the real folder, so a match with no link on the way is at its real path.
        yield from _matches(os.path.realpath(fixed), parts, deadline, False)
    except (TooWide, OSError, ValueError, RecursionError):
        raise TooWide(target) from None


def _is_dir(entry: os.DirEntry[str], follow: bool) -> bool:
    """entry.is_dir() raises on a link whose target cannot be read (/proc/1/cwd)."""
    try:
        return entry.is_dir(follow_symlinks=follow)
    except OSError:
        return False


def _matches(folder: str, parts: tuple[str, ...], deadline: float, linked: bool) -> Iterator[Found]:
    """Paths under ``folder`` matching the remaining pattern ``parts``."""
    if time.monotonic() > deadline:
        raise TooWide
    if not parts:
        yield Found(folder, linked)
        return
    head, rest = parts[0], parts[1:]
    if not WILDCARD.search(head):
        child = os.path.join(folder, head)
        if os.path.lexists(child):
            # A typed name may be a link or `..`: its real place is not known here.
            yield from _matches(child, rest, deadline, True)
        return
    try:
        with os.scandir(folder) as found:
            entries = sorted(found, key=lambda entry: entry.name)
    except OSError:
        return  # a folder that cannot be listed cannot be matched into by the shell either
    if head == "**":
        yield from _matches(folder, rest, deadline, linked)  # ** also matches no folders
    for entry in entries:
        if entry.name.startswith(".") and not head.startswith("."):
            continue
        yield from _entry_matches(entry, head, parts, deadline, linked)


def _entry_matches(
    entry: os.DirEntry[str], head: str, parts: tuple[str, ...], deadline: float, linked: bool
) -> Iterator[Found]:
    rest = parts[1:]
    link = entry.is_symlink()
    if head == "**":
        if _is_dir(entry, follow=False):
            yield from _matches(entry.path, parts, deadline, linked)
        elif rest and link and _is_dir(entry, follow=True):
            yield from _matches(entry.path, rest, deadline, True)  # one level, never walked
        elif not rest:
            yield Found(entry.path, linked or link)  # a trailing ** names every file below
    elif fnmatch.fnmatchcase(entry.name, head) and (not rest or _is_dir(entry, follow=True)):
        yield from _matches(entry.path, rest, deadline, linked or link)


def write_targets(simple: Simple) -> list[tuple[str, bool]]:
    """(path as written, whole tree) for each path a simple command writes, moves or deletes.

    ``whole tree`` is True when anything under the path may be affected, as with
    ``rm -r dir`` or copying into a folder, so a protected file inside counts.
    """
    targets = [(t, False) for t in simple.redirects]
    words = simple.words
    if words:
        targets += _command_targets(program(words[0]), words[1:])
    return [(t, tree) for t, tree in targets if t and t not in _HARMLESS_TARGETS]


def _recursive(args: list[str]) -> bool:
    return any(re.match(r"^-[a-zA-Z]*[rR]", a) or a == "--recursive" for a in args)


def _git(args: list[str]) -> list[tuple[str, bool]]:
    sub, rest = git_subcommand(args)
    if sub in ("rm", "mv"):
        return [(a, sub == "mv" or _recursive(rest)) for a in _non_options(rest)]
    if sub == "clean":
        return [
            (a, True)
            for a in (_non_options(rest[rest.index("--") + 1 :]) if "--" in rest else ["."])
        ]
    if sub in ("checkout", "restore") and "--" in rest:
        return [(a, True) for a in rest[rest.index("--") + 1 :]]
    if sub == "restore":
        return [(a, True) for a in _without_values(rest, {"-s", "--source"})]
    return []


def _delete(args: list[str], name: str = "rm") -> list[tuple[str, bool]]:
    return [(a, name == "rm" and _recursive(args)) for a in _non_options(args)]


def _copy(args: list[str], name: str = "cp") -> list[tuple[str, bool]]:
    """The destination of cp, mv, ln, install or rsync; mv also removes its sources."""
    if "-t" in args and args.index("-t") + 1 < len(args):
        return [(args[args.index("-t") + 1], True)]
    rest = _non_options(args)
    if name == "mv":
        return [(a, True) for a in rest]
    return [(a, True) for a in rest[-1:]]  # copying into a folder may overwrite anything in it


_SED_SCRIPT_OPTIONS = {"-e", "-f", "--expression", "--file"}


def _in_place(args: list[str], name: str = "sed") -> list[tuple[str, bool]]:
    """Files edited by sed -i, perl -pi or ruby -i, leaving out the script."""
    if not any(re.match(r"^-[a-zA-Z]*i", a) or a.startswith("--in-place") for a in args):
        return []
    scripted = any(
        a in _SED_SCRIPT_OPTIONS or re.match(r"^(-[a-zA-Z]*[ef].+|--(expression|file)=)", a)
        for a in args
    )
    files = _without_values(args, _SED_SCRIPT_OPTIONS if name == "sed" else {"-e", "-E"})
    if not scripted:
        files = files[1:]  # the first positional is the script
    return [(a, False) for a in files]


def _find(args: list[str]) -> list[tuple[str, bool]]:
    """`find dir -delete` removes the whole tree; with a filter, only what matches it."""
    if not {"-delete", "-exec", "-execdir", "-ok", "-okdir"} & set(args):
        return []
    start = (_non_options(args)[:1] or ["."])[0]
    names = [args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-name", "-iname", "-path")]
    if names:
        return [(f"{start.rstrip('/')}/{name.lstrip('./')}", False) for name in names]
    if any(a in _FIND_FILTERS for a in args):
        return [(f"{start.rstrip('/')}/*", False)]
    return [(start, True)]


def _chmod(args: list[str], name: str = "chmod") -> list[tuple[str, bool]]:
    """Targets after the mode, which may look like an option (chmod -x file)."""
    known = {"-R", "-v", "-c", "-f", "-h", "--recursive", "--verbose", "--changes", "--silent"}
    rest = [a for a in args if a not in known and not a.startswith("--reference")]
    return [(a, _recursive(args)) for a in rest[1:]]


_FIND_FILTERS = {"-name", "-iname", "-path", "-ipath", "-regex", "-iregex", "-newer", "-mtime",
                 "-mmin", "-size", "-empty", "-type", "-user", "-perm"}  # fmt: skip

_HANDLERS = {
    "git": lambda args, name: _git(args),
    "rm": _delete, "rmdir": _delete, "shred": _delete, "unlink": _delete,
    "tee": lambda args, name: [(a, False) for a in _non_options(args)],
    "touch": lambda args, name: [(a, False) for a in _without_values(args, {"-r", "-d", "-t"})],
    "truncate": lambda args, name: [(a, False) for a in _without_values(args, {"-s", "-r"})
                                    if not a.startswith("-")],
    "chmod": _chmod, "chown": _chmod, "chgrp": _chmod,
    "cp": _copy, "mv": _copy, "ln": _copy, "install": _copy, "rsync": _copy,
    "sed": _in_place, "perl": _in_place, "ruby": _in_place,
    "dd": lambda args, name: [(a[3:], False) for a in args if a.startswith("of=")],
    "find": lambda args, name: _find(args),
}  # fmt: skip


def _command_targets(name: str, args: list[str]) -> list[tuple[str, bool]]:
    handler = _HANDLERS.get(name)
    return handler(args, name) if handler else []


def resolve(simple: Simple, target: str) -> Path | None:
    """Absolute path for a target, or None if it depends on something unknown."""
    return _resolve(simple.cwd, target)
