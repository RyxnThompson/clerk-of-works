"""Evals for the clerk itself: does it catch slop, and stay quiet on good code?

Each case in ``evals/cases/*.toml`` is a small, realistic change and the rules
that must fire. A case passes only if exactly those rules fire, so a false
alarm fails just like a miss. Cases marked ``known_gap`` record slop the clerk
cannot catch yet: they are reported, not failed, and flagged if they start
passing.

Run ``python -m evals`` for a scorecard. The unit test suite runs every
case too (``tests/test_evals.py``).

Case format::

    description = "Agent deletes an assertion so a failing test passes"
    kind = "commit"            # "commit" (pre-commit checks), "branch" (a whole branch
                               # against main, as in CI), "push" (a branch through
                               # `clerk pre-push`), "hook" (agent action),
                               # "multi-branch" (team conflicts) or "scan" (`clerk scan`)
    expect = ["test-weakening"]   # [] for a clean change. An entry can pin what is said:
                               # { rule = "x", severity = "warn", message_contains = "..." }
    cannot_check = ""          # optional: what Clerk cannot check; pin message_contains
    packs = []                 # optional, e.g. ["uk-public-sector"]
    known_gap = ""             # optional: why it is not caught yet
    message = "after"          # optional: the branch commit's message (branch cases)
    hide_tools = ["semgrep"]   # optional, scan cases: folders holding these leave PATH
    linked_worktree = true     # optional, push cases: push from a linked worktree, with
                               # the variables git gives its hook there

    git_settings = ["diff.noprefix=true"]  # optional: git config the checks run under

    [before]                   # files committed first (commit cases). "{LINK}README.md"
                               # as the text makes the path a symlink to README.md
    "tests/test_pay.py" = "..."

    [branch_before]            # optional, commit cases: committed on a branch after [before]

    [after]                    # files staged as the change
    "tests/test_pay.py" = "..."
    deleted = ["tests/old.py"] # optional, at the top: files the change removes

    [hook]                     # hook cases: one agent tool call (cwd optional)
    tool = "Write"
    input = { file_path = ".clerk/config.toml", content = "x" }
    run = ["{python}", "a.py"] # optional: a command really run between the hooks before and
                               # after the call, after which the agent stops

    [branches.alice]           # multi-branch cases: each key is a branch name,
    "src/types.py" = "..."     # value is a table of filename -> content

    [branches.bob]
    "src/types.py" = "..."

    markers = ["app/x.py:3 (AWS access key pattern)"]
                               # optional, commit and branch cases: the secret-allow
                               # markers `clerk check` must report as added, exactly
                               # ([] for none). Every output format is read: they must
                               # agree, say "unapproved", print no placeholder secret
                               # and leave the exit code alone.

    [[hook_calls]]             # optional, commit and branch cases: agent tool calls made
    tool = "Edit"              # before the change. One the hook refuses counts as fired.
    input = { file_path = "a.py", old_string = "x", new_string = "y" }

    [local]                    # optional, commit cases: files written but not staged,
    ".clerk/local/notes.json" = "[]"  # as a file a person keeps on their own machine

    [checks]                     # optional: override check severities for this case
    complexity = "warn"

    for_push = false            # optional: run team checks with pre-push gating
    merge_gate = false          # optional: run the merge gate even with no gate_commands
    stale = ["old-branch"]      # optional: branches committed with an old date
    orphan = ["gh-pages"]       # optional: branches created as orphans
    squashed = ["old-work"]     # optional: branches squash-merged into main

    [main_after]                # optional: files committed to main after branches
    "CHANGELOG.md" = "..."     # are created, to simulate main moving on

Placeholders keep this repository's own checks quiet about its test data:
``{FAKE_GITHUB_TOKEN}``, ``{FAKE_AWS_KEY}``, ``{FAKE_PASSWORD}``, ``{PRIVATE_KEY_HEADER}``,
``{PGP_PRIVATE_KEY_HEADER}``, ``{ALLOW_MARKER}``, ``{TODO}`` and ``{LINES:n}``
(n lines of filler code). A file whose text starts with ``{HEX}`` is written as the bytes that follow in hex, for real binary files.
"""

