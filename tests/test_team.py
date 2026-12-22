import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from clerk_of_works import cli, guards, hooks, tasks, team
from clerk_of_works.checks import files
from clerk_of_works.config import load
from clerk_of_works.tasks import TaskError
from tests.helpers import SH, TeamRepos, TempRepo


def _run(*argv: str, stdin: str | None = None) -> tuple[int, str]:
    """``stdin`` replaces the runner's own, which a command that reads it would wait on."""
    out = io.StringIO()
    given = sys.stdin if stdin is None else io.StringIO(stdin)
    patched = unittest.mock.patch.object(sys, "stdin", given)
    with patched, contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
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

    def test_finish_without_worktree_clears_scope(self):
        with TempRepo() as repo:
            _local_worktrees(repo)
            tasks.start(repo.root, "NOWORK", "test")
            guards.set_scope(repo.root, "NOWORK", ["src/**"])
            task_id, _scope = guards.active_scope(repo.root)
            self.assertEqual(task_id, "NOWORK")
            path, cleared = team.finish(repo.root, "NOWORK")
            self.assertIsNone(path)
            self.assertTrue(cleared)
            task_id, _scope = guards.active_scope(repo.root)
            self.assertEqual(task_id, "")

    def test_finish_unknown_task_raises(self):
        with TempRepo() as repo:
            _local_worktrees(repo)
            with self.assertRaises(TaskError):
                team.finish(repo.root, "TYPO-123")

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


class CapOrderingTests(unittest.TestCase):
    def test_cap_keeps_newest_branches(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", "[team]\nmax_conflict_branches = 2\n")
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "config")
            for name in ("oldest", "middle", "newest"):
                repo.git("checkout", "-q", "-b", name, "main")
                repo.write(f"{name}.py", f"{name}\n")
                repo.git("add", ".")
                repo.git("commit", "-q", "-m", name)
            repo.git("checkout", "-q", "newest")
            view = team.team_view(repo.root, load(repo.root))
            names = [b.name for b in view.branches]
            self.assertIn("newest", names)
            self.assertLessEqual(len(names), 2)
            self.assertNotIn("oldest", names)


class NewerRemoteCopyTests(unittest.TestCase):
    def test_newer_remote_copy_wins_over_stale_local(self):
        with TeamRepos() as repos:
            repos.alice.git("checkout", "-q", "-b", "feat/x", "main")
            repos.alice.write("x.py", "old\n")
            repos.alice.git("add", "x.py")
            repos.alice.git("commit", "-q", "-m", "old local")
            repos.alice.git("push", "-q", "origin", "feat/x")
            repos.bob.git("fetch", "-q")
            repos.bob.git("checkout", "-q", "-b", "feat/x", "origin/feat/x")
            repos.bob.write("x.py", "newer from bob\n")
            repos.bob.git("add", "x.py")
            repos.bob.git("commit", "-q", "-m", "newer remote")
            repos.bob.git("push", "-q", "origin", "feat/x")
            repos.alice.git("fetch", "-q")
            repos.alice.git("checkout", "-q", "main")
            branches = team.active_branches(repos.alice.root, load(repos.alice.root))
            feat = [b for b in branches if b.name == "feat/x"]
            self.assertEqual(len(feat), 1)
            self.assertTrue(feat[0].ref.startswith("origin/"))


class SquashMergedBranchTests(unittest.TestCase):
    """Squash merges leave branches git does not count as merged."""

    def test_local_branch_with_deleted_upstream_is_not_active(self):
        with TeamRepos() as repos:
            alice = repos.alice
            alice.git("checkout", "-q", "-b", "old-work", "origin/main")
            alice.write("a.py", "old\n")
            alice.git("add", ".")
            alice.git("commit", "-q", "-m", "old work")
            alice.git("push", "-q", "-u", "origin", "old-work")
            alice.git("push", "-q", "origin", "--delete", "old-work")
            alice.git("fetch", "-q", "--prune")
            alice.git("checkout", "-q", "main")
            names = {b.name for b in team.active_branches(alice.root, load(alice.root))}
            self.assertNotIn("old-work", names)

    def test_branch_squash_merged_into_base_is_not_active(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "old-work", "main")
            repo.write("a.py", "old\n")
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "old work")
            repo.git("checkout", "-q", "main")
            repo.git("merge", "-q", "--squash", "old-work")
            repo.git("commit", "-q", "-m", "old work (squashed)")
            names = {b.name for b in team.active_branches(repo.root, load(repo.root))}
            self.assertNotIn("old-work", names)

    def test_unmerged_branch_with_live_upstream_stays_active(self):
        with TeamRepos() as repos:
            repos.bob_pushes("feature/live", {"b.py": "live\n"})
            alice = repos.alice
            alice.git("checkout", "-q", "-b", "feature/mine", "origin/feature/live")
            alice.git("checkout", "-q", "main")
            names = {b.name for b in team.active_branches(alice.root, load(alice.root))}
            self.assertIn("feature/live", names)


