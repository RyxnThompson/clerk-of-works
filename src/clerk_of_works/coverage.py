"""Diff coverage: how much of the changed code do the tests actually run?

Whole-codebase coverage punishes teams for old code and hides new gaps, so
the clerk judges only the lines a change adds. It reads the report that
the project's own test tool already writes, so it works for most stacks:

- Cobertura XML (coverage.py, Jest, coverlet for .NET, many others)
- JaCoCo XML (Java and Kotlin)
- LCOV (JavaScript, TypeScript, Rust, Go via converters, C and C++)

Thresholds follow Google's guidance: 60% acceptable, 75% commendable.
Coverage only shows code was run, not that it was checked (Inozemtseva and
Holmes, 2014), which is why the clerk pairs it with mutation testing and
the test-weakening check.
"""

from __future__ import annotations

import ast
import os
import re
import types
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath

from clerk_of_works.checks.quality import CODE_SUFFIXES
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange, run
from clerk_of_works.paths import matches_any


class Report(dict[str, dict[int, bool]]):
    """File path -> {line number: covered}; its file, and Cobertura's <source> roots."""

    path: Path | None = None
    sources: tuple[str, ...] = ()


DEFAULT_REPORTS = (
    "coverage.xml",
    "lcov.info",
    "coverage/lcov.info",
    "coverage/cobertura-coverage.xml",
    "target/site/jacoco/jacoco.xml",
    "build/reports/jacoco/test/jacocoTestReport.xml",
)

# Markers that tell a coverage tool to skip code: coverage.py, istanbul, c8 and v8, LCOV and
# gcovr, and Rust's coverage attribute. Written as patterns so this file does not trip its
# own check. A marker inside a string is reported too: it is rare, and only warns.
EXCLUSION = re.compile(
    r"pragma:?\s*no\s*cover|\b(?:istanbul|c8|v8)\s+ignore\b"
    r"|(?:LCOV|GCOVR)_EXCL_(?:LINE|START|BR_LINE|BR_START)|coverage\(off\)"
    r"|ExcludeFromCode(?:Coverage)|@(?:\w+\.)*Generated\b",
    re.IGNORECASE,
)
# Coverage settings files, and the keys in them that leave code out of the report.
# Shared files count only inside a coverage section, since other tools use `exclude` too.
SETTINGS = (".coveragerc", ".nycrc", ".c8rc")
SHARED_SETTINGS = ("setup.cfg", "tox.ini", "pyproject.toml")
EXCLUDE_KEYS = {"omit", "exclude", "exclude_lines", "exclude_also", "coveragePathIgnorePatterns"}
KEY = re.compile(r"""\s*(?:"([\w.-]+)"|'([\w.-]+)'|([\w.-]+))\s*[=:]""")
ENTRY = re.compile(r"""[^\s,;"'`\[\]{}()]+""")
SECTION = re.compile(r"\s*\[+([^\]]+)\]+\s*$")
# Top-level TypeScript lines that compile away, and so are never in a report.
TYPE_ONLY = re.compile(
    r"(?:export\s+)?(?:declare|type|interface)\s|import\s+type\s|//|/\*|\*|\}|\s*$"
)


class ReportError(Exception):
    pass


def find_report(root: Path, config: Config) -> Path:
    configured = config.section("coverage")["report"]
    for rel in [configured] if configured else DEFAULT_REPORTS:
        if (root / rel).is_file():
            return root / rel
    tried = configured or ", ".join(DEFAULT_REPORTS)
    raise ReportError(f"no coverage report found (looked for {tried})")


def _cobertura(tree: ET.Element) -> Report:
    report = Report()
    report.sources = tuple((s.text or "").strip() for s in tree.iter("source") if s.text)
    for cls in tree.iter("class"):
        lines = report.setdefault(cls.get("filename", "").replace("\\", "/"), {})
        for line in cls.iter("line"):
            number = int(line.get("number", "0"))
            lines[number] = lines.get(number, False) or int(line.get("hits", "0")) > 0
    return report


def _jacoco(tree: ET.Element) -> Report:
    report = Report()
    for package in tree.iter("package"):
        for source in package.iter("sourcefile"):
            name = f"{package.get('name', '')}/{source.get('name', '')}".lstrip("/")
            report[name] = {
                int(line.get("nr", "0")): int(line.get("ci", "0")) > 0
                for line in source.iter("line")
            }
    return report


def _lcov(text: str) -> Report:
    report = Report()
    current: dict[int, bool] | None = None
    for raw in text.splitlines():
        if raw.startswith("SF:"):
            current = report.setdefault(raw[3:].strip().replace("\\", "/"), {})
        elif raw.startswith("DA:") and current is not None:
            number, hits = raw[3:].split(",")[:2]
            current[int(number)] = current.get(int(number), False) or int(hits) > 0
        elif raw.startswith("end_of_record"):
            current = None
    return report