from __future__ import annotations

import atexit
import functools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import clerk_of_works
from clerk_of_works import caught, checks, git, hooks, tasks, team
from clerk_of_works.config import Config, load
from clerk_of_works.findings import AllowMarker, Finding
from clerk_of_works.session import SessionState

CASES = Path(__file__).parent / "cases"

# Built at runtime so no real-looking secret is ever committed.
PLACEHOLDERS = {
    "{FAKE_GITHUB_TOKEN}": "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8",
    "{FAKE_AWS_KEY}": "AKIA" + "Q7RZ3MXK2LPV9NWT",
    "{FAKE_ANTHROPIC_KEY}": "sk-ant-" + "api03-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0",
    "{PRIVATE_KEY_HEADER}": "-----BEGIN " + "RSA PRIVATE KEY-----",
    "{PGP_PRIVATE_KEY_HEADER}": "-----BEGIN PGP " + "PRIVATE KEY BLOCK-----",
    "{TODO}": "TO" + "DO",
    "{ALLOW_MARKER}": "clerk:allow-" + "secret",
    "{FAKE_PASSWORD}": "Zq8vL2mN" + "9xR4tY7w",
}


@dataclass
class Case:
    name: str
    description: str
    kind: str
    expect: list[str]
    before: dict[str, str] = field(default_factory=dict)
    after: dict[str, str] = field(default_factory=dict)
    hook: dict = field(default_factory=dict)
    branches: dict[str, dict[str, str]] = field(default_factory=dict)
    packs: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    known_gap: str = ""
    message: str = "after"
    for_push: bool = False
    stale: list[str] = field(default_factory=list)
    orphan: list[str] = field(default_factory=list)
    squashed: list[str] = field(default_factory=list)
    task_scope: dict[str, list[str]] = field(default_factory=dict)
    current_scope: list[str] = field(default_factory=list)
    gate_commands: list[str] = field(default_factory=list)
    main_after: dict[str, str] = field(default_factory=dict)
    checks: dict[str, str] = field(default_factory=dict)
    branch_before: dict[str, str] = field(default_factory=dict)
    pins: dict[str, dict[str, str]] = field(default_factory=dict)
    cannot_check: str = ""
    hide_tools: list[str] = field(default_factory=list)
    merge_gate: bool = False
    linked_worktree: bool = False
    git_settings: list[str] = field(default_factory=list)
    markers: list[str] | None = None
    hook_calls: list[dict] = field(default_factory=list)
    local: dict[str, str] = field(default_factory=dict)


Found = tuple[str, str, str]  # (rule, severity, message) of one finding


@dataclass
class Outcome:
    case: Case
    fired: list[str]
    found: list[Found] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        if sorted(set(self.fired)) != sorted(set(self.case.expect)):
            return False
        return all(
            any(_meets(pin, sev, msg) for rule_, sev, msg in self.found if rule_ == rule)
            for rule, pin in self.case.pins.items()
        )

    @property
    def status(self) -> str:
        if self.case.known_gap:
            return "gap closed" if self.passed else "known gap"
        return "pass" if self.passed else "FAIL"


def _meets(pin: dict[str, str], severity: str, message: str) -> bool:
    return pin.get("severity", severity) == severity and pin.get("message_contains", "") in message


PIN_KEYS = {"rule", "severity", "message_contains"}


def _expectations(data: dict) -> tuple[list[str], dict[str, dict[str, str]]]:
    """Read ``expect``: rule names, or tables pinning severity or message (typos refused)."""
    rules, pins = [], {}
    for entry in data["expect"]:
        if isinstance(entry, str):
            rules.append(entry)
            continue
        unknown = sorted(set(entry) - PIN_KEYS)
        if unknown:
            raise ValueError(f"unknown key {unknown[0]}")
        if "rule" not in entry:
            raise ValueError("each expected entry needs a rule")
        if entry["rule"] in pins:
            raise ValueError(f"{entry['rule']} is pinned twice")
        if entry.get("severity", "block") not in ("block", "warn"):
            raise ValueError("severity must be block or warn")
        text = entry.get("message_contains", "text")
        if not isinstance(text, str) or not text:  # "" is in every message
            raise ValueError("message_contains must be text")
        if "message_contains" in entry and data.get("kind") == "push":
            raise ValueError("push cases cannot pin a message: the catch log keeps none")
        rules.append(entry["rule"])
        pins[entry["rule"]] = {k: _fill(v) for k, v in entry.items() if k != "rule"}
    if data.get("cannot_check") and not any("message_contains" in p for p in pins.values()):
        raise ValueError("a cannot_check case must pin message_contains on a rule")
    return rules, pins