class OrphanBranchTests(unittest.TestCase):
    def test_orphan_branch_excluded_from_active_branches(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "--orphan", "gh-pages")
            repo.write("index.html", "<h1>docs</h1>\n")
            repo.git("add", "index.html")
            repo.git("commit", "-q", "-m", "pages")
            repo.git("checkout", "-q", "main")
            branches = team.active_branches(repo.root, load(repo.root))
            names = {b.name for b in branches}
            self.assertNotIn("gh-pages", names)

    def test_orphan_branch_does_not_appear_in_brief(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "--orphan", "gh-pages")
            repo.write("index.html", "<h1>docs</h1>\n")
            repo.git("add", "index.html")
            repo.git("commit", "-q", "-m", "pages")
            repo.git("checkout", "-q", "main")
            text = team.brief(repo.root, load(repo.root))
            self.assertEqual(text, "")


class PairwiseConflictTests(unittest.TestCase):
    def _branch(self, repo: TempRepo, name: str, rel: str, content: str = "") -> None:
        repo.git("checkout", "-q", "-b", name, "main")
        repo.write(rel, content or f"{name}\n")
        repo.git("add", rel)
        repo.git("commit", "-q", "-m", name)

    def test_detects_conflicting_branches(self):
        with TempRepo() as repo:
            self._branch(repo, "branch-a", "shared.py", "from a\n")
            repo.git("checkout", "-q", "main")
            self._branch(repo, "branch-b", "shared.py", "from b\n")
            view = team.team_view(repo.root, load(repo.root))
            findings = team.pairwise_conflicts(view)
            self.assertTrue(findings)
            self.assertEqual(findings[0].rule, "conflict")
            self.assertIn("shared.py", findings[0].message)

    def test_no_conflict_when_branches_touch_different_files(self):
        with TempRepo() as repo:
            self._branch(repo, "branch-a", "a.py")
            repo.git("checkout", "-q", "main")
            self._branch(repo, "branch-b", "b.py")
            view = team.team_view(repo.root, load(repo.root))
            findings = team.pairwise_conflicts(view)
            self.assertEqual(findings, [])

    def test_current_only_checks_pairs_with_current_branch(self):
        with TempRepo() as repo:
            self._branch(repo, "branch-a", "shared.py", "from a\n")
            repo.git("checkout", "-q", "main")
            self._branch(repo, "branch-b", "shared.py", "from b\n")
            repo.git("checkout", "-q", "main")
            repo.git("checkout", "-q", "-b", "unrelated")
            repo.write("other.py", "x\n")
            repo.git("add", "other.py")
            repo.git("commit", "-q", "-m", "unrelated")
            view = team.team_view(repo.root, load(repo.root))
            findings = team.pairwise_conflicts(view, current_only=True)
            self.assertEqual(findings, [])

    def test_respects_max_conflict_branches(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", "[team]\nmax_conflict_branches = 1\n")
            self._branch(repo, "a", "shared.py", "a\n")
            repo.git("checkout", "-q", "main")
            self._branch(repo, "b", "shared.py", "b\n")
            repo.git("checkout", "-q", "main")
            self._branch(repo, "c", "shared.py", "c\n")
            view = team.team_view(repo.root, load(repo.root))
            findings = team.pairwise_conflicts(view)
            self.assertLessEqual(len(findings), 1)

    def test_conflict_suppressed_when_current_branch_does_not_touch_file(self):
        """Issue #71: don't blame the current branch for conflicts it didn't cause."""
        with TempRepo() as repo:
            # old-work diverges from main on CHANGELOG.md
            self._branch(repo, "old-work", "CHANGELOG.md", "old release notes\n")
            # main moves on, also editing CHANGELOG.md
            repo.git("checkout", "-q", "main")
            repo.write("CHANGELOG.md", "new main changelog\n")
            repo.git("add", "CHANGELOG.md")
            repo.git("commit", "-q", "-m", "update changelog on main")
            # my-feature branches from current main, edits only src/a.py
            repo.git("checkout", "-q", "-b", "my-feature", "main")
            repo.write("src/a.py", "feature code\n")
            repo.git("add", "src/a.py")
            repo.git("commit", "-q", "-m", "my feature")

            view = team.team_view(repo.root, load(repo.root))
            findings = team.pairwise_conflicts(view, current_only=True)
            self.assertEqual(findings, [])

    def test_conflict_reported_when_current_branch_touches_conflicting_file(self):
        """Counterpart to #71: when current branch DOES touch the file, report it."""
        with TempRepo() as repo:
            self._branch(repo, "old-work", "CHANGELOG.md", "old release notes\n")
            repo.git("checkout", "-q", "main")
            repo.write("CHANGELOG.md", "new main changelog\n")
            repo.git("add", "CHANGELOG.md")
            repo.git("commit", "-q", "-m", "update changelog on main")
            # this time, my-feature also edits CHANGELOG.md
            repo.git("checkout", "-q", "-b", "my-feature", "main")
            repo.write("CHANGELOG.md", "my changelog entry\n")
            repo.git("add", "CHANGELOG.md")
            repo.git("commit", "-q", "-m", "my feature with changelog")

            view = team.team_view(repo.root, load(repo.root))
            findings = team.pairwise_conflicts(view, current_only=True)
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0].rule, "conflict")
            self.assertIn("CHANGELOG.md", findings[0].message)

    def test_conflict_filter_works_without_merge_tree(self):
        """Issue #71 fix also applies to the file-overlap fallback path."""
        with TempRepo() as repo:
            self._branch(repo, "old-work", "CHANGELOG.md", "old release notes\n")
            repo.git("checkout", "-q", "main")
            repo.write("CHANGELOG.md", "new main changelog\n")
            repo.git("add", "CHANGELOG.md")
            repo.git("commit", "-q", "-m", "update changelog on main")
            repo.git("checkout", "-q", "-b", "my-feature", "main")
            repo.write("src/a.py", "feature code\n")
            repo.git("add", "src/a.py")
            repo.git("commit", "-q", "-m", "my feature")

            view = team.team_view(repo.root, load(repo.root))
            with unittest.mock.patch.object(team, "_has_merge_tree", return_value=False):
                findings = team.pairwise_conflicts(view, current_only=True)
            self.assertEqual(findings, [])