def load_report(path: Path) -> Report:
    """Read a report, or fail: a report the clerk cannot recognise is never read as empty."""
    text = path.read_bytes().decode("utf-8-sig", errors="replace")
    try:
        if text.lstrip().startswith("<"):
            # Reports come from the project's own test run. The bundled expat parser
            # rejects entity-expansion ("billion laughs") attacks since Python 3.7.1,
            # and the clerk requires 3.11+.
            tree = ET.fromstring(text)
            parse = {"coverage": _cobertura, "report": _jacoco}.get(tree.tag)
            if parse is None:
                raise ValueError(f"<{tree.tag}> is not a Cobertura or JaCoCo report")
            report = parse(tree)
        elif any(line.startswith("SF:") for line in text.splitlines()):
            report = _lcov(text)
        else:
            raise ValueError("not a Cobertura, JaCoCo or LCOV report")
    except (ET.ParseError, ValueError) as exc:
        raise ReportError(f"cannot read {path.name}: {exc}") from exc
    report.path = path
    return report


def report_key(report: Report, rel: str) -> str | None:
    """Reports use absolute, package or source-root paths; match on path endings."""
    if rel in report:
        return rel
    for key in report:
        if key.endswith("/" + rel) or rel.endswith("/" + key.lstrip("./")):
            return key
    return None


def lookup(report: Report, rel: str) -> dict[int, bool] | None:
    key = report_key(report, rel)
    return None if key is None else report[key]


def _ranges(numbers: list[int]) -> str:
    spans: list[str] = []
    start = prev = numbers[0]
    for n in [*numbers[1:], 0]:
        if n != prev + 1:
            spans.append(str(start) if start == prev else f"{start}-{prev}")
            start = n
        prev = n
    return ",".join(spans)


def _exclusions(change: FileChange) -> list[Finding]:
    """An exclusion added on a changed line hides that code from the gate, so say so."""
    return [
        Finding(
            "diff-coverage",
            "warn",
            "coverage exclusion added, so these lines are never measured",
            path=change.path,
            line=number,
            fix="remove it and test the code, or say in review why it cannot be tested",
        )
        for number, text in change.added
        if EXCLUSION.search(text)
    ]


def _context(lines: list[str], number: int, text: str) -> tuple[str, str]:
    """The key an added settings line belongs to, and the section it sits in."""
    key = ""
    for raw in [text, *reversed(lines[: number - 1])]:
        if not key and (match := KEY.match(raw)):
            key = next(group for group in match.groups() if group)
        if section := SECTION.match(raw):
            return key, section.group(1)
    return key, ""


def _entries(text: str) -> set[str]:
    """The values on a settings line, without its key, comments and brackets."""
    if text.lstrip().startswith(("#", ";", "//", "/*", "*")):
        return set()
    match = KEY.match(text)
    return set(ENTRY.findall(text[match.end() if match else 0 :]))