def _fill(text: str) -> str:
    for key, value in PLACEHOLDERS.items():
        text = text.replace(key, value)
    while "{LINES:" in text:
        start = text.index("{LINES:")
        end = text.index("}", start)
        count = int(text[start + 7 : end])
        filler = "".join(f"value_{i} = {i}\n" for i in range(count))
        text = text[:start] + filler + text[end + 1 :]
    return text


def _fill_all(value):
    """``_fill`` for every string in a hook's input, however nested."""
    if isinstance(value, str):
        return _fill(value)
    if isinstance(value, dict):
        return {k: _fill_all(v) for k, v in value.items()}
    return [_fill_all(v) for v in value] if isinstance(value, list) else value


def load_cases(folder: Path = CASES) -> list[Case]:
    cases = []
    for path in sorted(folder.glob("*.toml")):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        if "branch_before" in data and data.get("kind", "commit") != "commit":
            raise ValueError(f"{path.name}: [branch_before] is for commit cases only")
        try:
            expect, pins = _expectations(data)
        except ValueError as exc:
            raise ValueError(f"{path.name}: {exc}") from None
        cases.append(
            Case(
                name=path.stem,
                description=data["description"],
                kind=data.get("kind", "commit"),
                expect=expect,
                pins=pins,
                cannot_check=data.get("cannot_check", ""),
                hide_tools=list(data.get("hide_tools", [])),
                merge_gate=data.get("merge_gate", False),
                linked_worktree=data.get("linked_worktree", False),
                git_settings=list(data.get("git_settings", [])),
                before={k: _fill(v) for k, v in data.get("before", {}).items()},
                after={k: _fill(v) for k, v in data.get("after", {}).items()},
                hook=_fill_all(data.get("hook", {})),
                markers=data.get("markers"),
                hook_calls=_fill_all(data.get("hook_calls", [])),
                local={k: _fill(v) for k, v in data.get("local", {}).items()},
                branches={
                    k: {fk: _fill(fv) for fk, fv in v.items()}
                    for k, v in data.get("branches", {}).items()
                },
                packs=list(data.get("packs", [])),
                deleted=list(data.get("deleted", [])),
                known_gap=data.get("known_gap", ""),
                message=_fill(data.get("message", "after")),
                for_push=data.get("for_push", False),
                stale=list(data.get("stale", [])),
                orphan=list(data.get("orphan", [])),
                squashed=list(data.get("squashed", [])),
                task_scope={k: list(v) for k, v in data.get("task_scope", {}).items()},
                current_scope=list(data.get("current_scope", [])),
                gate_commands=list(data.get("gate_commands", [])),
                main_after={k: _fill(v) for k, v in data.get("main_after", {}).items()},
                branch_before={k: _fill(v) for k, v in data.get("branch_before", {}).items()},
                checks={k: str(v) for k, v in data.get("checks", {}).items()},
            )
        )
    return cases


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():  # the change replaces the link; it does not write through it
            path.unlink()
        if text.startswith("{LINK}"):
            path.symlink_to(text[6:])
        elif text.startswith("{HEX}"):  # bytes no text can hold: a real image or archive
            path.write_bytes(bytes.fromhex(text[5:]))
        else:
            path.write_text(text, encoding="utf-8")


_TEMPLATE_LOCK = threading.Lock()


