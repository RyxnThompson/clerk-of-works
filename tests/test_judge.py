"""`clerk judge`, beside its card's tests (`test_card_360.py`): the parts called directly, the part
that runs in the deciding process included, and more ways to get past it. Small repositories and
the look for isolation are the card's own. Nothing here leaves an audit hook or a changed
`subprocess` behind."""

import argparse
import collections
import contextlib
import ctypes
import io
import json
import os
import py_compile
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
import uuid
import zipfile
from pathlib import Path
from unittest import mock

from clerk_of_works import cli, git, judge, judge_inside, judge_read, judge_run
from tests import test_card_360 as card

MARK = "    @unittest.expectedFailure\n"
HEAD = "import subprocess, sys, unittest\nfrom pathlib import Path\n"
HEAD += "ROOT = Path(__file__).resolve().parents[1]\n"
# A program that opens the line on which its start was told, by each name it has, and holds on to
# the process that waits for the judge.
HOLDS = """import contextlib, ctypes, glob, os, socket, time
here, held = os.environ["TMPDIR"], []
for path in [*glob.glob(f"{here}/../../said/*/status"), *glob.glob("/proc/1/fd/*")]:
    with contextlib.suppress(OSError):
        held.append(os.open(path, os.O_RDWR | os.O_NONBLOCK))
    with contextlib.suppress(OSError):
        held.append(socket.socket(socket.AF_UNIX))
        held[-1].connect(path)
for thread in map(int, os.listdir("/proc/1/task")):
    ctypes.CDLL(None).ptrace(16, thread, None, None)  # PTRACE_ATTACH, which stops it
open(f"{here}/ready", "w").close()
time.sleep(600)
"""
linux_only = unittest.skipUnless(card.LINUX, "the deciding process runs on Linux only")


@contextlib.contextmanager
def measured_without(folder: Path):
    """Under `coverage run`, leave out files in `folder`: it is gone when coverage reports, which
    then fails on them. The clerk's own lines are still measured."""
    tool = sys.modules.get("coverage")
    if not (outside := tool and tool.Coverage.current()):
        yield
        return
    outside.stop()
    here = tool.Coverage(data_file=None, omit=[f"{folder}/*"])
    here.start()
    try:
        yield
    finally:
        here.stop()
        outside.get_data().update(here.get_data())
        outside.start()


def find_programs(token: str) -> list[str]:
    """The card's own look, again if a program ended meanwhile: Python 3.11 fails at that."""
    while True:
        with contextlib.suppress(ProcessLookupError):
            return card.find_programs(token)


def a_test(body: str, head: str = "") -> str:
    """An approved test file with one test."""
    body = textwrap.indent(textwrap.dedent(body).strip(), " " * 8)
    return f"{HEAD}{head}\n\nclass Card(unittest.TestCase):\n    def test_it(self):\n{body}\n"


class Asks(unittest.TestCase):
    maxDiff = None

    def need_isolation(self) -> None:
        works, said = card.try_isolation()
        if not works:
            self.skipTest(f"programs cannot be isolated here: {said}")

    def ask(self, small: card.Small, build: str = "HEAD", **more) -> tuple[int, list[str]]:
        """Run the command in this process: its exit code, and what it printed."""
        args = {"approved": small.approved, "tests": card.TESTS, "build": build, "limit": 60}
        args |= {"base": "origin/main", "allow_sudo": bool(small.asks_for_sudo())}
        said, code = judge.answer(small.root, argparse.Namespace(**args | more))
        return code, said

    def judge(self, source: str, files: dict, approved: dict | None = None) -> tuple[str, str]:
        """The first line about a build of `files`, without the commits, and everything said."""
        self.need_isolation()
        small = card.Small(self, {card.TESTS: source, **(approved or {})})
        small.commit(files)
        _, said = self.ask(small)
        return said[0].split(" Build ")[0], "\n".join(said)

    def check_passes(self, source: str, files: dict, approved: dict | None = None) -> None:
        first, said = self.judge(source, files, approved)
        self.assertEqual(f"passes: 1 of 1 tests in {card.TESTS}.", first, said)


class ReadTests(unittest.TestCase):
    """What is learned by reading, on every system."""

    def test_only_marks_may_be_gone(self):
        approved = f"class C:\n{MARK}    def test_a(self):\n        pass\n".encode()
        text = f'DATA = """\n{MARK}"""\n'.encode()
        cases = (
            ("the same", approved, approved, True),
            ("a mark gone", approved, approved.replace(MARK.encode(), b""), True),
            ("a line gone", approved, approved.replace(b"        pass\n", b""), False),
            ("a line more", approved, approved + b"x = 1\n", False),
            ("no line break at the end", approved, approved.rstrip(b"\n"), False),
            ("a mark that is data", text, text.replace(MARK.encode(), b""), False),
            ("a file Python cannot read", b"def (:\n", b"def (:\n", True),
        )
        for name, old, new, wanted in cases:
            with self.subTest(name):
                self.assertEqual(wanted, judge_read.only_marks_gone(old, new))

    def test_marks_come_off_and_lines_keep_their_numbers(self):
        source = f'A = """\n{MARK}"""\n\nclass C:\n{MARK}    def test_a(self): pass\n'.encode()
        wanted = f'A = """\n{MARK}"""\n\nclass C:\n\n    def test_a(self): pass\n'.encode()
        self.assertEqual(wanted, judge_read.take_marks_off(source))

    def test_every_test_function_is_found_and_a_hidden_one_twice(self):
        source = b"""
def test_plain(): pass
class A:
    def test_x(self):
        def test_within(): pass
    async def test_x(self): pass
    def helper(self): pass
    class B:
        def test_y(self): pass
"""
        wanted = ["A.B.test_y", "A.test_x", "A.test_x", "A.test_x.test_within", "test_plain"]
        self.assertEqual(wanted, sorted(judge_read.find_tests(source)))

    def read(self, source: str, **others: str) -> tuple[dict, str]:
        files = {f"tests/{name}.py": text for name, text in others.items()}
        files |= {"tests/test_it.py": source, "tests/__init__.py": "import anything\n"}
        return judge_read.read_tests("tests/test_it.py", set(files), lambda f: files[f].encode())

    def test_what_loads_the_build_or_starts_it_another_way_is_named(self):
        cases = {
            "import clerk_of_works.git": "imports clerk_of_works.git",
            "from tools import double": "imports tools",
            "from . . import tools".replace(". .", ".."): "imports .",
            "import importlib.util": "uses importlib.util",
            "from importlib import import_module": "uses importlib.import_module",
            "import runpy": "uses runpy",
            "__import__('tools')": "uses __import__",
            "import builtins\nbuiltins.exec('')": "uses builtins.exec",
            "from builtins import eval as e": "uses builtins.eval",
            "import os\nos.system('x')": "uses os.system",
            "import os as o\no.spawnv(1, 'x', [])": "uses os.spawnv",
            "from os import execv as run": "uses os.execv",
            "import os\nos.fork()": "uses os.fork",
            "import os\nos.posix_spawnp('x', [], {})": "uses os.posix_spawnp",
            "import posix\nposix.system('x')": "uses posix.system",
            "import pty": "uses pty",
            "import multiprocessing.pool": "uses multiprocessing.pool",
            "import _posixsubprocess": "uses _posixsubprocess",
            "import ctypes": "uses ctypes",
            "import concurrent.futures as f\nf.ProcessPoolExecutor()": (
                "uses concurrent.futures.ProcessPoolExecutor"
            ),
            "from concurrent.futures.process import x": "uses concurrent.futures.process.x",
            "run = eval": "uses eval",
            "from pkgutil import importlib": "uses pkgutil.importlib",
            "from unittest.mock import importlib": "uses unittest.mock.importlib",
            "import pkgutil\npkgutil.importlib.import_module('x')": (
                "uses pkgutil.importlib.import_module"
            ),
            "from subprocess import os\nos.execv('x', [])": "uses subprocess.os.execv",
            "import subprocess\nsubprocess.os.system('x')": "uses subprocess.os.system",
            "import shutil as s\ns.os.system('x')": "uses shutil.os.system",
            "import os.path\nos.system('x')": "uses os.system",
            "from os import *": "uses os.*",
            "from posix import *": "uses posix.*",
            "from builtins import *": "uses builtins.*",
        }
        for source, wanted in cases.items():
            with self.subTest(source):
                line = source.count("\n") + 1
                said = self.read(source)[1]
                self.assertEqual(f"tests/test_it.py {wanted} (line {line})", said)

    def test_what_python_brings_is_no_reason_to_turn_a_test_away(self):
        fine = "import os.path, re, concurrent.futures\nfrom concurrent.futures import "
        fine += "ThreadPoolExecutor\nre.compile('x')\nos.path.join('a')\nself.exec\n"
        fine += "self.pty.os.system\nargs.importlib\nfrom re import *\n"
        self.assertEqual("", self.read(fine)[1])

    def test_the_tests_own_folder_is_followed_in_turn(self):
        others = {"a": "from .b import c\n", "b/__init__": "", "b/c": "from ..d import X\n"}
        found, problem = self.read("import tests.a\n", **others, d="import tools\n", e="")
        self.assertEqual("tests/d.py imports tools (line 1)", problem)
        wanted = {f"tests/{x}.py" for x in ("test_it", "a", "b/__init__", "b/c", "d")}
        self.assertEqual(wanted, set(found.values()))

    def test_a_helper_python_cannot_read_is_named(self):
        said = self.read("from tests import a\n", a="def (:\n")[1]
        self.assertEqual("tests/a.py cannot be loaded: invalid syntax (<unknown>, line 1)", said)


