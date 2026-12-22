"""The list of eval cases, and a case for every rule (#286)."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import evals.__main__ as evals_main
from evals import index, runner

from clerk_of_works.rules import RULES

# Expected by cases but not in rules.py: the runner makes it up for multi-branch cases.
NOT_RULES = {"scope-overlap"}

# Rules with no case that catches them, each with why the runner cannot make one.
EXCEPTIONS = {
    "mutation": "only `clerk mutate` reports it, and no kind of case runs that",
    "overlap": "only `clerk overlap` and the pre-push `overlap` step report it; a push case "
    "has no other branch on a remote, and multi-branch cases do not call it",
    "dependency-missing": "'does not exist' needs a registry to say so, and a case must not "
    "depend on the network",
    "dependency-new": "needs a registry's release dates, and a case must not depend on the network",
    "security-issue": "only Semgrep finds these, and a case must pass where it may be missing: "
    "CI's Windows job installs without it",
}

HOW_TO_REFRESH = (
    "If the change to the cases is meant, run `python -m evals --write-index` and commit "
    "the list. A removed or changed line has to be explained in the pull request."
)


def rule_problems(cases, rules, exceptions) -> list[str]:
    """What stops every rule having a case that catches it. A known gap catches nothing."""
    caught = {rule for case in cases if not case.known_gap for rule in case.expect}
    expected = {rule for case in cases for rule in case.expect}
    problems = [f"{r}: no case catches it" for r in sorted(set(rules) - caught - set(exceptions))]
    problems += [
        f"{r}: has a case now, remove its exception" for r in sorted(caught & set(exceptions))
    ]
    problems += [f"{r}: excepted but not a rule" for r in sorted(set(exceptions) - set(rules))]
    problems += [
        f"{r}: expected by a case but not a rule" for r in sorted(expected - set(rules) - NOT_RULES)
    ]
    return problems


class RuleCoverageTests(unittest.TestCase):
    def test_every_rule_has_a_case_that_catches_it(self):
        self.assertEqual(rule_problems(runner.load_cases(), RULES, EXCEPTIONS), [])

    def test_a_known_gap_does_not_count(self):
        gap = runner.Case("g", "d", "commit", expect=["secrets"], known_gap="why")
        self.assertEqual(rule_problems([gap], ["secrets"], {}), ["secrets: no case catches it"])
        self.assertEqual(rule_problems([gap], ["secrets"], {"secrets": "g is a gap"}), [])

    def test_an_exception_that_gains_a_case_fails(self):
        case = runner.Case("c", "d", "commit", expect=["secrets"])
        problems = rule_problems([case], ["secrets"], {"secrets": "old reason"})
        self.assertEqual(problems, ["secrets: has a case now, remove its exception"])

    def test_names_that_are_not_rules_are_refused_except_scope_overlap(self):
        case = runner.Case("c", "d", "multi-branch", expect=["scope-overlap", "secrts"])
        self.assertEqual(
            rule_problems([case], [], {"gone": "reason"}),
            ["gone: excepted but not a rule", "secrts: expected by a case but not a rule"],
        )


CASE = 'description = "d"\nexpect = [{ rule = "secrets", message_contains = "{TODO}" }]\n'


class IndexTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.case("b.toml", CASE)
        self.case("a.toml", 'description = "d"\nkind = "hook"\nexpect = []\n')
        index.write(self.folder)
        self.listed = (self.folder / "index.txt").read_bytes()
        self.line_a = "a.toml hook expect=[]"
        self.line_b = (
            'b.toml commit expect=["secrets"] pins={"secrets": {"message_contains": "{TODO}"}}'
        )

    def case(self, name: str, text: str) -> None:
        (self.folder / name).write_text(text, encoding="utf-8")

    def put(self, *lines: str) -> None:
        (self.folder / "index.txt").write_text("".join(f"{x}\n" for x in lines), encoding="utf-8")

    def assert_problems(self, *lines: str) -> None:
        head = "evals/cases/index.txt does not match evals/cases/:"
        expected = "\n".join([head, *(f"  {x}" for x in lines), HOW_TO_REFRESH])
        self.assertEqual(index.problems(self.folder), expected)

    def test_the_committed_list_matches_the_committed_cases(self):
        if found := index.problems():  # assertEqual would cut a long message off
            self.fail(found)

    def test_the_committed_list_check_names_every_case_however_many_are_gone(self):
        names = [f"gone-{n:02}.toml" for n in range(25)]
        self.put(self.line_a, self.line_b, *(f"{name} commit expect=[]" for name in names))
        with mock.patch.object(index, "CASES", self.folder), self.assertRaises(AssertionError) as e:
            self.test_the_committed_list_matches_the_committed_cases()
        said = str(e.exception)
        self.assertEqual([name for name in names if name not in said], [])
        self.assertIn(HOW_TO_REFRESH, said)

    def test_the_written_list_is_sorted_with_unfilled_placeholders(self):
        self.assertEqual(self.listed, f"{self.line_a}\n{self.line_b}\n".encode())
        self.assertEqual(index.problems(self.folder), "")

    def test_windows_line_endings_are_accepted(self):
        (self.folder / "index.txt").write_bytes(self.listed.replace(b"\n", b"\r\n"))
        self.assertEqual(index.problems(self.folder), "")

    def test_names_sort_by_character_on_every_platform(self):
        self.case("C.toml", 'description = "d"\nexpect = []\n')
        self.assertEqual(index.build(self.folder)[0].split()[0], "C.toml")

    def test_a_deleted_case_is_named(self):
        (self.folder / "a.toml").unlink()
        self.assert_problems(f"listed, but no such case: {self.line_a}")

    def test_a_renamed_case_is_named_both_ways(self):
        (self.folder / "a.toml").rename(self.folder / "c.toml")
        self.assert_problems(
            f"listed, but no such case: {self.line_a}",
            "case not in the list: c.toml hook expect=[]",
        )

    def test_an_emptied_case_is_named(self):
        self.case("a.toml", "")
        self.assert_problems(
            f"differs: listed {self.line_a}",
            "         case is a.toml incomplete: no description or expect",
        )

    def test_a_broken_case_is_named(self):
        self.case("a.toml", "expect = [")
        self.assert_problems(f"differs: listed {self.line_a}", "         case is a.toml unreadable")

    def test_changed_rules_pins_and_known_gap_notes_are_named(self):
        changes = {
            'expect = ["secrets"]\n': 'b.toml commit expect=["secrets"]',
            'expect = [{ rule = "secrets", message_contains = "x" }]\n': (
                'b.toml commit expect=["secrets"] pins={"secrets": {"message_contains": "x"}}'
            ),
            CASE.split("\n")[1] + '\nknown_gap = "later"\n': self.line_b + ' known_gap="later"',
        }
        for text, line in changes.items():
            with self.subTest(text):
                self.case("b.toml", f'description = "d"\n{text}')
                self.assert_problems(f"differs: listed {self.line_b}", f"         case is {line}")

    def test_a_duplicate_line_is_named(self):
        self.put(self.line_a, self.line_a, self.line_b)
        self.assert_problems(f"listed more than once: {self.line_a}")

    def test_an_unsorted_list_or_a_blank_line_is_refused(self):
        for lines in ([self.line_b, self.line_a], [self.line_a, "", self.line_b]):
            with self.subTest(lines):
                self.put(*lines)
                self.assert_problems("the lines are out of order, or there is a blank one")

    def test_a_missing_list_names_every_case(self):
        (self.folder / "index.txt").unlink()
        self.assert_problems(
            f"case not in the list: {self.line_a}", f"case not in the list: {self.line_b}"
        )

    def test_rewriting_says_what_went_and_that_it_needs_explaining(self):
        (self.folder / "a.toml").unlink()
        self.assertEqual(
            index.write(self.folder),
            "Wrote evals/cases/index.txt: 1 cases.\n"
            f"  removed: {self.line_a}\n"
            "A removed or changed line has to be explained in the pull request.",
        )
        self.assertEqual(index.problems(self.folder), "")

    def _main(self, args: list[str], load) -> tuple[int, str]:
        out = io.StringIO()
        with (
            mock.patch.object(index, "CASES", self.folder),
            mock.patch.object(evals_main, "load_cases", load),
            contextlib.redirect_stdout(out),
        ):
            status = evals_main.main(args)
        return status, out.getvalue()

    def test_python_m_evals_fails_when_the_list_disagrees(self):
        self.assertEqual(self._main([], lambda: [])[0], 0)
        (self.folder / "a.toml").unlink()
        status, out = self._main([], lambda: [])
        self.assertEqual(status, 1)
        self.assertTrue(out.endswith(f"\n{index.problems(self.folder)}\n"), out)

    def test_the_list_is_reported_even_when_the_cases_cannot_load(self):
        (self.folder / "a.toml").unlink()
        out = io.StringIO()
        broken = mock.patch.object(evals_main, "load_cases", side_effect=KeyError("x"))
        cases = mock.patch.object(index, "CASES", self.folder)
        with broken, cases, contextlib.redirect_stdout(out), self.assertRaises(KeyError):
            evals_main.main([])
        self.assertIn(self.line_a, out.getvalue())

    def test_python_m_evals_write_index_rewrites_the_list(self):
        (self.folder / "a.toml").unlink()
        status, out = self._main(["--write-index"], None)
        first = "Wrote evals/cases/index.txt: 1 cases."
        self.assertEqual((status, out.splitlines()[0]), (0, first))
        self.assertEqual(index.problems(self.folder), "")


if __name__ == "__main__":
    unittest.main()