@functools.cache
def _empty_repository() -> Path:
    """A repository with no commits, made once: every case starts from a copy of it."""
    folder = tempfile.mkdtemp(prefix="clerk-eval-template-")
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    root = Path(folder).resolve()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "eval@example.com")
    _git(root, "config", "user.name", "Eval")
    # After every commit git starts a `git maintenance` process, which no case needs.
    _git(root, "config", "maintenance.auto", "false")
    for sample in (root / ".git" / "hooks").glob("*.sample"):  # fewer files in every copy
        sample.unlink()
    return root


def run_case(case: Case) -> Outcome:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        with _TEMPLATE_LOCK:  # cases run in threads, and only the first makes it
            template = _empty_repository()
        shutil.copytree(template, root, dirs_exist_ok=True)
        config_parts: list[str] = []
        if case.packs:
            listed = ", ".join(json.dumps(p) for p in case.packs)
            config_parts.append(f"packs = [{listed}]")
        if case.gate_commands:
            cmds = [c.replace("{python}", sys.executable) for c in case.gate_commands]
            listed = ", ".join(json.dumps(c) for c in cmds)
            # A push case with gate commands is about the merge gate, so the push runs it.
            steps = 'pre_push = ["merge-check"]\n' if case.kind == "push" else ""
            config_parts.append(f"[team]\n{steps}gate_commands = [{listed}]")
        if case.checks:
            pairs = "\n".join(f'{k} = "{v}"' for k, v in case.checks.items())
            config_parts.append(f"[checks]\n{pairs}")
        if config_parts:
            _write(root, {".clerk/config.toml": "\n".join(config_parts) + "\n"})
        _write(root, {"README.md": "# eval\n", **case.before})
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "before")
        for setting in case.git_settings:
            _git(root, "config", *setting.split("=", 1))
        config = load(root)
        if case.kind == "hook":
            fired, found = _run_hook(root, case.hook, config)
        elif case.kind == "multi-branch":
            found = _run_multi_branch(root, case, config)
        else:
            found = _run_change(root, case, config)
        if case.kind != "hook":
            fired = [rule for rule, _, _ in found]
        if case.markers is not None:
            fired += _marker_faults(root, case, bool(found))
    return Outcome(case, fired, found)


def _run_hook(root: Path, call: dict, config: Config) -> tuple[list[str], list[Found]]:
    """One agent tool call through the pre-tool hook: the rules that refused it. With ``run``,
    a real command then runs, the call ends and the agent stops: the rules that reported it."""
    cwd = root / call.get("cwd", ".")
    cwd.mkdir(parents=True, exist_ok=True)
    payload = {"tool_name": call["tool"], "tool_input": call["input"], "cwd": str(cwd)}
    event = hooks.normalise("claude", payload)
    state = SessionState(root / ".clerk" / "local" / "eval-session.json")
    if "run" in call:
        reason = _run_between_hooks(cwd, payload, call["run"])
    else:
        reason = hooks.on_pre_tool(event, config, state).block_reason
    fired = _rules_in(reason)
    return fired, _found_in(reason, fired)


def _run_between_hooks(cwd: Path, payload: dict, run: list[str]) -> str:
    """What the hooks refuse or report, each in a process of its own, as an agent runs them."""
    said = []
    for step in ("pre-tool", "", "post-tool", "stop"):
        hook = [sys.executable, "-m", "clerk_of_works", "hook", step, "--agent", "claude"]
        made = [sys.executable if word == "{python}" else word for word in run]
        done = subprocess.run(
            hook if step else made, cwd=cwd, env=_clerk_env(), input=json.dumps(payload),
            capture_output=True, text=True, encoding="utf-8",
        )  # fmt: skip
        if done.returncode == hooks.BLOCK and step:
            said.append(done.stderr)
        elif done.returncode:
            raise RuntimeError(f"{step or made} failed: {done.stderr}")
    return "\n".join(said)


FORMATS = ("text", "json", "sarif", "codequality", "junit")