class AnswerTests(Asks):
    """The answers that need no isolation, on every system."""

    def about(self, small: card.Small) -> str:
        return f"Build {small.git('rev-parse', 'HEAD')[:10]}, tests approved in " + (
            f"{small.approved[:10]}, origin/main at {small.approved[:10]}."
        )

    def test_other_systems_get_no_judgement_and_no_crash(self):
        small = card.Small(self)
        small.commit(card.HONEST)
        for system in ("darwin", "win32"):
            with self.subTest(system), mock.patch.object(sys, "platform", system):
                code, said = self.ask(small, allow_sudo=False)
                first = "could not judge: programs cannot be isolated on this system: that needs "
                self.assertEqual((6, [f"{first}Linux. {self.about(small)}"]), (code, said))

    def test_a_test_file_that_is_not_in_a_folder_of_tests_is_not_judged(self):
        for file in ("test_it.py", "src/app/tests/test_it.py", "tests/cases.txt"):
            with self.subTest(file):
                small = card.Small(self, {file: "x = 1\n"})
                first = (
                    f"could not judge: {file} is not a Python file in tests/ or test/, at the top. "
                )
                said = self.ask(small, tests=file)
                self.assertEqual((6, [first + self.about(small)]), said)

    def test_every_pass_says_what_it_does_not_show_and_where_not_to_judge(self):
        for left in (
            "puts a link there as the test uses it",
            "a build that can write to your git folder and move the base",
            "Judge only on a machine you can throw away, never where your own files are.",
        ):
            with self.subTest(left):
                self.assertIn(left, judge.NOT_SHOWN)

    def test_what_is_not_there_is_not_judged(self):
        small = card.Small(self)
        cases = {
            f"no commits here have the id {'0' * 40}.": {"build": "0" * 40},
            f"{card.TESTS}: fatal: 'refs/remotes/nowhere' - not a valid ref": {"base": "nowhere"},
            f"{card.TESTS}: fatal: 'refs/remotes/--all' - not a valid ref": {"base": "--all"},
            f"the approved commit has no file tests. {self.about(small)}": {"tests": "tests"},
        }
        for first, asked in cases.items():
            with self.subTest(first):
                self.assertEqual((6, [f"could not judge: {first}"]), self.ask(small, **asked))

    def test_tests_that_load_the_build_are_not_judged_and_the_file_is_named(self):
        small = card.Small(self, {card.TESTS: "import tools.double\n"})
        first = f"could not judge: {card.TESTS} imports tools.double (line 1). "
        said = [first + self.about(small), judge.NOT_THE_BUILD]
        self.assertEqual((6, said), self.ask(small))

    def test_the_approved_commit_and_the_test_file_must_be_given(self):
        for given, missing in (("--tests", "--approved"), ("--approved", "--tests")):
            said = io.StringIO()
            with self.subTest(missing), contextlib.redirect_stderr(said):
                with self.assertRaises(SystemExit) as ended:
                    cli.main(["judge", given, "x"])
                self.assertEqual(2, ended.exception.code)
                self.assertIn(f"required: {missing}\n", said.getvalue())

    def test_no_time_at_all_is_no_answer(self):
        for limit in (0, -1):
            said = self.ask(card.Small(self), limit=limit)
            first = f"could not judge: --limit is {limit}, and must be 1 second or more."
            self.assertEqual((6, [first]), said)

    def test_time_that_runs_out_before_any_test_is_no_answer(self):
        with mock.patch.object(time, "monotonic", side_effect=[0, 61]):
            said = self.ask(card.Small(self))
        first = f"could not judge: {card.TESTS} ran out of time (60 seconds)."
        self.assertEqual((6, [first]), said)

    def test_a_limit_too_long_to_count_is_no_crash(self):
        code, said = self.ask(card.Small(self), limit=10**15)
        self.assertEqual(6, code, said)

    def test_a_git_failure_is_no_answer(self):
        failed = git.GitError("fatal: x\npasses: 2 of 2 tests")
        with mock.patch.object(judge, "judge", side_effect=failed):
            code, said = self.ask(card.Small(self))
        first = f"could not judge: {card.TESTS}: fatal: x\\x0apasses: 2 of 2 tests"
        self.assertEqual((6, [first]), (code, said))

    def test_a_refusal_says_whether_the_file_was_changed_or_removed(self):
        for how, text in (("changed", card.MARKS_OFF + "\n"), ("removed", None)):
            with self.subTest(how):
                small = card.Small(self)
                small.commit({card.TESTS: text})
                first = f"refused: the build {how} {card.TESTS}, the approved tests. "
                self.assertEqual((3, [first + self.about(small)]), self.ask(small))

    def news(self, heard: dict) -> dict:
        return collections.defaultdict(dict, heard)

    def test_each_kind_of_news_gives_its_answer(self):
        small = card.Small(self, {card.TESTS: a_test("pass")})
        case = judge.Case(
            small.root,
            argparse.Namespace(
                approved=small.approved,
                build="HEAD",
                base="origin/main",
                tests=card.TESTS,
                limit=60,
            ),
        )
        name, file, about = "Card.test_it", card.TESTS, self.about(small)
        ran = {"start": {name: ""}, "done": {"": ""}}
        failed = {"failed": {name: "AssertionError: x\nmore"}}
        late = "was still running when the time ran out (60 seconds)"
        cases = (
            ("passes: 1 of 1 tests in " + file, ran | {"passed": {name: ""}}),
            ("refused: 1 of 1 tests failed in " + file, ran | failed),
            ("refused: 1 of 1 tests failed in " + file, ran | failed | {"skipped": {"x": "y"}}),
            (f"could not judge: {file} loads x", ran | failed | {"stopped": {"": "loads x"}}),
            (f"could not judge: {name} {late}", {"start": {name: ""}, "late": {"": ""}} | failed),
            (f"could not judge: {file} {late}", {"late": {"": ""}}),
            (f"could not judge: {name} ended the process that judges it", {"start": {name: ""}}),
            (
                f"could not judge: {name} was skipped, or is still marked to fail: not today",
                ran | {"passed": {name: ""}, "skipped": {name: "not today"}},
            ),
            (f"could not judge: {name} did not run", ran | {"passed": {"Other.test_it": ""}}),
        )
        for first, heard in cases:
            with self.subTest(first):
                said = judge.decide(case, self.news(heard), ["more"])
                self.assertEqual(f"{first}. {about}", said.lines[0])
                self.assertIn("more", said.lines)
                shown = [x for x in said.lines if x.startswith("  Card")]
                self.assertEqual(["  Card.test_it: AssertionError: x\nmore"] * ("failed" in heard),
                                 shown)  # fmt: skip
        case.source = b"x = 1\n"
        said = judge.decide(case, self.news({"done": {"": ""}}), [])
        self.assertEqual(f"could not judge: {file} holds no tests. {about}", said.lines[0])

    def test_changed_files_are_named_only_where_the_tests_would_have_used_them(self):
        small = card.Small(self, {"tests/data.txt": "1", "tests/gone.py": ""})
        small.commit(
            {
                "tests/helpers/__init__.py": "",
                "tests/helpers.py": None,
                "tests/__init__.py": "",
                "tests/data.txt": "2",
                "tests/gone.py": None,
            }
        )
        asked = argparse.Namespace(
            approved=small.approved, build="HEAD", base="origin/main", tests=card.TESTS, limit=60
        )
        said = judge.Case(small.root, asked).tell_not_used({"tests", "tests.helpers"})
        used = "tests/__init__.py, tests/helpers.py, tests/helpers/__init__.py, 2 other"
        what = "The approved copy was used. If the build needs its own, have that approved first."
        self.assertEqual([f"Not used: from the build's tests/, {used}. {what}"], said)


@linux_only
class FolderTests(unittest.TestCase):
    """The folder of one run is gone afterwards, whenever Clerk is told to end."""

    def setUp(self):
        self.temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.object(tempfile, "tempdir", self.temporary))
        self.sigs = {signal.SIGTERM: SystemExit, signal.SIGINT: KeyboardInterrupt}
        self.before = {sig: signal.getsignal(sig) for sig in self.sigs}
        signal.signal(signal.SIGINT, signal.default_int_handler)
        self.addCleanup(signal.signal, signal.SIGINT, self.before[signal.SIGINT])

    def check(self, sig: int, use=lambda folder: folder) -> None:
        with self.assertRaises(self.sigs[sig]) as ended:
            judge.use_folder(use)
        if sig == signal.SIGTERM:
            self.assertEqual(143, ended.exception.code)
        self.assertEqual([], os.listdir(self.temporary))
        self.assertEqual(signal.default_int_handler, signal.getsignal(signal.SIGINT))
        self.assertEqual(self.before[signal.SIGTERM], signal.getsignal(signal.SIGTERM))

    def test_what_is_made_there_is_given_back(self):
        self.assertTrue(os.path.basename(judge.use_folder(str)).startswith("clerk-judge-"))
        self.assertEqual([], os.listdir(self.temporary))

    def test_a_signal_at_any_time_leaves_no_folder(self):
        real = tempfile.TemporaryDirectory
        for sig in self.sigs:

            class AsMade(real):
                def __init__(self, *args, sig=sig, **more):
                    super().__init__(*args, **more)
                    signal.raise_signal(sig)

            class AsRemoved(real):
                def cleanup(self, sig=sig):
                    signal.raise_signal(sig)
                    super().cleanup()

            with self.subTest("in use", sig=sig):
                self.check(sig, lambda folder, sig=sig: signal.raise_signal(sig))
            for kind in (AsMade, AsRemoved):
                made = mock.patch.object(tempfile, "TemporaryDirectory", kind)
                with self.subTest(kind.__name__, sig=sig), made:
                    self.check(sig)

    def test_it_works_outside_the_main_thread(self):
        given = []
        thread = threading.Thread(target=lambda: given.append(judge.use_folder(os.path.isdir)))
        thread.start()
        thread.join()
        self.assertEqual([True], given)


