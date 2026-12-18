import json
import sys
import unittest
from unittest.mock import patch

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
            ["x = 1", "______", "_______", "y = a        ", ""],
        )
        self.assertEqual(
            mutation.code_view("m.ts", "a /* b\nc */ d"),
            ["a     ", "     d"],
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


class FailfastTests(unittest.TestCase):
    def test_appends_flag_for_known_runners(self):
        cases = [
            ("pytest", "pytest -x"),
            ("pytest -v", "pytest -v -x"),
            ("python -m unittest discover", "python -m unittest discover --failfast"),
            (
                "python3 -m unittest discover -s tests -t .",
                "python3 -m unittest discover -s tests -t . --failfast",
            ),
            ("go test ./...", "go test ./... -failfast"),
            ("./gradlew test", "./gradlew test --fail-fast"),
            ("gradle test", "gradle test --fail-fast"),
        ]
        for command, expected in cases:
            with self.subTest(command=command):
                self.assertEqual(mutation._failfast_command(command), expected)

    def test_does_not_duplicate_existing_flag(self):
        cases = [
            "pytest -x",
            "pytest -x -v",
            "python -m unittest discover --failfast",
            "go test ./... -failfast",
            "./gradlew test --fail-fast",
        ]
        for command in cases:
            with self.subTest(command=command):
                self.assertEqual(mutation._failfast_command(command), command)

    def test_leaves_unknown_runners_unchanged(self):
        cases = [
            "make test",
            "npm test",
            "pnpm test",
            "yarn test",
            "cargo test",
            "mvn test",
            "dotnet test",
            "/usr/bin/custom-runner --all",
        ]
        for command in cases:
            with self.subTest(command=command):
                self.assertEqual(mutation._failfast_command(command), command)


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
            self.assertEqual((result.selected, result.caught), (1, 0))
            self.assertEqual(result.survived, 1)
            self.assertEqual(result.killed, 0)
            [finding] = result.findings
            self.assertEqual((finding.rule, finding.path, finding.line), ("mutation", "app.py", 2))
            self.assertIn("`>=` to `<`", finding.message)

    def test_strong_test_catches_mutant_and_leaves_no_trace(self):
        with TempRepo() as repo:
            changes = self._project(repo, STRONG_TEST)
            result = mutation.run(repo.root, load(repo.root), changes)
            self.assertEqual((result.selected, result.caught), (1, 1))
            self.assertEqual(result.killed, 1)
            self.assertEqual(result.survived, 0)
            self.assertFalse(result.findings)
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

    @patch.object(mutation, "TIMEOUT_FLOOR", 1.0)
    @patch.object(mutation, "TIMEOUT_PADDING", 0.0)
    def test_timeout_counts_in_timed_out_and_caught(self):
        """A test command that hangs on the mutant should count as timed_out
        and caught, not killed or survived."""
        with TempRepo() as repo:
            sleepy_test = (
                "import app, time\n"
                "if not app.is_adult(18):\n"
                "    time.sleep(5)\n"
                "assert app.is_adult(30)\n"
            )
            command = f"{PY} -c \"exec(open('test_app.py').read())\""
            repo.write(
                ".clerk/config.toml",
                f"[mutation]\ntest_command = {json.dumps(command)}\n[team]\ngate_timeout = 3\n",
            )
            repo.git("checkout", "-q", "-b", "feature")
            repo.write("app.py", CODE)
            repo.write("test_app.py", sleepy_test)
            repo.git("add", "app.py", "test_app.py")
            repo.git("commit", "-q", "-m", "feature")
            changes = [FileChange("app.py", added=[(2, "    return age >= 18")])]
            result = mutation.run(repo.root, load(repo.root), changes)
            self.assertEqual(result.timed_out, 1)
            self.assertEqual(result.caught, 1)
            self.assertEqual(result.killed, 0)
            self.assertEqual(result.survived, 0)


class TimeoutFormulaTests(unittest.TestCase):
    @patch.object(mutation, "TIMEOUT_FLOOR", 0.0)
    @patch.object(mutation, "TIMEOUT_PADDING", 7.0)
    def test_mutant_timeout_includes_padding(self):
        """The mutant timeout is max(TIMEOUT_FLOOR, took*3 + TIMEOUT_PADDING)."""
        with TempRepo() as repo:
            repo.write("pyproject.toml", '[project]\nname = "app"\n')
            repo.git("checkout", "-q", "-b", "feature")
            repo.write("app.py", CODE)
            repo.write("test_app.py", STRONG_TEST)
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "feature")
            changes = [FileChange("app.py", added=[(2, "    return age >= 18")])]
            timeouts = []

            def fake_run(command, work, env, timeout):
                timeouts.append(timeout)
                return (True, 1.0, False)

            with patch.object(mutation, "_run", side_effect=fake_run):
                mutation.run(repo.root, load(repo.root), changes)
            mutant_timeout = timeouts[-1]
            self.assertEqual(mutant_timeout, 10.0)


