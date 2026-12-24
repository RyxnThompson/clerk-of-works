"""Tests for the evidence steps that work in a throwaway copy: new tests on the base, mutation."""

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tools.loop import evidence, evidence_steps

from tests.test_loop_evidence import TEXT, EvidenceCase

HEAD = "import unittest\n\n\nclass A(unittest.TestCase):\n"
OLD = "    def test_old(self):\n        pass\n"
APP = "def older(age):\n    return age > 17\n"
CHECKED = (
    "import app\n\n" + HEAD + "    def test_age(self):\n        self.assertTrue(app.older(18))\n"
)
NOTHING_OLD = (
    "Edited and inherited tests are not counted, nor are tests made while the file runs "
    "or test classes inside a function or another class."
)


def method(name, body="pass"):
    return f"    def test_{name}(self):\n        {body}\n"


def leave_note(note):
    """Code for a throwaway test that says which process it runs in, and where."""
    return f"open({str(note)!r}, 'w').write(f'{{os.getpid()}} {{os.getcwd()}}')"


def read_note(note):
    """(process id, folder), once the throwaway test has started."""
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if note.exists() and (text := note.read_text()):
            pid, _, place = text.partition(" ")
            return int(pid), place
        time.sleep(0.05)
    raise AssertionError("the throwaway test never started")


def gone(pid):
    """True once a process has ended. A killed one may take a moment, or wait to be reaped."""
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        stat = Path(f"/proc/{pid}/stat")
        if stat.exists() and stat.read_text().rpartition(")")[2].split()[0] == "Z":
            return True
        time.sleep(0.05)
    return False


