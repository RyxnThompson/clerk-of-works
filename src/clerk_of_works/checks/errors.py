"""Swallowed errors: a broad handler that does nothing with the error.

AI agents often "fix" a failing call by wrapping it in a handler that catches
everything and does nothing, so the failure disappears instead of being
handled. The check is deliberately narrow, so it is right when it fires:

- only handlers that catch everything: bare ``except:``, ``except Exception``
  or ``except BaseException`` in Python; a ``catch`` in C#, C++, Dart, Java,
  JavaScript, Kotlin, PHP, Swift and TypeScript; a bare ``rescue``, ``rescue
  StandardError`` or ``rescue nil`` in Ruby; an ``if err != nil`` in Go. Not
  narrow ones such as ``except FileNotFoundError: pass``;
- only when the handler body is empty, ``pass``, ``...`` or Ruby's ``nil``;
- not when a comment explains why, which makes the choice visible to a reviewer;
- not when the ``try`` block is a single ``raise``, as tests of clean-up code
  do on purpose.

It reads added lines only, so existing code never blocks a change.
"""

from __future__ import annotations

import re

from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange

_PY_BROAD = re.compile(r"^(\s*)except\s*(\(?\s*(Base)?Exception\s*\)?(\s+as\s+\w+)?)?\s*:\s*(.*)$")
_PY_EMPTY = re.compile(r"^\s*(pass|\.\.\.)\s*$")
_C_CATCH_EMPTY = re.compile(r"\bcatch\s*(?:\(([^)]*)\))?\s*\{\s*\}")
_C_CATCH_OPEN = re.compile(r"\bcatch\s*(?:\(([^)]*)\))?\s*\{\s*$")
# A catch that takes everything: no type at all (`catch {`, JavaScript's `catch (e)`,
# C++'s `catch (...)`) or the root error type of the language.
_BROAD_TYPE = re.compile(
    r"^\s*(\.\.\.|\w+|\$?\w+\s*:\s*(Exception|Throwable|Error|Any)\??"
    r"|(final\s+)?\\?(System\.)?(Exception|Throwable|Object|dynamic)(\s+\$?\w+)?)\s*$"
)
_PROMISE_EMPTY = re.compile(r"\.catch\(\s*(\(\s*\w*\s*\)|\w+)\s*=>\s*(\{\s*\}|undefined|null)\s*\)")
_C_SUFFIXES = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".java", ".cs", ".kt", ".kts", ".php",
               ".dart", ".swift", ".cpp", ".cc", ".cxx", ".hpp")  # fmt: skip
_GO_ERR = re.compile(r"\bif\s+(?:[^;{]*;\s*)?\w*[eE]rr\w*\s*!=\s*nil\s*\{\s*(\})?\s*$")
_RUBY_RESCUE = re.compile(
    r"^\s*rescue(\s+(StandardError|Exception))?(\s*=>\s*\w+)?\s*(;\s*end\b.*)?$"
)
_RUBY_RESCUE_NIL = re.compile(r"\brescue\s+nil\b")


def _finding(config: Config, path: str, line: int) -> Finding:
    return Finding(
        "swallowed-error",
        config.severity("swallowed-error"),
        "catches every error and does nothing, so failures disappear silently",
        path,
        line,
        "handle or log the error, catch only the error you expect, "
        "or add a comment saying why ignoring it is safe",
    )


_PY_RAISE = re.compile(r"^\s*raise\b")


def _raises_on_purpose(lines: dict[int, str], number: int, indent: int) -> bool:
    """True if the try block for the except at ``number`` only raises an error on purpose."""
    for previous in range(number - 1, 0, -1):
        text = lines.get(previous)
        if text is None:
            return False
        if text.strip() and len(text) - len(text.lstrip()) <= indent:
            return text.strip().startswith("try") and _any_raise(lines, previous, number)
    return False


def _any_raise(lines: dict[int, str], start: int, end: int) -> bool:
    """True if the try block is exactly one statement, and it is a raise."""
    body = [lines.get(n, "") for n in range(start + 1, end) if lines.get(n, "").strip()]
    return len(body) == 1 and bool(_PY_RAISE.match(body[0]))


def _python(change: FileChange) -> list[int]:
    lines = dict(change.added)
    flagged = []
    for number, text in change.added:
        match = _PY_BROAD.match(text)
        if not match or "#" in text or _raises_on_purpose(lines, number, len(match.group(1))):
            continue
        inline = match.group(5).strip()
        if inline:
            if _PY_EMPTY.match(inline):
                flagged.append(number)
            continue
        body = lines.get(number + 1)
        follows = lines.get(number + 2, "")
        indent = len(match.group(1))
        follows_indent = len(follows) - len(follows.lstrip())
        body_ends = not follows.strip() or follows_indent <= indent
        if body is not None and _PY_EMPTY.match(body) and "#" not in body and body_ends:
            flagged.append(number)
    return flagged


def _c_like(change: FileChange) -> list[int]:
    lines = dict(change.added)
    flagged = []
    for number, text in change.added:
        if "//" in text or "/*" in text:
            continue
        empty = _C_CATCH_EMPTY.search(text)
        opened = _C_CATCH_OPEN.search(text)
        if opened and (lines.get(number + 1) or "").strip() != "}":
            opened = None
        catch = empty or opened
        broad = catch and (catch.group(1) is None or _BROAD_TYPE.match(catch.group(1)))
        if broad or _PROMISE_EMPTY.search(text):
            flagged.append(number)
    return flagged


def _go(change: FileChange) -> list[int]:
    lines = dict(change.added)
    flagged = []
    for number, text in change.added:
        match = _GO_ERR.search(text)
        closes = match and (match.group(1) or (lines.get(number + 1) or "").strip() == "}")
        if closes and "//" not in text:
            flagged.append(number)
    return flagged


def _ruby(change: FileChange) -> list[int]:
    lines = dict(change.added)
    flagged = []
    for number, text in change.added:
        if "#" in text:
            continue
        rescue = _RUBY_RESCUE.match(text)
        body = (lines.get(number + 1) or "").strip()
        follows = (lines.get(number + 2) or "end").strip()
        only_nil = body == "nil" and follows == "end"
        empty = rescue and (rescue.group(4) or body == "end" or only_nil)
        if empty or _RUBY_RESCUE_NIL.search(text):
            flagged.append(number)
    return flagged


_BY_LANGUAGE = ((".py", _python), (_C_SUFFIXES, _c_like), (".go", _go), (".rb", _ruby))


def swallowed_errors(changes: list[FileChange], config: Config) -> list[Finding]:
    findings = []
    for change in changes:
        if change.deleted:
            continue
        reader = next((r for suffixes, r in _BY_LANGUAGE if change.path.endswith(suffixes)), None)
        if reader is not None:
            findings.extend(_finding(config, change.path, n) for n in reader(change))
    return findings
