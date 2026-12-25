"""Findings and their compact rendering.

Output is deliberately terse to keep model token use low, but every
finding keeps what is needed to act: file, line, rule, reason and fix.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from dataclasses import asdict, dataclass, replace

# The severity of a finding that was accepted and stays in the report (see accept.apply).
ACCEPTED = "accepted"
# The severity of a finding for a person to review. It fails nothing, under any setting.
NOTICE = "notice"
# How the message of a finding starts when an acceptance names it and does not count.
CLAIMED = "claimed as accepted by "
# The rule for a changed path that could not be inspected (see checks.not_checked).
NOT_CHECKED = "not-checked"
MASK = "***"


class OncePerStretch:
    """A pattern tried once in each unbroken stretch of the characters it can begin with.

    ``re`` tries a pattern again at every letter of a long stretch and reads to the end
    of it each time, so the time grows with the square of the length. ``run`` is the set
    that the pattern's beginning can stretch over, and ``start`` is what it can begin
    with. What must follow the beginning is never in ``run``, so if the first start in a
    stretch fails, every later one there would fail too: the matches are the same.
    A match must not end inside a stretch: the rest of that stretch is not tried.
    """

    def __init__(self, pattern: str, run: str, start: str, flags: int = 0) -> None:
        self._pattern = re.compile(pattern, flags)
        # No possessive or atomic groups: early versions of Python 3.11 miss matches with them.
        self._place = re.compile(rf"(?<!{run}){run}*?(?={start})", flags)

    def finditer(self, text: str) -> Iterator[re.Match[str]]:
        at = 0
        while place := self._place.search(text, at):
            # Matching in the whole text, so the pattern still sees what stands before.
            match = self._pattern.match(text, place.end())
            if match:
                yield match
            at = match.end() if match else place.end() + 1

    def search(self, text: str) -> re.Match[str] | None:
        return next(self.finditer(text), None)

    def sub(self, template: str, text: str) -> str:
        parts, at = [], 0
        for match in self.finditer(text):
            parts += [text[at : match.start()], match.expand(template)]
            at = match.end()
        return "".join([*parts, text[at:]])


# What the scheme of a URL can stretch over and begin with, for OncePerStretch with re.I.
URL_RUN, URL_START = r"[a-z0-9+.-]", r"\b[a-z]"
_URL_USER = OncePerStretch(r"\b([a-z][a-z0-9+.-]*://)[^/\s?#'\"<>]*@", URL_RUN, URL_START, re.I)


def _printable(text: str) -> str:
    """A carriage return, line break or escape sequence in a change's own text must
    not overwrite or conceal the line where it is read."""
    return "".join(c if c.isprintable() else f"\\x{ord(c):02x}" for c in text)


def shown(text: str) -> str:
    """Text a config or a change wrote, safe to print on a line of its own."""
    return _printable(mask(text))


def mask(text: str) -> str:
    """Text with any URL's user part, and anything the secret scan knows as a key, masked."""
    from clerk_of_works.checks.secrets import PATTERNS  # secrets imports this module

    text = _URL_USER.sub(rf"\1{MASK}@", text)
    for _kind, pattern in PATTERNS:
        text = pattern.sub(MASK, text)
    return text


def _masked(finding: Finding) -> Finding:
    return replace(finding, message=mask(finding.message), fix=mask(finding.fix))


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str  # "block", "warn" or NOTICE; ACCEPTED once accepted, where it stays listed
    message: str
    path: str = ""
    line: int = 0
    fix: str = ""
    fingerprint: str = ""  # stable id a person can accept once (see accept.py)
    # For rule not-checked: the check that could not finish, why (a fixed list of
    # reasons), and how much of the scope it read: "partial" or "none".
    check: str = ""
    reason: str = ""
    completeness: str = ""

    @property
    def always_listed(self) -> bool:
        """Never grouped away in a long report: it is listed so that it is read."""
        return self.severity in (ACCEPTED, NOTICE) or self.message.startswith(CLAIMED)

    def render(self, show_id: bool = False) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        prefix = f"{where} " if where else ""
        fix = f" | fix: {mask(self.fix)}" if self.fix else ""
        ident = f" | id: {self.fingerprint}" if show_id and self.fingerprint else ""
        line = f"{prefix}[{self.severity}] {self.rule}: {mask(self.message)}{fix}{ident}"
        return _printable(line)  # paths and messages can hold a change's own text


MARKER_STATUS = "unapproved"  # nothing in a branch can approve a marker (see #135)


@dataclass(frozen=True)
class AllowMarker:
    """A secret-allow marker a change adds. Information for a reviewer, never a finding:
    it has no severity and no exit code. It holds the names of the secret formats on
    the line and nothing of the line itself."""

    path: str
    line: int
    kinds: tuple[str, ...] = ()

    def render(self) -> str:
        what = ", ".join(f"{kind} pattern" for kind in self.kinds) or "no pattern detected"
        return _printable(f"{self.path}:{self.line} ({what})")

    def as_dict(self) -> dict:
        return {**asdict(self), "kinds": list(self.kinds), "status": MARKER_STATUS}


