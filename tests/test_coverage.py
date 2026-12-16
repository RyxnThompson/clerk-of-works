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
