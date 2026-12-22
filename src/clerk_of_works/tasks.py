"""Task state kept in the repository so any session, on any model, can resume.

Each task gets its own folder under ``.clerk/state/<task-id>/`` so that
people working in parallel do not collide on one shared progress file.
"""

from __future__ import annotations

import html
import json
import re
from datetime import UTC, datetime
from pathlib import Path

STATE_DIR = Path(".clerk") / "state"
_TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class TaskError(ValueError):
    pass


def task_dir(root: Path, task_id: str) -> Path:
    if not _TASK_ID.match(task_id):
        raise TaskError("task id must be letters, digits, '.', '_' or '-' (max 64)")
    return root / STATE_DIR / task_id


def start(root: Path, task_id: str, title: str) -> Path:
    folder = task_dir(root, task_id)
    if folder.exists():
        raise TaskError(f"task {task_id} already exists")
    folder.mkdir(parents=True)
    (folder / "feature-list.json").write_text(
        json.dumps({"task": task_id, "title": title, "features": []}, indent=2) + "\n",
        encoding="utf-8",
    )
    (folder / "progress.md").write_text(f"# {task_id}: {title}\n\n", encoding="utf-8")
    (folder / "open-questions.md").write_text("# Open questions\n\n", encoding="utf-8")
    return folder


def log(root: Path, task_id: str, note: str) -> Path:
    folder = task_dir(root, task_id)
    if not folder.exists():
        raise TaskError(f'no task {task_id}; run `clerk task start {task_id} "<title>"`')
    stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    with (folder / "progress.md").open("a", encoding="utf-8") as handle:
        handle.write(f"- {stamp}: {note.strip()}\n")
    return folder / "progress.md"


def status(root: Path) -> list[str]:
    base = root / STATE_DIR
    if not base.exists():
        return []
    lines = []
    for folder in sorted(p for p in base.iterdir() if p.is_dir()):
        features = []
        try:
            data = _load(folder / "feature-list.json")
            features = data.get("features", [])
            title = data.get("title", "")
        except TaskError:
            title = "(unreadable feature list)"
        passing = sum(1 for f in features if f.get("passes"))
        lines.append(f"{folder.name}: {title} ({passing}/{len(features)} features passing)")
        progress = folder / "progress.md"
        has_entries = progress.exists() and any(
            ln.startswith("- ") for ln in progress.read_text(encoding="utf-8").splitlines()
        )
        if not features and has_entries:
            lines.append(
                f"  hint: no features tracked for {folder.name};"
                f' consider `clerk task feature {folder.name} add "..."`'
            )
    return lines


def _features_file(root: Path, task_id: str) -> Path:
    folder = task_dir(root, task_id)
    if not folder.exists():
        raise TaskError(f'no task {task_id}; run `clerk task start {task_id} "<title>"`')
    return folder / "feature-list.json"


def _load(path: Path) -> dict:
    """The feature list, or a TaskError when it cannot be read or has the wrong shape, so
    that no caller goes on to rewrite a file it did not understand."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise TaskError(f"cannot read {path.name}: {exc}") from exc
    features = data.get("features", []) if isinstance(data, dict) else None
    if not isinstance(features, list) or not all(isinstance(f, dict) for f in features):
        raise TaskError(
            f'cannot read {path.name}: it should be an object whose "features" is a list of objects'
        )
    return data


def add_feature(root: Path, task_id: str, description: str) -> int:
    path = _features_file(root, task_id)
    data = _load(path)
    features = data.setdefault("features", [])
    number = max((f["id"] for f in features if isinstance(f.get("id"), int)), default=0) + 1
    features.append({"id": number, "description": description.strip(), "passes": False})
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return number


def set_passing(root: Path, task_id: str, number: int, passes: bool = True) -> str:
    path = _features_file(root, task_id)
    data = _load(path)
    for feature in data.get("features", []):
        if feature.get("id") == number:
            feature["passes"] = passes
            path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            return feature.get("description", "")
    raise TaskError(f"task {task_id} has no feature {number}")


def write_scope(root: Path, task_id: str, scope: list[str]) -> Path | None:
    """Write scope to the committed task state so other branches can read it."""
    folder = task_dir(root, task_id)
    if not folder.exists():
        return None
    path = folder / "scope.json"
    data = json.dumps({"task": task_id, "scope": scope}, indent=2) + "\n"
    path.write_text(data, encoding="utf-8")
    return path


def read_scope(root: Path, task_id: str) -> list[str]:
    """Read the declared scope from committed task state."""
    path = task_dir(root, task_id) / "scope.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [str(s) for s in data.get("scope", [])]
    except (OSError, json.JSONDecodeError, ValueError):
        return []


def list_features(root: Path, task_id: str) -> list[str]:
    data = _load(_features_file(root, task_id))
    return [
        f"{'[x]' if f.get('passes') else '[ ]'} {f.get('id')}. {f.get('description', '')}"
        for f in data.get("features", [])
    ]


def feature_counts(root: Path, task_id: str) -> tuple[int, int]:
    """(passing, total) for a task's features. Returns (0, 0) if none."""
    try:
        data = _load(_features_file(root, task_id))
    except TaskError:
        return 0, 0
    features = data.get("features", [])
    passing = sum(1 for f in features if f.get("passes"))
    return passing, len(features)


