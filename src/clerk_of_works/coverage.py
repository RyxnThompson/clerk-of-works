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

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from clerk_of_works.checks.quality import CODE_SUFFIXES
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange
from clerk_of_works.paths import matches_any

Report = dict[str, dict[int, bool]]  # file path -> {line number: covered}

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
    r"|(?:LCOV|GCOVR)_EXCL_(?:LINE|START|BR_LINE|BR_START)|coverage\(off\)",
    re.IGNORECASE,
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
    report: Report = {}
    for cls in tree.iter("class"):
        lines = report.setdefault(cls.get("filename", "").replace("\\", "/"), {})
        for line in cls.iter("line"):
            number = int(line.get("number", "0"))
            lines[number] = lines.get(number, False) or int(line.get("hits", "0")) > 0
    return report


def _jacoco(tree: ET.Element) -> Report:
    report: Report = {}
    for package in tree.iter("package"):
        for source in package.iter("sourcefile"):
            name = f"{package.get('name', '')}/{source.get('name', '')}".lstrip("/")
            report[name] = {
                int(line.get("nr", "0")): int(line.get("ci", "0")) > 0
                for line in source.iter("line")
            }
    return report


def _lcov(text: str) -> Report:
    report: Report = {}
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
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        if text.lstrip().startswith("<"):
            # Reports come from the project's own test run. The bundled expat parser
            # rejects entity-expansion ("billion laughs") attacks since Python 3.7.1,
            # and the clerk requires 3.11+.
            tree = ET.fromstring(text)
            return _jacoco(tree) if tree.tag == "report" else _cobertura(tree)
        return _lcov(text)
    except (ET.ParseError, ValueError) as exc:
        raise ReportError(f"cannot read {path.name}: {exc}") from exc


def lookup(report: Report, rel: str) -> dict[int, bool] | None:
    """Reports use absolute, package or source-root paths; match on path endings."""
    if rel in report:
        return report[rel]
    for key, lines in report.items():
        if key.endswith("/" + rel) or rel.endswith("/" + key.lstrip("./")):
            return lines
    return None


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


def _measured(path: str, key: str) -> bool:
    """Does the report entry ``key`` show that files like ``path`` are measured?"""
    mine, theirs = Path(path), Path(key.lstrip("./"))
    if mine.suffix != theirs.suffix:
        return False
    here, there = mine.parent.as_posix(), theirs.parent.as_posix()
    return here == there or here.endswith("/" + there) or there.endswith("/" + here)


def _missing(path: str, report: Report, severity: str) -> Finding:
    """A file the report omits blocks if the report measures its kind in its folder."""
    measured = any(_measured(path, key) for key in report)
    return Finding(
        "diff-coverage",
        severity if measured else "warn",
        "not in the coverage report, so no test loads this file",
        path=path,
        fix="add tests that import it, or regenerate the report and check it covers this file",
    )


def diff_coverage(changes: list[FileChange], report: Report, config: Config) -> list[Finding]:
    settings = config.section("coverage")
    paths = config.section("paths")
    severity = config.severity("diff-coverage")
    covered = total = 0
    gaps: list[tuple[str, list[int]]] = []
    findings: list[Finding] = []
    for change in changes:
        if change.deleted or not change.added or matches_any(change.path, paths["tests"]):
            continue
        code = severity != "off" and change.path.endswith(CODE_SUFFIXES)
        if code:
            findings += _exclusions(change)
        lines = lookup(report, change.path)
        if lines is None:
            if code:
                findings.append(_missing(change.path, report, severity))
            continue
        executable = [n for n, _ in change.added if n in lines]
        missed = [n for n in executable if not lines[n]]
        covered += len(executable) - len(missed)
        total += len(executable)
        if missed:
            gaps.append((change.path, missed))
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