class MergeResultTests(unittest.TestCase):
    def test_clean_merge_returns_ok_with_no_files(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "a", "main")
            repo.write("a.py", "a\n")
            repo.git("add", "a.py")
            repo.git("commit", "-q", "-m", "a")
            repo.git("checkout", "-q", "main")
            repo.git("checkout", "-q", "-b", "b")
            repo.write("b.py", "b\n")
            repo.git("add", "b.py")
            repo.git("commit", "-q", "-m", "b")
            result = team.merge_tree(repo.root, "a", "b")
            self.assertTrue(result.ok)
            self.assertEqual(result.files, ())

    def test_conflict_returns_ok_with_file_list(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "a", "main")
            repo.write("shared.py", "from a\n")
            repo.git("add", "shared.py")
            repo.git("commit", "-q", "-m", "a")
            repo.git("checkout", "-q", "main")
            repo.git("checkout", "-q", "-b", "b")
            repo.write("shared.py", "from b\n")
            repo.git("add", "shared.py")
            repo.git("commit", "-q", "-m", "b")
            result = team.merge_tree(repo.root, "a", "b")
            self.assertTrue(result.ok)
            self.assertIn("shared.py", result.files)

    def test_bad_ref_returns_not_ok(self):
        with TempRepo() as repo:
            result = team.merge_tree(repo.root, "HEAD", "nonexistent-ref")
            self.assertFalse(result.ok)


class RemoteBranchTests(unittest.TestCase):
    def test_remote_only_branch_appears_in_active_branches(self):
        with TeamRepos() as repos:
            repos.bob_pushes("feat/remote-only", {"r.py": "remote\n"})
            branches = team.active_branches(repos.alice.root, load(repos.alice.root))
            names = [b.name for b in branches]
            self.assertIn("feat/remote-only", names)

    def test_conflict_detected_between_local_and_remote_branch(self):
        with TeamRepos() as repos:
            repos.bob_pushes("feat/bob", {"shared.py": "bob\n"})
            repos.alice.git("checkout", "-q", "-b", "feat/alice", "main")
            repos.alice.write("shared.py", "alice\n")
            repos.alice.git("add", "shared.py")
            repos.alice.git("commit", "-q", "-m", "alice")
            view = team.team_view(repos.alice.root, load(repos.alice.root))
            findings = team.pairwise_conflicts(view)
            self.assertTrue(findings)
            self.assertIn("shared.py", findings[0].message)


