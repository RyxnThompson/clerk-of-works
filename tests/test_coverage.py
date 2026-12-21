import contextlib
import io
import os
import unittest
import xml.etree.ElementTree as ET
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
NOT_MEASURED = (
    "coverage not checked: the report measures {} of its {} changed code lines;"
    " the rest are excluded, or the report is of other code"
)
OTHER_LANGUAGE = (
    "coverage not checked: the report measures none of its changed lines,"
    " and Clerk cannot tell code from comments in this language"
)
AMBIGUOUS = "coverage not checked: it matches more than one report entry or file ({})"
LCOV = "TN:\nSF:/abs/web/src/util.ts\nDA:1,1\nDA:2,0\nDA:3,4\nend_of_record\n"


def _cobertura(covered: range, missed: range) -> str:
    rows = [f'<line number="{n}" hits="1"/>' for n in covered]
    rows += [f'<line number="{n}" hits="0"/>' for n in missed]
    return COBERTURA.format(lines="".join(rows))


def _change(path: str, lines: range | list[int]) -> FileChange:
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

    def test_reads_a_report_saved_with_a_byte_order_mark(self):
        report = self._load("\ufeff" + _cobertura(range(1, 3), range(3, 4)), "coverage.xml")
        self.assertEqual(report["app/core.py"], {1: True, 2: True, 3: False})

    def test_rejects_a_report_in_a_format_it_does_not_know(self):
        for text in ("<html><body>coverage</body></html>", "", "{}\n", "TN:\nend_of_record\n"):
            with self.subTest(text=text), self.assertRaises(coverage.ReportError):
                self._load(text, "coverage.xml")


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
        changes = [_change("src/app/core.py", range(1, 2)), _change("src/app/new.py", range(1, 3))]
        [finding] = coverage.diff_coverage(changes, report, self.config)
        self.assertEqual((finding.severity, finding.path), ("block", "src/app/new.py"))

    def _missing(self, report: dict, *changes: FileChange) -> list[tuple[str, str, int]]:
        found = coverage.diff_coverage(list(changes), report, self.config)
        return [(f.path, f.severity, f.line) for f in found]

    def test_missing_file_matches_longer_and_absolute_report_keys(self):
        for key in ("src/app/core.py", "/ci/work/app/core.py", "./app/core.py"):
            with self.subTest(key=key):
                self.assertEqual(
                    self._missing(
                        {key: {1: True}},
                        _change("app/core.py", range(1, 2)),
                        FileChange("app/new.py", added=[(3, "x = 1")]),
                    ),
                    [("app/new.py", "block", 3)],
                )

    def test_missing_file_only_blocks_in_exactly_the_same_folder(self):
        report = {"app/core.py": {1: True}}
        self.assertEqual(
            self._missing(report, _change("app/core.py", [1]), _change("tools/app/gen.py", [1, 2])),
            [("tools/app/gen.py", "warn", 1)],
        )

    def test_missing_file_without_an_anchor_only_warns(self):
        # No changed file is in the report and none of its keys exist here: the root is unknown.
        self.assertEqual(
            self._missing({"app/core.py": {1: True}}, _change("app/new.py", range(1, 3))),
            [("app/new.py", "warn", 1)],
        )

    def test_missing_file_anchored_by_a_report_key_on_disk(self):
        self.config.root.joinpath("app").mkdir()
        self.config.root.joinpath("app/core.py").write_text("x = 1\n")
        self.assertEqual(
            self._missing({"/ci/app/core.py": {1: True}}, _change("app/new.py", range(1, 3))),
            [("app/new.py", "block", 1)],
        )

    def test_files_coverage_tools_never_list_only_warn(self):
        report = {"src/foo.ts": {1: True}, "pkg/run.go": {1: True}}
        anchors = [_change("src/foo.ts", range(1, 2)), _change("pkg/run.go", range(1, 2))]
        types = FileChange(
            "src/shapes.ts",
            added=[
                (1, "import type { A } from './a';"),
                (2, "export interface B {"),
                (3, "  name: string;"),
                (4, "}"),
                (5, "export type C = A | B;"),
            ],
        )
        doc = FileChange("pkg/doc.go", added=[(1, "// Package pkg is a demo."), (2, "package pkg")])
        dts = FileChange("src/types.d.ts", added=[(1, "export const x: number;")])
        self.assertEqual(
            self._missing(report, *anchors, types, doc, dts),
            [(path, "warn", 1) for path in ("src/shapes.ts", "pkg/doc.go", "src/types.d.ts")],
        )

    def test_runnable_ts_and_go_still_block(self):
        report = {"src/foo.ts": {1: True}, "pkg/run.go": {1: True}}
        anchors = [_change("src/foo.ts", range(1, 2)), _change("pkg/run.go", range(1, 2))]
        ts = FileChange("src/real.ts", added=[(1, "export type A = 1;"), (2, "export const b = 2")])
        go = FileChange("pkg/real.go", added=[(1, "package pkg"), (2, "func F() int { return 1 }")])
        self.assertEqual(
            self._missing(report, *anchors, ts, go),
            [("src/real.ts", "block", 1), ("pkg/real.go", "block", 1)],
        )

    def _config_findings(
        self, path: str, text: str, added: list[int], removed: tuple[str, ...] = ()
    ) -> list[tuple[str, int]]:
        self.config.root.joinpath(path).write_text(text)
        lines = text.splitlines()
        change = FileChange(path, added=[(n, lines[n - 1]) for n in added], removed=[*removed])
        found = coverage.diff_coverage([change], {}, self.config)
        return [(f.severity, f.line) for f in found]

    def test_warns_on_an_omit_added_in_coverage_settings(self):
        rc = "[run]\nsource = app\nomit =\n    app/old/*\n    app/feature/*\n"
        self.assertEqual(self._config_findings(".coveragerc", rc, [5]), [("warn", 5)])
        self.assertEqual(self._config_findings(".coveragerc", rc, [2]), [])
        toml = '[tool.ruff]\nexclude = ["build"]\n[tool.coverage.report]\n'
        toml += 'exclude_also = [\n  "def debug",\n]\n'
        self.assertEqual(self._config_findings("pyproject.toml", toml, [2, 5]), [("warn", 5)])
        jest = "module.exports = {\n  coveragePathIgnorePatterns: ['/x/'],\n"
        jest += "  testEnvironment: 'node',\n};\n"
        self.assertEqual(
            self._config_findings("jest.config.js", jest, [2, 3]), [("warn", 2), ("warn", 2)]
        )
        nyc = '{\n  "exclude": [\n    "src/feature/**"\n  ]\n}\n'
        self.assertEqual(self._config_findings(".nycrc.json", nyc, [3]), [("warn", 3)])
        found = coverage.diff_coverage(
            [FileChange(".coveragerc", added=[(1, "[run]"), (2, "omit = app/x.py")])],
            {},
            self.config,
        )
        self.assertEqual(
            [(f.rule, f.severity, f.path, f.line, f.message, f.fix) for f in found],
            [
                (
                    "diff-coverage",
                    "warn",
                    ".coveragerc",
                    2,
                    "coverage exclusion added in coverage settings, so this code is never measured",
                    "remove it, or have a person agree the exclusion in review",
                )
            ],
        )

    def test_blank_line_in_coverage_settings_is_not_an_exclusion(self):
        rc = "[run]\nomit = tests/*\n\n[report]\n"
        self.assertEqual(self._config_findings(".coveragerc", rc, [3]), [])

    def test_comment_in_coverage_settings_is_not_an_exclusion(self):
        rc = "[run]\nomit = tests/*\n# keep tests out of the numbers\n"
        self.assertEqual(self._config_findings(".coveragerc", rc, [3]), [])

    def test_closing_brackets_in_coverage_settings_are_not_an_exclusion(self):
        nyc = '{\n  "exclude": [\n    "src/old/**"\n  ]\n}\n'
        self.assertEqual(self._config_findings(".nycrc.json", nyc, [4, 5]), [])

    def test_narrowing_an_omit_is_not_an_exclusion(self):
        rc = "[run]\nomit = tests/*\n"
        removed = ("omit = tests/*, app/*",)
        self.assertEqual(self._config_findings(".coveragerc", rc, [2], removed), [])

    def test_entry_added_beside_existing_ones_is_still_reported(self):
        rc = "[run]\nomit = tests/*, app/*\n"
        removed = ("omit = tests/*",)
        self.assertEqual(self._config_findings(".coveragerc", rc, [2], removed), [("warn", 2)])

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
        report = {"app/core.py": {n: True for n in range(1, 11)}, "web/util.ts": {4: True}}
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
            "// LCOV_EXCL" + "_BR_LINE",
            "// GCOVR_EXCL" + "_BR_START",
            "[ExcludeFromCode" + "Coverage]",
            "@javax.annotation." + "Generated",
        ]
        changes = [FileChange("app/core.py", added=[(n, m) for n, m in enumerate(markers, 1)])]
        findings = coverage.diff_coverage(changes, {"app/core.py": {}}, self.config)
        exclusions = [f for f in findings if f.message.startswith("coverage exclusion")]
        self.assertEqual([f.line for f in exclusions], list(range(1, 12)))

    def _judge(self, files: dict, report: dict, changed: dict, sources=()) -> list[tuple]:
        with TempRepo() as repo:
            for rel, text in files.items():
                repo.write(rel, text)
            repo.git("add", "-A")
            report = coverage.Report(report)
            report.sources = sources
            changes = [
                FileChange(rel, added=[(n, files[rel].splitlines()[n - 1]) for n in numbers])
                for rel, numbers in changed.items()
            ]
            found = coverage.diff_coverage(changes, report, load(repo.root))
        return [(f.severity, f.path, f.line, f.message) for f in found]

    def test_later_lines_of_a_measured_python_statement_are_measured(self):
        # Line sets as coverage.py 7.18.0 records them: each statement's first line only.
        module = (
            'S = (\n    ".py",\n    ".js",\n)\nx = max(\n    1,\n    2,\n)\n\n\ndef f():\n'
            "    return (\n        1\n        + 2\n    )\n"
        )
        report = {"m.py": {1: True, 5: True, 11: True, 12: True}}
        for line in (3, 6, 14):
            with self.subTest(line=line):
                self.assertEqual(self._judge({"m.py": module}, report, {"m.py": [line]}), [])

    def test_a_line_coverage_py_excludes_is_not_checked(self):
        # coverage.py 7.18.0 leaves an `if TYPE_CHECKING:` block out of the report.
        module = "from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    from os import path\n"
        found = self._judge({"t.py": module}, {"t.py": {1: True}}, {"t.py": [4]})
        self.assertEqual(found, [("warn", "t.py", 4, NOT_MEASURED.format(0, 1))])

    def test_python_code_starting_with_a_marker_character_is_code(self):
        module = "*a, b = range(3)\n--counter.value\n'''x''' if print(1) else None\n"
        found = self._judge({"a.py": module}, {"a.py": {}}, {"a.py": [1, 2, 3]})
        self.assertEqual(found, [("warn", "a.py", 1, NOT_MEASURED.format(0, 3))])

    def test_other_languages_with_nothing_measured_are_not_checked(self):
        files = {
            "app/f.go": "\tx := 1\n" * 10,
            "app/V.swift": "let x = 1\n" * 3,
            "web/a.js": "/* step 1 */ globalThis.total = 1;\n;(function () {})()\n",
            "src/lib.rs": "#[inline] pub fn f() -> i32 { 1 }\n",
        }
        report = {rel: {} for rel in files}
        changed = {rel: range(1, len(text.splitlines()) + 1) for rel, text in files.items()}
        found = self._judge(files, report, changed)
        self.assertEqual(found, [("warn", rel, 1, OTHER_LANGUAGE) for rel in files])

    def test_lcov_and_jacoco_entries_with_no_changed_line_measured_are_not_checked(self):
        lcov = coverage._lcov("SF:web/util.js\nDA:1,1\nend_of_record\n")
        jacoco = coverage._jacoco(ET.fromstring(JACOCO))
        for rel, report in (("web/util.js", lcov), ("gov/app/Core.java", jacoco)):
            with self.subTest(rel=rel):
                found = self._judge({rel: "x\n" * 9}, report, {rel: [9]})
                self.assertEqual(found, [("warn", rel, 9, OTHER_LANGUAGE)])

    def test_each_file_is_judged_on_its_own(self):
        files = {"a.py": "x = 1\n" * 5, "b.py": "y = 2\n" * 30}
        report = {"a.py": dict.fromkeys(range(1, 6), True), "b.py": {}}
        found = self._judge(files, report, {"a.py": range(1, 6), "b.py": range(1, 31)})
        self.assertEqual(found, [("warn", "b.py", 1, NOT_MEASURED.format(0, 30))])

    def test_an_entry_is_credited_only_when_its_match_is_unique(self):
        code = "x = 1\n" * 10
        covered, untested = dict.fromkeys(range(1, 11), True), dict.fromkeys(range(1, 11), False)
        two_entries = {"/ci/other/src/index.py": covered, "/ci/mine/src/index.py": untested}
        both = {"pkg/a/src/index.py": code, "pkg/b/src/index.py": code}
        cases = [
            ({"src/index.py": code}, two_entries, "src/index.py", (), list(two_entries)),
            (both, {"src/index.py": covered}, "pkg/a/src/index.py", (), list(both)),
            (both, {"index.py": covered}, "pkg/b/src/index.py", ("pkg/a/src", "pkg/b/src"),
             ["pkg/a/src/index.py"]),
        ]  # fmt: skip
        for files, report, rel, sources, rivals in cases:
            with self.subTest(rel=rel, sources=sources):
                found = self._judge(files, report, {rel: range(1, 11)}, sources)
                message = AMBIGUOUS.format(", ".join(rivals))
                self.assertEqual(found, [("warn", rel, 1, message)])

    def test_warns_when_the_report_is_older_than_the_head_commit(self):
        with TempRepo() as repo:
            path = repo.write("coverage.xml", _cobertura(range(1, 11), range(0)))
            repo.write("app/core.py", "x = 1\n" * 10)
            repo.git("add", "app")
            repo.git("commit", "-q", "-m", "core")
            os.utime(path, (1_000_000_000, 1_000_000_000))
            report = coverage.load_report(path)
            [stale] = coverage.diff_coverage(
                [_change("app/core.py", range(1, 11))], report, load(repo.root)
            )
        self.assertEqual((stale.severity, stale.path), ("warn", "coverage.xml"))
        self.assertRegex(
            stale.message,
            r"^coverage report coverage\.xml was written \d+ h before the head commit,"
            r" so it may not measure this code$",
        )

    def test_lines_python_makes_no_code_for_need_no_measuring(self):
        # Fully tested; coverage.py 7.18.0 records lines 1, 4, 9, 10 and 12 only.
        module = "COUNT = 0\n\n\ndef bump():\n" + (
            '    """Say\n    more."""\n    # n\n    global COUNT\n    COUNT += 1\n'
            "    while False:\n        pass\n    return COUNT\n"
        )
        report = {"g.py": dict.fromkeys((1, 4, 9, 10, 12), True)}
        self.assertEqual(self._judge({"g.py": module}, report, {"g.py": range(1, 13)}), [])

    def test_a_kind_of_file_the_report_does_not_measure_needs_no_coverage(self):
        files = dict.fromkeys(("scripts/run.sh", "db/m.sql", "docs/a.jpeg", "app/core.pyi"), "x\n")
        changed = {"a.py": range(1, 6), **dict.fromkeys(files, (1,))}
        files["a.py"] = "x = 1\n" * 5
        report = {"a.py": dict.fromkeys(range(1, 6), True)}
        self.assertEqual(self._judge(files, report, changed), [])
        report["tools/old.sh"] = {1: True}  # the report measures shell scripts
        reason = "the report does not list it, though it lists other files of its kind"
        found = self._judge(files, report, changed)
        self.assertEqual(found, [("warn", "scripts/run.sh", 1, f"coverage not checked: {reason}")])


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
