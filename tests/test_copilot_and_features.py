import io
import json
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout

from harness import adapters, hooks, setup, tasks
from tests.helpers import FAKE_AWS_KEY, TempRepo, sh_without_harness


def _run(repo, agent, event, payload):
    out, err = io.StringIO(), io.StringIO()
    payload = {"cwd": str(repo.root), **payload}
    with redirect_stdout(out), redirect_stderr(err):
        code = hooks.handle(agent, event, json.dumps(payload), repo.root)
    return code, out.getvalue(), err.getvalue()


def _copilot_write(path, content):
    args = json.dumps({"path": path, "file_text": content})
    return {"sessionId": "c1", "toolName": "create", "toolArgs": args}


class CopilotHookTests(unittest.TestCase):
    def test_denial_is_returned_as_copilot_json(self):
        with TempRepo() as repo:
            code, out, _ = _run(repo, "copilot", "pre-tool", _copilot_write(".env", "A=1"))
            decision = json.loads(out)
            self.assertEqual(code, 0)
            self.assertEqual(decision["permissionDecision"], "deny")
            self.assertIn("forbidden-files", decision["permissionDecisionReason"])

    def test_tool_args_as_a_json_string_are_parsed(self):
        with TempRepo() as repo:
            payload = _copilot_write("app.py", f'K = "{FAKE_AWS_KEY}"')
            _, out, _ = _run(repo, "copilot", "pre-tool", payload)
            self.assertIn("secrets", json.loads(out)["permissionDecisionReason"])
            self.assertNotIn(FAKE_AWS_KEY, out)

    def test_stop_block_uses_decision_block(self):
        with TempRepo() as repo:
            repo.write("app.py", f'K = "{FAKE_AWS_KEY}"\n')
            _, out, _ = _run(repo, "copilot", "stop", {"sessionId": "c1"})
            self.assertEqual(json.loads(out)["decision"], "block")

    def test_allowed_calls_print_nothing(self):
        with TempRepo() as repo:
            self.assertEqual(
                _run(repo, "copilot", "pre-tool", _copilot_write("src/a.py", "x = 1")),
                (0, "", ""),
            )


class CrossToolDuplicateTests(unittest.TestCase):
    def test_same_call_through_two_configs_is_counted_once(self):
        with TempRepo() as repo:
            claude = {"session_id": "s", "tool_name": "Bash", "tool_input": {"command": "ls"}}
            copilot = {"session_id": "s", "tool_name": "bash", "tool_input": {"command": "ls"}}
            for _ in range(2):
                self.assertEqual(_run(repo, "claude", "pre-tool", claude)[0], 0)
                self.assertEqual(_run(repo, "copilot", "pre-tool", copilot)[0], 0)
            # Two real calls so far; the third real call trips the loop guard.
            self.assertEqual(_run(repo, "claude", "pre-tool", claude)[0], 2)

    def test_duplicate_delivery_repeats_a_block(self):
        with TempRepo() as repo:
            claude = {
                "session_id": "s",
                "tool_name": "Write",
                "tool_input": {"file_path": ".env", "content": "A=1"},
            }
            self.assertEqual(_run(repo, "claude", "pre-tool", claude)[0], 2)
            copilot = {**claude, "tool_name": "write"}
            _, out, _ = _run(repo, "copilot", "pre-tool", copilot)
            self.assertEqual(json.loads(out)["permissionDecision"], "deny")


class CopilotSetupTests(unittest.TestCase):
    def test_init_writes_copilot_hooks_and_skill(self):
        with TempRepo() as repo:
            setup.apply(repo.root, setup.plan(repo.root, ["copilot"], None, False))
            config = json.loads((repo.root / adapters.COPILOT_HOOKS_PATH).read_text())
            self.assertEqual(config["version"], 1)
            self.assertEqual(set(config["hooks"]), {"preToolUse", "postToolUse", "agentStop"})
            self.assertTrue((repo.root / ".github/skills/engineering-workflow/SKILL.md").exists())
            setup.uninstall(repo.root)
            self.assertFalse((repo.root / adapters.COPILOT_HOOKS_PATH).exists())

    def test_claude_hooks_still_run_when_claude_project_dir_is_unset(self):
        with TempRepo() as repo:
            setup.apply(repo.root, setup.plan(repo.root, ["claude"], None, False))
            command = adapters.claude_command("pre-tool")
            sh, env = sh_without_harness()
            proc = subprocess.run(
                [sh, "-c", command],
                cwd=repo.root,
                input="{}",
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(proc.returncode, 0)

    def test_launcher_gives_copilot_valid_json_when_harness_is_missing(self):
        with TempRepo() as repo:
            setup.apply(repo.root, setup.plan(repo.root, ["copilot"], None, False))
            sh, env = sh_without_harness()
            proc = subprocess.run(
                [sh, ".harness/bin/hook", "pre-tool", "copilot"],
                cwd=repo.root,
                input="{}",
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual((proc.returncode, json.loads(proc.stdout)), (0, {}))


class FeatureTests(unittest.TestCase):
    def test_add_mark_and_list_features(self):
        with TempRepo() as repo:
            tasks.start(repo.root, "T1", "Refunds")
            self.assertEqual(tasks.add_feature(repo.root, "T1", "refund model"), 1)
            self.assertEqual(tasks.add_feature(repo.root, "T1", "refund API"), 2)
            tasks.set_passing(repo.root, "T1", 1)
            self.assertEqual(
                tasks.list_features(repo.root, "T1"),
                ["[x] 1. refund model", "[ ] 2. refund API"],
            )
            self.assertEqual(tasks.status(repo.root), ["T1: Refunds (1/2 features passing)"])
            with self.assertRaises(tasks.TaskError):
                tasks.set_passing(repo.root, "T1", 9)


if __name__ == "__main__":
    unittest.main()