class ConflictUncheckedTests(unittest.TestCase):
    def test_bad_ref_produces_conflict_unchecked_finding(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "good", "main")
            repo.write("a.py", "a\n")
            repo.git("add", "a.py")
            repo.git("commit", "-q", "-m", "good")
            repo.git("checkout", "-q", "main")
            view = team.team_view(repo.root, load(repo.root))
            bad = team.BranchInfo("bad-ref", "nonexistent", "", view.branches[0].commit_time)
            view.branches.append(bad)
            findings = team.pairwise_conflicts(view)
            unchecked = [f for f in findings if f.rule == "conflict-unchecked"]
            self.assertTrue(unchecked)
            self.assertIn("could not compare", unchecked[0].message)

    def test_conflict_unchecked_has_configurable_severity(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", '[checks]\nconflict-unchecked = "off"\n')
            config = load(repo.root)
            self.assertEqual(config.severity("conflict-unchecked"), "off")


class ResolveBaseTests(unittest.TestCase):
    def test_resolve_base_uses_upstream_remote(self):
        with TeamRepos() as repos:
            repos.alice.git("remote", "rename", "origin", "upstream")
            repos.alice.git("checkout", "-q", "-b", "feat/x", "upstream/main")
            repos.alice.git("push", "-q", "-u", "upstream", "feat/x")
            base = team.resolve_base(repos.alice.root, None, load(repos.alice.root))
            self.assertIn("main", base)
            self.assertTrue(base.startswith("upstream/"))


class SharedCoreChangeTests(unittest.TestCase):
    def _branch(self, repo: TempRepo, name: str, rel: str) -> None:
        repo.git("checkout", "-q", "-b", name, "main")
        repo.write(rel, f"{name}\n")
        repo.git("add", rel)
        repo.git("commit", "-q", "-m", name)

    def test_warns_when_active_branch_changes_shared_core(self):
        with TempRepo() as repo:
            self._branch(repo, "proto-change", "api/types.proto")
            repo.git("checkout", "-q", "main")
            repo.git("checkout", "-q", "-b", "mine")
            repo.write("app.py", "code\n")
            repo.git("add", "app.py")
            repo.git("commit", "-q", "-m", "mine")
            view = team.team_view(repo.root, load(repo.root))
            findings = team.shared_core_warnings(view)
            self.assertTrue(findings)
            self.assertEqual(findings[0].rule, "shared-core-change")
            self.assertIn("proto-change", findings[0].message)

    def test_no_warning_when_no_shared_core_changed(self):
        with TempRepo() as repo:
            self._branch(repo, "other", "app.py")
            repo.git("checkout", "-q", "main")
            repo.git("checkout", "-q", "-b", "mine")
            view = team.team_view(repo.root, load(repo.root))
            findings = team.shared_core_warnings(view)
            self.assertEqual(findings, [])

    def test_for_push_skips_old_core_change_when_current_does_not_touch_core(self):
        with TeamRepos() as repos:
            repos.bob_pushes("proto-change", {"api/types.proto": "bob\n"})
            repos.alice.git("checkout", "-q", "-b", "mine", "main")
            repos.alice.write("app.py", "code\n")
            repos.alice.git("add", "app.py")
            repos.alice.git("commit", "-q", "-m", "mine")
            repos.alice.git("push", "-q", "-u", "origin", "mine")
            repos.alice.git("fetch", "-q")
            view = team.team_view(repos.alice.root, load(repos.alice.root))
            findings_all = team.shared_core_warnings(view)
            self.assertTrue(findings_all)
            findings_push = team.shared_core_warnings(view, for_push=True)
            self.assertEqual(findings_push, [])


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


class DashboardTests(unittest.TestCase):
    def _branch(self, repo: TempRepo, name: str, rel: str, content: str = "") -> None:
        repo.git("checkout", "-q", "-b", name, "main")
        repo.write(rel, content or f"{name}\n")
        repo.git("add", rel)
        repo.git("commit", "-q", "-m", name)

    def test_dashboard_returns_text_with_branches(self):
        with TempRepo() as repo:
            self._branch(repo, "feat/a", "a.py")
            repo.git("checkout", "-q", "main")
            self._branch(repo, "feat/b", "b.py")
            repo.git("checkout", "-q", "main")
            text = team.dashboard(repo.root, load(repo.root))
            self.assertIn("active branch", text)
            self.assertIn("feat/a", text)

    def test_dashboard_no_branches_says_so(self):
        with TempRepo() as repo:
            text = team.dashboard(repo.root, load(repo.root))
            self.assertIn("no active branches", text.lower())

    def test_dashboard_shows_conflicts(self):
        with TempRepo() as repo:
            self._branch(repo, "branch-a", "shared.py", "from a\n")
            repo.git("checkout", "-q", "main")
            self._branch(repo, "branch-b", "shared.py", "from b\n")
            text = team.dashboard(repo.root, load(repo.root))
            self.assertIn("conflict", text.lower())

    def test_dashboard_json_returns_dict(self):
        with TempRepo() as repo:
            self._branch(repo, "feat/x", "x.py")
            repo.git("checkout", "-q", "main")
            data = team.dashboard_json(repo.root, load(repo.root))
            self.assertIsInstance(data, dict)
            self.assertIn("branches", data)
            self.assertIn("conflicts", data)


class TeamStatusCliTests(unittest.TestCase):
    def test_team_status_runs(self):
        with TempRepo() as repo:
            code, out = _run("-C", str(repo.root), "team", "status")
            self.assertEqual(code, 0)
            self.assertIn("active branch", out.lower())

    def test_fetch_prunes_deleted_remote_branches(self):
        with TeamRepos() as repos:
            repos.bob_pushes("feat/x", {"x.py": "code\n"})
            branches_before = team.active_branches(repos.alice.root, load(repos.alice.root))
            self.assertTrue(any("feat/x" in b.name for b in branches_before))
            repos.bob.git("push", "-q", "origin", "--delete", "feat/x")
            _run("-C", str(repos.alice.root), "team", "status", "--fetch")
            branches_after = team.active_branches(repos.alice.root, load(repos.alice.root))
            self.assertFalse(any("feat/x" in b.name for b in branches_after))


class ScopeOverlapTests(unittest.TestCase):
    def test_warns_on_overlapping_scope(self):
        with TempRepo() as repo:
            repo.write("src/auth/login.py", "code\n")
            repo.write("src/api/v1.py", "code\n")
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "files")
            repo.git("checkout", "-q", "-b", "task/other", "main")
            tasks.start(repo.root, "other", "Other task")
            tasks.write_scope(repo.root, "other", ["src/auth/**"])
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "other task state")
            repo.git("checkout", "-q", "main")
            repo.git("checkout", "-q", "-b", "task/mine")
            view = team.team_view(repo.root, load(repo.root))
            warnings = team.scope_overlap(view, ["src/auth/**"])
            self.assertTrue(warnings)
            self.assertIn("other", warnings[0])

    def test_no_overlap_with_disjoint_scopes(self):
        with TempRepo() as repo:
            repo.write("src/auth/login.py", "code\n")
            repo.write("src/api/v1.py", "code\n")
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "files")
            repo.git("checkout", "-q", "-b", "task/other", "main")
            tasks.start(repo.root, "other", "Other task")
            tasks.write_scope(repo.root, "other", ["src/api/**"])
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "other task state")
            repo.git("checkout", "-q", "main")
            repo.git("checkout", "-q", "-b", "task/mine")
            view = team.team_view(repo.root, load(repo.root))
            warnings = team.scope_overlap(view, ["src/auth/**"])
            self.assertEqual(warnings, [])

    def test_prefix_overlap_on_non_existent_paths(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "task/other", "main")
            tasks.start(repo.root, "other", "Other task")
            tasks.write_scope(repo.root, "other", ["src/payments/**"])
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "other task state")
            repo.git("checkout", "-q", "main")
            repo.git("checkout", "-q", "-b", "task/mine")
            view = team.team_view(repo.root, load(repo.root))
            warnings = team.scope_overlap(view, ["src/payments/**"])
            self.assertTrue(warnings)
            self.assertIn("no matching files yet", warnings[0])

    def test_no_false_positive_for_disjoint_scopes_in_existing_folder(self):
        with TempRepo() as repo:
            repo.write("docs/readme.md", "top-level doc\n")
            repo.write("docs/api/endpoints.md", "api doc\n")
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "docs")
            repo.git("checkout", "-q", "-b", "task/other", "main")
            tasks.start(repo.root, "other", "Other task")
            tasks.write_scope(repo.root, "other", ["docs/api/**"])
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "other task state")
            repo.git("checkout", "-q", "main")
            repo.git("checkout", "-q", "-b", "task/mine")
            view = team.team_view(repo.root, load(repo.root))
            warnings = team.scope_overlap(view, ["docs/*.md"])
            self.assertEqual(warnings, [])

    def test_prefix_overlap_mid_segment_wildcard(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "task/other", "main")
            tasks.start(repo.root, "other", "Other task")
            tasks.write_scope(repo.root, "other", ["src/payments/**"])
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "other task state")
            repo.git("checkout", "-q", "main")
            repo.git("checkout", "-q", "-b", "task/mine")
            view = team.team_view(repo.root, load(repo.root))
            warnings = team.scope_overlap(view, ["src/pay*"])
            self.assertTrue(warnings)
            self.assertIn("no matching files yet", warnings[0])


