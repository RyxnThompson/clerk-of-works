"""Swallowed errors: a broad handler that does nothing with the error.

AI agents often "fix" a failing call by wrapping it in a handler that catches
everything and does nothing, so the failure disappears instead of being
handled. The check is deliberately narrow, so it is right when it fires:

- only handlers that catch everything (bare ``except:``, ``except Exception``,
  ``except BaseException``, or a ``catch`` in JavaScript, TypeScript, Java,
  C# or Kotlin), not narrow ones such as ``except FileNotFoundError: pass``;
- only when the handler body is empty, ``pass`` or ``...``;
- not when a comment explains why, which makes the choice visible to a reviewer.

It reads added lines only, so existing code never blocks a change.
"""

from __future__ import annotations

import re

from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange

_PY_BROAD = re.compile(r"^(\s*)except\s*(\(?\s*(Base)?Exception\s*\)?(\s+as\s+\w+)?)?\s*:\s*(.*)$")
_PY_EMPTY = re.compile(r"^\s*(pass|\.\.\.)\s*$")
_C_CATCH_EMPTY = re.compile(r"\bcatch\s*(\([^)]*\))?\s*\{\s*\}")
_C_CATCH_OPEN = re.compile(r"\bcatch\s*(\([^)]*\))?\s*\{\s*$")
_PROMISE_EMPTY = re.compile(r"\.catch\(\s*(\(\s*\w*\s*\)|\w+)\s*=>\s*(\{\s*\}|undefined|null)\s*\)")
_C_SUFFIXES = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".java", ".cs", ".kt")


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


def _python(change: FileChange) -> list[int]:
    lines = dict(change.added)
    flagged = []
    for number, text in change.added:
        match = _PY_BROAD.match(text)
        if not match or "#" in text:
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
        one_line = _C_CATCH_EMPTY.search(text) or _PROMISE_EMPTY.search(text)
        two_lines = _C_CATCH_OPEN.search(text) and (lines.get(number + 1) or "").strip() == "}"
        if one_line or two_lines:
            flagged.append(number)
    return flagged


def swallowed_errors(changes: list[FileChange], config: Config) -> list[Finding]:
    findings = []
    for change in changes:
        if change.deleted:
            continue
        if change.path.endswith(".py"):
            lines = _python(change)
        elif change.path.endswith(_C_SUFFIXES):
            lines = _c_like(change)
        else:
            continue
        findings.extend(_finding(config, change.path, n) for n in lines)
    return findings
