import contextlib
import io
import unittest
from pathlib import Path
from unittest import mock

from harness import cli, hooks, team
from harness.config import load
from tests.helpers import TempRepo


def _run(repo: TempRepo | Path, *argv: str, stdin: str = "") -> tuple[int, str, str]:
    root = repo if isinstance(repo, Path) else repo.root
    out, err = io.StringIO(), io.StringIO()
    with (
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(err),
        mock.patch("sys.stdin", io.StringIO(stdin)),
    ):
        code = cli.main(["-C", str(root), *argv])
    return code, out.getvalue(), err.getvalue()


def _feature_branch(repo: TempRepo, name: str = "feature", rel: str = "app.py") -> None:
    repo.git("checkout", "-q", "-b", name, "main")
    repo.write(rel, f"# {name}\n")
    repo.git("add", rel)
    repo.git("commit", "-q", "-m", name)


class BranchCommandTests(unittest.TestCase):
    def test_overlap_reports_all_clear_and_clashes(self):
        with TempRepo() as repo:
            _feature_branch(repo, "mine")
            self.assertEqual(
                _run(repo, "overlap")[:2], (0, "harness: no other branch changes the same files\n")
            )
            _feature_branch(repo, "theirs")
            repo.git("checkout", "-q", "mine")
            code, out, _ = _run(repo, "overlap")
            self.assertEqual(code, 0)
            self.assertIn("theirs", out)

    def test_merge_check_passes_a_clean_branch(self):
        with TempRepo() as repo:
            repo.write(".harness/config.toml", '[team]\ngate_commands = ["git status"]\n')
            _feature_branch(repo)
            code, out, _ = _run(repo, "merge-check")
            self.assertEqual((code, out), (0, "harness: merges cleanly and passes once merged\n"))

    def test_mutate_with_nothing_to_mutate(self):
        with TempRepo() as repo:
            repo.write(".harness/config.toml", '[mutation]\ntest_command = "git status"\n')
            _feature_branch(repo, rel="notes.md")
            code, out, _ = _run(repo, "mutate")
            self.assertEqual((code, out), (0, "harness: nothing to mutate in the changed code\n"))

    def test_deps_with_no_new_dependencies_needs_no_network(self):
        with TempRepo() as repo:
            code, out, _ = _run(repo, "deps", "--worktree")
            self.assertEqual((code, out), (0, "harness: 0 new dependencies checked, all found\n"))

    def test_unknown_base_is_one_line_exit_2(self):
        with TempRepo() as repo:
            code, out, err = _run(repo, "overlap", "--base", "no-such-branch")
            self.assertEqual((code, out), (2, ""))
            self.assertEqual(err.count("\n"), 1)
            self.assertIn("no-such-branch", err)


class TeamCommandTests(unittest.TestCase):
    def test_decide_and_approve(self):
        with TempRepo() as repo:
            code, out, _ = _run(repo, "decide", "Use REST", "--task", "T1")
            self.assertEqual(code, 0)
            self.assertIn("(T1): Use REST", out)
            self.assertEqual(_run(repo, "decide", "  ")[0], 2)
            self.assertEqual(_run(repo, "approve")[1], "harness: no approvals\n")

    def test_task_lifecycle_with_worktree_and_features(self):
        with TempRepo() as repo:
            repo.write(".harness/config.toml", '[team]\nworktree_root = ".worktrees"\n')
            self.assertEqual(_run(repo, "task", "start", "T1", "Refunds", "--worktree")[0], 0)
            # Task state lives on the task's own branch, in its worktree.
            self.assertEqual(_run(repo, "task", "feature", "T1", "list")[0], 2)
            task = team.worktree_path(repo.root, "T1", load(repo.root))
            self.assertEqual(_run(task, "task", "feature", "T1", "add", "refund API")[0], 0)
            self.assertEqual(_run(task, "task", "feature", "T1", "done", "1")[0], 0)
            self.assertIn("refund API", _run(task, "task", "feature", "T1", "list")[1])
            self.assertEqual(_run(task, "task", "feature", "T1", "done", "x")[0], 2)
            self.assertEqual(_run(repo, "task", "finish", "T1")[0], 2)  # uncommitted task state
            code, out, _ = _run(repo, "task", "finish", "T1", "--force")
            self.assertEqual(code, 0)
            self.assertIn("branch task/T1 kept", out)

    def test_pre_push_warns_about_unknown_steps(self):
        with TempRepo() as repo:
            repo.write(".harness/config.toml", '[team]\npre_push = ["lint-everything"]\n')
            code, _, err = _run(repo, "pre-push")
            self.assertEqual(code, 0)
            self.assertIn("unknown pre_push step 'lint-everything'", err)


class HookFailsOpenTests(unittest.TestCase):
    def test_unexpected_error_allows_the_call(self):
        with (
            TempRepo() as repo,
            mock.patch.object(hooks, "handle", side_effect=RuntimeError("boom")),
        ):
            for agent, expected_out in (("claude", ""), ("copilot", "{}\n")):
                code, out, err = _run(repo, "hook", "pre-tool", "--agent", agent, stdin="{}")
                self.assertEqual((code, out), (0, expected_out))
                self.assertIn("hook error (RuntimeError: boom)", err)


if __name__ == "__main__":
    unittest.main()
