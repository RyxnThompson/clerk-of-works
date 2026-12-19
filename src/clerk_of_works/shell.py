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

import bisect
import glob
import os
import re
import shlex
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


def _short_flag(args: list[str], letters: str) -> bool:
    """True if a short option cluster holds one of ``letters``: -o, -uo, -ofile."""
    return any(re.match(rf"^-[a-zA-Z]*[{letters}]", a) for a in args)


def _long_flag(args: list[str], *names: str) -> bool:
    return any(a.lower().startswith(names) for a in args)


def _positionals(args: list[str], values: set[str]) -> list[str]:
    """Arguments that are not options or option values. A bare `-` (standard input) counts."""
    out, skip = [], False
    for arg in args:
        if skip:
            skip = False
        elif arg in values:
            skip = True
        elif arg == "-" or not arg.startswith("-"):
            out.append(arg)
    return out


# sed can write a file (`w`, the `w` flag of s///) and run a program (`e`), in more
# spellings than can be listed: 'wFILE', '$!w FILE', 's|a|b|w FILE'. So sed only counts
# as reading when every command in its script is one of a few read forms: an optional
# address, then p, d, q, = and the like, or s with flags that neither write nor run.
_SED_ADDRESS = r"(?:\d+(?:~\d+)?|\$|/(?:[^/\\]|\\.)*/)"
_SED_READ = re.compile(
    rf"^\s*(?:{_SED_ADDRESS}(?:\s*,\s*(?:{_SED_ADDRESS}|\+\d+))?)?\s*!?\s*"
    r"(?:[pdqDPlnNhHgGx=]|s([^\w\s\\])(?:(?!\1)[^\\]|\\.)*\1(?:(?!\1)[^\\]|\\.)*\1[gpiImM\d]*)?\s*$"
)
_SED_FLAGS = {"-n", "-E", "-r", "-u", "-z", "-s", "--quiet", "--silent", "--regexp-extended",
              "--posix", "--debug", "--null-data", "--separate", "--unbuffered", "--"}  # fmt: skip


def _sed_options(args: list[str]) -> list[str]:
    """Joined short options one by one: -nE is -n -E, and -ne SCRIPT is -n -e SCRIPT.
    After an e, the rest of the cluster is the script, as sed reads it."""
    out: list[str] = []
    for arg in args:
        letters = arg[1:] if re.fullmatch(r"-[a-zA-Z]{2,}", arg) else ""
        cut = letters.find("e") + 1 or len(letters)
        out += [f"-{c}" for c in letters[:cut]] + ([letters[cut:]] if letters[cut:] else [])
        out += [] if letters else [arg]
    return out


def _sed_writes(args: list[str]) -> bool:
    scripts, rest = [], []
    args, i = _sed_options(args), 0
    while i < len(args):
        arg = args[i]
        if arg in ("-e", "--expression") and i + 1 < len(args):
            scripts.append(args[i + 1])
            i += 1
        elif arg.startswith("--expression="):
            scripts.append(arg.split("=", 1)[1])
        elif arg.startswith("-") and arg != "-" and arg not in _SED_FLAGS:
            return True  # -i, -f FILE, or an option this reader does not know
        elif not arg.startswith("-") or arg == "-":
            rest.append(arg)
        i += 1
    if not scripts:
        scripts = rest[:1]
    # A brace group is read command by command: /x/{p;q} is an address, then p, then q.
    commands = [c for script in scripts for c in re.split(r"[;{}\n]", script)]
    # Runs of whitespace are made one space first: _SED_READ reads one as it reads many,
    # and on a long run its several \s* would otherwise try every way to share it out.
    return not all(_SED_READ.match(re.sub(r"\s+", " ", c)) for c in commands)


# awk writes with `print > "file"`, pipes to or from a command (`print | "sh"`,
# `"cmd" | getline`) and runs one with system(). A comparison such as `NR > 5` is not a
# write: `>` and `|` only redirect after print or printf in the same statement. A `;` or
# `}` inside a string or a regular expression does not end the statement, so those are
# emptied before looking, and a line continued with a backslash is one line.
_AWK_RUNS = re.compile(r"\|\s*getline|system\s*\(")


def _awk_redirects(text: str) -> bool:
    """A `>` or `|` after the first print of a statement, or a command run. Only the
    first print is looked at, so a long statement is read once, not once per print."""
    for statement in re.split(r"[;}\n]", text):
        found = re.search(r"\bprintf?\b", statement)
        if found and re.search(r"[>|]", statement[found.end() :]):
            return True
    return bool(_AWK_RUNS.search(text))


_AWK_STRING = re.compile(r'''"(?:[^"\\\n]|\\.)*"''')
_AWK_REGEX = re.compile(r"/(?:[^/\\\n]|\\.)*/")
_AWK_VALUES = {"-F", "-v", "--field-separator", "--assign"}


def _awk_writes(args: list[str]) -> bool:
    known = {"-F", "-v"}
    for i, arg in enumerate(args):
        option = arg.startswith("-") and arg != "-"
        value = i > 0 and args[i - 1] in _AWK_VALUES
        joined = arg[:2] in known and len(arg) > 2  # -F: or -vn=1
        if option and not value and arg not in _AWK_VALUES and not joined:
            return True  # -f FILE, -i inplace, --source, or an option not known here
    for script in _positionals(args, _AWK_VALUES)[:1]:
        script = script.replace("\\\n", " ")
        plain, bare = _AWK_STRING.sub('""', script), _AWK_REGEX.sub("//", script)
        # Each emptying can go wrong (a quote inside a regular expression, two division
        # signs), so every reading is tried and a redirection in any of them is a write.
        readings = (script, plain, bare, _AWK_REGEX.sub("//", plain), _AWK_STRING.sub('""', bare))
        if any(_awk_redirects(reading) for reading in readings):
            return True
    return False


