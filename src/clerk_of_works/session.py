"""Per-session state for runtime guardrails (loop detection, context budget).

State lives in ``.clerk/local/sessions/`` which is git-ignored.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import tempfile
import time
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

SESSIONS_DIR = Path(".clerk") / "local" / "sessions"
CHARS_PER_TOKEN = 4
BASELINE_TOKENS = 15_000  # system prompt, tool definitions and project context
DUPLICATE_WINDOW_SECONDS = 3.0
_REPLACE_RETRIES = 5
_REPLACE_DELAY = 0.02
_SAFE_ID = re.compile(r"[^A-Za-z0-9_.-]")


@dataclass
class SessionState:
    path: Path
    recent_calls: list[str] = field(default_factory=list)
    estimated_chars: int = 0
    levels_fired: list[str] = field(default_factory=list)
    stop_blocks: int = 0
    risk_files_noted: list[str] = field(default_factory=list)
    last_key: str = ""
    last_time: float = 0.0
    last_block: str = ""
    last_agent: str = ""
    calls: int = 0
    context_hash: str = ""
    context_warned: bool = False
    notices: list[str] = field(default_factory=list)
    test_failures: dict[str, int] = field(default_factory=dict)
    team_brief_shown: bool = False
    unpushed_warned: str = ""
    session_start_head: str = ""
    session_start_ts: float = 0.0
    session_reflog_anchor: str = ""
    clerk_commands: list[str] = field(default_factory=list)
    task_reminder_shown: bool = False
    log_reminder_shown: str = ""
    log_head_at_last_log: str = ""
    caught_seen: list[str] = field(default_factory=list)  # finding ids already in caught.jsonl
    model: str = ""  # as the agent's own hook payload reported it, for AI-Assisted-By
    # What outcome.py has said about changes, by path: after a call, and holding a stop.
    watching: bool = False  # the session has looked, so its first look should be there
    record_lost: bool = False
    changes_said: dict[str, str] = field(default_factory=dict)
    changes_held: dict[str, str] = field(default_factory=dict)
    clerk_hooks: dict[str, str] = field(default_factory=dict)  # git hooks clerk installed since
    holds: int = 0  # stops held in a row

    def is_duplicate(self, key: str, agent: str, window: float = DUPLICATE_WINDOW_SECONDS) -> bool:
        """The same event delivered again through another agent's hook config.

        A real repeated call comes from the same agent, so it is never treated
        as a duplicate and loop detection still sees it.
        """
        recent = time.time() - self.last_time < window
        return key == self.last_key and agent != self.last_agent and recent

    def remember(self, key: str, agent: str, block_reason: str) -> None:
        self.last_key, self.last_agent = key, agent
        self.last_time, self.last_block = time.time(), block_reason

    @classmethod
    def load(cls, root: Path, session_id: str) -> SessionState:
        safe = _SAFE_ID.sub("_", session_id or "default")[:80]
        path = root / SESSIONS_DIR / f"{safe}.json"
        state = cls(path=path)
        try:
            data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except (OSError, json.JSONDecodeError):
            data = {}
        for item in fields(cls):
            if item.name == "path" or item.name not in data:
                continue
            value, default = data[item.name], getattr(state, item.name)
            if isinstance(default, float) and isinstance(value, int):
                value = float(value)
            if type(value) is type(default):  # ignore anything malformed
                setattr(state, item.name, value)
        return state

    def save(self) -> bool:
        """Write the state, and say whether it is written."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {item.name: getattr(self, item.name) for item in fields(self) if item.name != "path"}
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps(data))
            for attempt in range(_REPLACE_RETRIES):
                try:
                    os.replace(tmp, self.path)
                    return True
                except PermissionError:
                    if attempt < _REPLACE_RETRIES - 1:
                        time.sleep(_REPLACE_DELAY)
        except OSError:
            pass
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        return False


def fingerprint(tool: str, tool_input: Any) -> str:
    blob = json.dumps({"tool": tool, "input": tool_input}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def record_call(state: SessionState, fp: str, window: int) -> int:
    """Record a call and return how many times it appears in the recent window."""
    state.recent_calls = [*state.recent_calls, fp][-window:]
    return state.recent_calls.count(fp)


def forget_call(state: SessionState, fp: str) -> None:
    state.recent_calls = [c for c in state.recent_calls if c != fp]


def tokens_from_transcript(transcript_path: str | None) -> int | None:
    """Read the latest reported context size from a JSONL transcript, if available."""
    if not transcript_path:
        return None
    path = Path(transcript_path)
    if not path.is_file():
        return None
    try:
        with path.open("rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - 400_000))
            tail = handle.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in reversed(tail):
        if '"usage"' not in line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        usage = _find_usage(entry)
        if usage:
            return sum(
                int(usage.get(key, 0) or 0)
                for key in (
                    "input_tokens",
                    "cache_read_input_tokens",
                    "cache_creation_input_tokens",
                )
            )
    return None


def _find_usage(entry: Any) -> dict[str, Any] | None:
    if isinstance(entry, dict):
        usage = entry.get("usage")
        if isinstance(usage, dict) and "input_tokens" in usage:
            return usage
        for value in entry.values():
            found = _find_usage(value)
            if found:
                return found
    return None


def estimated_tokens(state: SessionState) -> int:
    return BASELINE_TOKENS + state.estimated_chars // CHARS_PER_TOKEN
