"""change-size counts source lines, not test lines, unless told to (issue #295, step 1)."""

import json
import unittest

from clerk_of_works import accept
from clerk_of_works.checks import quality
from clerk_of_works.config import DEFAULTS, load
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange
from tests.helpers import TempRepo
from tests.test_base_policy import _run

ALL = '[limits]\nchange_count = "all"\n'

# The ids main (006bf98) gives these changes, computed with main's own code.
MAIN_ID_WITH_TESTS = "eb8e3e28b8"  # 900 lines in src/a.py and 500 in tests/test_a.py
MAIN_ID_NO_TESTS = "b9d4e7cda7"  # 900 lines in src/a.py


def _change(path: str, count: int) -> FileChange:
    return FileChange(path, added=[(i + 1, f"v{i} = {i}") for i in range(count)])


def _lines(count: int) -> str:
    return "".join(f"value_{i} = {i}\n" for i in range(count))


def _found(repo: TempRepo, *changes: FileChange) -> list[Finding]:
    return quality.change_size(list(changes), load(repo.root))


def _ident(repo: TempRepo, *changes: FileChange) -> str:
    [finding] = _found(repo, *changes)
    return finding.fingerprint


class CountingTests(unittest.TestCase):
    def test_source_is_the_default(self):
        self.assertEqual(DEFAULTS["limits"]["change_count"], "source")

    def test_a_small_source_change_with_a_large_test_change_is_quiet(self):
        with TempRepo() as repo:
            changes = _change("src/a.py", 100), _change("tests/test_a.py", 900)
            self.assertEqual(_found(repo, *changes), [])

    def test_the_message_gives_both_numbers_and_says_tests_are_not_counted(self):
        with TempRepo() as repo:
            [finding] = _found(repo, _change("src/a.py", 410), _change("tests/test_a.py", 520))
            self.assertEqual(
                (finding.severity, finding.message),
                (
                    "warn",
                    "410 source lines and 520 test lines across 2 files "
                    "(warn above 400, block above 800; tests not counted)",
                ),
            )

    def test_the_severity_comes_from_the_source_lines_alone(self):
        with TempRepo() as repo:
            tests = _change("tests/test_a.py", 1000)
            self.assertEqual(_found(repo, _change("src/a.py", 500), tests)[0].severity, "warn")
            self.assertEqual(_found(repo, _change("src/a.py", 801), tests)[0].severity, "block")

    def test_all_counts_tests_and_gives_both_numbers(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", ALL)
            [finding] = _found(repo, _change("src/a.py", 380), _change("tests/test_a.py", 520))
            self.assertEqual(
                (finding.severity, finding.message),
                (
                    "block",
                    "380 source lines and 520 test lines across 2 files "
                    "(warn above 400, block above 800; tests counted)",
                ),
            )

    def test_the_configured_test_paths_are_the_ones_left_out(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", '[paths]\ntests = ["evals/**"]\n')
            changes = _change("src/a.py", 100), _change("evals/case.toml", 900)
            self.assertEqual(_found(repo, *changes), [])

    def test_a_deleted_test_file_is_counted_in_neither_number(self):
        with TempRepo() as repo:
            gone = _change("tests/test_old.py", 50)
            gone.deleted = True
            [finding] = _found(repo, _change("src/a.py", 410), gone)
            self.assertEqual(
                finding.message,
                "410 source lines and 0 test lines across 1 files, not counting 1 deleted files "
                "(warn above 400, block above 800; tests not counted)",
            )

    def test_tests_dropped_by_change_exclude_are_named_so_zero_is_explained(self):
        for mode, said in (("source", "not counted"), ("all", "counted")):
            with self.subTest(mode), TempRepo() as repo:
                repo.write(
                    ".clerk/config.toml",
                    f'[limits]\nchange_count = "{mode}"\nchange_exclude = ["tests/**"]\n',
                )
                [finding] = _found(repo, _change("src/a.py", 410), _change("tests/test_a.py", 520))
                self.assertEqual(
                    finding.message,
                    "410 source lines and 0 test lines across 1 files, leaving out 1 test files "
                    f"matched by change_exclude (warn above 400, block above 800; tests {said})",
                )


class ConfigValueTests(unittest.TestCase):
    def test_an_unknown_value_is_reported_and_tests_are_counted(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", '[limits]\nchange_count = "soruce"\n')
            config = load(repo.root)
            self.assertEqual(
                config.warnings,
                ["limits.change_count must be 'source' or 'all'; using 'all'"],
            )
            self.assertEqual(config.section("limits")["change_count"], "all")
            code, out = _run(repo, "check", "--worktree")
            self.assertEqual(code, 1)  # a blocking finding, and said once
            self.assertEqual(out.count("limits.change_count must be 'source' or 'all'"), 1)

    def test_a_value_that_is_not_text_is_reported(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", "[limits]\nchange_count = true\n")
            self.assertEqual(
                load(repo.root).warnings,
                ["limits.change_count should look like 'source'; using the default"],
            )


class BasePolicyTests(unittest.TestCase):
    def test_a_branch_that_stops_counting_tests_is_a_policy_change(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", ALL)
            repo.git("add", "-A")
            repo.git("commit", "-q", "-m", "count tests")
            repo.git("checkout", "-q", "-b", "feature")
            repo.write(".clerk/config.toml", '[limits]\nchange_count = "source"\n')
            repo.git("commit", "-q", "-a", "-m", "relax")
            code, out = _run(repo, "check", "--base", "main")
            self.assertEqual(code, 0, out)
            self.assertIn("[notice] policy-change", out)
            self.assertIn("limits.change_count", out)


class AcceptanceIdTests(unittest.TestCase):
    def test_source_growing_past_a_step_or_gaining_a_file_ends_an_acceptance(self):
        with TempRepo() as repo:
            tests = _change("tests/test_a.py", 500)
            first = _ident(repo, _change("src/a.py", 900), tests)
            self.assertEqual(first, _ident(repo, _change("src/a.py", 901), tests))
            self.assertNotEqual(first, _ident(repo, _change("src/a.py", 1300), tests))
            added = _ident(repo, _change("src/a.py", 900), _change("src/b.py", 1), tests)
            self.assertNotEqual(first, added)

    def test_adding_tests_does_not_end_an_acceptance(self):
        with TempRepo() as repo:
            source = _change("src/a.py", 900)
            first = _ident(repo, source, _change("tests/test_a.py", 10))
            more = _change("tests/test_a.py", 2000), _change("tests/test_b.py", 500)
            self.assertEqual(first, _ident(repo, source, *more))
            self.assertEqual(first, _ident(repo, source))

    def test_all_gives_the_id_main_gives(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", ALL)
            changes = _change("src/a.py", 900), _change("tests/test_a.py", 500)
            self.assertEqual(_ident(repo, *changes), MAIN_ID_WITH_TESTS)

    def test_a_change_with_no_tests_keeps_the_id_main_gives(self):
        with TempRepo() as repo:
            self.assertEqual(_ident(repo, _change("src/a.py", 900)), MAIN_ID_NO_TESTS)

    def test_a_trailer_still_accepts_after_tests_are_added_to_the_branch(self):
        with TempRepo() as repo:
            (repo.root / ".git" / "info" / "exclude").write_text(".clerk/local/\n")
            repo.git("checkout", "-q", "-b", "feature")
            repo.write("src/a.py", _lines(900))
            repo.git("add", "-A")
            repo.git("commit", "-q", "-m", "source")
            _, out = _run(repo, "check", "--base", "main", "--format", "json")
            [found] = [f for f in json.loads(out)["findings"] if f["rule"] == "change-size"]
            repo.write("tests/test_a.py", _lines(1500))
            repo.git("add", "-A")
            trailer = f"{accept.TRAILER}: {found['fingerprint']} change-size (read in full)"
            repo.git("commit", "-q", "-m", f"tests\n\n{trailer}")
            code, out = _run(repo, "check", "--base", "main")
            self.assertEqual(code, 0, out)
            self.assertIn("[accepted] change-size: accepted by commit trailer in ", out)
            self.assertIn("; 900 source lines and 1500 test lines across 2 files ", out)


class ExplainTests(unittest.TestCase):
    def test_explain_says_why_tests_are_not_counted(self):
        with TempRepo() as repo:
            _, out = _run(repo, "explain", "change-size")
            self.assertIn("Test files are not counted by default", out)
            self.assertIn("never rewards writing fewer tests", out)


if __name__ == "__main__":
    unittest.main()
