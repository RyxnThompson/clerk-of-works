"""Mutation testing on changed lines: would the tests notice if this code were wrong?

Coverage shows tests ran a line, not that they checked it. A mutant is a
small deliberate bug, such as `<` turned into `>=`. If the tests still pass,
the mutant "survived" and the line is not really tested. Following Google's
practice, the harness only mutates changed lines, caps the number of
mutants, and shows survivors to the developer rather than demanding a score
(Petrovic and Ivankovic, 2018; Petrovic et al., 2021).

Mutants are made in a throwaway worktree, never in the developer's files.
"""

from __future__ import annotations

import io
import re
import shutil
import subprocess
import tempfile
import time
import tokenize
from dataclasses import dataclass
from pathlib import Path

from harness import gate, git, stacks
from harness.checks.quality import CODE_SUFFIXES
from harness.config import Config
from harness.findings import Finding
from harness.paths import matches_any

# (pattern, replacement). Comparisons need spaces either side, which skips
# generics such as List<String> and arrows such as -> and =>.
OPERATORS: list[tuple[str, str]] = [
    (r" == ", " != "),
    (r" != ", " == "),
    (r" === ", " !== "),
    (r" !== ", " === "),
    (r" <= ", " > "),
    (r" >= ", " < "),
    (r" < ", " >= "),
    (r" > ", " <= "),
    (r" and ", " or "),
    (r" or ", " and "),
    (r" && ", " || "),
    (r" \|\| ", " && "),
    (r" \+ ", " - "),
    (r" - ", " + "),
    (r" \* ", " / "),
    (r"\bTrue\b", "False"),
    (r"\bFalse\b", "True"),
    (r"\btrue\b", "false"),
    (r"\bfalse\b", "true"),
]
_STRING = re.compile(r"(\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)")
_COMMENT = re.compile(r"^\s*(#|//|/\*|\*|--)")


@dataclass
class Mutant:
    path: str
    line: int
    original: str
    mutated: str
    change: str  # e.g. "`<` to `>=`"


def _blank(lines: list[str], start: tuple[int, int], end: tuple[int, int]) -> None:
    """Replace a span (1-based rows, 0-based columns) with filler of the same length."""
    (row, col), (end_row, end_col) = start, end
    while row <= end_row:
        text = lines[row - 1]
        stop = end_col if row == end_row else len(text)
        lines[row - 1] = text[:col] + "_" * (stop - col) + text[stop:]
        row, col = row + 1, 0


def _mask_python(text: str) -> list[str]:
    lines = text.split("\n")
    prose = {tokenize.STRING, tokenize.COMMENT}
    prose |= {getattr(tokenize, "FSTRING_MIDDLE", tokenize.STRING)}
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type in prose:
                _blank(lines, token.start, token.end)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass  # fall back to the per-line masking below
    return lines


def _mask_block_comments(text: str) -> list[str]:
    masked = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", "_", m.group(0)), text, flags=re.S)
    return masked.split("\n")


def code_view(path: str, text: str) -> list[str]:
    """The file with strings, docstrings and comments blanked, line for line."""
    if path.endswith(".py"):
        return _mask_python(text)
    return _mask_block_comments(text)


def mutants_for_line(path: str, number: int, text: str, masked: str | None = None) -> list[Mutant]:
    if _COMMENT.match(text):
        return []
    # Blank out strings with same-length filler so positions stay right.
    masked = _STRING.sub(lambda m: "_" * len(m.group(0)), text if masked is None else masked)
    for marker in (" #", " //"):
        if marker in masked:
            masked = masked[: masked.index(marker)]
    found = []
    for pattern, replacement in OPERATORS:
        for match in re.finditer(pattern, masked):
            start, end = match.span()
            mutated = text[:start] + replacement + text[end:]
            change = f"`{match.group(0).strip()}` to `{replacement.strip()}`"
            found.append(Mutant(path, number, text, mutated, change))
    return found


def select(root: Path, changes: list, config: Config, limit: int) -> list[Mutant]:
    """Spread mutants across files and lines, deterministically."""
    tests = config.section("paths")["tests"]
    per_file: list[list[Mutant]] = []
    for change in changes:
        if change.deleted or not change.path.endswith(CODE_SUFFIXES):
            continue
        if matches_any(change.path, tests):
            continue
        source = git.run(root, "show", f"HEAD:{change.path}", check=False)
        view = code_view(change.path, source) if source else []
        options: list[Mutant] = []
        for number, text in change.added:
            masked = view[number - 1] if number <= len(view) else None
            line_mutants = mutants_for_line(change.path, number, text, masked)
            options.extend(line_mutants[:1])  # one per line first, for breadth
        if options:
            per_file.append(options)
    chosen: list[Mutant] = []
    for i in range(max((len(f) for f in per_file), default=0)):
        for options in per_file:
            if i < len(options) and len(chosen) < limit:
                chosen.append(options[i])
    return chosen


def _test_command(root: Path, config: Config) -> str:
    configured = config.section("mutation")["test_command"]
    if configured:
        return configured
    found = stacks.detect(root)
    return found.test if found and found.test else ""


def _run(command: str, work: Path, env: dict[str, str], timeout: float) -> tuple[bool, float]:
    started = time.monotonic()
    try:
        proc = subprocess.run(
            command, shell=True, cwd=work, env=env, capture_output=True, timeout=timeout
        )
        passed = proc.returncode == 0
    except subprocess.TimeoutExpired:
        passed = False  # a mutant that hangs the tests counts as caught
    return passed, time.monotonic() - started


def _swap_line(path: Path, number: int, new: str) -> str:
    lines = path.read_text(encoding="utf-8").split("\n")
    old = lines[number - 1]
    lines[number - 1] = new
    path.write_text("\n".join(lines), encoding="utf-8")
    return old


def _finding(message: str, fix: str, severity: str, path: str = "", line: int = 0) -> Finding:
    return Finding("mutation", severity, message, path=path, line=line, fix=fix)


@dataclass
class Result:
    findings: list[Finding]
    tried: int = 0
    caught: int = 0


def run(root: Path, config: Config, changes: list, limit: int | None = None) -> Result:
    settings = config.section("mutation")
    severity = config.severity("mutation")
    command = _test_command(root, config)
    if not command:
        return Result([_finding("no test command found", "set [mutation] test_command", "warn")])
    mutants = select(root, changes, config, limit or settings["max_mutants"])
    if not mutants:
        return Result([])
    work = Path(tempfile.mkdtemp(prefix="harness-mutate-"))
    try:
        git.run(root, "worktree", "add", "-q", "--detach", str(work), "HEAD")
        env = gate.environment(work, root)
        passed, took = _run(command, work, env, config.section("team")["gate_timeout"])
        if not passed:
            return Result(
                [_finding("tests fail before any mutation", "fix the tests first", "block")]
            )
        timeout = max(10.0, took * 3 + 5)
        findings = []
        for mutant in mutants:
            target = work / mutant.path
            original = _swap_line(target, mutant.line, mutant.mutated)
            survived, _ = _run(command, work, env, timeout)
            _swap_line(target, mutant.line, original)
            if survived:
                findings.append(
                    _finding(
                        f"tests still pass when {mutant.change} here",
                        "add a test that fails if this line changes",
                        severity,
                        mutant.path,
                        mutant.line,
                    )
                )
        return Result(findings, len(mutants), len(mutants) - len(findings))
    finally:
        git.run(root, "worktree", "remove", "--force", str(work), check=False)
        shutil.rmtree(work, ignore_errors=True)
        git.run(root, "worktree", "prune", check=False)
