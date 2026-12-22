import io
import json
import subprocess
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from clerk_of_works import adapters, cli, setup, stacks, tasks
from tests.helpers import TempRepo, sh_without_clerk


def _init(repo, agents=("claude", "kiro"), ci=None, init_git=False):
    actions = setup.plan(repo.root, list(agents), ci, init_git)
    setup.apply(repo.root, actions)
    return actions


def _cli(repo, *args):
    out = io.StringIO()
    with redirect_stdout(out):
        code = cli.main(["-C", str(repo.root), *args])
    return code, out.getvalue()


class NewProjectTests(unittest.TestCase):
    def test_init_writes_core_files_and_both_adapters(self):
        with TempRepo() as repo:
            _init(repo)
            for rel in (
                "AGENTS.md",
                ".clerk/config.toml",
                ".clerk/bin/hook",
                ".agents/skills/engineering-workflow/SKILL.md",
                ".claude/settings.json",
                ".claude/skills/engineering-workflow/SKILL.md",
                "CLAUDE.md",
                ".kiro/hooks/clerk.json",
                ".kiro/steering/engineering-workflow.md",
            ):
                with self.subTest(rel=rel):
                    self.assertTrue((repo.root / rel).exists())
            hook = (repo.root / ".git/hooks/pre-commit").read_text()
            self.assertIn(setup.PRE_COMMIT_LINE, hook)
            self.assertIn(".clerk/local/", (repo.root / ".gitignore").read_text())

    def test_empty_folder_can_be_set_up_with_init_git(self):
        with TempRepo(init_git=False) as repo:
            self.assertEqual(setup.plan(repo.root, ["claude"], None, init_git=False), [])
            _init(repo, ["claude"], init_git=True)
            self.assertTrue((repo.root / ".git").is_dir())
            self.assertTrue((repo.root / ".git/hooks/pre-commit").exists())
            # Planned before `git init` runs, so no repository yet must not skip it.
            gitignore = (repo.root / ".gitignore").read_text()
            self.assertEqual(gitignore, "\n" + setup.GITIGNORE_BLOCK)

    def test_cli_without_git_explains_what_to_do(self):
        with TempRepo(init_git=False) as repo:
            code, out = _cli(repo, "init")
            self.assertEqual(code, 2)
            self.assertIn("--init-git", out)

    def test_dry_run_changes_nothing(self):
        with TempRepo() as repo:
            code, out = _cli(repo, "init", "--dry-run", "--agents", "claude")
            self.assertEqual(code, 0)
            self.assertIn("create  AGENTS.md", out)
            self.assertIn("Dry run", out)
            self.assertFalse((repo.root / "AGENTS.md").exists())

    def test_stack_commands_are_filled_into_agents_md(self):
        with TempRepo() as repo:
            repo.write(
                "package.json", json.dumps({"scripts": {"test": "jest", "lint": "eslint ."}})
            )
            _init(repo, ["claude"])
            text = (repo.root / "AGENTS.md").read_text()
            self.assertIn("`npm test`", text)
            self.assertIn("`npm run lint`", text)

    def test_stack_detection_covers_common_ecosystems(self):
        cases = {
            "go.mod": "go test ./...",
            "Cargo.toml": "cargo test",
            "pom.xml": "mvn test",
        }
        for marker, expected in cases.items():
            with self.subTest(marker=marker), TempRepo() as repo:
                repo.write(marker, "")
                self.assertEqual(stacks.detect(repo.root).test, expected)
        with self.subTest(marker="pyproject.toml"), TempRepo() as repo:
            repo.write("pyproject.toml", "")
            with patch("shutil.which", side_effect=lambda n: n if n == "python3" else None):
                self.assertEqual(stacks.detect(repo.root).test, "python3 -m unittest discover")

    def test_python_test_command_in_agents_md_has_no_absolute_path(self):
        with TempRepo() as repo:
            repo.write("pyproject.toml", "[project]\n")
            _init(repo, ["claude"])
            text = (repo.root / "AGENTS.md").read_text()
            self.assertIn("-m unittest discover", text)
            for line in text.splitlines():
                if "unittest" in line:
                    self.assertNotIn("/", line.split("unittest")[0])

    def test_makefile_targets_take_priority(self):
        with TempRepo() as repo:
            repo.write("go.mod", "")
            repo.write("Makefile", "test:\n\tgo test ./...\nlint:\n\tgolangci-lint run\n")
            commands = stacks.detect(repo.root)
            self.assertEqual((commands.test, commands.lint), ("make test", "make lint"))

    def test_pre_commit_config_detected_as_lint_runner(self):
        with TempRepo() as repo:
            repo.write(".pre-commit-config.yaml", "repos: []\n")
            commands = stacks.detect(repo.root)
            self.assertIsNotNone(commands)
            self.assertIn("run --all-files", commands.lint)

    def test_pre_commit_config_does_not_override_existing_lint(self):
        with TempRepo() as repo:
            repo.write("go.mod", "")
            repo.write(".pre-commit-config.yaml", "repos: []\n")
            commands = stacks.detect(repo.root)
            self.assertEqual(commands.lint, "go vet ./...")


