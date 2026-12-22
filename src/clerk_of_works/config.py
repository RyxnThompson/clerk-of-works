"""Load ``.clerk/config.toml`` over built-in defaults."""

from __future__ import annotations

import copy
import subprocess
import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from clerk_of_works import git
from clerk_of_works.findings import Finding

CONFIG_PATH = Path(".clerk") / "config.toml"

_NON_PRODUCTION = ["scripts/**", "bin/**", "examples/**", "example/**", "docs/**", "docs_src/**"]

# Rules that cannot be switched off or downgraded by project config.
RED_LINES = frozenset({"secrets", "forbidden-files", "protected-paths", "hook-bypass"})

DEFAULTS: dict[str, Any] = {
    "limits": {
        # Cyclomatic complexity above this is flagged (McCabe's threshold is 10).
        "complexity": 10,
        # Lines of code in one function (blank and comment lines not counted).
        "function_lines": 60,
        # Control blocks inside one another (if, for, while, try...) in one function.
        "nesting": 4,
        # Parameters one function takes (self, this and receivers not counted).
        "parameters": 5,
        # Lines of new code, outside tests, that a change may add without touching a test.
        "untested_lines": 20,
        # A run of this many added lines repeating existing code is flagged.
        "duplicate_lines": 6,
        "change_warn_lines": 400,
        "change_block_lines": 800,
        # "source": test files ([paths] tests) do not count towards the two limits above,
        # so a limit is never cheapest to meet by writing fewer tests. "all" counts them.
        "change_count": "source",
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
    # retry_budget: consecutive failures of the same test command before the agent is
    # told to stop and ask; at twice the budget, re-running it is blocked.
    "loops": {"repeat_limit": 3, "window": 20, "stop_retries": 3, "retry_budget": 5},
    "paths": {
        "protected": [
            ".clerk/config.toml",
            ".clerk/bin/**",
            # The hook launcher falls back to these when clerk is not on PATH: a fake
            # one planted here would switch every hook off.
            ".venv/bin/clerk",
            ".venv/Scripts/clerk",
            ".venv/Scripts/clerk.exe",
            ".husky/**",
            ".claude/settings.json",
            # Claude Code merges this over settings.json, and it is usually git-ignored,
            # so a change to it (hooks off, say) would never show in a diff.
            ".claude/settings.local.json",
            ".kiro/hooks/**",
            # Instructions and tool servers each agent loads at the start of a session.
            "CLAUDE.md",
            ".kiro/steering/**",
            ".github/copilot-instructions.md",
            ".mcp.json",
            ".github/dependabot.yml",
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
            ".clerk/local/approvals.json",
            ".clerk/local/active-task.json",
            ".clerk/local/accepted.json",
            ".clerk/local/caught*",
        ],
        # Test files in every common language and build layout.
        "tests": [
            "tests/**",
            "test/**",
            "spec/**",
            "**/tests/**",
            "**/test/**",
            "**/__tests__/**",
            "**/*.Tests/**",
            "**/test_*.py",
            "**/*_test.py",
            "**/*_test.go",
            "**/*_test.rb",
            "**/*_spec.rb",
            "**/*_test.dart",
            "**/*.test.*",
            "**/*.spec.*",
            "**/*Test.java",
            "**/*Tests.java",
            "**/*Test.kt",
            "**/*Tests.kt",
            "**/*Spec.scala",
            "**/*Test.scala",
            "**/*Test.php",
            "**/*Tests.cs",
            "**/*Test.cs",
            "**/*Tests.swift",
            "**/*.tftest.hcl",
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
            "**/.terraform/**",
        ],
        "forbidden_allow": [".env.example", ".env.sample", ".env.template", "*.pub"],
        # Files a person has checked hold no real secrets but cannot carry a
        # clerk:allow-secret comment, such as a JSON export with placeholder values.
        "secrets_allow": [],
        "high_risk": [],
        # Files whose job is console output (CLIs, scripts) are exempt from debug-statements.
        # Code that usually has no tests of its own: no untested-change warning.
        "tests_optional": [
            "**/migrations/**",
            *_NON_PRODUCTION,
            "**/*.d.ts",
            "**/generated/**",
            # Infrastructure code often has no tests. Add "!**/*.tf" to require them.
            "**/*.tf",
            "**/*.hcl",
        ],
        "debug_allow": [
            "**/cli.py",
            "**/__main__.py",
            *_NON_PRODUCTION,
        ],
        # Files many branches depend on. Agents need a person's approval to edit them.
        "shared_core": [
            "**/migrations/**",
            "**/*.proto",
            "**/openapi.yaml",
            "**/openapi.yml",
            "**/openapi.json",
            "**/schema.graphql",
            "**/schema.prisma",
        ],
        # Generated by package managers: regenerate, never hand-edit or hand-merge.
        "lockfiles": [
            "**/package-lock.json",
            "**/pnpm-lock.yaml",
            "**/yarn.lock",
            "**/poetry.lock",
            "**/uv.lock",
            "**/Cargo.lock",
            "**/go.sum",
            "**/Gemfile.lock",
            "**/composer.lock",
            "**/.terraform.lock.hcl",
        ],
    },
    # Diff coverage: share of changed lines the tests run (Google: 60 acceptable, 75 commendable).
    "coverage": {
        "report": "",
        "command": "",  # writes a fresh report; the pre-push `ci` step runs it
        "warn_below": 75,
        "block_below": 60,
        "min_lines": 5,
    },
    # Mutation testing on changed lines. Survivors are shown, not scored (Google's practice).
    "mutation": {
        "test_command": "",
        "max_mutants": 10,
    },
    # Online dependency checks. Point these at your mirror (Artifactory, Nexus) if you use one.
    "deps": {
        "pypi_url": "https://pypi.org",
        "npm_url": "https://registry.npmjs.org",
        "crates_url": "https://crates.io",
        "go_proxy": "https://proxy.golang.org",
        "terraform_registry": "https://registry.terraform.io",
        "min_age_days": 30,
    },
    # Security analysis (`clerk scan`). Registry rule sets need access to semgrep.dev;
    # locked-down teams can list rule files in the repository instead.
    "security": {
        "semgrep_configs": ["p/owasp-top-ten"],
        "timeout": 600,
    },
    # "warn" or "block" lists commits in a branch with no Clerk-Checked line: made
    # where the clerk's commit hook did not run (#214). Off until a person turns it on.
    # platform_committers: committer addresses of commits made on a hosting platform's
    # website, named in a note and not reported (#305). [] reports them too.
    "provenance": {"require_checked": "off", "platform_committers": ["noreply@github.com"]},
    "team": {
        "base": "main",
        "worktree_root": "../{repo}-worktrees",
        "slots": 20,
        "port_base": 3000,
        "port_step": 10,
        # Merge gate: commands run on the branch merged onto base. Empty = detect test and lint.
        "gate_commands": [],
        "gate_timeout": 900,
        # Team rules an agent should reload if they change on base mid-session.
        "context_files": ["AGENTS.md", "CLAUDE.md", ".clerk/config.toml", "docs/adr"],
        "context_check_every": 20,
        # Commits within this many minutes of agent activity are labelled AI-assisted.
        "ai_window_minutes": 30,
        # Run before each push: overlap, conflicts and shared-core are fast;
        # "merge-check" (runs tests) is optional.
        "pre_push": ["conflicts", "shared-core"],
        # Writing agents active at once on one machine before `task start` asks you to wait.
        "max_agents": 3,
        # Branches with no commit in this many days are excluded from team status.
        "stale_days": 14,
        # Branch patterns to exclude from team overlap and status (bots, automation).
        "ignore_branches": ["dependabot/**", "renovate/**"],
        # Maximum branches to check for pairwise conflicts in `clerk team status`.
        "max_conflict_branches": 20,
    },
    "checks": {
        "change-size": "block",
        "test-weakening": "warn",
        "todo-without-ticket": "warn",
        "debug-statements": "warn",
        "binary-text": "warn",
        "swallowed-error": "warn",
        "invented-import": "warn",
        "complexity": "warn",
        "long-function": "warn",
        "deep-nesting": "warn",
        "many-parameters": "warn",
        "untested-change": "warn",
        "commented-out-code": "warn",
        "duplication": "warn",
        "unused-code": "warn",
        "security-issue": "block",
        "security-scan": "warn",
        "retry-budget": "block",
        "scope-fence": "block",
        "agents-md-size": "warn",
        "shared-core": "block",
        "lockfile-edit": "block",
        "overlap": "warn",
        "conflict": "warn",
        "conflict-unchecked": "warn",
        "shared-core-change": "warn",
        "decision-log": "block",
        "diff-coverage": "block",
        "mutation": "warn",
        "dependency-unpinned": "warn",
        "dependency-source": "warn",
        "lockfile-drift": "warn",
        "dependency-missing": "block",
        "dependency-new": "warn",
        "policy-change": "block",
        # Off unless a standards pack (or you) turns them on.
        "a11y-img-alt": "off",
        "a11y-html-lang": "off",
        "a11y-positive-tabindex": "off",
        "tracking-consent": "off",
        "insecure-http": "off",
        # What fails a check: "block" findings only, or "warn" findings too (strict).
        "fail_on": "block",
        # In CI (the CI environment variable set) on a branch: "warn" makes warnings fail
        # pull requests too, for the lines the change adds, while commits stay gentle.
        "ci_fail_on": "block",
        "ticket_pattern": r"([A-Z][A-Z0-9]+-\d+|#\d+|https?://\S+)",
    },
}

SEVERITIES = ("block", "warn", "off")


# Path lists add to the defaults instead of replacing them, so setting one path
# never silently drops the built-in ones. "!pattern" removes a default, except
# from red-line lists, which can only grow.
EXTENDING_LISTS = {
    ("paths", "forbidden"),
    ("paths", "forbidden_allow"),
    ("paths", "secrets_allow"),
    ("paths", "protected"),
    ("paths", "tests"),
    ("paths", "high_risk"),
    ("paths", "debug_allow"),
    ("paths", "tests_optional"),
    ("paths", "shared_core"),
    ("paths", "lockfiles"),
    ("limits", "change_exclude"),
    ("team", "context_files"),
    ("team", "ignore_branches"),
}
RED_LINE_LISTS = {("paths", "forbidden"), ("paths", "protected")}


def _extend(current: list, override: list, where: tuple[str, str], warnings: list[str]) -> list:
    removals = {str(v)[1:] for v in override if str(v).startswith("!")}
    if removals and where in RED_LINE_LISTS:
        warnings.append(
            f"{where[0]}.{where[1]} is a red line: entries can be added but not removed "
            f"(ignored: {', '.join(sorted('!' + r for r in removals))})"
        )
        removals = set()
    combined = [v for v in current if v not in removals]
    combined += [v for v in override if not str(v).startswith("!") and v not in combined]
    return combined


def _merge(
    base: dict[str, Any],
    override: dict[str, Any],
    warnings: list[str] | None = None,
    section: str = "",
) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if key in out and not isinstance(out[key], dict) and not _typed(out[key], value):
            if warnings is not None:
                where = f"{section}.{key}" if section else key
                warnings.append(f"{where} should look like {out[key]!r}; using the default")
            continue
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value, warnings, key)
        elif (section, key) in EXTENDING_LISTS and isinstance(value, list):
            sink = warnings if warnings is not None else []
            out[key] = _extend(out.get(key, []), value, (section, key), sink)
        else:
            out[key] = value
    return out


