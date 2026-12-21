"""`clerk init`, `uninstall` and `doctor`.

`init` first builds a plan of file actions, so `--dry-run` can show exactly
what would change. It never overwrites a file the user wrote: it appends a
clearly marked section or explains what to add by hand.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tomllib
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from clerk_of_works import adapters, git, stacks, team, update
from clerk_of_works.config import CONFIG_PATH, Config, available_packs, load

START, END = "<!-- clerk-of-works:start -->", "<!-- clerk-of-works:end -->"
AGENTS_SECTION = f"""
{START}
## Clerk of Works

- Never commit secrets, `.env` files or keys.
- Do commit `.clerk/state/` on the task branch. `.clerk/local/` is per-machine and gitignored.
- Never edit `AGENTS.md`, `.clerk/config.toml`, agent hook settings or CI config. Ask a human.
- Never skip hooks (`--no-verify`) or weaken tests to make code pass.
- Run `clerk check --worktree` before saying you are done.
- Workflow skill: `{adapters.SKILL_PATH}` (load when starting or resuming a task).
{END}
"""
GITIGNORE_MARKER = "# clerk-of-works"
GITIGNORE_BLOCK = f"""
{GITIGNORE_MARKER}
.clerk/local/
.env
.env.*
!.env.example
*.pem
*.key
"""
# Paths each pattern in the block ignores, at the root and in a folder: if git ignores
# them all already (a default-deny .gitignore does), the block would change only the file.
GITIGNORE_PROBES = (
    ".clerk/local/probe", ".env", ".env.probe", "probe.pem", "probe.key",
    "clerk-probe/.env", "clerk-probe/.env.probe", "clerk-probe/probe.pem", "clerk-probe/probe.key",
)  # fmt: skip
PRE_COMMIT_LINE = f"sh {adapters.LAUNCHER_PATH} pre-commit"
PRE_COMMIT_INSTALL_HINT = (
    "add `default_install_hook_types:"
    " [pre-commit, pre-push, prepare-commit-msg, commit-msg]`"
    " at the top level and run `pre-commit install`"
    " (requires pre-commit 3.2+)"
)
PRE_COMMIT = (
    f"#!/bin/sh\n# clerk-of-works: deterministic checks on staged changes\n{PRE_COMMIT_LINE}\n"
)
# Every git hook the clerk installs: the line it adds and why.
GIT_HOOKS = {
    "pre-commit": (PRE_COMMIT_LINE, "runs checks before each commit"),
    "pre-push": (
        f"sh {adapters.LAUNCHER_PATH} pre-push",
        "checks for conflicts and shared-core changes before push",
    ),
    "prepare-commit-msg": (
        f'sh {adapters.LAUNCHER_PATH} prepare-commit-msg "$1" "$2"',
        "labels AI-assisted commits",
    ),
    "commit-msg": (
        f'sh {adapters.LAUNCHER_PATH} prepare-commit-msg "$1" commit-msg',
        "counts what the clerk caught, once the message is final",
    ),
}


def hook_script(name: str) -> str:
    line, purpose = GIT_HOOKS[name]
    if name == "pre-commit":
        return PRE_COMMIT
    return f"#!/bin/sh\n# clerk-of-works: {purpose}\n{line}\n"


def pre_commit_yaml_block() -> str:
    """The ``repo: local`` YAML block for ``.pre-commit-config.yaml``."""
    lines = ["- repo: local", "  hooks:"]
    for name, (_, purpose) in GIT_HOOKS.items():
        entry = f"sh {adapters.LAUNCHER_PATH} {name}"
        lines.append(f"    - id: clerk-{name}")
        lines.append(f"      name: clerk {name} ({purpose})")
        lines.append(f"      entry: {entry}")
        lines.append("      language: system")
        lines.append("      always_run: true")
        if name not in ("prepare-commit-msg", "commit-msg"):
            lines.append("      pass_filenames: false")
        lines.append(f"      stages: [{name}]")
    return "\n".join(lines)


CI_FILES = {
    "GitHub Actions": ".github/workflows",
    "GitLab CI": ".gitlab-ci.yml",
    "Azure Pipelines": "azure-pipelines.yml",
    "Jenkins": "Jenkinsfile",
}
OPTIONAL_TOOLS = {
    "gitleaks": "deeper secret scanning in CI",
    "semgrep": "static analysis for security issues",
}


@dataclass
class Action:
    path: str
    kind: str  # create, update, append, skip, run
    note: str = ""
    content: str = ""
    executable: bool = False

    def describe(self) -> str:
        verbs = {
            "create": "create",
            "update": "update",
            "append": "add to",
            "skip": "leave",
            "run": "run",
        }
        note = f" ({self.note})" if self.note else ""
        return f"{verbs[self.kind]:<7} {self.path}{note}"


def template(name: str) -> str:
    return (resources.files("clerk_of_works") / "templates" / name).read_text(encoding="utf-8")


def detect_profile(root: Path) -> tuple[str, str]:
    if not git.is_repo(root):
        return "C", "no git repository yet"
    found = [name for name, rel in CI_FILES.items() if (root / rel).exists()]
    if found:
        return "A", f"uses {', '.join(found)}; the clerk adds checks and leaves your CI alone"
    return "B", "no CI found; checks run in agent hooks and before each commit"


def detect_agents(root: Path) -> list[str]:
    found = []
    if (root / ".claude").exists() or (root / "CLAUDE.md").exists() or shutil.which("claude"):
        found.append("claude")
    if (root / ".kiro").exists() or shutil.which("kiro") or shutil.which("kiro-cli"):
        found.append("kiro")
    copilot_markers = (".github/copilot-instructions.md", ".github/hooks", ".github/copilot")
    if any((root / m).exists() for m in copilot_markers) or shutil.which("copilot"):
        found.append("copilot")
    return found or ["claude", "kiro", "copilot"]


# --- planning ---------------------------------------------------------------


def _read(root: Path, rel: str) -> str | None:
    path = root / rel
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else None


def _owned(root: Path, rel: str, content: str, executable: bool = False) -> Action:
    """A file the clerk owns outright: create it or refresh it."""
    current = _read(root, rel)
    if current is None:
        return Action(rel, "create", content=content, executable=executable)
    if current == content:
        return Action(rel, "skip", "already up to date")
    return Action(rel, "update", "clerk file refreshed", content, executable)


_IGNORE_MATCH = re.compile(r"^(.*):\d+:(.*)\t(.*)$")


def _secrets_ignored(root: Path) -> bool:
    """Whether committed .gitignore rules already ignore every probe.

    A global excludes file or .git/info/exclude would not reach a teammate's clone.
    """
    if not git.is_repo(root):
        return False
    _, out = git.run_with_code(root, "check-ignore", "-v", "--no-index", "--", *GITIGNORE_PROBES)
    ignored = set()
    for line in out.splitlines():
        match = _IGNORE_MATCH.match(line)
        if not match:
            continue
        source, pattern, path = match.groups()
        committed = Path(source).name == ".gitignore" and not Path(source).is_absolute()
        if committed and not pattern.startswith("!"):
            ignored.add(path)
    return ignored == set(GITIGNORE_PROBES)


def _agents_md(root: Path) -> Action:
    current = _read(root, "AGENTS.md")
    if current is None:
        text = template("AGENTS.md")
        commands = stacks.detect(root)
        note = "commands left for you to fill in"
        if commands:
            if commands.test:
                text = text.replace("(add your test command)", f"`{commands.test}`")
            if commands.lint:
                text = text.replace("(add your lint command)", f"`{commands.lint}`")
            note = f"{commands.stack} commands filled in; check they are right"
        return Action("AGENTS.md", "create", note, text)
    if START in current:
        return Action("AGENTS.md", "skip", "clerk section already present")
    return Action(
        "AGENTS.md",
        "append",
        "your content kept; clerk section added at the end",
        current.rstrip("\n") + "\n" + AGENTS_SECTION,
    )


def _claude(root: Path) -> list[Action]:
    actions = []
    current = _read(root, ".claude/settings.json")
    try:
        existing = json.loads(current) if current else None
    except json.JSONDecodeError:
        actions.append(
            Action(".claude/settings.json", "skip", "not valid JSON; fix it, then run init again")
        )
        existing = False
    if existing is not False:
        merged = json.dumps(adapters.claude_settings(existing), indent=2) + "\n"
        if current == merged:
            actions.append(Action(".claude/settings.json", "skip", "already up to date"))
        else:
            kind = "update" if current else "create"
            note = "your settings kept; clerk hooks added" if current else ""
            actions.append(Action(".claude/settings.json", kind, note, merged))
    claude_md = _read(root, "CLAUDE.md")
    if claude_md is None:
        actions.append(Action("CLAUDE.md", "create", "imports AGENTS.md", adapters.CLAUDE_MD))
    elif "AGENTS.md" not in claude_md:
        actions.append(
            Action(
                "CLAUDE.md",
                "append",
                "adds an import of AGENTS.md",
                claude_md.rstrip("\n") + "\n\n" + adapters.CLAUDE_MD,
            )
        )
    skill = template("skills/engineering-workflow/SKILL.md")
    actions.append(_owned(root, ".claude/skills/engineering-workflow/SKILL.md", skill))
    return actions


def _kiro(root: Path) -> list[Action]:
    return [
        _owned(root, ".kiro/hooks/clerk.json", json.dumps(adapters.kiro_hooks(), indent=2) + "\n"),
        _owned(root, ".kiro/steering/engineering-workflow.md", adapters.KIRO_STEERING),
    ]


def _copilot(root: Path, also_claude: bool) -> list[Action]:
    hooks = json.dumps(adapters.copilot_hooks(), indent=2) + "\n"
    actions = [_owned(root, adapters.COPILOT_HOOKS_PATH, hooks)]
    if not also_claude:
        # Copilot reads .claude/skills already; only add its own copy when needed.
        skill = template("skills/engineering-workflow/SKILL.md")
        actions.append(_owned(root, ".github/skills/engineering-workflow/SKILL.md", skill))
    return actions


def _git_hook(root: Path, name: str = "pre-commit") -> Action:
    line, purpose = GIT_HOOKS[name]
    if (root / ".husky").is_dir():
        rel = f".husky/{name}"
        current = _read(root, rel)
        if current and line in current:
            return Action(rel, "skip", "already runs the clerk")
        text = (current.rstrip("\n") + "\n" if current else "") + line + "\n"
        return Action(rel, "append" if current else "create", f"husky: {purpose}", text, True)
    hook = _hook_path(root, name)
    rel = os.path.relpath(hook, root)
    current = hook.read_text(errors="replace") if hook.exists() else None
    if current is None:
        return Action(rel, "create", purpose, hook_script(name), True)
    if line in current:
        return Action(rel, "skip", "already runs the clerk")
    if "clerk-of-works" in current:
        return Action(rel, "update", "older clerk hook upgraded", hook_script(name), True)
    if "exec " in current:
        return Action(rel, "skip", f"existing hook uses exec; add `{line}` before it")
    return Action(
        rel,
        "append",
        f"your hook kept; clerk added ({purpose})",
        current.rstrip("\n") + "\n" + line + " || exit 1\n",
        True,
    )


def _git_hooks(root: Path) -> list[Action]:
    if (root / ".pre-commit-config.yaml").exists():
        block = pre_commit_yaml_block()
        instructions = (
            f"you use pre-commit; add this under `repos:` in your config,"
            f" then {PRE_COMMIT_INSTALL_HINT}:\n{block}"
        )
        return [Action(".pre-commit-config.yaml", "skip", instructions)]
    if not git.is_repo(root):
        return [
            Action(f".git/hooks/{name}", "create", purpose, hook_script(name), True)
            for name, (_, purpose) in GIT_HOOKS.items()
        ]
    return [_git_hook(root, name) for name in GIT_HOOKS]


def _agent_actions(root: Path, agents: list[str]) -> list[Action]:
    actions: list[Action] = []
    if "claude" in agents:
        actions.extend(_claude(root))
    if "kiro" in agents:
        actions.extend(_kiro(root))
    if "copilot" in agents:
        actions.extend(_copilot(root, also_claude="claude" in agents))
    return actions


def _pack_skill(name: str) -> str:
    return (resources.files("clerk_of_works") / "packs" / name / "SKILL.md").read_text(
        encoding="utf-8"
    )


def _pack_pointer(name: str) -> str:
    return f"- Standards pack: `.agents/skills/{name}/SKILL.md` (load when it applies to the task)."


def _with_pointer(text: str, line: str) -> str:
    if line in text:
        return text
    if END in text:
        return text.replace(END, f"{line}\n{END}", 1)
    return text.rstrip("\n") + f"\n{line}\n"  # a new AGENTS.md ends with "Detail on demand"


def _pack_skills(root: Path, name: str, agents: list[str]) -> list[Action]:
    skill = _pack_skill(name)
    actions = [_owned(root, f".agents/skills/{name}/SKILL.md", skill)]
    if "claude" in agents:
        actions.append(_owned(root, f".claude/skills/{name}/SKILL.md", skill))
    elif "copilot" in agents:
        actions.append(_owned(root, f".github/skills/{name}/SKILL.md", skill))
    return actions


def _pack_actions(root: Path, packs: list[str], agents: list[str], actions: list[Action]):
    """Skill files, the config line and an AGENTS.md pointer for each standards pack."""
    extra = [a for name in packs for a in _pack_skills(root, name, agents)]
    pointers = [_pack_pointer(name) for name in packs]
    listed = "packs = [" + ", ".join(f'"{p}"' for p in packs) + "]"
    for action in actions:  # files this run is about to create
        if action.path == str(CONFIG_PATH) and action.kind == "create":
            action.content = f"{listed}\n\n{action.content}"
        elif action.path == "AGENTS.md" and action.kind in ("create", "append"):
            for line in pointers:
                action.content = _with_pointer(action.content, line)
    current_md = _read(root, "AGENTS.md") or ""
    updated = current_md
    for line in pointers:
        updated = _with_pointer(updated, line)
    if START in current_md and updated != current_md:
        extra.append(Action("AGENTS.md", "update", "standards pack listed", updated))
    current_config = _read(root, str(CONFIG_PATH))
    try:  # read the setting itself: the template mentions packs in a comment
        enabled = tomllib.loads(current_config or "").get("packs", [])
    except tomllib.TOMLDecodeError:
        enabled = []
    if current_config is not None and not set(packs) <= set(enabled):
        extra.append(Action(str(CONFIG_PATH), "skip", f"add `{listed}` at the top to turn it on"))
    return extra


def plan(
    root: Path, agents: list[str], ci: str | None, init_git: bool, packs: list[str] | None = None
) -> list[Action]:
    actions: list[Action] = []
    if not git.is_repo(root):
        if not init_git:
            return []
        actions.append(Action(".git", "run", "git init: so every agent change can be undone"))
    actions.append(_agents_md(root))
    if _read(root, str(CONFIG_PATH)) is None:
        actions.append(
            Action(
                str(CONFIG_PATH),
                "create",
                "settings with sensible defaults",
                template("config.toml"),
            )
        )
    actions.append(_owned(root, adapters.LAUNCHER_PATH, adapters.LAUNCHER, executable=True))
    actions.append(
        _owned(root, adapters.SKILL_PATH, template("skills/engineering-workflow/SKILL.md"))
    )
    attributes = _read(root, ".gitattributes") or ""
    if team.UNION_MERGE not in attributes:
        actions.append(
            Action(
                ".gitattributes",
                "append" if attributes else "create",
                "lets people add team decisions at the same time without conflicts",
                (attributes.rstrip("\n") + "\n" if attributes else "") + team.UNION_MERGE + "\n",
            )
        )
    gitignore = _read(root, ".gitignore") or ""
    if GITIGNORE_MARKER not in gitignore and _secrets_ignored(root):
        note = "its own rules already ignore the paths clerk adds"
        actions.append(Action(".gitignore", "skip", note))
    elif GITIGNORE_MARKER not in gitignore:
        actions.append(
            Action(
                ".gitignore",
                "append" if gitignore else "create",
                "keeps secrets and local state out of git",
                gitignore.rstrip("\n") + "\n" + GITIGNORE_BLOCK,
            )
        )
    actions.extend(_agent_actions(root, agents))
    actions.extend(_git_hooks(root))
    if ci:
        actions.extend(_ci(root, ci))
    if packs:
        actions.extend(_pack_actions(root, packs, agents, actions))
    return actions


# (template, file to create, separate file when the main one already exists, how to wire it)
CI_TEMPLATES = {
    "github": ("github-workflow.yml", ".github/workflows/clerk.yml", None, ""),
    "gitlab": (
        "gitlab-ci.yml",
        ".gitlab-ci.yml",
        ".gitlab/clerk.gitlab-ci.yml",
        "add `include: [{local: .gitlab/clerk.gitlab-ci.yml}]` to .gitlab-ci.yml",
    ),
    "azure": (
        "azure-pipelines.yml",
        "azure-pipelines.yml",
        ".azure/clerk-pipeline.yml",
        "create a pipeline from .azure/clerk-pipeline.yml in Azure DevOps",
    ),
}


def _with_lint(root: Path, text: str) -> str:
    found = stacks.detect(root)
    return text.replace(
        "__PROJECT_LINT__", found.lint if found and found.lint else "your lint command"
    )


# Lint and type-check tools a pipeline might run, in any common language.
_LINTERS = re.compile(
    r"\b(lint|eslint|biome|ruff|flake8|pylint|mypy|pyright|tsc|golangci-lint|go vet|"
    r"staticcheck|clippy|rubocop|standardrb|checkstyle|spotbugs|pmd|detekt|ktlint|"
    r"dotnet format|phpstan|psalm|phpcs|swiftlint|dart analyze|tflint|terraform fmt|"
    r"terraform validate|checkov|tfsec|trivy|terrascan)\b"
)
_CI_FILES = (".github/workflows/*.y*ml", ".gitlab-ci.yml", "azure-pipelines*.yml", "Jenkinsfile",
             ".circleci/config.yml", "bitbucket-pipelines.yml")  # fmt: skip


def lint_in_ci(root: Path) -> bool | None:
    """Whether the project's pipelines run a linter or type checker; None without any."""
    files = [p for pattern in _CI_FILES for p in root.glob(pattern) if p.is_file()]
    own = root / ".github" / "workflows" / "clerk.yml"
    texts = [p.read_text(errors="replace") for p in files if p != own]
    if not texts:
        return None
    uncommented = (
        "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        for text in texts
    )
    return any(_LINTERS.search(t) for t in uncommented)