class ExistingProjectTests(unittest.TestCase):
    def test_existing_agents_md_and_claude_md_are_kept_and_extended(self):
        with TempRepo() as repo:
            repo.write("AGENTS.md", "# Our rules\n\nUse tabs.\n")
            repo.write("CLAUDE.md", "Be concise.\n")
            _init(repo, ["claude"])
            _init(repo, ["claude"])  # running twice adds nothing more
            agents_md = (repo.root / "AGENTS.md").read_text()
            self.assertTrue(agents_md.startswith("# Our rules\n\nUse tabs."))
            self.assertEqual(agents_md.count(setup.START), 1)
            claude_md = (repo.root / "CLAUDE.md").read_text()
            self.assertTrue(claude_md.startswith("Be concise."))
            self.assertIn("@AGENTS.md", claude_md)

    def test_gitignore_is_left_alone_only_when_its_own_rules_ignore_the_secrets(self):
        covered = ".clerk/\n.env*\n*.pem\n*.key\n"
        leave = "leave   .gitignore (its own rules already ignore the paths clerk adds)"
        add = "add to  .gitignore (keeps secrets and local state out of git)"
        create = "create  .gitignore (keeps secrets and local state out of git)"
        cases = {  # name: (.gitignore, .git/info/exclude, expected)
            "default deny": ("*\n!/README.md\n", None, leave),
            "covers each path": (covered, None, leave),
            "misses keys": (".clerk/\n.env*\n*.pem\n", None, add),
            "root folder only": ("/.clerk/local/\n/.env\n/.env.*\n/*.pem\n/*.key\n", None, add),
            "re-allows one": (covered + "!.env.probe\n", None, add),
            "none": (None, None, create),
            # Rules outside .gitignore never reach a teammate's clone.
            "only in info/exclude": (None, covered, create),
        }
        for name, (text, exclude, expected) in cases.items():
            with self.subTest(name), TempRepo() as repo:
                if text is not None:
                    repo.write(".gitignore", text)
                if exclude is not None:
                    repo.write(".git/info/exclude", exclude)
                actions = setup.plan(repo.root, [], None, False)
                [action] = [a for a in actions if a.path == ".gitignore"]
                self.assertEqual(action.describe(), expected)

    def test_gitignore_rules_from_a_global_excludes_file_do_not_count(self):
        # Even when that file is itself named .gitignore: it never reaches a teammate.
        with TempRepo() as repo, TempRepo(init_git=False) as home:
            excludes = home.write(".gitignore", ".clerk/\n.env*\n*.pem\n*.key\n")
            repo.git("config", "core.excludesFile", str(excludes))
            [action] = [a for a in setup.plan(repo.root, [], None, False) if a.path == ".gitignore"]
            self.assertEqual(
                action.describe(), "create  .gitignore (keeps secrets and local state out of git)"
            )

    def test_existing_claude_settings_are_kept_and_old_clerk_hooks_replaced(self):
        with TempRepo() as repo:
            old = {"type": "command", "command": "clerk hook pre-tool --agent claude"}
            existing = {
                "model": "x",
                "hooks": {
                    "PreToolUse": [
                        {"matcher": "Bash", "hooks": [{"type": "command", "command": "my-check"}]},
                        {"matcher": "*", "hooks": [old]},
                    ]
                },
            }
            repo.write(".claude/settings.json", json.dumps(existing))
            _init(repo, ["claude"])
            merged = json.loads((repo.root / ".claude/settings.json").read_text())
            self.assertEqual(merged["model"], "x")
            commands = [h["command"] for g in merged["hooks"]["PreToolUse"] for h in g["hooks"]]
            self.assertEqual(commands, ["my-check", adapters.claude_command("pre-tool")])

    def test_existing_plain_git_hook_is_extended(self):
        with TempRepo() as repo:
            hook = repo.write(".git/hooks/pre-commit", "#!/bin/sh\nnpm run lint\n")
            hook.chmod(0o755)  # git ignores a hook that is not executable
            _init(repo, ["claude"])
            hook = (repo.root / ".git/hooks/pre-commit").read_text()
            self.assertIn("npm run lint", hook)
            self.assertIn(setup.PRE_COMMIT_LINE, hook)

    def test_older_clerk_git_hook_is_upgraded(self):
        with TempRepo() as repo:
            old = "#!/bin/sh\n# Installed by clerk-of-works.\nexec clerk check --staged\n"
            repo.write(".git/hooks/pre-commit", old)
            _init(repo, ["claude"])
            hook = (repo.root / ".git/hooks/pre-commit").read_text()
            self.assertIn(setup.PRE_COMMIT_LINE, hook)
            self.assertNotIn("exec clerk", hook)

    def test_husky_is_extended(self):
        with TempRepo() as repo:
            (repo.root / ".husky").mkdir()
            _init(repo, ["claude"])
            self.assertIn(setup.PRE_COMMIT_LINE, (repo.root / ".husky/pre-commit").read_text())

    def test_pre_commit_framework_config_is_left_alone_with_yaml_hint(self):
        with TempRepo() as repo:
            repo.write(".pre-commit-config.yaml", "repos: []\n")
            actions = _init(repo, ["claude"])
            [hint] = [a for a in actions if a.path == ".pre-commit-config.yaml"]
            self.assertEqual(hint.kind, "skip")
            self.assertIn("repo: local", hint.note)
            self.assertIn("clerk-pre-commit", hint.note)
            self.assertIn("under `repos:`", hint.note)
            self.assertIn("default_install_hook_types", hint.note)
            self.assertIn("pre-commit 3.2+", hint.note)
            self.assertIn("pass_filenames: false", hint.note)
            self.assertNotIn('"$1"', hint.note)
            self.assertEqual((repo.root / ".pre-commit-config.yaml").read_text(), "repos: []\n")

    def test_existing_ci_selects_profile_a(self):
        with TempRepo() as repo:
            repo.write(".gitlab-ci.yml", "test: {}\n")
            self.assertEqual(setup.detect_profile(repo.root)[0], "A")

    def test_github_workflow_is_optional(self):
        with TempRepo() as repo:
            _init(repo, [], ci="github")
            self.assertTrue((repo.root / ".github/workflows/clerk.yml").exists())

    def test_next_steps_reassure_existing_projects(self):
        with TempRepo() as repo:
            code, out = _cli(repo, "init", "--agents", "kiro")
            self.assertEqual(code, 0)
            self.assertIn("existing code will not block you", out)


