"""Record what the clerk catches before CI, so its effect can be measured.

Each block or warning from an agent hook, the commit hook, the pre-push check, a
`clerk check` someone ran (layer `manual`) or the end-of-turn check (layer `stop`)
appends one line to `.clerk/local/caught.jsonl`: rule, severity, file, line,
layer, time and task. The last two repeat, so a finding is logged only the first
time it is seen in a session. `clerk caught` prints the counts. The log never holds
the message or the text of the line, which could hold a secret, and a path that looks
like one is withheld. The commit hook then
labels the commit with the blocks caught since the last commit:

    Clerk-Caught: 2 (hook-bypass, secrets)

Recording is best effort: a missing, broken or unwritable log never fails a
commit or an agent's tool call.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import time
from pathlib import Path

from clerk_of_works import __version__, git, guards, trailers
from clerk_of_works.checks import secrets
from clerk_of_works.findings import Finding
from clerk_of_works.session import SessionState

LOG = Path(".clerk") / "local" / "caught.jsonl"
MAX_BYTES = 256 * 1024  # each file; past it the log moves to caught.jsonl.1, replacing that
COUNTED = LOG.with_name("caught.counted")  # what the last commit counted up to
TRAILER = "Clerk-Caught"
COUNTED_LAYERS = ("agent", "commit")  # where a block stopped the change itself
_RULE = re.compile(r"^[a-z0-9-]+$")
# Any case, and space before the colon, as the other labels are read (trailers._LINE).
_LABEL = re.compile(
    rf"^{TRAILER}[ \t]*:[ \t]*(\d+)[ \t]*(?:\(([^)\n]*)\))?[^\n]*$", re.MULTILINE | re.IGNORECASE
)
# Labels git and the clerk add, which do not stop git aborting an empty message.
_LABEL_KEY = re.compile(
    r"^(signed-off-by|co-authored-by|ai-assisted-by|accountable-human|clerk-accepted|"
    rf"{TRAILER})[ \t]*:", re.IGNORECASE,
)  # fmt: skip
# Present while a rebase or cherry-pick replays commits that were counted already, or
# while a merge or squash is committed: the commit-msg hook is not told which it is.
_SKIP_STATES = ("rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD", "MERGE_HEAD", "SQUASH_MSG")
FINAL = "commit-msg"  # the source the commit-msg hook passes: the message is final
_ACCEPTED = re.compile(
    r"^clerk-accepted[ \t]*:[ \t]*([0-9a-f]{10})\b", re.MULTILINE | re.IGNORECASE
)


def _withheld(text: str) -> str:
    # The allow marker is for source lines; in a file name it must not let a key through.
    kind = secrets.scan_line(text.replace(secrets.ALLOW_MARKER, "")) if text else None
    return f"(withheld: {kind})" if kind else text


def record(root: Path, findings: list[Finding], layer: str, subject: str = "") -> None:
    """Best effort: nothing here may fail a commit, a push or an agent's tool call.

    A finding with no file, such as a blocked command, gets ``ref``: a short hash of
    ``subject`` (the command) or of its message, so different ones count apart.
    """
    if not findings:
        return
    with contextlib.suppress(Exception):  # a bad active-task.json, say
        task, _ = guards.active_scope(root)
        base = {"layer": layer, "time": time.time(), "task": _withheld(task)}
        lines = []
        for f in findings:
            entry = {"rule": f.rule, "severity": f.severity, "path": _withheld(f.path)}
            if f.fingerprint:  # a hash, so `clerk accept` can name this finding alone
                entry["id"] = f.fingerprint
            if not f.path:
                digest = hashlib.sha256((subject or f.message).encode("utf-8", "replace"))
                entry["ref"] = digest.hexdigest()[:10]
            lines.append({**entry, "line": f.line, **base})
        _append(root, lines)


CI_VARIABLES = ("CI", "TF_BUILD", "JENKINS_URL", "TEAMCITY_VERSION")


def in_ci() -> bool:
    """Any value but empty, 0 or false, in any case, for GitHub, GitLab, Bitbucket,
    CircleCI (CI), Azure (TF_BUILD), Jenkins and TeamCity. CI keeps its own record."""
    values = (os.environ.get(name, "").strip().lower() for name in CI_VARIABLES)
    return any(value not in ("", "0", "false") for value in values)


SEEN_MAX = 2000  # fingerprints kept per session


def _seen_key(f: Finding) -> str:
    return f.fingerprint or hashlib.sha256(f"{f.rule}|{f.path}|{f.line}".encode()).hexdigest()


def record_new(
    root: Path, findings: list[Finding], layer: str, state: SessionState | None = None
) -> None:
    """Log only findings this session has not logged before, whatever the layer.

    For layers that run again and again (`manual`, `stop`). ``state`` is the running
    session's; without one the session is the agent's last hook event, so a person's
    own `clerk check` outside any session shares one `default` session.
    """
    if in_ci():
        return
    with contextlib.suppress(Exception):
        fresh = state is None
        if state is None:
            state = SessionState.load(root, _last_session(root))
        todo = [f for f in findings if f.severity in ("block", "warn")]
        new = {_seen_key(f): f for f in todo if _seen_key(f) not in state.caught_seen}
        if new:
            record(root, list(new.values()), layer)
            state.caught_seen = [*state.caught_seen, *new][-SEEN_MAX:]
            if fresh:
                state.save()


def _last_session(root: Path) -> str:
    with contextlib.suppress(OSError, ValueError, RecursionError):
        data = json.loads((root / trailers.ACTIVITY).read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("session"), str):
            return data["session"]
    return ""


def summary(root: Path, since: str = "") -> str:
    """The catch log as counts by layer, rule and severity, in markdown for a PR.

    Only counts: no path, line or text is printed. ``since`` is a git ref; lines
    logged before its commit are left out. Lines that do not look like ours are skipped.
    """
    start = 0.0
    if since:
        sha = git.run(root, "rev-parse", "--verify", "--end-of-options", f"{since}^{{commit}}")
        # From where the branch left REF, so a newer commit on REF does not hide its catches.
        fork = git.run(root, "merge-base", sha.strip(), "HEAD", check=False).strip()
        start = float(git.run(root, "log", "-1", "--format=%ct", fork or sha.strip()).strip() or 0)
    rows: dict[tuple[str, str, str], int] = {}
    for e in entries(root):
        layer, rule, severity = (str(e.get(k, "")) for k in ("layer", "rule", "severity"))
        if (
            _time(e) >= start and _RULE.fullmatch(rule) and _RULE.fullmatch(layer)
            and severity in ("block", "warn")
        ):  # fmt: skip
            key = (layer, rule, severity)
            rows[key] = rows.get(key, 0) + 1
    scope = f" since {since}" if since else ""
    if not rows:
        return f"clerk caught{scope}: nothing logged."

    def by(index: int) -> dict[str, int]:
        counts: dict[str, int] = {}
        for key, n in rows.items():
            counts[key[index]] = counts.get(key[index], 0) + n
        return dict(sorted(counts.items()))

    severities = ", ".join(f"{n} {k}" for k, n in by(2).items())
    layers = ", ".join(f"{k} {n}" for k, n in by(0).items())
    table = [f"| {k[0]} | {k[1]} | {k[2]} | {n} |" for k, n in sorted(rows.items())]
    header = ["| layer | rule | severity | count |", "|---|---|---|---|"]
    head = f"clerk caught{scope}: {sum(rows.values())} findings ({severities})"
    return "\n".join([head, f"by layer: {layers}", "", *header, *table])


def _append(root: Path, entries_: list[dict]) -> None:
    path = root / LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):  # another writer rotated first, or holds the file
        if path.is_file() and path.stat().st_size > MAX_BYTES:
            path.replace(path.with_name(f"{LOG.name}.1"))
    with path.open("a", encoding="utf-8") as handle:
        handle.write("".join(json.dumps(e) + "\n" for e in entries_))


def _time(entry: dict, key: str = "time") -> float:
    value = entry.get(key)
    try:
        return float(value) if isinstance(value, (int, float)) else 0.0
    except OverflowError:
        return 0.0


def entries(root: Path) -> list[dict]:
    """Every readable line of the log, the rotated part first. Broken lines are skipped."""
    found = []
    for name in (f"{LOG.name}.1", LOG.name):
        try:
            text = (root / LOG).with_name(name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            with contextlib.suppress(ValueError, RecursionError):
                entry = json.loads(line)
                if isinstance(entry, dict):
                    found.append(entry)
    return found


def _marker(root: Path) -> dict:
    with contextlib.suppress(OSError, ValueError, RecursionError):
        data = json.loads((root / COUNTED).read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    return {}


def _blocks(root: Path, start: float, accepted: list[dict]) -> set[tuple[str, str]]:
    """Distinct (rule, place) for blocks logged after ``start``.

    Only blocks from the agent's tool calls and the commit hook count: each stopped
    the change it was raised on. Warnings, the end-of-turn check and pre-push are
    left out, because the clerk cannot tell without checking again whether those
    were fixed. So is the one finding a person accepted for this commit. The place is the
    file, so one mistake on a moving line counts once, or for a finding with no file
    its ``ref``, so different blocked commands count apart.
    """
    skip = {str(a.get("id", "")) for a in accepted}
    found = set()
    for e in entries(root):
        rule, path = str(e.get("rule", "")), str(e.get("path", ""))
        if (
            e.get("severity") == "block" and e.get("layer") in COUNTED_LAYERS
            and _time(e) > start and _RULE.match(rule) and e.get("id", "") not in skip
        ):  # fmt: skip
            found.add((rule, path or "ref:" + str(e.get("ref", ""))))
    return found


_REFLOG_FORMAT = "--format=%H%x00%P%x00%gd%x00%gs%x00%B%x1e"


def _reflog(root: Path) -> list[list[str]]:
    """HEAD's reflog, newest first: [commit, parents, selector, subject, message]."""
    log = git.run(root, "log", "-g", "-n300", "--date=unix", _REFLOG_FORMAT, "HEAD", check=False)
    return [
        [*entry.strip("\n").split("\0", 4), "", "", "", ""][:5]
        for entry in log.split("\x1e")
        if entry.strip()
    ]


