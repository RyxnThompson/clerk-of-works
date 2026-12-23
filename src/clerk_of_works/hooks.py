"""Agent hook handler shared by every adapter.

Each agent sends a slightly different JSON payload on stdin. ``normalise``
maps them onto one shape so the guardrails are written once. Blocking uses
exit code 2 with the reason on stderr, which Claude Code treats as a block
and Kiro treats as an error that stops the tool call. Advice is printed on
stdout (Kiro, generic) or as ``additionalContext`` JSON (Claude Code).
"""

from __future__ import annotations

import argparse
import contextlib
import itertools
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from clerk_of_works import (
    accept,
    caught,
    checks,
    git,
    guards,
    outcome,
    people,
    shell,
    tasks,
    team,
    trailers,
)
from clerk_of_works import config as config_mod
from clerk_of_works.checks import files, secrets
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding, fails, has_blocking, render_text, shown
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
# An acceptance at the start of a line of a commit message, and git told to write one.
_ACCEPTANCE = re.compile(rf"(?im)^{accept.TRAILER}[ \t]*[:=]")
_TRAILER_KEY = re.compile(rf"(?i)trailer\..+\.key=\s*{accept.TRAILER}\b.*")
# git commit and merge options whose value goes in the message: `-m x`, `-amx`,
# `--message=x` and `--trailer x`, with the shortened names git allows.
_MESSAGE = re.compile(r"(?s)-[aeinopqsvz]*m(.*)|--(?:m|me|mes\w*|tr\w*)(?:=(.*))?")
# What a command may be run through and still be seen; clerk itself refuses the rest.
_RUN_THROUGH = (["uv", "run"], ["uvx"], ["poetry", "run"], ["mise", "exec", "--"],
                ["mise", "x", "--"])  # fmt: skip
# Paths named in a patch, as apply_patch-style tools and `git apply` take them.
_PATCH_PATH = re.compile(
    r"^(?:\*\*\* (?:Add|Update|Delete) File: |\*\*\* Move to: "
    r"|\+\+\+ (?:b/)?|--- (?:a/)?)(\S.*?)\s*$",
    re.M,
)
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
    model: str = ""

    def base(self, config: Config) -> Path:
        """The folder the agent is working in: relative paths start here."""
        if self.cwd and Path(self.cwd).is_dir():
            return Path(self.cwd).resolve()
        return config.root

    @property
    def writes(self) -> bool:
        """True when the tool changes the file at ``path``. Reading is never blocked."""
        if not self.path:
            return False
        if self._edits or any(isinstance(self.tool_input.get(k), str) for k in _CONTENT_KEYS):
            return True
        if self.tool_input.get("command") == "view":  # the text editor tool, reading
            return False
        return bool(_WRITE_TOOLS.search(self.tool)) and not _READ_ONLY_TOOLS.match(self.tool)

    @property
    def _edits(self) -> list[dict]:
        edits = self.tool_input.get("edits")
        return [e for e in edits if isinstance(e, dict)] if isinstance(edits, list) else []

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
        for edit in self._edits:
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


def _tool_input(payload: dict[str, Any]) -> Any:
    """The tool's input as the agent sent it: an object, or text (JSON or a command).
    None when there is none, which is normal; anything else is one that cannot be read."""
    value = _first(
        payload, "tool_input", "toolInput", "toolArgs", "input", "arguments", "parameters", "args"
    )
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (ValueError, RecursionError):
            decoded = value
        value = {"command": decoded} if isinstance(decoded, str) else decoded
    return value


def normalise(agent: str, payload: dict[str, Any]) -> Event:
    tool = _first(payload, "tool_name", "toolName", "tool", "name", default="")
    if isinstance(tool, dict):
        tool = tool.get("name", "")
    tool_input = _tool_input(payload)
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
        model=trailers.reported_model(payload),
    )


def _absolute(path: str, base: Path) -> Path:
    candidate = Path(os.path.expanduser(path.replace("\0", "")))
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
    if secrets.ALLOW_MARKER in event.content:  # before the scan, and whatever it would find
        return [_own_allow_marker(rel)]
    lines = list(enumerate(event.content.splitlines(), start=1))
    return secrets.scan_text(rel, lines)


def _own_allow_marker(rel: str) -> Finding:
    """An early guard only: the commit and CI checks report every marker a change adds."""
    return Finding(
        secrets.RULE,
        "block",
        f"agents cannot write the `{secrets.ALLOW_MARKER}` marker: only a person adds it",
        path=rel,
        fix="leave the marker out and ask a person; they add it if the value is not a secret",
    )