def _ci(root: Path, ci: str) -> list[Action]:
    """Add a pipeline. Never edits an existing pipeline: writes a separate file instead."""
    name, main, separate, wiring = CI_TEMPLATES[ci]
    purpose = "runs the same checks on every pull or merge request"
    content = _with_lint(root, template(name))
    if _read(root, main) is None:
        return [Action(main, "create", purpose, content)]
    if separate is None:
        return [Action(main, "skip", "already exists")]
    actions = []
    if _read(root, separate) is None:
        actions.append(Action(separate, "create", purpose, content))
    actions.append(Action(main, "skip", f"your pipeline is unchanged: {wiring}"))
    return actions


def apply(root: Path, actions: list[Action]) -> None:
    for action in actions:
        if action.kind == "run":
            subprocess.run(git.command("init", "-q"), cwd=root, check=True)
        elif action.kind in ("create", "update", "append"):
            path = root / action.path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(action.content, encoding="utf-8")
            if action.executable:
                path.chmod(path.stat().st_mode | 0o111)


def _hook_path(root: Path, name: str) -> Path:
    hooks_dir = Path(git.run(root, "rev-parse", "--git-path", "hooks").strip())
    return (hooks_dir if hooks_dir.is_absolute() else root / hooks_dir) / name


def _pre_commit_path(root: Path) -> Path:
    return _hook_path(root, "pre-commit")