class ScopeOverlapInheritedTaskTests(unittest.TestCase):
    def test_scope_reads_branch_own_task_not_inherited(self):
        """An old merged task's scope on main must not shadow the branch's own."""
        with TeamRepos() as repos:
            repos.alice.write("src/auth/login.py", "code\n")
            repos.alice.write("docs/readme.md", "docs\n")
            repos.alice.git("add", ".")
            repos.alice.git("commit", "-q", "-m", "files")
            tasks.start(repos.alice.root, "aaa-old", "Old task")
            tasks.write_scope(repos.alice.root, "aaa-old", ["docs/**"])
            repos.alice.git("add", ".")
            repos.alice.git("commit", "-q", "-m", "old task merged")
            repos.alice.git("push", "-q", "origin", "main")
            repos.bob.git("pull", "-q", "origin", "main")
            repos.bob.git("checkout", "-q", "-b", "task/zzz", "origin/main")
            tasks.start(repos.bob.root, "zzz-new", "New task")
            tasks.write_scope(repos.bob.root, "zzz-new", ["src/**"])
            repos.bob.git("add", ".")
            repos.bob.git("commit", "-q", "-m", "zzz task state")
            repos.bob.git("push", "-q", "origin", "task/zzz")
            repos.alice.git("fetch", "-q")
            repos.alice.git("checkout", "-q", "-b", "task/mine", "origin/main")
            view = team.team_view(repos.alice.root, load(repos.alice.root))
            warnings = team.scope_overlap(view, ["src/**"])
            self.assertTrue(warnings, "should warn about overlapping scope with zzz-new")
            self.assertIn("zzz", warnings[0])
            no_warnings = team.scope_overlap(view, ["docs/**"])
            self.assertEqual(no_warnings, [], "docs/** should not overlap with zzz-new's src/**")


class PrePushEnrichmentTests(unittest.TestCase):
    def test_pre_push_includes_conflict_findings(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "branch-a", "main")
            repo.write("shared.py", "from a\n")
            repo.git("add", "shared.py")
            repo.git("commit", "-q", "-m", "branch-a")
            repo.git("checkout", "-q", "main")
            repo.git("checkout", "-q", "-b", "branch-b")
            repo.write("shared.py", "from b\n")
            repo.git("add", "shared.py")
            repo.git("commit", "-q", "-m", "branch-b")
            _code, out = _run("-C", str(repo.root), "pre-push", stdin="")
            self.assertIn("conflict", out.lower())