def _forged_acceptance() -> Finding:
    return Finding(
        "hook-bypass",
        "block",
        "agents cannot record that a finding was accepted",
        fix="fix the finding, or ask a person to run `clerk accept`",
    )


def guard_command(event: Event, config: Config) -> list[Finding]:
    command, base = event.command, event.base(config)
    simples = shell.commands(command, base)
    closely = shell.commands(command, base, closely=True)
    findings = _forged_line(closely) + _people_only(closely, config)
    findings += _shell_guard(simples, config)
    if not findings and shell.feeds_a_shell(simples):
        # Text fed to a shell is code: any protected name in it, heredocs included, counts.
        hits = [h for w in shell.words_in(command) for h in _protected_hits(w, base, config, False)]
        findings += [files.protected_finding(hits[0])] if hits else []
    return findings + _patch_guard(command, base, config)


def _bypass(message: str, fix: str = "fix the failing check instead of bypassing it") -> Finding:
    return Finding("hook-bypass", "block", message, fix=fix)


def _run_through(words: list[str]) -> list[str]:
    """The command itself, past runners such as `uv run`, with its program's plain name."""
    words = [shell.program(w) for w in words[:1]] + words[1:]
    for runner in _RUN_THROUGH:
        if words[: len(runner)] == runner:
            return _run_through(words[len(runner) :])
    return words


def _forged_line(simples: list[shell.Simple]) -> list[Finding]:
    """A `git commit` or `git merge` that is given an acceptance to write."""
    for simple in simples:
        words = _run_through(simple.words)
        sub, rest = shell.git_subcommand(words[1:])
        if not words or words[0] != "git" or sub not in ("commit", "merge"):
            continue
        before = words[1 : len(words) - len(rest) - 1]
        keyed = any(o == "-c" and _TRAILER_KEY.fullmatch(v) for o, v in itertools.pairwise(before))
        if keyed or any(_ACCEPTANCE.search(text) for text in _message_texts(rest)):
            return [_forged_acceptance()]
    return []


def _message_texts(args: list[str]) -> list[str]:
    """What the arguments of `git commit` or `git merge` put in the message."""
    texts = []
    left = iter(args)
    for arg in left:
        if arg == "--":  # only paths follow
            break
        if match := _MESSAGE.fullmatch(arg):
            joined = match.group(1) or match.group(2)
            texts.append(next(left, "") if joined is None else joined)
    return texts


def _clerk_arguments(words: list[str]) -> list[str] | None:
    """The arguments ``clerk`` is given, or None when another program runs."""
    words = _run_through(words)
    if words[:1] == ["clerk"]:
        return words[1:]
    if words[:1] in (["python"], ["py"]) and "-m" in words:
        at = words.index("-m")
        options = all(w.startswith("-") for w in words[1:at])
        if options and words[at + 1 : at + 2] == ["clerk_of_works"]:
            return words[at + 2 :]
    return None


def _parsed_clerk(words: list[str]) -> argparse.Namespace | None:
    """The command as ``clerk`` parses it, or None when that is not what runs."""
    from clerk_of_works import cli  # here, because cli imports this module

    args = _clerk_arguments(words)
    return None if args is None else cli.parsed(args)


def _people_only(simples: list[shell.Simple], config: Config) -> list[Finding]:
    """Commands that change the guardrails themselves are for people, not agents."""
    for simple in simples:
        args = _parsed_clerk(simple.words)
        cwd = simple.cwd or config.root
        wanted = people.action(args, cwd) if args else ""
        if wanted == "approve":
            return [
                Finding(
                    "shared-core",
                    "block",
                    "agents cannot approve their own edits to shared files",
                    fix="ask a person to run `clerk approve` if the change is needed",
                )
            ]
        if wanted == "task start":
            task, scope = guards.active_scope(config_mod.find_root(cwd / args.root))
            return [_scope_finding(config, f"a person limited task {task} to {', '.join(scope)}")]
        if wanted.startswith("task"):
            return [_scope_finding(config, "only a person can set what a task may change")]
        if wanted:
            why = f"only a person can run `clerk {wanted}`"
            return [_bypass(why, "fix the finding, or ask the user")]
    return []


def _scope_finding(config: Config, reason: str) -> Finding:
    return Finding(
        "scope-fence",
        config.severity("scope-fence"),
        reason,
        fix="ask the user to start the task or change its scope",
    )


