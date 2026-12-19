"""Agent hook handler shared by every adapter.

Each agent sends a slightly different JSON payload on stdin. ``normalise``
maps them onto one shape so the guardrails are written once. Blocking uses
exit code 2 with the reason on stderr, which Claude Code treats as a block
and Kiro treats as an error that stops the tool call. Advice is printed on
stdout (Kiro, generic) or as ``additionalContext`` JSON (Claude Code).
"""

from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from clerk_of_works import accept, checks, git, guards, shell, tasks, team, trailers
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
# git accepts any unambiguous prefix of a long option: --no-veri, --no-verif ...
_NO_VERIFY = re.compile(r"--no-veri")
_HOOKS_PATH = re.compile(r"(?i)core\.hookspath")
# As a git config key: core.hooksPath itself, or a config file pulled in by include.path
# that could set it. Matched on git's own arguments only, so `grep include.path` is fine.
_HOOKS_KEY = re.compile(
    r"(?i)^(--config-env=)?(core\.hookspath|include\.path|includeif\..*\.path)(=|$)"
)
_CONFIG_READ_FLAGS = {"--get", "--get-all", "--get-regexp", "--list", "-l"}
# git config options that take the next word as their value, whatever it looks like.
_CONFIG_VALUE_OPTIONS = {"-f", "--file", "--blob", "-t", "--type", "--default", "--comment",
                         "--value", "--url"}  # fmt: skip
# Every git config option. git takes an unambiguous prefix of a long one: --fil is --file.
_CONFIG_OPTIONS = _CONFIG_READ_FLAGS | _CONFIG_VALUE_OPTIONS | {
    "-z", "-e", "--global", "--system", "--local", "--worktree", "--get-urlmatch", "--get-color",
    "--get-colorbool", "--replace-all", "--add", "--unset", "--unset-all", "--rename-section",
    "--remove-section", "--edit", "--fixed-value", "--bool", "--int", "--bool-or-int", "--path",
    "--expiry-date", "--no-type", "--null", "--name-only", "--show-origin", "--show-scope",
    "--show-names", "--includes", "--no-includes", "--all", "--regexp"}  # fmt: skip
# A backslash before a newline joins the two lines, unless the backslash is itself escaped.
_CONTINUED = re.compile(r"(?<!\\)((?:\\\\)*)\\\n")
_ALIAS = re.compile(r"(?i)^alias\.([^=\s]+)(?:=(.*))?$", re.S)
_PROTECTED_BRANCHES = {"main", "master", "trunk"}
_COMMIT_VALUE_OPTIONS = {
    "-m", "--message", "-F", "--file", "-c", "-C", "--reuse-message", "--reedit-message",
    "--author", "--date", "-t", "--template", "--trailer", "--fixup", "--squash", "--cleanup",
}  # fmt: skip
# A Clerk-Accepted trailer at the start of a line, as in a commit message.
_ACCEPT_TRAILER = re.compile(r"(?im)^clerk-accepted\s*[:=]")
_TRAILER_FORGE = re.compile(r"(?i)clerk-accepted\s*[:=]|trailer\.[^\s=]*\.key|interpret-trailers")
# People-only clerk commands, however they are reached: xargs, uv run, $(which clerk) ...
_PEOPLE_ONLY = re.compile(r"(?i)\bclerk(?:_of_works)?\b[^;&|\n]*?\b(accept|approve|uninstall)\b")
# Package managers that could remove, downgrade or replace the clerk itself.
_PACKAGE_MANAGERS = {"pip", "uv", "pipx", "poetry", "pdm", "pipenv", "conda", "mamba", "mise",
                     "easy_install", "brew"}  # fmt: skip
_PACKAGE_ACTIONS = {"install", "uninstall", "remove", "add", "upgrade", "update", "inject",
                    "reinstall"}  # fmt: skip
