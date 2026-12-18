"""Detect a project's stack so `clerk init` can fill in its commands.

A beginner should not have to work out what to write in AGENTS.md: if the
project already says how to test and lint, use that.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Commands:
    stack: str
    test: str | None = None
    lint: str | None = None


def _makefile_targets(root: Path) -> set[str]:
    path = root / "Makefile"
    if not path.exists():
        return set()
    return set(re.findall(r"^([A-Za-z0-9_-]+):", path.read_text(errors="replace"), re.M))


def _node(root: Path) -> Commands | None:
    path = root / "package.json"
    if not path.exists():
        return None
    try:
        scripts = json.loads(path.read_text(encoding="utf-8")).get("scripts", {})
    except (json.JSONDecodeError, AttributeError):
        scripts = {}
    runner = (
        "pnpm"
        if (root / "pnpm-lock.yaml").exists()
        else ("yarn" if (root / "yarn.lock").exists() else "npm")
    )
    test = f"{runner} test" if "test" in scripts else None
    lint = f"{runner} run lint" if "lint" in scripts else None
    return Commands("JavaScript/TypeScript", test, lint)


def _python(root: Path) -> Commands | None:
    markers = ("pyproject.toml", "setup.py", "setup.cfg", "requirements.txt")
    if not any((root / m).exists() for m in markers):
        return None
    text = " ".join((root / m).read_text(errors="replace") for m in markers if (root / m).exists())
    py = "python3" if shutil.which("python3") else "python" if shutil.which("python") else "python3"
    test = "pytest" if "pytest" in text else f"{py} -m unittest discover"
    lint = "ruff check ." if "ruff" in text else None
    return Commands("Python", test, lint)


_SIMPLE = (
    ("go.mod", Commands("Go", "go test ./...", "go vet ./...")),
    ("Cargo.toml", Commands("Rust", "cargo test", "cargo clippy")),
    ("pom.xml", Commands("Java (Maven)", "mvn test", None)),
    ("build.gradle", Commands("Java/Kotlin (Gradle)", "./gradlew test", None)),
    ("build.gradle.kts", Commands("Kotlin (Gradle)", "./gradlew test", None)),
)


def detect(root: Path) -> Commands | None:
    found = _node(root) or _python(root)
    if found is None:
        for marker, commands in _SIMPLE:
            if (root / marker).exists():
                found = commands
                break
    if found is None and (any(root.glob("*.sln")) or any(root.glob("*.csproj"))):
        found = Commands(".NET", "dotnet test", "dotnet format --verify-no-changes")
    if found is None and any(root.glob("*.tf")):
        tflint = (root / ".tflint.hcl").exists()
        lint = "tflint --recursive" if tflint else "terraform fmt -check -recursive"
        found = Commands("Terraform", "terraform test", lint)
    targets = _makefile_targets(root)
    if targets & {"test", "lint"}:
        found = Commands(
            found.stack if found else "Make",
            "make test" if "test" in targets else (found.test if found else None),
            "make lint" if "lint" in targets else (found.lint if found else None),
        )
    if (found is None or not found.lint) and (root / ".pre-commit-config.yaml").exists():
        found = Commands(
            found.stack if found else "pre-commit",
            found.test if found else None,
            "pre-commit run --all-files",
        )
    return found
