"""Label AI-assisted commits with the tool used and the accountable person.

Agent hooks record which agent was last active in this worktree. When a
commit follows soon after, the git ``prepare-commit-msg`` hook adds trailers:

    AI-Assisted-By: Claude Code (claude-opus-5-5)
    Accountable-Human: Ada Lovelace <ada@example.gov.uk>

Trailers are standard git metadata, so reviewers, `git log` and audit tools
can see which changes had AI help and who answers for them.

The model comes from the most specific source: one the agent's own hook payload
reported for this session, then one the commit message names (Claude Code's
`Co-Authored-By` line), and only then `CLERK_MODEL`, which is set for a whole
environment. With none, the trailer names the tool alone, never a guess.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

from clerk_of_works import adapters, git
from clerk_of_works.config import Config
from clerk_of_works.session import SessionState

ACTIVITY = Path(".clerk") / "local" / "agent-activity.json"
TOOL_TRAILER = "AI-Assisted-By"
HUMAN_TRAILER = "Accountable-Human"
# Added by the commit-msg hook to every commit it sees, so CI can list the ones made
# without it. A sign the local checks were probably skipped, not proof they ran.
CHECKED_TRAILER = "Clerk-Checked"
SKIP_SOURCES = {"merge", "squash"}
# Any case, and space before the colon, as git itself reads a trailer key.
_LINE = r"^{}[ \t]*:[ \t]*(\S.*?)[ \t]*$"
_TOOL_LINE = re.compile(_LINE.format(TOOL_TRAILER), re.MULTILINE | re.IGNORECASE)
_HUMAN_LINE = re.compile(_LINE.format(HUMAN_TRAILER), re.MULTILINE | re.IGNORECASE)
CHECKED_LINE = re.compile(_LINE.format(CHECKED_TRAILER), re.MULTILINE | re.IGNORECASE)
# One line of plain characters, so a model name can never add a trailer of its own.
_SAFE_MODEL = re.compile(r"[A-Za-z0-9][\w .:/@+()\[\]-]{0,99}", re.ASCII)
IGNORED_CLERK_MODEL = (
    "clerk: CLERK_MODEL ignored: it must be one line of up to 100 letters, digits, spaces or "
    ". _ : / @ + - ( ) [ ], starting with a letter or digit, so it cannot add a trailer."
)
# Claude Code's own line. The address keeps a person called Claude from counting.
_COAUTHOR_MODEL = re.compile(
    r"^co-authored-by[ \t]*:[ \t]*(claude[ \t]+[^<\s][^<\n]*?)[ \t]*"
    r"<noreply@anthropic\.com>[ \t]*$",
    re.MULTILINE | re.IGNORECASE,
)


def checked(message: str) -> str:
    """The clerk version the Clerk-Checked trailer names, or "".

    Only the last paragraph is read, as git reads trailers, so a body line that
    quotes the label does not count. The check reads a branch's own commits, never a
    squashed message, so the line is where the hook put it.
    """
    block = message.replace("\r\n", "\n").strip().rsplit("\n\n", 1)[-1]
    found = CHECKED_LINE.search(block)
    return found.group(1).strip() if found else ""


def provenance(message: str) -> tuple[str, str]:
    """(tool, accountable person) named in a commit message, "" for each one missing.

    Reads the lines wherever they sit, not only as git trailers. Git treats just the
    last paragraph as trailers, and a squash merge puts `Co-authored-by` lines after
    ours or joins several messages into a list, so `%(trailers)` misses them.
    For reporting only: accepted findings are still read as strict trailers.
    """
    tool = _TOOL_LINE.search(message)
    human = _HUMAN_LINE.search(message)
    return (tool.group(1).strip() if tool else "", human.group(1).strip() if human else "")


def safe_model(value: object) -> str:
    """The model name if it is one short line of plain characters, else ""."""
    text = value.strip() if isinstance(value, str) else ""
    return text if _SAFE_MODEL.fullmatch(text) else ""


def reported_model(payload: dict) -> str:
    """The model an agent hook payload reports for its session, or ""."""
    for key in ("model", "modelId", "model_id"):
        value = payload.get(key)
        if isinstance(value, dict):  # e.g. {"id": "...", "display_name": "..."}
            value = value.get("id")
        if safe_model(value):
            return safe_model(value)
    return ""


def message_models(text: str) -> list[str]:
    """Models the commit message names in Claude Code's Co-Authored-By line, in order."""
    found = _COAUTHOR_MODEL.findall(text.replace("\0", "").replace("\r", ""))
    unique: dict[tuple[str, ...], str] = {}
    for model in filter(None, map(safe_model, found)):
        unique.setdefault(_model_key(model), model)
    return list(unique.values())


def _model_key(model: str) -> tuple[str, ...]:
    """The model's name in words, without a context window ("(1M context)", "[1m]") or date."""
    words = re.findall(r"[a-z0-9]+", re.sub(r"[(\[].*", "", model.lower()))
    return tuple(words[:-1] if words and re.fullmatch(r"\d{8}", words[-1]) else words)


def _same_model(a: str, b: str) -> bool:
    """True when two spellings name one model, as `claude-fable-5-2` and `Claude Fable 5.2`."""
    return _model_key(a) == _model_key(b)


