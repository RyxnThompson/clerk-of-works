"""Agent hook handler shared by every adapter.

Each agent sends a slightly different JSON payload on stdin. ``normalise``
maps them onto one shape so the guardrails are written once. Blocking uses
exit code 2 with the reason on stderr, which Claude Code treats as a block
and Kiro treats as an error that stops the tool call. Advice is printed on
stdout (Kiro, generic) or as ``additionalContext`` JSON (Claude Code).
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from clerk_of_works import accept, checks, git, guards, shell, team, trailers
from clerk_of_works import config as config_mod
from clerk_of_works.checks import files, secrets
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding, fails, has_blocking, render_text
from clerk_of_works.paths import matches_any
from clerk_of_works.paths import normalise as normalise_path
from clerk_of_works.session import (
    SessionState,
    estimated_tokens,
    fingerprint,
    forget_call,
    record_call,
    tokens_from_transcript,
)

BLOCK = 2
_PATH_KEYS = (
    "file_path", "path", "filePath", "target_file", "targetFile", "notebook_path",
    "filename", "file",
)  # fmt: skip
_CONTENT_KEYS = (
    "content", "new_string", "new_str", "file_text", "text", "contents", "newContent", "new_source"
)  # fmt: skip
_COMMAND_KEYS = ("command", "cmd", "script")
_NO_VERIFY = re.compile(r"\bgit\b[^|;&\n]*\b(commit|push|merge|rebase|am)\b[^|;&\n]*--no-verify")
_COMMIT_N = re.compile(r"\bgit\b[^|;&\n]*\bcommit\b[^|;&\n]*\s-[a-zA-Z]*n[a-zA-Z]*\b")
_HOOKS_PATH = re.compile(r"(?i)core\.hookspath")
_FORCE_PUSH = re.compile(r"\bgit\s+push\b.*(--force\b|\s-f\b|--force-with-lease|\s\+\S)")
_PROTECTED_BRANCH = re.compile(r"\b(main|master|trunk)\b")
# A Clerk-Accepted trailer at the start of a line, as in a commit message.
_ACCEPT_TRAILER = re.compile(r"(?im)^clerk-accepted\s*[:=]")
_ACCEPT_IN_COMMAND = re.compile(r"(?i)clerk-accepted\s*[:=]")
# Tools that only read: they may look anywhere, including protected files.
_READ_ONLY_TOOLS = re.compile(
    r"^(read|view|grep|glob|ls|cat|open|fetch|search|find|notebookread|todoread)\w*$"
    r"|^web(fetch|search)$|^mcp__.*__(get|list|read|search|fetch|query)\w*$",
    re.I,
)
_WRITE_TOOLS = re.compile(
    r"(write|edit|create|patch|replace|insert|append|delete|remove|move|rename|notebook)", re.I
)


@dataclass
class Event:
    agent: str
    tool: str = ""
    tool_input: dict[str, Any] = field(default_factory=dict)
    tool_output: str = ""
    session_id: str = "default"
    transcript_path: str | None = None
    stop_hook_active: bool = False
    cwd: str = ""

    def base(self, config: Config) -> Path:
        """The folder the agent is working in: relative paths start here."""
        if self.cwd and Path(self.cwd).is_dir():
            return Path(self.cwd).resolve()
        return config.root

    @property
    def writes(self) -> bool:
        """True when the tool changes the file at ``path``. Reading is never blocked."""
        if not self.path or self.tool_input.get("command") == "view":
            return False
        if self.tool_input.get("edits") or any(
            isinstance(self.tool_input.get(k), str) for k in _CONTENT_KEYS
        ):
            return True
        return bool(_WRITE_TOOLS.search(self.tool)) and not _READ_ONLY_TOOLS.match(self.tool)

    @property
    def path(self) -> str:
        for key in _PATH_KEYS:
            value = self.tool_input.get(key)
            if isinstance(value, str) and value:
                return value
        return ""

    @property
    def content(self) -> str:
        parts = [
            self.tool_input[k] for k in _CONTENT_KEYS if isinstance(self.tool_input.get(k), str)
        ]
        for edit in self.tool_input.get("edits", []) or []:
            if isinstance(edit, dict):
                parts.extend(str(edit.get(k, "")) for k in ("new_string", "new_str", "content"))
        return "\n".join(parts)

    @property
    def command(self) -> str:
        for key in _COMMAND_KEYS:
            value = self.tool_input.get(key)
            if isinstance(value, str):
                return value
        return ""


def _first(data: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in data and data[key] not in (None, ""):
            return data[key]
    return default


def normalise(agent: str, payload: dict[str, Any]) -> Event:
    tool = _first(payload, "tool_name", "toolName", "tool", "name", default="")
    if isinstance(tool, dict):
        tool = tool.get("name", "")
    tool_input = _first(
        payload, "tool_input", "toolInput", "toolArgs", "input", "arguments", "parameters", "args"
    )
    if isinstance(tool_input, str):
        try:
            tool_input = json.loads(tool_input)
        except json.JSONDecodeError:
            tool_input = {"command": tool_input}
    output = _first(
        payload,
        "tool_response",
        "toolResponse",
        "tool_result",
        "toolResult",
        "tool_output",
        "output",
        "result",
    )
    return Event(
        agent=agent,
        tool=str(tool),
        tool_input=tool_input if isinstance(tool_input, dict) else {},
        tool_output=output if isinstance(output, str) else json.dumps(output or "", default=str),
        session_id=str(
            _first(payload, "session_id", "sessionId", "conversation_id", default="default")
        ),
        transcript_path=_first(payload, "transcript_path", "transcriptPath"),
        stop_hook_active=bool(payload.get("stop_hook_active", False)),
        cwd=payload.get("cwd") if isinstance(payload.get("cwd"), str) else "",
    )


def _absolute(path: str, base: Path) -> Path:
    candidate = Path(os.path.expanduser(path))
    return (candidate if candidate.is_absolute() else base / candidate).resolve()


def _relative(path: str, root: Path, base: Path | None = None) -> str:
    """Path relative to the project root, or the path as given if it is outside."""
    try:
        return _absolute(path, base or root).relative_to(root).as_posix()
    except ValueError:
        return path


# --- guardrails -------------------------------------------------------------


def guard_write(event: Event, config: Config) -> list[Finding]:
    rel = _relative(event.path, config.root, event.base(config))
    if not rel:
        return []
    if files.is_protected(rel, config):
        return [files.protected_finding(rel)]
    if files.is_forbidden(rel, config):
        return [files.forbidden_finding(rel)]
    team = files.guard_team_files(rel, config)
    if team:
        return team
    if _ACCEPT_TRAILER.search(event.content):
        return [_forged_acceptance()]
    lines = list(enumerate(event.content.splitlines(), start=1))
    return secrets.scan_text(rel, lines)


def _forged_acceptance() -> Finding:
    return Finding(
        "hook-bypass",
        "block",
        "agents cannot record that a finding was accepted",
        fix="fix the finding, or ask a person to run `clerk accept`",
    )


def guard_command(event: Event, config: Config) -> list[Finding]:
    simples = shell.commands(event.command, event.base(config))
    findings = _hook_bypass(event.command)
    findings += _people_only(simples, config)
    findings += _shell_writes(simples, config)
    return findings


def _hook_bypass(command: str) -> list[Finding]:
    findings = []
    if _NO_VERIFY.search(command) or _COMMIT_N.search(command) or _HOOKS_PATH.search(command):
        findings.append(
            Finding(
                "hook-bypass",
                "block",
                "skipping or redirecting git hooks is not allowed",
                fix="fix the failing check instead of bypassing it",
            )
        )
    if _FORCE_PUSH.search(command) and _PROTECTED_BRANCH.search(command):
        findings.append(
            Finding(
                "hook-bypass",
                "block",
                "force push to a protected branch",
                fix="push to a branch and open a pull request",
            )
        )
    if _ACCEPT_IN_COMMAND.search(command):
        findings.append(_forged_acceptance())
    return findings


def _clerk_args(words: list[str]) -> list[str] | None:
    """The arguments of a `clerk` or `python -m clerk_of_works` command, else None."""
    if not words:
        return None
    if shell.program(words[0]) == "clerk":
        args = words[1:]
    elif shell.program(words[0]) in ("python", "py") and words[1:3] == ["-m", "clerk_of_works"]:
        args = words[3:]
    else:
        return None
    if args[:1] == ["-C"]:
        args = args[2:]
    return args


def _people_only(simples: list[shell.Simple], config: Config) -> list[Finding]:
    """Commands that change the guardrails themselves are for people, not agents."""
    findings = []
    for simple in simples:
        args = _clerk_args(simple.words)
        if not args:
            continue
        sub, rest = args[0], [a for a in args[1:] if not a.startswith("-")]
        if sub == "approve" and rest:
            findings.append(
                Finding(
                    "shared-core",
                    "block",
                    "agents cannot approve their own edits to shared files",
                    fix="ask a person to run `clerk approve` if the change is needed",
                )
            )
        elif (sub == "accept" and rest) or sub == "uninstall":
            findings.append(
                Finding(
                    "hook-bypass",
                    "block",
                    f"only a person can run `clerk {sub}`",
                    fix="fix the finding, or ask the user",
                )
            )
        elif sub == "task" and rest[:1] in (["scope"], ["start"]):
            findings += _task_scope_change(rest[0], args, config)
    return findings


def _task_scope_change(action: str, args: list[str], config: Config) -> list[Finding]:
    task, scope = guards.active_scope(config.root)
    if (
        action == "start"
        and "--scope" not in args
        and not any(a.startswith("--scope=") for a in args)
    ):
        if not scope:
            return []
        reason = f"a person limited task {task} to {', '.join(scope)}"
    else:
        reason = "only a person can set what a task may change"
    return [
        Finding(
            "scope-fence",
            config.severity("scope-fence"),
            reason,
            fix="ask the user to start the task or change its scope",
        )
    ]


def _shell_writes(simples: list[shell.Simple], config: Config) -> list[Finding]:
    """Protected files and the scope fence apply to shell writes as well as edit tools."""
    findings: list[Finding] = []
    for simple in simples:
        for target, tree in shell.write_targets(simple):
            path = shell.resolve(simple, target)
            # None: it depends on a folder or variable we cannot see; judge it as written.
            rel = normalise_path(target) if path is None else _relative(str(path), config.root)
            if files.is_protected(rel, config) or (tree and files.covers_protected(rel, config)):
                findings.append(files.protected_finding(rel))
            elif path is not None:
                wildcard = shell.WILDCARD.search(target) is not None
                if wildcard:
                    path = shell.fixed_folder(path)
                findings += guards.scope_fence(path, config, wildcard=wildcard)
    return findings[:5]


def guard_loop(event: Event, config: Config, state: SessionState) -> list[Finding]:
    loops = config.section("loops")
    fp = fingerprint(event.tool, event.tool_input)
    count = record_call(state, fp, loops["window"])
    if count < loops["repeat_limit"]:
        return []
    forget_call(state, fp)
    return [
        Finding(
            "loop-detected",
            "block",
            f"the same {event.tool or 'tool'} call has been made {count} times",
            fix="stop repeating it: change approach, read the error again, or ask the user",
        )
    ]


def context_advice(event: Event, config: Config, state: SessionState) -> str:
    ctx = config.section("context")
    state.estimated_chars += len(json.dumps(event.tool_input, default=str)) + len(event.tool_output)
    used = tokens_from_transcript(event.transcript_path) or estimated_tokens(state)
    ratio = used / ctx["window_tokens"]
    messages = {
        "stop": "Stop now: write a handoff note (`clerk task log`) and end the session; "
        "the next session resumes from task state.",
        "warning": "Write progress and open questions to task state now, then compact "
        "or start a fresh session.",
        "advisory": "Finish the current step before starting anything large.",
    }
    for level in ("stop", "warning", "advisory"):
        if ratio >= ctx[level]:
            if level in state.levels_fired:
                return ""
            state.levels_fired.append(level)
            pct = round(ratio * 100)
            return f"clerk: context about {pct}% full ({used // 1000}k tokens). {messages[level]}"
    return ""


def risk_advice(event: Event, config: Config, state: SessionState) -> str:
    if not event.writes:
        return ""
    rel = _relative(event.path, config.root, event.base(config))
    if not rel or rel in state.risk_files_noted:
        return ""
    if matches_any(rel, config.section("paths")["high_risk"]):
        state.risk_files_noted.append(rel)
        return f"clerk: {rel} is a high-risk zone; keep changes small and flag for human review."
    return ""


def stale_context_advice(config: Config, state: SessionState) -> str:
    """Once per session, say when team rules changed on base since the session began.

    Checks on the first call and then every few calls, so it costs one git
    command now and then and no model tokens unless something changed.
    """
    state.calls += 1
    every = config.section("team")["context_check_every"]
    if state.context_warned or (state.calls != 1 and state.calls % every):
        return ""
    current = team.context_fingerprint(config.root, config)
    if not state.context_hash:
        state.context_hash = current
        return ""
    if current == state.context_hash:
        return ""
    state.context_warned = True
    return (
        "clerk: AGENTS.md or other team rules changed on main since this session started. "
        "Re-read AGENTS.md and rebase onto main before continuing."
    )


# --- event handlers ----------------------------------------------------------


@dataclass
class Result:
    block_reason: str = ""
    advice: str = ""


def on_pre_tool(event: Event, config: Config, state: SessionState) -> Result:
    findings: list[Finding] = []
    if event.writes:
        findings += guard_write(event, config)
        findings += guards.scope_fence(_absolute(event.path, event.base(config)), config)
    if event.command:
        findings += guard_command(event, config)
        findings += guards.retry_before_run(event.command, config, state)
        if not has_blocking(findings):  # only go online when nothing else blocks
            findings += guards.install_check(event.command, config, cwd=event.base(config))
    findings += guard_loop(event, config, state)
    if has_blocking(findings):
        return Result(block_reason="\n".join(f.render() for f in findings))
    return Result()


def on_post_tool(event: Event, config: Config, state: SessionState) -> Result:
    advice = (
        context_advice(event, config, state),
        risk_advice(event, config, state),
        stale_context_advice(config, state),
        guards.untrusted_notice(event.tool, state),
        guards.secrets_notice(state),
        guards.retry_after_run(event.command, event.tool_output, config, state),
    )
    notes = [n for n in advice if n]
    return Result(advice="\n".join(notes))


def on_stop(event: Event, config: Config, state: SessionState) -> Result:
    try:
        changes = git.collect(config.root, "worktree")
    except git.GitError:
        return Result()
    findings, ran = checks.run_all(changes, config)
    findings, _ = accept.apply(findings, accept.accepted_for(config.root, "worktree", None))
    fail_on = config.section("checks")["fail_on"]
    blocking = [f for f in findings if fails(f, fail_on)]
    if not blocking:
        warnings = render_text(findings, ran) if findings else ""
        return Result(advice=warnings)
    if state.stop_blocks >= config.section("loops")["stop_retries"]:
        return Result(
            advice="clerk: blocking checks still fail; tell the user what is outstanding.\n"
            + render_text(blocking, ran)
        )
    state.stop_blocks += 1
    return Result(
        block_reason="Not done: fix these before finishing.\n" + render_text(blocking, ran)
    )


HANDLERS = {"pre-tool": on_pre_tool, "post-tool": on_post_tool, "stop": on_stop}


def _claude(event_name: str, result: Result) -> int:
    if result.block_reason:
        print(result.block_reason, file=sys.stderr)
        return BLOCK
    if result.advice and event_name == "post-tool":
        output = {"hookEventName": "PostToolUse", "additionalContext": result.advice}
        print(json.dumps({"hookSpecificOutput": output}))
    elif result.advice:
        print(result.advice)
    return 0


def _copilot(event_name: str, result: Result) -> int:
    """GitHub Copilot reads decisions from JSON on stdout (camelCase hook events)."""
    if result.block_reason and event_name == "pre-tool":
        decision = {"permissionDecision": "deny", "permissionDecisionReason": result.block_reason}
        print(json.dumps(decision))
    elif result.block_reason:
        print(json.dumps({"decision": "block", "reason": result.block_reason}))
    elif result.advice:
        print(json.dumps({"additionalContext": result.advice}))
    return 0


def _plain(event_name: str, result: Result) -> int:
    """Kiro and generic agents: non-zero blocks, stdout on success adds context."""
    if result.block_reason:
        print(result.block_reason, file=sys.stderr)
        return BLOCK
    if result.advice:
        print(result.advice)
    return 0


EMITTERS = {"claude": _claude, "copilot": _copilot}


def emit(agent: str, event_name: str, result: Result) -> int:
    return EMITTERS.get(agent, _plain)(event_name, result)


def handle(agent: str, event_name: str, raw: str, root: Path) -> int:
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    cwd = payload.get("cwd")
    config = config_mod.load(Path(cwd) if isinstance(cwd, str) and Path(cwd).is_dir() else root)
    event = normalise(agent, payload)
    trailers.record_activity(config.root, agent)
    state = SessionState.load(config.root, event.session_id)
    key = fingerprint(event_name, [event.tool.lower(), event.tool_input])
    if state.is_duplicate(key, agent):
        # Copilot also runs hooks from .claude/settings.json, so one tool call can
        # arrive twice. Repeat the first answer without counting the call again.
        result = Result(block_reason=state.last_block, advice="")
    else:
        result = HANDLERS[event_name](event, config, state)
        state.remember(key, agent, result.block_reason)
    state.save()
    return emit(agent, event_name, result)
