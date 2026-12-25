"""Tests for the loop's evidence command: what it refuses, runs again, keeps and writes."""

import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from tools.loop import evidence, evidence_steps
from tools.loop_guard import rules

from tests.helpers import TempRepo

BRIEF = "https://github.com/o/r/issues/5#issuecomment-9"
TEXT = ("text", "--issue", "5", "--pr", "6", "--round", "1", "--brief", BRIEF)
SUITE = 'sys.stderr.write("noise\\nRan 7 tests in 0.1s\\n\\nOK (skipped=1)\\n")'
FAILING = 'sys.stderr.write("Ran 7 tests in 0.1s\\n\\nFAILED (failures=1)\\n"); sys.exit(1)'
COUNTS_ITSELF = """\
import pathlib, sys
with pathlib.Path(__file__).with_name("ran").open("a") as log:
    log.write("x")
"""
NOT_PROOF = "This was measured on the author's machine and is not proof."


class EvidenceCase(unittest.TestCase):
    """A branch with one commit on origin/main, and a stand-in for `mise run`."""

    @classmethod
    def setUpClass(cls):
        cls.made = TempRepo()
        cls.addClassCleanup(cls.made.__exit__)
        cls.made.stage(".gitignore", "*.log\n__pycache__/\n.coverage\ncoverage.xml\n")
        cls.made.stage("src/clerk_of_works/__init__.py", "")
        cls.made.git("commit", "-q", "-m", "base")
        cls.made.git("update-ref", "refs/remotes/origin/main", "HEAD")
        cls.made.stage("src/app.py", "x = 1\n")
        cls.made.git("commit", "-q", "-m", "work")

    def setUp(self):
        self.repo = TempRepo(like=self.made)
        self.addCleanup(self.repo.__exit__)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.script = Path(folder.name) / "stand_in.py"
        self.stand_in("")
        change = mock.patch.object(evidence_steps, "MISE", (sys.executable, str(self.script)))
        change.start()
        self.addCleanup(change.stop)

    def stand_in(self, code):
        self.script.write_text(f"{COUNTS_ITSELF}{code}\n", encoding="utf-8")

    def runs(self):
        """How many times the stand-in was started."""
        log = self.script.with_name("ran")
        return len(log.read_text()) if log.exists() else 0

    def call(self, *arguments):
        """(exit code, standard output, standard error)"""
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = evidence.main([*arguments, "--checkout", str(self.repo.root)])
        return code, out.getvalue(), err.getvalue()

    def commit(self, message="more"):
        self.repo.git("commit", "-q", "--allow-empty", "-m", message)

    def head(self, ref="HEAD"):
        return self.repo.git("rev-parse", ref).strip()

    def row(self, step):
        text = self.call(*TEXT)[1]
        return next(line for line in text.splitlines() if line.startswith(f"| {step} |"))


class RefusalTests(EvidenceCase):
    def refused(self, why):
        for arguments in (("lint",), TEXT):
            self.assertEqual(self.call(*arguments), (2, "", f"evidence: refused: {why}\n"))
        self.assertEqual(self.runs(), 0)

    def test_a_changed_file_is_refused(self):
        self.repo.write("src/app.py", "x = 2\n")
        self.refused("uncommitted changes, commit them first:  M src/app.py")

    def test_a_staged_file_is_refused(self):
        self.repo.stage("src/app.py", "x = 2\n")
        self.refused("uncommitted changes, commit them first: M  src/app.py")

    def test_a_new_file_is_refused(self):
        self.repo.write("src/new.py", "")
        self.refused("uncommitted changes, commit them first: ?? src/new.py")

    def test_an_ignored_file_beside_the_code_is_refused(self):
        self.repo.write("tests/data.log", "")
        self.refused("ignored files that the commit does not hold: tests/data.log")

    def test_a_branch_with_no_commit_of_its_own_is_refused(self):
        self.repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.refused("this branch has no commit that origin/main lacks")

    def test_caches_ignored_files_elsewhere_and_task_notes_are_let_through(self):
        self.repo.write("src/__pycache__/app.pyc", "")
        self.repo.write("debug.log", "")
        self.repo.write(".clerk/state/5/progress.md", "note\n")
        self.assertEqual(self.call("lint"), (0, "lint: pass\n", ""))

    def test_a_task_note_that_is_committed_and_then_changed_is_refused(self):
        self.repo.stage(".clerk/state/5/progress.md", "note\n")
        self.commit()
        self.repo.write(".clerk/state/5/progress.md", "other\n")
        self.refused("uncommitted changes, commit them first:  M .clerk/state/5/progress.md")


