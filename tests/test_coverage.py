import contextlib
import io
import unittest
from pathlib import Path

from clerk_of_works import cli, coverage
from clerk_of_works.config import load
from clerk_of_works.git import FileChange
from tests.helpers import TempRepo

COBERTURA = """<?xml version="1.0" ?>
<coverage><sources><source>/work/project/src</source></sources><packages><package><classes>
<class filename="app/core.py"><lines>{lines}</lines></class>
</classes></package></packages></coverage>
"""
JACOCO = """<report name="x"><package name="gov/app"><sourcefile name="Core.java">
<line nr="3" mi="0" ci="2"/><line nr="4" mi="3" ci="0"/></sourcefile></package></report>
"""
LCOV = "TN:\nSF:/abs/web/src/util.ts\nDA:1,1\nDA:2,0\nDA:3,4\nend_of_record\n"


def _cobertura(covered: range, missed: range) -> str:
    rows = [f'<line number="{n}" hits="1"/>' for n in covered]
    rows += [f'<line number="{n}" hits="0"/>' for n in missed]
    return COBERTURA.format(lines="".join(rows))


def _change(path: str, lines: range) -> FileChange:
    return FileChange(path, added=[(n, "x = 1") for n in lines])


class ReportParsingTests(unittest.TestCase):
    def _load(self, text: str, name: str) -> coverage.Report:
        with TempRepo() as repo:
            return coverage.load_report(repo.write(name, text))

    def test_reads_cobertura(self):
        report = self._load(_cobertura(range(1, 3), range(3, 4)), "coverage.xml")
        self.assertEqual(report["app/core.py"], {1: True, 2: True, 3: False})

    def test_line_counts_as_covered_if_any_entry_ran_it(self):
        # Cobertura can list a line under more than one class, e.g. nested classes.
        twice = COBERTURA.replace(
            '<class filename="app/core.py"><lines>{lines}</lines></class>',
            '<class filename="app/core.py"><lines>{lines}</lines></class>'
            '<class filename="app/core.py"><lines><line number="1" hits="0"/></lines></class>',
        )
        report = self._load(twice.format(lines='<line number="1" hits="3"/>'), "coverage.xml")
        self.assertEqual(report["app/core.py"], {1: True})

    def test_reads_jacoco(self):
        report = self._load(JACOCO, "jacoco.xml")
        self.assertEqual(report["gov/app/Core.java"], {3: True, 4: False})

    def test_reads_lcov(self):
        report = self._load(LCOV, "lcov.info")
        self.assertEqual(report["/abs/web/src/util.ts"], {1: True, 2: False, 3: True})

    def test_rejects_broken_report(self):
        with self.assertRaises(coverage.ReportError):
            self._load("<coverage><unclosed>", "coverage.xml")