# --- uninstall ----------------------------------------------------------------


def uninstall(root: Path) -> list[str]:
    report = []
    settings_text = _read(root, ".claude/settings.json")
    if settings_text:
        try:
            cleaned = adapters.remove_claude_hooks(json.loads(settings_text))
            (root / ".claude/settings.json").write_text(json.dumps(cleaned, indent=2) + "\n")
            report.append("removed clerk hooks from .claude/settings.json")
        except json.JSONDecodeError:
            report.append("left .claude/settings.json: not valid JSON")
    for rel in (
        ".kiro/hooks/clerk.json",
        ".kiro/steering/engineering-workflow.md",
        adapters.COPILOT_HOOKS_PATH,
        adapters.LAUNCHER_PATH,
    ):
        if (root / rel).exists():
            (root / rel).unlink()
            report.append(f"removed {rel}")
    skill_dirs = [
        f"{base}/{name}"
        for base in (".claude/skills", ".github/skills", ".agents/skills")
        for name in ["engineering-workflow", *available_packs()]
    ]
    for rel in skill_dirs:
        if (root / rel).exists():
            shutil.rmtree(root / rel)
            report.append(f"removed {rel}")
    if git.is_repo(root):
        report.extend(_remove_git_hook(root))
    report.append("kept AGENTS.md, .clerk/config.toml and .clerk/state: delete them if unwanted")
    return report