class CopyCase(EvidenceCase):
    """origin/main holds app.py and one test file; each test commits its own change."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.made.git("reset", "-q", "--hard", "HEAD~1")
        cls.made.stage("src/app.py", "x = 1\n")
        cls.made.stage("tests/__init__.py", "")
        cls.made.stage("tests/test_a.py", HEAD + OLD)
        cls.made.git("commit", "-q", "-m", "base")
        cls.made.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def save(self, **files):
        """Commit files named by their stem, under tests/, or src/ for app."""
        for name, text in files.items():
            self.repo.stage(f"{'src' if name == 'app' else 'tests'}/{name}.py", text)
        self.commit()

    def step(self, name="base", code=0):
        said, out, err = self.call(name)
        self.assertEqual((said, err), (code, ""), out)
        return out.splitlines()


class NewTestsOnTheBaseTests(CopyCase):
    def counts(self, lines):
        total, _, groups = lines[0].removeprefix("New tests: ").partition(" = ")
        numbers = [int(part.split()[0]) for part in groups.split(" + ")]
        self.assertEqual(sum(numbers), int(total))
        return numbers

    def test_each_of_the_five_counts(self):
        own = (
            "import app\n\n" + HEAD + OLD
            + method("fails", "self.assertEqual(app.x, 2)")
            + method("breaks", "app.missing()")
            + method("passes")
            + method("skips", "self.skipTest('no')")
            + "    @unittest.expectedFailure\n" + method("odd", "self.fail()")
        )  # fmt: skip
        self.save(app="x = 2\n", test_a=own, test_b="import nowhere\n" + HEAD + method("lost"))
        self.assertEqual(
            self.step(),
            [
                "New tests: 6 = 2 fail there + 1 pass there + 1 cannot be loaded there + "
                "1 skipped + 1 other",
                "Fail on the base: 3 (2 fail there and 1 cannot be loaded there)",
                "pass there: tests.test_a.A.test_passes",
                "other: tests.test_a.A.test_odd (an expected failure)",
                "tests.test_b cannot be loaded there: ModuleNotFoundError: "
                "No module named 'nowhere'",
                f"Changed test files: 2. {NOTHING_OLD}",
                "base: pass",
            ],
        )
        split = "3 (2 fail there, 1 cannot be loaded there)"
        self.assertIn(f"\nfails-on-main: {split}\n", self.call(*TEXT)[1])

    def test_a_test_that_needs_the_change_passes_on_the_branch_and_fails_on_the_base(self):
        """The base's code is what runs, in the test and in the processes it starts."""
        body = (
            "import subprocess, sys\n"
            "        code = 'import app; print(app.x)'\n"
            "        said = subprocess.check_output([sys.executable, '-c', code], text=True)\n"
            "        self.assertEqual(said.strip(), '2')"
        )
        self.save(app="x = 2\n", test_b=HEAD + method("child", body))
        self.assertEqual(self.counts(self.step()), [1, 0, 0, 0, 0])

    def test_the_callers_python_path_does_not_reach_the_base(self):
        """`tools` has no __init__.py, so a second copy on the path would add its modules."""
        self.repo.stage("tools/new.py", "")
        self.save(test_b="import tools.new\n" + HEAD + method("new"))
        with mock.patch.dict(os.environ, {"PYTHONPATH": str(self.repo.root)}):
            self.assertEqual(self.counts(self.step()), [0, 0, 1, 0, 0])

    def test_the_branchs_test_helpers_are_used(self):
        self.save(helper="VALUE = 1\n", test_b="import tests.helper\n\n" + HEAD + method("new"))
        self.assertEqual(self.counts(self.step()), [0, 1, 0, 0, 0])

    def test_none_failing_on_the_base_is_said(self):
        self.save(test_a=HEAD + OLD + method("new"))
        said = "None fails on the base. The standing instructions ask for at least one."
        self.assertIn(said, self.step())

    def test_set_up_that_fails_fails_every_test_in_the_class_and_no_other(self):
        broken = "    @classmethod\n    def setUpClass(cls):\n        raise OSError\n\n"
        other = "\n\nclass B(unittest.TestCase):\n" + method("three")
        self.save(test_b=HEAD + broken + method("one") + method("two") + other)
        self.assertEqual(self.counts(self.step()), [2, 1, 0, 0, 0])

    def test_a_class_and_a_module_that_skip_themselves(self):
        set_up = (
            "    @classmethod\n    def setUpClass(cls):\n        raise unittest.SkipTest('no')\n\n"
        )
        module = "import unittest\nraise unittest.SkipTest('no')\n" + HEAD
        self.save(test_b=HEAD + set_up + method("one"), test_c=module + method("two"))
        self.assertEqual(self.counts(self.step()), [0, 0, 0, 2, 0])

    def test_a_failing_subtest_or_clean_up_fails_its_test(self):
        subtests = "for n in range(3):\n            with self.subTest(n):\n"
        subtests += "                self.assertNotEqual(n, 1)"
        self.save(
            test_b=HEAD + method("subtests", subtests) + method("late", "self.addCleanup(open)")
        )
        self.assertEqual(self.counts(self.step()), [2, 0, 0, 0, 0])

    def test_a_failure_outweighs_a_skipped_part_of_the_same_test(self):
        parts = "for n in range(3):\n            with self.subTest(n):\n"
        parts += "                self.skipTest('no') if n != 1 else self.fail()"
        self.save(test_b=HEAD + method("parts", parts))
        self.assertEqual(self.counts(self.step()), [1, 0, 0, 0, 0])

    def test_a_class_that_is_not_a_test_case_is_named(self):
        self.save(test_b="class Shared:\n" + method("one"))
        lines = self.step()
        self.assertEqual(self.counts(lines), [0, 0, 0, 0, 1])
        self.assertIn(
            "other: tests.test_b.Shared.test_one (its class is not a test case there)", lines
        )

    def test_a_test_is_new_by_class_and_name_wherever_it_is_written(self):
        inside = "import unittest\n\nif True:\n    class B(unittest.TestCase):\n"
        inside += "        async def test_old(self):\n            pass\n"
        edited = HEAD + method("old", "self.assertTrue(1)")
        self.save(test_a=edited + "\n\n" + inside)
        self.assertEqual(self.step()[0].split(" = ")[0], "New tests: 1")

    def test_a_renamed_test_is_new(self):
        self.save(test_a=HEAD + method("renamed"))
        self.assertIn("pass there: tests.test_a.A.test_renamed", self.step())

    def test_every_test_in_a_moved_file_is_new_and_the_old_file_is_named(self):
        self.repo.git("mv", "tests/test_a.py", "tests/test_moved.py")
        self.commit()
        lines = self.step()
        self.assertIn("pass there: tests.test_moved.A.test_old", lines)
        self.assertIn("tests/test_moved.py was tests/test_a.py: all its tests count as new.", lines)
        self.assertNotIn("not a test file", "".join(lines))

    def test_a_deleted_test_file_has_nothing_to_run(self):
        self.repo.git("rm", "-q", "tests/test_a.py")
        self.commit()
        why = "nothing to do, because no test file added or changed"
        self.assertEqual(self.step(), ["tests/test_a.py was deleted.", f"base: pass: {why}"])
        self.assertIn(f"| pass: {why} |", self.row("base"))
        nothing = "fails-on-main: 0 (0 fail there, 0 cannot be loaded there)"
        self.assertIn(f"\n{nothing}\n", self.call(*TEXT)[1])

    def test_a_deleted_test_file_is_named_beside_new_tests(self):
        self.repo.git("rm", "-q", "tests/test_a.py")
        self.save(test_b="import unittest\n\n\nclass B(unittest.TestCase):\n" + method("new"))
        self.assertIn("tests/test_a.py was deleted.", self.step())

    def test_a_test_file_renamed_so_that_it_is_not_loaded_is_named(self):
        self.repo.git("mv", "tests/test_a.py", "tests/off_a.py")
        self.commit()
        said = "tests/test_a.py is now tests/off_a.py, which is not a test file."
        self.assertEqual(self.step()[0], said)

    def test_a_changed_test_file_without_a_new_test(self):
        self.save(test_a=HEAD + method("old", "self.assertTrue(1)"))
        why = "nothing to do, because the changed test files hold no new test"
        self.assertEqual(self.step(), [f"base: pass: {why}"])

    def test_a_syntax_error_on_the_base_fails_the_step(self):
        self.save(test_a="def broken(:\n")
        self.repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.save(test_a=HEAD + method("new"))
        (said,) = self.step(code=1)
        start = f"base: FAIL: tests/test_a.py at {self.head('HEAD~1')} cannot be parsed: "
        self.assertEqual(said[: len(start)], start)
        self.assertIn("\nfails-on-main: <fill in>\n", self.call(*TEXT)[1])

    def test_clerk_imported_from_elsewhere_fails_the_step(self):
        """As when the installed copy is found first: the branch's own code would be tested."""
        self.repo.git("rm", "-q", "-r", "src/clerk_of_works")
        self.commit()
        self.repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.save(test_b=HEAD + method("new"))
        (said,) = self.step(code=1)
        self.assertRegex(
            said, "^base: FAIL: clerk_of_works was imported from .+, not from the copy$"
        )

    def test_a_run_that_ends_early_fails_the_step(self):
        self.save(test_b="import os\n" + HEAD + method("exit", "os._exit(0)"))
        said = "base: FAIL: the run ended early, with exit code 0"
        self.assertEqual(self.step(code=1), [said])

    def test_a_test_that_hangs_on_the_base_is_stopped(self):
        self.save(test_b="import time\n" + HEAD + method("hang", "time.sleep(60)"))
        code, out, _ = self.call("base", "--limit", "4")
        self.assertEqual((code, out), (1, "base: FAIL: it ran out of time and was stopped\n"))

    @unittest.skipIf(sys.platform == "win32", "Windows ends a process without telling it")
    def test_being_terminated_stops_the_tests_and_removes_the_copy(self):
        """What a tool call that runs out of time does."""
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as scratch:
            note = Path(folder) / "pid"
            slow = method("slow", f"{leave_note(note)}\n        time.sleep(60)")
            self.save(test_b="import os, time\n" + HEAD + slow)
            words = [sys.executable, "-m", "tools.loop.evidence", "base", "--checkout"]
            top = Path(evidence.__file__).parents[2]
            with subprocess.Popen(
                [*words, str(self.repo.root)], cwd=top, env=os.environ | {"TMPDIR": scratch},
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            ) as process:  # fmt: skip
                pid, _ = read_note(note)
                process.terminate()
                said = process.communicate(timeout=30)
            interrupted = "evidence: base was interrupted, so it has no result\n"
            self.assertEqual((process.returncode, said), (130, ("", interrupted)))
            self.assertEqual(os.listdir(scratch), [])
            self.assertTrue(gone(pid))