_UNIQ_VALUES = {"-f", "-s", "-w", "--skip-fields", "--skip-chars", "--check-chars"}
_XXD_VALUES = {"-c", "-g", "-l", "-o", "-s", "-n", "-cols", "-groupsize", "-len", "-seek", "-name"}
_FIND_WRITES = {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0",
                "-fprintf", "-fls"}  # fmt: skip

# Programs on the read-only list that write a file when called a certain way.
# Each entry says whether these arguments make it a write. GNU programs accept any
# unambiguous start of a long option, so those are matched by their shortest form.
_WRITE_FORMS = {
    "sed": _sed_writes,
    "awk": _awk_writes,
    "jq": lambda args: "-i" in args or _long_flag(args, "--inplace", "--in-place"),
    "yq": lambda args: "-i" in args or _long_flag(args, "--inplace", "--in-place"),
    "find": lambda args: bool(_FIND_WRITES & set(args)),
    # --output FILE, and --compress-program, which runs a program
    "sort": lambda args: _short_flag(args, "o") or _long_flag(args, "--o", "--co"),
    "uniq": lambda args: len(_positionals(args, _UNIQ_VALUES)) > 1,  # uniq IN OUT
    "tree": lambda args: _short_flag(args, "o"),
    # -r writes its outfile, and so does a second file name
    "xxd": lambda args: (
        any(re.match(r"^-+r", a) for a in args) or len(_positionals(args, _XXD_VALUES)) > 1
    ),
    "less": lambda args: _short_flag(args, "oO") or _long_flag(args, "--log"),
}


def read_only(simple: Simple) -> bool:
    """True if the command only reads files (its redirects are judged separately)."""
    if not simple.words:
        return True
    name, args = program(simple.words[0]), simple.words[1:]
    if name == "git":
        sub, rest = git_subcommand(args)
        if sub in _GIT_READ_ONLY:  # git diff --output=FILE and friends write FILE
            return not any(a == "--output" or a.startswith("--output=") for a in rest)
        return sub == "stash" and rest[:1] in (["list"], ["show"])
    if name not in _READ_ONLY:
        return False
    writes = _WRITE_FORMS.get(name)
    return not (writes and writes(args))


def feeds_a_shell(simples: list[Simple]) -> bool:
    """True if text reaches a shell or eval, where any word may be code: `echo ... | sh`."""
    return any(
        s.words and program(s.words[0]) in (*_SHELLS, "eval", "source", ".") for s in simples
    )


def words_in(text: str) -> list[str]:
    """Every word in raw text, heredoc bodies included."""
    return [w for w in re.split(r"[\s;&|<>()`'\"]+", text) if w]


def _sed_names(piece: str) -> list[str]:
    """Every name that may be glued into a sed script: after a `w`, or between delimiters
    of any kind. 'wAGENTS.md', '$!wAGENTS.md', 's,a,b,wAGENTS.md', 's-a-cp x AGENTS.md-e'.
    After a w the name runs to the end, as sed reads it; otherwise it ends at one of the
    next 8 marks (a path has its own), or at the end if that comes first. Names with
    wildcards are left out: the script's own `*` is not a file pattern. So are names no
    file can have, a part over 255 characters or a whole over 4096.

    The hook resolves every name, so a long script is read only near its end, where a w
    file name or an e command finishes: after the first and last 8 w's of the last 4096
    characters, and from marks in the last 1024. The rest reads like any argument."""
    end = len(piece)
    edges = [i for i, char in enumerate(piece) if not (char.isalnum() or char in "._")]
    after_w = [i + 1 for i, char in enumerate(piece) if char in "wW" and i >= end - 4096]
    names = {piece[start:] for start in after_w[:8] + after_w[-8:]}
    for start in (0, *(i + 1 for i in edges if i >= end - 1024)):
        first = bisect.bisect_right(edges, start)
        ends = edges[first : first + 8] + ([end] if len(edges) - first < 8 else [])
        names.update(piece[start:stop] for stop in ends if start < stop <= start + 4096)
    return sorted(name for name in names if name and not re.search(r"[*?\[]|[^/]{256}", name))


def mentions(simple: Simple) -> list[str]:
    """Every word, and every piece of a quoted word, that could name a file."""
    pieces = []
    sed = bool(simple.words) and program(simple.words[0]) == "sed"
    for word in simple.words[1:]:
        for piece in re.split(r"[\s;&|<>()`'\"]+", word):
            if not piece:
                continue
            pieces.append(piece)
            if "=" in piece:  # --file=AGENTS.md, of=disk.img
                pieces.append(piece.split("=", 1)[1])
            if re.match(r"^-[a-zA-Z]", piece):  # a value joined to its option: -oAGENTS.md
                pieces.extend(piece[i:] for i in (2, 3, 4) if len(piece) > i)
            if sed:
                pieces.extend(_sed_names(piece))
    return list(dict.fromkeys(pieces))  # each once: a long script repeats its words


def expand(base: Path | None, target: str, limit: int = 2000) -> list[Path]:
    """Paths a target names: itself, or what its wildcard matches on disk."""
    path = _resolve(base, target)
    if path is None:
        return []
    if not WILDCARD.search(target):
        return [path]
    try:
        matches = glob.glob(str(path), recursive=True)[:limit]
    except (OSError, ValueError, re.error):
        return []
    return [Path(m) for m in matches]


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
