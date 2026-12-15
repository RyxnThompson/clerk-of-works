"""Per-session state for runtime guardrails (loop detection, context budget).

State lives in ``.harness/local/sessions/`` which is git-ignored.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SESSIONS_DIR = Path(".harness") / "local" / "sessions"
CHARS_PER_TOKEN = 4
BASELINE_TOKENS = 15_000  # system prompt, tool definitions and project context
DUPLICATE_WINDOW_SECONDS = 3.0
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
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                data = {}
            for key in ("recent_calls", "levels_fired", "risk_files_noted"):
                setattr(state, key, list(data.get(key, [])))
            state.estimated_chars = int(data.get("estimated_chars", 0))
            state.last_key = str(data.get("last_key", ""))
            state.last_time = float(data.get("last_time", 0.0))
            state.last_block = str(data.get("last_block", ""))
            state.last_agent = str(data.get("last_agent", ""))
            state.stop_blocks = int(data.get("stop_blocks", 0))
            state.calls = int(data.get("calls", 0))
            state.context_hash = str(data.get("context_hash", ""))
            state.context_warned = bool(data.get("context_warned", False))
        return state

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "recent_calls": self.recent_calls,
            "estimated_chars": self.estimated_chars,
            "levels_fired": self.levels_fired,
            "stop_blocks": self.stop_blocks,
            "risk_files_noted": self.risk_files_noted,
            "last_key": self.last_key,
            "last_time": self.last_time,
            "last_block": self.last_block,
            "last_agent": self.last_agent,
            "calls": self.calls,
            "context_hash": self.context_hash,
            "context_warned": self.context_warned,
        }
        self.path.write_text(json.dumps(data), encoding="utf-8")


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
