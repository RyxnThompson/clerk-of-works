"""Red line: secrets must never enter the repository.

Findings never include the secret value, so a detected secret is not
copied into model context or CI logs.
"""

from __future__ import annotations

import math
import re
import urllib.parse
from collections import Counter
from collections.abc import Callable

from clerk_of_works import git
from clerk_of_works.config import Config
from clerk_of_works.findings import AllowMarker, Finding
from clerk_of_works.git import FileChange
from clerk_of_works.paths import matches_any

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
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9-]{20,}\b")),
    (
        "OpenAI API key",
        re.compile(r"\bsk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{20,}\b|\bsk-[A-Za-z0-9]{44,}\b"),
    ),
    ("npm token", re.compile(r"\bnpm_[A-Za-z0-9]{36}\b")),
    ("SendGrid API key", re.compile(r"\bSG\.[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}\b")),
    ("Twilio API key", re.compile(r"\bSK[0-9a-f]{32}\b")),
    ("Azure storage key", re.compile(r"AccountKey=[A-Za-z0-9+/]{40,}={0,2}")),
    (
        "JSON web token",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    ),
    (
        "credentials in URL",
        re.compile(
            r"\b[a-z][a-z0-9+.-]*://(?P<user>[^/\s:@'\"]+):(?P<password>[^@\s/'\"$<{]{3,})"
            r"@(?P<host>[^\s'\"/:?#]+)[^\s'\"]*",
            re.I,
        ),
    ),
]
# Kinds that are usually examples in documentation (a real key still matches its own pattern).
_EXAMPLE_KINDS_IN_DOCS = {"JSON web token"}
_DOCS = re.compile(r"\.(md|markdown|rst|adoc)$", re.I)
_FILLER_PASSWORDS = {"pass", "password", "passwd", "pwd", "secret", "changeme", "xxx", "***"}
_LOCAL_HOSTS = re.compile(r"^(localhost|127\.0\.0\.1|0\.0\.0\.0|host|hostname|::1)$", re.I)
# Password hashes (argon2, bcrypt, scrypt, pbkdf2, crypt) are stored safely, not secrets.
_PASSWORD_HASH = re.compile(r"^\$(argon2(id|i|d)?|2[abxy]|scrypt|pbkdf2[\w-]*|[156])\$")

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
    if not value:
        return 0.0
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


def _example_url(match: re.Match[str]) -> bool:
    """user:pass@host and postgres:postgres@localhost are examples, not secrets.

    Only a password made of filler words (pass, password, secret...), or one equal
    to the user name on a local host. Password2024 or root:root on a server count.
    """
    password = urllib.parse.unquote(match.group("password")).lower()
    words = re.findall(r"[a-z*]+", password)
    filler = bool(words) and not re.search(r"\d", password)
    filler = filler and all(w in _FILLER_PASSWORDS for w in words)
    local_default = password == match.group("user").lower() and bool(
        _LOCAL_HOSTS.match(match.group("host"))
    )
    return filler or local_default


def _strong_kinds(text: str, docs: bool) -> list[str]:
    """Every known secret format in the line, in pattern order, skipping clear examples."""
    kinds = []
    for kind, pattern in PATTERNS:
        if docs and kind in _EXAMPLE_KINDS_IN_DOCS:
            continue
        for match in pattern.finditer(text):  # every match: one example must not hide a secret
            if _PLACEHOLDER.search(match.group(0)):
                continue
            if kind == "credentials in URL" and _example_url(match):
                continue
            kinds.append(kind)
            break
    return kinds


def _strong_match(text: str, docs: bool) -> str | None:
    """The kind of the first known secret format in the line, skipping clear examples."""
    kinds = _strong_kinds(text, docs)
    return kinds[0] if kinds else None


def scan_line(text: str, docs: bool = False) -> str | None:
    """Return the kind of secret found in a line, or None.

    ``docs`` is for documentation files, where sample tokens and settings are
    common: there only the strong patterns count, such as cloud keys and
    private keys.
    """
    if ALLOW_MARKER in text:
        return None
    kind = _strong_match(text, docs)
    if kind or docs:
        return kind
    for match in _ASSIGNMENT.finditer(text):
        key, value = match.group("key"), match.group("value")
        if _PASSWORD_HASH.match(value):
            continue
        word = _secret_key(key)
        if word and _looks_secret(value):
            return f"hard-coded {word}"
    return None


def scan_text(path: str, lines: list[tuple[int, str]]) -> list[Finding]:
    findings = []
    docs = bool(_DOCS.search(path))
    for line_no, text in lines:
        kind = scan_line(text, docs)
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


def _mostly_text(lines: list[tuple[int, str]]) -> bool:
    """True when under 1% of the characters are undecodable or control characters."""
    total = sum(len(text) for _, text in lines)
    odd = sum(
        1 for _, text in lines for c in text if c == "\ufffd" or (c < " " and c not in "\t\r")
    )
    return odd * 100 < total


