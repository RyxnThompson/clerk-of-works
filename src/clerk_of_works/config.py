"""Load ``.clerk/config.toml`` over built-in defaults."""

from __future__ import annotations

import contextlib
import copy
import difflib
import math
import re
import stat
import subprocess
import tomllib
from dataclasses import dataclass, field, replace
from importlib import resources
from pathlib import Path
from typing import Any

from clerk_of_works import git
from clerk_of_works.findings import NOTICE, Finding
from clerk_of_works.rules import RULES

CONFIG_PATH = Path(".clerk") / "config.toml"

_NON_PRODUCTION = ["scripts/**", "bin/**", "examples/**", "example/**", "docs/**", "docs_src/**"]

# Rules that cannot be switched off or downgraded by project config.
RED_LINES = frozenset({"secrets", "forbidden-files", "protected-paths", "hook-bypass"})

# Rules that only ever report, for a person to review: no setting makes them fail or go quiet.
ALWAYS_NOTICE = ("protected-change", "policy-change")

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
        # More files whose change is reported for a person to review (protected-change).
        # Agents may edit these: only `protected` stops them.
        "reported": [],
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
            # Files that only hold logins.
            ".netrc",
            "_netrc",
            ".pypirc",
            ".pgpass",
            ".git-credentials",
            ".htpasswd",
            "kubeconfig",
            "*.ppk",
            "*.kdbx",
            "**/.aws/credentials",
            "**/.docker/config.json",
            "**/.kube/config",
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
        "unknown-binary": "warn",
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
        **dict.fromkeys(ALWAYS_NOTICE, NOTICE),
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
    ("paths", "reported"),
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


# Every name a config can hold: the sections (and packs) under "", then each section's own.
NAMES: dict[str, set[str]] = {"": {"packs", *DEFAULTS}, **{s: set(v) for s, v in DEFAULTS.items()}}
NAMES["checks"] |= set(RULES)

PRE_PUSH_STEPS = ("overlap", "conflicts", "shared-core", "merge-check", "deps", "scan", "ci")
# Settings with a fixed list of values, and what stands in for any other text. A typo must
# not relax change_count or require_checked, so those get a stricter one.
_CHOICES: dict[tuple[str, str], tuple[tuple[str, ...], str]] = {
    ("checks", "fail_on"): (("block", "warn"), "block"),
    ("checks", "ci_fail_on"): (("block", "warn"), "block"),
    ("limits", "change_count"): (("source", "all"), "all"),
    ("provenance", "require_checked"): (("off", "warn", "block"), "warn"),
    **{("checks", rule): ((NOTICE, *SEVERITIES), NOTICE) for rule in ALWAYS_NOTICE},
}
# Shares, percentages and lengths of time. Every other number is a count: a whole number.
_FRACTIONS = {
    ("context", "advisory"),
    ("context", "warning"),
    ("context", "stop"),
    ("coverage", "warn_below"),
    ("coverage", "block_below"),
    ("deps", "min_age_days"),
    ("security", "timeout"),
    ("team", "gate_timeout"),
    ("team", "ai_window_minutes"),
    ("team", "stale_days"),
}

UNREADABLE = "config-unreadable"
UNKNOWN_SETTING = "config-unknown-setting"


@dataclass(frozen=True)
class Problem:
    """A part of the config the clerk could not use, so what it asks for is not in force."""

    message: str
    reason: str = UNREADABLE
    completeness: str = "partial"  # "none" when nothing in the file could be used

    @property
    def severity(self) -> str:
        """An unknown name only warns: this clerk may be older than the setting, and an
        upgrade by one person must not stop everyone else's commits."""
        return "warn" if self.reason == UNKNOWN_SETTING else "block"


@dataclass
class _Reading:
    """What reading one config found: ``used`` once any setting in it could be used."""

    warnings: list[str] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    used: bool = False

    def problem(self, message: str, reason: str = UNREADABLE) -> None:
        if message not in self.warnings:
            self.warnings.append(message)
            self.problems.append(Problem(message, reason))


