"""Red line: secrets must never enter the repository.

Findings never include the secret value, so a detected secret is not
copied into model context or CI logs.
"""

from __future__ import annotations

import math
import re
from collections import Counter

from harness.config import Config
from harness.findings import Finding
from harness.git import FileChange

RULE = "secrets"
ALLOW_MARKER = "harness:allow-secret"

PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private key", re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----")),
    ("AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    (
        "GitHub token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})\b"),
    ),
    ("GitLab token", re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}\b")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Stripe live key", re.compile(r"\b(?:sk|rk)_live_[0-9A-Za-z]{20,}\b")),
    ("Azure storage key", re.compile(r"AccountKey=[A-Za-z0-9+/]{40,}={0,2}")),
    (
        "JSON web token",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    ),
    (
        "credentials in URL",
        re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@'\"]+:([^@\s/'\"$<{]{3,})@[^\s'\"]+", re.I),
    ),
]

_ASSIGNMENT = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key"
    r"|client[_-]?secret|auth[_-]?token)\w*[\"']?\s*[:=]\s*[\"']([^\"'\s]{8,})[\"']"
)
_PLACEHOLDER = re.compile(
    r"(?i)(example|sample|dummy|changeme|change_me|placeholder|your[_-]|xxx|\*\*\*|<|\$\{|\{\{|%s|redacted|test|fake|not-a-real)"
)


def _entropy(value: str) -> float:
    counts = Counter(value)
    return -sum(n / len(value) * math.log2(n / len(value)) for n in counts.values())


def scan_line(text: str) -> str | None:
    """Return the kind of secret found in a line, or None."""
    if ALLOW_MARKER in text:
        return None
    for kind, pattern in PATTERNS:
        match = pattern.search(text)
        if match and not _PLACEHOLDER.search(match.group(0)):
            return kind
    match = _ASSIGNMENT.search(text)
    if match:
        value = match.group(2)
        if not _PLACEHOLDER.search(value) and _entropy(value) >= 3.0:
            return f"hard-coded {match.group(1).lower()}"
    return None


def scan_text(path: str, lines: list[tuple[int, str]]) -> list[Finding]:
    findings = []
    for line_no, text in lines:
        kind = scan_line(text)
        if kind:
            findings.append(
                Finding(
                    rule=RULE,
                    severity="block",
                    message=f"possible {kind} (value withheld)",
                    path=path,
                    line=line_no,
                    fix="remove it, load from a secret manager or env var, rotate it if real",
                )
            )
    return findings


def check(changes: list[FileChange], config: Config) -> list[Finding]:
    findings: list[Finding] = []
    for change in changes:
        if not change.deleted:
            findings.extend(scan_text(change.path, change.added))
    return findings
