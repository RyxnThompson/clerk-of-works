"""Task state kept in the repository so any session, on any model, can resume.

Each task gets its own folder under ``.clerk/state/<task-id>/`` so that
people working in parallel do not collide on one shared progress file.
"""

from __future__ import annotations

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
            data = json.loads((folder / "feature-list.json").read_text(encoding="utf-8"))
            features = data.get("features", [])
            title = data.get("title", "")
        except (OSError, json.JSONDecodeError):
            title = "(unreadable feature list)"
        passing = sum(1 for f in features if f.get("passes"))
        lines.append(f"{folder.name}: {title} ({passing}/{len(features)} features passing)")
    return lines


def _features_file(root: Path, task_id: str) -> Path:
    folder = task_dir(root, task_id)
    if not folder.exists():
        raise TaskError(f'no task {task_id}; run `clerk task start {task_id} "<title>"`')
    return folder / "feature-list.json"


def _load(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise TaskError(f"cannot read {path.name}: {exc}") from exc


def add_feature(root: Path, task_id: str, description: str) -> int:
    path = _features_file(root, task_id)
    data = _load(path)
    features = data.setdefault("features", [])
    number = max((f.get("id", 0) for f in features), default=0) + 1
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
