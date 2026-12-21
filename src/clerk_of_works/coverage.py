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
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath

from clerk_of_works.checks.quality import CODE_SUFFIXES
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange, run
from clerk_of_works.paths import matches_any


class Report(dict[str, dict[int, bool]]):
    """File path -> {line number: covered}, with the file it was read from and, for
    Cobertura, the source roots its paths are relative to."""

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
# Lines no coverage tool measures in any language: blank lines and comments.
COMMENT = ("#", "//", "/*", "*", "--", ";", "'''", '"""', "<!--")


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


def _placed(report: Report, root: Path) -> dict[str, str]:
    """Repository paths of the report's entries, joined exactly onto its source roots
    (Cobertura's <source>) or the repository root: no guessing from path endings."""
    found: dict[str, str] = {}
    base = root.resolve()
    for source in ("", *getattr(report, "sources", ())):
        for key in report:
            path = (base / source / key).resolve()
            if path.is_relative_to(base) and path.is_file():
                found.setdefault(path.relative_to(base).as_posix(), key)
    return found


def _match(
    changes: list[FileChange], report: Report, root: Path, tests: list[str]
) -> tuple[dict[str, str | None], dict[str, list[str]]]:
    """The report entry for each changed file that is not a test, and the entries more
    than one changed file could be. An entry placed exactly is credited only to that
    file; one found by its ending is credited to none of the files that share it."""
    placed = _placed(report, root)
    taken = set(placed.values())
    keys: dict[str, str | None] = {}
    by_key: dict[str, list[str]] = {}
    for change in changes:
        if change.deleted or not change.added or matches_any(change.path, tests):
            continue
        key = placed.get(change.path) or report_key(report, change.path)
        keys[change.path] = None if key in taken and placed.get(change.path) != key else key
        if keys[change.path] is not None:
            by_key.setdefault(key, []).append(change.path)
    shared = {key: paths for key, paths in by_key.items() if len(paths) > 1}
    for paths in shared.values():
        for path in paths:
            del keys[path]
    return keys, shared


def _ambiguous(shared: dict[str, list[str]], report: Report, severity: str) -> list[Finding]:
    if severity == "off":
        return []
    return [
        Finding(
            "diff-coverage",
            severity,
            f"coverage not checked: report entry {key} could be any of {', '.join(paths)},"
            f" so it is credited to none of them{_describe(report)}",
            path=paths[0],
            fix="write the report with paths relative to the repository root, or with"
            " <source> roots, so each entry names one file",
        )
        for key, paths in shared.items()
    ]


def _describe(report: Report) -> str:
    """Which report was read, and how old it is."""
    path = getattr(report, "path", None)
    if path is None:
        return ""
    seconds = max(0, time.time() - path.stat().st_mtime)
    return f" (read {path}, written {_age(seconds)} ago)"


def _age(seconds: float) -> str:
    for size, unit in ((86400, "days"), (3600, "h"), (60, "min")):
        if seconds >= size:
            return f"{int(seconds // size)} {unit}"
    return f"{int(seconds)} s"


def _stale(report: Report, root: Path, severity: str) -> list[Finding]:
    """A report older than the head commit may measure older code."""
    path = getattr(report, "path", None)
    if path is None or severity == "off":
        return []
    head = run(root, "log", "-1", "--format=%ct", check=False).strip()
    if not head.isdigit():
        return []
    behind = int(head) - path.stat().st_mtime
    if behind <= 0:
        return []
    return [
        Finding(
            "diff-coverage",
            "warn",
            f"coverage report {path} was written {_age(behind)} before the head commit,"
            " so it may not measure this code",
            fix="run the tests again to write a fresh report",
        )
    ]


def _unmeasured(change: FileChange, lines: dict[int, bool], root: Path) -> list[int]:
    """Changed lines that look like code yet the report does not measure."""
    if not _runnable(change):
        return []
    docs = _docstrings(root / change.path) if change.path.endswith(".py") else set()
    return [
        number
        for number, text in change.added
        if number not in lines
        and number not in docs
        and text.strip()
        and not text.strip().startswith(COMMENT)
    ]


def _docstrings(path: Path) -> set[int]:
    """Line numbers of a Python file's docstrings, which coverage tools never measure."""
    try:
        tree = ast.parse(path.read_bytes())
    except (OSError, SyntaxError, ValueError):
        return set()
    return {
        number
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
        for number in range(node.lineno, (node.end_lineno or node.lineno) + 1)
    }


def _not_measured(
    changes: list[FileChange],
    keys: dict[str, str | None],
    report: Report,
    config: Config,
    measured: int,
) -> list[Finding]:
    """Changed code lines in files the report lists, none of them measured: no pass."""
    severity = config.severity("diff-coverage")
    if measured or severity == "off":
        return []
    unmeasured = [
        (change.path, number)
        for change in changes
        if keys.get(change.path) and change.path.endswith(CODE_SUFFIXES)
        for number in _unmeasured(change, report[keys[change.path] or ""], config.root)
    ]
    if not unmeasured:
        return []
    files = sorted({path for path, _ in unmeasured})
    finding = Finding(
        "diff-coverage",
        severity,
        f"coverage not checked: the report lists {', '.join(files)} but measures"
        f" none of the {len(unmeasured)} changed code lines{_describe(report)}",
        path=unmeasured[0][0],
        line=unmeasured[0][1],
        fix="remove coverage exclusions from these lines and test them, or write"
        " the report again from this commit's tests",
    )
    return [finding]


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
    covered = total = 0
    gaps: list[tuple[str, list[int]]] = []
    findings: list[Finding] = []
    anchors = _anchors(changes, report, config.root)
    keys, shared = _match(changes, report, config.root, config.section("paths")["tests"])
    findings += _ambiguous(shared, report, severity) + _stale(report, config.root, severity)
    for change in changes:
        if change.path not in keys:
            continue
        code = severity != "off" and change.path.endswith(CODE_SUFFIXES)
        if severity != "off":
            findings += _settings_exclusions(change, config.root)
        if code:
            findings += _exclusions(change)
        lines = report.get(keys[change.path])  # None when not listed
        if lines is None:
            if code:
                findings.append(_missing(change, report, severity, anchors))
            continue
        executable = [n for n, _ in change.added if n in lines]
        missed = [n for n in executable if not lines[n]]
        covered += len(executable) - len(missed)
        total += len(executable)
        if missed:
            gaps.append((change.path, missed))
    findings[:0] = _not_measured(changes, keys, report, config, total)
    if severity == "off" or total < settings["min_lines"] or total == 0:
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