class LazyViewTests(unittest.TestCase):
    def test_pre_push_with_broken_base_still_runs_other_steps(self):
        with TempRepo() as repo:
            repo.write(
                ".clerk/config.toml",
                '[team]\nbase = "nonexistent"\npre_push = ["conflicts", "deps"]\n',
            )
            repo.git("checkout", "-q", "-b", "feat/x", "main")
            repo.write("x.py", "code\n")
            repo.git("add", "x.py")
            repo.git("commit", "-q", "-m", "x")
            code, out = _run("-C", str(repo.root), "pre-push", stdin="")
            self.assertIn("conflicts skipped", out.lower())
            self.assertIn("deps skipped", out.lower())
            self.assertEqual(code, 0)


class BriefTests(unittest.TestCase):
    def _branch(self, repo: TempRepo, name: str, rel: str, content: str = "") -> None:
        repo.git("checkout", "-q", "-b", name, "main")
        repo.write(rel, content or f"{name}\n")
        repo.git("add", rel)
        repo.git("commit", "-q", "-m", name)

    def test_brief_empty_when_no_problems(self):
        with TempRepo() as repo:
            self._branch(repo, "feat/a", "a.py")
            repo.git("checkout", "-q", "main")
            self._branch(repo, "feat/b", "b.py")
            text = team.brief(repo.root, load(repo.root))
            self.assertEqual(text, "")

    def test_brief_empty_when_no_other_branches(self):
        with TempRepo() as repo:
            text = team.brief(repo.root, load(repo.root))
            self.assertEqual(text, "")

    def test_brief_mentions_conflicts(self):
        with TempRepo() as repo:
            self._branch(repo, "branch-a", "shared.py", "from a\n")
            repo.git("checkout", "-q", "main")
            self._branch(repo, "branch-b", "shared.py", "from b\n")
            text = team.brief(repo.root, load(repo.root))
            self.assertIn("conflict", text.lower())


class UnpushedWarningTests(unittest.TestCase):
    def test_warns_when_commits_ahead(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "feat/x", "main")
            repo.write("x.py", "code\n")
            repo.git("add", "x.py")
            repo.git("commit", "-q", "-m", "ahead")
            text = team.unpushed_warning(repo.root)
            self.assertIn("will not see them", text)

    def test_no_warning_when_on_main(self):
        with TempRepo() as repo:
            text = team.unpushed_warning(repo.root)
            self.assertEqual(text, "")

    def test_no_warning_for_uncommitted_changes_only(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "feat/x", "main")
            repo.write("x.py", "uncommitted\n")
            text = team.unpushed_warning(repo.root)
            self.assertEqual(text, "")


class HookBriefTests(unittest.TestCase):
    def test_post_tool_includes_brief_once(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "feat/a", "main")
            repo.write("shared.py", "from a\n")
            repo.git("add", "shared.py")
            repo.git("commit", "-q", "-m", "a")
            repo.git("checkout", "-q", "main")
            repo.git("checkout", "-q", "-b", "feat/b", "main")
            repo.write("shared.py", "from b\n")
            repo.git("add", "shared.py")
            repo.git("commit", "-q", "-m", "b")
            state = hooks.SessionState(repo.root / ".clerk/local/sessions/test.json")
            event = hooks.normalise("claude", {"tool": "Read", "tool_input": {}})
            result = hooks.on_post_tool(event, load(repo.root), state)
            self.assertIn("conflict", result.advice.lower())
            self.assertTrue(state.team_brief_shown)
            result2 = hooks.on_post_tool(event, load(repo.root), state)
            self.assertNotIn("conflict", result2.advice.lower())

    def test_stop_includes_unpushed_warning(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "feat/x", "main")
            repo.write("x.py", "code\n")
            repo.git("add", "x.py")
            repo.git("commit", "-q", "-m", "ahead")
            state = hooks.SessionState(repo.root / ".clerk/local/sessions/test.json")
            event = hooks.normalise("claude", {})
            result = hooks.on_stop(event, load(repo.root), state)
            self.assertIn("will not see them", result.advice)
            self.assertTrue(state.unpushed_warned)
            result2 = hooks.on_stop(event, load(repo.root), state)
            self.assertNotIn("will not see them", result2.advice)

    def test_stop_warns_again_after_new_commit(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "feat/x", "main")
            repo.write("x.py", "code\n")
            repo.git("add", "x.py")
            repo.git("commit", "-q", "-m", "first")
            state = hooks.SessionState(repo.root / ".clerk/local/sessions/test.json")
            event = hooks.normalise("claude", {})
            result = hooks.on_stop(event, load(repo.root), state)
            self.assertIn("will not see them", result.advice)
            repo.write("y.py", "more\n")
            repo.git("add", "y.py")
            repo.git("commit", "-q", "-m", "second")
            result2 = hooks.on_stop(event, load(repo.root), state)
            self.assertIn("will not see them", result2.advice)


