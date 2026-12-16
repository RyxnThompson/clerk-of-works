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
from dataclasses import dataclass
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
    short = name.removeprefix("origin/")
    return matches_any(short, patterns)


def _has_task_state(root: Path, ref: str) -> bool:
    out = git.run(root, "ls-tree", "-d", "--name-only", ref, ".clerk/state/", check=False)
    return bool(out.strip())


def active_branches(root: Path, config: Config) -> list[BranchInfo]:
    """Unmerged branches with a recent commit, excluding ignored patterns.

    Reads from both local and remote refs so it sees the whole team across
    machines.
    """
    team_cfg = config.section("team")
    stale_days = team_cfg.get("stale_days", 14)
    ignore = team_cfg.get("ignore_branches", [])
    base = resolve_base(root, None, config)

    fmt = "%(refname:short)\t%(objectname:short)\t%(authorname)\t%(committerdate:unix)"
    out = git.run(
        root, "for-each-ref", f"--format={fmt}", "refs/heads", "refs/remotes", check=False
    )

    current = git.run(root, "rev-parse", "--abbrev-ref", "HEAD", check=False).strip()
    skip = {current, f"origin/{current}", base, base.removeprefix("origin/"), "origin/HEAD"}
    seen: set[str] = set()
    branches: list[BranchInfo] = []

    for line in out.splitlines():
        parts = line.split("\t", 3)
        if len(parts) < 4:
            continue
        ref, sha, author, epoch_str = parts
        name = ref.removeprefix("origin/")
        if ref in skip or name in skip or name in seen or ref == "origin":
            continue
        try:
            epoch = int(epoch_str)
        except ValueError:
            continue
        if _is_stale(epoch, stale_days):
            continue
        if _ignored(ref, ignore):
            continue
        if git.succeeds(root, "merge-base", "--is-ancestor", ref, base):
            continue
        seen.add(name)
        commit_time = datetime.datetime.fromtimestamp(epoch, tz=datetime.UTC)
        has_state = _has_task_state(root, ref)
        branches.append(BranchInfo(name, sha, author, commit_time, has_state))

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


def _other_branches(root: Path, base: str) -> list[str]:
    current = git.run(root, "rev-parse", "--abbrev-ref", "HEAD").strip()
    skip = {current, f"origin/{current}", base, base.removeprefix("origin/"), "origin/HEAD"}
    refs = git.run(root, "for-each-ref", "--format=%(refname:short)", "refs/heads", "refs/remotes")
    seen: set[str] = set()
    branches = []
    for ref in refs.splitlines():
        name = ref.removeprefix("origin/")
        if ref in skip or name in skip or name in seen or ref == "origin":
            continue
        if git.succeeds(root, "merge-base", "--is-ancestor", ref, base):
            continue  # already merged, nothing to clash with
        seen.add(name)
        branches.append(ref)
    return branches


def overlap(root: Path, config: Config, base: str | None = None) -> list[Finding]:
    """Warn when another unmerged branch changes the same files as this one."""
    base_ref = resolve_base(root, base, config)
    mine = _changed(root, "HEAD", base_ref)
    mine |= {f for f in git.run(root, "diff", "--name-only", "-z", "HEAD").split("\0") if f}
    if not mine:
        return []
    findings = []
    for ref in _other_branches(root, base_ref):
        shared = sorted(mine & _changed(root, ref, base_ref))
        if not shared:
            continue
        listed = ", ".join(shared[:3]) + (f" and {len(shared) - 3} more" if len(shared) > 3 else "")
        findings.append(
            Finding(
                "overlap",
                config.severity("overlap"),
                f"branch {ref} also changes {listed}",
                path=shared[0],
                fix="agree who changes these files first, or wait for that branch to merge",
            )
        )
    return findings