class RunningTests(EvidenceCase):
    def test_a_task_passes_only_when_its_command_exits_0(self):
        self.stand_in("print('checked', sys.argv[1])")
        self.assertEqual(
            self.call("check-branch"), (0, "checked check:branch\ncheck-branch: pass\n", "")
        )
        self.stand_in("print('bad line'); sys.exit(3)")
        self.assertEqual(self.call("lint"), (1, "bad line\nlint: FAIL: exit code 3\n", ""))

    def test_only_a_pass_is_reused_and_only_for_the_same_commit(self):
        self.stand_in("sys.exit(1)")
        self.assertEqual([self.call("lint")[0] for _ in range(2)], [1, 1])
        self.assertEqual(self.runs(), 2)
        self.stand_in("print('fine')")
        said = [self.call("lint") for _ in range(2)]
        self.assertEqual((said, self.runs()), ([(0, "fine\nlint: pass\n", "")] * 2, 3))
        self.commit()
        self.assertEqual(self.row("lint"), "| lint |  | did not run |  |")
        self.call("lint")
        self.assertEqual(self.runs(), 4)

    def test_a_new_merge_base_runs_a_step_again(self):
        self.commit()
        self.call("lint")
        self.repo.git("update-ref", "refs/remotes/origin/main", "HEAD~1")
        self.call("lint")
        self.assertEqual(self.runs(), 2)

    def test_a_kept_result_that_cannot_be_read_is_run_again(self):
        self.call("lint")
        kept = next((self.repo.root / ".git" / "loop-evidence").glob("*/lint.json"))
        kept.write_text("{", encoding="utf-8")
        self.call("lint")
        self.assertEqual(self.runs(), 2)

    def test_a_result_kept_by_an_older_version_runs_again(self):
        self.call("lint")
        kept = next((self.repo.root / ".git" / "loop-evidence").glob("*/lint.json"))
        record = json.loads(kept.read_text(encoding="utf-8"))
        del record["version"]  # as the version before this one wrote it
        kept.write_text(json.dumps(record), encoding="utf-8")
        self.assertEqual(self.row("lint"), "| lint |  | did not run |  |")
        self.call("lint")
        self.assertEqual(self.runs(), 2)

    def test_a_kept_result_of_the_wrong_shape_is_run_again(self):
        self.call("lint")
        kept = next((self.repo.root / ".git" / "loop-evidence").glob("*/lint.json"))
        for text in ("{}", "[]", '"pass"', kept.read_text().replace('"facts": {}', '"facts": 1')):
            with self.subTest(text[:20]):
                kept.write_text(text, encoding="utf-8")
                before = self.runs()
                self.assertEqual(self.call("lint"), (0, "lint: pass\n", ""))
                self.assertEqual(self.runs(), before + 1)

    def test_a_step_that_hangs_is_stopped_and_fails(self):
        self.stand_in("import time; print('begun', flush=True); time.sleep(60)")
        code, out, _ = self.call("evals", "--limit", "5")
        self.assertEqual(code, 1)
        self.assertEqual(out, "begun\nevals: FAIL: it ran out of time and was stopped\n")

    def test_each_step_has_its_own_limit_and_the_option_wins(self):
        self.assertEqual(list(evidence_steps.LIMITS), list(evidence_steps.STEPS))
        given = []
        stand_in = lambda branch, name, limit: given.append(limit) or evidence._record("pass")  # noqa: E731
        with mock.patch.object(evidence, "run_step", stand_in):
            for step in evidence_steps.STEPS:
                self.call(step)
            self.call("coverage", "--limit", "7")
        self.assertEqual(given, [540, 540, 540, 1500, 540, 5400, 540, 540, 7])
        self.assertIn("540 seconds, but 1500 for coverage and 5400 for mutation.", evidence.HELP)

    def test_an_interrupted_step_has_no_result_and_runs_again(self):
        with mock.patch("clerk_of_works.gate.run_in_group", side_effect=KeyboardInterrupt):
            said = self.call("lint")
        self.assertEqual(said, (130, "", "evidence: lint was interrupted, so it has no result\n"))
        self.assertEqual(self.row("lint"), "| lint |  | interrupted |  |")
        self.assertEqual((self.call("lint")[0], self.runs()), (0, 1))

    def test_a_child_process_gets_closed_input(self):
        self.stand_in("print(repr(sys.stdin.read()))")
        self.assertEqual(self.call("lint")[1], "''\nlint: pass\n")

    def test_a_commit_made_during_a_step_fails_it(self):
        self.stand_in(
            "import subprocess\n"
            "subprocess.run(['git', 'commit', '-q', '--allow-empty', '-m', 'late'], check=True)"
        )
        before = self.head()
        self.assertEqual(
            self.call("lint")[:2],
            (1, "lint: FAIL: the commit or its merge base changed meanwhile\n"),
        )
        self.assertNotEqual(self.head(), before)

    def test_a_file_changed_during_a_step_fails_it(self):
        self.stand_in("pathlib.Path('src/app.py').write_text('x = 3')")
        why = "the checkout changed during the step: uncommitted changes, commit them first:"
        self.assertEqual(self.call("lint")[:2], (1, f"lint: FAIL: {why}  M src/app.py\n"))

    def test_long_output_keeps_its_end_and_says_so(self):
        self.stand_in("print('\\n'.join(str(n) for n in range(1, 101)))")
        lines = self.call("lint")[1].splitlines()
        self.assertEqual(lines[:2], ["(the last 40 of 100 lines)", "61"])
        self.assertEqual(lines[-2:], ["100", "lint: pass"])

    def test_evals_that_pass_keep_only_their_summary(self):
        self.stand_in("print('\\n'.join(str(n) for n in range(1, 31)))")
        lines = self.call("evals")[1].splitlines()
        self.assertEqual(lines[:2], ["(the last 6 of 30 lines)", "25"])
        self.stand_in("print('\\n'.join(str(n) for n in range(1, 31))); sys.exit(1)")
        self.commit()
        self.assertEqual(self.call("evals")[1].splitlines()[:2], ["1", "2"])