def _landed(root: Path, marker: dict) -> bool:
    """Did a new commit carrying the line written at ``marker`` reach HEAD since?

    Read from the HEAD reflog, not from times: git dates a commit before its hooks
    run. A commit counts if it came after the reflog entry that was newest then,
    was never HEAD before, carries the line, and was built on the HEAD the count
    was taken at (or, for an amend, on that commit's parent). So a commit on another
    branch counts, and a pull, reset or branch switch to another commit does not.
    """
    line, before, top = (str(marker.get(k, "")) for k in ("line", "head", "top"))
    entries = _reflog(root)
    keys = ["\0".join(e[:1] + e[2:4]) for e in entries]
    if top and top not in keys:  # expired since: say it landed, and lose a count, not invent one
        return True
    cut = keys.index(top) if top in keys else len(entries)
    seen = {e[0] for e in entries[cut:]}
    amended = git.run(root, "rev-parse", "-q", "--verify", f"{before}^", check=False).strip()
    for commit, parents, _, _, message in entries[:cut]:
        built_on = (parents.split() or [""])[0]
        new = commit not in seen and commit != before and built_on in (before, amended or None)
        if new and line in message.splitlines():
            return True
    return False


def _content(root: Path, text: str, editor: bool) -> list[str]:
    """The message's own lines: no blanks or labels and, when it went through the editor,
    no comments or anything past the scissors line. With `-m` or `-F` git keeps comment
    lines, so a line starting with `#` is real text there (`#42 fix ...`)."""
    char = git.run(root, "config", "core.commentChar", check=False).strip() if editor else ""
    char = char if len(char) == 1 else "#"
    lines = []
    for line in text.splitlines():
        if editor and line.startswith(f"{char} ------------------------ >8"):
            break
        label = _LABEL_KEY.match(line) or trailers.CHECKED_LINE.match(line)
        if line.strip() and not (editor and line.startswith(char)) and not label:
            lines.append(line.rstrip())
    return lines