def _remove_git_hook(root: Path) -> list[str]:
    report = []
    for name, (line, _) in GIT_HOOKS.items():
        for hook in (_hook_path(root, name), root / ".husky" / name):
            if not hook.exists():
                continue
            lines = hook.read_text(errors="replace").splitlines()
            kept = [ln for ln in lines if line not in ln and "clerk-of-works" not in ln]
            if kept == lines:
                continue
            if all(not ln.strip() or ln.startswith("#!") for ln in kept):
                hook.unlink()
            else:
                hook.write_text("\n".join(kept) + "\n")
            report.append(f"removed clerk from {os.path.relpath(hook, root)}")
    return report


# --- doctor -------------------------------------------------------------------


def _status(ok: bool, label: str, missing: str = "info", hint: str = "") -> str:
    if ok:
        return f"ok   {label}"
    return f"{missing:<4} {label}" + (f": {hint}" if hint else "")


def _windows_status(platform: str = os.name) -> list[str]:
    """Claude Code runs hooks with Git Bash on Windows, falling back to cmd.exe."""
    if platform != "nt":
        return []
    bash = shutil.which("bash") or os.environ.get("CLAUDE_CODE_GIT_BASH_PATH")
    return [
        _status(
            bool(bash),
            "Git Bash (Claude Code runs hooks with it on Windows)",
            "warn",
            "install Git for Windows; Kiro, Copilot and the git hooks work without it",
        )
    ]