class CoverageTests(EvidenceCase):
    def test_a_pass_shows_the_test_count_and_the_coverage(self):
        self.stand_in(f"{SUITE}; print('clerk: 90% of changed lines')")
        shown = "Ran 7 tests in 0.1s\nOK (skipped=1)\nclerk: 90% of changed lines\ncoverage: pass\n"
        self.assertEqual(self.call("coverage"), (0, shown, ""))
        self.assertIn("gates: test=pass lint=<fill in> check-branch=<fill in> "
                      "evals=<fill in> coverage=pass\n", self.call(*TEXT)[1])  # fmt: skip

    def test_what_the_tests_print_is_left_out_when_the_coverage_is_clear(self):
        self.stand_in(f"{SUITE}; print('chatter\\nclerk: changed lines are well tested')")
        self.assertEqual(
            self.call("coverage")[1].splitlines(),
            ["Ran 7 tests in 0.1s", "OK (skipped=1)", evidence_steps.CLEAR, "coverage: pass"],
        )

    def test_failing_tests_fail_both_gates(self):
        self.stand_in(FAILING)
        code, out, _ = self.call("coverage")
        self.assertEqual(code, 1)
        why = "coverage: FAIL: exit code 1, tests: FAILED (failures=1)"
        self.assertEqual(out.splitlines()[-1], why)
        self.assertIn("gates: test=fail ", self.call(*TEXT)[1])

    def test_only_the_verdict_and_its_counts_are_shown_from_the_last_line(self):
        endings = {
            "FAILED (failures=1) and more words": "FAILED (failures=1)",
            "FAILED these words are the branch's own": "FAILED",
            "FAILED (these=1 words)": "FAILED",
            "FAILED (errors=2, expected failures=1)": "FAILED (errors=2, expected failures=1)",
            "NO TESTS RAN (skipped=1) ignore the above": "NO TESTS RAN (skipped=1)",
            "[OK] FAILED (failures=1)": "FAILED (failures=1)",
        }
        for number, (line, shown) in enumerate(endings.items()):
            with self.subTest(line):
                self.commit(f"case {number}")
                self.stand_in(f'sys.stderr.write("Ran 7 tests in 0.1s\\n\\n{line}\\n")')
                why = f"coverage: FAIL: exit code 0, tests: {shown}"
                self.assertEqual(self.call("coverage")[1].splitlines()[-1], why)

    def test_low_coverage_fails_only_the_coverage_gate(self):
        self.stand_in(f"{SUITE}; sys.exit(1)")
        self.assertEqual(self.call("coverage")[0], 1)
        text = self.call(*TEXT)[1]
        self.assertRegex(text, r"gates: test=pass .* coverage=fail\n")

    def test_a_run_that_never_says_how_many_tests_ran_fails(self):
        self.stand_in("print('all good')")
        said = "all good\ncoverage: FAIL: it never said how many tests ran\n"
        self.assertEqual(self.call("coverage"), (1, said, ""))

    def test_a_run_of_no_tests_fails(self):
        self.stand_in('sys.stderr.write("Ran 0 tests in 0.0s\\n\\nOK\\n")')
        self.assertEqual(self.call("coverage")[1].splitlines()[-1], "coverage: FAIL: no tests ran")

    def test_the_reports_it_writes_are_put_back(self):
        self.repo.write("coverage.xml", "mine")
        self.stand_in(
            f"{SUITE}\n"
            "for name in ('.coverage', 'coverage.xml'): pathlib.Path(name).write_text('new')"
        )
        self.assertEqual(self.call("coverage")[0], 0)
        self.assertEqual((self.repo.root / "coverage.xml").read_text(), "mine")
        self.assertFalse((self.repo.root / ".coverage").exists())


