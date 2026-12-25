"""Tests for the Python that stays ready (tests/warm_gh.py), and above all for its early end: a test
that expects a failed read must not pass because nothing answers. What its calls must answer, and
what it may not leave behind, is in tests/test_card_382.py."""

import os
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests import warm_gh

LONG = 60  # seconds: far more than a slow machine needs
POSIX = unittest.skipIf(sys.platform == "win32", "the stand-in is a script")
NO_ANSWER = (warm_gh.BROKEN, "", "gh stand-in: its Python gave no answer\n")
# The file that a ready Python imports here. Each call to `gh` is one of its functions.
STAND_IN = """
import os, sys, time
from pathlib import Path
count = 0

def gh(words):
    global count
    count += 1
    print(count, *words, sep="|")
    return 3

def waits(place):
    Path(place).touch()
    time.sleep(600)
"""


def comes_true(what: Callable[[], bool]) -> bool:
    limit = time.monotonic() + LONG
    while not what():
        if time.monotonic() > limit:
            return False
        time.sleep(0.02)
    return True


@POSIX
class ReadyCase(unittest.TestCase):
    def setUp(self):
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        self.place = Path(made.name).resolve()

    def ready(self, text: str = STAND_IN) -> warm_gh.Ready:
        """One of its own, so that its end reaches no other test."""
        file = self.place / "stand_in_of_a_test.py"
        file.write_text(text, encoding="utf-8")
        ready = warm_gh.Ready(file)
        self.addCleanup(lambda: ready.process.poll() is None and ready.end())
        return ready

    def gh(self, ready: warm_gh.Ready, code: str = "sys.exit(it.gh(sys.argv[1:]))") -> Path:
        place = self.place / f"gh-{len(list(self.place.iterdir()))}"
        ready.write(place, code)
        place.chmod(0o755)
        return place

    def ask(self, gh: Path, *words: str) -> tuple[int, str, str]:
        done = subprocess.run([str(gh), *words], capture_output=True, text=True, timeout=LONG)
        return done.returncode, done.stdout, done.stderr

    def waiting(self, ready: warm_gh.Ready) -> subprocess.Popen:
        """A call that is being answered, and never will be."""
        here = self.place / "is-asked"
        gh = self.gh(ready, f"it.waits({str(here)!r})")
        call = subprocess.Popen(
            [str(gh)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        self.addCleanup(call.stdout.close)
        self.addCleanup(call.stderr.close)
        self.addCleanup(call.wait)
        self.addCleanup(call.kill)
        self.assertTrue(comes_true(here.exists))
        return call


class AnswerTests(ReadyCase):
    def test_each_call_is_answered_from_a_fresh_copy(self):
        gh = self.gh(self.ready())
        words = ("two words", "", "it's", "line\nline", "*")
        said = "1|" + "|".join(words) + "\n"
        self.assertEqual([(3, said, "")] * 3, [self.ask(gh, *words) for _ in range(3)])

    def test_eight_that_ask_first_at_once_can_all_be_run(self):
        """A script that another thread's new process still holds open is `Text file busy`."""
        ready = self.ready()

        def first(number: int) -> tuple[int, str, str]:
            place = self.place / f"gh-at-once-{number}"
            ready.write(place, "sys.exit(it.gh(sys.argv[1:]))")
            place.chmod(0o755)
            return self.ask(place, str(number))

        with ThreadPoolExecutor(8) as pool:
            said = list(pool.map(first, range(40)))
        self.assertEqual([(3, f"1|{number}\n", "") for number in range(40)], said)


class EarlyEndTests(ReadyCase):
    """However it ends, no call waits for it, and nobody can take that for a failed read."""

    def assert_ended(self, ready: warm_gh.Ready, gh: Path, code: int, why: str) -> None:
        self.assertTrue(comes_true(lambda: not ready.folder.exists()), "its folder is removed")
        self.assertEqual(NO_ANSWER, self.ask(gh, "api", "user"))
        with self.assertRaises(RuntimeError) as raised:
            self.gh(ready)
        start = f"the Python that answers `gh` for {ready.file.name} has ended (exit code {code}): "
        self.assertTrue(str(raised.exception).startswith(start), raised.exception)
        self.assertIn(why, str(raised.exception))
        self.assertEqual([], list(ready.folder.parent.glob(f"{ready.folder.name}*")))

    def test_killed_between_two_calls(self):
        ready = self.ready()
        gh = self.gh(ready)
        self.assertEqual(3, self.ask(gh)[0])
        ready.process.kill()
        self.assert_ended(ready, gh, -signal.SIGKILL, "")

    def test_a_test_file_that_cannot_be_imported(self):
        ready = self.ready("raise OSError('cannot be imported')\n")
        self.assertTrue(comes_true(lambda: not ready.folder.exists()), "its folder is removed")
        with self.assertRaisesRegex(RuntimeError, r"\(exit code 1\)(?s:.*)cannot be imported"):
            self.gh(ready)

    def test_killed_while_a_call_is_answered(self):
        ready = self.ready()
        call = self.waiting(ready)
        ready.process.kill()
        started = time.monotonic()
        said = call.communicate(timeout=LONG)
        self.assertEqual(NO_ANSWER, (call.returncode, *said))
        self.assertLess(time.monotonic() - started, LONG / 2, "the call fails at once")
        self.assert_ended(ready, Path(call.args[0]), -signal.SIGKILL, "")

    def test_its_end_before_the_first_call_is_an_error_at_the_end_of_the_module(self):
        """The next world would notice, but the last one has no next."""
        file = self.place / "stand_in_of_a_test.py"
        file.write_text(STAND_IN, encoding="utf-8")
        program = f"""
import sys, unittest
sys.path.insert(0, {str(warm_gh.ROOT)!r})
from pathlib import Path
from tests import warm_gh
def world():
    warm_gh.write(Path({str(self.place / "gh")!r}), {str(file)!r}, "")
    return warm_gh._ready[Path({str(file)!r})]
class First(unittest.TestCase):
    def test_a(self):
        world()
class Last(unittest.TestCase):
    def test_a(self):
        ready = world()
        ready.process.kill()
        ready.process.wait()
First.__module__, sys.modules["another"] = "another", type(sys)("another")
load = unittest.defaultTestLoader.loadTestsFromTestCase
suite = unittest.TestSuite([load(First), load(Last)])
sys.exit(not unittest.TextTestRunner().run(suite).wasSuccessful())
"""
        done = subprocess.run(
            [sys.executable, "-c", program], capture_output=True, text=True, timeout=LONG
        )
        self.assertEqual(1, done.returncode, done.stderr)
        self.assertIn("ERROR: tearDownModule (__main__)", done.stderr)
        self.assertIn(f"for {file.name} has ended (exit code -9)", done.stderr)


class EndTests(ReadyCase):
    def test_a_folder_does_not_stay_when_both_end_together(self):
        ready = self.ready()
        self.assertEqual(3, self.ask(self.gh(ready))[0])
        ready.process.kill()
        ready.end()
        self.assertFalse(ready.folder.exists())

    def test_a_folder_does_not_stay_when_nobody_is_left_and_the_import_fails(self):
        go = self.place / "go"
        file = self.place / "stand_in_of_a_test.py"
        file.write_text(
            f"import time\nfrom pathlib import Path\nwhile not Path({str(go)!r}).exists():\n"
            "    time.sleep(0.02)\nraise OSError\n",
            encoding="utf-8",
        )
        program = f"""
import sys, time
sys.path.insert(0, {str(warm_gh.ROOT)!r})
from pathlib import Path
from tests import warm_gh
print(warm_gh.Ready(Path({str(file)!r})).folder, flush=True)
time.sleep({LONG})
"""
        with subprocess.Popen(
            [sys.executable, "-c", program], stdout=subprocess.PIPE, text=True
        ) as child:
            folder = Path(child.stdout.readline().strip())
            child.kill()
        self.assertTrue(folder.is_dir())
        go.touch()
        self.assertTrue(comes_true(lambda: not folder.exists()))

    def test_a_killed_call_is_over_though_nobody_reads_what_it_said(self):
        ready = self.ready()
        gh = self.gh(ready, "print('x' * 1_000_000)")
        call = subprocess.Popen([str(gh)], stdout=subprocess.PIPE)
        self.addCleanup(call.stdout.close)
        self.addCleanup(call.wait)
        self.addCleanup(call.kill)
        self.assertEqual(b"x", call.stdout.read(1))
        call.kill()
        self.assertTrue(comes_true(lambda: sorted(os.listdir(ready.folder)) == ["calls", "errors"]))

    def test_its_end_ends_a_call_even_when_its_folder_is_gone(self):
        ready = self.ready()
        call = self.waiting(ready)
        shutil.rmtree(ready.folder)
        ready.end()
        self.assertEqual(NO_ANSWER, (call.wait(LONG), *call.communicate(timeout=LONG)))

    def test_a_call_that_is_killed_before_its_turn_is_never_made(self):
        ready, asked = self.ready(), self.place / "was-asked"
        self.assertEqual(3, self.ask(self.gh(ready))[0])  # it is ready
        gh = self.gh(ready, f"it.Path({str(asked)!r}).touch()")
        ready.process.send_signal(signal.SIGSTOP)
        calls = os.open(ready.folder / "calls", os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, calls)
        call = subprocess.Popen([str(gh)])
        self.addCleanup(call.wait)
        self.addCleanup(call.kill)
        self.assertTrue(select.select([calls], [], [], LONG)[0], "it has asked, and waits")
        call.kill()
        call.wait()
        ready.process.send_signal(signal.SIGCONT)
        self.assertEqual(3, self.ask(self.gh(ready))[0])  # a later call has had its turn
        self.assertTrue(comes_true(lambda: sorted(os.listdir(ready.folder)) == ["calls", "errors"]))
        self.assertFalse(asked.exists())

    def test_a_call_that_is_over_leaves_no_file(self):
        ready = self.ready()
        call = self.waiting(ready)
        self.assertGreater(len(os.listdir(ready.folder)), 2)
        call.kill()
        self.assertTrue(comes_true(lambda: sorted(os.listdir(ready.folder)) == ["calls", "errors"]))


if __name__ == "__main__":
    unittest.main()