def _protected_hits(name: str, base: Path | None, config: Config, tree: bool) -> list[str]:
    """Protected paths that ``name`` (maybe a wildcard) refers to, relative to the root."""
    paths = shell.expand(base, name) if base is not None else []
    rels = [_relative(str(p), config.root) for p in paths] or [normalise_path(name)]
    return [
        rel
        for rel in rels
        if files.is_protected(rel, config) or (tree and files.covers_protected(rel, config))
    ]


def _shell_guard(simples: list[shell.Simple], config: Config) -> list[Finding]:
    """Protected files: any command that changes files and mentions one is blocked, however
    the write is spelled. Scope fence: the files common commands write."""
    findings: list[Finding] = []
    for simple in simples:
        redirect_hits = [
            h for name in simple.redirects for h in _protected_hits(name, simple.cwd, config, False)
        ]
        mention_hits: list[str] = []
        if not shell.read_only(simple) and not redirect_hits:
            mention_hits = [
                h
                for name in shell.mentions(simple)
                for h in _protected_hits(name, simple.cwd, config, False)
            ]
        targets = shell.write_targets(simple)
        target_hits = [
            h for t, tree in targets for h in _protected_hits(t, simple.cwd, config, tree)
        ]
        hits = redirect_hits or mention_hits or target_hits
        if hits:
            hint = ""
            if mention_hits and not redirect_hits and not target_hits:
                hint = shell.program(simple.words[0]) if simple.words else ""
            findings.append(files.protected_finding(hits[0], reading_hint=hint))
            continue
        for target, _ in targets:
            path = shell.resolve(simple, target)
            if path is None:
                continue
            wildcard = shell.WILDCARD.search(target) is not None
            findings += guards.scope_fence(
                shell.fixed_folder(path) if wildcard else path, config, wildcard=wildcard
            )
    return findings[:5]


def _patch_guard(text: str, base: Path, config: Config) -> list[Finding]:
    """Files named in a patch: `git apply` input or an apply_patch-style tool."""
    if "*** Begin Patch" not in text and "\n+++ " not in text:
        return []
    findings: list[Finding] = []
    for name in _PATCH_PATH.findall(text):
        if name == "/dev/null":
            continue
        rel = _relative(name, config.root, base)
        if files.is_protected(rel, config):
            return [files.protected_finding(rel)]
        findings += guards.scope_fence(_absolute(name, base), config)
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