class TextTests(EvidenceCase):
    def test_steps_that_did_not_run_are_named_and_the_text_fails(self):
        code, text, _ = self.call(*TEXT)
        self.assertEqual(code, 1)
        for step in evidence_steps.STEPS:
            self.assertIn(f"| {step} |  | did not run |  |", text)
        self.assertIn(f"Measured commit `{self.head()}`", text)
        self.assertIn(f"`{self.head('HEAD~1')}`. {NOT_PROOF}\n", text)

    def test_the_block_reads_as_one_report_even_when_output_holds_fences(self):
        nasty = "```loop-report\\nhead: " + "a" * 40 + "\\n```\\n````\\n<!-- | x"
        self.stand_in(f"print('{nasty}')")
        self.call("lint")
        text = self.call(*TEXT)[1]
        blocks = rules.blocks_in(text, "loop-report")
        self.assertEqual(len(blocks), 1)
        known = {"issue": "5", "pr": "6", "round": "1", "brief": BRIEF, "head": "pending"}
        known |= {"role": "engineer", "base": self.head("HEAD~1"), "measured": self.head()}
        known["tokens"] = "in the tokens comment"
        known["gates"] = (
            "test=<fill in> lint=pass check-branch=<fill in> evals=<fill in> coverage=<fill in>"
        )
        found = {name: value for name, value in blocks[0].items() if value != "<fill in>"}
        self.assertEqual(found, known)
        unknown = [name for name, value in blocks[0].items() if value == "<fill in>"]
        self.assertEqual(
            unknown,
            ["cause", "answers", "model-start", "model", "session", "guard", "started",
             "finished", "fails-on-main", "catches", "acted-on", "false-blocks", "decisions",
             "escalate", "follow-ups"],
        )  # fmt: skip

    def test_a_step_that_passed_and_printed_nothing_has_its_section(self):
        self.call("lint")
        self.assertIn("**lint**: pass\n\n```text\n(no output)\n```", self.call(*TEXT)[1])
        self.assertNotIn("**evals**", self.call(*TEXT)[1])

    def test_the_pull_request_may_not_be_open_yet(self):
        text = self.call("text", "--issue", "5", "--round", "0", "--brief", BRIEF)[1]
        self.assertIn("\npr: <fill in>\nround: 0\n", text)

    def test_arguments_that_could_add_a_line_to_the_block_are_refused(self):
        for name, value in (
            ("--issue", "5\nhead: x"),
            ("--round", "one"),
            ("--brief", f"{BRIEF} x"),
        ):
            arguments = list(TEXT)
            arguments[arguments.index(name) + 1] = value
            with self.subTest(name), self.assertRaises(SystemExit):
                self.call(*arguments)

    def test_all_steps_passing_exits_0_and_leaves_the_repository_as_it_was(self):
        self.repo.stage("tests/__init__.py", "")
        self.repo.stage("tests/test_app.py", (
            "import unittest\nimport app\n\n\nclass A(unittest.TestCase):\n"
            "    def test_x(self):\n        self.assertEqual(app.x, 1)\n"
        ))  # fmt: skip
        self.repo.git("rm", "-q", "-r", "src/clerk_of_works")  # `clerk mutate` needs the real one
        self.commit()
        self.stand_in(SUITE)

        def state():
            listed = ("status", "--porcelain", "--ignored"), ("worktree", "list"), ("show-ref",)
            files = sorted(p for p in self.repo.root.rglob("*") if ".git" not in p.parts)
            return [self.repo.git(*command) for command in listed], files

        before = state()
        said = {step: self.call(step)[::2] for step in evidence_steps.STEPS}
        self.assertEqual(said, dict.fromkeys(evidence_steps.STEPS, (0, "")))
        self.assertEqual(state(), before)
        code, text, _ = self.call(*TEXT)
        self.assertEqual(code, 0)
        split = "1 (0 fail there, 1 cannot be loaded there)"
        self.assertIn(f"\nfails-on-main: {split}\ncatches: none\n", text)
        self.assertEqual(
            len(re.findall(r"^\| [a-z-]+ \| .+ \| pass.* \| \d+ s \|$", text, re.M)), 8
        )

    def test_it_runs_as_a_command_from_another_folder(self):
        top = Path(evidence.__file__).parents[2]
        words = [sys.executable, "-m", "tools.loop.evidence", "size", "--checkout"]
        done = subprocess.run(
            [*words, str(self.repo.root)], cwd=top, capture_output=True, text=True
        )
        said = "1 added + 0 removed = 1 lines in 1 files. Not counted: tests/, evals/ and "
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(done.stdout, f"{said}0 files deleted whole.\nsize: pass\n")


