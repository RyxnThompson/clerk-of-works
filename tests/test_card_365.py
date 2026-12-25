"""The card for issue #365 (work/365/card.md), as tests. Each marked test fails today because
`tools.loop.evidence` has no `carry`; the marks come off in the pull request that builds it.

The command runs over a small repository in a temporary folder. Its steps are stand-ins that count
their runs, and so is what the platform answers. Nothing reaches the network, so all of it runs on
Windows too."""

import tomllib
import unittest
from pathlib import Path
from unittest import mock

from tools.loop import evidence_steps, wait
from tools.loop_guard import rules

from tests import test_loop_evidence_compare as base
from tests.test_loop_evidence import TEXT

until_built = unittest.expectedFailure
LOOP = Path(__file__).resolve().parents[1] / "tools" / "loop"
STEPS = ("lint", "check-branch", "evals", "coverage", "base", "mutation", "size", "catches")
REVIEWER = STEPS[:5]  # what reviewer.md has a reviewer run
SHOWN = "matches: only main was added since; the result itself was not measured here"
LEFT = "test=ci lint=pass check-branch=pass evals=pass coverage=ci"
FOUND = "1 of 3 not noticed"  # what the stand-in for the mutation step finds
OURS, THEIRS = "src/app.py", "src/theirs.py"  # changed by the branch, and by main
MAIN = "refs/remotes/origin/main"
DEFINES = (".github/workflows/any.yml", ".mise/config.toml", "mise.local.toml", "pyproject.toml",
           ".coveragerc", "tools/run_tests.py")  # fmt: skip
SETTINGS = {
    "carried": ["mutation"],
    "defining": [
        *(".github/**", ".mise/**", "mise/**", ".config/mise/**", ".config/mise.toml"),
        *("mise.toml", ".mise.toml", "mise.*.toml", ".mise.*.toml"),
        *(".tool-versions", ".python-version", "pyproject.toml", "uv.lock", "uv.toml"),
        *(".coveragerc", "setup.cfg", "tox.ini", "tools/run_tests.py"),
    ],
    "ci": {
        "test": ["test (3.11)", "test (3.12)", "test (3.13)", "windows"],
        "coverage": ["clerk"],
    },
}