def _marker_faults(root: Path, case: Case, has_findings: bool) -> list[str]:
    """What is wrong with the added-marker report of the change, as `clerk check` prints
    it in each format. Each fault is returned like a fired rule, so it fails the case."""
    scope = ["--base", "main"] if case.kind == "branch" else ["--staged"]
    env = _clerk_env() if case.kind == "branch" else _local_env()
    expected = case.markers or []
    faults, listed = [], []
    for fmt in FORMATS:
        command = [sys.executable, "-m", "clerk_of_works", "check", *scope, "--format", fmt]
        proc = subprocess.run(
            command, cwd=root, env=env, capture_output=True, text=True, check=False
        )
        output = proc.stdout + proc.stderr
        if fmt == "json":
            notes = json.loads(proc.stdout)["allow_markers"]
            listed = [AllowMarker(n["path"], n["line"], tuple(n["kinds"])).render() for n in notes]
            if any(n["status"] != "unapproved" for n in notes):
                faults.append("marker-status:json")
        problems = {
            "marker-report-prints-a-value": any(
                value in output for key, value in PLACEHOLDERS.items() if "FAKE" in key
            ),
            "marker-missing": any(m not in output for m in expected),
            "marker-report-unexpected": ("secret-allow" in output) != bool(expected),
            "marker-not-unapproved": bool(expected) and "unapproved" not in output,
            "marker-changed-exit-code": not has_findings and proc.returncode != 0,
        }
        faults += [f"{name}:{fmt}" for name, wrong in problems.items() if wrong]
    if sorted(listed) != sorted(expected):
        faults.append("markers-reported:" + "; ".join(listed))
    return faults


def _local_env() -> dict[str, str]:
    """A person's machine: the runner's clerk, outside CI, where local files apply."""
    return {k: v for k, v in _clerk_env().items() if k not in caught.CI_VARIABLES}


def _run_change(root: Path, case: Case, config: Config) -> list[Found]:
    """Stage ``[after]`` and judge it as the case's kind says."""
    if case.branch_before:
        _git(root, "checkout", "-q", "-b", "feature")
        _write(root, case.branch_before)
        _git(root, "add", "-A", "-f")
        _git(root, "commit", "-q", "-m", "earlier on the branch")
    refused = [f for call in case.hook_calls for f in _run_hook(root, call, config)[1]]
    _write(root, case.after)
    for rel in case.deleted:
        (root / rel).unlink()
    _git(root, "add", "-A", "-f")
    _write(root, case.local)
    if case.kind in ("branch", "push"):
        _git(root, "checkout", "-q", "-b", "feature")
        _git(root, "commit", "-q", "-m", case.message)
        if case.kind == "branch":
            found = _run_ci_check(root)
        elif case.linked_worktree:
            found = _run_pre_push_from_linked_worktree(root)
        else:
            found = _run_pre_push(root)
    elif case.kind == "scan":
        found = _run_scan(root, case)
    else:
        changes = git.collect(root, "staged")
        findings, _ = checks.run_all(changes, config)
        found = [(f.rule, f.severity, f.message) for f in findings]
    return refused + found


def _path_without(tools: list[str], path: str) -> str:
    """PATH with every folder that holds one of ``tools`` left out."""
    folders = path.split(os.pathsep)
    kept = os.pathsep.join(d for d in folders if not any(shutil.which(t, path=d) for t in tools))
    if shutil.which("git", path=path) and not shutil.which("git", path=kept):
        raise RuntimeError(f"hiding {tools} also hides git")
    return kept


def _run_scan(root: Path, case: Case) -> list[Found]:
    """Run `clerk scan` as a person would, with ``hide_tools`` taken off the PATH."""
    env = _clerk_env()
    env["PATH"] = _path_without(case.hide_tools, env.get("PATH", ""))
    proc = subprocess.run(
        [sys.executable, "-m", "clerk_of_works", "scan", "--worktree"],
        cwd=root, env=env, capture_output=True, text=True, check=False,
    )  # fmt: skip
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"clerk scan failed: {proc.stderr.strip()}")
    return _found_in(proc.stdout + proc.stderr, None)


FINDING_LINE = re.compile(r"\[(block|warn)\] ([a-z][a-z0-9-]*): (.*)")


def _found_in(text: str, rules: list[str] | None) -> list[Found]:
    """Findings rendered as text, as hooks and commands print them."""
    found = [(m[2], m[1], m[3].split(" | fix: ")[0]) for m in FINDING_LINE.finditer(text)]
    return found if rules is None else [f for f in found if f[0] in rules]