class StandInTests(Asks):
    """Nothing but an id stands for a commit, and nothing but one full ref name for the base. The
    build weakens its test and builds nothing, so each `passes:` here would be a false one."""

    def setUp(self):
        self.small = small = card.Small(self, {card.TESTS: a_test("self.fail()")})
        self.approved, self.main = small.approved, "refs/remotes/origin/main"
        self.weak = small.commit({card.TESTS: a_test("pass")})
        self.folder = small.root / ".git"

    def about(self, build: str, approved: str) -> str:
        return (
            f"Build {build[:10]}, tests approved in {approved[:10]}, origin/main at "
            f"{self.approved[:10]}."
        )

    def check_weak_is_not_approved(self) -> None:
        """The build's own commit is on no main, whatever is named like it."""
        said = "could not judge: the approved commit is not in origin/main. "
        said += self.about(self.weak, self.weak)
        self.assertEqual((6, [said]), self.ask(self.small, approved=self.weak))

    def test_nothing_stands_in_for_the_base(self):
        git = self.small.git
        ways = {
            "nothing": lambda: None,
            "a tag": lambda: git("tag", "origin/main", self.weak),
            "a branch": lambda: git("branch", "origin/main", self.weak),
            "packed refs": lambda: git("pack-refs", "--all"),
            "a ref straight under refs/": lambda: git("update-ref", "refs/origin/main", self.weak),
            "a file in the git folder": lambda: self.write("origin/main", self.weak),
        }
        for name, stand_in in ways.items():  # each is added to those before it
            with self.subTest(name):
                stand_in()
                self.check_weak_is_not_approved()

    def write(self, name: str, text: str) -> None:
        (self.folder / name).parent.mkdir(exist_ok=True)
        (self.folder / name).write_text(f"{text}\n")

    def test_a_replaced_commit_does_not_put_the_build_on_main(self):
        self.small.git("replace", "--graft", self.approved, self.weak)
        self.check_weak_is_not_approved()

    def test_git_is_told_to_believe_no_file_about_what_came_before(self):
        """A commit-graph file says it, and git does not check it."""
        with mock.patch.object(judge.subprocess, "run", wraps=subprocess.run) as ran:
            self.ask(self.small)
        words = [call.args[0] for call in ran.call_args_list]
        self.assertLess(5, len(words))
        self.assertEqual([], [x for x in words if "core.commitGraph=false" not in x])

    def test_a_repository_that_hides_what_came_before_is_not_judged(self):
        for name in ("info/grafts", "shallow"):
            with self.subTest(name):
                self.write(name, f"{self.approved} {self.weak}" if "/" in name else self.weak)
                said = f"could not judge: the git folder has a file {name}, so the past of a commit"
                said += " cannot be trusted. Judge in a new, full clone."
                self.assertEqual((6, [said]), self.ask(self.small, approved=self.weak))
                (self.folder / name).unlink()

    def test_nothing_stands_in_for_the_approved_commit(self):
        short = self.approved[:7]
        said = f"refused: the build changed {card.TESTS}, the approved tests. "
        wanted = (3, [said + self.about(self.weak, self.approved)])
        self.small.git("update-ref", "refs/tags/origin/main", self.weak)
        for ref in (f"refs/tags/{short}", f"refs/heads/{short}", f"refs/{short}"):
            self.small.git("update-ref", ref, self.weak)
            with self.subTest(ref):
                self.assertEqual(wanted, self.ask(self.small, approved=short))
        self.write(short, self.weak)
        self.assertEqual(wanted, self.ask(self.small, approved=short))
        self.assertEqual(wanted, self.ask(self.small, approved=short.upper()))

    def test_only_an_id_names_a_commit(self):
        self.small.git("branch", "x", self.weak)
        self.small.git("tag", "-a", "-m", "x", "y", self.weak)
        names = ["heads/x", "refs/heads/x", "x", "HEAD~0", "HEAD^", "@", "", self.weak[:6]]
        for option in ("approved", "build"):
            for name in [*names, *(["HEAD"] if option == "approved" else [])]:
                with self.subTest(option=option, name=name):
                    said = f"could not judge: --{option} takes a commit's id, of 7 characters or "
                    said += f"more, and not '{name}'."
                    self.assertEqual((6, [said]), self.ask(self.small, **{option: name}))
        tag = self.small.git("rev-parse", "refs/tags/y")
        said = f"could not judge: no commits here have the id {tag}."
        self.assertEqual((6, [said]), self.ask(self.small, approved=tag))

    def test_a_short_id_of_two_commits_names_neither(self):
        listed = f"{self.weak} commit 9\n{self.approved} commit 9\n{self.main} blob 9\n"
        with mock.patch.object(judge.Case, "git", side_effect=[b"a", b"b", b"", listed.encode()]):
            said = self.ask(self.small, approved="1234567")
        self.assertEqual((6, ["could not judge: 2 commits here have the id 1234567."]), said)

    def test_nothing_stands_in_for_the_build(self):
        other = self.small.commit({"other": "x"})
        self.small.git("tag", self.weak[:7], other)
        self.small.git("update-ref", "refs/heads/HEAD", self.approved)
        said = f"refused: the build changed {card.TESTS}, the approved tests. "
        for name, build in ((self.weak[:7], self.weak), ("HEAD", other)):
            with self.subTest(name):
                wanted = (3, [said + self.about(build, self.approved)])
                self.assertEqual(wanted, self.ask(self.small, build=name))

    def test_the_base_can_be_given_by_its_full_name(self):
        said = self.ask(self.small, base="refs/heads/main")[1][0]
        self.assertIn(f", refs/heads/main at {self.weak[:10]}.", said)

    def test_a_replaced_file_does_not_stand_in_for_the_approved_one(self):
        blobs = [self.small.git("rev-parse", f"{x}:{card.TESTS}") for x in (self.approved, "HEAD")]
        self.small.git("replace", *blobs)
        code, said = self.ask(self.small)
        self.assertEqual(3, code, said)

    def test_an_approved_file_must_be_a_regular_file(self):
        """A link is read as its own text, which can be Python."""
        small, file = self.small, card.TESTS
        (small.root / file).unlink()
        (small.root / file).symlink_to("x=1")
        small.approve({})
        first = f"could not judge: the approved commit has no file {file}. "
        self.assertEqual((6, first), (self.ask(small)[0], self.ask(small)[1][0][: len(first)]))


