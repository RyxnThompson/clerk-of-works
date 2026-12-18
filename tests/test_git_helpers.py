"""Tests for git helpers against real repositories."""

import unittest

from clerk_of_works import git
from tests.helpers import TeamRepos, TempRepo


class HeadTests(unittest.TestCase):
    def test_empty_repo_returns_empty(self):
        with TempRepo(init_git=False) as repo:
            repo.git("init", "-q", "-b", "main")
            self.assertEqual(git.head(repo.root), "")

    def test_root_commit(self):
        with TempRepo() as repo:
            sha = repo.git("rev-parse", "HEAD").strip()
            self.assertEqual(git.head(repo.root), sha)
            self.assertEqual(len(sha), 40)

    def test_normal_commit(self):
        with TempRepo() as repo:
            repo.stage("extra.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "second")
            sha = repo.git("rev-parse", "HEAD").strip()
            self.assertEqual(git.head(repo.root), sha)

    def test_detached_head(self):
        with TempRepo() as repo:
            sha = repo.git("rev-parse", "HEAD").strip()
            repo.git("checkout", "--detach", "HEAD")
            self.assertEqual(git.head(repo.root), sha)


class ParentTests(unittest.TestCase):
    def test_root_commit_has_no_parent(self):
        with TempRepo() as repo:
            sha = git.head(repo.root)
            self.assertEqual(git.parent(repo.root, sha), "")

    def test_normal_commit_parent(self):
        with TempRepo() as repo:
            first = git.head(repo.root)
            repo.stage("extra.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "second")
            second = git.head(repo.root)
            self.assertEqual(git.parent(repo.root, second), first)

    def test_detached_head_parent(self):
        with TempRepo() as repo:
            first = git.head(repo.root)
            repo.stage("extra.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "second")
            second = git.head(repo.root)
            repo.git("checkout", "--detach", "HEAD")
            self.assertEqual(git.parent(repo.root, second), first)


class HasHeadTests(unittest.TestCase):
    def test_delegates_to_head(self):
        with TempRepo() as repo:
            self.assertTrue(git.has_head(repo.root))

    def test_empty_repo(self):
        with TempRepo(init_git=False) as repo:
            repo.git("init", "-q", "-b", "main")
            self.assertFalse(git.has_head(repo.root))


class SessionCommitsTests(unittest.TestCase):
    def _start(self, root):
        return git.reflog_newest_ts(root), git.head(root) or git.EMPTY_TREE

    def test_finds_commit(self):
        with TempRepo() as repo:
            sts, start_head = self._start(repo.root)
            repo.stage("app.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "new")
            shas = git.session_commits(repo.root, sts, start_head)
            self.assertEqual(len(shas), 1)
            self.assertEqual(shas[0], git.head(repo.root))

    def test_finds_cherry_pick(self):
        with TempRepo() as repo:
            sts, start_head = self._start(repo.root)
            repo.git("checkout", "-q", "-b", "side")
            repo.stage("side.py", "s = 1\n")
            repo.git("commit", "-q", "-m", "side")
            pick = git.head(repo.root)
            repo.git("checkout", "-q", "main")
            repo.git("cherry-pick", pick)
            shas = git.session_commits(repo.root, sts, start_head)
            cherry = git.head(repo.root)
            self.assertIn(cherry, shas)

    def test_skips_fast_forward_pull(self):
        with TeamRepos() as repos:
            sts, start_head = self._start(repos.alice.root)
            repos.bob.stage("b.py", "b = 1\n")
            repos.bob.git("commit", "-q", "-m", "bob")
            repos.bob.git("push", "-q", "origin", "main")
            repos.alice.git("pull", "-q", "--ff-only", "origin", "main")
            shas = git.session_commits(repos.alice.root, sts, start_head)
            self.assertEqual(shas, [])

    def test_empty_repo_includes_all(self):
        with TempRepo(init_git=False) as repo:
            repo.git("init", "-q", "-b", "main")
            repo.git("config", "user.email", "test@example.com")
            repo.git("config", "user.name", "Test")
            sts, start_head = self._start(repo.root)
            self.assertEqual(sts, 0.0)
            repo.stage("app.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "first")
            shas = git.session_commits(repo.root, sts, start_head)
            self.assertEqual(len(shas), 1)

    def test_empty_repo_no_commits_returns_empty(self):
        with TempRepo(init_git=False) as repo:
            repo.git("init", "-q", "-b", "main")
            repo.git("config", "user.email", "test@example.com")
            repo.git("config", "user.name", "Test")
            shas = git.session_commits(repo.root, 0.0, git.EMPTY_TREE)
            self.assertEqual(shas, [])

    def test_amend_returns_amended_sha(self):
        with TempRepo() as repo:
            sts, start_head = self._start(repo.root)
            repo.stage("app.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "first")
            repo.stage("app.py", "x = 2\n")
            repo.git("commit", "-q", "--amend", "-m", "amended")
            shas = git.session_commits(repo.root, sts, start_head)
            self.assertIn(git.head(repo.root), shas)

    def test_checkout_start_does_not_truncate(self):
        """Checking out the starting commit must not hide later commits."""
        with TempRepo() as repo:
            sts, start_head = self._start(repo.root)
            repo.git("checkout", "-q", "-b", "feat")
            repo.stage("app.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "new")
            new_sha = git.head(repo.root)
            repo.git("checkout", "-q", "main")
            repo.git("checkout", "-q", "feat")
            shas = git.session_commits(repo.root, sts, start_head)
            self.assertIn(new_sha, shas)

    def test_rebase_skips_upstream_commits(self):
        """Rebase onto a branch must not attribute the upstream tip."""
        with TeamRepos() as repos:
            repos.bob.stage("b.py", "b = 1\n")
            repos.bob.git("commit", "-q", "-m", "bob work")
            bob_sha = git.head(repos.bob.root)
            repos.bob.git("push", "-q", "origin", "main")
            repos.alice.git("fetch", "-q", "origin")
            repos.alice.git("checkout", "-q", "-b", "feat")
            sts, start_head = self._start(repos.alice.root)
            repos.alice.stage("a.py", "a = 1\n")
            repos.alice.git("commit", "-q", "-m", "alice work")
            repos.alice.git("rebase", "origin/main")
            shas = git.session_commits(repos.alice.root, sts, start_head)
            self.assertNotIn(bob_sha, shas)
            self.assertTrue(len(shas) >= 1)

    def test_reflog_expire_does_not_lose_commits(self):
        """Full reflog expiry mid-session must not hide the session's commits."""
        with TempRepo() as repo:
            for i in range(3):
                repo.stage(f"old{i}.py", f"x = {i}\n")
                repo.git("commit", "-q", "-m", f"old {i}")
            reflog = repo.root / ".git" / "logs" / "HEAD"
            text = reflog.read_text(encoding="utf-8")
            lines = text.splitlines(keepends=True)
            backdated = []
            for line in lines:
                parts = line.split(">", 1)
                rest = parts[1].lstrip()
                ts = rest.split()[0]
                backdated.append(line.replace(f"> {ts}", "> 1704067200"))
            reflog.write_text("".join(backdated), encoding="utf-8")
            sts, start_head = self._start(repo.root)
            repo.stage("app.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "new")
            new_sha = git.head(repo.root)
            repo.git("reflog", "expire", "--expire=90.days.ago", "--all")
            shas = git.session_commits(repo.root, sts, start_head)
            self.assertIn(new_sha, shas)

    def test_partial_expiry_does_not_lose_commits(self):
        """Partial reflog expiry must not silently drop session commits.

        When gc expires some old entries but the session has added more
        new entries than were removed, a count-based anchor computes the
        wrong slice.  The time anchor is immune to this.
        """
        with TempRepo() as repo:
            reflog = repo.root / ".git" / "logs" / "HEAD"
            text = reflog.read_text(encoding="utf-8")
            lines = text.splitlines(keepends=True)
            backdated = []
            for line in lines:
                parts = line.split(">", 1)
                rest = parts[1].lstrip()
                ts = rest.split()[0]
                backdated.append(line.replace(f"> {ts}", "> 1704067200"))
            reflog.write_text("".join(backdated), encoding="utf-8")
            sts, start_head = self._start(repo.root)
            repo.stage("app.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "new")
            new_sha = git.head(repo.root)
            repo.git("checkout", "-q", "-b", "side")
            repo.git("checkout", "-q", "main")
            repo.git("reflog", "expire", "--expire=90.days.ago", "--all")
            shas = git.session_commits(repo.root, sts, start_head)
            self.assertIn(new_sha, shas)

    def test_upgrade_excludes_old_commits(self):
        """Upgrade path (start_ts from time.time()) must not walk
        the whole reflog; only commits after start_ts are returned."""
        with TempRepo() as repo:
            old_sha = git.head(repo.root)
            reflog = repo.root / ".git" / "logs" / "HEAD"
            text = reflog.read_text(encoding="utf-8")
            lines = text.splitlines(keepends=True)
            backdated = []
            for line in lines:
                parts = line.split(">", 1)
                rest = parts[1].lstrip()
                ts = rest.split()[0]
                backdated.append(line.replace(f"> {ts}", "> 1704067200"))
            reflog.write_text("".join(backdated), encoding="utf-8")
            sts, start_head = self._start(repo.root)
            repo.stage("new.py", "y = 1\n")
            repo.git("commit", "-q", "-m", "new")
            new_sha = git.head(repo.root)
            shas = git.session_commits(repo.root, sts, start_head)
            self.assertIn(new_sha, shas)
            self.assertNotIn(old_sha, shas)


class EntropyGuardTests(unittest.TestCase):
    def test_empty_string_returns_zero(self):
        from clerk_of_works.checks.secrets import _entropy

        self.assertEqual(_entropy(""), 0.0)

    def test_single_char(self):
        from clerk_of_works.checks.secrets import _entropy

        self.assertEqual(_entropy("a"), 0.0)

    def test_high_entropy_string(self):
        from clerk_of_works.checks.secrets import _entropy

        self.assertGreater(_entropy("aB3$xY9!kL"), 2.0)