def scan_raw(path: str, lines: list[tuple[int, str]]) -> list[Finding]:
    """Secrets in a file git cannot show as text (a NUL byte, UTF-16, real binary data).

    Content that reads as text gets the same scan as any source file. In real binary
    data only the known key formats count: guessing from key names there is noise.
    """
    readings: list[list[tuple[int, str]]] = []
    for line in lines:  # a file read two ways starts its line numbers again
        if not readings or line[0] <= readings[-1][-1][0]:
            readings.append([])
        readings[-1].append(line)
    found: list[Finding] = []
    for reading in readings:
        lines_seen = {f.line for f in found}  # a line both readings flag is reported once
        found += [f for f in _scan_reading(path, reading) if f.line not in lines_seen]
    return found


def _scan_reading(path: str, lines: list[tuple[int, str]]) -> list[Finding]:
    if _mostly_text(lines):
        return scan_text(path, lines)
    findings = []
    for line_no, text in lines:
        kind = _strong_match(text, docs=False)
        if kind:
            findings.append(
                Finding(
                    rule=RULE,
                    severity="block",
                    message=f"possible {kind} in a binary or non-text file (value withheld)",
                    path=path,
                    line=line_no,
                    fix="remove it and rotate it if real; if the file is safe, a person can "
                    "list it in [paths] secrets_allow",
                )
            )
    return findings


def _partly_scanned(path: str) -> Finding:
    """A warning, so that a partial scan never reads as a pass."""
    limit = git.RAW_LIMIT
    size = f"{limit // 1_000_000} MB" if limit >= 1_000_000 else f"{limit} bytes"
    return Finding(
        rule=RULE,
        severity="warn",
        message=f"only the first {size} of this binary file were scanned for secrets",
        path=path,
        fix="check the rest by hand; if the file is safe, a person can list it in "
        "[paths] secrets_allow",
    )


def _marked(path: str, lines: list[tuple[int, str]], docs: bool) -> list[tuple[AllowMarker, str]]:
    """Each line that carries the marker, with its text for telling a move from an addition.

    The strong patterns still run on it, so the report names every format the marker
    excuses. Only the names leave this function with the marker: never the line's value.
    """
    return [
        (AllowMarker(path, line_no, tuple(_strong_kinds(text, docs))), text.strip())
        for line_no, text in lines
        if ALLOW_MARKER in text
    ]


def _marked_raw(path: str, lines: list[tuple[int, str]]) -> list[tuple[AllowMarker, str]]:
    """As ``_marked``, for a file read as raw lines, where a line can be read twice."""
    seen: dict[int, tuple[AllowMarker, str]] = {}
    for marker, text in _marked(path, lines, docs=False):
        seen.setdefault(marker.line, (marker, text))
    return list(seen.values())


def _without(
    new: list[tuple[AllowMarker, str]], old: Counter[str]
) -> list[tuple[AllowMarker, str]]:
    """The marked lines in ``new`` that no line in ``old`` accounts for. ``old`` is used up."""
    added = []
    for marker, text in new:
        if old[text] > 0:
            old[text] -= 1
        else:
            added.append((marker, text))
    return added


def added_markers(
    changes: list[FileChange], old_raw: Callable[[FileChange], list[tuple[int, str]]] | None = None
) -> list[AllowMarker]:
    """Every allow marker the change adds, for the report. It is never a finding.

    A marker counts as added when its line is new. A line taken out of one place and
    put back unchanged in another (the same file or not) is a move, and a line the
    change leaves alone or removes is not in it. A marked line whose text changed is
    reported: the marker now excuses a different value. ``old_raw`` gives the earlier
    lines of a file git shows as binary, where there is no diff to read; without it
    every marker in such a file counts. No allow list or acceptance applies here.
    """
    new: list[tuple[AllowMarker, str]] = []
    old: Counter[str] = Counter()
    for change in changes:
        if change.binary:
            earlier = _marked_raw("", old_raw(change)) if old_raw else []
            before = Counter(text for _, text in earlier)
            raw = [] if change.deleted else _marked_raw(change.path, change.raw)
            # Within one binary file first: its unchanged lines are kept, not moved.
            new += _without(raw, before)
            old += before
            continue
        old += Counter(text.strip() for text in change.removed if ALLOW_MARKER in text)
        if not change.deleted:
            new += _marked(change.path, change.added, bool(_DOCS.search(change.path)))
    return sorted((m for m, _ in _without(new, old)), key=lambda m: (m.path, m.line))


def check(changes: list[FileChange], config: Config | None) -> list[Finding]:
    allowed = config.section("paths").get("secrets_allow", []) if config else []
    findings: list[Finding] = []
    for change in changes:
        if not change.deleted and not matches_any(change.path, allowed):
            findings.extend(scan_text(change.path, change.added))
            findings.extend(scan_raw(change.path, change.raw))
            if change.truncated:
                findings.append(_partly_scanned(change.path))
    return findings