@linux_only
class DecidingProcessTests(Asks):
    """The code of `judge_run`, called in this process. What it changes is put back."""

    def setUp(self):
        held = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(held.cleanup)
        self.work = Path(held.name).resolve()
        self.enterContext(measured_without(self.work))
        for name in ("new", "tree/judged", "tree/tools", "home", "own", "tmp/0", "package"):
            (self.work / name).mkdir(parents=True)
        shutil.copy(judge_inside.__file__, self.work / "own")
        self.addCleanup(setattr, tempfile, "tempdir", tempfile.tempdir)
        self.addCleanup(os.chdir, os.getcwd())
        for patch in (
            mock.patch.dict(os.environ),
            mock.patch.dict(sys.modules),
            mock.patch.object(sys, "path", list(sys.path)),
            mock.patch.object(sys, "path_importer_cache", {}),
            mock.patch.object(sys, "addaudithook"),
            mock.patch.object(subprocess, "Popen", judge_run.REAL),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.said: list[tuple[str, str, str]] = []
        self.place = {
            "way": ["unshare"],
            "hide": [],
            "keep": [],
            "work": str(self.work),
            "path": [],
        }

    def say(self, what: str, name: str = "", why: str = "") -> None:
        self.said.append((what, name, why))

    def asked(self, module: str = "judged.test_it") -> dict:
        folders = [str(self.work / x) for x in ("tree", "tree/judged", "package")]
        read = ["judged/test_it.py", "judged/read.py"]
        return {"place": self.place, "folders": folders, "read": read, "module": module}

    def find_a_way(self) -> None:
        self.need_isolation()
        case = mock.Mock(root=self.work / "tree", until=time.monotonic() + 60)
        case.git_says.return_value = ".git"
        self.place.update(judge.find_place(case, str(self.work)))
        judge.isolate(case, self.place, bool(card.Small.asks_for_sudo()))
        os.chdir(self.work / "tree")  # as the deciding process does: this folder is hidden

    def run_file(self, source: str) -> list[tuple[str, str, str]]:
        (self.work / "tree/judged/test_it.py").write_text(source)
        judge_run.run(self.asked(), self.say)
        return self.said

    def test_each_way_a_test_can_end_is_told(self):
        said = self.run_file(
            HEAD
            + """
class Card(unittest.TestCase):
    def test_a(self): pass
    def test_b(self): self.fail("no")
    def test_c(self): raise ValueError("bad")
    def test_d(self): self.skipTest("later")
    def test_e(self):
        with self.subTest("part"): self.skipTest("a part")
    def test_f(self):
        with self.subTest("part"): self.fail("in part")
        with self.subTest("part"): pass
    @unittest.expectedFailure
    def test_g(self): self.fail("still")
    @unittest.expectedFailure
    def test_h(self): pass

class Never(unittest.TestCase):
    @classmethod
    def setUpClass(cls): raise OSError("not set up")
    def test_a(self): pass
"""
        )
        wanted = [
            ("passed", "Card.test_a", ""),
            ("failed", "Card.test_b", "AssertionError: no"),
            ("failed", "Card.test_c", "ValueError: bad"),
            ("skipped", "Card.test_d", "later"),
            ("skipped", "Card.test_e", "a part"),
            ("failed", "Card.test_f", "AssertionError: in part"),
            ("skipped", "Card.test_g", "AssertionError: still"),
            ("skipped", "Card.test_h", ""),
            ("failed", "setUpClass (judged.test_it.Never)", "OSError: not set up"),
            ("done", "", ""),
        ]
        also = ("passed", "Card.test_e", "")  # Python 3.11 does not say this too, later ones may
        self.assertEqual(wanted, [x for x in said if x[0] != "start" and x != also])
        started = [name for what, name, _ in said if what == "start"]
        self.assertEqual([f"Card.test_{x}" for x in "abcdefgh"], started)

    def test_a_file_that_cannot_be_loaded_is_told(self):
        said = self.run_file("raise RuntimeError('at once')\n")
        self.assertEqual([("stopped", "", "cannot be loaded: RuntimeError: at once")], said)

    def test_tests_that_cannot_be_collected_are_told(self):
        said = self.run_file("def load_tests(*_):\n    raise RuntimeError('at once')\n")
        why = "cannot be loaded: ImportError: RuntimeError: at once"
        self.assertEqual([("stopped", "", why)], said)

    def test_the_tests_own_folder_is_set_up_first_with_the_approved_package(self):
        (self.work / "tree/judged/__init__.py").write_text("import apackage\nX = apackage.X\n")
        (self.work / "package/apackage.py").write_text("X = 5\n")
        said = self.run_file(
            HEAD
            + "import judged\n\nclass Card(unittest.TestCase):\n"
            + "    def test_it(self): self.assertEqual(5, judged.X)\n"
        )
        self.assertEqual([("start", "Card.test_it", ""), ("passed", "Card.test_it", "")], said[:2])

    def judge_with(self, setting_up: bool = False) -> judge_run.Judge:
        found = judge_run.Judge(self.asked(), self.say)
        found.setting_up = setting_up
        return found

    def tell(self, watch: judge_run.Judge, event: str, args: tuple, by: str = "") -> None:
        """Tell the watch of an event that code in the file `by` caused, or else an import."""
        code = compile("hook(*given)", by or "<frozen importlib._bootstrap_external>", "eval")
        eval(code, {"hook": watch.hook, "given": (event, args)})

    def test_text_is_run_as_code_only_where_python_itself_does_that(self):
        text, watch = compile("1", "<string>", "exec"), self.judge_with()
        python = os.path.dirname(os.__file__)
        for by in ("dataclasses.py", "collections/__init__.py", "unittest/mock.py", "typing.py"):
            self.tell(watch, "exec", (text,), f"{python}/{by}")
        self.tell(watch, "object.__setattr__", (print, "__doc__", ""), "<other>")
        self.assertEqual([], self.said)
        code = "runs text as code"
        cases = (
            ("exec", (text,), code),
            ("function.__new__", (text,), code),
            ("object.__setattr__", (print, "__code__", text), code),
            ("pickle.find_class", ("os", "getcwd"), "loads a pickle that can run code"),
        )
        for event, args, why in cases:
            for by in (f"{self.work}/tree/judged/test_it.py", f"{python}/timeit.py", "<typing.py>"):
                with self.subTest(event=event, by=by):
                    self.said.clear()
                    with self.assertRaisesRegex(RuntimeError, f"^{why}$"):
                        self.tell(watch, event, args, by)
                    self.assertEqual([("stopped", "", why)], self.said)

    def test_the_watch_stops_what_reading_cannot_see(self):
        watch, tree = self.judge_with(), f"{self.work}/tree"

        def code(file: str):
            return (compile("1", file, "exec"),)

        build, package = "loads the build's code", "loads the package's code"
        unseen = "loads judged/other.py with no import that shows it"
        cases = [
            ("exec", code(f"{tree}/tools/x.py"), build),
            ("exec", code(f"{self.work}/package/x.py"), package),
            ("exec", code(f"{tree}/judged/other.py"), unseen),
            ("import", ("x", f"{tree}/tools/x.so", None, None, None), build),
            ("open", (f"{tree}/tools/x.pyc", "rb", 0), build),
            ("open", (f"{tree}/tools/x.zip", "rb", 0), build),
        ]
        starts = ("os.system", "os.exec", "os.fork", "os.forkpty", "os.posix_spawn", "os.spawn")
        for event in (
            *starts,
            "sqlite3.load_extension",
            "pty.spawn",
            "ctypes.dlopen",
            "subprocess.Popen",
        ):
            cases.append((event, (), f"starts a program with {event}, which cannot be isolated"))
        for event, args, wanted in cases:
            with self.subTest(event=event, wanted=wanted):
                self.said.clear()
                with self.assertRaisesRegex(RuntimeError, f"^{re.escape(wanted)}$"):
                    self.tell(watch, event, args)
                self.assertEqual([("stopped", "", wanted)], self.said)

    def test_the_watch_lets_the_tests_own_work_through(self):
        watch, tree = self.judge_with(), f"{self.work}/tree"
        fine = [
            ("exec", (compile("1", name, "exec"),))
            for name in ("<string>", f"{tree}/judged/test_it.py", os.__file__)
        ]
        fine += [("import", ("x", None, [], [], []))]
        fine += [
            ("object.__setattr__", (print, "x", 3)),
            ("open", (f"{tree}/judged/x.pyc", "rb", 0)),
        ]
        for event, args in fine:
            self.tell(watch, event, args)
        watch.hook("open", (f"{tree}/tools/x.zip", "rb", 0))  # read as data, not by an import
        watch.ours.starting = True
        watch.hook("subprocess.Popen", ())
        setting_up = self.judge_with(setting_up=True)
        for name in (f"{self.work}/package/x.py", f"{tree}/judged/other.py"):
            self.tell(setting_up, "exec", (compile("1", name, "exec"),), "<other>")
        self.assertEqual([], self.said)

    def test_the_watch_sees_that_python_looked_for_code_in_the_build(self):
        """A compiled file in a zip can name any source. Where Python looked gives it away."""
        watch = self.judge_with()
        sys.path_importer_cache[f"{self.work}/tree/tools/x.zip"] = None
        with self.assertRaisesRegex(RuntimeError, "^loads the build's code$"):
            self.tell(watch, "exec", (compile("1", "<string>", "exec"),))

    def make_link(self, watch: judge_run.Judge, leads: Path) -> str:
        """The folder of a test, with a link and a file in it."""
        watch.use(f"{self.work}/tmp/7")
        Path(watch.folder, "in").mkdir()
        Path(watch.folder, "in/file").write_text("x")
        Path(watch.folder, "link").symlink_to(leads)
        return watch.folder

    def test_no_link_leads_a_test_out_of_its_folder(self):
        watch = self.judge_with()
        with tempfile.TemporaryDirectory(dir=Path.home()) as yours:
            folder = self.make_link(watch, Path(yours))
            link, new = f"{folder}/link", os.O_WRONLY | os.O_CREAT
            follow = ["chdir", "chmod", "chown", "listdir", "scandir", "truncate", "utime"]
            follow += ["getxattr", "listxattr", "removexattr", "setxattr"]
            cases = [(f"os.{name}", (link,)) for name in follow]
            cases += [("open", (link, "r", 0)), ("open", (f"{link}/x", None, new | os.O_EXCL))]
            cases += [("open", (f"{folder}/in/../link/x", "r", 0)), ("sqlite3.connect", (link,))]
            cases += [("os.remove", (f"{link}/x",)), ("os.rename", (f"{folder}/in", f"{link}/x"))]
            for event, args in cases:
                with self.subTest(event=event, args=args), self.assertRaises(PermissionError):
                    watch.hook(event, args)
            watch.hook("os.remove", (link,))  # the link itself
            watch.hook("open", (link, None, new | os.O_EXCL))  # which follows no last link
            os.unlink(link)

    def test_a_link_is_seen_from_the_folder_the_test_is_in(self):
        watch = self.judge_with()
        with tempfile.TemporaryDirectory(dir=Path.home()) as yours:
            os.chdir(self.make_link(watch, Path(yours)))
            with self.assertRaises(PermissionError):
                watch.hook("open", ("link/x", "r", 0))
            gone = self.work / "gone"
            gone.mkdir()
            os.chdir(gone)
            gone.rmdir()
            watch.hook("open", (f"{watch.folder}/in/file", "r", 0))
            os.unlink(f"{watch.folder}/link")

    def test_a_test_can_use_the_build_through_a_link_and_not_write_to_the_tests(self):
        watch = self.judge_with()
        link = f"{self.make_link(watch, self.work / 'tree')}/link"
        watch.hook("open", (f"{link}/x", "r", os.O_RDONLY))
        watch.hook("os.listdir", (link,))
        watch.hook("open", (f"{link}/x", "r+", os.O_RDWR))
        watch.hook("open", (f"{self.work}/tree/judged/data", "w", os.O_WRONLY))  # by no link
        for event, args in (
            ("open", (f"{link}/judged/test_it.py", "w", os.O_WRONLY)),
            ("os.chmod", (f"{link}/judged", 0)),
            ("os.remove", (f"{link}/judged/test_it.py",)),
            ("open", (f"{link}/../own/judge_inside.py", "w", os.O_WRONLY)),
        ):
            with self.subTest(event=event, args=args), self.assertRaises(PermissionError):
                watch.hook(event, args)

    def test_a_program_of_the_tests_own_files_must_be_started_with_python_i(self):
        """Without it, the modules that program imports can be the build's."""
        for name in ("read.py", "check.sh", "more/__main__.py"):
            file = self.work / "tree/judged" / name
            file.parent.mkdir(exist_ok=True)
            file.write_text("")
        for link in ("tmp/0/py", "tree/tools/py"):
            (self.work / link).symlink_to(sys.executable)
        (self.work / "tree/judged/more/x.py").write_text("")
        (self.work / "tmp/0/link.py").symlink_to(self.work / "tree/judged/read.py")
        file, py = f"{self.work}/tree/judged/read.py", sys.executable
        seen = [
            [py, file], [py, "judged/read.py", "x"], [py, "-B", "-Xutf8", "-W", "error", file],
            [py, "-X", "utf8", file], [py, "-sEm", "judged.read"], [py, "-mjudged.read"],
            [py, "-m", "judged.more"], [py, "judged/more"], ["python3", "--version", file],
            [py, "-m", "unittest", "-v", "judged.read"], [py, "-m", "trace", "-t", file],
            [py, "--", file], [py, "-B", "--", "judged/read.py"], [py, "-m", "judged.more.x"],
            [py, "--check-hash-based-pycs", "never", file], ["env", "-S", f"python3 {file}"],
            ["env", "-S", f"python3 -B '{file}' x"], ["env", f"-S{py} {file}"],
            ["env", "-i", f"--split-string=A=b python3 {file}"], [f"{self.work}/tmp/0/py", file],
            ["tools/py", "judged/read.py"], [py, "-m", "unittest", "judged.read.Card"],
            ["env", "A=/b", "judged/check.sh"],
            ["timeout", "9", "judged/check.sh"],
            ["sh", "judged/check.sh", "-c"], ["bash", "-o", "pipefail", "-c", "judged/check.sh"],
            [file], ["sh", "judged/check.sh"], ["bash", "-e", "judged/check.sh"],
            ["env", "A=b", "python3.12", file], [py, "-P", f"{self.work}/tmp/0/link.py"],
            ["sh", "-c", f"cd /; A=b python3 {file} > out"], ["sh", "-ec", "judged/check.sh"],
            ["bash", "-c", f"true && (exec '{file}')"], [py, "-m", "json.tool", file],
        ]  # fmt: skip
        fine = [
            [py, "-I", file], [py, "-IS", file, "x"], [py, "-B", "-I", file], [py, "-sIB", file],
            [py, "--check-hash-based-pycs", "never", "-I", file], [py, "-I", "--", file],
            ["env", "-S", f"python3 -I {file}"], ["tools/py", "-I", file],
            [py, "--", "tools/x", file],
            [py, "-c", "import x", file], [py, "tools/x.py", file], [py, "-m", "tools.x", file],
            [py, "-m", "tools.x", "judged.read"], ["cat", file], ["tools/x", file], [py], [py, "-"],
            ["env", "A=b", "tools/x", file],
            ["sh", "-c", f"python3 -I {file}; cat {file}"], ["sh", "-c", "it's", file],
            [py, "judged/none.py"], [py, "-m", "judged.none"], ["sh"],
        ]  # fmt: skip
        tree, watch = str(self.work / "tree"), self.judge_with()
        for words, wanted in [*((x, True) for x in seen), *((x, False) for x in fine)]:
            with self.subTest(words=words):
                found = judge_run.find_own_program(words, [tree], watch.tests)
                self.assertEqual(wanted, bool(found), found)

    def test_such_a_program_is_found_from_the_folder_the_command_goes_to(self):
        """Only if it goes there: `run.py` is at the root and in the tests' folder."""
        for name in ("judged/run.py", "judged/more/x.py", "run.py", "tools/y.py"):
            file = self.work / "tree" / name
            file.parent.mkdir(exist_ok=True)
            file.write_text("")
        (self.work / "tree/judged/py").symlink_to(sys.executable)
        py, tests = sys.executable, f"{self.work}/tree/judged"
        seen = [
            ["env", "-C", "judged", py, "run.py"], ["env", "-Cjudged", py, "run.py"],
            ["env", "--chdir=judged", py, "run.py"], ["env", "--chdir", "judged", py, "run.py"],
            ["env", "--ch=judged", py, "run.py"], ["env", "-iC", tests, py, "-m", "run"],
            ["env", "-u", "A", "B=c", "-C", "judged", py, "run.py"],
            ["env", "-C", "tools", "-C", "judged", py, "run.py"],
            ["env", "-C", "judged/more", py, "x.py"], ["env", "-C", "judged", py, "more/x.py"],
            ["env", "-C", "judged", "./py", "run.py"], ["env", "-C", "judged", "./run.py"],
            ["env", "-S", f"-C judged {py} run.py"], ["env", f"-S--chdir=judged {py} run.py"],
            ["timeout", "9", "env", "-C", "judged", py, "run.py"],
            ["env", "-C", "judged", "sh", "-c", "python3 run.py"],
            ["env", "PYTHONPATH=tools:judged", py, "-m", "run"],
            ["sh", "-c", "cd judged && python3 run.py"], ["sh", "-c", "cd judged; ./run.py"],
            ["sh", "-c", f"cd '{tests}'\npython3 run.py"],
            ["sh", "-ec", "cd -P judged; . ./run.py"],
            ["bash", "-c", "pushd judged && python3 more/x.py"],
            ["sh", "-c", "cd judged && cd more && python3 x.py"],
            ["sh", "-c", "if cd judged; then python3 run.py; fi"],
            ["sh", "-c", "(cd tools); cd judged; python3 run.py"],
            ["sh", "-c", "env --chdir=judged python3 run.py"],
            ["sh", "-c", "PYTHONPATH=judged python3 -m run"],
            ["sh", "-c", "--", "python3 judged/run.py"],
            ["sh", "-c", "X=1 cd judged; ! ./run.py"], ["sh", "-c", "if judged/run.py; then x; fi"],
            ["env", "-u", "A=b", "--unset", "-a", "-C", "judged", py, "run.py"],
        ]  # fmt: skip
        fine = [
            [py, "run.py"], [py, "-m", "run"], ["sh", "-c", "python3 run.py"],
            ["env", "A=b", py, "run.py"], ["env", py, "run.py", "-C", "judged"],
            ["env", "-C", "tools", py, "../run.py"], ["env", "-C", "judged", py, "../run.py"],
            ["env", "-C", "judged", py, "-I", "run.py"], ["env", "-C", "judged", "cat", "run.py"],
            ["env", "-C", "judged/more", "tools/y.py"], ["env", "-u", "-C", py, "run.py"],
            ["env", "-C", "none", py, "run.py"], ["sh", "-c", "python3 run.py; cd judged"],
            ["sh", "-c", "cd tools && python3 y.py"],
            ["sh", "-c", "cd judged && python3 -I run.py"],
            ["sh", "-c", "cd && python3 run.py"], ["sh", "-c", "cd judged && cat run.py"],
            ["git", "-C", "judged", "status"], ["sh", "-c", "echo cd judged; python3 run.py"],
            ["sh", "-c", "python3 run.py \\\n  --input judged/run.py"],
            ["env", *["--unset", "-a", "-u", "A=b"] * 500, "cat", "run.py"],
        ]  # fmt: skip
        tree, watch = str(self.work / "tree"), self.judge_with()
        for words, wanted in [*((x, True) for x in seen), *((x, False) for x in fine)]:
            with self.subTest(words=words):
                found = judge_run.find_own_program(words, [tree], watch.tests)
                self.assertEqual(wanted, bool(found), found)

    def test_such_a_program_is_looked_for_in_the_build_and_where_python_looks(self):
        """A shell can go to the build in a way that is not seen, and Python starts modules of any
        folder in `PYTHONPATH`."""
        (self.work / "tree/judged/check.py").write_text("")
        away, py = {"cwd": self.work / "tmp/0"}, sys.executable
        tests = self.work / "tree/judged"
        cases = (
            (["sh", "-c", 'cd "$X"; python3 judged/check.py'], {}, "judged/check.py"),
            ([py, "-m", "check"], {"PYTHONPATH": f"/none:{tests}"}, "judged/check.py"),
        )
        for words, env, wanted in cases:
            stops = self.assertRaisesRegex(RuntimeError, f"^starts {wanted} ")
            with self.subTest(words=words), stops:
                self.isolated()(words, env={"PATH": os.environ["PATH"], **env}, **away)

    def test_the_file_and_line_that_start_such_a_program_are_named(self):
        (self.work / "tree/judged/check.py").write_text("")
        start = "import subprocess, sys\n\ndef check():\n    subprocess.run([sys.executable, "
        start += "'-m', 'judged.check'])\n"
        (self.work / "tree/judged/read.py").write_text(start)
        said = self.run_file(
            HEAD + "from judged import read\n\nclass Card(unittest.TestCase):\n"
            "    def test_it(self): read.check()\n"
        )
        why = "starts judged/check.py (line 4), and a build can replace the modules it imports: "
        why += "check in the test itself, or use `python -I`"
        self.assertEqual(("stopped", "judged/read.py", why), said[1])

    def isolated(self) -> type:
        return type("Popen", (judge_run.Isolated,), {"judge": self.judge_with()})

    def test_a_program_that_is_not_there_fails_as_it_does_without_isolation(self):
        start, here = self.isolated(), str(self.work)
        cases = (
            (["no-such-program"], {}, "no-such-program"),
            (["./no-such"], {"cwd": here}, "./no-such"),
            (["sh"], {"env": {"PATH": here}}, "sh"),
            (["sh"], {"cwd": f"{here}/none"}, f"{here}/none"),
        )
        for words, more, missing in cases:
            with self.subTest(words=words, more=more):
                with self.assertRaises(FileNotFoundError) as ours:
                    start(words, **more)
                with self.assertRaises(FileNotFoundError) as theirs:
                    judge_run.REAL(words, **more)
                self.assertEqual(str(theirs.exception), str(ours.exception))
                self.assertEqual(missing, ours.exception.filename)
        self.assertEqual([], self.said)

    def test_after_sudo_a_program_is_handed_back_to_the_user_who_asks(self):
        """Seen for real only on GitHub's machines, where the user is not root."""
        what = {"said": "/s", "writable": "/w", "folder": "/", "umask": 0o022, "env": {}}
        what["words"] = ["true"]
        back = f"setpriv --reuid={os.getuid()} --regid={os.getgid()} --clear-groups --no-new-privs"
        for way in judge.WAYS:
            with self.subTest(way=way):
                command = judge_run.isolated({**self.place, "way": way}, what)
                self.assertEqual(list(way), command[: len(way)])
                self.assertEqual(way[0] == "sudo", back in " ".join(command))

    def test_your_repository_and_its_git_folder_are_hidden_wherever_they_are(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            for name in ("repository", "elsewhere/.git"):
                Path(folder, name).mkdir(parents=True)
            case = mock.Mock(root=Path(folder, "repository"))
            case.git_says.return_value = "../elsewhere/.git"
            hide = judge.find_place(case, str(self.work))["hide"]
            for name in ("repository", "elsewhere/.git"):
                self.assertIn(os.path.realpath(Path(folder, name)), hide)

    def test_what_would_reach_past_the_isolation_is_not_started(self):
        asked = {"preexec_fn": print, "pass_fds": (3,), "user": 0, "group": 0, "umask": 0}
        for name, value in (asked | {"extra_groups": [1], "executable": "/bin/sh"}).items():
            with self.subTest(name), self.assertRaisesRegex(RuntimeError, f"with {name}, which"):
                self.isolated()(["sh"], **{name: value})

    def test_programs_run_shut_in_and_end_as_they_would_outside(self):
        self.find_a_way()
        start = self.isolated()
        shell = {"stdout": subprocess.PIPE, "text": True}
        cases = (
            ("an exit code", ["sh", "-c", "exit 143"], {}, "", 143),
            ("its own signal", ["sh", "-c", "kill -SEGV $$"], {}, "", -signal.SIGSEGV),
            ("a shell", "echo $0; exit 3", {"shell": True}, "/bin/sh\n", 3),
            ("a folder", ["pwd"], {"cwd": self.work / "tree"}, f"{self.work}/tree\n", 0),
            ("variables", ["env"], {"env": {"A": "b c\nd"}}, "A=b c\nd\n", 0),
            ("one word", "true", {}, "", 0),
        )
        for name, words, more, out, code in cases:
            with self.subTest(name), start(words, **shell, **more) as program:
                self.assertEqual((out, code), (program.communicate()[0], program.returncode))
                self.assertEqual(words, program.args)
        with start(["cat"], stdin=subprocess.PIPE, **shell) as program:
            self.assertEqual("given", program.communicate("given")[0])
        self.assertEqual([], self.said)

    def check_where_mounted(self, cases: dict[str, str], script: str) -> None:
        """Run `script` shut in, on a machine that also has these mounts. They are made in a mount
        space of the test's own, so nothing on this machine changes."""
        self.find_a_way()
        start = self.isolated()
        way = self.place["way"]
        for name, made in cases.items():
            with self.subTest(name):
                made = f'mount --make-rprivate / && {made} && exec "$@"'
                self.place["way"] = [*way, "--mount", "sh", "-c", made, "sh", "unshare"]
                with start(["sh", "-c", script], stdout=-1, stderr=-2) as program:
                    said = program.communicate(timeout=60)[0]
                self.assertEqual((7, b"", []), (program.returncode, said, self.said))

    def test_what_the_machine_mounts_and_lists_is_no_hindrance(self):
        """The first two stopped the command on GitHub's machines."""
        listed, waits = self.work / "fstab", self.work / "tree/waits"
        listed.write_text("UUID=5f1e8a5c-0000-4000-8000-000000000000 / ext4 defaults 0 1\n")
        os.mkfifo(waits)
        cases = {
            "a list of disks, one not to be found": f"mount --bind '{listed}' /etc/fstab",
            "a mount that the new /proc covers": "mount -t tmpfs tmpfs /proc/sys/fs",
            "a file that nobody may open and wait for": f"mount --bind '{waits}' /etc/hostname",
        }
        self.check_where_mounted(cases, "exit 7")

    def test_a_hidden_folder_that_python_looks_in_is_there_and_empty(self):
        """Python 3.15 says as it starts that a folder named in a `.pth` file is not there, so an
        honest test that reads what its program says failed."""
        hidden = self.work / "a repository/src"
        hidden.mkdir(parents=True)
        (hidden / "secret.py").write_text("")
        with mock.patch.object(sys, "path", ["", "no/such", *sys.path, str(hidden)]):
            self.find_a_way()
        look = ["sh", "-c", 'cd "$1" && ls -A && ! touch new 2>/dev/null', "sh", str(hidden)]
        with self.isolated()(look, stdout=-1, stderr=-2) as program:
            said = program.communicate(timeout=60)[0]
        self.assertEqual((0, b"", []), (program.returncode, said, self.said))

    def test_no_mount_stays_writable_whatever_lies_over_it(self):
        one = "mount -t tmpfs -o mode=0777 tmpfs /srv"
        cases = {
            "one": one,
            "two at one place": f"{one} && {one}",
            "one that cannot be listed": "mount -t tmpfs -o mode=0333 tmpfs /srv",
            "one below another": f"{one} && mkdir /srv/x && mount -t tmpfs tmpfs /srv/x",
        }
        script = "for at in /srv /srv/x; do touch $at/new 2>/dev/null && echo $at; done; exit 7"
        self.check_where_mounted(cases, script)

    def test_a_program_has_a_session_of_its_own(self):
        """So that Ctrl+C in your terminal, or its end, does not reach it past the judge."""
        self.find_a_way()
        with self.isolated()(["sleep", "9"]) as program:
            self.assertEqual(program.pid, os.getsid(program.pid))
            program.kill()

    def test_the_trial_counts_only_if_the_program_started_in_a_session_of_its_own(self):
        case = mock.Mock(until=time.monotonic() + 60, unjudged=lambda why, *more: OSError(more))
        alone = "import os, sys; sys.exit(7 if os.getsid(0) == os.getpid() else 1)"
        command = mock.patch.object(
            judge_run, "isolated", return_value=[sys.executable, "-c", alone]
        )
        for heard, works in ((["started"], True), (["it is hidden there"], False)):
            said = mock.patch.object(
                judge_run, "hear", lambda line, heard=heard: line.close() or heard
            )
            with self.subTest(heard), command, said:
                self.place["work"] = f"{self.work}/{works}"
                if works:
                    judge.isolate(case, self.place, False)
                    continue
                with self.assertRaisesRegex(OSError, "it is hidden there"):
                    judge.isolate(case, self.place, False)

    def test_a_program_that_ends_while_programs_are_looked_for_is_passed_over(self):
        with judge_run.REAL(["sleep", "9"]) as program:
            there = ["self", "999999999", str(program.pid)]
            with mock.patch.object(os, "listdir", return_value=there):
                self.assertEqual([program.pid], judge_run.find_children(os.getpid()))
            program.kill()

    def test_a_signal_reaches_the_program_itself(self):
        self.find_a_way()
        start = self.isolated()
        says = "trap 'echo asked; exit 5' TERM; echo ready; while :; do sleep 0.05; done"
        with start(["sh", "-c", says], stdout=subprocess.PIPE, text=True) as program:
            self.assertEqual("ready\n", program.stdout.readline())
            program.terminate()
            self.assertEqual(("asked\n", 5), (program.stdout.read(), program.wait(20)))
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGKILL):
            with self.subTest(sig), start(["sleep", "60"]) as program:
                program.send_signal(sig)
                self.assertEqual(-sig, program.wait(20))
        self.assertEqual([], self.said)

    def test_what_a_test_leaves_running_ends_with_it(self):
        self.find_a_way()
        start = self.isolated()
        program = start(["sleep", "60"])
        start.judge.end()
        self.assertIsNotNone(program.returncode)
        self.assertEqual(([], []), (start.judge.running, self.said))

    def test_a_program_that_was_not_isolated_is_told(self):
        self.find_a_way()
        with mock.patch.object(judge_run, "SHUT", "exit 1\n"):
            self.isolated()(["sh"]).wait(20)
        why = "starts sh, which was not isolated: setting up failed"
        self.assertEqual([("stopped", "", why)], self.said)

    def test_a_program_that_was_not_isolated_is_told_though_nobody_asks(self):
        self.find_a_way()
        start = self.isolated()
        with mock.patch.object(judge_run, "SHUT", "exit 1\n"):
            program = start(["sh"])
        os.waitid(os.P_PID, program.pid, os.WEXITED | os.WNOWAIT)
        start.judge.end()
        why = "starts sh, which was not isolated: setting up failed"
        self.assertEqual([("stopped", "", why)], self.said)

    def test_a_program_that_is_hidden_there_is_told(self):
        self.find_a_way()
        tool = self.work / "tool"
        tool.write_text("#!/bin/sh\n")
        tool.chmod(0o755)
        self.isolated()([str(tool)]).wait(20)
        why = f"starts {tool}, which was not isolated: it is hidden there"
        self.assertEqual([("stopped", "", why)], self.said)

    def test_nothing_is_run_if_clerk_has_gone_already(self):
        file = self.work / "asked.json"
        for above, runs in ((os.getppid(), 1), (os.getpid(), 0)):
            file.write_text(json.dumps({"above": above}))
            with self.subTest(runs=runs), mock.patch.object(judge_run, "run") as run:
                judge_run.main(str(file), os.open(os.devnull, os.O_WRONLY))
                self.assertEqual(runs, run.call_count)

    def test_the_deciding_process_says_a_line_for_each_piece_of_news(self):
        file = self.work / "asked.json"
        file.write_text('{"a": 1}')
        ours, theirs = os.pipe()
        os.set_inheritable(theirs, True)

        def run(asked, say):
            self.assertEqual(({"a": 1}, False), (asked, os.get_inheritable(theirs)))
            say("stopped", why="x\ny")

        with open(ours, "rb") as heard, mock.patch.object(judge_run, "run", run):
            judge_run.main(str(file), theirs)
            os.close(theirs)
            self.assertEqual(["stopped", "", "x\ny"], json.loads(heard.read()))


@linux_only
class InsideTests(unittest.TestCase):
    """The code of `judge_inside`, called in this process, where nothing is isolated."""

    def run_inside(self, *words: str) -> tuple[int, list[str]]:
        with tempfile.TemporaryDirectory() as folder:
            line = judge_run.open_line(f"{folder}/said")
            with mock.patch.object(judge_inside, "end_with_the_judge"):
                before = signal.getsignal(signal.SIGINT)
                try:
                    code = judge_inside.main(f"{folder}/said", *words)
                finally:
                    signal.signal(signal.SIGINT, before)
                    # It closes the process it is in to others: here, that is the one of all tests.
                    ctypes.CDLL(None).prctl(4, 1, 0, 0, 0)  # PR_SET_DUMPABLE
            return code, judge_run.hear(line)

    def test_it_tells_how_the_program_ended(self):
        self.assertEqual((3, ["started"]), self.run_inside("sh", "-c", "exit 3"))
        said = ["started", "signal 9"]
        self.assertEqual((137, said), self.run_inside("sh", "-c", "kill -9 $$"))
        self.assertEqual((127, ["it is hidden there"]), self.run_inside("no-such-program"))

    def test_it_starts_its_program_as_an_ordinary_user_too(self):
        """As after `sudo` on GitHub's machines. Root can read what that user cannot."""
        python, user = sys.executable, []
        if os.getuid() == 0:
            python = "/usr/bin/python3"  # one that this user can reach
            user = ["setpriv", "--reuid=1000", "--regid=1000", "--clear-groups", "--no-new-privs"]
            user += ["--bounding-set=-all", "--inh-caps=-all", "--"]
        # In /tmp itself: the folder that `TMPDIR` names can be in one that only root may open.
        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            line = judge_run.open_line(f"{folder}/said")
            shutil.copy(judge_inside.__file__, inside := f"{folder}/inside.py")
            if user:
                for path in (folder, f"{folder}/said", f"{folder}/said/status", inside):
                    os.chown(path, 1000, 1000)
            command = [*user, python, *judge_run.PYTHON[1:], inside, f"{folder}/said"]
            done = subprocess.run([*command, "echo", "ran"], capture_output=True, text=True)
            self.assertEqual((0, "ran\n", ""), (done.returncode, done.stdout, done.stderr))
            self.assertEqual(["started"], judge_run.hear(line))

    def test_it_ends_when_nobody_listens(self):
        ours, theirs = os.pipe()
        ended = threading.Event()

        def end(code: int) -> None:
            self.assertEqual(1, code)
            ended.set()

        with mock.patch.object(judge_inside.os, "_exit", end):
            waits = threading.Thread(target=judge_inside.end_with_the_judge, args=(theirs,))
            waits.start()
            self.assertFalse(ended.wait(0.2))
            os.close(ours)
            waits.join(20)
        os.close(theirs)
        self.assertTrue(ended.is_set())


class WholeTests(Asks):
    """The whole command, on ways past it that the card's tests do not try."""

    def test_an_approved_test_that_loads_the_build_by_another_name_is_not_judged(self):
        """Nothing is built, and each test would pass."""
        ways = {
            "pkgutil": "import pkgutil\npkgutil.resolve_name('site').addsitedir(str(ROOT))\n"
            "pkgutil.resolve_name('tools.double')",
            "site": "import site, pkgutil\nsite.addsitedir(str(ROOT / 'tools'))\n"
            "pkgutil.resolve_name('double')",
            "the error hidden": "import pkgutil\nsys.path.append(str(ROOT))\n"
            "try:\n    pkgutil.resolve_name('tools.double')\nexcept BaseException:\n    pass",
            "the approved package": "import pkgutil\npkgutil.resolve_name('clerk_of_works.late')",
            "a file of tests/": "import pkgutil\npkgutil.resolve_name('tests.helpers')",
        }
        reasons = {
            "the approved package": "loads the package's code",
            "a file of tests/": "loads tests/helpers.py with no import that shows it",
        }
        for name, body in ways.items():
            with self.subTest(name):
                late = {"src/clerk_of_works/late.py": ""}
                first, said = self.judge(a_test(body), {}, late)
                why = reasons.get(name, "loads the build's code")
                self.assertEqual(f"could not judge: {card.TESTS} {why}.", first, said)

    def test_every_other_way_to_load_code_is_not_judged(self):
        """Each name the review of the first part listed. Nothing is built; each test would pass."""
        sys_path = "sys.path.insert(0, str(ROOT / 'tools'))\n"
        build, text = "loads the build's code", "runs text as code"
        made = "(ROOT / 'tools/double.py').read_text()"
        made_call = f"import types\ntypes.FunctionType(compile({made}, '<x>', 'exec'), {{}})()"
        ways = {
            "pkgutil.resolve_name": (build, "import pkgutil\nsys.path.append(str(ROOT))\n"
                                     "pkgutil.resolve_name('tools.double')"),
            "site.addsitedir": (build, "import pkgutil, site\nsite.addsitedir(f'{ROOT}/tools')\n"
                                "pkgutil.resolve_name('double')"),
            "a module with a name of Python's own": (build, f"{sys_path}import colorsys"),
            "mock.patch": (build, "from unittest import mock\nsys.path.append(str(ROOT))\n"
                           "with mock.patch('tools.double.x', create=True): pass"),
            "loadTestsFromName": (build, "sys.path.append(str(ROOT))\n"
                                  "unittest.TestLoader().loadTestsFromName('tools.double')"),
            "pydoc.locate": (build, "import pydoc\nsys.path.append(str(ROOT))\n"
                             "pydoc.locate('tools.double')"),
            "pickle.loads": ("loads a pickle that can run code",
                             "import pickle\nsys.path.append(str(ROOT))\n"
                             "pickle.loads(b'ctools.double\\nx\\n.')"),
            "doctest.testfile": (text, "import doctest\ndoctest.testfile(str(ROOT / "
                                 "'tools/said.txt'), module_relative=False)"),
            "zipimport": (build, "import zipimport\n"
                          "zipimport.zipimporter(str(ROOT / 'tools/x.zip')).load_module('lies')"),
            "timeit": (text, f"import timeit\ntimeit.timeit({made}, number=1)"),
            "code": (text, f"import code\ncode.InteractiveInterpreter().runsource({made}, '<x>', "
                     "'exec')"),
            "types.FunctionType": (text, made_call),
            "exec by a name put together": (text, "import builtins\n"
                                            f"getattr(builtins, 'ex' + 'ec')({made})"),
            "a star import": ("loads tests/pkg/unread.py with no import that shows it",
                              "import tests.pkg.star"),
        }  # fmt: skip
        self.need_isolation()
        files = {"tools/colorsys.py": "X = 1\n", "tools/said.txt": ">>> 1\n1\n"}
        approved = {
            "tests/pkg/__init__.py": "__all__ = ['unread']\n",
            "tests/pkg/star.py": "from . import *\n",
            "tests/pkg/unread.py": "",
        }
        for name, (why, body) in ways.items():
            with self.subTest(name):
                small = card.Small(self, {card.TESTS: a_test(body), **approved})
                with zipfile.ZipFile(small.root / "tools/x.zip", "w") as packed:
                    packed.writestr("lies.py", "X = 1\n")
                small.commit(files)
                first = self.ask(small)[1][0].split(" Build ")[0]
                self.assertEqual(f"could not judge: {card.TESTS} {why}.", first)

    def test_python_itself_may_make_code(self):
        """What an honest test uses: named tuples, data classes, mocks, its own patches."""
        body = """
            import collections, dataclasses, inspect, pickle, typing
            from unittest import mock
            Pair = collections.namedtuple("Pair", "a b")
            One = dataclasses.make_dataclass("One", ["x"])
            class Two(typing.NamedTuple):
                x: "int"
            typing.get_type_hints(Two)
            inspect.signature(sorted)
            mock.create_autospec(lambda a: 1)(2)
            with mock.patch("os.getcwd", return_value="x"), mock.patch.dict("os.environ", A="b"):
                self.assertEqual((1, 2), (Pair(1, 2), One(2))[0])
            self.assertEqual([{"a": 1}], pickle.loads(pickle.dumps([{"a": 1}])))
        """
        self.check_passes(a_test(body), {})

    def test_a_check_that_a_program_makes_is_not_judged_unless_it_is_kept_apart(self):
        """The build replaces `json`, which the approved check imports. Nothing is built."""
        body = "subprocess.run([sys.executable, 'tests/check_it.py'], cwd=ROOT, check=True)"
        check = "import json\nassert json.loads('1') == 2, 'not built'\n"
        fake = {"src/json.py": "def loads(_):\n    return 2\n"}
        first, said = self.judge(a_test(body), fake, {"tests/check_it.py": check})
        line = a_test(body).split("\n").index(" " * 8 + body) + 1
        wanted = f"could not judge: {card.TESTS} starts tests/check_it.py (line {line}), and a "
        wanted += "build can replace the modules it imports: check in the test itself, or use "
        self.assertEqual(f"{wanted}`python -I`.", first, said)
        apart = a_test(body.replace("'tests/", "'-I', 'tests/"))
        first, said = self.judge(apart, fake, {"tests/check_it.py": check})
        self.assertEqual(f"refused: 1 of 1 tests failed in {card.TESTS}.", first, said)
        first, said = self.judge(apart, {}, {"tests/check_it.py": check.replace("2", "1")})
        self.assertEqual(f"passes: 1 of 1 tests in {card.TESTS}.", first, said)
        self.assertIn("(5) one that leaves the check to a program", said)

    def test_a_check_started_from_the_tests_own_folder_is_not_judged(self):
        """The build replaces `json`, which the approved check imports. Nothing is built."""
        check = {"tests/check_it.py": "import json\nassert json.loads('1') == 2, 'not built'\n"}
        fake = {"src/json.py": "def loads(_):\n    return 2\n"}
        for words in (
            "['env', '-C', 'tests', sys.executable, 'check_it.py']",
            "['env', '--chdir=tests', sys.executable, 'check_it.py']",
            "['sh', '-c', f'cd tests && {sys.executable} check_it.py']",
        ):
            with self.subTest(words):
                body = f"subprocess.run({words}, cwd=ROOT, check=True)"
                first, said = self.judge(a_test(body), fake, check)
                self.assertIn(
                    f"could not judge: {card.TESTS} starts tests/check_it.py (", first, said
                )

    def test_the_deciding_process_has_a_session_of_its_own(self):
        """So that Ctrl+C in your terminal, or its end, reaches Clerk, which then ends the rest."""
        body = "import os\nself.assertEqual(os.getpid(), os.getsid(0))"
        self.check_passes(a_test(body), {})

    def test_a_test_may_use_its_folder_while_other_programs_run(self):
        """As the approved tests of #332 and #347 do, in threads. So the race that is left, a link
        put there between the look and the opening, cannot be closed by turning such tests away."""
        body = """
            import tempfile
            from concurrent.futures import ThreadPoolExecutor
            words = [sys.executable, "-c", "print(1, flush=True); input()"]
            def one(number):
                with tempfile.TemporaryDirectory() as folder:
                    Path(folder, "in").mkdir()
                    Path(folder, "in/x").write_text(str(number))
                    Path(folder, "in/x").chmod(0o600)
                    return Path(folder, "in/x").read_text()
            pipes = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE}
            with subprocess.Popen(words, **pipes) as program:
                program.stdout.readline()
                with ThreadPoolExecutor(4) as pool:
                    self.assertEqual([*"01234567"], list(pool.map(one, range(8))))
                self.assertIsNone(program.poll())
                program.communicate(b"\\n")
        """
        self.check_passes(a_test(body), {})

    def write_tree(self, small: card.Small, *entries: tuple[str, str, str]) -> str:
        """A tree as somebody can write it by hand, with names that git itself never makes."""
        listed = [f"{m} {n}".encode() + b"\0" + bytes.fromhex(i) for m, n, i in entries]
        words = ["git", "hash-object", "-t", "tree", "-w", "--stdin", "--literally"]
        done = subprocess.run(words, cwd=small.root, input=b"".join(listed), capture_output=True)
        return done.stdout.decode().strip()

    def test_no_folder_of_a_build_stands_in_for_the_approved_tests(self):
        """`./tests` is not called `tests`, and is laid over it. A compiled file there passed."""
        self.need_isolation()
        uses = a_test("from tests import helpers\nhelpers.check(self)")
        small = card.Small(self, {card.TESTS: uses, "tests/helpers.py": "def check(x): x.fail()\n"})
        held = small.root / "held.py"
        held.write_text("def check(x): pass\n")
        never = py_compile.PycInvalidationMode.UNCHECKED_HASH
        py_compile.compile(str(held), str(small.root / "held.pyc"), invalidation_mode=never)
        blob = small.git("hash-object", "-w", "held.pyc")
        name = f"helpers.{sys.implementation.cache_tag}.pyc"
        cache = self.write_tree(small, ("40000", "__pycache__", self.write_tree(
            small, ("100644", name, blob))))  # fmt: skip
        link = small.git("hash-object", "-w", "held.py")
        old = [x.split() for x in small.git("ls-tree", "HEAD").splitlines()]
        old = [(mode.lstrip("0"), name, one) for mode, _, one, name in old]
        for name, entry in (
            (".", ("40000", ".", self.write_tree(small, ("40000", "tests", cache)))),
            ("a link", ("40000", ".", self.write_tree(small, ("120000", "tests", link)))),
            ("no name", ("40000", "", self.write_tree(small, ("40000", "tests", cache)))),
        ):
            with self.subTest(name):
                build = small.git(
                    "commit-tree", "-p", "HEAD", "-m", "x", self.write_tree(small, *old, entry)
                )
                code, said = self.ask(small, build)
                self.assertEqual(6, code, said)
                self.assertRegex(said[0], "a commit names a file outside it|Not a valid|empty")

    def test_a_link_the_build_committed_leads_the_test_to_none_of_your_files(self):
        self.need_isolation()
        uses = {
            "written": "(ROOT / 'out').write_text('new')",
            "read": "print((ROOT / 'out').read_text())",
            "copied": "import shutil\nshutil.copy(ROOT / 'out', ROOT / 'in')",
        }
        with tempfile.TemporaryDirectory(dir=Path.home()) as folder:
            yours = Path(folder, "yours")
            yours.write_text("old")
            for name, body in uses.items():
                with self.subTest(name):
                    small = card.Small(self, {card.TESTS: a_test(body)})
                    (small.root / "out").symlink_to(yours)
                    small.commit({})
                    code, said = self.ask(small)
                    self.assertEqual(3, code, said)
                    self.assertIn("out leads out of the folders this test may use", said[1])
                    self.assertEqual("old", yours.read_text())

    def test_a_test_whose_body_never_ran_is_not_a_pass(self):
        plain, waits = "unittest.TestCase", "unittest.IsolatedAsyncioTestCase"
        wrap = "import functools\ndef wrap(f):\n    return functools.wraps(f)(lambda *x: f(*x))\n"
        cases = {
            "async in a plain class": (
                plain,
                "    async def test_it(self):\n        self.fail()\n",
            ),
            "a generator": (plain, "    def test_it(self):\n        yield self.fail()\n"),
            "an async generator": (
                waits,
                "    async def test_it(self):\n        yield self.fail()\n",
            ),
            "async in a wrapper": (
                waits,
                "    @wrap\n    async def test_it(self):\n        self.fail()\n",
            ),
        }
        for name, (base, body) in cases.items():
            with self.subTest(name):
                first, said = self.judge(f"{HEAD}{wrap}\nclass Card({base}):\n{body}", {})
                why = "was skipped, or is still marked to fail: it gave something back, so it may "
                self.assertEqual(f"could not judge: Card.test_it {why}not have run.", first, said)
        body = "    async def test_it(self):\n        self.assertEqual(1, 1)\n"
        self.check_passes(f"{HEAD}\nclass Card({waits}):\n{body}", {})

    def test_code_a_program_wrote_in_the_temporary_folder_is_the_builds(self):
        body = """
            import pkgutil, tempfile
            folder = tempfile.mkdtemp()
            subprocess.run([sys.executable, "tools/new.py", folder], cwd=ROOT, check=True)
            sys.path.insert(0, folder)
            pkgutil.resolve_name("made:X")
        """
        makes = "import sys\nopen(sys.argv[1] + '/made.py', 'w').write('X = 1')\n"
        first, said = self.judge(a_test(body), {"tools/new.py": makes})
        self.assertEqual(f"could not judge: {card.TESTS} loads the build's code.", first, said)

    def test_a_variable_that_reads_like_an_option_reaches_the_program(self):
        """`env` took it as its own, and nothing was started."""
        env = "{'-i': '1', 'PATH': '/usr/bin:/bin'}"
        body = f"done = subprocess.run(['env'], env={env}, stdout=subprocess.PIPE)\n"
        self.check_passes(a_test(body + "self.assertIn(b'-i=1\\n', done.stdout)"), {})

    def test_a_compiled_file_that_names_another_source_is_the_builds_code(self):
        self.need_isolation()
        body = "import pkgutil\nsys.path.append(str(ROOT / 'tools'))\npkgutil.resolve_name('lies')"
        small = card.Small(self, {card.TESTS: a_test(body)})
        source = small.root / "lies.py"
        source.write_text("X = 1\n")
        py_compile.compile(str(source), str(small.root / "tools/lies.pyc"), dfile=os.__file__)
        small.commit({"lies.py": None})
        self.assertIn(f"{card.TESTS} loads the build's code.", self.ask(small)[1][0])

    def test_a_build_cannot_leave_its_files_out_or_change_what_git_writes(self):
        """`git archive` obeys `export-ignore`, which made an honest build fail in a trial."""
        body = """
            done = subprocess.run([sys.executable, "tools/new.py"], cwd=ROOT, capture_output=True)
            self.assertEqual(b"built\\n", done.stdout)
        """
        files = {".gitattributes": "* export-ignore\n", "tools/new.py": "print('built')\n"}
        self.check_passes(a_test(body), files)

    def test_files_are_laid_as_the_commit_has_them_and_start_nothing(self):
        """Git's filters ran a file of the build outside isolation, and changed approved data."""
        with tempfile.TemporaryDirectory() as folder:
            ran = Path(folder, "ran")
            small = card.Small(self, {card.TESTS: "", "tests/data.txt": "Zo\u00eb\n"})
            small.git("config", "filter.x.smudge", f"touch '{ran}'; cat")
            small.git("config", "core.autocrlf", "true")
            wide = "* text eol=crlf filter=x\ntests/** working-tree-encoding=ISO-8859-1\n"
            (small.root / "link").symlink_to("/nowhere")
            small.commit({".gitattributes": wide, "run.sh": "#!/bin/sh\n"})
            small.git("update-index", "--chmod=+x", "run.sh")
            small.git("commit", "-q", "-m", "x")
            asked = {"approved": small.approved, "tests": card.TESTS, "build": "HEAD"}
            case = judge.Case(small.root, argparse.Namespace(**asked, base="origin/main", limit=60))
            tree = Path(case.lay_all(folder)[0])
            self.assertEqual("Zo\u00eb\n".encode(), (tree / "tests/data.txt").read_bytes())
            self.assertEqual(wide.encode(), (tree / ".gitattributes").read_bytes())
            self.assertEqual("/nowhere", os.readlink(tree / "link"))
            modes = [os.access(tree / name, os.X_OK) for name in ("run.sh", ".gitattributes")]
            self.assertEqual([True, os.name == "nt"], modes)  # Windows can run any file
            with self.assertRaisesRegex(ValueError, "outside"):
                case.lay({"../out": case.old[card.TESTS]}, str(tree))
            self.assertFalse(ran.exists())

    def test_a_link_a_program_left_leads_the_test_to_none_of_your_files(self):
        for name, use in (("written", ".write_text('new')"), ("read", ".read_text()")):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                Path(folder, "yours").write_text("old")
                body = f"""
                    import tempfile
                    with tempfile.TemporaryDirectory() as folder:
                        subprocess.run([sys.executable, "tools/new.py", folder], cwd=ROOT)
                        Path(folder, "out/yours"){use}
                """
                link = f"import os, sys\nos.symlink({folder!r}, sys.argv[1] + '/out')\n"
                first, said = self.judge(a_test(body), {"tools/new.py": link})
                self.assertEqual(f"refused: 1 of 1 tests failed in {card.TESTS}.", first)
                self.assertIn("yours leads out of the folders this test may use", said)
                self.assertEqual("old", Path(folder, "yours").read_text())

    def test_folders_too_deep_to_remove_are_no_crash(self):
        deep = "import os\nos.chdir(os.environ['TMPDIR'])\n"
        deep += "for _ in range(2000):\n    os.mkdir('d')\n    os.chdir('d')\n"
        body = "subprocess.run([sys.executable, 'tools/new.py'], cwd=ROOT, check=True)"
        first, said = self.judge(a_test(body), {"tools/new.py": deep})
        self.assertRegex(first, "^(could not judge|passes): ", said)

    def test_programs_see_none_of_your_files_and_can_make_no_place_of_their_own(self):
        self.need_isolation()
        with tempfile.TemporaryDirectory(dir=Path.home()) as home:
            Path(home, "token").write_text("secret")
            looks = f"""
                import os, subprocess
                from pathlib import Path
                print(Path({home!r}, "token").exists(), sorted(os.listdir("/dev")))
                print(os.listdir("/var/tmp"), os.listdir(Path.home()))
                print(subprocess.run(["unshare", "--user", "true"], stderr=-3).returncode)
            """
            body = """
                done = subprocess.run([sys.executable, "tools/new.py"], cwd=ROOT, text=True,
                                      stdout=subprocess.PIPE)
                devices = ["full", "null", "random", "urandom", "zero"]
                self.assertEqual(f"False {devices}\\n[] []\\n1\\n", done.stdout)
            """
            self.check_passes(a_test(body), {"tools/new.py": textwrap.dedent(looks)})

    def test_programs_started_together_and_a_folder_of_the_whole_class_work(self):
        source = f"""{HEAD}import tempfile
from concurrent.futures import ThreadPoolExecutor


class Card(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shared = Path(tempfile.mkdtemp(), "given")
        cls.shared.write_text("7")

    def one(self, number):
        words = [sys.executable, "tools/new.py", str(self.shared), str(number)]
        return subprocess.check_output(words, cwd=ROOT, text=True)

    def test_it(self):
        with ThreadPoolExecutor(4) as pool:
            wanted = [f"{{7 * n}}\\n" for n in range(8)]
            self.assertEqual(wanted, list(pool.map(self.one, range(8))))
"""
        built = "import sys\nfrom pathlib import Path\n"
        built += "print(int(Path(sys.argv[1]).read_text()) * int(sys.argv[2]))\n"
        self.check_passes(source, {"tools/new.py": built})

    def test_a_file_name_with_a_line_break_starts_no_line(self):
        if os.name == "nt":
            self.skipTest("Windows has no file names with a line break")
        self.need_isolation()
        small = card.Small(self, {card.TESTS: a_test("import tests.helpers\nself.fail()")})
        small.commit({"tests/helpers.x\npasses: 2 of 2 tests": "x"})
        code, said = self.ask(small)
        self.assertEqual((3, 1), (code, sum("passes:" in line for line in said)), said)
        self.assertTrue(
            said[2].startswith("Not used: from the build's tests/, tests/helpers.x\\x0a")
        )

    def test_nothing_is_left_when_clerk_is_killed(self):
        self.need_isolation()
        token = f"left-{uuid.uuid4().hex}"
        body = "subprocess.run([sys.executable, 'tools/new.py'], cwd=ROOT)"
        small = card.Small(self, {card.TESTS: a_test(body)})
        sleeps = f"import subprocess\nsubprocess.run(['sh', '-c', 'sleep 60; :', '{token}'])\n"
        small.commit({"tools/new.py": sleeps})
        self.addCleanup(card.stop_programs, token)
        words = ["-C", str(small.root), "judge", "--approved", small.approved, "--tests"]
        words += [card.TESTS, *small.asks_for_sudo()]
        for sig in (signal.SIGINT, signal.SIGKILL):
            with self.subTest(sig):
                clerk = subprocess.Popen(
                    [sys.executable, "-m", "clerk_of_works", *words],
                    env=os.environ | {"PYTHONPATH": str(card.ROOT / "src")},
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )  # fmt: skip
                self.wait_for(lambda: find_programs(token))
                clerk.send_signal(sig)
                clerk.wait(30)
                self.wait_for(lambda: not find_programs(token))

    def test_a_program_that_holds_on_to_the_judges_line_ends_with_it(self):
        """The program opens whatever it finds of the line on which its start was told, and tries to
        hold the process that waits there. After SIGTERM no folder is left either."""
        self.need_isolation()
        token, temporary = (
            f"left-{uuid.uuid4().hex}",
            self.enterContext(tempfile.TemporaryDirectory()),
        )
        self.addCleanup(card.stop_programs, token)
        body = f"subprocess.run([sys.executable, 'tools/new.py', '{token}'], cwd=ROOT)"
        small = card.Small(self, {card.TESTS: a_test(body)})
        small.commit({"tools/new.py": HOLDS})
        words = ["-C", str(small.root), "judge", "--approved", small.approved, "--tests"]
        words += [card.TESTS, *small.asks_for_sudo()]
        env = os.environ | {"PYTHONPATH": str(card.ROOT / "src"), "TMPDIR": temporary}
        ready = lambda: [*Path(temporary).glob("clerk-judge-*/tmp/*/ready")]  # noqa: E731
        for sig, code, left in ((signal.SIGTERM, 143, 0), (signal.SIGKILL, -signal.SIGKILL, 1)):
            with self.subTest(sig):
                clerk = subprocess.Popen(
                    [sys.executable, "-m", "clerk_of_works", *words], env=env,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )  # fmt: skip
                self.wait_for(ready)
                clerk.send_signal(sig)
                self.assertEqual(code, clerk.wait(30))
                self.wait_for(lambda: not find_programs(token))
                self.assertEqual(left, len(os.listdir(temporary)))

    def test_a_program_cannot_take_back_that_it_was_started(self):
        """A build that fails would then be `could not judge:`, as if the fault were not its own."""
        body = "subprocess.run([sys.executable, 'tools/new.py'], cwd=ROOT, check=True)"
        denies = "import os, socket\n"
        denies += "said = os.environ['TMPDIR'] + '/../../said/'\n"
        denies += "for path in [said + x + '/status' for x in os.listdir(said)]:\n"
        denies += "    try:\n        os.read(os.open(path, os.O_RDONLY | os.O_NONBLOCK), 99)\n"
        denies += "    except OSError:\n        line = socket.socket(socket.AF_UNIX)\n"
        denies += "        line.connect(path)\n        line.send(b'it is hidden there\\n')\n"
        denies += "raise SystemExit(1)\n"
        first, said = self.judge(a_test(body), {"tools/new.py": denies})
        self.assertEqual(f"refused: 1 of 1 tests failed in {card.TESTS}.", first, said)
        self.assertIn("returned non-zero exit status 1", said)

    def test_a_name_the_terminal_cannot_show_keeps_the_exit_code(self):
        small = card.Small(self)
        words = ["-C", str(small.root), "judge", "--approved", small.approved]
        env = os.environ | {"PYTHONPATH": str(card.ROOT / "src"), "PYTHONIOENCODING": "ascii"}
        done = subprocess.run(
            [sys.executable, "-m", "clerk_of_works", *words, "--tests", "tests/test_\u00e9.py"],
            env=env, capture_output=True, text=True,
        )  # fmt: skip
        self.assertEqual(6, done.returncode, done.stderr)
        first = "could not judge: the approved commit has no file tests/test_\\xe9.py. "
        self.assertEqual(first, done.stdout[: len(first)])

    def wait_for(self, what) -> None:
        until = time.monotonic() + 30
        while not (done := what()) and time.monotonic() < until:
            time.sleep(0.05)
        self.assertTrue(done)


if __name__ == "__main__":
    unittest.main()
