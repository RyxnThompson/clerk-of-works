"""Team mode: one task, one branch, one worktree, one slot.

Several people, each with their own agent and possibly a different tool,
can work on one repository at once. Worktrees stop agents overwriting each
other's files; slots stop them fighting over ports, databases and temp
folders; the overlap check warns when two branches touch the same files.
Everything here is plain git, so it works without a hosting platform.
"""

from __future__ import annotations

import datetime
import hashlib
import json
from dataclasses import dataclass, replace
from pathlib import Path

from clerk_of_works import git, trailers
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.paths import matches_any
from clerk_of_works.tasks import TaskError, task_dir

SLOTS_FILE = "clerk-slots.json"
DECISIONS = ".clerk/decisions.md"
DECISIONS_HEADER = (
    "# Team decisions\n\n"
    "Append-only: add with `clerk decide`, never edit or delete lines. "
    "Merges keep both sides, so people can add at the same time.\n\n"
)
UNION_MERGE = f"{DECISIONS} merge=union"
ENV_FILE = Path(".clerk") / "local" / "slot.env"
BRANCH_PREFIX = "task/"


@dataclass
class BranchInfo:
    """An unmerged branch with a recent commit."""

    name: str
    ref: str
    author: str
    commit_time: datetime.datetime
    has_task_state: bool = False


# --- remote detection --------------------------------------------------------


def upstream_remote(root: Path) -> str:
    """The remote for the current branch's upstream, falling back to ``origin``."""
    try:
        upstream = git.run(root, "rev-parse", "--abbrev-ref", "@{upstream}", check=False).strip()
    except git.GitError:
        return "origin"
    if upstream and "/" in upstream:
        return upstream.split("/", 1)[0]
    return "origin"


# --- active branches ---------------------------------------------------------


def _is_stale(commit_epoch: int, stale_days: int) -> bool:
    cutoff = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=stale_days)
    return datetime.datetime.fromtimestamp(commit_epoch, tz=datetime.UTC) < cutoff


def _ignored(name: str, patterns: list[str]) -> bool:
    return matches_any(name, patterns)


def _has_branch_task_state(root: Path, ref: str, base: str) -> bool:
    """True when the branch itself adds or changes .clerk/state/ vs base."""
    out = git.run(
        root, "diff", "--name-only", "-z", f"{base}...{ref}", "--", ".clerk/state/", check=False
    )
    return any(f for f in out.split("\0") if f)


def active_branches(root: Path, config: Config) -> list[BranchInfo]:
    """Unmerged branches with a recent commit, excluding ignored patterns.

    Reads from both local and remote refs so it sees the whole team across
    machines.  ``ref`` is the full git-resolvable refname (keeps
    ``origin/`` for remote-only branches); ``name`` is for display only.
    """
    team_cfg = config.section("team")
    stale_days = team_cfg.get("stale_days", 14)
    ignore = team_cfg.get("ignore_branches", [])
    base = resolve_base(root, None, config)
    remote = upstream_remote(root)
    remote_prefix = f"{remote}/"

    fmt = "%(refname:short)\t%(objectname:short)\t%(authorname)\t%(committerdate:unix)"
    out = git.run(
        root,
        "for-each-ref",
        f"--format={fmt}",
        f"--no-merged={base}",
        "refs/heads",
        "refs/remotes",
        check=False,
    )

    current = git.run(root, "rev-parse", "--abbrev-ref", "HEAD", check=False).strip()
    base_short = base.removeprefix(remote_prefix)
    skip = {current, f"{remote}/{current}", base, base_short, f"{remote}/HEAD"}
    seen: set[str] = set()
    branches: list[BranchInfo] = []

    for line in out.splitlines():
        parts = line.split("\t", 3)
        if len(parts) < 4:
            continue
        ref, _sha, author, epoch_str = parts
        name = ref.removeprefix(remote_prefix)
        if ref in skip or name in skip or name in seen or ref == remote:
            continue
        try:
            epoch = int(epoch_str)
        except ValueError:
            continue
        if _is_stale(epoch, stale_days):
            continue
        if _ignored(name, ignore):
            continue
        seen.add(name)
        commit_time = datetime.datetime.fromtimestamp(epoch, tz=datetime.UTC)
        has_state = _has_branch_task_state(root, ref, base)
        branches.append(BranchInfo(name, ref, author, commit_time, has_state))

    return branches