class CarryTests(base.CompareCase):
    def setUp(self):
        super().setUp()
        self.mutated, self.fine, self.checks = 0, True, []
        change = mock.patch.dict(evidence_steps.STEPS, mutation=self.mutation)
        change.start()
        self.addCleanup(change.stop)
        self.repo.git("checkout", "-q", "-B", "work")

    def mutation(self, _):
        self.mutated += 1
        return evidence_steps.Outcome(self.fine, "mutate", "out", FOUND, ran_only=True)

    def read(self, path):
        """What the platform says: the pull request, or the checks on its newest commit."""
        if "/check-runs" not in path:
            return self.answer
        if isinstance(self.checks, Exception):
            raise self.checks
        mine = self.checks if f"commits/{self.head()}/" in path else []
        return {"total_count": len(mine), "check_runs": mine}

    # --- what happens to the branch ---

    def save(self, path, text, message="change"):
        self.repo.stage(path, text)
        self.repo.git("commit", "-q", "-m", message)

    def main_moves(self, path=THEIRS, text="y = 1\n"):
        """Main gets a commit of its own, and the branch does not have it yet."""
        self.repo.git("checkout", "-q", "--detach", MAIN)
        self.save(path, text)
        self.repo.git("update-ref", MAIN, "HEAD")
        self.repo.git("checkout", "-q", "work")

    def bring_in(self, *options):
        self.repo.git("merge", "-q", "--no-edit", *options, MAIN)

    def handed_over(self, *steps):
        """The commit that was handed over, with every step measured on it, or only these."""
        self.measure(*(steps or STEPS))
        return self.head()

    # --- what is asked ---

    def carry(self, line, source):
        try:
            return self.call("carry", "--from", source)
        except SystemExit:
            return self.fail(f"{line}: the command does not take `carry --from <commit>`")

    def assert_refused(self, line, source, *words):
        """Nothing is carried, and both long steps then run as usual."""
        code, out, err = self.carry(line, source)
        self.assertEqual((2, ""), (code, out), f"{line}: refused, and nothing on standard output")
        self.assertTrue(err.startswith("evidence: refused: nothing is carried"), f"{line}: {err}")
        for word in words:
            self.assertIn(word, err, f"{line}: why")
        for step in ("coverage", "mutation"):
            self.assertIn("| did not run |", self.row(step), f"{line}: {step}")
        before = self.runs(), self.mutated
        self.measure("coverage", "mutation")
        self.assertEqual((before[0] + 1, before[1] + 1), (self.runs(), self.mutated), line)

    def block(self):
        return rules.blocks_in(self.call(*TEXT)[1], "loop-report")[0]

    def described(self, **changed):
        """The pull request's description, with the block that `text` writes."""
        return base.described(self.block() | {"head": self.head()} | changed)

    def claimed(self, source):
        """What `compare` says of a block whose mutation result is from this commit."""
        self.pull(self.described(gates=LEFT, carried=f"mutation from {source}"))
        code, out, _ = self.call("compare", "--pull", "6")
        said = dict(line.split(": ", 1) for line in out.splitlines())
        self.assertIn("carried", said, "S1: `compare` checks the field")
        return code, said

    def settings(self, line):
        file = LOOP / "carry.toml"
        self.assertTrue(file.is_file(), f"{line}: tools/loop/carry.toml holds every name")
        return tomllib.loads(file.read_text(encoding="utf-8"))

    # --- the card ---

    @until_built
    def test_e1_a_round_that_only_brought_main_in_runs_neither_long_step_again(self):
        source = self.handed_over()
        self.main_moves()
        self.bring_in()
        code, out, _ = self.carry("E1", source)
        wanted = f"ci: coverage, test\ncarried: mutation from {source}\n"
        self.assertEqual((0, wanted), (code, out), "E1: what it says")
        self.assertEqual((0, wanted), self.carry("E1", source)[:2], "E1: and again, if asked twice")
        before = self.runs(), self.mutated
        self.measure("coverage", "mutation")
        self.assertEqual(before, (self.runs(), self.mutated), "E1: neither runs again")
        self.measure("lint", "check-branch", "evals", "base", "size", "catches")
        self.assertGreater(self.runs(), before[0], "E1: the short steps do run")
        self.assertIn(source, self.row("mutation"), "E1: the text names the commit")
        self.assertIn(FOUND, self.row("mutation"), "E1: and what was found there")
        fields = self.block()
        self.assertEqual(LEFT, fields["gates"], "E1: the gates")
        self.assertEqual(f"mutation from {source}", fields["carried"], "E1: the field")
        self.assertEqual(0, self.call(*TEXT)[0], "E1: the text is whole")

    @until_built
    def test_n1_a_round_that_did_anything_else_runs_everything(self):
        source = self.handed_over()
        start = self.head(MAIN)

        def another_commit():
            self.main_moves()
            self.bring_in()
            self.save("src/more.py", "z = 1\n")

        def a_merge_that_changes_a_line():
            self.main_moves()
            self.bring_in("--no-commit")
            self.save(THEIRS, "y = 2\n")

        def the_same_file():
            self.main_moves(OURS, "x = 1\n")  # alike on both sides, so git sees no clash
            self.bring_in()

        def rebased():
            self.main_moves()
            self.repo.git("rebase", "-q", MAIN)

        def main_not_moved():
            self.commit()

        every = (another_commit, a_merge_that_changes_a_line, the_same_file, rebased)
        for case in (*every, main_not_moved):
            with self.subTest(case.__name__):
                self.repo.git("update-ref", MAIN, start)
                self.repo.git("checkout", "-q", "-B", "work", source)
                case()
                self.assert_refused(f"N1 {case.__name__}", source)

    @until_built
    def test_n2_a_step_that_did_not_pass_before_is_not_carried(self):
        measured = {
            "nothing": (),
            "only coverage": ("coverage",),
            "only mutation": ("mutation",),
            "coverage failed": ("coverage", "mutation"),
            "mutation failed": ("coverage", "mutation"),
        }
        for case, steps in measured.items():
            with self.subTest(case):
                self.commit(case)
                self.fine = case != "mutation failed"
                self.stand_in("sys.exit(1)" if case == "coverage failed" else base.SUITE)
                for step in steps:
                    self.measure(step)
                source, self.fine = self.head(), True
                self.stand_in(base.SUITE)
                self.main_moves(text=f"# {case}\n")
                self.bring_in()
                self.assert_refused(f"N2 {case}", source, source)

    @until_built
    def test_n2_a_commit_that_cannot_be_read_is_no_reason_to_carry(self):
        self.handed_over()
        self.main_moves()
        self.bring_in()
        self.assert_refused("N2", base.OTHER)

    @until_built
    def test_n3_a_branch_that_changes_its_own_ci_runs_everything(self):
        def moved_away(path):
            self.main_moves(path, "# main's\n")
            self.repo.git("checkout", "-q", "-B", "work", MAIN)
            self.repo.git("mv", path, "src/kept.yml")
            self.repo.git("commit", "-q", "-m", "moved")

        def changed(path):
            self.repo.git("checkout", "-q", "-B", "work", MAIN)
            self.save(path, "# mine\n")

        for path, change in (*((path, changed) for path in DEFINES), (DEFINES[0], moved_away)):
            with self.subTest(path, change=change.__name__):
                change(path)
                source = self.handed_over("coverage", "mutation")
                self.main_moves(text=f"# {change.__name__} {path}\n")
                self.bring_in()
                self.assert_refused("N3", source, path)
                said = self.claimed(source)[1]["carried"]
                self.assertFalse(said.startswith("matches"), f"N3: a reviewer sees it too: {said}")

    @until_built
    def test_n4_what_is_left_to_ci_counts_only_once_ci_passed_it_on_this_commit(self):
        source = self.handed_over()
        self.main_moves()
        self.bring_in()
        self.assertEqual(0, self.carry("N4", source)[0], "N4: carried")
        self.measure(*STEPS)
        shown_by = self.settings("N4")["ci"]
        body = self.described()

        def look(ends, *more):
            """`compare`, with every check that the settings name, passed unless told otherwise."""
            self.pull(body)
            names = {name for names in shown_by.values() for name in names}
            ends = [(name, ends.get(name, "success")) for name in sorted(names)] + list(more)
            self.checks = [{"name": name, "status": "completed", "conclusion": end}
                           for name, end in ends if end != "gone"]  # fmt: skip
            code, out, _ = self.call("compare", "--pull", "6")
            return code, dict(line.split(": ", 1) for line in out.splitlines())

        code, said = look({})
        self.assertEqual(0, code, f"N4: every check passed: {said}")
        self.assertTrue(said["carried"].startswith("matches"), "N4: the field is compared")
        named = [(gate, name) for gate in ("test", "coverage") for name in shown_by[gate]]
        for gate, name in named:
            for end in (None, "failure", "skipped", "neutral", "cancelled", "timed_out", "gone"):
                with self.subTest(gate=gate, name=name, end=end):
                    code, said = look({name: end})
                    self.assertEqual(1, code, f"N4: {name} ended {end}")
                    self.assertFalse(said[gate].startswith("matches"), f"N4: {said[gate]}")
                    self.assertIn(name, said[gate], "N4: it names the check")
            self.assertEqual(1, look({}, (name, "failure"))[0], f"N4: one of two {name} failed")
        others = (("gates", LEFT.replace("=ci", "=pass")), ("carried", None))
        for field, value in (*others, ("carried", f"mutation from {base.OTHER}")):
            body = self.described(**{field: value})
            self.assertEqual(1, look({})[0], f"N4: the block may not say {field}: {value}")
        self.checks = wait.ReadError("no answer")
        self.assertEqual(2, self.call("compare", "--pull", "6")[0], "N4: checks not readable")

    @until_built
    def test_n5_a_carried_result_is_always_from_where_it_was_measured(self):
        source = self.handed_over()
        self.main_moves()
        self.bring_in()
        self.assertEqual(0, self.carry("N5", source)[0], "N5: the first catch-up")
        between = self.head()
        self.main_moves("src/again.py")
        self.bring_in()
        self.assert_refused("N5", between, source)

    @until_built
    def test_e2_a_second_catch_up_carries_from_the_same_commit(self):
        source = self.handed_over()
        for name in ("one", "two"):
            self.main_moves(f"src/{name}.py")
            self.bring_in()
            self.assertEqual(0, self.carry("E2", source)[0], f"E2: catch-up {name}")
            self.assertEqual(f"mutation from {source}", self.block()["carried"], "E2: from where")

    @until_built
    def test_n6_the_code_names_no_platform_and_the_engineer_is_told_of_the_command(self):
        settings = self.settings("N6")
        self.assertEqual(SETTINGS, settings, "N6: every name, as the card lists them")
        text = "\n".join(file.read_text(encoding="utf-8") for file in LOOP.glob("evidence*.py"))
        names = {name for names in settings["ci"].values() for name in names}
        # A name of one word may be an ordinary word in the code too.
        for name in (".github", *(name for name in names if " " in name)):
            self.assertFalse(name in text, f"N6: {name} belongs in the settings")
        self.assertEqual(1, text.count("check-runs"), "N6: one place asks for a commit's checks")
        told = (LOOP / "engineer.md").read_text(encoding="utf-8")
        self.assertIn(
            "tools.loop.evidence carry --checkout <path> --from <full commit>)", told, "N6: step 14"
        )

    @until_built
    def test_s1_a_reviewer_who_carried_nothing_can_check_the_claim(self):
        start = self.head()
        self.commit()
        source = self.head()
        self.main_moves()
        self.bring_in()
        for steps in (REVIEWER, STEPS):  # a reviewer runs no mutation, but may
            self.measure(*steps)
            code, said = self.claimed(source)
            self.assertEqual((0, SHOWN), (code, said["carried"]), f"S1: true, after {steps}")
            for false in (base.OTHER, self.head(), self.head(MAIN)):
                code, said = self.claimed(false)
                self.assertEqual(1, code, f"S1: untrue, after {steps}: {said}")
                self.assertFalse(said["carried"].startswith("matches"), f"S1: {said}")
        self.save("src/more.py", "z = 1\n")
        self.measure(*REVIEWER)
        for false in (source, start):
            self.assertEqual(1, self.claimed(false)[0], "S1: more than main was added")
        self.commit()
        self.stand_in("sys.exit(1)")
        self.measure(*STEPS)
        said = self.claimed(source)[1]
        for gate in ("test", "coverage"):
            self.assertFalse(said[gate].startswith("matches"), f"S1: {gate} failed here: {said}")

    def test_s2_a_round_that_carries_nothing_is_written_as_today(self):
        self.handed_over()
        fields = self.block()
        self.assertEqual(base.GATES, fields["gates"], "S2: the gates")
        self.assertNotIn("carried", fields, "S2: no new field")


if __name__ == "__main__":
    unittest.main()
