"""Label AI-assisted commits with the tool used and the accountable person.

Agent hooks record which agent was last active in this worktree. When a
commit follows soon after, the git ``prepare-commit-msg`` hook adds trailers:

    AI-Assisted-By: Claude Code (claude-opus-5-5)
    Accountable-Human: Ada Lovelace <ada@example.gov.uk>

Trailers are standard git metadata, so reviewers, `git log` and audit tools
can see which changes had AI help and who answers for them.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

from clerk_of_works import adapters, git
from clerk_of_works.config import Config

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


def record_activity(root: Path, agent: str) -> None:
    """Called on every agent hook event. One small write, no model tokens."""
    path = root / ACTIVITY
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"agent": agent, "time": time.time()}), encoding="utf-8")
    except OSError:
        pass  # labelling is best effort; never break the agent over it


def active_tool(root: Path, config: Config, use_env: bool = True) -> str:
    """Display name of the AI tool behind this commit, or "" for a human-only commit."""
    if use_env and os.environ.get("CLERK_AI_TOOL"):
        return os.environ["CLERK_AI_TOOL"]
    window = config.section("team")["ai_window_minutes"] * 60
    try:
        data = json.loads((root / ACTIVITY).read_text(encoding="utf-8"))
        recent = time.time() - float(data.get("time", 0)) <= window
        agent = str(data.get("agent", ""))
    except (OSError, ValueError, json.JSONDecodeError):
        recent, agent = False, ""
    if recent and agent:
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


def add(root: Path, config: Config, message_file: str, source: str = "") -> str:
    """Add trailers to the commit message file. Returns the tool named, or ""."""
    if source in SKIP_SOURCES:
        return ""
    tool = active_tool(root, config)
    if not tool:
        return ""
    model = os.environ.get("CLERK_MODEL", "")
    args = ["--trailer", f"{TOOL_TRAILER}: {tool}" + (f" ({model})" if model else "")]
    human = accountable(root)
    if human:
        args += ["--trailer", f"{HUMAN_TRAILER}: {human}"]
    command = ["git", "interpret-trailers", "--in-place", "--if-exists", "doNothing"]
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
