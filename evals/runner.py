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
                               # or "multi-branch" (team conflict detection)
    expect = ["test-weakening"]   # [] for a clean change
    packs = []                 # optional, e.g. ["uk-public-sector"]
    known_gap = ""             # optional: why it is not caught yet
    message = "after"          # optional: the branch commit's message (branch cases)

    [before]                   # files committed first (commit cases)
    "tests/test_pay.py" = "..."

    [branch_before]            # optional, commit cases: committed on a branch after [before]

    [after]                    # files staged as the change
    "tests/test_pay.py" = "..."
    deleted = ["tests/old.py"] # optional, at the top: files the change removes

    [hook]                     # hook cases: one agent tool call (cwd optional)
    tool = "Write"
    input = { file_path = ".clerk/config.toml", content = "x" }

    [branches.alice]           # multi-branch cases: each key is a branch name,
    "src/types.py" = "..."     # value is a table of filename -> content

    [branches.bob]
    "src/types.py" = "..."

    [checks]                     # optional: override check severities for this case
    complexity = "warn"

    for_push = false            # optional: run team checks with pre-push gating
    stale = ["old-branch"]      # optional: branches committed with an old date
    orphan = ["gh-pages"]       # optional: branches created as orphans
    squashed = ["old-work"]     # optional: branches squash-merged into main

    [main_after]                # optional: files committed to main after branches
    "CHANGELOG.md" = "..."     # are created, to simulate main moving on

Placeholders keep this repository's own checks quiet about its test data:
``{FAKE_GITHUB_TOKEN}``, ``{FAKE_AWS_KEY}``, ``{FAKE_PASSWORD}``, ``{PRIVATE_KEY_HEADER}``,
``{TODO}`` and ``{LINES:n}`` (n lines of filler code).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import clerk_of_works
from clerk_of_works import caught, checks, git, hooks, tasks, team
from clerk_of_works.config import Config, load
from clerk_of_works.session import SessionState

CASES = Path(__file__).parent / "cases"

