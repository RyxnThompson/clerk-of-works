import subprocess
import unittest
from unittest import mock

from clerk_of_works import git
from clerk_of_works.git import parse_diff
from clerk_of_works.paths import matches, matches_any
from tests.helpers import TempRepo


class PathMatchingTests(unittest.TestCase):
    def test_double_star_matches_nested_paths(self):
        self.assertTrue(matches(".kiro/hooks/a/b.json", ".kiro/hooks/**"))
        self.assertTrue(matches("src/app/test_x.py", "**/test_*.py"))
        self.assertTrue(matches("test_x.py", "**/test_*.py"))

    def test_basename_patterns_match_anywhere(self):
        self.assertTrue(matches("certs/server.pem", "*.pem"))
        self.assertFalse(matches("src/pem.py", "*.pem"))

    def test_leading_dot_slash_is_ignored(self):
        self.assertTrue(matches_any("./AGENTS.md", ["AGENTS.md"]))


class DiffParsingTests(unittest.TestCase):
    def test_added_lines_carry_new_file_line_numbers(self):
        diff = (
            "diff --git a/app.py b/app.py\n"
            "--- a/app.py\n"
            "+++ b/app.py\n"
            "@@ -3,0 +4,2 @@\n"
            "+first\n"
            "+second\n"
            "@@ -10 +12 @@\n"
            "-old\n"
            "+new\n"
        )
        [change] = parse_diff(diff)
        self.assertEqual(change.path, "app.py")
        self.assertEqual(change.added, [(4, "first"), (5, "second"), (12, "new")])
        self.assertEqual(change.removed, ["old"])
        self.assertEqual(change.size, 4)

    def test_header_lines_are_not_counted_as_changes(self):
        diff = (
            "diff --git a/x b/x\nnew file mode 100644\n--- /dev/null\n+++ b/x\n@@ -0,0 +1 @@\n+a\n"
        )
        [change] = parse_diff(diff)
        self.assertEqual(change.added, [(1, "a")])
        self.assertEqual(change.removed, [])

    def test_deleted_file_is_marked(self):
        diff = "diff --git a/t.py b/t.py\n--- a/t.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-assert x\n"
        [change] = parse_diff(diff)
        self.assertTrue(change.deleted)
        self.assertEqual(change.removed, ["assert x"])


class HunkTests(unittest.TestCase):
    """Where two files on disk differ, which `clerk scan` asks of an old and a new version."""

    def _hunks(self, old: bytes, new: bytes) -> list[git.Hunk]:
        repo = self.enterContext(TempRepo())
        names = [repo.root / "old.py", repo.root / "-new.py"]
        for path, data in zip(names, (old, new), strict=True):
            path.write_bytes(data)
        # Settings and attributes that change what a diff prints.
        repo.write(".gitattributes", "*.py binary\n")
        repo.git("config", "diff.context", "3")
        with mock.patch.dict("os.environ", {"GIT_DIFF_OPTS": "-u5"}):
            return git.hunks(repo.root, *names)

    def test_lines_added_taken_out_and_changed(self):
        old = b"a\nb\nc\nd\ne\n"
        self.assertEqual(
            self._hunks(old, b"a\nX\nY\nc\ne\nf\n"), [(2, 1, 2, 2), (4, 1, 4, 0), (5, 0, 6, 1)]
        )
        self.assertEqual(self._hunks(old, old[2:]), [(1, 1, 0, 0)])
        self.assertEqual(self._hunks(b"\0@@ -1 +1 @@\n", b"\0@@ -9 +9 @@\n"), [(1, 1, 1, 1)])

    def test_nothing_differs(self):
        self.assertEqual(self._hunks(b"a\nb\n", b"a\nb\n"), [])
        self.assertEqual(self._hunks(b"a\nb\n", b"a\r\nb\r\n"), [])

    def test_a_failure_is_an_error(self):
        repo = self.enterContext(TempRepo())
        with self.assertRaises(git.GitError):
            git.hunks(repo.root, repo.root / "gone", repo.root / "gone-too")
        for names in (("README.md", "gone"), ("gone", "README.md")):
            with self.subTest(names), self.assertRaisesRegex(git.GitError, "is not there"):
                git.hunks(repo.root, *(repo.root / name for name in names))


class GitTimeoutTests(unittest.TestCase):
    """Subprocess calls in git.py have timeouts so a hung process cannot block the clerk."""

    def test_run_passes_timeout(self):
        with mock.patch("clerk_of_works.git.subprocess.run") as m:
            m.return_value = subprocess.CompletedProcess([], 0, stdout="ok\n", stderr="")
            git.run(git.Path("/tmp"), "status")
            _, kwargs = m.call_args
            self.assertIn("timeout", kwargs)
            self.assertGreater(kwargs["timeout"], 0)

    def test_succeeds_returns_false_on_timeout(self):
        with mock.patch(
            "clerk_of_works.git.subprocess.run", side_effect=subprocess.TimeoutExpired("git", 30)
        ):
            self.assertFalse(git.succeeds(git.Path("/tmp"), "status"))

    def test_is_repo_returns_false_on_timeout(self):
        with mock.patch(
            "clerk_of_works.git.subprocess.run", side_effect=subprocess.TimeoutExpired("git", 30)
        ):
            self.assertFalse(git.is_repo(git.Path("/tmp")))

    def test_run_reports_a_timeout_as_a_git_error(self):
        with (
            mock.patch(
                "clerk_of_works.git.subprocess.run",
                side_effect=subprocess.TimeoutExpired("git", 30),
            ),
            self.assertRaisesRegex(git.GitError, "timed out"),
        ):
            git.run(git.Path("/tmp"), "status")


if __name__ == "__main__":
    unittest.main()
