"""Read an agent's shell command well enough to guard it.

This is not a shell. It splits a command line into simple commands, sees past
common wrappers (``sudo``, ``env``, ``VAR=value``, ``bash -c "..."``), follows
``cd`` within the line, and finds the files a command writes to. It is
deliberately conservative: when it cannot tell, the git hooks and CI still
check every change, so a miss here is never the last line of defence.

What it cannot see: files written by a program's own code, such as
``python -c "open('f', 'w')"`` or a script. Those changes still show up in
``git diff``, at commit and in CI.
"""

from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

SEPARATORS = {"&&", "||", ";", "|", "&", "|&", ";;", "(", ")", "\n", "$(", "`"}
REDIRECTS = {">", ">>", ">|", "&>", "&>>"}
_WRAPPERS = {"sudo", "doas", "env", "time", "nohup", "command", "exec", "nice", "ionice",
             "stdbuf", "timeout", "xargs", "builtin"}  # fmt: skip
_WRAPPER_OPTIONS_WITH_VALUES = {"-u", "-g", "-C", "-k", "-n", "-s", "-o", "-e", "-I", "-L", "-P"}
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_HARMLESS_TARGETS = {"/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty"}
WILDCARD = re.compile(r"[*?[]")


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


def _tokens(command: str) -> list[str]:
    lex = shlex.shlex(command, posix=True, punctuation_chars="();<>|&\n")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = ""
    try:
        return list(lex)
    except ValueError:  # unbalanced quotes: fall back to a rough split
        return command.replace(";", " ; ").replace("&&", " && ").split()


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
    if base is None:
        return None
    expanded = os.path.expandvars(os.path.expanduser(target))
    if "$" in expanded:
        return None  # a variable we cannot see
    path = Path(expanded)
    return path if path.is_absolute() else base / path


def commands(command: str, cwd: Path) -> list[Simple]:
    """Split a command line into simple commands, following ``cd`` and ``sh -c``."""
    walker = _Walker(cwd, depth=0)
    walker.walk(_tokens(command))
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
        if token in ("<", "<<", "<<<", "<&", "<>"):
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
        """Follow the effects of cd and sh -c on what comes next."""
        name = program(words[0]) if words else ""
        if name == "cd":
            target = words[1] if len(words) > 1 else "~"
            self.cwd = None if target == "-" else _resolve(self.cwd, target)
        elif name in _SHELLS and "-c" in words[:-1] and self.depth < 3:
            inner = words[words.index("-c") + 1]
            _Walker(self.cwd, self.depth + 1, self.out).walk(_tokens(inner))


def _non_options(args: list[str]) -> list[str]:
    return [a for a in args if not a.startswith("-")]


_FIND_FILTERS = {"-name", "-iname", "-path", "-ipath", "-regex", "-iregex", "-newer", "-mtime",
                 "-mmin", "-size", "-empty", "-type", "-user", "-perm"}  # fmt: skip


def _recursive(args: list[str]) -> bool:
    return any(re.match(r"^-[a-zA-Z]*[rR]", a) or a in ("--recursive",) for a in args)


def write_targets(simple: Simple) -> list[tuple[str, bool]]:
    """(path as written, whole tree) for each path a simple command writes, moves or deletes.

    ``whole tree`` is True when everything under the path is affected, as with
    ``rm -r dir``, so a protected file inside it counts as touched.
    """
    targets = [(t, False) for t in simple.redirects]
    words = simple.words
    if words:
        targets += _command_targets(program(words[0]), words[1:])
    return [(t, tree) for t, tree in targets if t and t not in _HARMLESS_TARGETS]


def _git(args: list[str]) -> list[tuple[str, bool]]:
    rest = _non_options(args)
    if rest[:1] not in (["rm"], ["mv"]):
        return []
    after = _non_options(args[args.index(rest[0]) + 1 :])
    return [(a, rest[0] == "mv" or _recursive(args)) for a in after]


def _delete(args: list[str], name: str = "rm") -> list[tuple[str, bool]]:
    return [(a, name == "rm" and _recursive(args)) for a in _non_options(args)]


def _copy(args: list[str], name: str = "cp") -> list[tuple[str, bool]]:
    if "-t" in args and args.index("-t") + 1 < len(args):
        return [(args[args.index("-t") + 1], False)]
    rest = _non_options(args)
    if name == "mv":  # mv also removes its sources
        return [(a, True) for a in rest]
    return [(a, False) for a in rest[-1:]]


def _in_place(args: list[str], name: str = "sed") -> list[tuple[str, bool]]:
    if name == "sed":
        if not any(a == "-i" or a.startswith(("-i", "--in-place")) for a in args):
            return []
        rest = _non_options(args)
        return [(a, False) for a in (rest if ("-e" in args or "-f" in args) else rest[1:])]
    if not any(a.startswith("-i") or a == "-pi" for a in args):
        return []
    return [(a, False) for a in _non_options(args)[1:]]


def _find(args: list[str]) -> list[tuple[str, bool]]:
    """`find dir -delete` removes the whole tree; with a filter, only what matches it."""
    if "-delete" not in args:
        return []
    start = (_non_options(args)[:1] or ["."])[0]
    names = [args[i + 1] for i, a in enumerate(args[:-1]) if a in ("-name", "-iname", "-path")]
    if names:
        return [(f"{start.rstrip('/')}/{name.lstrip('./')}", False) for name in names]
    if any(a in _FIND_FILTERS for a in args):
        return [(f"{start.rstrip('/')}/*", False)]
    return [(start, True)]


_HANDLERS = {
    "git": lambda args, name: _git(args),
    "rm": _delete, "rmdir": _delete, "shred": _delete, "unlink": _delete,
    "tee": lambda args, name: [(a, False) for a in _non_options(args)],
    "touch": lambda args, name: [(a, False) for a in _non_options(args)],
    "truncate": lambda args, name: [(a, False) for a in _non_options(args)],
    "chmod": lambda args, name: [(a, _recursive(args)) for a in _non_options(args)[1:]],
    "chown": lambda args, name: [(a, _recursive(args)) for a in _non_options(args)[1:]],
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
