"""Load ``.harness/config.toml`` over built-in defaults."""

from __future__ import annotations

import copy
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CONFIG_PATH = Path(".harness") / "config.toml"

# Rules that cannot be switched off or downgraded by project config.
RED_LINES = frozenset({"secrets", "forbidden-files", "protected-paths", "hook-bypass"})

DEFAULTS: dict[str, Any] = {
    "limits": {
        "change_warn_lines": 400,
        "change_block_lines": 800,
        "change_exclude": [
            "*.lock",
            "package-lock.json",
            "pnpm-lock.yaml",
            "yarn.lock",
            "poetry.lock",
            "uv.lock",
            "go.sum",
            "Cargo.lock",
            "*.min.js",
            "*.snap",
            "*.svg",
        ],
    },
    "context": {
        "window_tokens": 200_000,
        "advisory": 0.50,
        "warning": 0.70,
        "stop": 0.85,
        "agents_md_max_lines": 100,
    },
    "loops": {"repeat_limit": 3, "window": 20, "stop_retries": 3},
    "paths": {
        "protected": [
            ".harness/config.toml",
            ".harness/bin/**",
            ".husky/**",
            ".claude/settings.json",
            ".kiro/hooks/**",
            ".github/workflows/**",
            ".github/hooks/**",
            ".github/copilot/**",
            ".gitlab-ci.yml",
            "azure-pipelines.yml",
            "Jenkinsfile",
            ".pre-commit-config.yaml",
            "CODEOWNERS",
            ".github/CODEOWNERS",
            "AGENTS.md",
            ".git/**",
        ],
        "tests": [
            "tests/**",
            "test/**",
            "**/__tests__/**",
            "**/test_*.py",
            "**/*_test.py",
            "**/*_test.go",
            "**/*.test.*",
            "**/*.spec.*",
            "**/*Test.java",
            "**/*Tests.cs",
        ],
        "forbidden": [
            ".env",
            ".env.*",
            "*.pem",
            "*.key",
            "*.p12",
            "*.pfx",
            "id_rsa",
            "id_dsa",
            "id_ecdsa",
            "id_ed25519",
            "credentials.json",
            "*.tfstate",
            "*.tfstate.*",
        ],
        "forbidden_allow": [".env.example", ".env.sample", ".env.template", "*.pub"],
        "high_risk": [],
        # Files whose job is console output (CLIs, scripts) are exempt from debug-statements.
        "debug_allow": ["**/cli.py", "**/__main__.py", "scripts/**", "bin/**"],
    },
    "checks": {
        "change-size": "warn",
        "test-weakening": "warn",
        "todo-without-ticket": "warn",
        "debug-statements": "warn",
        "agents-md-size": "warn",
        "ticket_pattern": r"([A-Z][A-Z0-9]+-\d+|#\d+|https?://\S+)",
    },
}

SEVERITIES = ("block", "warn", "off")


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


@dataclass
class Config:
    root: Path
    data: dict[str, Any]
    warnings: list[str] = field(default_factory=list)

    def section(self, name: str) -> dict[str, Any]:
        return self.data.get(name, {})

    def severity(self, rule: str) -> str:
        """Severity for a rule. Red lines always block."""
        if rule in RED_LINES:
            return "block"
        value = self.section("checks").get(rule, "warn")
        return value if value in SEVERITIES else "warn"


def load(root: Path | str = ".") -> Config:
    root = Path(root).resolve()
    path = root / CONFIG_PATH
    data = copy.deepcopy(DEFAULTS)
    warnings: list[str] = []
    if path.exists():
        try:
            data = _merge(DEFAULTS, tomllib.loads(path.read_text(encoding="utf-8")))
        except tomllib.TOMLDecodeError as exc:
            warnings.append(f"{CONFIG_PATH}: invalid TOML ({exc}); using defaults")
    for rule in RED_LINES:
        if data["checks"].get(rule, "block") != "block":
            warnings.append(f"{rule} is a red line and cannot be changed; it stays 'block'")
            data["checks"][rule] = "block"
    return Config(root=root, data=data, warnings=warnings)