class DiffCoverageTests(unittest.TestCase):
    def setUp(self):
        repo = self.enterContext(TempRepo())
        self.config = load(repo.root)

    def test_well_tested_change_passes(self):
        report = {"app/core.py": {n: True for n in range(1, 11)}}
        changes = [_change("src/app/core.py", range(1, 11))]
        self.assertEqual(coverage.diff_coverage(changes, report, self.config), [])

    def test_blocks_below_60_and_lists_untested_ranges(self):
        report = {"app/core.py": {n: n <= 2 for n in range(1, 11)}}
        [finding] = coverage.diff_coverage(
            [_change("app/core.py", range(1, 11))], report, self.config
        )
        self.assertEqual(finding.severity, "block")
        self.assertIn("20% of changed lines are tested (2/10)", finding.message)
        self.assertIn("app/core.py:3-10", finding.message)
        self.assertEqual(finding.line, 3)

    def test_warns_between_60_and_75(self):
        report = {"app/core.py": {n: n <= 7 for n in range(1, 11)}}
        [finding] = coverage.diff_coverage(
            [_change("app/core.py", range(1, 11))], report, self.config
        )
        self.assertEqual(finding.severity, "warn")

    def test_ignores_tests_tiny_changes_and_non_executable_lines(self):
        report = {"app/core.py": {1: False, 2: False}}
        changes = [
            _change("app/core.py", range(1, 30)),
            _change("tests/test_core.py", range(1, 50)),
        ]
        # Only 2 executable lines changed: below min_lines, so no judgement.
        self.assertEqual(coverage.diff_coverage(changes, report, self.config), [])

    def test_flags_code_file_missing_from_report(self):
        [finding] = coverage.diff_coverage([_change("app/new.py", range(1, 9))], {}, self.config)
        self.assertEqual((finding.severity, finding.path), ("warn", "app/new.py"))

    def test_blocks_changed_file_missing_from_a_report_of_its_kind(self):
        # A file omitted from coverage (e.g. in .coveragerc) must not slip through as a warning.
        report = {"app/core.py": {n: True for n in range(1, 11)}}
        changes = [_change("app/core.py", range(1, 11)), _change("app/new.py", range(1, 3))]
        findings = coverage.diff_coverage(changes, report, self.config)
        self.assertEqual(
            [(f.rule, f.severity, f.path, f.message) for f in findings],
            [
                (
                    "diff-coverage",
                    "block",
                    "app/new.py",
                    "not in the coverage report, so no test loads this file",
                )
            ],
        )

    def test_missing_file_of_a_kind_the_report_lacks_only_warns(self):
        # A Python report says nothing about TypeScript, so its absence proves little.
        report = {"app/core.py": {1: True}}
        changes = [_change("web/util.ts", range(1, 9))]
        [finding] = coverage.diff_coverage(changes, report, self.config)
        self.assertEqual((finding.severity, finding.path), ("warn", "web/util.ts"))

    def test_missing_file_matches_report_folders_relative_to_source_root(self):
        report = {"app/core.py": {1: True}}
        [finding] = coverage.diff_coverage(
            [_change("src/app/new.py", range(1, 3))], report, self.config
        )
        self.assertEqual((finding.severity, finding.path), ("block", "src/app/new.py"))

    def test_missing_file_in_a_folder_the_report_lacks_only_warns(self):
        # A report scoped to src/ says nothing about a helper script beside it.
        report = {"src/app/core.py": {1: True}}
        [finding] = coverage.diff_coverage(
            [_change("scripts/release.py", range(1, 9))], report, self.config
        )
        self.assertEqual((finding.severity, finding.path), ("warn", "scripts/release.py"))

    def test_off_reports_nothing(self):
        config = load(self.config.root)
        config.data["checks"]["diff-coverage"] = "off"
        changes = [
            FileChange("app/new.py", added=[(1, "x = 1  # pragma" + ": no cover")]),
        ]
        report = {"app/core.py": {1: True}}
        self.assertEqual(coverage.diff_coverage(changes, report, config), [])

    def test_reports_coverage_exclusion_added_on_changed_lines(self):
        report = {"app/core.py": {n: True for n in range(1, 11)}, "web/util.ts": {1: True}}
        pragma = "# pragma" + ": no cover"
        changes = [
            FileChange(
                "app/core.py",
                added=[(1, "def f():"), (2, f"    return 1  {pragma}"), (3, "x = 1")],
            ),
            FileChange("web/util.ts", added=[(4, "/* istanbul ignore next */")]),
            FileChange("tests/test_core.py", added=[(1, pragma)]),
            FileChange("docs/coverage.md", added=[(1, pragma)]),
        ]
        findings = coverage.diff_coverage(changes, report, self.config)
        self.assertEqual(
            [(f.rule, f.severity, f.path, f.line, f.message, f.fix) for f in findings],
            [
                (
                    "diff-coverage",
                    "warn",
                    path,
                    line,
                    "coverage exclusion added, so these lines are never measured",
                    "remove it and test the code, or say in review why it cannot be tested",
                )
                for path, line in (("app/core.py", 2), ("web/util.ts", 4))
            ],
        )

    def test_recognises_common_exclusion_markers(self):
        markers = [
            "x = 1  # pragma" + ":  no  cover",
            "/* c8 ignore next */",
            "// v8 ignore start",
            "// LCOV_EXCL" + "_LINE",
            "#[coverage" + "(off)]",
            "x = 1  # PRAGMA" + " NO COVER",
            "// GCOVR_EXCL" + "_START",
        ]
        changes = [FileChange("app/core.py", added=[(n, m) for n, m in enumerate(markers, 1)])]
        findings = coverage.diff_coverage(changes, {"app/core.py": {}}, self.config)
        self.assertEqual([f.line for f in findings], [1, 2, 3, 4, 5, 6, 7])

    def test_zero_executable_lines_does_not_divide_by_zero(self):
        report = {"app/core.py": {}}
        self.assertEqual(
            coverage.diff_coverage([_change("app/core.py", range(1, 11))], report, self.config), []
        )


class CoverageCommandTests(unittest.TestCase):
    def test_reads_default_report_and_compares_with_main(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "feature")
            repo.write("app/core.py", "".join(f"x{n} = {n}\n" for n in range(1, 11)))
            repo.git("add", "-A")
            repo.git("commit", "-q", "-m", "core")
            repo.write("coverage.xml", _cobertura(range(1, 3), range(3, 11)))
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = cli.main(["-C", str(repo.root), "coverage"])
            self.assertEqual(code, 1, out.getvalue())
            self.assertIn("diff-coverage", out.getvalue())

    def test_fails_when_a_changed_file_is_omitted_from_the_report(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "feature")
            repo.write("app/core.py", "".join(f"x{n} = {n}\n" for n in range(1, 11)))
            repo.write("app/omitted.py", "def f():\n    return 1\n")
            repo.git("add", "-A")
            repo.git("commit", "-q", "-m", "core")
            repo.write("coverage.xml", _cobertura(range(1, 11), range(0)))
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = cli.main(["-C", str(repo.root), "coverage"])
            self.assertEqual(code, 1, out.getvalue())
            self.assertIn("app/omitted.py", out.getvalue())

    def test_explains_when_no_report(self):
        with TempRepo() as repo:
            out = io.StringIO()
            with contextlib.redirect_stderr(out):
                code = cli.main(["-C", str(repo.root), "coverage", "--worktree"])
            self.assertEqual(code, 2)
            self.assertIn("no coverage report found", out.getvalue())
            self.assertFalse(Path(repo.root / "coverage.xml").exists())


if __name__ == "__main__":
    unittest.main()