def render_markers(markers: list[AllowMarker], verb: str = "added") -> str:
    """One line for the summary, or "" with no markers."""
    if not markers:
        return ""
    noun = "marker" if len(markers) == 1 else "markers"
    listed = ", ".join(m.render() for m in markers)
    return f"clerk: {len(markers)} secret-allow {noun} {verb}, {MARKER_STATUS}: {listed}"


def _counts(findings: list[Finding]) -> str:
    blocks = sum(1 for f in findings if f.severity == "block")
    accepted = sum(1 for f in findings if f.severity == ACCEPTED)
    notices = sum(1 for f in findings if f.severity == NOTICE)
    tail = f", {notices} to review" if notices else ""
    tail += f", {accepted} accepted" if accepted else ""
    return f"{blocks} blocking, {len(findings) - blocks - accepted - notices} warnings{tail}"


def render_text(
    findings: list[Finding],
    checks_run: int,
    show_ids: bool = False,
    files_checked: int = 0,
    lines_checked: int = 0,
) -> str:
    scope = ""
    if files_checked:
        f_word = "file" if files_checked == 1 else "files"
        l_word = "added line" if lines_checked == 1 else "added lines"
        scope = f" ({files_checked} {f_word}, {lines_checked} {l_word})"
    if not findings:
        return f"clerk: {checks_run} checks passed{scope}"
    lines = [f.render(show_ids and f.severity == "block") for f in findings]
    lines.append(f"clerk: {_counts(findings)}{scope}")
    return "\n".join(lines)