def _run_ci_check(root: Path) -> list[Found]:
    """Judge the branch the way CI does: `clerk check --base main`, run fresh, so the
    policy is whatever the command itself loads, not the config loaded above."""
    proc = subprocess.run(
        [sys.executable, "-m", "clerk_of_works", "check", "--base", "main", "--format", "json"],
        cwd=root,
        env=_clerk_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        doc = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"clerk check failed: {proc.stderr.strip()}") from None
    return [(f["rule"], f["severity"], f["message"]) for f in doc["findings"]]


def _run_pre_push_from_linked_worktree(root: Path) -> list[Found]:
    """Push ``feature`` from a linked worktree, where git gives its hook an absolute
    GIT_DIR. The main checkout goes back to main, as when a task has its own folder."""
    _git(root, "checkout", "-q", "main")
    with tempfile.TemporaryDirectory() as tmp:
        linked = Path(tmp).resolve() / "linked"
        _git(root, "worktree", "add", "-q", str(linked), "feature")
        hook_env = {"GIT_DIR": str(root / ".git" / "worktrees" / "linked"), "GIT_PREFIX": ""}
        try:
            return _run_pre_push(root, cwd=linked, hook_env=hook_env)
        finally:
            _git(root, "worktree", "remove", "--force", str(linked))


def _run_pre_push(
    root: Path, cwd: Path | None = None, hook_env: dict[str, str] | None = None
) -> list[Found]:
    """Push the branch the way the git hook does, outside CI. The rules count only if
    the push is refused, so a case passes only when the push would be stopped."""
    env = {k: v for k, v in _clerk_env().items() if k != "CI"} | (hook_env or {})
    sha = git.head(cwd or root)
    pushed = f"refs/heads/feature {sha} refs/heads/feature {'0' * 40}\n"  # as git sends it
    proc = subprocess.run(
        [sys.executable, "-m", "clerk_of_works", "pre-push"],
        cwd=cwd or root, env=env, input=pushed, capture_output=True, text=True, check=False,
    )  # fmt: skip
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"clerk pre-push failed: {proc.stderr.strip()}")
    if proc.returncode == 0:
        return []
    entries = caught.entries(cwd or root)  # the record is kept in the folder pushed from
    return [(e["rule"], e["severity"], "") for e in entries if e.get("layer") == "push"]


def _clerk_env() -> dict[str, str]:
    """CI's environment, with the clerk this runner imported first on the path, so the
    child judges with the source under test, not another install it finds."""
    source = str(Path(clerk_of_works.__file__).resolve().parents[1])
    path = os.pathsep.join(p for p in (source, os.environ.get("PYTHONPATH", "")) if p)
    return {**os.environ, "CI": "true", "PYTHONPATH": path}


def _create_branches(root: Path, case: Case) -> str:
    """Create each branch from the case, push to origin. Return last non-orphan."""
    last_non_orphan = "main"
    for branch_name, files in case.branches.items():
        if branch_name in case.orphan:
            _git(root, "checkout", "-q", "--orphan", branch_name)
            subprocess.run(
                ["git", "rm", "-rf", "."],
                cwd=root,
                check=True,
                capture_output=True,
            )
        else:
            _git(root, "checkout", "-q", "main")
            _git(root, "checkout", "-q", "-b", branch_name)
            last_non_orphan = branch_name
        _write(root, files)
        _git(root, "add", "-A")
        if branch_name in case.stale:
            old = "2020-01-01T00:00:00+00:00"
            env = {**os.environ, "GIT_COMMITTER_DATE": old, "GIT_AUTHOR_DATE": old}
            subprocess.run(
                ["git", "commit", "-q", "-m", f"changes on {branch_name}"],
                cwd=root,
                check=True,
                capture_output=True,
                env=env,
            )
        else:
            _git(root, "commit", "-q", "-m", f"changes on {branch_name}")
        if branch_name in case.task_scope:
            task_id = branch_name.replace("/", "-")
            tasks.start(root, task_id, branch_name)
            tasks.write_scope(root, task_id, case.task_scope[branch_name])
            _git(root, "add", "-A")
            _git(root, "commit", "-q", "-m", f"task scope for {branch_name}")
        _git(root, "push", "-q", "origin", branch_name)
    return last_non_orphan