def _one_slip(a: str, b: str) -> bool:
    """Whether one letter added, left out, changed or swapped with the next makes a into b."""
    if len(a) < len(b):
        a, b = b, a
    same = len(a) == len(b)
    at = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), len(b))
    swapped = same and a[at : at + 2] == b[at : at + 2][::-1] and a[at + 2 :] == b[at + 2 :]
    return swapped or a[at + 1 :] == b[at + same :]


def _near(name: str, names: set[str]) -> str:
    """The known name that ``name`` looks like a misspelling of, or "". Names are close
    when nine tenths alike or, from five letters, one slip apart. A looser test takes real
    names for each other: lockfile-edit and lockfile-drift."""
    name = name.lower().replace("_", "-")
    plain = {n.lower().replace("_", "-"): n for n in sorted(names)}
    close = difflib.get_close_matches(name, plain, 1, 0.9)
    close += [n for n in plain if max(len(n), len(name)) >= 5 and _one_slip(n, name)]
    return plain[close[0]] if close else ""


def _place(name: str) -> str:
    """Where a known name goes in the file."""
    if name in DEFAULTS:
        return f"as the section [{name}]"
    if name in NAMES[""]:
        return "at the top, before any [section]"
    return "under " + " or ".join(f"[{s}]" for s in NAMES if name in NAMES[s])


def _unknown(name: str, section: str, reading: _Reading) -> None:
    """Report a name that means nothing where it stands. One that looks like a mistake
    blocks; any other may be a setting from a later release."""
    short = name if len(name) <= 60 else name[:60] + "..."
    label = f"{section}.{short}" if section else short
    everywhere = set().union(*NAMES.values())
    if near := _near(name, NAMES[section]):
        reading.problem(f"unknown setting {label} is ignored: did you mean {near}?")
    elif name in everywhere:
        reading.problem(f"{label} is in the wrong place and is ignored: it goes {_place(name)}")
    elif near := _near(name, everywhere):
        reading.problem(f"unknown setting {label} is ignored: did you mean {near}, {_place(near)}?")
    else:
        message = f"unknown setting {label} is ignored: this clerk may be older than the setting"
        reading.problem(message, UNKNOWN_SETTING)


def _extend(current: list, override: list, where: tuple[str, str], warnings: list[str]) -> list:
    removals = {v[1:] for v in override if v.startswith("!")}
    if removals and where in RED_LINE_LISTS:
        warnings.append(
            f"{where[0]}.{where[1]} is a red line: entries can be added but not removed "
            f"(ignored: {', '.join(sorted('!' + r for r in removals))})"
        )
        removals = set()
    combined = [v for v in current if v not in removals]
    combined += [v for v in override if not v.startswith("!") and v not in combined]
    return combined


def _choice(where: tuple[str, str], current: Any, value: str, reading: _Reading) -> Any:
    """A severity, or a setting with a fixed list of values."""
    allowed, fallback = _CHOICES.get(where, (SEVERITIES, current))
    if where[1] in RED_LINES:
        fallback = "block"
    if value in allowed:
        reading.used = True
        return value
    listed = ", ".join(map(repr, allowed[:-1])) + f" or {allowed[-1]!r}"
    using = f"using {fallback!r}" if fallback else "it is ignored"
    reading.problem(f"{'.'.join(where)} must be {listed}; {using}")
    return fallback


def _items(where: tuple[str, str], current: list, value: list, reading: _Reading) -> list:
    """The usable items of a list, or the default when there are items and none is usable."""
    kept = [v for v in value if isinstance(v, str)]
    if len(kept) < len(value):
        at = [str(n) for n, v in enumerate(value, start=1) if not isinstance(v, str)]
        more = f" and {len(at) - 5} more" if len(at) > 5 else ""
        reading.problem(
            f"{'.'.join(where)} should hold only text; ignoring item {', '.join(at[:5])}{more}"
        )
    if where == ("team", "pre_push"):
        for step in kept:
            if step not in PRE_PUSH_STEPS:
                reading.problem(f"unknown pre_push step '{step[:60]}'")
        kept = [step for step in kept if step in PRE_PUSH_STEPS]
    if value and not kept:
        return current
    reading.used = True
    return _extend(current, kept, where, reading.warnings) if where in EXTENDING_LISTS else kept


