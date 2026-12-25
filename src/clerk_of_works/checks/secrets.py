"""Red line: secrets must never enter the repository.

Findings never include the secret value, so a detected secret is not
copied into model context or CI logs.
"""

from __future__ import annotations

import math
import re
import urllib.parse
from collections import Counter
from collections.abc import Callable, Iterator

from clerk_of_works import git
from clerk_of_works.config import Config
from clerk_of_works.findings import URL_RUN, URL_START, AllowMarker, Finding, OncePerStretch
from clerk_of_works.git import FileChange
from clerk_of_works.paths import matches_any

RULE = "secrets"
ALLOW_MARKER = "clerk:allow-secret"

PATTERNS: list[tuple[str, re.Pattern[str] | OncePerStretch]] = [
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
        OncePerStretch(
            r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
            run=r"[A-Za-z0-9_-]",
            start=r"\beyJ",
        ),
    ),
    (
        "credentials in URL",
        OncePerStretch(
            r"\b[a-z][a-z0-9+.-]*://(?P<user>[^/\s:@'\"]+):(?P<password>[^@\s/'\"$<{]{3,})"
            r"@(?P<host>[^\s'\"/:?#]+)[^\s'\"]*",
            URL_RUN,
            URL_START,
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
_ASSIGNMENT = OncePerStretch(
    r"(?P<key>[A-Za-z_][\w.-]*)[\"']?\s*[:=]\s*[\"'](?P<value>[^\"'\s]{8,})[\"']",
    run=r"[\w.-]",
    start=r"[A-Za-z_]",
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

# --- What needs the file's name (#134). `scan_text` adds these to `scan_line`, line by line. ---

# Each pattern below takes time in step with the line's length: a run it repeats is capped, or
# can't be read twice.
_URL_LOGIN = re.compile(
    r"\b[a-z][a-z0-9+.-]{0,30}://(?P<user>[^/\s:@'\"]+):(?P<password>[^@\s/'\"$<{]{3,})"
    r"@(?P<host>[^\s'\"/:?#]+)",
    re.I,
)
_KEY_FILES = re.compile(r"-----BEGIN PGP PRIVATE KEY BLOCK-{5}|^PuTTY-User-Key-File-\d+:")
# Hosts that nobody can own (RFC 2606), so a password for one opens nothing.
_SAMPLE_HOST = re.compile(r"(?:^|\.)example\.(?:com|net|org)$|\.(?:example|invalid)$")

_SAMPLE_ENDINGS = re.compile(r"(?:\.(?:example|sample|template|dist|local|j2|tpl|tmpl|erb))+$")
_YAML = re.compile(r"\.ya?ml$")
_SCRIPT = re.compile(r"\.(?:sh|bash|zsh|envrc|dockerfile)$|^(?:dockerfile|containerfile)(?:\..*)?$")
_SETTINGS = re.compile(r"\.(?:properties|ini|cfg|conf|cnf|env|npmrc|pypirc)$|^\.env\..")
_NAME = r"(?P<key>[A-Za-z_][A-Za-z0-9_.-]{0,99})"
_SETS = r"[\"']?\s{0,40}[:=]\s{0,40}"
_FIRST_KEY = re.compile(
    rf"\s*(?:[#;]+\s*)?(?:-\s+)*(?:export\s+)?(?://[^\s=]*/:)?[\"']?{_NAME}{_SETS}"
)
_KEY_IN_BRACES = re.compile(rf"[{{,]\s{{0,40}}[\"']?{_NAME}{_SETS}")
_KEY_AFTER_SPACE = re.compile(rf"(?<=\s){_NAME}=")
# Where a value ends, if not with the line. One search each, so no value is read twice.
_LINE_END = re.compile(r"(?<=\s)#")
_WORD_END = re.compile(r"[\s;&|]|(?<=\s)#")
_BRACE_END = re.compile(r"[,{}\[\]]|(?<=\s)#")
# `pass` counts as a word of its own: DB_PASS and dbPass, never bypass.
_PASS_KEY = re.compile(r"(?:(?:^|[^A-Za-z])(?i:pass)|[A-Za-z0-9](?<!(?i:by))Pass)$")

_LOOKUP = re.compile(
    r"@?[^\W\d][\w.-]*(?:\(.*\)|\[.*\])"  # ENC(...), getSecret()
    r"|[\[{]|%\(|#\{|(?:arn|vault|ssm|secretsmanager|env|file):|projects/"
    r"|%.*%$|@.*@$|\^.*\$$|\$[A-Z_][A-Z0-9_]*$"
    r"|Ag[A-D].{297}"  # a sealed secret
    r"|\(\([\w./:-]+\)\)$|%\{.*\}"  # ((db_password)), %{hiera('db_password')}
)
_KEY_FILE = re.compile(
    r"(?:^|/)(?:id|ssh_host)_(?:rsa|dsa|ecdsa|ed25519)(?:[_.-][A-Za-z]{1,40}){0,4}$"
)
# Names in one case: `$ecr3t` can be the start of a password.
_VARIABLE = r"\$\$?(?:[A-Z_][A-Z0-9_]*|[a-z][a-z_]*)"
_VARIABLES = re.compile(rf"(?<![^-./:])(?:{_VARIABLE})+(?!\w)")
# In a script, a command's output, or variables that end at a sign no variable's name holds.
_SCRIPT_PLACE = re.compile(rf"`|(?:\\\")?(?:{_VARIABLE}[-./:]?)+(?=[\\)\"'`>,\[])")
_FILE = re.compile(r"~/|\.\.?/|/(?:run|etc|home|root|var|opt|mnt|usr|tmp|secrets)/")
_FILE_ENDING = re.compile(r"\.[a-z][a-z0-9]{1,4}$")
_ESCAPED = re.compile(r"\\u([0-9a-fA-F]{4})")
_WORD = re.compile(r"([^\W\d_]+)([0-9]{0,2})")
_PIECE = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")  # HTTP, Server; get, Secret
_ODD_PART = re.compile(r"[^\W_]{1,3}")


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


def _login_url(match: re.Match[str]) -> bool:
    """Whether a URL's password is real, judged by itself and not by what is beside it."""
    password = match.group("password")
    if _PLACEHOLDER.search(password) or re.fullmatch(r"[A-Z_]+", password) or _example_url(match):
        return False
    # Text can run on from the host with no space: a closing bracket, `\n` in a string.
    host = re.split(r"[\\`<>()|&;*]", match.group("host").lower().rsplit("@", 1)[-1])[0]
    hosts = [h.rstrip(".]") for h in host.split(",") if h]
    if hosts and all(_SAMPLE_HOST.search(h) for h in hosts):
        return False
    same = urllib.parse.unquote(password).lower() == match.group("user").lower()
    return not (same and "." not in host)


def _added_kinds(text: str) -> list[str]:
    """The formats that count in every file once its name is known, documents too."""
    kinds = ["private key"] if _KEY_FILES.search(text) else []
    if any(_login_url(match) for match in _URL_LOGIN.finditer(text)):
        kinds.append("credentials in URL")
    return kinds


def _settings_kind(path: str) -> str:
    """Which kind of settings file a name says it is, where values need no quotes, or ""."""
    name = path.replace("\\", "/").rsplit("/", 1)[-1].lower()
    name = _SAMPLE_ENDINGS.sub("", name)
    if _YAML.search(name):
        return "yaml"
    if _SCRIPT.search(name):
        return "script"
    if name.endswith(".npmrc"):
        return "npmrc"
    return "settings" if _SETTINGS.search(name) else ""


def _settings_key(key: str, kind: str) -> str:
    """As ``_secret_key``, with the names that count only where values have no quotes."""
    if kind == "npmrc" and key.lower() == "_auth":
        return "token"
    if _PASS_KEY.search(key) or key.lower().endswith("passphrase"):
        return "password"
    return _secret_key(key)


def _unquoted_values(text: str, kind: str) -> Iterator[tuple[str, str]]:
    """Each key in a line of a settings file, with its value if that has no quotes."""
    first = _FIRST_KEY.match(text)
    found = [(first, _WORD_END if kind == "script" else _LINE_END)] if first else []
    if kind == "yaml" and "{" in text:
        found += [(match, _BRACE_END) for match in _KEY_IN_BRACES.finditer(text)]
    if kind == "script":
        found += [(match, _WORD_END) for match in _KEY_AFTER_SPACE.finditer(text)]
    for match, ending in found:
        end = ending.search(text, match.end())
        value = text[match.end() : end.start() if end else len(text)].strip()
        if value and value[0] not in "\"'":
            yield match.group("key"), value.rstrip(",;\"'")


def _is_word(part: str, only: bool) -> bool:
    """Letters, with up to two digits after them unless it is the only part."""
    match = _WORD.fullmatch(part)
    if not match or (only and match.group(2)):
        return False
    letters = match.group(1)
    if len(letters) < 4 or not letters.isascii():
        return True
    return len(letters) >= 3 * len(_PIECE.findall(letters))  # random letters change case often


def _only_words(value: str) -> bool:
    """Words and short numbers, as in my-app-db-credentials: the name of a secret, not one."""
    value = re.sub(r"^(?:[$*&!@]|~(?=/))", "", value).replace("()", "")
    parts = [p for p in re.split(r"[-_./:|#]" if "/" in value else r"[-_./:|]", value) if p]
    long_numbers = len(parts) >= 3 or "/" in value or ":" in value
    words = odd = 0
    for part in parts:
        if _is_word(part, only=len(parts) == 1):
            words += 1
        elif re.fullmatch(r"[0-9]+", part):
            if len(part) > 3 and not long_numbers:
                return False
        elif _ODD_PART.fullmatch(part):
            odd += 1
        else:
            return False
    return odd == 0 or odd < words


def _is_label(value: str) -> bool:
    """Text for people, in a language with letters beyond a to z."""
    value = _ESCAPED.sub(lambda match: chr(int(match.group(1), 16)), value)
    beyond = sum(c.isalpha() and not c.isascii() for c in value)
    return beyond > 0 and (beyond * 2 > len(value) or not any(c.isdigit() for c in value))


def _names_a_secret(value: str) -> bool:
    """Whether a value with no quotes is a secret's name, or the place it is kept."""
    if _LOOKUP.match(value) or _FILE.match(value):
        return True
    if _KEY_FILE.search(value) or ("/" in value and _FILE_ENDING.search(value)):
        return True
    return _only_words(_VARIABLES.sub("variable", value)) or _is_label(value)


def _unquoted_secret(text: str, kind: str) -> str | None:
    """The kind of the first secret with no quotes in a line of a settings file."""
    for key, value in _unquoted_values(text, kind):
        word = _settings_key(key, kind)
        if not word or len(value) < 8 or re.search(r"\s", value):
            continue
        if _PASSWORD_HASH.match(value) or not _looks_secret(value):
            continue
        if kind == "script" and _SCRIPT_PLACE.match(value):
            continue
        if not _names_a_secret(value):
            return f"hard-coded {word}"
    return None


def _scan_named(text: str, docs: bool, settings: str) -> str | None:
    """``scan_line`` first, unchanged, then what the file's name adds."""
    kind = scan_line(text, docs)
    if kind or ALLOW_MARKER in text:
        return kind
    text = text.lstrip("\ufeff\ufffd")  # a byte-order mark, as text or as unread bytes
    added = _added_kinds(text)
    if added:
        return added[0]
    return _unquoted_secret(text, settings) if settings else None


def scan_text(path: str, lines: list[tuple[int, str]]) -> list[Finding]:
    findings = []
    docs, settings = bool(_DOCS.search(path)), _settings_kind(path)
    for line_no, text in lines:
        kind = _scan_named(text, docs, settings)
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
    if git.mostly_text(lines):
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


def _all_kinds(text: str, docs: bool) -> tuple[str, ...]:
    """Each format in the line once: those of every scan, then those that need a file's name."""
    return tuple(dict.fromkeys(_strong_kinds(text, docs) + _added_kinds(text)))


def _marked(path: str, lines: list[tuple[int, str]], docs: bool) -> list[tuple[AllowMarker, str]]:
    """Each line that carries the marker, with its text for telling a move from an addition.

    The strong patterns still run on it, so the report names every format the marker
    excuses. Only the names leave this function with the marker: never the line's value.
    """
    return [
        (AllowMarker(path, line_no, _all_kinds(text, docs)), text.strip())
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