def choose_model(session: str, named: list[str], env: str) -> tuple[str, str]:
    """(model for the trailer, one-line note or ""), most specific source first."""
    if session or not named:
        return session or env, ""
    if len(named) == 1 and _same_model(env, named[0]):
        return env, ""  # the same model, and CLERK_MODEL spells out its exact id
    model = ", ".join(named)
    if not env or any(_same_model(env, n) for n in named):
        return model, ""
    note = (
        f"clerk: CLERK_MODEL says {env} but the commit message names {model}, so "
        "AI-Assisted-By records the message's; CLERK_MODEL is set per environment, not session."
    )
    return model, note


def record_activity(root: Path, agent: str, session: str = "") -> None:
    """Called on every agent hook event. One small write, no model tokens."""
    path = root / ACTIVITY
    data = {"agent": agent, "time": time.time(), "session": session}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Replace the file whole, so a commit during parallel tool calls never reads half.
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(data))
        os.replace(tmp, path)
    except OSError:
        with contextlib.suppress(OSError, UnboundLocalError):
            os.unlink(tmp)  # labelling is best effort; never break the agent over it


def _recent_activity(root: Path, config: Config) -> dict:
    """The last agent hook event's record, if it falls within the AI window, else {}."""
    window = config.section("team")["ai_window_minutes"] * 60
    try:
        data = json.loads((root / ACTIVITY).read_text(encoding="utf-8"))
        if isinstance(data, dict) and time.time() - float(data.get("time", 0)) <= window:
            return data
    except (OSError, ValueError, TypeError):  # JSONDecodeError is a ValueError
        pass
    return {}


def active_tool(root: Path, config: Config, use_env: bool = True) -> str:
    """Display name of the AI tool behind this commit, or "" for a human-only commit."""
    if use_env and os.environ.get("CLERK_AI_TOOL"):
        return os.environ["CLERK_AI_TOOL"]
    agent = str(_recent_activity(root, config).get("agent", ""))
    if agent:
        return adapters.AGENT_NAMES.get(agent, "an AI coding agent")
    if use_env and os.environ.get("CLAUDECODE") == "1":
        return adapters.AGENT_NAMES["claude"]
    return ""


# Identities that belong to tools, not people. GitHub's private
# "users.noreply.github.com" addresses are real people, so they are not listed.
BOT_EMAILS = {"noreply@anthropic.com", "noreply@github.com", "action@github.com"}
BOT_NAMES = {"claude", "copilot", "kiro", "github-actions", "gitlab-ci"}
UNKNOWN = "unknown"


def is_bot(name: str, email: str) -> bool:
    return (
        "[bot]" in name or "[bot]" in email
        or email.lower() in BOT_EMAILS or name.strip().lower() in BOT_NAMES
    )  # fmt: skip


def accountable(root: Path) -> str:
    """The person who answers for the work: CLERK_ACCOUNTABLE, else the git identity.

    A bot identity never counts as accountable: the trailer then says "unknown",
    so the gap is visible in history rather than hidden behind a tool's name.
    """
    if os.environ.get("CLERK_ACCOUNTABLE"):
        return os.environ["CLERK_ACCOUNTABLE"]
    name = git.run(root, "config", "user.name", check=False).strip()
    email = git.run(root, "config", "user.email", check=False).strip()
    if is_bot(name, email):
        return UNKNOWN
    return f"{name} <{email}>" if email else name


def add(
    root: Path, config: Config, message_file: str, source: str = "", notes: list[str] | None = None
) -> str:
    """Add trailers to the commit message file. Returns the tool named, or "".

    A note for the person, such as CLERK_MODEL disagreeing with the message, goes in notes.
    """
    if source in SKIP_SOURCES:
        return ""
    tool = active_tool(root, config)
    if not tool:
        return ""
    model, found = _model(root, config, message_file)
    if notes is not None:
        notes.extend(found)
    args = ["--trailer", f"{TOOL_TRAILER}: {tool}" + (f" ({model})" if model else "")]
    human = accountable(root)
    if human:
        args += ["--trailer", f"{HUMAN_TRAILER}: {human}"]
    command = git.command("interpret-trailers", "--in-place", "--if-exists", "doNothing")
    # A slow git should not fail the commit: the trailers are a label, not a check.
    with contextlib.suppress(subprocess.TimeoutExpired):
        # A list of arguments with no shell, so the model name cannot inject a command.
        subprocess.run(
            [*command, *args, message_file],  # nosemgrep: dangerous-subprocess-use-tainted-env-args
            cwd=root,
            capture_output=True,
            timeout=30,
        )
    return tool


def _model(root: Path, config: Config, message_file: str) -> tuple[str, list[str]]:
    session = _recent_activity(root, config).get("session")
    reported = SessionState.load(root, session).model if isinstance(session, str) else ""
    try:
        text = Path(message_file).read_bytes().decode("utf-8", errors="replace")
    except OSError:
        text = ""
    raw = os.environ.get("CLERK_MODEL", "")
    env = safe_model(raw)
    # Earlier versions used any value; say so rather than drop one without a word.
    notes = [IGNORED_CLERK_MODEL] if raw and not env else []
    model, note = choose_model(safe_model(reported), message_models(text), env)
    # An amend keeps the label it has (--if-exists doNothing), so a note would be untrue.
    if note and not _TOOL_LINE.search(text):
        notes.append(note)
    return model, notes
