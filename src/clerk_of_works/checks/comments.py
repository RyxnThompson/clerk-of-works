"""Commented-out code: lines of code switched off with comment markers.

AI agents often comment code out instead of deleting or fixing it, which leaves
dead code that readers must work around and nobody dares remove. Version
control already keeps old code.

The check is narrow so it is right when it fires. It looks at added comment
lines in any common language and flags a run of two or more that read as code:
a call (``validate(order)``), an assignment (``total = 0``), a keyword statement
with code punctuation (``if not items:``, ``return x;``), or a line ending in
``;``, ``{`` or ``}``. Prose ("return early if empty"), doc comments (``///``),
links and examples are left alone: an example is introduced by a comment ending
in ``:``, or indented inside the comment as Go and Ruby documentation do.
Lines inside strings and heredocs are never comments.
"""

from __future__ import annotations

import re

from clerk_of_works.checks.quality import CODE_SUFFIXES
from clerk_of_works.code import mask
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange

_HASH = (".py", ".rb")
_KEYWORDS = (
    r"if|elif|else|for|foreach|while|return|def|class|function|const|let|var|import|from|try|"
    r"catch|except|finally|raise|throw|await|switch|case|break|continue|public|private|"
    r"protected|static|fn|func|val|end|puts|print|echo|yield|using|package|assert"
)
_KEYWORD_CODE = re.compile(rf"^({_KEYWORDS})\b.*([(){{}};=\[\]]|:\s*$|\.\w)")
_CALL_OR_ASSIGN = re.compile(r"^[A-Za-z_$@][\w.$@\[\]'\"]*\s*(\(|[-+*/|&]?=(?!=)|\+\+|--)")
_KEYWORD_START = re.compile(rf"^({_KEYWORDS})\b")
_MEMBER_CALL = re.compile(r"^[A-Za-z_@$][\w@$]*(\.\w+)+[!?]?\s*$")  # user.save!
_ENDS_LIKE_CODE = re.compile(r"[;{}]\s*$|^[)}\]]+[;,]?\s*$")
# A sentence: more than one word, ending in a full stop, ! or ? (not `user.save!`).
_PROSE = re.compile(r"https?://|\b(e\.g\.|i\.e\.|TODO|FIXME|NOTE)\b|\s\S*[.!?]\s*$")
_MINIMUM_RUN = 2
_INDENTED = "\0"  # marks comment text indented inside the comment: a documented example


def _comment_text(path: str, line: str, masked: str | None = None) -> str | None:
    """What follows the line-comment marker, or None if the line is not a comment.
    ``masked`` is the line with comments blanked: inside a string it is not blank."""
    if masked is not None and masked.strip():
        return None
    stripped = line.strip()
    both = path.endswith((".php", ".tf", ".hcl"))
    markers = ("#",) if path.endswith(_HASH) else ("//", "#") if both else ("//",)
    for marker in markers:
        if stripped.startswith(marker):
            rest = stripped[len(marker) :]
            if rest[:1] in ("/", "!", ":", "[") or stripped.startswith("#!"):
                return None  # doc comments, shebangs and Rust attributes
            if rest.startswith(("\t", "  ")):
                return _INDENTED + rest.strip()
            return rest.strip()
    return None


def looks_like_code(text: str) -> bool:
    if not text or _PROSE.search(text):
        return False
    return bool(
        _KEYWORD_CODE.match(text)
        or _CALL_OR_ASSIGN.match(text)
        or _MEMBER_CALL.match(text)
        or _ENDS_LIKE_CODE.search(text)
    )


def _continues_code(text: str | None) -> bool:
    """Inside a run, a bare statement such as `return err` carries on the code."""
    return text is not None and (looks_like_code(text) or bool(_KEYWORD_START.match(text)))


def _runs(path: str, added: list[tuple[int, str]], view: list[str] | None = None):
    """First line of each run of commented-out code lines."""
    run: list[int] = []
    example = False  # inside lines introduced by a prose comment ending in ":"
    previous_number, previous_text = 0, None
    for number, line in added:
        masked = view[number - 1] if view and number <= len(view) else None
        raw = _comment_text(path, line, masked)
        indented = raw is not None and raw.startswith(_INDENTED)
        text = raw.lstrip(_INDENTED) if raw is not None else None
        code = text is not None and looks_like_code(text)
        follows = number == previous_number + 1
        if follows and ((run and _continues_code(text)) or (example and code)):
            if run:
                run.append(number)
        else:
            if len(run) >= _MINIMUM_RUN:
                yield run[0]
            intro = follows and previous_text is not None and previous_text.endswith(":")
            example = code and (indented or (intro and not looks_like_code(previous_text or "")))
            run = [number] if code and not example else []
        previous_number, previous_text = number, text
    if len(run) >= _MINIMUM_RUN:
        yield run[0]


def commented_out_code(changes: list[FileChange], config: Config) -> list[Finding]:
    findings = []
    for change in changes:
        if change.deleted or not change.path.endswith(CODE_SUFFIXES):
            continue
        try:
            view = mask(change.path, (config.root / change.path).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            view = None
        for line in _runs(change.path, change.added, view):
            findings.append(
                Finding(
                    "commented-out-code",
                    config.severity("commented-out-code"),
                    "code switched off with comments instead of being deleted or fixed",
                    change.path,
                    line,
                    "delete it (git keeps the history), or fix it and switch it back on",
                )
            )
    return findings
