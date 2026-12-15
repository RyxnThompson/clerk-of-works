"""Red line: secrets must never enter the repository.

Findings never include the secret value, so a detected secret is not
copied into model context or CI logs.
"""

from __future__ import annotations

import math
import re
from collections import Counter

from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange

RULE = "secrets"
ALLOW_MARKER = "clerk:allow-secret"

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

# A quoted value assigned to a key. The key is judged by its name below, so
# `tokenUrl` and `clientSecretEnv` are not secrets but `DB_PASSWORD` is.
_ASSIGNMENT = re.compile(
    r"(?P<key>[A-Za-z_][\w.-]*)[\"']?\s*[:=]\s*[\"'](?P<value>[^\"'\s]{8,})[\"']"
)
# Normalised key names (lower case, letters and digits only) that hold secrets
# when they end the key, optionally followed by a word that still means the value.
_SECRET_KEYS = (
    "password", "passwd", "pwd", "secret", "token", "apikey", "accesskey", "privatekey",
    "clientsecret", "authtoken", "secretkey",
)  # fmt: skip
_VALUE_WORDS = ("", "value", "str", "string")
_PLACEHOLDER = re.compile(
    r"(?i)(example|sample|dummy|changeme|change_me|placeholder|your[_-]|xxx|\*\*\*|<"
    r"|\$\{|\$\(|\{\{|%s|redacted|test|fake|not-a-real|not-for-prod)"
)
# The name of an environment variable, such as IDP_CLIENT_SECRET, is not the secret.
_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$")
# A plain URL with no query string. Credentials in URLs have their own pattern above.
_PLAIN_URL = re.compile(r"^[a-z][a-z0-9+.-]*://[^@?\s]+$", re.I)


def _entropy(value: str) -> float:
    counts = Counter(value)
    return -sum(n / len(value) * math.log2(n / len(value)) for n in counts.values())


def _secret_key(key: str) -> str:
    """The secret word a key name ends with, or "" if it does not name a secret."""
    name = re.sub(r"[^a-z0-9]", "", key.lower())
    for word in _SECRET_KEYS:
        for tail in _VALUE_WORDS:
            if name.endswith(word + tail):
                return word
    return ""


def _looks_secret(value: str) -> bool:
    if _PLACEHOLDER.search(value) or _ENV_NAME.match(value) or _PLAIN_URL.match(value):
        return False
    return _entropy(value) >= 3.0


def scan_line(text: str) -> str | None:
    """Return the kind of secret found in a line, or None."""
    if ALLOW_MARKER in text:
        return None
    for kind, pattern in PATTERNS:
        match = pattern.search(text)
        if match and not _PLACEHOLDER.search(match.group(0)):
            return kind
    for match in _ASSIGNMENT.finditer(text):
        word = _secret_key(match.group("key"))
        if word and _looks_secret(match.group("value")):
            return f"hard-coded {word}"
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
