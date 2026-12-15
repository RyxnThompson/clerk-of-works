import json
import sys
import unittest

from clerk_of_works import mutation
from clerk_of_works.config import load
from clerk_of_works.git import FileChange
from tests.helpers import TempRepo

PY = sys.executable
CODE = "def is_adult(age):\n    return age >= 18\n"
WEAK_TEST = "from app import is_adult\n\ndef test_runs():\n    assert is_adult(30) is not None\n"
STRONG_TEST = (
    "from app import is_adult\n\ndef test_edges():\n"
    "    assert is_adult(18)\n    assert not is_adult(17)\n"
)


def _changes(*lines: tuple[str, int, str]) -> list[FileChange]:
    return [FileChange(path, added=[(n, text)]) for path, n, text in lines]


class MutantTests(unittest.TestCase):
    def changes_for(self, path: str, text: str) -> list[str]:
        return [m.change for m in mutation.mutants_for_line(path, 1, text)]

    def test_flips_comparisons_booleans_and_arithmetic(self):
        self.assertEqual(
            self.changes_for("a.py", "if a < b and done:"), ["`<` to `>=`", "`and` to `or`"]
        )
        self.assertEqual(
            self.changes_for("a.js", "x = y + 1 || true"),
            ["`||` to `&&`", "`+` to `-`", "`true` to `false`"],
        )

    def test_skips_generics_arrows_strings_and_comments(self):
        self.assertEqual(self.changes_for("A.java", "List<String> x = f();"), [])
        self.assertEqual(self.changes_for("a.ts", "const f = (a) => a;"), [])
        self.assertEqual(self.changes_for("a.py", "log('a == b and c')"), [])
        self.assertEqual(self.changes_for("a.py", "# if a == b"), [])
        self.assertEqual(self.changes_for("a.py", "x = 1  # a and b"), [])

    def test_skips_docstrings_spanning_lines(self):
        source = '"""Summary\nkeep this and that\n"""\nok = a and b\n'
        view = mutation.code_view("m.py", source)
        self.assertEqual(mutation.mutants_for_line("m.py", 2, "keep this and that", view[1]), [])
        self.assertEqual(len(mutation.mutants_for_line("m.py", 4, "ok = a and b", view[3])), 1)

    def test_code_view_blanks_exactly_the_prose(self):
        source = 'x = 1\n"""Doc\nmore"""\ny = a  # note\n'
        self.assertEqual(
            mutation.code_view("m.py", source),
            ["x = 1", "______", "_______", "y = a  ______", ""],
        )
        self.assertEqual(
            mutation.code_view("m.ts", "a /* b\nc */ d"),
            ["a ____", "____ d"],
        )

    def test_skips_deleted_and_non_code_files(self):
        with TempRepo() as repo:
            changes = [
                FileChange("README.md", added=[(1, "if a == b")]),
                FileChange("gone.py", added=[(1, "x = a == b")], deleted=True),
            ]
            self.assertEqual(mutation.select(repo.root, changes, load(repo.root), 5), [])

    def test_selection_spreads_across_files_and_respects_limit(self):
        with TempRepo() as repo:
            changes = [
                FileChange("a.py", added=[(1, "x = a == b"), (2, "y = c < d")]),
                FileChange("b.py", added=[(1, "z = e and f")]),
                FileChange("tests/test_a.py", added=[(1, "assert a == b")]),
            ]
            chosen = mutation.select(repo.root, changes, load(repo.root), 2)
            self.assertEqual([(m.path, m.line) for m in chosen], [("a.py", 1), ("b.py", 1)])


class RunTests(unittest.TestCase):
    def _project(self, repo: TempRepo, test_text: str) -> list[FileChange]:
        # A tiny runner, so the test does not depend on pytest being installed.
        runner = "import test_app as t; [f() for n, f in vars(t).items() if n.startswith('test_')]"
        command = f'{PY} -c "{runner}"'
        repo.write(".clerk/config.toml", f"[mutation]\ntest_command = {json.dumps(command)}\n")
        repo.git("checkout", "-q", "-b", "feature")
        repo.write("app.py", CODE)
        repo.write("test_app.py", test_text)
        repo.git("add", "app.py", "test_app.py")
        repo.git("commit", "-q", "-m", "feature")
        return [FileChange("app.py", added=[(2, "    return age >= 18")])]

    def test_weak_test_lets_mutant_survive(self):
        with TempRepo() as repo:
            changes = self._project(repo, WEAK_TEST)
            result = mutation.run(repo.root, load(repo.root), changes)
            self.assertEqual((result.tried, result.caught), (1, 0))
            [finding] = result.findings
            self.assertEqual((finding.rule, finding.path, finding.line), ("mutation", "app.py", 2))
            self.assertIn("`>=` to `<`", finding.message)

    def test_strong_test_catches_mutant_and_leaves_no_trace(self):
        with TempRepo() as repo:
            changes = self._project(repo, STRONG_TEST)
            result = mutation.run(repo.root, load(repo.root), changes)
            self.assertEqual((result.tried, result.caught, result.findings), (1, 1, []))
            self.assertEqual((repo.root / "app.py").read_text(), CODE)
            self.assertEqual(len(repo.git("worktree", "list").splitlines()), 1)

    def test_blocks_when_tests_already_fail(self):
        with TempRepo() as repo:
            changes = self._project(repo, "def test_broken():\n    assert False\n")
            [finding] = mutation.run(repo.root, load(repo.root), changes).findings
            self.assertEqual(finding.severity, "block")

    def test_warns_without_test_command(self):
        with TempRepo() as repo:
            changes = _changes(("app.py", 1, "x = a == b"))
            [finding] = mutation.run(repo.root, load(repo.root), changes).findings
            self.assertEqual(finding.severity, "warn")


if __name__ == "__main__":
    unittest.main()