class FailfastWiringTests(unittest.TestCase):
    def test_autodetected_command_gets_failfast(self):
        """When no custom test_command is set, the auto-detected command gets fail-fast."""
        with TempRepo() as repo:
            repo.write("pyproject.toml", '[project]\nname = "app"\n')
            repo.git("checkout", "-q", "-b", "feature")
            repo.write("app.py", CODE)
            repo.write("test_app.py", STRONG_TEST)
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "feature")
            changes = [FileChange("app.py", added=[(2, "    return age >= 18")])]
            commands_used = []

            def fake_run(command, work, env, timeout):
                commands_used.append(command)
                return (True, 1.0, False)

            with patch.object(mutation, "_run", side_effect=fake_run):
                mutation.run(repo.root, load(repo.root), changes)
            self.assertTrue(commands_used)
            for cmd in commands_used:
                self.assertIn("--failfast", cmd)

    def test_custom_command_unchanged_even_if_it_matches_a_runner(self):
        """A custom test_command is left alone even when it looks like a known runner."""
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", '[mutation]\ntest_command = "pytest"\n')
            repo.git("checkout", "-q", "-b", "feature")
            repo.write("app.py", CODE)
            repo.write("test_app.py", STRONG_TEST)
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "feature")
            changes = [FileChange("app.py", added=[(2, "    return age >= 18")])]
            commands_used = []

            def fake_run(command, work, env, timeout):
                commands_used.append(command)
                return (True, 1.0, False)

            with patch.object(mutation, "_run", side_effect=fake_run):
                mutation.run(repo.root, load(repo.root), changes)
            self.assertTrue(commands_used)
            for cmd in commands_used:
                self.assertEqual(cmd, "pytest")


class ResultSummaryTests(unittest.TestCase):
    def test_summary_shows_all_outcome_buckets(self):
        r = mutation.Result(
            [], selected=10, caught=5, killed=4, timed_out=1, survived=3, uncovered=2
        )
        s = r.summary()
        self.assertIn("10 selected", s)
        self.assertIn("8 tested", s)
        self.assertIn("4 killed", s)
        self.assertIn("3 survived", s)
        self.assertIn("1 timed out", s)
        self.assertIn("2 on untested lines", s)

    def test_summary_omits_zero_buckets(self):
        r = mutation.Result([], selected=3, caught=3, killed=3)
        s = r.summary()
        self.assertIn("3 killed", s)
        self.assertNotIn("survived", s)
        self.assertNotIn("timed out", s)
        self.assertNotIn("untested", s)

    def test_summary_empty_when_nothing_selected(self):
        self.assertEqual(mutation.Result([]).summary(), "")


class CoverageAwarenessTests(unittest.TestCase):
    def test_uncovered_lines_skipped_and_reported(self):
        """When a coverage report says a line is not covered, the mutant is
        skipped and counted as uncovered rather than survived (#43)."""
        with TempRepo() as repo:
            runner = (
                "import test_app as t; [f() for n, f in vars(t).items() if n.startswith('test_')]"
            )
            command = f'{PY} -c "{runner}"'
            repo.write(
                ".clerk/config.toml",
                f"[mutation]\ntest_command = {json.dumps(command)}\n",
            )
            repo.git("checkout", "-q", "-b", "feature")
            repo.write("app.py", CODE)
            repo.write("test_app.py", STRONG_TEST)
            # Coverage report that says line 2 of app.py is NOT covered.
            repo.write(
                "coverage.xml",
                '<?xml version="1.0" ?>\n<coverage><packages><package>'
                '<classes><class filename="app.py"><lines>'
                '<line number="1" hits="1"/>'
                '<line number="2" hits="0"/>'
                "</lines></class></classes></package></packages></coverage>",
            )
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "feature")
            changes = [FileChange("app.py", added=[(2, "    return age >= 18")])]
            result = mutation.run(repo.root, load(repo.root), changes)
            self.assertEqual(result.uncovered, 1)
            self.assertEqual(result.killed, 0)
            self.assertEqual(result.survived, 0)
            uncov_findings = [f for f in result.findings if "no test covers" in f.message]
            self.assertEqual(len(uncov_findings), 1)
            self.assertIn("app.py:2", uncov_findings[0].message)
            self.assertEqual(uncov_findings[0].path, "app.py")
            self.assertEqual(uncov_findings[0].line, 2)

    def test_stale_report_omitting_line_still_runs_mutant(self):
        """A report that covers app.py but omits the mutated line (stale
        report, new code) must still run the mutant, not skip it (#43)."""
        with TempRepo() as repo:
            runner = (
                "import test_app as t; [f() for n, f in vars(t).items() if n.startswith('test_')]"
            )
            command = f'{PY} -c "{runner}"'
            repo.write(
                ".clerk/config.toml",
                f"[mutation]\ntest_command = {json.dumps(command)}\n",
            )
            repo.git("checkout", "-q", "-b", "feature")
            repo.write("app.py", CODE)
            repo.write("test_app.py", STRONG_TEST)
            # Report covers app.py line 1 only; line 2 is absent (stale).
            repo.write(
                "coverage.xml",
                '<?xml version="1.0" ?>\n<coverage><packages><package>'
                '<classes><class filename="app.py"><lines>'
                '<line number="1" hits="1"/>'
                "</lines></class></classes></package></packages></coverage>",
            )
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "feature")
            changes = [FileChange("app.py", added=[(2, "    return age >= 18")])]
            result = mutation.run(repo.root, load(repo.root), changes)
            self.assertEqual(result.killed, 1)
            self.assertEqual(result.uncovered, 0)

    def test_no_coverage_report_runs_all_mutants(self):
        """Without a coverage report, all mutants run normally."""
        with TempRepo() as repo:
            runner = (
                "import test_app as t; [f() for n, f in vars(t).items() if n.startswith('test_')]"
            )
            command = f'{PY} -c "{runner}"'
            repo.write(
                ".clerk/config.toml",
                f"[mutation]\ntest_command = {json.dumps(command)}\n",
            )
            repo.git("checkout", "-q", "-b", "feature")
            repo.write("app.py", CODE)
            repo.write("test_app.py", STRONG_TEST)
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "feature")
            changes = [FileChange("app.py", added=[(2, "    return age >= 18")])]
            result = mutation.run(repo.root, load(repo.root), changes)
            self.assertEqual(result.uncovered, 0)
            self.assertEqual(result.killed, 1)


if __name__ == "__main__":
    unittest.main()
