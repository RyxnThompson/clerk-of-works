import contextlib
import io
import json
import unittest
from pathlib import Path

from clerk_of_works import cli, hooks, team
from clerk_of_works.checks import files
from clerk_of_works.config import load
from clerk_of_works.tasks import TaskError
from tests.helpers import TempRepo


def _run(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = cli.main(list(argv))
    return code, out.getvalue()


def _pre_tool(root: Path, payload: dict) -> hooks.Result:
    config = load(root)
    event = hooks.normalise("claude", payload)
    return hooks.on_pre_tool(event, config, hooks.SessionState(root / "state.json"))


def _local_worktrees(repo: TempRepo) -> None:
    """Keep test worktrees inside the temp folder so they are cleaned up."""
    repo.write(".clerk/config.toml", '[team]\nworktree_root = ".worktrees"\n')


class WorktreeTests(unittest.TestCase):
    def test_start_creates_worktree_slot_and_state(self):
        with TempRepo() as repo:
            _local_worktrees(repo)
            code, out = _run("-C", str(repo.root), "task", "start", "T1", "First", "--worktree")
            self.assertEqual(code, 0, out)
            path = team.worktree_path(repo.root, "T1", load(repo.root))
            self.assertTrue((path / ".clerk/state/T1/progress.md").exists())
            env = (path / team.ENV_FILE).read_text()
            self.assertIn("CLERK_SLOT=1", env)
            self.assertIn("CLERK_PORT=3010", env)
            self.assertIn("task/T1", repo.git("branch"))

    def test_slots_are_unique_and_reused_after_finish(self):
        with TempRepo() as repo:
            _local_worktrees(repo)
            config = load(repo.root)
            _, one = team.create(repo.root, "A", config)
            _, two = team.create(repo.root, "B", config)
            self.assertEqual((one, two), (1, 2))
            team.finish(repo.root, "A")
            _, again = team.create(repo.root, "C", config)
            self.assertEqual(again, 1)

    def test_finish_refuses_uncommitted_work(self):
        with TempRepo() as repo:
            _local_worktrees(repo)
            path, _ = team.create(repo.root, "A", load(repo.root))
            (path / "new.txt").write_text("work\n")
            with self.assertRaises(TaskError):
                team.finish(repo.root, "A")
            team.finish(repo.root, "A", force=True)
            self.assertFalse(path.exists())

    def test_finish_without_worktree_suggests_alternative(self):
        with TempRepo() as repo:
            _local_worktrees(repo)
            with self.assertRaises(TaskError) as ctx:
                team.finish(repo.root, "NOWORK")
            msg = str(ctx.exception)
            self.assertIn("clerk task log", msg)
            self.assertIn("--worktree", msg)

    def test_rejects_bad_task_id_before_touching_git(self):
        with TempRepo() as repo:
            with self.assertRaises(TaskError):
                team.create(repo.root, "../escape", load(repo.root))
            self.assertNotIn("escape", repo.git("branch"))


class OverlapTests(unittest.TestCase):
    def _branch(self, repo: TempRepo, name: str, rel: str) -> None:
        repo.git("checkout", "-q", "-b", name, "main")
        repo.write(rel, f"{name}\n")
        repo.git("add", rel)
        repo.git("commit", "-q", "-m", name)

    def test_warns_when_another_branch_touches_same_file(self):
        with TempRepo() as repo:
            self._branch(repo, "theirs", "app.py")
            self._branch(repo, "mine", "app.py")
            findings = team.overlap(repo.root, load(repo.root))
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0].rule, "overlap")
            self.assertIn("theirs", findings[0].message)

    def test_ignores_merged_and_unrelated_branches(self):
        with TempRepo() as repo:
            self._branch(repo, "other", "other.py")
            self._branch(repo, "mine", "app.py")
            self.assertEqual(team.overlap(repo.root, load(repo.root)), [])

    def test_counts_uncommitted_changes(self):
        with TempRepo() as repo:
            self._branch(repo, "theirs", "README.md")
            repo.git("checkout", "-q", "main")
            repo.git("checkout", "-q", "-b", "mine")
            repo.write("README.md", "# changed\n")
            self.assertEqual(len(team.overlap(repo.root, load(repo.root))), 1)


class SharedCoreTests(unittest.TestCase):
    def test_blocks_agent_edit_until_a_person_approves(self):
        with TempRepo() as repo:
            payload = {
                "tool_name": "Write",
                "tool_input": {"file_path": "db/migrations/001.sql", "content": "select 1;\n"},
            }
            self.assertIn("shared-core", _pre_tool(repo.root, payload).block_reason)
            files.set_approval(repo.root, "db/migrations/**")
            self.assertEqual(_pre_tool(repo.root, payload).block_reason, "")

    def test_blocks_lockfile_writes(self):
        with TempRepo() as repo:
            payload = {
                "tool_name": "Write",
                "tool_input": {"file_path": "package-lock.json", "content": "{}\n"},
            }
            self.assertIn("lockfile-edit", _pre_tool(repo.root, payload).block_reason)

    def test_agent_cannot_approve_itself(self):
        with TempRepo() as repo:
            for command in (
                "clerk approve db/migrations/**",
                "echo '[]' > .clerk/local/approvals.json",
            ):
                payload = {"tool_name": "Bash", "tool_input": {"command": command}}
                self.assertTrue(_pre_tool(repo.root, payload).block_reason, command)

    def test_can_be_switched_off(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", '[checks]\nshared-core = "off"\n')
            payload = {
                "tool_name": "Write",
                "tool_input": {"file_path": "api/openapi.yaml", "content": "x: 1\n"},
            }
            self.assertEqual(_pre_tool(repo.root, payload).block_reason, "")

    def test_approve_command_lists_and_revokes(self):
        with TempRepo() as repo:
            _run("-C", str(repo.root), "approve", "schema.graphql")
            self.assertEqual(files.approvals(repo.root), ["schema.graphql"])
            _run("-C", str(repo.root), "approve", "schema.graphql", "--revoke")
            data = json.loads((repo.root / files.APPROVALS).read_text())
            self.assertEqual(data, [])


if __name__ == "__main__":
    unittest.main()