@dataclass
class Config:
    root: Path
    data: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    # The base the config was read from, for a branch judged by its base's config.
    ref: str | None = None

    def section(self, name: str) -> dict[str, Any]:
        return self.data.get(name, {})

    def red_line(self, rule: str) -> bool:
        """The one test for a red line: a built-in one, or one a pack this config names
        declares. A red line always blocks, and no acceptance clears it."""
        return rule in RED_LINES or rule in self.data.get("pack_red_lines", [])

    def severity(self, rule: str) -> str:
        """Severity for a rule. Red lines, including a pack's, always block."""
        if self.red_line(rule):
            return "block"
        value = self.section("checks").get(rule, "warn")
        if rule == "unchecked-commit":
            value = self.section("provenance")["require_checked"]
        return value if value in SEVERITIES else "warn"

    def finding(self, rule: str, message: str, fix: str, path: str = "", line: int = 0) -> Finding:
        return Finding(rule, self.severity(rule), message, path, line, fix)


def available_packs() -> list[str]:
    folder = resources.files("clerk_of_works") / "packs"
    return sorted(p.name for p in folder.iterdir() if (p / "pack.toml").is_file())


def pack_settings(name: str) -> dict[str, Any] | None:
    pack = resources.files("clerk_of_works") / "packs" / name / "pack.toml"
    if not pack.is_file():
        return None
    settings = tomllib.loads(pack.read_text(encoding="utf-8"))
    settings.pop("description", None)
    return settings


