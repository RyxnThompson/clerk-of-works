"""Tests for the runner that runs the suite's files at once, on small suites of its own."""

import contextlib
import importlib.util
import io
import os
import re
import signal
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from tools import run_tests

from tests.test_loop_evidence_base import gone, read_note

RUNNER = str(Path(run_tests.__file__).resolve())
DISCOVER = ("-m", "unittest", "discover", "-s", "tests", "-t", ".")
HEAD = "import os, signal, subprocess, sys, time, unittest\n\n\nclass A(unittest.TestCase):\n"
POSIX = unittest.skipIf(sys.platform == "win32", "signals and process groups are POSIX")
COVERAGE = unittest.skipUnless(importlib.util.find_spec("coverage"), "coverage is not installed")


def method(name, body="pass"):
    return f"    def test_{name}(self):\n        {body}\n"


STOPPED = "interrupted: the tests have no result. Still running: tests/test_slow.py\n"
GOOD = HEAD + method("one") + method("two", "print('quiet words')")


class SuiteCase(unittest.TestCase):
    """A folder that holds a suite and nothing else."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / "tmp").mkdir()
        self.save("__init__", "")

    def save(self, name, text):
        path = self.root / "tests" / f"{name}.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def environment(self):
        scratch = str(self.root / "tmp")
        return os.environ | {"TMPDIR": scratch, "TEMP": scratch, "TMP": scratch}

    def call(self, *arguments):
        """(exit code, standard output, the lines on standard error)"""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.root), redirect_stdout(out), redirect_stderr(err):
            code = run_tests.main([*arguments])
        return code, out.getvalue(), err.getvalue().splitlines()

    def discover(self):
        """The last line and the count of tests that `unittest discover` gives."""
        done = subprocess.run(
            [sys.executable, *DISCOVER], cwd=self.root, capture_output=True, text=True
        )
        lines = done.stderr.splitlines()
        return lines[-1], next(line.split()[1] for line in lines if line.startswith("Ran "))

    def assert_as_discover(self, *arguments):
        code, _, err = self.call(*arguments)
        verdict, count = self.discover()
        self.assertEqual((err[-1], err[-3].split()[1]), (verdict, count))
        self.assertEqual(code, 0 if verdict.startswith("OK") else 1)
        return err

    def assert_not_ok(self, name, why, *arguments):
        """The run fails, and names this file and no other. Returns its standard output."""
        code, out, err = self.call(*arguments)
        self.assertEqual(code, 1)
        self.assertRegex(err[-1], r"^FAILED\b")
        self.assertEqual([line for line in err if line.startswith("not OK")],
                         [f"not OK: {name}: {why}"])  # fmt: skip
        return out


class VerdictTests(SuiteCase):
    def test_a_pass_ends_like_unittest_and_hides_what_the_tests_print(self):
        self.save("test_a", GOOD)
        self.save("test_b", HEAD + method("three"))
        code, out, err = self.call()
        self.assertEqual((code, out), (0, ""))
        self.assertRegex(err[0], r"^Slowest: tests/test_[ab]\.py \d+ s, tests/test_[ab]\.py \d+ s$")
        self.assertEqual(err[1], "Tests that `discover` finds: 3, in files: 2. Files run: 2.")
        self.assertRegex(err[2], r"^Ran 3 tests in \d+\.\d{3}s$")
        self.assertEqual(err[3:], ["", "OK"])

    def test_every_kind_of_result_is_counted_as_discover_counts_it(self):
        whole = (
            "    @classmethod\n    def setUpClass(cls):\n        raise unittest.SkipTest('no')\n"
        )
        self.save("test_a", GOOD + "    @unittest.expectedFailure\n" + method("x", "self.fail()"))
        self.save("test_b", GOOD)
        self.save("test_c", HEAD + whole + method("never") + method("nor_this"))
        self.save("test_d", "import unittest\nraise unittest.SkipTest('no')\n")
        self.save("test_e", "import unittest\ndef setUpModule(): raise unittest.SkipTest(1)\n"
                  + GOOD)  # fmt: skip
        self.save("inner/__init__", "")
        self.save("inner/test_a", GOOD)
        self.save("no_package/test_a", "raise OSError\n")
        self.save("test-not-a-module", "raise OSError\n")
        self.assertEqual(self.assert_as_discover()[-1], "OK (skipped=3, expected failures=1)")
        self.save("test_f", HEAD + method("f", "self.fail()") + method("e", "raise OSError")
                  + "    @unittest.expectedFailure\n" + method("u"))  # fmt: skip
        said = "failures=1, errors=1, skipped=3, expected failures=1, unexpected successes=1"
        self.assertEqual(self.assert_as_discover()[-1], f"FAILED ({said})")

    def test_a_failing_file_is_shown_whole_and_the_last_lines_come_once(self):
        self.save("test_a", GOOD)
        self.save("test_b", HEAD + method("loud", "print('loud words'); self.fail('why')"))
        code, out, err = self.call()
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("===== tests/test_b.py: tests failed\n"))
        for words in ("loud words", "AssertionError: why", "Ran 1 test in", "FAILED (failures=1)"):
            self.assertIn(words, out)
        self.assertNotIn("quiet words", out)
        self.assertEqual(sum(line.startswith("Ran ") for line in err), 1)
        self.assertEqual(sum(line.startswith(("OK", "FAILED")) for line in err), 1)

    def test_every_file_over_the_budget_is_named_and_the_verdict_stays(self):
        names = [f"tests/test_{letter}.py" for letter in "abcd"]
        for name in "abc":
            self.save(f"test_{name}", GOOD)
        for body, verdict in (("pass", "OK"), ("self.fail()", "FAILED (failures=1)")):
            self.save("test_d", HEAD + method("d", body))
            for budget, over in ((90, 0), (0, 1)):
                with (
                    self.subTest(verdict, budget=budget),
                    mock.patch.object(run_tests, "BUDGET", budget),
                ):
                    code, _, err = self.call()
                    self.assertEqual((int(verdict != "OK"), verdict), (code, err[-1]))
                    said = [line for line in err if line.startswith("Over the budget")]
                    self.assertEqual(over, len(said))
                    for line in said:
                        head, _, files = line.partition(": ")
                        self.assertEqual("Over the budget of 0 s for one file", head)
                        named = [re.sub(r" \d+ s$", "", one) for one in files.split(", ")]
                        self.assertEqual(names, sorted(named))

    def test_a_suite_with_no_files_is_not_ok(self):
        why = "`discover` gave no list of tests (exit code 0)"
        self.assert_not_ok(run_tests.FINDING, why)

    def test_the_number_at_once_must_be_at_least_one(self):
        for number in ("0", "-1", "x"):
            with self.subTest(number), self.assertRaises(SystemExit) as stopped:
                self.call("--jobs", number)
            self.assertEqual(stopped.exception.code, 2)


class LostTests(SuiteCase):
    """A file that did not run all its tests, beside one that did."""

    def setUp(self):
        super().setUp()
        self.save("test_good", GOOD)

    def test_a_list_of_tests_that_ended_badly_is_not_trusted(self):
        self.save("test_bad", "import atexit, os\natexit.register(os._exit, 3)\n" + GOOD)
        err = self.call()[2]
        why = "`discover` gave no list of tests (exit code 3)"
        self.assertEqual(err[0], f"not OK: {run_tests.FINDING}: {why}")

    def test_the_runners_own_folder_is_not_there_to_import_from(self):
        self.save("test_bad", "import run_tests\n" + GOOD)
        out = self.assert_not_ok("tests/test_bad.py", "tests failed")
        self.assertIn("No module named 'run_tests'", out)

    def test_tests_in_a_packages_own_file_are_named_as_found_and_not_run(self):
        self.save("inner/__init__", GOOD)
        self.save("inner/test_a", GOOD)
        why = "`discover` finds it, and it did not run"
        self.assert_not_ok("tests/inner/__init__.py", why)

    @POSIX
    def test_a_linked_file_is_counted_as_discover_counts_it(self):
        (self.root / "tests/test_link.py").symlink_to("test_good.py")
        self.assert_as_discover()

    def test_output_that_the_terminal_cannot_show_does_not_stop_the_report(self):
        self.save("test_bad", HEAD + method("bad", "self.assertEqual('na\u00efve\u2192', 'x')"))
        done = subprocess.run(
            [sys.executable, RUNNER], cwd=self.root, capture_output=True,
            env=os.environ | {"PYTHONIOENCODING": "ascii:backslashreplace"},
        )  # fmt: skip
        self.assertEqual(done.returncode, 1)
        self.assertRegex(done.stderr.decode(), r"\nFAILED \(failures=1\)\r?\n$")

    def test_a_file_that_cannot_be_imported(self):
        for text in ("import no_such_module\n", "import sys\nsys.exit(0)\n", "def broken(:\n"):
            with self.subTest(text):
                self.save("test_bad", text)
                self.assertIn("test_bad", self.assert_not_ok("tests/test_bad.py", "tests failed"))

    def test_a_file_that_ends_its_process_half_way(self):
        self.save("test_bad", GOOD + method("three", "os._exit(0)") + method("zzz"))
        self.assert_not_ok("tests/test_bad.py", "it gave no result (exit code 0)")

    def test_a_file_that_prints_a_pass_and_ends(self):
        said = "print('Ran 9 tests in 1s\\n\\nOK', file=sys.stderr, flush=True); os._exit(0)"
        self.save("test_bad", HEAD + method("bad", said))
        self.assert_not_ok("tests/test_bad.py", "it gave no result (exit code 0)")

    @POSIX
    def test_a_file_that_is_killed(self):
        self.save("test_bad", HEAD + method("bad", "os.kill(os.getpid(), signal.SIGKILL)"))
        self.assert_not_ok("tests/test_bad.py", "it gave no result (exit code -9)")

    def test_a_file_that_ends_the_process_as_it_loads_is_named_beside_discover_itself(self):
        self.save("test_bad", "import os\nos._exit(0)\n")
        code, _, err = self.call()
        self.assertEqual((code, err[-1]), (1, "FAILED (errors=1)"))
        self.assertEqual(err[:2], [
            f"not OK: {run_tests.FINDING}: `discover` gave no list of tests (exit code 0)",
            "not OK: tests/test_bad.py: it gave no result (exit code 0)",
        ])  # fmt: skip

    def test_a_file_with_no_tests(self):
        for text in ("", "import unittest\n\n\nclass A(unittest.TestCase):\n    pass\n"):
            with self.subTest(text):
                self.save("test_bad", text)
                self.assert_not_ok("tests/test_bad.py", "it has no tests")

    def test_a_process_that_fails_after_its_tests_passed(self):
        self.save(
            "test_bad", "import atexit\n" + HEAD + method("bad", "atexit.register(os._exit, 3)")
        )
        why = "its tests passed, then it ended with exit code 3"
        self.assert_not_ok("tests/test_bad.py", why)

    def test_a_test_that_never_started(self):
        silent = "    def run(self, result=None):\n        pass\n"
        skipped = "\n\nclass B(unittest.TestCase):\n    setUpClass = A.skip\n" + method("b")
        skip = "    @classmethod\n    def skip(cls):\n        raise unittest.SkipTest('no')\n"
        self.save("test_bad", GOOD + silent + skip + skipped)
        names = "tests.test_bad.A.test_one, tests.test_bad.A.test_two"
        self.assert_not_ok("tests/test_bad.py", f"2 of its 3 tests did not run: {names}")

    def test_a_count_that_differs_from_discover(self):
        once = "if 'tests.test_good' in sys.modules:\n    del A.test_one\n"
        self.save("test_later", f"{GOOD}\n\n{once}")
        why = "it has 2 tests, and `discover` finds 1"
        self.assert_not_ok("tests/test_later.py", why)

    def test_a_file_that_was_found_and_not_run(self):
        with mock.patch.object(run_tests, "test_files", lambda: ["tests/test_good.py"]):
            self.save("test_lost", GOOD)
            self.assert_not_ok("tests/test_lost.py", "`discover` finds it, and it did not run")

    def test_a_file_that_does_not_start(self):
        real = subprocess.Popen

        def refuse(words, **options):
            if "tests/test_good.py" in words:
                raise OSError("no more processes")
            return real(words, **options)

        with (
            mock.patch.object(subprocess, "Popen", refuse),
            self.assertRaises(SystemExit) as stopped,
        ):
            self.call()
        why = "not OK: tests/test_good.py: it did not start: no more processes"
        self.assertEqual(stopped.exception.code, why)


class OrderTests(SuiteCase):
    def test_the_largest_file_starts_first_and_no_more_run_than_asked(self):
        note = self.root / "note"
        step = "open({!r}, 'a').write(__name__[-1] + {!r})"
        body = f"{step.format(str(note), '<')}; time.sleep(0.2); {step.format(str(note), '>')}"
        for name, padding in (("a", 10), ("b", 1000), ("c", 100)):
            self.save(f"test_{name}", HEAD + method("x", body) + "#" * padding)
        self.assertEqual(self.call("--jobs", "1")[0], 0)
        self.assertEqual(note.read_text(), "b<b>c<c>a<a>")
        note.unlink()
        self.assertEqual(self.call("--jobs", "4")[0], 0)
        self.assertNotEqual(note.read_text(), "b<b>c<c>a<a>")


@COVERAGE
class CoverageTests(SuiteCase):
    def setUp(self):
        super().setUp()
        self.save("test_a", "from app import f\n" + HEAD + method("a", "f(True)"))
        self.save("test_b", "from app import f\n" + HEAD + method("b", "f(False)"))
        (self.root / "app.py").write_text("def f(x):\n    if x:\n        return 1\n    return 2\n")
        path = mock.patch.dict(os.environ, {"PYTHONPATH": str(self.root)})
        path.start()
        self.addCleanup(path.stop)

    def report(self):
        words = [sys.executable, "-m", "coverage", "report", "--include=app.py,tests/*"]
        return subprocess.run(words, cwd=self.root, capture_output=True, text=True).stdout

    def test_the_files_coverage_is_joined_and_the_same_as_in_one_process(self):
        whole = [sys.executable, "-m", "coverage", "run", *DISCOVER]
        subprocess.run(whole, cwd=self.root, capture_output=True, check=True)
        before = self.report()
        self.assertRegex(before, r"app\.py +4 +0 +100%")
        (self.root / ".coverage").write_text("an old result")
        code, _, err = self.call("--coverage")
        self.assertEqual((code, err[-1]), (0, "OK"))
        self.assertEqual(self.report(), before)
        self.assertEqual([path.name for path in self.root.glob(".coverage*")], [".coverage"])

    def test_a_failed_run_leaves_no_coverage_to_be_read_as_its_own(self):
        (self.root / ".coverage").write_text("an old result")
        self.save("test_bad", HEAD + method("bad", "self.fail()"))
        self.assert_not_ok("tests/test_bad.py", "tests failed", "--coverage")
        self.assertEqual(list(self.root.glob(".coverage*")), [])

    def test_a_file_that_leaves_no_coverage_is_not_ok(self):
        with mock.patch.object(run_tests._Child, "data", Path("nowhere")):
            code, _, err = self.call("--coverage")
        self.assertEqual((code, err[-1]), (1, "FAILED"))
        self.assertIn("not OK: tests/test_a.py: it left no coverage data", err)

    def test_coverage_that_cannot_be_joined_is_not_ok(self):
        with mock.patch.object(run_tests, "_combine", lambda done: "no"):
            self.assert_not_ok("coverage", "no", "--coverage")
        broken = self.root / "broken.data"
        broken.write_text("not a database")
        child = mock.Mock(data=broken)
        self.assertRegex(run_tests._combine([child]), r"^coverage combine: ")


@POSIX
class StoppedTests(SuiteCase):
    """However the runner ends, no test process and no file of its own is left."""

    def stop_with(self, number, *starter):
        note, inner = self.root / "note", self.root / "inner"
        sleeper = (
            f"import os, time; open({str(inner)!r}, 'w').write(str(os.getpid())); time.sleep(60)"
        )
        body = f"subprocess.Popen([sys.executable, '-c', {sleeper!r}])\n"
        body += f"        while not os.path.exists({str(inner)!r}): time.sleep(0.01)\n"
        body += f"        open({str(note)!r}, 'w').write(str(os.getpid()))\n"
        body += f"        try: time.sleep(60)\n        finally: os.remove({str(note)!r})"
        self.save("test_slow", HEAD + method("slow", body))
        # one at a time: the tests are counted, and that has ended, before the slow file starts
        words = [sys.executable, RUNNER, "--jobs", "1"]
        if importlib.util.find_spec("coverage"):
            words.append("--coverage")
        process = subprocess.Popen(
            [*starter, *words], cwd=self.root, env=self.environment(), stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True,
        )  # fmt: skip
        pids = [read_note(note)[0], read_note(inner)[0]]
        process.send_signal(number)
        out, err = process.communicate(timeout=30)
        self.assertEqual([gone(pid) for pid in pids], [True, True])
        self.assertFalse(note.exists())  # it was asked first, and cleaned up
        for _ in range(100):
            left = [*self.root.glob(".coverage*"), *(self.root / "tmp").glob("run-tests-*")]
            if not left:
                break
            run_tests.time.sleep(0.05)
        self.assertEqual(left, [])
        self.assertIsNone(re.search(r"^(Ran|OK)\b", err, re.MULTILINE))
        return process.returncode, out, err

    def test_ctrl_c_and_a_polite_stop(self):
        for number in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(number):
                for name in ("note", "inner"):
                    (self.root / name).unlink(missing_ok=True)
                self.assertEqual(self.stop_with(number), (run_tests.INTERRUPTED, "", STOPPED))

    def test_a_runner_that_is_killed(self):
        self.assertEqual(self.stop_with(signal.SIGKILL), (-signal.SIGKILL, "", ""))

    def test_a_runner_whose_starter_is_killed(self):
        starter = "import subprocess, sys; subprocess.run(sys.argv[1:], start_new_session=True)"
        said = self.stop_with(signal.SIGKILL, sys.executable, "-c", starter)
        self.assertEqual(said, (-signal.SIGKILL, "", STOPPED))

    def test_what_a_finished_file_left_running_is_stopped(self):
        inner = self.root / "inner"
        start = "p = subprocess.Popen(['sleep', '60']); "
        body = start + f"open({str(inner)!r}, 'w').write(str(p.pid))"
        self.save("test_a", HEAD + method("a", body))
        self.assertEqual(self.call()[0], 0)
        self.assertTrue(gone(read_note(inner)[0]))

    def test_a_test_that_ignores_the_interrupt_is_killed(self):
        self.save("test_deaf", "import signal\nsignal.signal(signal.SIGINT, signal.SIG_IGN)\n"
                  + HEAD + method("deaf", "time.sleep(60)"))  # fmt: skip
        with mock.patch.object(run_tests, "STOP_WAIT", 0.5):
            real, started = run_tests._Children.ended, run_tests.time.monotonic()

            def interrupted(children):
                if run_tests.time.monotonic() - started < 1.5:
                    return real(children)
                self.pids = [child.process.pid for child in children.running]
                raise KeyboardInterrupt

            with mock.patch.object(run_tests._Children, "ended", interrupted):
                self.assertEqual(self.call()[0], run_tests.INTERRUPTED)
        self.assertEqual([gone(pid) for pid in self.pids], [True])


if __name__ == "__main__":
    unittest.main()