# Built at runtime so no real-looking secret is ever committed.
PLACEHOLDERS = {
    "{FAKE_GITHUB_TOKEN}": "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8",
    "{FAKE_AWS_KEY}": "AKIA" + "Q7RZ3MXK2LPV9NWT",
    "{FAKE_ANTHROPIC_KEY}": "sk-ant-" + "api03-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0",
    "{PRIVATE_KEY_HEADER}": "-----BEGIN " + "RSA PRIVATE KEY-----",
    "{TODO}": "TO" + "DO",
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


@dataclass
class Outcome:
    case: Case
    fired: list[str]

    @property
    def passed(self) -> bool:
        return sorted(set(self.fired)) == sorted(set(self.case.expect))

    @property
    def status(self) -> str:
        if self.case.known_gap:
            return "gap closed" if self.passed else "known gap"
        return "pass" if self.passed else "FAIL"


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


def load_cases(folder: Path = CASES) -> list[Case]:
    cases = []
    for path in sorted(folder.glob("*.toml")):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        if "branch_before" in data and data.get("kind", "commit") != "commit":
            raise ValueError(f"{path.name}: [branch_before] is for commit cases only")
        cases.append(
            Case(
                name=path.stem,
                description=data["description"],
                kind=data.get("kind", "commit"),
                expect=list(data["expect"]),
                before={k: _fill(v) for k, v in data.get("before", {}).items()},
                after={k: _fill(v) for k, v in data.get("after", {}).items()},
                hook=data.get("hook", {}),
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
        path.write_text(text, encoding="utf-8")


def run_case(case: Case) -> Outcome:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        _git(root, "init", "-q", "-b", "main")
        _git(root, "config", "user.email", "eval@example.com")
        _git(root, "config", "user.name", "Eval")
        config_parts: list[str] = []
        if case.packs:
            listed = ", ".join(json.dumps(p) for p in case.packs)
            config_parts.append(f"packs = [{listed}]")
        if case.gate_commands:
            cmds = [c.replace("{python}", sys.executable) for c in case.gate_commands]
            listed = ", ".join(json.dumps(c) for c in cmds)
            config_parts.append(f"[team]\ngate_commands = [{listed}]")
        if case.checks:
            pairs = "\n".join(f'{k} = "{v}"' for k, v in case.checks.items())
            config_parts.append(f"[checks]\n{pairs}")
        if config_parts:
            _write(root, {".clerk/config.toml": "\n".join(config_parts) + "\n"})
        _write(root, {"README.md": "# eval\n", **case.before})
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "before")
        config = load(root)
        if case.kind == "hook":
            cwd = root / case.hook.get("cwd", ".")
            cwd.mkdir(parents=True, exist_ok=True)
            payload = {
                "tool_name": case.hook["tool"],
                "tool_input": case.hook["input"],
                "cwd": str(cwd),
            }
            event = hooks.normalise("claude", payload)
            state = SessionState(root / ".clerk" / "local" / "eval-session.json")
            result = hooks.on_pre_tool(event, config, state)
            fired = _rules_in(result.block_reason)
        elif case.kind == "multi-branch":
            fired = _run_multi_branch(root, case, config)
        else:
            if case.branch_before:
                _git(root, "checkout", "-q", "-b", "feature")
                _write(root, case.branch_before)
                _git(root, "add", "-A", "-f")
                _git(root, "commit", "-q", "-m", "earlier on the branch")
            _write(root, case.after)
            for rel in case.deleted:
                (root / rel).unlink()
            _git(root, "add", "-A", "-f")
            if case.kind in ("branch", "push"):
                _git(root, "checkout", "-q", "-b", "feature")
                _git(root, "commit", "-q", "-m", case.message)
                fired = _run_ci_check(root) if case.kind == "branch" else _run_pre_push(root)
            else:
                changes = git.collect(root, "staged")
                findings, _ = checks.run_all(changes, config)
                fired = [f.rule for f in findings]
    return Outcome(case, fired)


def _run_ci_check(root: Path) -> list[str]:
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
    return [f["rule"] for f in doc["findings"]]


def _run_pre_push(root: Path) -> list[str]:
    """Push the branch the way the git hook does, outside CI. The rules count only if
    the push is refused, so a case passes only when the push would be stopped."""
    env = {k: v for k, v in _clerk_env().items() if k != "CI"}
    sha = git.head(root)
    pushed = f"refs/heads/feature {sha} refs/heads/feature {'0' * 40}\n"  # as git sends it
    proc = subprocess.run(
        [sys.executable, "-m", "clerk_of_works", "pre-push"],
        cwd=root, env=env, input=pushed, capture_output=True, text=True, check=False,
    )  # fmt: skip
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"clerk pre-push failed: {proc.stderr.strip()}")
    if proc.returncode == 0:
        return []
    return [e["rule"] for e in caught.entries(root) if e.get("layer") == "push"]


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


def _run_multi_branch(root: Path, case: Case, config: Config) -> list[str]:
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

    rules = [f.rule for f in findings]
    if case.current_scope:
        warnings = team.scope_overlap(view, case.current_scope)
        if warnings:
            rules.append("scope-overlap")
    if case.gate_commands:
        gate_findings = team.full_merge_gate(root, config)
        rules += [f.rule for f in gate_findings]
    return rules


def _rules_in(block_reason: str) -> list[str]:
    """Hook results are text for the agent; pull out the rule names."""
    names = set(checks.CHANGE_CHECKS) | {
        "protected-paths", "hook-bypass", "loop-detected", "shared-core", "lockfile-edit",
        "scope-fence", "retry-budget", "dependency-missing",
    }  # fmt: skip
    return sorted(n for n in names if f"{n}:" in block_reason or f"[{n}]" in block_reason)


def scorecard(outcomes: list[Outcome]) -> str:
    problems = [o for o in outcomes if o.case.expect and not o.case.known_gap]
    clean = [o for o in outcomes if not o.case.expect and not o.case.known_gap]
    gaps = [o for o in outcomes if o.case.known_gap]
    lines = [f"{o.status:<10} {o.case.name}: {o.case.description}" for o in outcomes]
    for o in outcomes:
        if o.status in ("FAIL", "gap closed"):
            lines.append(f"           expected {sorted(o.case.expect)}, fired {sorted(o.fired)}")
    caught = sum(o.passed for o in problems)
    quiet = sum(o.passed for o in clean)
    lines.append("")
    lines.append(f"Caught {caught} of {len(problems)} problems.")
    lines.append(f"Stayed quiet on {quiet} of {len(clean)} clean changes.")
    lines.append(f"Known gaps: {len(gaps)} (not caught yet; see each case's known_gap note).")
    return "\n".join(lines)
