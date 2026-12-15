"""`harness init` and `harness doctor`: install the harness into a project."""

from __future__ import annotations

import os
import shutil
import stat
from importlib import resources
from pathlib import Path

from harness import adapters, git
from harness.config import CONFIG_PATH, load

PRE_COMMIT = """#!/bin/sh
# Installed by engineering-harness. Runs deterministic checks on staged changes.
exec harness check --staged
"""
GITIGNORE_BLOCK = """
# engineering-harness
.harness/local/
.env
.env.*
!.env.example
*.pem
*.key
"""
CI_FILES = {
    "github": ".github/workflows",
    "gitlab": ".gitlab-ci.yml",
    "azure": "azure-pipelines.yml",
    "jenkins": "Jenkinsfile",
}
OPTIONAL_TOOLS = {
    "gitleaks": "deeper secret scanning in CI",
    "semgrep": "static analysis for security issues",
    "ruff": "Python linting and formatting",
}


def template(name: str) -> str:
    return (resources.files("harness") / "templates" / name).read_text(encoding="utf-8")


def detect_profile(root: Path) -> tuple[str, str]:
    if not git.is_repo(root):
        return "C", "no version control: run `git init` first so every agent change can be undone"
    found = [name for name, rel in CI_FILES.items() if (root / rel).exists()]
    if found:
        return (
            "A",
            f"existing CI detected ({', '.join(found)}): harness adds checks, never replaces it",
        )
    return "B", "no CI detected: checks run in agent hooks and git hooks; add CI with --ci github"


def _write_if_absent(path: Path, text: str, force: bool) -> bool:
    if path.exists() and not force:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return True


def _install_pre_commit(root: Path, force: bool) -> str:
    hook = _pre_commit_path(root)
    if (
        hook.exists()
        and "engineering-harness" not in hook.read_text(errors="replace")
        and not force
    ):
        return (
            f"skipped {hook}: a pre-commit hook already exists (add `harness check --staged` to it)"
        )
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(PRE_COMMIT, encoding="utf-8")
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return "installed git pre-commit hook"


def _ensure_gitignore(root: Path) -> bool:
    path = root / ".gitignore"
    current = path.read_text(encoding="utf-8") if path.exists() else ""
    if "# engineering-harness" in current:
        return False
    path.write_text(current.rstrip("\n") + "\n" + GITIGNORE_BLOCK, encoding="utf-8")
    return True


def init(root: Path, agents: list[str], ci: str | None, force: bool) -> list[str]:
    report: list[str] = []
    profile, reason = detect_profile(root)
    report.append(f"profile {profile}: {reason}")
    if profile == "C":
        return report
    skill = template("skills/engineering-workflow/SKILL.md")
    planned = {
        root / "AGENTS.md": template("AGENTS.md"),
        root / CONFIG_PATH: template("config.toml"),
        root / ".agents/skills/engineering-workflow/SKILL.md": skill,
    }
    for path, text in planned.items():
        if _write_if_absent(path, text, force):
            report.append(f"wrote {path.relative_to(root)}")
    if _ensure_gitignore(root):
        report.append("updated .gitignore")
    for agent in agents:
        writer = adapters.WRITERS[agent]
        written = writer(root, skill) if agent == "claude" else writer(root)
        report.extend(f"wrote {w}" if not w.startswith("skipped") else w for w in written)
    report.append(_install_pre_commit(root, force))
    if ci == "github":
        workflow = root / ".github/workflows/harness.yml"
        if _write_if_absent(workflow, template("github-workflow.yml"), force):
            report.append(f"wrote {workflow.relative_to(root)}")
    report.append("next: fill in the Commands section of AGENTS.md, then run `harness doctor`")
    return report


def _status(ok: bool, label: str, missing: str = "info") -> str:
    return f"{'ok' if ok else missing:<4} {label}"


def _pre_commit_path(root: Path) -> Path:
    hooks_dir = Path(git.run(root, "rev-parse", "--git-path", "hooks").strip())
    return (hooks_dir if hooks_dir.is_absolute() else root / hooks_dir) / "pre-commit"


def doctor(root: Path) -> list[str]:
    config = load(root)
    profile, reason = detect_profile(root)
    lines = [
        f"profile {profile}: {reason}",
        _status(shutil.which("harness") is not None, "harness on PATH", "fix"),
        _status((root / CONFIG_PATH).exists(), str(CONFIG_PATH)),
    ]
    lines.extend(f"warn {w}" for w in config.warnings)
    expected = {
        "AGENTS.md": root / "AGENTS.md",
        "Claude Code hooks": root / ".claude/settings.json",
        "Kiro hooks": root / ".kiro/hooks/harness.json",
        "shared skills": root / ".agents/skills/engineering-workflow/SKILL.md",
    }
    lines.extend(_status(path.exists(), label) for label, path in expected.items())
    if git.is_repo(root):
        hook = _pre_commit_path(root)
        ours = hook.exists() and "harness check" in hook.read_text(errors="replace")
        lines.append(_status(ours, "git pre-commit hook runs harness", "fix"))
    for tool, purpose in OPTIONAL_TOOLS.items():
        lines.append(_status(shutil.which(tool) is not None, f"{tool} ({purpose})"))
    if os.environ.get("CI"):
        lines.append("info running in CI")
    return lines