class MutationTests(CopyCase):
    """The real `clerk mutate`, so these repositories hold no package of the same name."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.made.git("rm", "-q", "-r", "src/clerk_of_works")
        cls.made.git("commit", "-q", "-m", "base")
        cls.made.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def foot(self, tried):
        return f"Tried: {tried}. The limit is 10. Test files used: 1."

    def test_what_the_changed_tests_miss_is_listed_and_does_not_fail_the_step(self):
        self.save(app=APP, test_a="import app\n\n" + HEAD + method("runs", "app.older(18)"))
        said = self.step("mutation")
        self.assertEqual(said[0], "Not noticed by the changed test files; other tests may notice:")
        self.assertRegex(said[1], r"^src/app.py:2 .*tests still pass when `>` to `<=` here")
        self.assertEqual(said[-2:], [self.foot(1), "mutation: ran: 1 of 1 not noticed"])
        self.assertRegex(self.row("mutation"), r"\| ran: 1 of 1 not noticed \| \d+ s \|$")
        self.assertIn("**mutation**: ran: 1 of 1 not noticed\n", self.call(*TEXT)[1])
        with mock.patch.object(evidence_steps, "MUTATE", ("-c", "raise SystemExit(1)")):
            self.assertEqual(self.step("mutation"), said)  # kept, and not run again
        branch = evidence.find_branch(self.repo.root)
        old = evidence._record("pass", 1, evidence_steps.Outcome(True, "clerk mutate", "x"))
        evidence._keep(branch, "mutation", old)
        self.assertIn("| did not run |", self.row("mutation"))
        self.assertEqual(self.step("mutation"), said)

    def test_every_change_noticed(self):
        self.save(app=APP, test_a=CHECKED)
        said = self.step("mutation")
        self.assertEqual((said[0], said[-2]), ("clerk: every mutant was caught", self.foot(1)))
        self.assertEqual(said[-1], "mutation: ran: 0 of 1 not noticed")

    def test_mutants_that_survived_or_are_on_untested_lines_are_not_noticed(self):
        self.save(app=APP, test_a=CHECKED)
        counts = "10 selected, 7 tested (4 killed, 1 survived, 2 timed out), 3 on untested lines"
        said = f"print('clerk: {counts}')"
        with mock.patch.object(evidence_steps, "MUTATE", ("-c", said)):
            self.assertEqual(self.step("mutation")[-1], "mutation: ran: 4 of 10 not noticed")

    def test_only_the_changed_test_files_run(self):
        self.repo.stage("tests/test_red.py", HEAD + method("red", "self.fail()"))
        self.commit()
        self.repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.save(app=APP, test_a=CHECKED)
        self.assertEqual(self.step("mutation")[-2], self.foot(1))

    def test_nothing_to_mutate(self):
        self.save(test_a=HEAD + OLD + method("new"))
        why = "no changed line holds anything `clerk mutate` can change"
        self.assertEqual(self.step("mutation"), [f"mutation: pass: nothing to do, because {why}"])

    def test_changed_code_without_a_changed_test_file_fails(self):
        self.save(app=APP)
        why = "no test command: the branch changes code but no test file"
        self.assertEqual(self.step("mutation", code=1)[-1], f"mutation: FAIL: {why}")

    def test_tests_that_fail_before_any_change_fail_the_step(self):
        self.save(app=APP, test_a=HEAD + method("red", "self.fail()"))
        why = "no result from clerk mutate, or its tests failed before any change"
        self.assertEqual(self.step("mutation", code=1)[-1], f"mutation: FAIL: {why}")

    def test_the_projects_own_mutation_settings_stay_except_the_command(self):
        before = (
            '[limits]\nchange_warn_lines = 5\n\n[mutation]\nmax_mutants = 3\ntest_command = "x"\n'
        )
        after = evidence_steps._with_test_command(before, 'py "a b"')
        self.assertEqual(
            evidence_steps.tomllib.loads(after),
            {"limits": {"change_warn_lines": 5},
             "mutation": {"max_mutants": 3, "test_command": 'py "a b"'}},
        )  # fmt: skip
        with self.assertRaisesRegex(evidence_steps.StepFailed, "could not be set"):
            evidence_steps._with_test_command("mutation = {max_mutants = 3}\n", "x")

    @unittest.skipIf(sys.platform == "win32", "Windows cannot send a real interrupt here")
    def test_an_interruption_lets_clerk_mutate_stop_its_tests_and_remove_its_worktree(self):
        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder) / "pid"
            slow = method("slow", f"{leave_note(note)}\n        time.sleep(60)")
            self.save(app=APP, test_a="import os, time\n" + HEAD + slow)
            real, kill = subprocess.Popen.communicate, subprocess.Popen.kill
            killed = []

            def interrupted(process, *args, **options):
                if "mutate" not in process.args or note.exists():
                    return real(process, *args, **options)
                read_note(note)
                raise KeyboardInterrupt

            with (
                mock.patch.object(subprocess.Popen, "communicate", interrupted),
                mock.patch.object(
                    subprocess.Popen, "kill", lambda process: killed.append(1) or kill(process)
                ),
            ):
                self.assertEqual(self.call("mutation")[0], evidence.INTERRUPTED)
            pid, place = read_note(note)
        self.assertEqual(killed, [])  # interrupting was enough
        self.assertFalse(Path(place).exists())
        self.assertTrue(gone(pid))

    @unittest.skipIf(sys.platform == "win32", "Windows stops the whole tree instead")
    def test_a_killed_clerk_mutate_says_its_tests_may_still_be_running(self):
        self.save(app=APP, test_a=CHECKED)
        deaf = "import signal, time; signal.signal(signal.SIGINT, signal.SIG_IGN); time.sleep(60)"
        real = subprocess.Popen.communicate
        left = "`clerk mutate` had to be killed, so its tests may still be running"

        def interrupted(process, *args, **options):
            if "stand-in" not in process.args or options["timeout"] == 0.2:
                return real(process, *args, **options)
            time.sleep(1)  # long enough for the child to start ignoring the interrupt
            raise KeyboardInterrupt

        stubborn = mock.patch.multiple(
            evidence_steps, MUTATE=("-c", deaf, "stand-in"), STOP_WAIT=0.2
        )
        with stubborn:
            with mock.patch.object(subprocess.Popen, "communicate", interrupted):
                code, _, err = self.call("mutation")
            said = f"evidence: mutation was interrupted, so it has no result; {left}\n"
            self.assertEqual((code, err), (evidence.INTERRUPTED, said))
            code, out, _ = self.call("mutation", "--limit", "5")
        why = f"it ran out of time and was stopped; {left}"
        self.assertEqual((code, out), (1, f"mutation: FAIL: {why}\n"))


if __name__ == "__main__":
    unittest.main()
