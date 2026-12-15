"""Task state kept in the repository so any session, on any model, can resume.

Each task gets its own folder under ``.harness/state/<task-id>/`` so that
people working in parallel do not collide on one shared progress file.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

STATE_DIR = Path(".harness") / "state"
_TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class TaskError(ValueError):
    pass


def _dir(root: Path, task_id: str) -> Path:
    if not _TASK_ID.match(task_id):
        raise TaskError("task id must be letters, digits, '.', '_' or '-' (max 64)")
    return root / STATE_DIR / task_id


def start(root: Path, task_id: str, title: str) -> Path:
    folder = _dir(root, task_id)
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
    folder = _dir(root, task_id)
    if not folder.exists():
        raise TaskError(f'no task {task_id}; run `harness task start {task_id} "<title>"`')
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