def _usable(where: tuple[str, str], current: Any, value: Any, reading: _Reading) -> Any:
    """``value`` as the setting ``where`` can use it. Any part of it that cannot be used
    is reported, and ``current`` (the default, or a pack's value) stands in for it."""
    name = ".".join(where)
    severity = where[0] == "checks" and where not in _CHOICES and where[1] != "ticket_pattern"
    default = "warn" if current is None else current  # a rule that DEFAULTS does not list
    if isinstance(value, str) and (severity or where in _CHOICES):
        return _choice(where, current, value, reading)
    if isinstance(default, list) and isinstance(value, list):
        return _items(where, current, value, reading)
    if not _typed(default, value):
        like = 'a list, for example ["a", "b"]' if isinstance(default, list) else repr(default)
        reading.problem(f"{name} should look like {like}; using the default")
        return current
    if isinstance(value, float) and where not in _FRACTIONS:
        if not value.is_integer():
            reading.problem(f"{name} should be a whole number, like {default!r}; using the default")
            return current
        value = int(value)
    if where == ("checks", "ticket_pattern"):
        try:
            re.compile(value)
        except (re.error, OverflowError, RecursionError) as exc:
            reading.problem(f"{name} is not a valid pattern ({exc}); using the default")
            return current
    reading.used = True
    return value


def _merge(
    base: dict[str, Any], override: dict[str, Any], reading: _Reading | None = None
) -> dict[str, Any]:
    """``base`` with every setting of ``override`` that can be used."""
    reading = reading or _Reading()
    out = copy.deepcopy(base)
    for section, settings in override.items():
        if section == "packs":  # _apply_project has read it
            out["packs"] = settings
        elif section not in DEFAULTS:
            _unknown(section, "", reading)
        elif not isinstance(settings, dict):
            reading.problem(f"{section} should be a section, [{section}]; using the defaults")
        else:
            for key, value in settings.items():
                if key not in NAMES[section]:
                    _unknown(key, section, reading)
                    continue
                current = out[section].get(key)
                used = _usable((section, key), current, value, reading)
                if used is not None:
                    out[section][key] = used
    return out


@dataclass
class Config:
    root: Path
    data: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    # The warnings that say a part of the config could not be used.
    problems: list[Problem] = field(default_factory=list)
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
        if rule in ALWAYS_NOTICE:
            return NOTICE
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
        if isinstance(value, float):
            return math.isfinite(value)
        return isinstance(value, int) and not isinstance(value, bool)
    if isinstance(default, str):
        return isinstance(value, str)
    if isinstance(default, list):
        return isinstance(value, list)
    return True


def _apply_project(data: dict[str, Any], text: str, reading: _Reading) -> dict[str, Any]:
    """Merge the packs the project names, then the project's own settings."""
    try:
        user = tomllib.loads(text)
    except (ValueError, RecursionError) as exc:  # not only TOMLDecodeError: a huge number, say
        user = {}
        reading.problem(f"{CONFIG_PATH}: invalid TOML ({exc}); using defaults")
    packs = user.get("packs", [])
    if not isinstance(packs, list):
        reading.problem('packs should be a list, for example packs = ["uk-public-sector"]')
        packs = []
    named, pack_reds = [], []
    for name in packs:
        settings = pack_settings(name) if isinstance(name, str) else None
        if settings is None:
            choices = ", ".join(available_packs())
            reading.problem(f"unknown pack '{str(name)[:60]}' (available: {choices})")
            continue
        settings.pop("red_lines", None)
        named.append(name)
        pack_reds.extend(pack_red_lines(name))
        data = _merge(data, settings, reading)
        reading.used = True
    if "packs" in user:
        user["packs"] = named
    data = _merge(data, user, reading)
    # Set after the project's config, so a project cannot overwrite them.
    data["pack_red_lines"] = pack_reds
    return data


