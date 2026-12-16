import contextlib
import io
import json
import subprocess
import unittest
from pathlib import Path

from clerk_of_works import cli, guards, hooks, tasks, team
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


class UpstreamRemoteTests(unittest.TestCase):
    def test_falls_back_to_origin(self):
        with TempRepo() as repo:
            self.assertEqual(team.upstream_remote(repo.root), "origin")

    def test_reads_upstream_remote_name(self):
        import tempfile

        with TempRepo() as repo, tempfile.TemporaryDirectory() as bare_dir:
            bare = Path(bare_dir) / "upstream.git"
            subprocess.run(["git", "init", "--bare", "-q", str(bare)], check=True)
            repo.git("remote", "add", "upstream", str(bare))
            repo.git("push", "upstream", "main")
            repo.git("checkout", "-q", "-b", "feature")
            repo.git("push", "-u", "upstream", "feature")
            self.assertEqual(team.upstream_remote(repo.root), "upstream")


class ActiveBranchesTests(unittest.TestCase):
    def _branch(self, repo: TempRepo, name: str, rel: str) -> None:
        repo.git("checkout", "-q", "-b", name, "main")
        repo.write(rel, f"{name}\n")
        repo.git("add", rel)
        repo.git("commit", "-q", "-m", name)

    def test_returns_unmerged_branches(self):
        with TempRepo() as repo:
            self._branch(repo, "feature/a", "a.py")
            self._branch(repo, "feature/b", "b.py")
            repo.git("checkout", "-q", "main")
            branches = team.active_branches(repo.root, load(repo.root))
            names = {b.name for b in branches}
            self.assertIn("feature/a", names)
            self.assertIn("feature/b", names)

    def test_excludes_merged_branches(self):
        with TempRepo() as repo:
            self._branch(repo, "merged-one", "m.py")
            repo.git("checkout", "-q", "main")
            repo.git("merge", "-q", "merged-one")
            repo.git("checkout", "-q", "-b", "mine")
            branches = team.active_branches(repo.root, load(repo.root))
            names = {b.name for b in branches}
            self.assertNotIn("merged-one", names)

    def test_excludes_ignored_patterns(self):
        with TempRepo() as repo:
            self._branch(repo, "dependabot/npm/lodash", "d.py")
            self._branch(repo, "renovate/react", "r.py")
            self._branch(repo, "feature/real", "real.py")
            repo.git("checkout", "-q", "main")
            branches = team.active_branches(repo.root, load(repo.root))
            names = {b.name for b in branches}
            self.assertNotIn("dependabot/npm/lodash", names)
            self.assertNotIn("renovate/react", names)
            self.assertIn("feature/real", names)

    def test_detects_task_state(self):
        with TempRepo() as repo:
            _local_worktrees(repo)
            code, _ = _run("-C", str(repo.root), "task", "start", "T1", "First", "--worktree")
            self.assertEqual(code, 0)
            repo.git("checkout", "-q", "main")
            branches = team.active_branches(repo.root, load(repo.root))
            task_branches = [b for b in branches if b.name == "task/T1"]
            self.assertTrue(task_branches)
            self.assertTrue(task_branches[0].has_task_state)


class CommittedScopeTests(unittest.TestCase):
    def test_write_and_read_scope(self):
        with TempRepo() as repo:
            tasks.start(repo.root, "S1", "Scope test")
            tasks.write_scope(repo.root, "S1", ["src/auth/**", "src/api/**"])
            scope = tasks.read_scope(repo.root, "S1")
            self.assertEqual(scope, ["src/auth/**", "src/api/**"])

    def test_read_scope_missing_returns_empty(self):
        with TempRepo() as repo:
            tasks.start(repo.root, "S2", "No scope")
            self.assertEqual(tasks.read_scope(repo.root, "S2"), [])

    def test_read_scope_nonexistent_task_returns_empty(self):
        with TempRepo() as repo:
            self.assertEqual(tasks.read_scope(repo.root, "NOPE"), [])

    def test_set_scope_writes_committed_copy(self):
        with TempRepo() as repo:
            tasks.start(repo.root, "S3", "Guard scope")
            guards.set_scope(repo.root, "S3", ["src/**"])
            scope = tasks.read_scope(repo.root, "S3")
            self.assertEqual(scope, ["src/**"])


class InitialCommitTests(unittest.TestCase):
    def test_worktree_start_makes_initial_commit(self):
        with TempRepo() as repo:
            _local_worktrees(repo)
            code, out = _run("-C", str(repo.root), "task", "start", "IC1", "Init", "--worktree")
            self.assertEqual(code, 0, out)
            self.assertIn("first commit ready to push", out)
            path = team.worktree_path(repo.root, "IC1", load(repo.root))
            log = subprocess.run(
                ["git", "log", "--oneline", "main..HEAD"],
                cwd=path,
                capture_output=True,
                text=True,
            ).stdout
            self.assertIn("start task IC1", log)


if __name__ == "__main__":
    unittest.main()