_REMOVALS = {"uninstall", "remove"}
_REMOVE_EVERYTHING = {"uninstall-all", "reinstall-all"}
# The package as a requirement (any run of - _ . separates the words, as pip reads it,
# with spaces, extras or a version), a URL that names it, or a built file of it. A folder
# path is not the package: `pip install -e ~/clerk-of-works` is a contributor's checkout.
_OWN_NAME = r"clerk[-_.]+of[-_.]+works"
_OWN_PACKAGE = re.compile(
    rf"(?i)^\s*{_OWN_NAME}\s*(\[[^\]]*\])?\s*([=<>!~@;(].*)?$|^[a-z+]+://.*{_OWN_NAME}"
    rf"|^\w+:{_OWN_NAME}|(^|/){_OWN_NAME}-\d[^/]*\.(whl|tar\.gz|zip)$"
)
# Managers whose --all means every installed tool, the clerk among them. For conda,
# `remove --all` deletes one named environment.
_ALL_MEANS_EVERY_TOOL = {"uv", "pipx"}
_LISTING = re.compile(r"^\s*clerk\s+(accept|approve)\s*$")
_SCOPE_CHANGE = re.compile(
    r"(?i)\bclerk(?:_of_works)?\b[^;&|\n]*?\btask\b[^;&|\n]*?(\bscope\b|--scope)"
)
_TASK_START = re.compile(r"(?i)\bclerk(?:_of_works)?\b[^;&|\n]*?\btask\b[^;&|\n]*?\bstart\b")
_SEARCHERS = {"grep", "egrep", "fgrep", "rg", "ag", "ack", "cat", "less", "head", "tail"}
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
    """Judge the command as typed, and again with continued lines joined.

    The shell joins a line ending in a backslash to the next, so `--no-ver\\` newline
    `ify` is one word. But it does not always: not after an escaped backslash, in a
    comment or in a quoted heredoc, and there the next line is a command of its own.
    Telling the cases apart is the shell's job, so both readings are checked and either
    one can block. A third reading is what the line runs through $(...), backticks and
    <(...): inside double quotes the parser sees one word, so `cat "$(...)"` would pass as
    a search. Each extra reading can only add findings, never remove one.
    """
    base = event.base(config)
    findings = _guard_text(event.command, base, config)
    readings = [_CONTINUED.sub(r"\1", event.command)]
    runs = dict.fromkeys((event.command, *readings))
    bodies = dict.fromkeys(body for text in runs for body in _substitutions(text))
    readings += ["\n".join(bodies)] if bodies else []
    for text in readings:
        if text != event.command:
            seen = {f.render() for f in findings}
            findings += [f for f in _guard_text(text, base, config) if f.render() not in seen]
    return findings


def _substitutions(command: str) -> list[str]:
    """The text of each $(...), `...`, <(...) and >(...) the shell would run, each with the
    ones nested in it left out (they come as entries of their own). Single quotes and a
    backslash hide them; double quotes hide only <( and >(. One pass, so a long line
    costs no more than its length."""
    if not any(mark in command for mark in ("$(", "`", "<(", ">(")):
        return []
    stack: list[list] = [["", 0, None, []]]  # closer, open parens, quote, text
    bodies, i = [], 0
    while i < len(command):
        closer, parens, quote, text = stack[-1]
        char, pair = command[i], command[i : i + 2]
        i += 1
        if quote == "'":  # a backslash is only a backslash here
            stack[-1][2] = None if char == "'" else quote
            text.append(char)
        elif char == "\\":
            text.append(command[i - 1 : i + 1])
            i += 1
        elif (closer == "`" and char == "`") or (
            char == ")" and closer == ")" and not parens and quote is None
        ):
            bodies.append("".join(stack.pop()[3]))
        elif pair == "$(" or char == "`" or (quote is None and pair in ("<(", ">(")):
            text.append(" ")
            stack.append([char if char == "`" else ")", 0, None, []])
            i += char != "`"
        else:
            if char in "\"'" and quote in (None, char) and not (char == "'" and quote):
                stack[-1][2] = None if quote else char
            elif quote is None and char in "()":
                stack[-1][1] += 1 if char == "(" else -1
            text.append(char)
    return bodies + ["".join(level[3]) for level in stack[1:]]


def _guard_text(command: str, base: Path, config: Config) -> list[Finding]:
    simples = shell.commands(command, base)
    findings = _hook_bypass(command, simples, config)
    findings += _people_only(command, simples, config)
    findings += _shell_guard(simples, config)
    if not findings and shell.feeds_a_shell(simples):
        # Text fed to a shell is code: any protected name in it, heredocs included, counts.
        hits = [h for w in shell.words_in(command) for h in _protected_hits(w, base, config, False)]
        findings += [files.protected_finding(hits[0])] if hits else []
    return findings + _patch_guard(command, base, config)


def _only_searches(simples: list[shell.Simple]) -> bool:
    """One read-only search, such as grep or git log, which may mention anything."""
    if len(simples) != 1 or not simples[0].words or simples[0].redirects:
        return False
    name, args = shell.program(simples[0].words[0]), simples[0].words[1:]
    if name == "git":
        return shell.git_subcommand(args)[0] in ("log", "show", "grep", "diff", "blame")
    return name in _SEARCHERS