def _git_hook_status(root: Path, setup_hint: str) -> list[str]:
    if not git.is_repo(root):
        return []
    pre_commit_cfg = root / ".pre-commit-config.yaml"
    if pre_commit_cfg.exists():
        text = pre_commit_cfg.read_text(errors="replace")
        if adapters.LAUNCHER_PATH in text:
            missing = [
                n for n in ("pre-push", "prepare-commit-msg") if not _hook_path(root, n).exists()
            ]
            if missing:
                names = " and ".join(missing)
                return [
                    _status(True, "clerk hooks in .pre-commit-config.yaml"),
                    _status(
                        False,
                        f"{names} hook not installed",
                        "fix",
                        PRE_COMMIT_INSTALL_HINT,
                    ),
                ]
            return [_status(True, "clerk hooks in .pre-commit-config.yaml")]
        block = pre_commit_yaml_block()
        return [
            _status(
                False,
                "clerk hooks in .pre-commit-config.yaml",
                "fix",
                f"add this under `repos:` in .pre-commit-config.yaml,"
                f" then {PRE_COMMIT_INSTALL_HINT}:\n{block}",
            )
        ]
    hooks = [_pre_commit_path(root), root / ".husky/pre-commit"]
    ours = any(h.exists() and PRE_COMMIT_LINE in h.read_text(errors="replace") for h in hooks)
    extra = [
        n
        for n in ("pre-push", "prepare-commit-msg")
        if any(
            h.exists() and GIT_HOOKS[n][0] in h.read_text(errors="replace")
            for h in (_hook_path(root, n), root / ".husky" / n)
        )
    ]
    return [
        _status(ours, "checks run before each commit", "fix", setup_hint),
        _status(
            len(extra) == 2,
            "overlap warning before push and AI commit labels",
            hint="run `clerk init` again to add them",
        ),
    ]