def pack_red_lines(name: str) -> list[str]:
    """Rules a pack makes red lines: projects using the pack cannot weaken them."""
    pack = resources.files("clerk_of_works") / "packs" / name / "pack.toml"
    if not pack.is_file():
        return []
    return list(tomllib.loads(pack.read_text(encoding="utf-8")).get("red_lines", []))


def find_root(start: Path | str) -> Path:
    """The project a path belongs to: the top of its git repository, else the path itself.

    Agents often `cd` into a subfolder, and people run commands from anywhere in the
    project, so the start folder alone is not enough to find the rules. Only the
    top's `.clerk/config.toml` counts: a config further down, which an agent could
    create, never moves the root. A folder inside `.git` belongs to the repository
    that holds it.
    """
    start = Path(start).resolve()
    if ".git" in start.parts:
        start = Path(*start.parts[: start.parts.index(".git")])
    try:
        proc = subprocess.run(
            git.command("rev-parse", "--show-toplevel"),
            cwd=start,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return start
    return Path(proc.stdout.strip()).resolve() if proc.returncode == 0 else start


def _typed(default: Any, value: Any) -> bool:
    """True when a setting has the same kind of value as its default."""
    if isinstance(default, bool):
        return isinstance(value, bool)
    if isinstance(default, int | float):
        return isinstance(value, int | float) and not isinstance(value, bool)
    if isinstance(default, str):
        return isinstance(value, str)
    if isinstance(default, list):
        return isinstance(value, list)
    return True


def _apply_project(data: dict[str, Any], text: str, warnings: list[str]) -> dict[str, Any]:
    """Merge the packs the project names, then the project's own settings."""
    try:
        user = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        user = {}
        warnings.append(f"{CONFIG_PATH}: invalid TOML ({exc}); using defaults")
    packs = user.get("packs", [])
    if not isinstance(packs, list):
        warnings.append('packs should be a list, for example packs = ["uk-public-sector"]')
        packs = user["packs"] = []
    pack_reds: list[str] = []
    for name in packs:
        settings = pack_settings(str(name))
        if settings is None:
            choices = ", ".join(available_packs())
            warnings.append(f"unknown pack '{name}' (available: {choices})")
            continue
        settings.pop("red_lines", None)
        pack_reds.extend(pack_red_lines(str(name)))
        data = _merge(data, settings, warnings)
    data = _merge(data, user, warnings)
    # Set after the project's config, so a project cannot overwrite them.
    data["pack_red_lines"] = pack_reds
    return data


def _committed_config(root: Path, ref: str) -> str | None:
    """The project config as committed at ``ref``, or None if it has none there."""
    try:
        proc = subprocess.run(
            git.command("show", f"{ref}:{CONFIG_PATH.as_posix()}"),
            cwd=root,
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout.decode("utf-8", errors="replace") if proc.returncode == 0 else None


def _resolves(root: Path, ref: str) -> bool:
    try:
        proc = subprocess.run(
            git.command("rev-parse", "--verify", "-q", f"{ref}^{{commit}}"),
            cwd=root,
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def load(root: Path | str = ".", ref: str | None = None) -> Config:
    """Defaults, then standards packs, then the project's own config (which wins).

    With ``ref``, the config is read as committed there (a branch's base) instead of
    from the working tree, so a branch cannot change the policy it is judged by.
    """
    root = find_root(root)
    path = root / CONFIG_PATH
    data = copy.deepcopy(DEFAULTS)
    warnings: list[str] = []
    if (root / ".harness").is_dir() and not (root / ".clerk").exists():
        warnings.append(
            "found .harness/ from engineering-harness, the old name: run "
            "`git mv .harness .clerk`, then `clerk init` (see "
            "https://ryxnthompson.github.io/clerk-of-works/how-to/upgrade-from-engineering-harness/)"
        )
    if ref is not None:
        text = _committed_config(root, ref)
        if text is None and not _resolves(root, ref):
            warnings.append(f"cannot read base {ref}; using the default rules")
    else:
        text = path.read_text(encoding="utf-8") if path.exists() else None
    if text is not None:
        data = _apply_project(data, text, warnings)
    for rule in [*RED_LINES, *data.get("pack_red_lines", [])]:
        if data["checks"].get(rule, "block") != "block":
            warnings.append(f"{rule} is a red line and cannot be changed; it stays 'block'")
            data["checks"][rule] = "block"
    for key in ("fail_on", "ci_fail_on"):
        if data["checks"].get(key) not in ("block", "warn"):
            warnings.append(f"checks.{key} must be 'block' or 'warn'; using 'block'")
            data["checks"][key] = "block"
    if data["limits"]["change_count"] not in ("source", "all"):
        # A typo must not relax the limit, so it gets the stricter of the two.
        warnings.append("limits.change_count must be 'source' or 'all'; using 'all'")
        data["limits"]["change_count"] = "all"
    return Config(root=root, data=data, warnings=warnings, ref=ref)