class TaskSummaryTests(unittest.TestCase):
    def test_summary_includes_features(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "task/S1", "main")
            tasks.start(repo.root, "S1", "Summary test")
            tasks.add_feature(repo.root, "S1", "Login page")
            tasks.set_passing(repo.root, "S1", 1)
            tasks.add_feature(repo.root, "S1", "Logout page")
            text = tasks.summary(repo.root, "S1", "main")
            self.assertIn("1/2 features", text)

    def test_summary_includes_commit_count(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "task/S2", "main")
            tasks.start(repo.root, "S2", "Commits")
            repo.write("a.py", "code\n")
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "first change")
            text = tasks.summary(repo.root, "S2", "main")
            self.assertIn("commit", text.lower())

    def test_summary_includes_file_stats(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "task/S3", "main")
            tasks.start(repo.root, "S3", "Stats")
            repo.write("a.py", "line1\nline2\n")
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "add file")
            text = tasks.summary(repo.root, "S3", "main")
            self.assertIn("file", text.lower())

    def test_summary_counts_binary_files(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "task/BIN", "main")
            (repo.root / "image.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
            repo.write("code.py", "x = 1\n")
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "add binary and text")
            text = tasks.summary(repo.root, "BIN", "main")
            self.assertIn("2 files changed", text)
            self.assertIn("+1 -0", text)

    def test_summary_no_task_still_works(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "feat/plain", "main")
            repo.write("x.py", "code\n")
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "plain")
            text = tasks.summary(repo.root, "", "main")
            self.assertIn("commit", text.lower())

    def test_summary_counts_only_decisions_this_branch_adds(self):
        with TempRepo() as repo:
            team.record_decision(repo.root, "Use Postgres")
            team.record_decision(repo.root, "Use Redis")
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "earlier decisions")
            repo.git("checkout", "-q", "-b", "feat/cache", "main")
            team.record_decision(repo.root, "Cache sessions for 10 minutes")
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "decision")
            text = tasks.summary(repo.root, "", "main")
            self.assertIn("- 1 decision(s) recorded", text)

    def test_summary_cli_runs(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "task/SC1", "main")
            tasks.start(repo.root, "SC1", "CLI test")
            repo.write("a.py", "x\n")
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "change")
            code, out = _run("-C", str(repo.root), "task", "summary", "SC1")
            self.assertEqual(code, 0)
            self.assertIn("commit", out.lower())


class FullMergeGateTests(unittest.TestCase):
    def _branch(self, repo: TempRepo, name: str, rel: str, content: str = "") -> None:
        repo.git("checkout", "-q", "-b", name, "main")
        repo.write(rel, content or f"{name}\n")
        repo.git("add", rel)
        repo.git("commit", "-q", "-m", name)

    def test_clean_merge_no_blocking_findings(self):
        with TempRepo() as repo:
            self._branch(repo, "feat/a", "a.py")
            repo.git("checkout", "-q", "main")
            self._branch(repo, "feat/b", "b.py")
            repo.git("checkout", "-q", "main")
            findings = team.full_merge_gate(repo.root, load(repo.root))
            blocking = [f for f in findings if f.severity == "block"]
            self.assertEqual(blocking, [])

    def test_clean_merge_without_gate_commands_warns_not_tested(self):
        with TempRepo() as repo:
            self._branch(repo, "feat/a", "a.py")
            repo.git("checkout", "-q", "main")
            findings = team.full_merge_gate(repo.root, load(repo.root))
            untested = [f for f in findings if "not tested" in f.message]
            self.assertEqual(len(untested), 1)
            self.assertEqual(untested[0].severity, "warn")

    def test_conflicting_branches_produce_finding(self):
        with TempRepo() as repo:
            self._branch(repo, "feat/a", "shared.py", "from a\n")
            repo.git("checkout", "-q", "main")
            self._branch(repo, "feat/b", "shared.py", "from b\n")
            repo.git("checkout", "-q", "main")
            findings = team.full_merge_gate(repo.root, load(repo.root))
            self.assertTrue(any("conflict" in f.message.lower() for f in findings))

    def test_gate_failure_names_all_branches_and_keeps_fix(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", '[team]\ngate_commands = ["false"]\n')
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "config")
            self._branch(repo, "feat/a", "a.py")
            repo.git("checkout", "-q", "main")
            self._branch(repo, "feat/b", "b.py")
            repo.git("checkout", "-q", "main")
            findings = team.full_merge_gate(repo.root, load(repo.root))
            failed = [f for f in findings if "after merging" in f.message]
            self.assertTrue(len(failed) >= 1)
            self.assertIn("feat/a", failed[0].message)
            self.assertIn("feat/b", failed[0].message)
            self.assertIn("--pair A B", failed[0].fix)
            self.assertNotIn(".;", failed[0].fix)
            self.assertIn("wrong tool version", failed[0].fix)

    def test_pair_mode_checks_specific_pair(self):
        with TempRepo() as repo:
            self._branch(repo, "feat/a", "a.py")
            repo.git("checkout", "-q", "main")
            self._branch(repo, "feat/b", "b.py")
            repo.git("checkout", "-q", "main")
            findings = team.full_merge_gate(repo.root, load(repo.root), pair=("feat/a", "feat/b"))
            blocking = [f for f in findings if f.severity == "block"]
            self.assertEqual(blocking, [])

    def test_team_merge_gate_cli(self):
        with TempRepo() as repo:
            self._branch(repo, "feat/a", "a.py")
            repo.git("checkout", "-q", "main")
            code, _out = _run("-C", str(repo.root), "team", "merge-gate")
            self.assertEqual(code, 0)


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