def _bypass(message: str, fix: str = "fix the failing check instead of bypassing it") -> Finding:
    return Finding("hook-bypass", "block", message, fix=fix)


def _spellings(command: str, simples: list[shell.Simple]) -> tuple[str, str]:
    """The command as typed, and as the shell reads it once quotes are removed.

    `--no-"verify"` and `core.hooks"Path"` only match a pattern in the second form.
    """
    return command, "\n".join(" ".join(s.words) for s in simples)


def _found(pattern: re.Pattern[str], texts: tuple[str, ...]) -> re.Match[str] | None:
    for text in texts:
        if (match := pattern.search(text)) is not None:
            return match
    return None


def _git_runs(words: list[str], cwd: Path | None) -> list[shell.Simple]:
    """Each `git ...` inside a run of words, as in a shell function: f(){ git commit -n; }."""
    starts = [i for i, word in enumerate(words) if shell.program(word) == "git"]
    return [shell.Simple(words[i:], cwd, []) for i in starts]


def _alias_values(simple: shell.Simple) -> dict[str, str]:
    """Aliases a git command defines: git config alias.ci VALUE, git -c alias.ci=VALUE."""
    found: dict[str, str] = {}
    if not simple.words or shell.program(simple.words[0]) != "git":
        return found
    for i, word in enumerate(simple.words):
        match = _ALIAS.match(word)
        if match is not None:
            value = match.group(2)
            found[match.group(1).lower()] = (
                value if value is not None else "".join(simple.words[i + 1 : i + 2])
            )
    return found


def _alias_skips_hooks(simple: shell.Simple) -> bool:
    """git config alias.ci 'commit -n', or git -c alias.ci='commit --no-verify' ci."""
    for value in _alias_values(simple).values():
        # An alias starting with ! is a shell command; otherwise it is git's arguments.
        text = value[1:] if value.startswith("!") else f"git {value}"
        inner = shell.commands(text, simple.cwd or Path("."))
        runs = [run for s in inner for run in _git_runs(s.words, s.cwd)]
        # The alias has quotes of its own, so --no-verify is looked for in its parsed words.
        if any(_commit_skips_hooks(r) or _NO_VERIFY.search(" ".join(r.words)) for r in runs):
            return True
    return False


def _alias_for_commit(name: str, simple: shell.Simple, simples: list[shell.Simple]) -> bool:
    """True if ``name`` is an alias for commit: defined in this command line, or configured."""
    value = ""
    for other in simples:
        value = _alias_values(other).get(name.lower(), value)
    if not value:
        try:
            value = git.run(
                simple.cwd or Path("."), "config", "--get", f"alias.{name}", check=False
            )
        except OSError:  # the folder is gone: there is no alias to find
            return False
    return value.split()[:1] == ["commit"]


def _alias_use_skips_hooks(simple: shell.Simple, simples: list[shell.Simple]) -> bool:
    """`git a -n`, where a is an alias for commit. Git is only asked when -n is there."""
    if not simple.words or shell.program(simple.words[0]) != "git":
        return False
    sub, args = shell.git_subcommand(simple.words[1:])
    if not sub or sub == "commit":
        return False
    as_commit = shell.Simple(["git", "commit", *args], simple.cwd, [])
    skips = _commit_skips_hooks(as_commit) or any(_NO_VERIFY.search(a) for a in args)
    return skips and _alias_for_commit(sub, simple, simples)


def _redirects_hooks(simple: shell.Simple) -> bool:
    """git config core.hooksPath DIR, git -c core.hooksPath=DIR ..., include.path likewise."""
    words = simple.words
    if not words or shell.program(words[0]) != "git":
        return False
    sub, args = shell.git_subcommand(words[1:])
    before = words[1 : len(words) - len(args) - (1 if sub else 0)]
    if any(_HOOKS_KEY.match(word) for word in before):
        return True
    return sub == "config" and not _reads_config(simple) and any(map(_HOOKS_KEY.match, args))