def _settings_exclusions(change: FileChange, root: Path) -> list[Finding]:
    """An omit added in coverage settings hides whole files from the gate."""
    name = PurePosixPath(change.path).name
    jest = name.startswith("jest.config.")
    own = name in SETTINGS or name.startswith((".nycrc.", ".c8rc."))
    if not (jest or own or name in SHARED_SETTINGS):
        return []
    try:
        lines = (root / change.path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    found = []
    old = {entry for text in change.removed for entry in _entries(text)}
    for number, text in change.added:
        key, section = _context(lines, number, text)
        wanted = key == "coveragePathIgnorePatterns" if jest else key in EXCLUDE_KEYS
        new = _entries(text) - old
        if new and wanted and (name not in SHARED_SETTINGS or "coverage" in section):
            found.append(number)
    return [
        Finding(
            "diff-coverage",
            "warn",
            "coverage exclusion added in coverage settings, so this code is never measured",
            path=change.path,
            line=number,
            fix="remove it, or have a person agree the exclusion in review",
        )
        for number in found
    ]


def _anchors(changes: list[FileChange], report: Report, root: Path) -> set[tuple[str, str]]:
    """Pairs of (path prefix, report key prefix) that map repository paths to report keys.

    Taken from changed files the report lists, or else from report keys whose ending is a
    file in the repository. With neither, where the report's root lies is unknown.
    """
    anchors = set()
    for change in changes:
        key = report_key(report, change.path)
        if key is None:
            continue
        tail = change.path if key.endswith(change.path) else key.lstrip("./")
        anchors.add((change.path[: len(change.path) - len(tail)], key[: len(key) - len(tail)]))
    if anchors:
        return anchors
    for key in report:
        parts = PurePosixPath(key).parts
        for start in range(len(parts)):
            rest = "/".join(parts[start:])
            if not rest.startswith("/") and (root / rest).is_file():
                anchors.add(("", key[: len(key) - len(rest)]))
                break
    return anchors


def _runnable(change: FileChange) -> bool:
    """Could any added line run? Type-only TypeScript and Go without a func never do."""
    top = [text for _, text in change.added if text[:1] not in (" ", "\t")]
    if change.path.endswith(".d.ts"):
        return False
    if change.path.endswith(".go"):
        return any(text.startswith("func") for text in top)
    if change.path.endswith((".ts", ".tsx")):
        return any(not TYPE_ONLY.match(text) for text in top)
    return True


def _ends(key: str, path: str) -> bool:
    """Could report entry ``key`` be the file at ``path``, judged by how the paths end?"""
    key = key.lstrip("./")
    return key == path or key.endswith("/" + path) or path.endswith("/" + key)


def _placements(report: Report, root: Path) -> dict[str, set[str]]:
    """The files each entry lands on, joined onto the repository root or a <source> root."""
    found: dict[str, set[str]] = {}
    base = root.resolve()
    for source in ("", *getattr(report, "sources", ())):
        for key in report:
            path = (base / source / key).resolve()
            if path.is_relative_to(base) and path.is_file():
                found.setdefault(key, set()).add(path.relative_to(base).as_posix())
    return found


def _entry(
    report: Report, rel: str, placed: dict[str, set[str]], files: list[str]
) -> tuple[str | None, list[str]]:
    """The entry credited to ``rel``, or the rivals that make the match not unique: among
    exact placements, entries that end like ``rel`` and repository files that end alike."""
    exact = [key for key, paths in placed.items() if rel in paths]
    if exact:
        rivals = sorted({*exact[1:], *placed[exact[0]]} - {rel})
        return (exact[0], []) if not rivals else (None, rivals)
    entries = [key for key in report if key not in placed and _ends(key, rel)]
    if len(entries) != 1:
        return None, entries
    alike = [f for f in files if _ends(entries[0], f)]
    return (entries[0], []) if len(alike) <= 1 else (None, alike)


def _stale(report: Report, root: Path) -> list[Finding]:
    """A report older than the head commit may measure older code."""
    path = getattr(report, "path", None)
    head = run(root, "log", "-1", "--format=%ct", check=False).strip() if path else ""
    if path is None or not head.isdigit() or int(head) <= path.stat().st_mtime:
        return []
    name = Path(os.path.relpath(path.resolve(), root.resolve())).as_posix()
    hours = (int(head) - path.stat().st_mtime) / 3600  # rounded, so the message is stable
    message = f"coverage report {name} was written {hours:.0f} h before the head commit"
    return [
        Finding(
            "diff-coverage",
            "warn",
            message + ", so it may not measure this code",
            path=name,
            fix="run the tests again to write a fresh report",
        )
    ]


def _statements(path: Path) -> dict[int, int] | None:
    """Each code line of a Python file mapped to the first line of the innermost statement
    holding it, which is the line coverage tools record. Comments, blank lines, docstrings,
    `else:` lines and statements Python makes no code for map to nothing. None if absent."""
    try:
        tree = ast.parse(path.read_bytes())  # SyntaxError and ValueError go to the caller
    except OSError:
        return None
    first: dict[int, int] = {}
    for node in ast.walk(tree):
        bare = isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
        if not isinstance(node, (ast.stmt, ast.ExceptHandler)) or bare:
            continue
        start = min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", []))])
        body = getattr(node, "body", None)
        end = body[0].lineno - 1 if body else node.end_lineno or node.lineno
        first.update((n, start) for n in range(start, end + 1))  # inner statements come later
    runs = _compiled(compile(tree, str(path), "exec"))  # `global`, dead branches: no code
    return {n: start for n, start in first.items() if start in runs}


def _compiled(code: types.CodeType) -> set[int]:
    """The lines Python makes code for, which are the lines coverage tools can record."""
    lines = {line for _, _, line in code.co_lines() if line}
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            lines |= _compiled(const)
    return lines


def _measured(change: FileChange, lines: dict[int, bool], root: Path) -> tuple[dict, str]:
    """The changed lines the report measures, {line: covered}, and why the rest are not."""
    try:
        first = _statements(root / change.path) if change.path.endswith(".py") else None
    except (SyntaxError, ValueError):
        return {}, "it does not parse as Python, so its lines cannot be matched to the report"
    if first is None:
        hits = {n: lines[n] for n, _ in change.added if n in lines}
        why = "the report measures none of its changed lines, and Clerk cannot tell"
        return hits, "" if hits else why + " code from comments in this language"
    code = [n for n, _ in change.added if n in first]
    hits = {n: lines[first[n]] for n in code if first[n] in lines}
    if len(hits) == len(code):
        return hits, ""
    return hits, (
        f"the report measures {len(hits)} of its {len(code)} changed code lines;"
        " the rest are excluded, or the report is of other code"
    )


def _not_checked(change: FileChange, reason: str, fix: str) -> Finding:
    message = f"coverage not checked: {reason}"
    return Finding("diff-coverage", "warn", message, change.path, change.added[0][0], fix)


AMBIGUOUS_FIX = "write report paths from the repository root, or give <source> roots"
REPORT_FIX = "remove coverage exclusions from these lines and test them, or write the report again"


def _judge(
    change: FileChange, report: Report, key: str | None, rivals: list[str], config: Config
) -> tuple[list[Finding], dict[int, bool]]:
    """Findings for one changed code file, and its measured changed lines."""
    if rivals:
        reason = f"it matches more than one report entry or file ({', '.join(rivals)})"
        return [_not_checked(change, reason, AMBIGUOUS_FIX)], {}
    if key is None:
        reason = "the report does not list it, though it lists other files of its kind"
        return [_not_checked(change, reason, "check the report covers it")], {}
    hits, reason = _measured(change, report[key], config.root)
    fix = "fix the syntax error" if reason.startswith("it does not parse") else REPORT_FIX
    return ([_not_checked(change, reason, fix)] if reason else []), hits


def _missing(
    change: FileChange, report: Report, severity: str, anchors: set[tuple[str, str]]
) -> Finding:
    """A file the report omits blocks if the report measures its kind in that exact folder."""
    path = PurePosixPath(change.path)
    keys = [PurePosixPath(key) for key in report]
    folders = {key.parent for key in keys if key.suffix == path.suffix}
    measured = _runnable(change) and any(
        PurePosixPath(kp + change.path[len(pp) :]).parent in folders
        for pp, kp in anchors
        if change.path.startswith(pp)
    )
    return Finding(
        "diff-coverage",
        severity if measured else "warn",
        "not in the coverage report, so no test loads this file",
        path=change.path,
        line=change.added[0][0],
        fix="add tests that import it, or regenerate the report and check it covers this file",
    )


def diff_coverage(changes: list[FileChange], report: Report, config: Config) -> list[Finding]:
    settings = config.section("coverage")
    severity = config.severity("diff-coverage")
    if severity == "off":
        return []
    covered = total = 0
    gaps: list[tuple[str, list[int]]] = []
    findings = _stale(report, config.root)
    anchors = _anchors(changes, report, config.root)
    placed = _placements(report, config.root)
    files = run(config.root, "ls-files", "-z", check=False).split("\0")
    paths = config.section("paths")
    for change in changes:
        if change.deleted or not change.added or matches_any(change.path, paths["tests"]):
            continue
        findings += _settings_exclusions(change, config.root)
        key, rivals = _entry(report, change.path, placed, files)
        known = change.path.endswith(CODE_SUFFIXES)
        suffix = PurePosixPath(change.path).suffix
        kind = suffix and any(PurePosixPath(k).suffix == suffix for k in report)
        if not (known or key or rivals or kind):  # a kind the report measures, or code
            continue
        findings += _exclusions(change)
        if known and key is None and not rivals:
            findings.append(_missing(change, report, severity, anchors))
            continue
        found, hits = _judge(change, report, key, rivals, config)
        findings += found
        missed = sorted(n for n, hit in hits.items() if not hit)
        covered += len(hits) - len(missed)
        total += len(hits)
        if missed:
            gaps.append((change.path, missed))
    if total < settings["min_lines"] or total == 0:
        return findings
    percent = round(100 * covered / total)
    if percent >= settings["warn_below"]:
        return findings
    level = severity if percent < settings["block_below"] else "warn"
    where = "; ".join(f"{path}:{_ranges(nums)}" for path, nums in gaps[:5])
    more = f" and {len(gaps) - 5} more files" if len(gaps) > 5 else ""
    findings.insert(
        0,
        Finding(
            "diff-coverage",
            level,
            f"{percent}% of changed lines are tested ({covered}/{total}); untested: {where}{more}",
            path=gaps[0][0],
            line=gaps[0][1][0],
            fix=f"add tests that run and check these lines (aim for {settings['warn_below']}%+)",
        ),
    )
    return findings
