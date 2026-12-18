"""Tests for git.head() and git.parent() against real repositories."""

import unittest

from clerk_of_works import git
from tests.helpers import TempRepo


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