# --- slots -------------------------------------------------------------------


def _slots_path(root: Path) -> Path:
    common = Path(git.run(root, "rev-parse", "--git-common-dir").strip())
    return (common if common.is_absolute() else root / common) / SLOTS_FILE


def _load_slots(root: Path) -> dict[str, str]:
    try:
        data = json.loads(_slots_path(root).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def _save_slots(root: Path, slots: dict[str, str]) -> None:
    ordered = dict(sorted(slots.items(), key=lambda item: int(item[0])))
    _slots_path(root).write_text(json.dumps(ordered, indent=2) + "\n", encoding="utf-8")


def allocate_slot(root: Path, task_id: str, limit: int) -> int:
    """Lowest free slot, shared by every worktree of the repository."""
    slots = _load_slots(root)
    for number, owner in slots.items():
        if owner == task_id:
            return int(number)
    for number in range(1, limit + 1):
        if str(number) not in slots:
            slots[str(number)] = task_id
            _save_slots(root, slots)
            return number
    raise TaskError(f"all {limit} slots are in use; finish a task with `clerk task finish`")


def release_slot(root: Path, task_id: str) -> None:
    slots = {k: v for k, v in _load_slots(root).items() if v != task_id}
    _save_slots(root, slots)


def slot_env(slot: int, config: Config, worktree: Path) -> dict[str, str]:
    team = config.section("team")
    first = team["port_base"] + slot * team["port_step"]
    return {
        "CLERK_SLOT": str(slot),
        "CLERK_PORT": str(first),
        "CLERK_PORT_RANGE": f"{first}-{first + team['port_step'] - 1}",
        "CLERK_DB_SUFFIX": f"_s{slot}",
        "CLERK_TMPDIR": str(worktree / ".clerk" / "local" / "tmp"),
    }


def write_env(worktree: Path, env: dict[str, str]) -> Path:
    path = worktree / ENV_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    # Self-ignoring, so slot files never show as uncommitted work in any project.
    (path.parent / ".gitignore").write_text("*\n", encoding="utf-8")
    Path(env["CLERK_TMPDIR"]).mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{k}={v}\n" for k, v in env.items()), encoding="utf-8")
    return path


# --- worktrees ---------------------------------------------------------------


def worktree_path(root: Path, task_id: str, config: Config) -> Path:
    pattern = config.section("team")["worktree_root"].replace("{repo}", root.name)
    return (root / pattern / task_id).resolve()


def active_agents(root: Path, config: Config) -> list[Path]:
    """Worktrees of this repository where an agent was active recently."""
    found = []
    for line in git.run(root, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            path = Path(line[len("worktree ") :])
            if trailers.active_tool(path, config, use_env=False):
                found.append(path)
    return found


def create(
    root: Path, task_id: str, config: Config, base: str = "HEAD", force: bool = False
) -> tuple[Path, int]:
    task_dir(root, task_id)  # validates the id before anything touches git
    limit = config.section("team")["max_agents"]
    busy = active_agents(root, config)
    if len(busy) >= limit and not force:
        raise TaskError(
            f"{len(busy)} agents are already active ({', '.join(p.name for p in busy)}); "
            f"reviewing more than {limit} at once lowers quality. Finish one, or add --force"
        )
    path = worktree_path(root, task_id, config)
    if path.exists():
        raise TaskError(f"{path} already exists")
    slot = allocate_slot(root, task_id, config.section("team")["slots"])
    try:
        git.run(root, "worktree", "add", "-q", "-b", BRANCH_PREFIX + task_id, str(path), base)
    except git.GitError:
        release_slot(root, task_id)
        raise
    write_env(path, slot_env(slot, config, path))
    return path, slot


def _find_worktree(root: Path, task_id: str) -> Path | None:
    current: Path | None = None
    wanted = f"branch refs/heads/{BRANCH_PREFIX}{task_id}"
    for line in git.run(root, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            current = Path(line[len("worktree ") :])
        elif line == wanted:
            return current
    return None


def finish(root: Path, task_id: str, force: bool = False) -> Path:
    """Remove the task's worktree and free its slot. The branch is kept."""
    path = _find_worktree(root, task_id)
    if path is None:
        raise TaskError(
            f"no worktree for task {task_id}; "
            f"`finish` only applies to tasks started with --worktree. "
            f'Use `clerk task log {task_id} "done"` to record progress instead'
        )
    if not force and git.run(path, "status", "--porcelain").strip():
        raise TaskError(f"{path} has uncommitted work; commit it or add --force")
    args = ["worktree", "remove", str(path)] + (["--force"] if force else [])
    git.run(root, *args)
    release_slot(root, task_id)
    return path


# --- decisions log -----------------------------------------------------------


def record_decision(root: Path, text: str, task_id: str = "") -> str:
    """Append a dated, attributed line to the team decisions log."""
    text = " ".join(text.split())
    if not text:
        raise TaskError("say what was decided")
    who = trailers.accountable(root) or "unknown"
    task = f" ({task_id})" if task_id else ""
    line = f"- {datetime.date.today().isoformat()} {who}{task}: {text}\n"
    path = root / DECISIONS
    path.parent.mkdir(parents=True, exist_ok=True)
    current = path.read_text(encoding="utf-8") if path.exists() else DECISIONS_HEADER
    path.write_text(current.rstrip("\n") + "\n" + line, encoding="utf-8")
    return line.strip()


def decision_log_edits(changes: list, config: Config) -> list[Finding]:
    """Block any change that removes or rewrites lines of the decisions log."""
    findings = []
    for change in changes:
        if change.path == DECISIONS and (change.removed or change.deleted):
            findings.append(
                Finding(
                    "decision-log",
                    config.severity("decision-log"),
                    "decisions log is append-only; lines were changed or removed",
                    path=DECISIONS,
                    fix="restore the old lines and record a new decision that supersedes them",
                )
            )
    return findings


# --- stale context -----------------------------------------------------------


def context_fingerprint(root: Path, config: Config) -> str:
    """Identify the team rules on base: changes when any of them change there."""
    team = config.section("team")
    try:
        base = resolve_base(root, None, config)
    except git.GitError:
        return ""
    out = git.run(root, "ls-tree", "-r", base, "--", *team["context_files"], check=False)
    # Python's hash() changes between processes, and every hook is a new process.
    return hashlib.sha256(out.encode()).hexdigest()[:16]


# --- overlap -----------------------------------------------------------------


def resolve_base(root: Path, base: str | None, config: Config) -> str:
    name = base or config.section("team")["base"]
    for candidate in (f"origin/{name}", name) if "/" not in name else (name,):
        if git.run(root, "rev-parse", "--verify", "-q", candidate, check=False).strip():
            return candidate
    raise git.GitError(f"cannot find base branch {name}")


def _changed(root: Path, ref: str, base: str) -> set[str]:
    out = git.run(root, "diff", "--name-only", "-z", f"{base}...{ref}", check=False)
    return {name for name in out.split("\0") if name}


def overlap(root: Path, config: Config, base: str | None = None) -> list[Finding]:
    """Warn when another unmerged branch changes the same files as this one."""
    base_ref = resolve_base(root, base, config)
    mine = _changed(root, "HEAD", base_ref)
    mine |= {f for f in git.run(root, "diff", "--name-only", "-z", "HEAD").split("\0") if f}
    if not mine:
        return []
    branches = active_branches(root, config)
    findings = []
    for branch in branches:
        shared = sorted(mine & _changed(root, branch.ref, base_ref))
        if not shared:
            continue
        listed = ", ".join(shared[:3]) + (f" and {len(shared) - 3} more" if len(shared) > 3 else "")
        findings.append(
            Finding(
                "overlap",
                config.severity("overlap"),
                f"branch {branch.name} also changes {listed}",
                path=shared[0],
                fix="agree who changes these files first, or wait for that branch to merge",
            )
        )
    return findings


# --- pairwise conflict detection ---------------------------------------------

_merge_tree_ok: bool | None = None


def _has_merge_tree(root: Path) -> bool:
    """Feature-detect git merge-tree --write-tree (Git 2.38+), once per process."""
    global _merge_tree_ok
    if _merge_tree_ok is None:
        head = git.run(root, "rev-parse", "HEAD", check=False).strip()
        if not head:
            _merge_tree_ok = False
        else:
            _merge_tree_ok = git.succeeds(root, "merge-tree", "--write-tree", head, head)
    return _merge_tree_ok


def _is_oid(s: str) -> bool:
    return len(s) >= 40 and all(c in "0123456789abcdef" for c in s)


def _merge_tree_conflicts(root: Path, ref_a: str, ref_b: str) -> list[str] | None:
    """In-memory merge via git merge-tree.  Returns conflicting file names,
    None if the merge is clean, or ``["(could not check)"]`` on unexpected
    errors.  ``--write-tree`` writes tree objects to the object store;
    they are harmless and cleaned up by ``git gc``."""
    code, out = git.run_with_code(
        root, "merge-tree", "--write-tree", "--name-only", "-z", ref_a, ref_b
    )
    if code == 0:
        return None
    if code != 1:
        return ["(could not check)"]
    # Exit 1: conflicts.  Output: tree SHA, blank line, then conflicting
    # paths (NUL-separated with -z).  Split all chunks by both NUL and
    # newline, then drop the tree SHA (40+ hex chars) and empties.
    files = [
        s
        for chunk in out.split("\0")
        for line in chunk.split("\n")
        if (s := line.strip()) and not _is_oid(s)
    ]
    return files if files else ["(could not check)"]


def _conflict_finding(
    config: Config, name_a: str, name_b: str, files: list[str], verb: str, fix: str
) -> Finding:
    listed = ", ".join(files[:3])
    if len(files) > 3:
        listed += f" and {len(files) - 3} more"
    return Finding(
        "conflict",
        config.severity("conflict"),
        f"{name_a} and {name_b} {verb} {listed}",
        path=files[0],
        fix=fix,
    )


def _check_pair(
    root: Path, config: Config, a: BranchInfo, b: BranchInfo, base_ref: str, use_merge_tree: bool
) -> Finding | None:
    if use_merge_tree:
        conflicts = _merge_tree_conflicts(root, a.ref, b.ref)
        if conflicts is None:
            return None
        return _conflict_finding(
            config,
            a.name,
            b.name,
            conflicts,
            "conflict on",
            "rebase one branch onto the other, or coordinate",
        )
    shared = sorted(_changed(root, a.ref, base_ref) & _changed(root, b.ref, base_ref))
    if not shared:
        return None
    return _conflict_finding(
        config, a.name, b.name, shared, "overlap on", "agree who changes these files first"
    )


def _branches_for_conflicts(root: Path, config: Config, cap: int) -> list[BranchInfo]:
    branches = active_branches(root, config)
    current = git.run(root, "rev-parse", "--abbrev-ref", "HEAD", check=False).strip()
    base_ref = resolve_base(root, None, config)
    base_name = base_ref.removeprefix("origin/")
    if current and current != base_name and not any(b.name == current for b in branches):
        now = datetime.datetime.now(tz=datetime.UTC)
        branches.insert(0, BranchInfo(current, current, "", now, False))
    return branches[:cap]


def pairwise_conflicts(root: Path, config: Config, current_only: bool = False) -> list[Finding]:
    """Check active branch pairs for real merge conflicts.

    When ``current_only`` is True, only pairs involving the current branch
    are checked (for pre-push and session brief). Otherwise all pairs up to
    ``max_conflict_branches`` are checked (for ``clerk team status``).
    """
    cap = config.section("team").get("max_conflict_branches", 20)
    branches = _branches_for_conflicts(root, config, cap)
    if not branches:
        return []

    use_merge_tree = _has_merge_tree(root)
    current = git.run(root, "rev-parse", "--abbrev-ref", "HEAD", check=False).strip()
    base_ref = resolve_base(root, None, config)
    findings: list[Finding] = []

    for i, a in enumerate(branches):
        for b in branches[i + 1 :]:
            if current_only and a.name != current and b.name != current:
                continue
            finding = _check_pair(root, config, a, b, base_ref, use_merge_tree)
            if finding:
                findings.append(finding)
    return findings


# --- shared-core warnings ----------------------------------------------------


def shared_core_warnings(root: Path, config: Config) -> list[Finding]:
    """Warn when any active branch changes a shared-core file."""
    patterns = config.section("paths").get("shared_core", [])
    if not patterns:
        return []
    branches = active_branches(root, config)
    base_ref = resolve_base(root, None, config)
    findings: list[Finding] = []
    for branch in branches:
        changed = _changed(root, branch.ref, base_ref)
        core_files = sorted(f for f in changed if matches_any(f, patterns))
        if not core_files:
            continue
        listed = ", ".join(core_files[:3])
        if len(core_files) > 3:
            listed += f" and {len(core_files) - 3} more"
        findings.append(
            Finding(
                "shared-core-change",
                config.severity("shared-core-change"),
                f"{branch.name} changes shared-core files: {listed}",
                path=core_files[0],
                fix="coordinate: shared-core changes affect all branches",
            )
        )
    return findings


# --- scope overlap ------------------------------------------------------------


def _expand_globs(root: Path, patterns: list[str]) -> set[str]:
    """Expand glob patterns against git ls-files and folder prefixes."""
    all_files = git.run(root, "ls-files", "-z", check=False)
    tracked = {f for f in all_files.split("\0") if f}
    result: set[str] = set()
    for pattern in patterns:
        result.update(f for f in tracked if matches_any(f, [pattern]))
        prefix = pattern.rstrip("*").rstrip("/")
        if prefix:
            result.update(f for f in tracked if f.startswith(prefix + "/") or f == prefix)
    return result


def _read_remote_scope(root: Path, ref: str) -> list[str]:
    """Read scope.json from a branch ref without checking it out."""
    out = git.run(root, "ls-tree", "--name-only", ref, ".clerk/state/", check=False)
    for entry in out.strip().splitlines():
        task_dir_name = entry.strip().removeprefix(".clerk/state/").strip("/")
        if not task_dir_name:
            continue
        scope_path = f".clerk/state/{task_dir_name}/scope.json"
        content = git.run(root, "show", f"{ref}:{scope_path}", check=False)
        if content.strip():
            try:
                data = json.loads(content)
                return [str(s) for s in data.get("scope", [])]
            except (json.JSONDecodeError, ValueError):
                pass
    return []


def scope_overlap(root: Path, config: Config, my_scope: list[str]) -> list[str]:
    """Check if any active task branch's scope overlaps with the given scope.

    Returns a list of warning strings, one per overlapping task.
    """
    if not my_scope:
        return []
    my_files = _expand_globs(root, my_scope)
    if not my_files:
        return []

    branches = active_branches(root, config)
    warnings: list[str] = []
    for branch in branches:
        if not branch.has_task_state:
            continue
        other_scope = _read_remote_scope(root, branch.ref)
        if not other_scope:
            continue
        other_files = _expand_globs(root, other_scope)
        common = sorted(my_files & other_files)
        if common:
            sample = ", ".join(common[:3])
            if len(common) > 3:
                sample += f" and {len(common) - 3} more"
            warnings.append(f"task {branch.name} also declared scope covering {sample}")
    return warnings


# --- dashboard ----------------------------------------------------------------


def _age(dt: datetime.datetime) -> str:
    delta = datetime.datetime.now(tz=datetime.UTC) - dt
    if delta.days > 0:
        return f"{delta.days}d ago"
    hours = delta.seconds // 3600
    if hours > 0:
        return f"{hours}h ago"
    mins = max(1, delta.seconds // 60)
    return f"{mins}m ago"


def _branch_detail(root: Path, branch: BranchInfo, base: str) -> dict:
    changed = _changed(root, branch.ref, base)
    return {
        "name": branch.name,
        "author": branch.author,
        "ref": branch.ref,
        "age": _age(branch.commit_time),
        "files": len(changed),
        "has_task_state": branch.has_task_state,
    }


def dashboard_json(root: Path, config: Config) -> dict:
    cap = config.section("team").get("max_conflict_branches", 20)
    branches = _branches_for_conflicts(root, config, cap)
    base_ref = resolve_base(root, None, config)
    details = [_branch_detail(root, b, base_ref) for b in branches]
    conflicts = pairwise_conflicts(root, config)
    shared_core = shared_core_warnings(root, config)
    return {
        "branches": details,
        "conflicts": [{"rule": f.rule, "message": f.message} for f in conflicts],
        "shared_core": [{"rule": f.rule, "message": f.message} for f in shared_core],
    }


def dashboard(root: Path, config: Config) -> str:
    data = dashboard_json(root, config)
    branches = data["branches"]
    if not branches:
        return "clerk: no active branches besides the current one"

    task_count = sum(1 for b in branches if b["has_task_state"])
    header = f"clerk: {len(branches)} active branch"
    if len(branches) != 1:
        header += "es"
    if task_count:
        header += f", {task_count} with task state"

    lines = [header, ""]
    for b in branches:
        parts = [f"  {b['name']:<30s}", b["author"] or "?"]
        parts.append(f"{b['files']} files")
        parts.append(b["age"])
        lines.append("  ".join(parts))

    if data["conflicts"]:
        lines.append("")
        for c in data["conflicts"]:
            lines.append(f"  {c['message']}")
    if data["shared_core"]:
        lines.append("")
        for s in data["shared_core"]:
            lines.append(f"  {s['message']}")

    return "\n".join(lines)


# --- session brief + unpushed warning ----------------------------------------


def brief(root: Path, config: Config) -> str:
    """One-time team brief for session start. Empty if nothing to report."""
    branches = active_branches(root, config)
    if not branches:
        return ""
    conflicts = pairwise_conflicts(root, config, current_only=True)
    shared_core = shared_core_warnings(root, config)
    count = len(branches)
    parts = [f"Team: {count} active branch{'es' if count != 1 else ''}."]
    for f in conflicts:
        parts.append(f.message + ".")
    for f in shared_core:
        parts.append(f.message + ".")
    if not conflicts and not shared_core:
        parts.append("No conflicts detected.")
    parts.append("Run `clerk team status` for details.")
    return " ".join(parts)


def _is_base_branch(current: str, root: Path, config: Config | None) -> bool:
    try:
        base = resolve_base(root, None, config).removeprefix("origin/") if config else "main"
        return current == base
    except git.GitError:
        return current == "main"


def unpushed_warning(root: Path, config: Config | None = None) -> str:
    """Advisory when the current branch has unpushed commits or uncommitted changes."""
    current = git.run(root, "rev-parse", "--abbrev-ref", "HEAD", check=False).strip()
    if not current or current == "HEAD":
        return ""
    if _is_base_branch(current, root, config):
        return ""
    upstream = git.run(root, "rev-parse", "--verify", "@{upstream}", check=False).strip()
    if not upstream:
        try:
            base = resolve_base(root, None, config) if config else "main"
        except git.GitError:
            base = "main"
        ahead = git.run(root, "rev-list", "--count", f"{base}..HEAD", check=False).strip()
    else:
        ahead = git.run(root, "rev-list", "--count", "@{upstream}..HEAD", check=False).strip()
    uncommitted = git.run(root, "status", "--porcelain", check=False).strip()
    parts: list[str] = []
    try:
        n = int(ahead)
        if n > 0 and upstream:
            parts.append(f"{n} unpushed commit{'s' if n != 1 else ''}")
        elif not upstream:
            parts.append(f"{n} commit{'s' if n != 1 else ''} on an untracked branch")
    except ValueError:
        pass
    if uncommitted:
        changed = [row for row in uncommitted.splitlines() if row.strip()]
        parts.append(f"{len(changed)} uncommitted change{'s' if len(changed) != 1 else ''}")
    if not parts:
        return ""
    detail = " and ".join(parts)
    return f"clerk: {current} has {detail}; the next session or a teammate will not see them"


# --- full merge gate ---------------------------------------------------------


def full_merge_gate(
    root: Path,
    config: Config,
    pair: tuple[str, str] | None = None,
) -> list[Finding]:
    """Merge active branches sequentially onto base and run gate commands.

    Oldest branch first. A failure is attributed to the last branch merged.
    ``pair`` tests only those two branches.
    """
    from clerk_of_works import gate  # delayed: gate imports team

    base_ref = resolve_base(root, None, config)

    if pair:
        refs = list(pair)
    else:
        current = git.run(root, "rev-parse", "--abbrev-ref", "HEAD", check=False).strip()
        branches = _branches_for_conflicts(root, config, cap=20)
        branches.sort(key=lambda b: (b.name == current, b.commit_time))
        refs = [b.ref for b in branches]

    if not refs:
        return []

    commands = gate.gate_commands(root, config)
    findings: list[Finding] = []

    with git.temp_worktree(root, base_ref, "clerk-team-gate-") as work:
        for ref in refs:
            merged = gate._merge(work, ref, base_ref)
            if merged:
                findings += [replace(f, message=f"{ref}: {f.message}") for f in merged]
                return findings

        if not commands:
            findings.append(
                Finding(
                    "merge-gate",
                    "warn",
                    "no test command found",
                    fix="set [team] gate_commands in config",
                )
            )
            return findings

        env = gate.environment(work, root)
        timeout = config.section("team")["gate_timeout"]
        last_ref = refs[-1]
        for command in commands:
            cmd_findings = gate._run(command, work, env, timeout, base_ref)
            findings += [
                replace(f, message=f"after merging {last_ref}: {f.message}") for f in cmd_findings
            ]

    return findings
