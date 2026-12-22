"""The commands that are for people: accepting a finding, approving a shared-core edit,
removing the clerk and setting what a task may change.

``clerk`` refuses them itself in a shell a coding agent started, which it knows by a
variable the agent's tool sets there. The agent hook refuses the same commands before
they run, for agents that set none. Both decide with ``action``, from the arguments as
``clerk`` parses them. This stops an agent doing it in passing. It does not stop one that
hides what it is: a person's approval of the pull request is the control for that.
"""

from __future__ import annotations

import argparse
import os
from collections.abc import Mapping
from pathlib import Path

from clerk_of_works import config, guards

# Variables a tool sets in the shells its agent starts and not in a person's own, with
# where its maker says so. Left out on purpose: CLAUDECODE, which Claude Code's IDE
# extensions also set in people's terminals, CURSOR_TRACE_ID and AI_AGENT.
MARKERS = (
    "CLAUDE_CODE_CHILD_SESSION",  # code.claude.com/docs/en/env-vars (2.1.172 and later)
    "CURSOR_AGENT",  # cursor.com/docs/agent/tools/terminal
    "GEMINI_CLI",  # geminicli.com/docs/tools/shell
    "CODEX_THREAD_ID",  # github.com/openai/codex/pull/10096
    "CODEX_SANDBOX",  # github.com/openai/codex, codex-rs/core/src/spawn.rs (macOS)
    "COPILOT_CLI",  # github.com/github/copilot-cli, changelog.md
    "COPILOT_AGENT_SESSION_ID",  # github.com/github/copilot-cli, changelog.md, 1.0.29
    "VSCODE_AGENT",  # code.visualstudio.com/updates/v1_121
    "AGENT_CONTEXT_OUT",  # Kiro: kiro.dev/docs/reference/built-in-tools
)


def marker(environ: Mapping[str, str]) -> str:
    """The first marker that says an agent's tool started this shell, or ""."""
    return next((name for name in MARKERS if environ.get(name)), "")


def action(args: argparse.Namespace, cwd: Path) -> str:
    """What a parsed ``clerk`` command, run in ``cwd``, does that is for people, or "".
    Listing acceptances or approvals is for anyone."""
    command = args.command
    if command == "accept":
        return command if args.id else ""
    if command == "approve":
        return command if args.path else ""
    if command == "task":
        command = f"task {args.task_command}"
    if command == "task start":
        if args.scope:
            return "task start --scope"
        fenced = guards.active_scope(config.find_root(cwd / args.root))[1]
        return command if fenced else ""
    return command if command in ("uninstall", "task scope") else ""


def refusal(args: argparse.Namespace) -> str:
    """Why this shell may not run the command, in one line, or "" when it may."""
    name = marker(os.environ)
    wanted = action(args, Path()) if name else ""
    if not wanted:
        return ""
    return (
        f"clerk: only a person can run `clerk {wanted}`, and {name} is set, so this is an "
        "agent's shell. A person runs it from a new terminal."
    )