def _entry(root: Path, ref: str) -> tuple[str, str] | None:
    """(mode, object id) of the config as committed at ``ref``, or None if it has none
    there. A `.clerk` that is a link or a submodule is the entry itself."""
    folder = git.tree_entry(root, ref, CONFIG_PATH.parent.as_posix())
    if folder is None or folder[0].startswith("100"):
        return None
    return git.tree_entry(root, ref, CONFIG_PATH.as_posix()) if folder[0] == "040000" else folder


def _committed_config(root: Path, ref: str) -> bytes | None:
    """The project config as committed at ``ref``, or None if it has none there. Raises
    when there is one that cannot be read, or git cannot tell."""
    entry = _entry(root, ref)
    if entry is None:
        return None
    mode, ident = entry
    if not mode.startswith("100"):
        raise OSError("it is a link" if mode == "120000" else "it is not a file")
    return git.read_blob(root, ident)


def _working_config(root: Path) -> bytes | None:
    """The same for the copy in the working tree. A link is refused here as well: on a
    branch only its target's name is committed, so it would not be the config there."""
    for part in (CONFIG_PATH.parent, CONFIG_PATH):
        try:
            mode = (root / part).lstat().st_mode
        except (FileNotFoundError, NotADirectoryError):
            return None
        if stat.S_ISLNK(mode):
            raise OSError("it is a link")
    if not stat.S_ISREG(mode):
        raise OSError("it is not a file")
    return (root / CONFIG_PATH).read_bytes()


def _read_text(root: Path, ref: str | None, reading: _Reading) -> str | None:
    try:
        raw = _working_config(root) if ref is None else _committed_config(root, ref)
        return None if raw is None else raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        why = "it is not UTF-8 text"
    except (git.GitError, OSError) as exc:
        if ref is not None and not _resolves(root, ref):
            reading.warnings.append(f"cannot read base {ref}; using the default rules")
            return None
        why = getattr(exc, "strerror", None) or str(exc)
    reading.problem(f"{CONFIG_PATH} cannot be read ({why}); using defaults")
    return None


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
    data = copy.deepcopy(DEFAULTS)
    reading = _Reading()
    warnings = reading.warnings
    if (root / ".harness").is_dir() and not (root / ".clerk").exists():
        warnings.append(
            "found .harness/ from engineering-harness, the old name: run "
            "`git mv .harness .clerk`, then `clerk init` (see "
            "https://clerk-of-works-org.github.io/clerk-of-works/how-to/upgrade-from-engineering-harness/)"
        )
    text = _read_text(root, ref, reading)
    if text is not None:
        data = _apply_project(data, text, reading)
    for rule in [*RED_LINES, *data.get("pack_red_lines", [])]:
        if data["checks"].get(rule, "block") != "block":
            warnings.append(f"{rule} is a red line and cannot be changed; it stays 'block'")
            data["checks"][rule] = "block"
    for rule in ALWAYS_NOTICE:
        if (value := data["checks"][rule]) != NOTICE:
            warnings.append(f"{rule} is always reported, so {value!r} has no effect")
            data["checks"][rule] = NOTICE
    problems = reading.problems
    if not reading.used:
        problems = [replace(p, completeness="none") for p in problems]
    return Config(root=root, data=data, warnings=warnings, problems=problems, ref=ref)


def merged(config: Config, head: str = "HEAD") -> Config:
    """The config that merging ``head`` into the base ``config`` was read from would leave:
    the branch's own copy if the branch changed it, else the base tip's. It is read to
    report its problems; the base's still sets the rules. So a branch that breaks the
    config is told, and an old one is not stuck once the base is repaired."""
    if config.ref is None:
        return config
    with contextlib.suppress(git.GitError, OSError):  # the change inventory reports these
        start = git.merge_base(config.root, config.ref, head)
        if _entry(config.root, start) != _entry(config.root, head):
            return load(config.root, ref=head)
    return config