def _config_read(args: list[str]) -> bool:
    """True if these arguments to `git config` only read.

    git stops looking for options at the first word that is not one, so a read flag
    counts only before that word, and not as the value of an option such as --comment
    or after `--`. The first plain word is a read if it is the action `get` or `list`.
    Anything later is a value: `git config core.hooksPath list` and `git config
    core.hooksPath --get` both set the hooks folder, to ./list and ./--get. An option we
    do not know, or a prefix git would find ambiguous, is taken to have a value.
    """
    takes_value = False
    for arg in args:
        if takes_value:
            takes_value = False
        elif arg == "--" or not arg.startswith("-"):
            return arg in ("get", "list")
        elif "=" not in arg:
            option = _config_option(arg)
            if option in _CONFIG_READ_FLAGS:
                return True
            takes_value = option in _CONFIG_VALUE_OPTIONS or option not in _CONFIG_OPTIONS
    return False


@functools.lru_cache(maxsize=1024)
def _config_option(arg: str) -> str:
    """The git config option ``arg`` names, as git reads it: itself, or the one long option
    it is a prefix of. "" when it names none, or more than one."""
    if arg in _CONFIG_OPTIONS or not arg.startswith("--"):
        return arg
    found = [option for option in _CONFIG_OPTIONS if option.startswith(arg)]
    return found[0] if len(found) == 1 else ""


def _hooks_path_bypass(command: str, simples: list[shell.Simple]) -> bool:
    """A change to where git finds its hooks. Each command is judged on its own, so a
    read (`git config --get ...`) never excuses a write beside it. A search may name the
    setting only when it is the whole command: piped into a shell, its output is code."""
    if any(_redirects_hooks(s) for s in simples):
        return True
    mentions = [s for s in simples if _HOOKS_PATH.search(" ".join(s.words))]
    if not mentions:
        # Named only outside the parsed words: an environment prefix such as
        # GIT_CONFIG_KEY_0=core.hooksPath, or a heredoc.
        return _HOOKS_PATH.search(command) is not None
    return not (_only_searches(simples) or all(_reads_config(s) for s in mentions))


def _reads_config(simple: shell.Simple) -> bool:
    if not simple.words or shell.program(simple.words[0]) != "git":
        return False
    sub, args = shell.git_subcommand(simple.words[1:])
    return sub == "config" and _config_read(args) and shell.git_options_known(simple.words[1:])


def _hook_bypass(command: str, simples: list[shell.Simple], config: Config) -> list[Finding]:
    findings = []
    searching = _only_searches(simples)
    texts = _spellings(command, simples)
    skips = _found(_NO_VERIFY, texts) and not searching
    redirects = _hooks_path_bypass(command, simples)
    by_command = any(
        _commit_skips_hooks(s) or _alias_skips_hooks(s) or _alias_use_skips_hooks(s, simples)
        for s in simples
    )
    if skips or redirects or by_command:
        findings.append(_bypass("skipping or redirecting git hooks is not allowed"))
    if any(_force_pushes_protected(s, config) for s in simples):
        findings.append(
            _bypass("force push to a protected branch", "push to a branch and open a pull request")
        )
    if _found(_TRAILER_FORGE, texts) and not searching:
        findings.append(_forged_acceptance())
    return findings


def _commit_skips_hooks(simple: shell.Simple) -> bool:
    """git commit -n, also inside a cluster such as -an, but not inside a message."""
    if not simple.words or shell.program(simple.words[0]) != "git":
        return False
    sub, args = shell.git_subcommand(simple.words[1:])
    if sub != "commit":
        return False
    skip = False
    for arg in args:
        if skip:
            skip = False
        elif arg in _COMMIT_VALUE_OPTIONS:
            skip = True
        elif re.fullmatch(r"-[a-zA-Z]+", arg):
            for i, char in enumerate(arg[1:]):
                if char == "n":
                    return True
                if char in "mFcCt":  # takes a value: the rest of the cluster, or the next word
                    skip = i == len(arg) - 2
                    break
    return False


def _force_pushes_protected(simple: shell.Simple, config: Config) -> bool:
    if not simple.words or shell.program(simple.words[0]) != "git":
        return False
    sub, args = shell.git_subcommand(simple.words[1:])
    if sub != "push":
        return False
    refspecs = [a for a in args if not a.startswith("-")][1:]  # the first is the remote
    forced = any(
        a == "--mirror" or a.startswith("--force") or re.fullmatch(r"-[a-zA-Z]*f[a-zA-Z]*", a)
        for a in args
    ) or any(r.startswith("+") for r in refspecs)
    if not forced:
        return False
    if "--all" in args or "--mirror" in args:
        return True
    if not refspecs:  # pushes the current branch
        branch = git.run(
            simple.cwd or config.root, "rev-parse", "--abbrev-ref", "HEAD", check=False
        )
        refspecs = [branch.strip()]
    targets = {r.lstrip("+").split(":")[-1].removeprefix("refs/heads/") for r in refspecs}
    return bool(targets & _PROTECTED_BRANCHES)


