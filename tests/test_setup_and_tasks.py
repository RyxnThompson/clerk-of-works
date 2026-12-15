import json
import unittest

from harness import adapters, setup, tasks
from tests.helpers import TempRepo


class InitTests(unittest.TestCase):
    def test_init_writes_core_files_and_both_adapters(self):
        with TempRepo() as repo:
            report = setup.init(repo.root, ["claude", "kiro"], ci=None, force=False)
            self.assertIn("profile B", report[0])
            for rel in (
                "AGENTS.md",
                ".harness/config.toml",
                ".agents/skills/engineering-workflow/SKILL.md",
                ".claude/settings.json",
                ".claude/skills/engineering-workflow/SKILL.md",
                "CLAUDE.md",
                ".kiro/hooks/harness.json",
                ".kiro/steering/engineering-workflow.md",
            ):
                with self.subTest(rel=rel):
                    self.assertTrue((repo.root / rel).exists())
            hook = (repo.root / ".git/hooks/pre-commit").read_text()
            self.assertIn("harness check --staged", hook)
            self.assertIn(".harness/local/", (repo.root / ".gitignore").read_text())

    def test_existing_claude_settings_are_kept(self):
        with TempRepo() as repo:
            existing = {
                "model": "x",
                "hooks": {
                    "PreToolUse": [
                        {"matcher": "Bash", "hooks": [{"type": "command", "command": "my-check"}]}
                    ]
                },
            }
            repo.write(".claude/settings.json", json.dumps(existing))
            setup.init(repo.root, ["claude"], ci=None, force=False)
            setup.init(repo.root, ["claude"], ci=None, force=False)  # idempotent
            merged = json.loads((repo.root / ".claude/settings.json").read_text())
            self.assertEqual(merged["model"], "x")
            commands = [h["command"] for g in merged["hooks"]["PreToolUse"] for h in g["hooks"]]
            self.assertEqual(commands, ["my-check", "harness hook pre-tool --agent claude"])

    def test_existing_ci_selects_profile_a_and_github_workflow_is_optional(self):
        with TempRepo() as repo:
            repo.write(".gitlab-ci.yml", "test: {}\n")
            report = setup.init(repo.root, [], ci="github", force=False)
            self.assertIn("profile A", report[0])
            self.assertTrue((repo.root / ".github/workflows/harness.yml").exists())

    def test_no_git_repository_stops_at_profile_c(self):
        with TempRepo(init_git=False) as repo:
            report = setup.init(repo.root, ["claude"], ci=None, force=False)
            self.assertIn("profile C", report[0])
            self.assertFalse((repo.root / "AGENTS.md").exists())

    def test_kiro_hooks_use_the_documented_schema(self):
        config = adapters.kiro_hooks()
        self.assertEqual(config["version"], "v1")
        triggers = {h["trigger"] for h in config["hooks"]}
        self.assertEqual(triggers, {"PreToolUse", "PostToolUse", "Stop"})
        self.assertTrue(all(h["action"]["type"] == "command" for h in config["hooks"]))


class TaskStateTests(unittest.TestCase):
    def test_start_log_and_status(self):
        with TempRepo() as repo:
            tasks.start(repo.root, "PAY-12", "Refund flow")
            tasks.log(repo.root, "PAY-12", "added refund model; next: API")
            progress = (repo.root / ".harness/state/PAY-12/progress.md").read_text()
            self.assertIn("next: API", progress)
            self.assertEqual(
                tasks.status(repo.root), ["PAY-12: Refund flow (0/0 features passing)"]
            )

    def test_invalid_or_duplicate_task_ids_are_rejected(self):
        with TempRepo() as repo:
            with self.assertRaises(tasks.TaskError):
                tasks.start(repo.root, "../escape", "x")
            tasks.start(repo.root, "T1", "x")
            with self.assertRaises(tasks.TaskError):
                tasks.start(repo.root, "T1", "x")


if __name__ == "__main__":
    unittest.main()
