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
    def test_finds_commit(self):
        with TempRepo() as repo:
            start = git.head(repo.root)
            repo.stage("app.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "new")
            shas = git.session_commits(repo.root, start)
            self.assertEqual(len(shas), 1)
            self.assertEqual(shas[0], git.head(repo.root))

    def test_finds_cherry_pick(self):
        with TempRepo() as repo:
            start = git.head(repo.root)
            repo.git("checkout", "-q", "-b", "side")
            repo.stage("side.py", "s = 1\n")
            repo.git("commit", "-q", "-m", "side")
            pick = git.head(repo.root)
            repo.git("checkout", "-q", "main")
            repo.git("cherry-pick", pick)
            shas = git.session_commits(repo.root, start)
            self.assertEqual(len(shas), 1)

    def test_skips_fast_forward_pull(self):
        with TeamRepos() as repos:
            start = git.head(repos.alice.root)
            repos.bob.stage("b.py", "b = 1\n")
            repos.bob.git("commit", "-q", "-m", "bob")
            repos.bob.git("push", "-q", "origin", "main")
            repos.alice.git("pull", "-q", "--ff-only", "origin", "main")
            shas = git.session_commits(repos.alice.root, start)
            self.assertEqual(shas, [])

    def test_empty_start_head_includes_all(self):
        with TempRepo(init_git=False) as repo:
            repo.git("init", "-q", "-b", "main")
            repo.git("config", "user.email", "test@example.com")
            repo.git("config", "user.name", "Test")
            repo.stage("app.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "first")
            shas = git.session_commits(repo.root, "")
            self.assertEqual(len(shas), 1)

    def test_amend_returns_amended_sha(self):
        with TempRepo() as repo:
            start = git.head(repo.root)
            repo.stage("app.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "first")
            repo.stage("app.py", "x = 2\n")
            repo.git("commit", "-q", "--amend", "-m", "amended")
            shas = git.session_commits(repo.root, start)
            self.assertIn(git.head(repo.root), shas)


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