def render_summary(findings: list[Finding], checks_run: int, top: int = 3) -> str:
    """Grouped view for large audits, so a legacy codebase is not a wall of text."""
    if not findings:
        return render_text(findings, checks_run)
    in_full = [f for f in findings if f.always_listed]
    by_rule: dict[str, list[Finding]] = {}
    for finding in findings:
        if not finding.always_listed:
            by_rule.setdefault(finding.rule, []).append(finding)
    lines = []
    for rule, items in sorted(by_rule.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        files: dict[str, int] = {}
        for item in items:
            files[item.path or "(change)"] = files.get(item.path or "(change)", 0) + 1
        worst = sorted(files.items(), key=lambda kv: -kv[1])[:top]
        where = ", ".join(f"{path} ({n})" for path, n in worst)
        lines.append(f"[{items[0].severity}] {rule}: {len(items)} findings, most in {where}")
    lines.extend(f.render() for f in in_full)
    lines.append(f"clerk: {_counts(findings)} (summary view)")
    return "\n".join(lines)


def _as_dict(finding: Finding) -> dict:
    """A finding for JSON. Only a not-checked finding has check, reason and completeness."""
    doc = asdict(_masked(finding))
    return {k: v for k, v in doc.items() if v or k not in ("check", "reason", "completeness")}


def render_json(
    findings: list[Finding],
    checks_run: int,
    files_checked: int = 0,
    lines_checked: int = 0,
    markers: list[AllowMarker] | None = None,
) -> str:
    doc: dict = {
        "checks_run": checks_run,
        "files_checked": files_checked,
        "lines_checked": lines_checked,
        "findings": [_as_dict(f) for f in findings],
        "allow_markers": [m.as_dict() for m in markers or []],
    }
    return json.dumps(doc, indent=2)


SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
_LEVELS = {"block": "error", "warn": "warning", NOTICE: "note", ACCEPTED: "note"}


def _sarif_result(finding: Finding) -> dict:
    finding = _masked(finding)
    location: dict = {"artifactLocation": {"uri": finding.path or "."}}
    if finding.line:
        location["region"] = {"startLine": finding.line}
    text = finding.message + (f" Fix: {finding.fix}" if finding.fix else "")
    return {
        "ruleId": finding.rule,
        "level": _LEVELS.get(finding.severity, "note"),
        "message": {"text": text},
        "locations": [{"physicalLocation": location}],
    }


def _sarif_notification(marker: AllowMarker, verb: str) -> dict:
    """A marker as a tool notification: SARIF's place for what is reported but is no result."""
    location = {"artifactLocation": {"uri": marker.path}, "region": {"startLine": marker.line}}
    return {
        "descriptor": {"id": "secret-allow-marker"},
        "level": "note",
        "message": {"text": render_markers([marker], verb).removeprefix("clerk: ")},
        "locations": [{"physicalLocation": location}],
    }


def render_sarif(
    findings: list[Finding],
    rules: dict[str, dict[str, str]],
    version: str,
    markers: list[AllowMarker] | None = None,
    verb: str = "added",
) -> str:
    """SARIF 2.1.0, the format GitHub code scanning, Azure DevOps and many IDEs read."""
    used = sorted({f.rule for f in findings})
    descriptors = [
        {
            "id": rule,
            "shortDescription": {"text": rules.get(rule, {}).get("what", rule)},
            "fullDescription": {"text": rules.get(rule, {}).get("why", rule)},
            "help": {"text": rules.get(rule, {}).get("fix", f"clerk explain {rule}")},
        }
        for rule in used
    ]
    run = {
        "tool": {
            "driver": {
                "name": "clerk-of-works",
                "version": version,
                "informationUri": "https://github.com/clerk-of-works-org/clerk-of-works",
                "rules": descriptors,
            }
        },
        "results": [_sarif_result(f) for f in findings],
    }
    if markers:
        notes = [_sarif_notification(m, verb) for m in markers]
        run["invocations"] = [{"executionSuccessful": True, "toolExecutionNotifications": notes}]
    return json.dumps({"$schema": SARIF_SCHEMA, "version": "2.1.0", "runs": [run]}, indent=2)


_CODEQUALITY_SEVERITY = {"block": "critical", "warn": "minor", NOTICE: "info", ACCEPTED: "info"}


def _codequality_note(marker: AllowMarker, verb: str) -> dict:
    """The format holds issues only, so a marker is one at its lowest level, "info"."""
    text = render_markers([marker], verb).removeprefix("clerk: ")
    key = f"secret-allow-marker|{marker.path}|{marker.line}".encode()
    return {
        "description": text,
        "check_name": "secret-allow-marker",
        "fingerprint": hashlib.sha256(key).hexdigest(),
        "severity": "info",
        "location": {"path": marker.path or ".", "lines": {"begin": marker.line or 1}},
    }


def render_codequality(
    findings: list[Finding], markers: list[AllowMarker] | None = None, verb: str = "added"
) -> str:
    """GitLab Code Quality report (a subset of the CodeClimate format), free on every tier."""
    issues = [_codequality_note(m, verb) for m in markers or []]
    seen: dict[str, int] = {}
    for finding in sorted(map(_masked, findings), key=lambda f: (f.path or "", f.line or 0)):
        text = finding.message + (f" Fix: {finding.fix}" if finding.fix else "")
        # Stable across runs and line shifts; duplicates get an occurrence index.
        base = f"{finding.rule}|{finding.path}|{finding.message}"
        seen[base] = seen.get(base, 0) + 1
        key = f"{base}|{seen[base]}".encode()
        issues.append(
            {
                "description": text,
                "check_name": finding.rule,
                "fingerprint": hashlib.sha256(key).hexdigest(),
                "severity": _CODEQUALITY_SEVERITY.get(finding.severity, "info"),
                "location": {"path": finding.path or ".", "lines": {"begin": finding.line or 1}},
            }
        )
    return json.dumps(issues, indent=2)


def fails(finding: Finding, fail_on: str = "block") -> bool:
    """True if this finding should fail the check: blocks always, warnings when strict."""
    return finding.severity == "block" or (fail_on == "warn" and finding.severity == "warn")


def has_blocking(findings: list[Finding], fail_on: str = "block") -> bool:
    return any(fails(f, fail_on) for f in findings)


def render_junit(
    findings: list[Finding], checks_run: int, fail_on: str = "block", note: str = ""
) -> str:
    """JUnit XML, which Jenkins, GitLab, Azure DevOps and most CI systems display."""
    from xml.sax.saxutils import escape, quoteattr

    failing = [f for f in findings if fails(f, fail_on)]
    cases = []
    for f in map(_masked, findings):
        f = replace(
            f, path=_printable(f.path), message=_printable(f.message), fix=_printable(f.fix)
        )
        where = f"{f.path}:{f.line}" if f.line else (f.path or "change")
        name = quoteattr(f"{f.rule} {where}")
        detail = escape(f.message + (f" Fix: {f.fix}" if f.fix else ""))
        if fails(f, fail_on):
            sev = quoteattr(f.severity)
            msg = quoteattr(f.message)
            body = f"<failure message={msg} type={sev}>{detail}</failure>"
        else:
            body = f"<system-out>[{escape(f.severity)}] {detail}</system-out>"
        cases.append(
            f"    <testcase classname={quoteattr('clerk.' + f.rule)} name={name}>{body}</testcase>"
        )
    if not findings:
        cases.append(f'    <testcase classname="clerk" name="{checks_run} checks passed"/>')
    header = (
        f'  <testsuite name="clerk-of-works" tests="{max(len(findings), 1)}" '
        f'failures="{len(failing)}" errors="0">'
    )
    if note:  # information for the reader, such as added allow markers: not a test case
        cases.append(f"    <system-out>{escape(note)}</system-out>")
    return "\n".join(
        ['<?xml version="1.0" encoding="UTF-8"?>', "<testsuites>", header, *cases,
         "  </testsuite>", "</testsuites>"]
    )  # fmt: skip