def _changes_own_package(simple: shell.Simple, simples: list[shell.Simple]) -> bool:
    """pip uninstall clerk-of-works, uv tool install clerk-of-works==0.1, and the like.

    With the clerk removed or swapped for another build, the launcher lets every
    hook through, so only a person installs, upgrades or removes it. Installing
    the project itself (`pip install -e .`) names no package and is not affected.
    The manager may be run by another tool (`hatch run pip ...`, `python -m pip ...`),
    so it is looked for anywhere in the command, unless the command only reads.
    """
    words = [w.lower() for w in simple.words]
    managers = {shell.program(w) for w in words} & _PACKAGE_MANAGERS
    if shell.read_only(simple) or not managers:
        return False
    every_tool = "--all" in words and bool(managers & _ALL_MEANS_EVERY_TOOL)
    if _REMOVE_EVERYTHING & set(words) or (every_tool and _REMOVALS & set(words)):
        return True  # every tool at once includes the clerk
    if any(_OWN_PACKAGE.search(w) for w in words):
        return bool(_PACKAGE_ACTIONS & set(words))
    # A removal that names no package here takes it from elsewhere: `echo NAME | xargs ...`.
    named = any(_OWN_PACKAGE.search(w) for other in simples for w in other.words)
    return named and bool(_REMOVALS & set(words))


def _people_only(command: str, simples: list[shell.Simple], config: Config) -> list[Finding]:
    """Commands that change the guardrails themselves are for people, not agents."""
    if any(_changes_own_package(s, simples) for s in simples):
        return [
            _bypass(
                "only a person can install, upgrade or remove the clerk",
                "carry on without changing it, or ask the user",
            )
        ]
    if _only_searches(simples) or _LISTING.match(command):
        return []
    texts = _spellings(command, simples)
    match = _found(_PEOPLE_ONLY, texts)
    if match:
        sub = match.group(1).lower()
        if sub == "approve":
            return [
                Finding(
                    "shared-core",
                    "block",
                    "agents cannot approve their own edits to shared files",
                    fix="ask a person to run `clerk approve` if the change is needed",
                )
            ]
        return [_bypass(f"only a person can run `clerk {sub}`", "fix the finding, or ask the user")]
    if _found(_SCOPE_CHANGE, texts):
        return [_scope_finding(config, "only a person can set what a task may change")]
    task, scope = guards.active_scope(config.root)
    if scope and _found(_TASK_START, texts):
        return [_scope_finding(config, f"a person limited task {task} to {', '.join(scope)}")]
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
        return Result(block_reason=_bypass("tool input contains a NUL character").render())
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


def _committed_changes(config: Config, state: SessionState) -> list[git.FileChange]:
    """Files changed by commits this session made.

    Reads the reflog from the session's starting HEAD, keeping only
    local actions (commit, amend, merge commit, cherry-pick, revert).
    Fast-forward pulls and merges are skipped because those bring in
    other people's work.
    """
    if not state.session_start_ts:
        return []
    commits = git.session_commits(
        config.root, state.session_start_ts, state.session_start_head, state.session_reflog_anchor
    )
    if not commits:
        return []
    changes: list[git.FileChange] = []
    for sha in commits:
        parent = git.parent(config.root, sha) or git.EMPTY_TREE
        try:
            diff = git.run(
                config.root,
                "-c",
                "core.quotePath=false",
                "diff",
                "--no-color",
                "--no-ext-diff",
                "-U0",
                "--diff-filter=ACMRD",
                parent,
                sha,
                check=False,
            )
        except git.GitError:
            continue
        changes.extend(git.fill_raw(config.root, git.parse_diff(diff), sha))
    return changes


def on_stop(event: Event, config: Config, state: SessionState) -> Result:
    try:
        changes = git.collect(config.root, "worktree")
    except git.GitError:
        changes = []
    committed = _committed_changes(config, state)
    seen = {c.path for c in changes}
    changes += [c for c in committed if c.path not in seen]
    findings, ran = checks.run_all(changes, config)
    findings, _ = accept.apply(findings, accept.accepted_for(config.root, "worktree", None))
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
    exit_code = emit(agent, event_name, result)
    with contextlib.suppress(OSError):
        state.save()
    return exit_code