def _clerk_shim(directory: Path) -> Path:
    """Create a ``clerk`` shim script that delegates to the test's Python."""
    src_dir = str(Path(__file__).resolve().parent.parent / "src")
    shim = directory / "clerk"
    shim.write_text(
        f'#!/bin/sh\nPYTHONPATH="{src_dir}" exec "{sys.executable}" -m clerk_of_works "$@"\n'
    )
    shim.chmod(0o755)
    return directory


@unittest.skipIf(SH is None, "no POSIX shell available")
class EndToEndTwoDeveloperTests(unittest.TestCase):
    """Full chain: clerk init installs real hooks, git push fires pre-push."""

    def test_conflict_shown_on_push_then_quiet_after_squash_merge(self):
        with TeamRepos() as repos, tempfile.TemporaryDirectory() as shim_dir:
            shim_bin = _clerk_shim(Path(shim_dir))
            push_env = {**os.environ, "PATH": f"{shim_bin}{os.pathsep}{os.environ.get('PATH', '')}"}

            code, out = _run("-C", str(repos.alice.root), "init", "--agents", "claude")
            self.assertEqual(code, 0, out)
            repos.alice.git("add", "-A")
            repos.alice.git("commit", "-q", "-m", "clerk init")
            repos.alice.git("push", "-q", "origin", "main")
            repos.bob.git("pull", "-q", "origin", "main")

            repos.alice.git("checkout", "-q", "-b", "feat/alice", "origin/main")
            repos.alice.write("shared.py", "from alice\n")
            repos.alice.git("add", "shared.py")
            repos.alice.git("commit", "-q", "-m", "alice work")

            repos.bob_pushes("feat/bob", {"shared.py": "from bob\n"})

            result = subprocess.run(
                ["git", "push", "-u", "origin", "feat/alice"],
                cwd=repos.alice.root,
                capture_output=True,
                text=True,
                env=push_env,
                timeout=30,
            )
            self.assertEqual(result.returncode, 0, f"push should succeed: {result.stderr}")
            combined = result.stdout + result.stderr
            self.assertIn("conflict", combined.lower())
            self.assertIn("feat/bob", combined)

            repos.bob.git("checkout", "-q", "main")
            repos.bob.git("merge", "-q", "--squash", "feat/bob")
            repos.bob.git("commit", "-q", "-m", "squash feat/bob")
            repos.bob.git("push", "-q", "origin", "main")
            repos.bob.git("push", "-q", "origin", "--delete", "feat/bob")
            repos.alice.git("fetch", "-q", "--prune")
            repos.alice.write("shared.py", "from alice v2\n")
            repos.alice.git("add", "shared.py")
            repos.alice.git("commit", "-q", "-m", "alice v2")

            result2 = subprocess.run(
                ["git", "push", "origin", "feat/alice"],
                cwd=repos.alice.root,
                capture_output=True,
                text=True,
                env=push_env,
                timeout=30,
            )
            self.assertEqual(result2.returncode, 0)
            combined2 = result2.stdout + result2.stderr
            self.assertNotIn("conflict", combined2.lower())


class BriefSpeedTests(unittest.TestCase):
    def test_brief_git_call_count_bounded(self):
        """team.brief() with 30 remote branches makes a bounded number of git calls."""
        with TeamRepos() as repos:
            # One git process makes all 30 branches: three for each is slow on Windows.
            branches = "".join(
                f"commit refs/heads/feat/branch-{i:02d}\n"
                "committer bob <bob@example.com> now\n"
                f"data <<END\nfeat/branch-{i:02d}\nEND\n"
                "from refs/remotes/origin/main\n"
                f"M 100644 inline file_{i:02d}.py\ndata <<END\nbranch {i}\nEND\n\n"
                for i in range(30)
            )
            repos.bob.git("fast-import", "--quiet", "--date-format=now", data=branches)
            repos.bob.git("push", "-q", "origin", "--all")
            repos.alice.git("fetch", "-q", "origin")
            repos.alice.git("checkout", "-q", "-b", "feat/branch-00", "origin/feat/branch-00")

            original_run = subprocess.run
            git_calls = []

            def counting_run(*args, **kwargs):
                cmd = args[0] if args else kwargs.get("args", [])
                if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "git":
                    git_calls.append(list(cmd))
                return original_run(*args, **kwargs)

            with unittest.mock.patch("subprocess.run", side_effect=counting_run):
                team.brief(repos.alice.root, load(repos.alice.root))

            branches = 30
            bound = 3 * branches + 25
            self.assertLessEqual(
                len(git_calls),
                bound,
                f"brief() made {len(git_calls)} git calls with {branches} branches "
                f"(bound: {bound})",
            )


if __name__ == "__main__":
    unittest.main()
