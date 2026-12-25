"""Which changed files the security scanner reads, and what is said of one it does not.

Semgrep passes over a file whose name or encoding it does not know without a word, and its
own list of what it read holds every file once any rule is for all text. So the clerk judges
name, mode and encoding itself, and names each file that could hold code and was not read:
a warning where someone can cure it, else a notice.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from clerk_of_works import formats
from clerk_of_works.findings import NOTICE, Finding
from clerk_of_works.git import FileChange, mostly_text

# What Semgrep 1.189.0 goes by (its lang.json), without the languages that take any text and
# without .ipynb, which it reads as JSON. A test compares this with the installed Semgrep.
_ENDINGS = (
    ".C .Dockerfile .R .bash .c .c++ .cairo .cc .circom .cjs .cl .clj .cljc .cljs .cls .cpp .cs "
    ".cxx .dart .dockerfile .edn .el .ex .exs .fga .go .gs .h .hack .hck .hcl .hh .hpp .htm "
    ".html .hxx .inl .ipp .java .jl .js .json .jsonnet .jsx .kt .ktm .kts .libsonnet .lisp .lua "
    ".m .mjs .ml .mli .move .pcc .php .phtml .plist .promql .proto .ps1 .py .pyi .r .rb .rs .scala "
    ".scm .sh .sol .ss .swift .tf .tfvars .tofu .tpl .tpp .ts .tsx .vue .xml .yaml .yml "
    "Dockerfile dockerfile"
)
ENDINGS = tuple(_ENDINGS.split())
_PROGRAMS = (
    "bash sh hhvm node js nodejs lua ocaml ocamlscript php python python2 python3 ruby "
    "run-cargo-script scala ts-node"
)
PROGRAMS = frozenset(_PROGRAMS.split())
# Known not to hold code, in any case, unless the file starts with `#!`.
_SETTINGS = (
    "toml ini cfg conf config env properties lock mod sum css scss sass less styl svg json json5 "
    "jsonc yml yaml plist service desktop inf reg xml props targets sln"
)
_DOCUMENTS = "md markdown txt rst adoc csv tsv log po pot diff patch"
_NO_CODE = frozenset(f"{_SETTINGS} {_DOCUMENTS}".split())
_PAPERS = (
    "readme license licence copying notice authors contributors contributing maintainers "
    "changelog changes history version codeowners"
)
_WIDE = (b"\xff\xfe", b"\xfe\xff", b"\0\0\xfe\xff")  # the marks of UTF-16 and UTF-32
_LONE_RETURN = re.compile(rb"\r(?!\n)")
_CODING = re.compile(rb"^[ \t\f]*#.*?coding[:=][ \t]*([-\w.]+)")
_NO_STATEMENT = re.compile(rb"^[ \t\f]*(?:#.*)?$")
_ACCEPT = "or a person accepts this version of the file with `clerk accept`"


def _name(path: str) -> str:
    return path.rsplit("/", 1)[-1]


def is_document(path: str) -> bool:
    """A name that only prose goes by: no rule is for it, so only new lines are scanned."""
    name = _name(path).lower()
    return name in _PAPERS.split() or name.rpartition(".")[2] in _DOCUMENTS.split()


def holds_code(path: str, data: bytes) -> bool:
    """Whether the file could hold code: every one that is not known not to."""
    if not data:
        return False
    if data.startswith(b"#!"):
        return True
    name = _name(path)
    ending = name.lower().rpartition(".")[2] if "." in name else ""
    if ending in _NO_CODE or name.lower() in _PAPERS.split() or formats.known(path, data):
        return False
    return not name.startswith(".") or formats.looks_like_code(path)


def _program(data: bytes) -> str:
    """The program of a `#!` line that Semgrep takes the file to be for, or "". The test is
    Semgrep's own: 255 characters that end in a name it knows, or hold one before a space."""
    line = re.split(rb"[\r\n]", data, maxsplit=1)[0].decode("utf-8", "replace")[:255].rstrip()
    longest_first = sorted(PROGRAMS, key=len, reverse=True)
    return next((p for p in longest_first if re.search(rf"^#!.*{p}( .*)?$", line)), "")


def _is_utf_8(data: bytes) -> bool:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _runs(path: Path) -> bool:
    """Whether Semgrep takes the file for executable: its owner can read and run it."""
    return path.stat().st_mode & 0o500 == 0o500