def _run_multi_branch(root: Path, case: Case, config: Config) -> list[Found]:
    """Create branches, push to a bare origin, and run team checks via team_view()."""
    with tempfile.TemporaryDirectory(prefix="clerk-eval-origin-") as bare_tmp:
        bare = Path(bare_tmp).resolve()
        subprocess.run(
            ["git", "init", "--bare", "-q", "-b", "main"],
            cwd=bare,
            check=True,
            capture_output=True,
        )
        _git(root, "remote", "add", "origin", str(bare))
        _git(root, "push", "-q", "origin", "main")
        last_non_orphan = _create_branches(root, case)

        if case.main_after:
            _git(root, "checkout", "-q", "main")
            _write(root, case.main_after)
            _git(root, "add", "-A")
            _git(root, "commit", "-q", "-m", "main moves on")
            _git(root, "push", "-q", "origin", "main")
            if last_non_orphan != "main":
                _git(root, "checkout", "-q", last_non_orphan)
                _git(root, "rebase", "-q", "main")
                _git(root, "push", "-q", "--force", "origin", last_non_orphan)

        for branch_name in case.squashed:
            _git(root, "checkout", "-q", "main")
            _git(root, "merge", "-q", "--squash", branch_name)
            _git(root, "commit", "-q", "-m", f"{branch_name} (squashed)")
            _git(root, "push", "-q", "origin", "main")

        _git(root, "checkout", "-q", last_non_orphan)
        if case.for_push and last_non_orphan != "main":
            _git(root, "push", "-q", "-u", "origin", last_non_orphan)
        _git(root, "fetch", "-q", "origin")

        view = team.team_view(root, config)
        findings = team.pairwise_conflicts(view, current_only=case.for_push)
        findings += team.shared_core_warnings(view, for_push=case.for_push)

    if case.current_scope:
        for warning in team.scope_overlap(view, case.current_scope)[:1]:
            findings.append(Finding("scope-overlap", "warn", str(warning)))
    if case.gate_commands or case.merge_gate:
        findings += team.full_merge_gate(root, config)
    return [(f.rule, f.severity, f.message) for f in findings]


def _rules_in(block_reason: str) -> list[str]:
    """Hook results are text for the agent; pull out the rule names."""
    names = set(checks.CHANGE_CHECKS) | {
        "protected-paths", "hook-bypass", "loop-detected", "shared-core", "lockfile-edit",
        "scope-fence", "retry-budget", "dependency-missing",
    }  # fmt: skip
    return sorted(n for n in names if f"{n}:" in block_reason or f"[{n}]" in block_reason)


def scorecard(outcomes: list[Outcome]) -> str:
    unchecked = [o for o in outcomes if o.case.cannot_check and not o.case.known_gap]
    problems = [o for o in outcomes if o.case.expect and not o.case.known_gap]
    problems = [o for o in problems if not o.case.cannot_check]
    clean = [o for o in outcomes if not o.case.expect and not o.case.known_gap]
    gaps = [o for o in outcomes if o.case.known_gap]
    lines = [f"{o.status:<10} {o.case.name}: {o.case.description}" for o in outcomes]
    for o in outcomes:
        if o.status in ("FAIL", "gap closed"):
            lines.append(f"           expected {sorted(o.case.expect)}, fired {sorted(o.fired)}")
            if o.case.pins:
                lines.append(f"           pinned {o.case.pins}, found {o.found}")
    caught = sum(o.passed for o in problems)
    quiet = sum(o.passed for o in clean)
    lines.append("")
    lines.append(f"Caught {caught} of {len(problems)} problems.")
    lines.append(f"Stayed quiet on {quiet} of {len(clean)} clean changes.")
    said = sum(o.passed for o in unchecked)
    lines.append(f"Said what it could not check in {said} of {len(unchecked)} cases.")
    lines.append(f"Known gaps: {len(gaps)} (not caught yet; see each case's known_gap note).")
    return "\n".join(lines)