def _merged(existing: re.Match[str], blocks: set[tuple[str, str]], add: bool) -> str:
    named = (r.strip() for r in (existing.group(2) or "").split(",")) if add else ()
    rules = {b[0] for b in blocks} | {r for r in named if _RULE.match(r)}
    total = len(blocks) + (int(existing.group(1)) if add else 0)
    return f"{TRAILER}: {total} ({', '.join(sorted(rules))})"


def label(root: Path, message_file: str, accepted: list[dict]) -> None:
    """Add the Clerk-Caught line to the commit message, and note what it counted.

    It runs from prepare-commit-msg, then again from commit-msg once the message is
    final (a commit written in the editor gets its line there). Each run first takes
    out a line it wrote for a commit that did not land, so running twice, or retrying
    a failed commit with its saved message, gives one line. Whether a commit landed
    is read from the HEAD reflog. An amend adds to the line the commit has; any other
    message's line is replaced. A rebase, cherry-pick, merge or squash adds nothing.
    A message with nothing of its own is left alone, so git still aborts the commit.
    """
    git_dir = root / git.run(root, "rev-parse", "--git-dir").strip()
    if any((git_dir / name).exists() for name in _SKIP_STATES):
        return
    # Git runs both hooks before it strips comments and checks for an empty message, and
    # sets GIT_EDITOR to ":" when no editor is used (-m, -F): then `#` lines are text.
    editor = os.environ.get("GIT_EDITOR") != ":"
    marker = _marker(root)
    landed = not marker or _landed(root, marker)
    start = _time(marker, "time" if landed else "previous")
    path = Path(message_file)
    text = path.read_text(encoding="utf-8")
    written, base = str(marker.get("line", "")), str(marker.get("base", ""))
    ours = not landed and bool(written) and written in text.splitlines()
    if ours:  # this attempt's line, from the other hook, or a failed attempt's
        text = text.replace(written, base, 1)
        text = text if base else text.rstrip() + "\n"
    # By the commit-msg hook, `clerk accept` has moved its ids into the message.
    taken = [*accepted, *({"id": i} for i in _ACCEPTED.findall(text))]
    blocks = _blocks(root, start, taken)
    own = _content(root, text, editor)
    if not blocks or not own:
        if ours:
            path.write_text(text, encoding="utf-8")
        return
    existing = _LABEL.search(text)
    add = False
    if existing:  # add to it only on an amend, where the message is HEAD's own
        head_message = git.run(root, "log", "-1", "--format=%B", check=False)
        add = bool(marker.get("add")) if ours else own == _content(root, head_message, editor)
        line = _merged(existing, blocks, add)
        text = f"{text[: existing.start()]}{line}{text[existing.end() :]}"
        path.write_text(text, encoding="utf-8")
    else:
        line = f"{TRAILER}: {len(blocks)} ({', '.join(sorted({b[0] for b in blocks}))})"
        path.write_text(text, encoding="utf-8")
        git.run(root, "interpret-trailers", "--in-place", "--trailer", line, message_file)
    head = git.run(root, "rev-parse", "-q", "--verify", "HEAD", check=False).strip()
    newest = _reflog(root)[:1]
    top = "\0".join(newest[0][:1] + newest[0][2:4]) if newest else ""
    entry = {"time": time.time(), "previous": start, "line": line, "head": head, "top": top}
    entry.update(base=existing.group(0) if existing else "", add=add)
    (root / COUNTED).write_text(json.dumps(entry), encoding="utf-8")


def mark_checked(root: Path, message_file: str) -> None:
    """Add `Clerk-Checked: <version>` to a final commit message, whoever writes it.

    Git edits the file, so a message not in UTF-8 is kept byte for byte, and only the
    trailer block is touched: the line from an amend or a retried commit is replaced
    there, and a body line that quotes the label is left alone. A message with nothing
    of its own but labels is left alone too, so git still aborts the commit.
    """
    text = Path(message_file).read_text(encoding="utf-8", errors="replace")
    if not _content(root, text, os.environ.get("GIT_EDITOR") != ":"):
        return
    line = f"{trailers.CHECKED_TRAILER}: {__version__}"
    replace = ["--if-exists", "replace", "--trailer", line]
    git.run(root, "interpret-trailers", "--in-place", *replace, message_file)