def _misread_name(path: str, data: bytes, runs: bool) -> tuple[str, str] | None:
    """(why, cure) for a name or mode that hides code from Semgrep, which another would show."""
    name = _name(path)
    if name.endswith(ENDINGS):
        return None
    known = bool(_program(data))
    if known and runs:
        return None
    if name.lower().endswith(".pyw"):
        return "the scanner does not know .pyw files", "rename it to .py"
    if name.lower().endswith(tuple(e.lower() for e in ENDINGS)):
        return "the scanner knows this ending only in its usual case", "rename it"
    if known:
        return "the scanner reads a script with no ending only if it is executable", (
            "make it executable, or give it its language's ending"
        )
    return None


def _python_codec(data: bytes) -> str:
    """The encoding Python reads the file in, by its first two lines; "" for its usual one."""
    first, _, rest = data.partition(b"\n")
    lines = [first] + ([rest.partition(b"\n")[0]] if _NO_STATEMENT.match(first.rstrip()) else [])
    found = next((m for line in lines if (m := _CODING.match(line))), None)
    name = found[1].decode("ascii", "replace").lower().replace("_", "-") if found else ""
    return "" if name == "utf-8" or name.startswith("utf-8-") else name


def _reads_differently(data: bytes) -> bool:
    """True when Python would read other ASCII text here than the scanner, which takes each
    byte for itself: `utf-7` can spell any code, and other encodings use ASCII bytes too."""
    codec = _python_codec(data)
    if not codec:
        return False
    codec = re.sub(r"^(latin-1|iso-8859-1|iso-latin-1)-.*", r"\1", codec)
    try:
        text = data.decode(codec, "replace")
    except (LookupError, ValueError):  # one this Python does not know, or not one for text
        return True
    return [c for c in text if c < "\x80"] != [chr(b) for b in data if b < 128]


def _is_wide(data: bytes) -> bool:
    """UTF-16 or UTF-32, by its mark or because dropping its many NUL bytes leaves text."""
    start = data[:8000]
    if start.startswith(_WIDE):
        return True
    left = start.replace(b"\0", b"").decode("utf-8", "replace")
    return 2 * start.count(0) >= len(start) - 1 > 0 and mostly_text(
        list(enumerate(left.split("\n")))
    )


def _misread_text(path: str, data: bytes) -> str:
    """Why the scanner would read other text than the program that runs the file, or ""."""
    if _is_wide(data):
        return "it is in UTF-16 or UTF-32"
    if not _name(path).endswith(ENDINGS) and not _is_utf_8(data):
        return "the scanner passes over a script with a byte that is not UTF-8"
    if _LONE_RETURN.search(data):
        return "it holds a carriage return alone, which can end a line the scanner runs on"
    python = _name(path).lower().endswith((".py", ".pyi", ".pyw")) or "python" in _program(data)
    if python and _reads_differently(data):
        return "its `coding:` line makes Python read it differently"
    return ""


def fingerprint(path: str, version: str) -> str:
    """The id to accept a file by. ``version`` is git's object id of it, so an edit ends it."""
    key = "\0".join(("security-scan", path, version))
    return hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()[:10]


def finding(change: FileChange, why: str, fix: str = "", line: int = 0) -> Finding:
    """That the file was not read: a warning if ``fix`` can cure it, else a notice."""
    ident = fingerprint(change.path, change.entry.new_id) if change.entry and fix else ""
    if change.entry and not change.entry.tracked:
        ident = ""  # git holds no version of it to accept
    level = "warn" if fix else NOTICE
    fix = f"{fix}, {_ACCEPT}" if fix else ""
    message = f"not read: {why}"
    return Finding("security-scan", level, message, change.path, line, fix, ident)


def is_file(root: Path, change: FileChange) -> bool:
    """An ordinary file, in the change and in the working folder."""
    path = root / change.path
    link = change.entry is not None and change.entry.is_link
    return not link and path.is_file() and not path.is_symlink()


def by_nature(root: Path, change: FileChange, data: bytes | None) -> Finding | None:
    """What the file itself says of whether the scanner can read it. ``data`` is its content,
    or None if it could not be read here."""
    if change.entry and change.entry.is_link:
        return finding(change, "it is a link or a submodule, so what it leads to is not scanned")
    if data is None:
        cure = "scan a clean checkout, or rename it if its name is not UTF-8"
        return finding(change, "it cannot be read in the working folder", cure)
    if not holds_code(change.path, data):
        return None
    if named := _misread_name(change.path, data, _runs(root / change.path)):
        return finding(change, *named)
    if not _name(change.path).endswith(ENDINGS) and not _program(data):
        return finding(change, "the scanner has no language for this kind of file")
    if why := _misread_text(change.path, data):
        return finding(change, why, "save it as UTF-8 with ordinary line ends")
    return None