class LauncherAndUninstallTests(unittest.TestCase):
    def test_launcher_lets_work_continue_when_clerk_is_missing(self):
        with TempRepo() as repo:
            _init(repo, ["kiro"])
            sh, env = sh_without_clerk()
            proc = subprocess.run(
                [sh, ".clerk/bin/hook", "pre-tool", "kiro"],
                cwd=repo.root,
                input="{}",
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertIn("not installed", proc.stdout)

    def test_launcher_finds_clerk_in_dot_venv(self):
        with TempRepo() as repo:
            _init(repo, ["kiro"])
            sh, env = sh_without_clerk()
            venv_bin = repo.root / ".venv" / "bin"
            venv_bin.mkdir(parents=True)
            stub = venv_bin / "clerk"
            stub.write_text("#!/bin/sh\necho venv-clerk-found\n")
            stub.chmod(0o755)
            proc = subprocess.run(
                [sh, ".clerk/bin/hook", "pre-commit"],
                cwd=repo.root,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertIn("venv-clerk-found", proc.stdout)
            self.assertNotIn("not installed", proc.stdout)

    def test_launcher_finds_clerk_in_mise_shims(self):
        with TempRepo() as repo:
            _init(repo, ["kiro"])
            sh, env = sh_without_clerk()
            fake_home = repo.root / "fakehome"
            shims = fake_home / ".local/share/mise/shims"
            shims.mkdir(parents=True)
            stub = shims / "clerk"
            stub.write_text("#!/bin/sh\necho mise-clerk-found\n")
            stub.chmod(0o755)
            env["HOME"] = str(fake_home)
            proc = subprocess.run(
                [sh, ".clerk/bin/hook", "pre-commit"],
                cwd=repo.root,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertIn("mise-clerk-found", proc.stdout)
            self.assertNotIn("not installed", proc.stdout)

    def test_launcher_finds_clerk_in_pipx_local_bin(self):
        with TempRepo() as repo:
            _init(repo, ["kiro"])
            sh, env = sh_without_clerk()
            fake_home = repo.root / "fakehome"
            local_bin = fake_home / ".local/bin"
            local_bin.mkdir(parents=True)
            stub = local_bin / "clerk"
            stub.write_text("#!/bin/sh\necho pipx-clerk-found\n")
            stub.chmod(0o755)
            env["HOME"] = str(fake_home)
            proc = subprocess.run(
                [sh, ".clerk/bin/hook", "pre-commit"],
                cwd=repo.root,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertIn("pipx-clerk-found", proc.stdout)
            self.assertNotIn("not installed", proc.stdout)

    def test_agent_hook_finds_clerk_in_dot_venv(self):
        with TempRepo() as repo:
            _init(repo, ["claude"])
            sh, env = sh_without_clerk()
            venv_bin = repo.root / ".venv" / "bin"
            venv_bin.mkdir(parents=True)
            stub = venv_bin / "clerk"
            stub.write_text('#!/bin/sh\necho agent-venv-found "$@"\n')
            stub.chmod(0o755)
            proc = subprocess.run(
                [sh, ".clerk/bin/hook", "pre-tool", "claude"],
                cwd=repo.root,
                input="{}",
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertIn("agent-venv-found", proc.stdout)
            self.assertIn("hook pre-tool --agent claude", proc.stdout)
            self.assertNotIn("not installed", proc.stdout)

    def test_agent_hook_finds_clerk_in_mise_shims(self):
        with TempRepo() as repo:
            _init(repo, ["claude"])
            sh, env = sh_without_clerk()
            fake_home = repo.root / "fakehome"
            shims = fake_home / ".local/share/mise/shims"
            shims.mkdir(parents=True)
            stub = shims / "clerk"
            stub.write_text('#!/bin/sh\necho agent-mise-found "$@"\n')
            stub.chmod(0o755)
            env["HOME"] = str(fake_home)
            proc = subprocess.run(
                [sh, ".clerk/bin/hook", "pre-tool", "claude"],
                cwd=repo.root,
                input="{}",
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertIn("agent-mise-found", proc.stdout)
            self.assertIn("hook pre-tool --agent claude", proc.stdout)
            self.assertNotIn("not installed", proc.stdout)

    def test_agent_hook_finds_clerk_in_pipx_local_bin(self):
        with TempRepo() as repo:
            _init(repo, ["claude"])
            sh, env = sh_without_clerk()
            fake_home = repo.root / "fakehome"
            local_bin = fake_home / ".local/bin"
            local_bin.mkdir(parents=True)
            stub = local_bin / "clerk"
            stub.write_text('#!/bin/sh\necho agent-pipx-found "$@"\n')
            stub.chmod(0o755)
            env["HOME"] = str(fake_home)
            proc = subprocess.run(
                [sh, ".clerk/bin/hook", "pre-tool", "claude"],
                cwd=repo.root,
                input="{}",
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertIn("agent-pipx-found", proc.stdout)
            self.assertIn("hook pre-tool --agent claude", proc.stdout)
            self.assertNotIn("not installed", proc.stdout)

    def test_uninstall_removes_hooks_but_keeps_user_content(self):
        with TempRepo() as repo:
            repo.write(".claude/settings.json", json.dumps({"model": "x"}))
            _init(repo)
            report = setup.uninstall(repo.root)
            settings = json.loads((repo.root / ".claude/settings.json").read_text())
            self.assertEqual(settings, {"model": "x"})
            self.assertFalse((repo.root / ".kiro/hooks/clerk.json").exists())
            self.assertFalse((repo.root / ".git/hooks/pre-commit").exists())
            self.assertTrue((repo.root / "AGENTS.md").exists())
            self.assertIn("kept AGENTS.md", report[-1])

    def test_kiro_hooks_use_the_documented_schema(self):
        config = adapters.kiro_hooks()
        self.assertEqual(config["version"], "v1")
        triggers = {h["trigger"] for h in config["hooks"]}
        self.assertEqual(triggers, {"PreToolUse", "PostToolUse", "Stop"})
        self.assertTrue(all(h["action"]["type"] == "command" for h in config["hooks"]))


class CheckAndExplainTests(unittest.TestCase):
    def test_nothing_staged_gives_a_hint(self):
        with TempRepo() as repo:
            code, out = _cli(repo, "check")
            self.assertEqual(code, 0)
            self.assertIn("nothing staged", out)

    def test_check_reports_file_and_line_counts(self):
        with TempRepo() as repo:
            repo.stage("app.py", "x = 1\ny = 2\n")
            code, out = _cli(repo, "check")
            self.assertEqual(code, 0)
            self.assertIn("1 file,", out)
            self.assertIn("2 added lines", out)

    def test_check_json_includes_counts(self):
        with TempRepo() as repo:
            repo.stage("app.py", "x = 1\n")
            code, out = _cli(repo, "check", "--format", "json")
            self.assertEqual(code, 0)
            doc = json.loads(out)
            self.assertEqual(doc["files_checked"], 1)
            self.assertEqual(doc["lines_checked"], 1)

    def test_empty_worktree_hints_at_base_when_ahead(self):
        with TempRepo() as repo:
            repo.git("checkout", "-b", "feat/x")
            repo.write("app.py", "x = 1\n")
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "feature")
            code, out = _cli(repo, "check", "--worktree")
            self.assertEqual(code, 0)
            self.assertIn("ahead of", out)
            self.assertIn("--base", out)

    def test_empty_worktree_no_commits_ahead(self):
        with TempRepo() as repo:
            code, out = _cli(repo, "check", "--worktree")
            self.assertEqual(code, 0)
            self.assertIn("nothing to check", out)

    def test_empty_worktree_json_includes_counts_and_hint(self):
        with TempRepo() as repo:
            repo.git("checkout", "-b", "feat/x")
            repo.write("app.py", "x = 1\n")
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "feature")
            code, out = _cli(repo, "check", "--worktree", "--format", "json")
            self.assertEqual(code, 0)
            doc = json.loads(out)
            self.assertEqual(doc["files_checked"], 0)
            self.assertEqual(doc["lines_checked"], 0)
            self.assertGreater(doc["commits_ahead"], 0)
            self.assertIn("hint", doc)

    def test_large_audits_are_summarised(self):
        with TempRepo() as repo:
            marker = "# " + "TO" + "DO later\n"
            for i in range(30):
                repo.stage(f"f{i}.py", marker)
            code, out = _cli(repo, "check", "--all")
            self.assertEqual(code, 0)
            self.assertIn("30 findings", out)
            self.assertIn("--full", out)

    def test_explain_teaches_what_why_and_fix(self):
        with TempRepo() as repo:
            _, out = _cli(repo, "explain", "change-size")
            self.assertIn("Why:", out)
            _, listing = _cli(repo, "explain")
            self.assertIn("secrets", listing)


class TaskStateTests(unittest.TestCase):
    def test_start_log_and_status(self):
        with TempRepo() as repo:
            tasks.start(repo.root, "PAY-12", "Refund flow")
            tasks.log(repo.root, "PAY-12", "added refund model; next: API")
            progress = (repo.root / ".clerk/state/PAY-12/progress.md").read_text()
            self.assertIn("next: API", progress)
            lines = tasks.status(repo.root)
            self.assertIn("PAY-12: Refund flow (0/0 features passing)", lines[0])

    def test_status_hints_when_no_features_tracked_but_has_progress(self):
        with TempRepo() as repo:
            tasks.start(repo.root, "T1", "Login")
            tasks.log(repo.root, "T1", "started work on login form")
            lines = tasks.status(repo.root)
            hint_lines = [ln for ln in lines if "hint:" in ln]
            self.assertEqual(len(hint_lines), 1)
            self.assertIn("no features tracked", hint_lines[0])
            self.assertIn("clerk task feature T1 add", hint_lines[0])

    def test_status_no_hint_on_fresh_task(self):
        with TempRepo() as repo:
            tasks.start(repo.root, "T0", "Fresh task")
            lines = tasks.status(repo.root)
            hint_lines = [ln for ln in lines if "hint:" in ln]
            self.assertEqual(len(hint_lines), 0)

    def test_status_no_hint_when_features_exist(self):
        with TempRepo() as repo:
            tasks.start(repo.root, "T2", "Signup")
            tasks.add_feature(repo.root, "T2", "user can register")
            lines = tasks.status(repo.root)
            hint_lines = [ln for ln in lines if "hint:" in ln]
            self.assertEqual(len(hint_lines), 0)

    def test_invalid_or_duplicate_task_ids_are_rejected(self):
        with TempRepo() as repo:
            with self.assertRaises(tasks.TaskError):
                tasks.start(repo.root, "../escape", "x")
            tasks.start(repo.root, "T1", "x")
            with self.assertRaises(tasks.TaskError):
                tasks.start(repo.root, "T1", "x")


if __name__ == "__main__":
    unittest.main()