def _lint_status(root: Path) -> list[str]:
    linted = lint_in_ci(root)
    if linted is None:
        return []
    found = stacks.detect(root)
    if found and found.lint:
        command = f" (detected: `{found.lint}`)"
    else:
        command = "; no lint command was detected, so fill in your own in the clerk's pipeline"
    hint = f"the clerk does not replace them; add a lint step to your pipeline{command}"
    return [_status(linted, "pipeline runs a linter or type checker", "warn", hint)]


def _hook_can_find_clerk(root: Path) -> bool:
    """Run the launcher's probe in a minimal environment."""
    launcher = root / adapters.LAUNCHER_PATH
    if not launcher.exists():
        return False
    home = os.environ.get("HOME") or str(Path.home())
    env: dict[str, str] = {"HOME": home, "PATH": os.defpath}
    if "MISE_DATA_DIR" in os.environ:
        env["MISE_DATA_DIR"] = os.environ["MISE_DATA_DIR"]
    try:
        result = subprocess.run(
            ["sh", str(launcher), "probe"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
            env=env,
        )
        # The probe prints `clerk <version>`; a launcher sh cannot run prints neither.
        return result.stdout.startswith("clerk ")
    except (OSError, subprocess.TimeoutExpired):
        return False


def _setup_status(root: Path, config: Config, setup_hint: str) -> list[str]:
    lines: list[str] = []
    # Only the current launcher has the probe; the launcher line covers the rest.
    if _owned(root, adapters.LAUNCHER_PATH, adapters.LAUNCHER).kind == "skip":
        lines.append(
            _status(
                _hook_can_find_clerk(root),
                "hooks can find clerk",
                "fix",
                "hooks started without your shell's PATH can't find clerk:"
                " install with pipx, uv tool or mise, or into .venv",
            )
        )
    lines.extend(f"warn {w}" for w in config.warnings)
    packs = config.data.get("packs", [])
    lines.append(
        f"ok   standards packs: {', '.join(packs)}"
        if packs
        else "info standards packs: none (optional, e.g. `clerk init --pack uk-public-sector`)"
    )
    expected = {
        "AGENTS.md": (root / "AGENTS.md", setup_hint),
        "Claude Code hooks": (root / ".claude/settings.json", "clerk init --agents claude"),
        "Kiro hooks (not yet tested in a live Kiro session)": (
            root / ".kiro/hooks/clerk.json",
            "clerk init --agents kiro",
        ),
        "GitHub Copilot hooks (not yet tested in a live Copilot session)": (
            root / adapters.COPILOT_HOOKS_PATH,
            "clerk init --agents copilot",
        ),
        "shared workflow skill": (root / adapters.SKILL_PATH, setup_hint),
    }
    lines.extend(
        _status(path.exists(), label, hint=f"not set up ({hint})")
        for label, (path, hint) in expected.items()
    )
    lines.extend(_git_hook_status(root, setup_hint))
    return lines


def _environment_status(root: Path) -> list[str]:
    lines: list[str] = []
    has_remote = bool(git.run(root, "remote", check=False).strip())
    if has_remote:
        remote_name = team.upstream_remote(root)
        remote_prune = (
            git.run(
                root,
                "config",
                "--type=bool",
                "--get",
                f"remote.{remote_name}.prune",
                check=False,
            ).strip()
            == "true"
        )
        global_prune = (
            git.run(
                root,
                "config",
                "--type=bool",
                "--get",
                "fetch.prune",
                check=False,
            ).strip()
            == "true"
        )
        lines.append(
            _status(
                remote_prune or global_prune,
                "fetch.prune",
                hint="merged branches stay visible until pruned; run `git config fetch.prune true`",
            )
        )
    lines.extend(_task_state_status(root))
    lines.extend(_lint_status(root))
    lines.extend(_windows_status())
    for tool, purpose in OPTIONAL_TOOLS.items():
        lines.append(_status(shutil.which(tool) is not None, tool, hint=f"optional, {purpose}"))
    return lines


def _task_state_status(root: Path) -> list[str]:
    """Warn when git ignores .clerk/state/: a deny-by-default .gitignore loses handoffs (#226)."""
    if not git.is_repo(root):
        return []
    # Probe both kinds of file in a task folder, as state lives in .clerk/state/<id>/.
    # Exit 0 means at least one is ignored; 1 means neither; anything else is an error
    # and stays quiet. `-q` would refuse two paths, so the listing is discarded instead.
    code, _ = git.run_with_code(
        root,
        "check-ignore",
        "--no-index",
        "--",
        ".clerk/state/probe/progress.md",
        ".clerk/state/probe/scope.json",
    )
    if code not in (0, 1):
        return []
    return [
        _status(
            code == 1,
            ".clerk/state/ can be committed",
            "warn",
            "git ignores it, so task progress and handoff notes are lost with the machine;"
            " un-ignore .clerk/state/ (usually in .gitignore) and keep .clerk/local/ ignored",
        )
    ]


def _launcher_status(root: Path, setup_hint: str) -> str:
    """Ok only when `clerk init` would leave the launcher as it is."""
    kind = _owned(root, adapters.LAUNCHER_PATH, adapters.LAUNCHER).kind
    if kind == "update":
        setup_hint = f"not the one this clerk writes (from an older clerk, or edited); {setup_hint}"
    return _status(kind == "skip", "hook launcher", "fix", setup_hint)


def doctor(root: Path) -> list[str]:
    config = load(root)
    profile, reason = detect_profile(root)
    setup_hint = "run `clerk init`"
    lines = [
        f"profile {profile}: {reason}",
        update.status(),
        _status(
            shutil.which("clerk") is not None,
            "clerk command",
            "fix",
            "install it, then open a new terminal",
        ),
        _status((root / CONFIG_PATH).exists(), str(CONFIG_PATH), "fix", setup_hint),
        _launcher_status(root, setup_hint),
    ]
    lines.extend(_setup_status(root, config, setup_hint))
    lines.extend(_environment_status(root))
    return lines
