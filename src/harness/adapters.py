"""Generate thin, agent-specific wiring that points back to the shared core.

Adapters never hold rules of their own: they only route agent events to
``harness hook`` and expose the shared skills where each tool looks for them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

HOOK_EVENTS = {
    "claude": {"PreToolUse": "pre-tool", "PostToolUse": "post-tool", "Stop": "stop"},
    "kiro": {"PreToolUse": "pre-tool", "PostToolUse": "post-tool", "Stop": "stop"},
}


def hook_command(agent: str, event: str) -> str:
    return f"harness hook {event} --agent {agent}"


def claude_settings(existing: dict[str, Any] | None = None) -> dict[str, Any]:
    """Merge harness hooks into Claude Code settings without removing others."""
    settings = json.loads(json.dumps(existing or {}))
    hooks = settings.setdefault("hooks", {})
    for claude_event, event in HOOK_EVENTS["claude"].items():
        command = hook_command("claude", event)
        groups = hooks.setdefault(claude_event, [])
        already = any(h.get("command") == command for g in groups for h in g.get("hooks", []))
        if not already:
            group: dict[str, Any] = {"hooks": [{"type": "command", "command": command}]}
            if claude_event != "Stop":
                group["matcher"] = "*"
            groups.append(group)
    return settings


def kiro_hooks() -> dict[str, Any]:
    hooks = []
    for kiro_event, event in HOOK_EVENTS["kiro"].items():
        hook: dict[str, Any] = {
            "name": f"harness {event}",
            "description": "Engineering harness guardrail (generated; edit .harness/config.toml)",
            "trigger": kiro_event,
            "action": {"type": "command", "command": hook_command("kiro", event)},
            "timeout": 60 if event == "stop" else 15,
        }
        if kiro_event != "Stop":
            hook["matcher"] = "*"
        hooks.append(hook)
    return {"version": "v1", "hooks": hooks}


KIRO_STEERING = """---
inclusion: manual
---

# Engineering workflow

Load the shared workflow skill when starting or resuming a coding task:

#[[file:.agents/skills/engineering-workflow/SKILL.md]]
"""

CLAUDE_MD = "@AGENTS.md\n"


def write_claude(root: Path, skill_text: str) -> list[str]:
    path = root / ".claude" / "settings.json"
    existing = None
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return [f"skipped {path.relative_to(root)}: existing file is not valid JSON"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(claude_settings(existing), indent=2) + "\n", encoding="utf-8")
    written = [str(path.relative_to(root))]
    claude_md = root / "CLAUDE.md"
    if not claude_md.exists():
        claude_md.write_text(CLAUDE_MD, encoding="utf-8")
        written.append("CLAUDE.md")
    skill = root / ".claude" / "skills" / "engineering-workflow" / "SKILL.md"
    skill.parent.mkdir(parents=True, exist_ok=True)
    skill.write_text(skill_text, encoding="utf-8")
    written.append(str(skill.relative_to(root)))
    return written


def write_kiro(root: Path) -> list[str]:
    hooks = root / ".kiro" / "hooks" / "harness.json"
    hooks.parent.mkdir(parents=True, exist_ok=True)
    hooks.write_text(json.dumps(kiro_hooks(), indent=2) + "\n", encoding="utf-8")
    steering = root / ".kiro" / "steering" / "engineering-workflow.md"
    steering.parent.mkdir(parents=True, exist_ok=True)
    steering.write_text(KIRO_STEERING, encoding="utf-8")
    return [str(hooks.relative_to(root)), str(steering.relative_to(root))]


WRITERS = {"claude": write_claude, "kiro": write_kiro}