def first_failing(root: Path, task_id: str) -> str:
    """Description of the first failing feature, or empty string."""
    try:
        data = _load(_features_file(root, task_id))
    except TaskError:
        return ""
    for f in data.get("features", []):
        if not f.get("passes"):
            return str(f.get("description", ""))
    return ""


def _commit_stats(root: Path, base: str) -> dict[str, int]:
    """Commit and diff stats for the branch vs base."""
    from clerk_of_works import git, trailers

    log = git.run(root, "log", "--format=%H", f"{base}..HEAD", check=False)
    total = sum(1 for line in log.strip().splitlines() if line)
    # Whole messages, NUL-separated: a squash merge leaves the labels where
    # `%(trailers)` does not see them (see trailers.provenance).
    messages = git.run(root, "log", "-z", "--format=%B", f"{base}..HEAD", check=False)
    ai_count = sum(1 for message in messages.split("\0") if trailers.provenance(message)[0])
    numstat = git.run(root, "diff", "--numstat", f"{base}...HEAD", check=False)
    files_changed = insertions = deletions = 0
    for line in numstat.strip().splitlines():
        parts = line.split("\t")
        if len(parts) >= 3:
            files_changed += 1
            if parts[0].isdigit():
                insertions += int(parts[0])
            if parts[1].isdigit():
                deletions += int(parts[1])
    return {
        "total_commits": total,
        "ai_assisted": ai_count,
        "files_changed": files_changed,
        "insertions": insertions,
        "deletions": deletions,
    }


def _task_title(root: Path, task_id: str) -> str:
    try:
        progress = task_dir(root, task_id) / "progress.md"
        if progress.exists():
            first = progress.read_text(encoding="utf-8").split("\n", 1)[0]
            return first.lstrip("# ").strip()
    except TaskError:
        pass
    return ""


def _accepted(root: Path, base: str) -> list[str]:
    """Each accepted finding on the branch, as `clerk check --base` lists it: a reviewer
    is told what was accepted, and by what."""
    from clerk_of_works import accept, checks, git
    from clerk_of_works.config import load
    from clerk_of_works.findings import ACCEPTED

    config = load(root, ref=base)  # the base's rules, as the check judges the branch
    by = accept.accepted_by(config, "base", base)
    if not by:
        return []
    found, _ = checks.run_all(git.collect(root, "base", base), config, branch=True)
    kept, _ = accept.apply(found, {ident: rule for ident, (rule, _) in by.items()}, config, by)
    # The lines hold the branch's own text, and this goes into Markdown. Each is escaped and
    # put in one code span, so an HTML comment cannot hide it and no link in it is read.
    lines = [f.render().replace("`", "'") for f in kept if f.severity == ACCEPTED]
    return [f"- `{html.escape(line, quote=False)}`" for line in lines]


def _summary_extras(root: Path, base: str) -> list[str]:
    from clerk_of_works import git, team

    extras: list[str] = []
    try:
        extras.extend(_accepted(root, base))
    except Exception:  # a check that fails here must not take the rest of the summary with it
        extras.append("- accepted findings could not be listed here; see the output of the check")
    # Only the decisions this branch adds, not the whole log.
    code, diff_out = git.run_with_code(root, "diff", f"{base}...HEAD", "--", team.DECISIONS)
    added = sum(1 for ln in diff_out.splitlines() if ln.startswith("+- ")) if code == 0 else 0
    if added:
        extras.append(f"- {added} decision(s) recorded")
    return extras


def changed_task_ids(root: Path, base: str, ref: str = "HEAD") -> tuple[str, ...] | None:
    """Task ids whose ``.clerk/state/`` files this branch adds or modifies.

    Returns ``None`` when the diff cannot run (no shared history), ``()``
    when the diff succeeds but no task state files were changed.
    """
    from clerk_of_works import git

    code, out = git.run_with_code(
        root, "diff", "--name-only", "-z", f"{base}...{ref}", "--", ".clerk/state/"
    )
    if code is None or code != 0:
        return None
    ids: set[str] = set()
    for name in out.split("\0"):
        name = name.strip()
        if not name:
            continue
        segment = name.removeprefix(".clerk/state/").split("/", 1)[0]
        if segment:
            ids.add(segment)
    return tuple(sorted(ids))


def detect_task(root: Path, base: str) -> str:
    """Work out the task id from the branch's own .clerk/state/ changes."""
    ids = changed_task_ids(root, base)
    if ids and len(ids) == 1:
        return ids[0]
    return ""


def summary(root: Path, task_id: str, base: str) -> str:
    """Markdown summary for CI job output or local review."""
    lines: list[str] = []
    title = _task_title(root, task_id) if task_id else ""
    header = f"## Clerk: task {task_id}" if task_id else "## Clerk: branch summary"
    if title:
        header += f" -- {title}"
    lines.append(header)
    lines.append("")

    if task_id:
        passing, total = feature_counts(root, task_id)
        if total:
            lines.append(f"- {passing}/{total} features passing")

    stats = _commit_stats(root, base)
    plural = "s" if stats["total_commits"] != 1 else ""
    commit_desc = f"{stats['total_commits']} commit{plural}"
    if stats["ai_assisted"]:
        commit_desc += f" ({stats['ai_assisted']} AI-assisted)"
    lines.append(f"- {commit_desc}")

    if stats["files_changed"]:
        lines.append(
            f"- {stats['files_changed']} files changed,"
            f" +{stats['insertions']} -{stats['deletions']} lines"
        )

    lines.extend(_summary_extras(root, base))
    return "\n".join(lines)