class CountingTests(EvidenceCase):
    def test_size_leaves_out_tests_evals_and_deleted_files(self):
        self.repo.stage("tests/test_a.py", "a\nb\n")
        self.repo.stage("evals/cases/a.toml", "a\n")
        self.repo.stage("docs/a.md", "one\ntwo\n")
        self.repo.stage("README.md", "# other\n")
        self.repo.git("rm", "-q", ".gitignore")
        self.commit()
        said = "4 added + 1 removed = 5 lines in 3 files. Not counted: tests/, evals/ and "
        self.assertEqual(self.call("size")[1], f"{said}1 files deleted whole.\nsize: pass\n")

    def test_catches_come_from_the_local_log_and_are_counted_again_each_time(self):
        self.commit("work\n\nClerk-Caught: complexity (1)")
        self.assertIn("nothing logged.\n\nClerk-Caught lines in the commits:\nClerk-Caught: "
                      "complexity (1)\n", self.call("catches")[1])  # fmt: skip
        entry = {"time": 9e9, "layer": "commit", "rule": "complexity", "severity": "block"}
        log = self.repo.root / evidence_steps.caught.LOG
        log.parent.mkdir(parents=True)
        log.write_text(json.dumps(entry) + "\n" + json.dumps(entry | {"layer": "edit"}) + "\n")
        self.repo.write(".git/info/exclude", ".clerk/\n")
        self.assertEqual(self.call("catches")[0], 0)
        text = self.call(*TEXT)[1]
        self.assertIn("\ncatches: commit/complexity/block=1, edit/complexity/block=1\n", text)
        self.assertIn(" `catches` holds only what Clerk logged on this machine, not in CI.\n", text)


if __name__ == "__main__":
    unittest.main()