def _strings(value: object):
    """Every string in a tool input, however deeply nested (MultiEdit's edits list, say)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def on_pre_tool(event: Event, config: Config, state: SessionState) -> Result:
    _record_session_head(config, state)
    if any("\0" in text for text in _strings(event.tool_input)):
        nul = _bypass("tool input contains a NUL character")
        caught.record(config.root, [nul], "agent", event.command)
        return Result(block_reason=nul.render())
    findings: list[Finding] = []
    if not event.command:  # apply_patch-style tools carry the patch in another field
        for value in event.tool_input.values():
            if isinstance(value, str):
                findings += _patch_guard(value, event.base(config), config)
    if event.writes:
        findings += guard_write(event, config)
        findings += guards.scope_fence(_absolute(event.path, event.base(config)), config)
    if event.command:
        findings += guard_command(event, config)
        findings += guards.retry_before_run(event.command, config, state)
        if not has_blocking(findings):  # only go online when nothing else blocks
            findings += guards.install_check(event.command, config, cwd=event.base(config))
    findings += guard_loop(event, config, state)
    caught.record(config.root, findings, "agent", event.command)
    if has_blocking(findings):
        return Result(block_reason="\n".join(f.render() for f in findings))
    return Result()


def _record_session_head(config: Config, state: SessionState) -> None:
    if state.session_start_head:
        if not state.session_start_ts:
            state.session_start_ts = float(int(time.time()))
        return
    sha = git.head(config.root) or git.EMPTY_TREE
    state.session_start_head = sha
    state.session_start_ts = float(int(time.time()))
    state.session_reflog_anchor = git.reflog_anchor(config.root)


def _record_clerk_command(command: str, base: Path, config: Config, state: SessionState) -> None:
    for simple in shell.commands(command, base):
        if not simple.words:
            continue
        name = shell.program(simple.words[0])
        if name == "clerk":
            args = simple.words[1:]
        elif (
            name.startswith("python") and "-m" in simple.words and "clerk_of_works" in simple.words
        ):
            idx = simple.words.index("clerk_of_works")
            args = simple.words[idx + 1 :]
        else:
            continue
        sub_words = [w.lower() for w in args if not w.startswith("-")]
        for i in range(len(sub_words)):
            key = " ".join(sub_words[: i + 1])
            if key not in state.clerk_commands:
                state.clerk_commands.append(key)
        if "task" in sub_words and "log" in sub_words:
            sha = git.head(config.root)
            if sha:
                state.log_head_at_last_log = sha


def _uses_tasks(root: Path) -> bool:
    return (root / tasks.STATE_DIR).is_dir()


def _task_reminder(event: Event, config: Config, state: SessionState) -> str:
    if not _uses_tasks(config.root):
        return ""
    if not event.writes:
        return ""
    if state.task_reminder_shown:
        return ""
    task_id, _ = guards.active_scope(config.root)
    if task_id:
        return ""
    if any(c.startswith("task") for c in state.clerk_commands):
        return ""
    state.task_reminder_shown = True
    return 'clerk: no active task. Run `clerk task start <id> "<title>"` to track this work.'


def _team_brief(config: Config, state: SessionState) -> str:
    if state.team_brief_shown:
        return ""
    state.team_brief_shown = True
    parts: list[str] = []
    try:
        brief = team.brief(config.root, config)
    except git.GitError:
        brief = ""
    if brief:
        parts.append(brief)
    task_id, _ = guards.active_scope(config.root)
    if task_id:
        passing, total = tasks.feature_counts(config.root, task_id)
        if total:
            if passing < total:
                first_failing = tasks.first_failing(config.root, task_id)
                if first_failing:
                    parts.append(f"Active task {task_id}: next failing feature: {first_failing}")
                else:
                    parts.append(f"Active task {task_id}: {passing}/{total} features passing.")
            else:
                parts.append(f"Active task {task_id}: all {total} features passing.")
    return "\n".join(parts)


def config_notice(config: Config, state: SessionState) -> str:
    """Once per session: the agent may not edit the config, so it tells the user."""
    if not config.problems or "config" in state.notices:
        return ""
    state.notices.append("config")
    said = "; ".join(shown(p.message) for p in config.problems[:3])
    more = f"; and {len(config.problems) - 3} more" if len(config.problems) > 3 else ""
    return (
        f"clerk: part of the config is not in force: {said}{more}. "
        "Tell the user: only a person may correct .clerk/config.toml."
    )


def on_post_tool(event: Event, config: Config, state: SessionState) -> Result:
    if event.command:
        _record_clerk_command(event.command, event.base(config), config, state)
    advice = (
        _team_brief(config, state),
        _task_reminder(event, config, state),
        context_advice(event, config, state),
        risk_advice(event, config, state),
        stale_context_advice(config, state),
        guards.untrusted_notice(event.tool, state),
        guards.secrets_notice(state),
        config_notice(config, state),
        guards.retry_after_run(event.command, event.tool_output, config, state),
    )
    notes = [n for n in advice if n]
    return Result(advice="\n".join(notes))


def _unpushed_advice(config: Config, state: SessionState) -> str:
    head = git.head(config.root)
    if head and head == state.unpushed_warned:
        return ""
    try:
        warning = team.unpushed_warning(config.root, config)
    except git.GitError:
        return ""
    if warning:
        state.unpushed_warned = head
    return warning


def _log_reminder(config: Config, state: SessionState) -> str:
    if not _uses_tasks(config.root):
        return ""
    task_id, _ = guards.active_scope(config.root)
    if not task_id:
        return ""
    head = git.head(config.root)
    if not head or head == state.session_start_head:
        return ""
    if head == state.log_head_at_last_log:
        return ""
    if head == state.log_reminder_shown:
        return ""
    state.log_reminder_shown = head
    return f'clerk: log progress before stopping: `clerk task log {task_id} "..."`'


def _session_changes(config: Config, state: SessionState) -> list[git.FileChange]:
    """Uncommitted work, and what this session's commits change. A file changed again
    since it was committed is judged by its newer version, if that could be read."""
    try:
        changes = git.collect(config.root, "worktree")
    except git.GitError:  # not a git repository, so there is nothing to read
        return []
    if not state.session_start_ts:
        return changes
    committed = git.collect_session(
        config.root, state.session_start_ts, state.session_start_head, state.session_reflog_anchor
    )
    seen = {c.path for c in changes if not c.unchecked}
    return changes + [c for c in committed if c.path not in seen]


def on_stop(event: Event, config: Config, state: SessionState) -> Result:
    changes = _session_changes(config, state)
    findings, ran = checks.run_all(changes, config)
    # For a person who reviews the change. Where an agent may not edit the file,
    # outcome.watch has already told it so, as protected-paths (#335).
    findings = [f for f in findings if f.rule != checks.protected.RULE]
    accepted = accept.accepted_for(config, "worktree", None)
    findings, _ = accept.apply(findings, accepted, config)
    caught.record_new(config.root, findings, "stop", state)
    fail_on = config.section("checks")["fail_on"]
    blocking = [f for f in findings if fails(f, fail_on)]
    if not blocking:
        parts = []
        if findings:
            parts.append(render_text(findings, ran))
        log_note = _log_reminder(config, state)
        if log_note:
            parts.append(log_note)
        unpushed = _unpushed_advice(config, state)
        if unpushed:
            parts.append(unpushed)
        return Result(advice="\n".join(parts))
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


def allow(agent: str, what: str, more: str = "") -> int:
    """Say what went wrong and let the call through: a clerk fault never refuses one."""
    print(f"clerk: {what}; allowing this call. Commit checks still apply.{more}", file=sys.stderr)
    if agent == "copilot":
        print("{}")
    return 0


def _read_payload(raw: str) -> tuple[dict[str, Any], str]:
    """The event an agent sent, and why it cannot be read, or "". What cannot be read must
    not pass for a call with nothing in it."""
    if not raw.strip():
        return {}, "it is empty"
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):
        return {}, "it is not valid JSON"
    if not isinstance(payload, dict):
        return {}, "it is not a JSON object"
    if not isinstance(_tool_input(payload), dict | None):
        return payload, "the tool input is neither an object nor text"
    return payload, ""


def _home(root: Path) -> Path:
    """The project whose hooks these are. It stays the same when the agent moves to another
    repository, so what the session first looked at is kept there."""
    project = os.environ.get("CLAUDE_PROJECT_DIR", "")
    return config_mod.find_root(project) if project and Path(project).is_dir() else root


def _saved(state: SessionState) -> bool:
    """A block that cannot be noted would come again for ever, so then it only advises."""
    try:
        return state.save()
    except OSError:
        return False


def _answer(
    event_name: str, event: Event, config: Config, state: SessionState, home: Path
) -> Result:
    """The handler's result, with what has changed on disk. Neither hides the other, and
    neither is lost when the other fails."""
    mine = state
    if home != config.root and not home.samefile(config.root):
        mine = SessionState.load(home, event.session_id)
    watched = config.root if (config.root / ".git").exists() else home
    try:
        said, blocks = outcome.watch(event_name, mine, watched)
    except Exception as exc:
        why = f"could not look for changes ({type(exc).__name__})"
        said, blocks = f"clerk: {outcome.RULE}: {why}. Tell the user.", False
    blocks = blocks and _saved(mine)
    try:
        result = HANDLERS[event_name](event, config, state)
    except Exception as exc:
        if not said:
            raise
        result = Result(advice=f"clerk: hook error ({type(exc).__name__}: {exc})")
    if said and (blocks or result.block_reason):
        parts = (said, result.block_reason, result.advice)
        result = Result(block_reason="\n".join(p for p in parts if p))
    elif said:
        result.advice = "\n".join(p for p in (said, result.advice) if p)
    if event_name == "stop" and not result.block_reason:
        mine.holds = 0
    if mine is not state:
        with contextlib.suppress(OSError):
            mine.save()
    return result


def handle(agent: str, event_name: str, raw: str, root: Path) -> int:
    payload, unread = _read_payload(raw)
    cwd = payload.get("cwd")
    config = config_mod.load(Path(cwd) if isinstance(cwd, str) and Path(cwd).is_dir() else root)
    event = normalise(agent, payload)
    trailers.record_activity(config.root, agent, event.session_id)
    if unread and event_name != "stop":  # before the state is touched: it is no repeat
        return allow(agent, f"could not read the hook's input ({unread})")
    if unread and not payload:  # Stop judges the worktree, which needs no input
        print(f"clerk: could not read the hook's input ({unread})", file=sys.stderr)
    state = SessionState.load(config.root, event.session_id)
    if event.model:  # most events do not repeat it, so keep the last one reported
        state.model = event.model
    key = fingerprint(event_name, [event.tool.lower(), event.tool_input])
    if state.is_duplicate(key, agent):
        # Copilot also runs hooks from .claude/settings.json, so one tool call can
        # arrive twice. Repeat the first answer without counting the call again.
        result = Result(block_reason=state.last_block, advice="")
    else:
        result = _answer(event_name, event, config, state, _home(root))
        state.remember(key, agent, result.block_reason)
    exit_code = emit(agent, event_name, result)
    with contextlib.suppress(OSError):
        state.save()
    return exit_code
