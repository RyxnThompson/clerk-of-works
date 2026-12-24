"""`clerk judge`, beside its card's tests (`test_card_360.py`), with its parts called directly.
Small repositories are the card's own."""

import argparse
import contextlib
import io
import sys
import textwrap
import unittest
from unittest import mock

from clerk_of_works import cli, git, judge, judge_read
from tests import test_card_360 as card

MARK = "    @unittest.expectedFailure\n"
HEAD = "import subprocess, sys, unittest\nfrom pathlib import Path\n"
HEAD += "ROOT = Path(__file__).resolve().parents[1]\n"


def a_test(body: str, head: str = "") -> str:
    """An approved test file with one test."""
    body = textwrap.indent(textwrap.dedent(body).strip(), " " * 8)
    return f"{HEAD}{head}\n\nclass Card(unittest.TestCase):\n    def test_it(self):\n{body}\n"


class Asks(unittest.TestCase):
    maxDiff = None

    def ask(self, small: card.Small, build: str = "HEAD", **more) -> tuple[int, list[str]]:
        """Run the command in this process: its exit code, and what it printed."""
        args = {"approved": small.approved, "tests": card.TESTS, "build": build, "limit": 60}
        args |= {"base": "origin/main", "allow_sudo": bool(small.asks_for_sudo())}
        said, code = judge.answer(small.root, argparse.Namespace(**args | more))
        return code, said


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
        }
        for source, wanted in cases.items():
            with self.subTest(source):
                line = source.count("\n") + 1
                said = self.read(source)[1]
                self.assertEqual(f"tests/test_it.py {wanted} (line {line})", said)

    def test_what_python_brings_is_no_reason_to_turn_a_test_away(self):
        fine = "import os.path, re, concurrent.futures\nfrom concurrent.futures import "
        fine += "ThreadPoolExecutor\nre.compile('x')\nos.path.join('a')\nself.exec\n"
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
            f"{small.approved[:10]}."
        )

    def test_it_never_says_that_a_build_passes(self):
        """It runs no test yet, so even an honest build gets no pass, on any system."""
        small = card.Small(self)
        small.commit(card.HONEST)
        first = "could not judge: this version cannot isolate programs yet, so it ran no test. "
        for system in ("linux", "darwin", "win32"):
            for sudo in (False, True):
                with self.subTest(system, sudo=sudo), mock.patch.object(sys, "platform", system):
                    said = self.ask(small, allow_sudo=sudo)
                    self.assertEqual((6, [first + self.about(small)]), said)
        self.assertNotIn(0, judge.EXITS.values())

    def test_tests_that_load_the_build_are_not_judged_and_the_file_is_named(self):
        small = card.Small(self, {card.TESTS: "import tools.double\n"})
        first = f"could not judge: {card.TESTS} imports tools.double (line 1). "
        said = [first + self.about(small), judge.NOT_THE_BUILD]
        self.assertEqual((6, said), self.ask(small))

    def test_a_test_file_that_is_not_in_a_folder_of_tests_is_not_judged(self):
        for file in ("test_it.py", "src/app/tests/test_it.py", "tests/cases.txt"):
            with self.subTest(file):
                small = card.Small(self, {file: "x = 1\n"})
                first = f"could not judge: {file} is not a Python file in tests/, at the top. "
                said = self.ask(small, tests=file)
                self.assertEqual((6, [first + self.about(small)]), said)

    def test_what_is_not_there_is_not_judged(self):
        small = card.Small(self)
        name = f"tests approved in {small.approved[:10]}."
        cases = {
            "there is no commit nowhere here.": {"build": "nowhere"},
            "there is no commit --all here.": {"approved": "--all"},
            f"the approved commit is not in nowhere. Build {small.approved[:10]}, {name}": {
                "base": "nowhere"
            },
            f"the approved commit has no file tests. Build {small.approved[:10]}, {name}": {
                "tests": "tests"
            },
        }
        for first, asked in cases.items():
            with self.subTest(first):
                self.assertEqual((6, [f"could not judge: {first}"]), self.ask(small, **asked))

    def test_the_approved_commit_and_the_test_file_must_be_given(self):
        for given, missing in (("--tests", "--approved"), ("--approved", "--tests")):
            said = io.StringIO()
            with self.subTest(missing), contextlib.redirect_stderr(said):
                with self.assertRaises(SystemExit) as ended:
                    cli.main(["judge", given, "x"])
                self.assertEqual(2, ended.exception.code)
                self.assertIn(f"required: {missing}\n", said.getvalue())

    def test_no_time_at_all_is_no_answer(self):
        said = self.ask(card.Small(self), limit=0)
        first = f"could not judge: {card.TESTS} ran out of time (0 seconds)."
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


if __name__ == "__main__":
    unittest.main()
