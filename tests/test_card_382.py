"""The card for issue #382 (work/382/card.md), as tests. A marked one fails today; the marks come
off in the pull request that builds it. The others pass today and stay: they are what the build
could break. None of them measures a time, since a slow machine is no fault.

They look at the `gh` that `test_card_362.py` and `test_card_368.py` put on the command's path, and
not at how it is made. They use both files' own worlds.

Run as a program, this file compares the three test files with an older version of them:
python3 tests/test_card_382.py <commit>"""

import ast
import contextlib
import io
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from tools import run_tests  # noqa: E402

from tests import test_card_362 as gates  # noqa: E402
from tests import test_card_368 as cards  # noqa: E402
from tests import test_loop_start as starts  # noqa: E402

until_built = unittest.expectedFailure
LINUX = sys.platform.startswith("linux")
posix = unittest.skipIf(os.name == "nt", "the stand-in for `gh` is a shell script")
LONG = 30  # seconds before something that should have happened counts as not happening

# --- N1: what the build may change --------------------------------------------------------

FILES = ("tests/test_card_362.py", "tests/test_card_368.py", "tests/test_loop_start.py")
# This file too: only its marks may go.
OWN = "tests/test_card_382.py"
# In these two functions, only the statements that write `gh` may change: those that set one of
# these names, or write this file. The rest of the function may not.
WRITES = {
    "_run": ({"here", "words", "code", "script"}, "stand_in.write_text("),
    "CardTests.folder": ({"here", "words", "code", "script"}, "(folder / 'gh').write_text("),
}
# What else may differ, word for word.
ALLOWED = {
    "tests/test_card_362.py": {
        "lost: if __name__ == '__main__'", "lost: import shlex", "new: import warm_gh",
    },
    "tests/test_card_368.py": {"lost: import shlex", "new: import warm_gh"},
    "tests/test_loop_start.py": set(),
    OWN: set(),
}  # fmt: skip


def writes_gh(name: str, node: ast.stmt) -> bool:
    names, call = WRITES[name]
    if isinstance(node, ast.Assign | ast.AugAssign):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return all(isinstance(one, ast.Name) and one.id in names for one in targets)
    return ast.unparse(node).startswith(call)


def leave_out_gh(name: str, node: ast.AST) -> None:
    for holder in ast.walk(node):  # the statements may stand inside a `with`
        if isinstance(getattr(holder, "body", None), list):
            holder.body = [one for one in holder.body if not writes_gh(name, one)]


def called(node: ast.AST) -> str:
    """What a part is called: its own name, or the first line of it."""
    first = ast.unparse(node).partition("\n")[0].rstrip(":")
    return getattr(node, "name", "") or first.partition(" = ")[0]


def parts(text: str) -> dict[str, str]:
    """Each part of a test file by its name: a function, a method, an import, or any other
    statement."""
    found: dict[str, str] = {}

    def add(name: str, node: ast.AST, more: str = "") -> None:
        while name in found:  # a second of the same name hides the first, so it is a part too
            name += " (again)"
        if name in WRITES:
            leave_out_gh(name, node)
        found[name] = more + ast.dump(node)

    body = ast.parse(text).body
    if isinstance(body[0], ast.Expr):  # the words at the top
        body = body[1:]
    for node in body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            source = f"{getattr(node, 'level', 0)} {getattr(node, 'module', '')} "
            for one in node.names:
                add(f"import {one.asname or one.name}", one, source)
        elif isinstance(node, ast.ClassDef):
            for inner in node.body:
                add(f"{node.name}.{called(inner)}", inner)
            node.body = []
            add(f"class {node.name}", node)
        else:
            add(called(node), node)
    return found


def how_gh_is_written(text: str) -> list[str]:
    """The statements that may change, for a reader to judge."""
    holders = [("", ast.parse(text))]
    holders += [
        (f"{one.name}.", one) for one in holders[0][1].body if isinstance(one, ast.ClassDef)
    ]
    return [
        ast.unparse(inner)
        for prefix, holder in holders
        for one in holder.body
        if prefix + getattr(one, "name", "") in WRITES
        for inner in ast.walk(one)
        if isinstance(inner, ast.stmt) and inner is not one
        if writes_gh(prefix + one.name, inner)
    ]


def differences(file: str, old: str, new: str) -> list[str]:
    """What is lost, new or different in a test file, but for what the card lets change."""
    if file == OWN:
        old, new = (text.replace("    @until_built\n", "") for text in (old, new))
    before, after = parts(old), parts(new)
    said = [f"lost: {name}" for name in before if name not in after]
    said += [f"new: {name}" for name in after if name not in before]
    said += [f"changed: {n}" for n in before if n in after and before[n] != after[n]]
    return [one for one in said if one not in ALLOWED[file]]


# --- the `gh` that each file puts on the path ----------------------------------------------------


def ask(gh: Path, *words: str, given: bytes = b"") -> tuple[int, str, str]:
    """One call, as the command makes it: the exit code, the output and the errors."""
    done = subprocess.run([str(gh), *words], input=given, capture_output=True, timeout=LONG)
    return done.returncode, done.stdout.decode(), done.stderr.decode()


def beside_gates(world: gates.World, probe: Callable[[Path], object]) -> tuple[object, list[dict]]:
    """What a probe finds that runs in the command's place in `test_card_362.py`, and what the
    stand-in wrote down. That file makes its `gh` only for as long as one run lasts."""
    found = []

    def instead(words, **options):
        found.append(probe(Path(options["env"]["PATH"]) / "gh"))
        return subprocess.CompletedProcess(words, 0, b"", b"")

    fake = mock.Mock(wraps=subprocess, run=instead, DEVNULL=subprocess.DEVNULL)
    with mock.patch.object(gates, "subprocess", fake):
        log = gates._run(world).log
    return found[0], log


def fresh(code: str, *words: str, given: bytes = b"") -> tuple[int, str, str]:
    """The same call as it was made before: by a Python of its own."""
    paths = [str(ROOT / "tests"), str(ROOT), str(ROOT / "src")]
    code = f"import sys; sys.path[:0] = {paths!r}; {code}"
    done = subprocess.run(
        [sys.executable, "-I", "-S", "-c", code, *words],
        input=given,
        capture_output=True,
        timeout=LONG,
    )
    return done.returncode, done.stdout.decode(), done.stderr.decode()


def steady(answer: tuple[int, str, str]) -> tuple[int, str, str]:
    """An answer without what differs each time: the clock, and where an error was in the code."""
    code, out, err = answer
    out = re.sub(r"20\d\d-\d\d-\d\dT\d\d:\d\d:\d\dZ", "<now>", out)
    return code, out, err.splitlines()[-1] if "Traceback" in err else err


def processes(mark: str) -> list[int]:
    """The processes that were started with this mark in their environment."""
    found = []
    for place in Path("/proc").glob("[0-9]*"):
        with contextlib.suppress(OSError):
            if mark.encode() in (place / "environ").read_bytes():
                found.append(int(place.name))
    return found


# What another test process does first. `say` writes its one line in one piece.
CHILD = """
import os, signal, subprocess, sys, time
from pathlib import Path
sys.path[:0] = [{root!r}, {src!r}]
from tests import test_card_368 as cards
signal.signal(signal.SIGINT, signal.default_int_handler)  # a job in the background ignores it
case = cards.CardTests("folder")
def call(folder):
    done = subprocess.run([str(folder / "gh"), "api", "user"], capture_output=True, timeout={limit})
    assert not done.returncode, done
    return True
def say(*words):
    Path({said!r} + ".part").write_text(" ".join(map(str, words)))
    os.replace({said!r} + ".part", {said!r})
"""


def comes_true(what: Callable[[], bool], seconds: float = LONG) -> bool:
    limit = time.monotonic() + seconds
    while not what():
        if time.monotonic() > limit:
            return False
        time.sleep(0.05)
    return True


SPOKEN = 'say "it\'s" $HOME `id` \\ \n two  lines\n'
# What the two files ask of their `gh`, and what they never should: each keeps its answer.
REPO = f"repos/{gates.REPO}"
READS = (
    ("api", f"{REPO}/issues/347"),
    ("api", f"{REPO}/pulls/358/reviews?per_page=100&page=1"),
    ("api", f"{REPO}/pulls/358/reviews?per_page=1&page=2"),
    ("api", f"{REPO}/issues/999999"),
    ("api", f"{REPO}/pulls?page=none"),
    ("api", "--paginate", "--slurp", f"{REPO}/commits?per_page=100"),
    ("api", "-i", f"{REPO}/commits?per_page=1"),
    ("api", "-X", "POST", f"{REPO}/issues/347/comments", "-f", "body=no"),
    ("api", f"{REPO}/contents/{SPOKEN}"),
    ("api", ""),
    ("pr", "list"),
    (),
)
POST = ("api", "--method", "POST")
CALLS = (
    (("api", "user"), b""),
    (("api", f"{REPO}/issues/{cards.ISSUE}"), b""),
    (("api", f"{REPO}/issues/1"), b""),
    (("api", f"{REPO}/nothing/like/it"), b""),
    (("api", f"{REPO}/pulls?page=none"), b""),
    (("api", "-H", "x", "user"), b""),
    (("api", f"{REPO}/contents/caf\u00e9"), b""),
    ((), b""),
    (("api", f"{REPO}/contents/{SPOKEN}"), b""),
    ((*POST, f"{REPO}/issues/5/comments", "--input", "-"), json.dumps({"body": SPOKEN}).encode()),
    ((*POST, f"{REPO}/issues/5/comments", "--input", "-"),
     json.dumps({"body": "caf\u00e9 " * 40_000}, ensure_ascii=False).encode()),
    ((*POST, f"{REPO}/issues/5/comments", "--input", "-"), b"not json"),
    ((*POST, f"{REPO}/issues/5/comments", "--input", "-"), b""),
    ((*POST, f"{REPO}/issues/5/assignees", "--input", "-"), b'{"assignees": ["x"]}'),
    (("api", "--method", "DELETE", f"{REPO}/issues/5/assignees", "--input", "-"),
     b'{"assignees": ["x"]}'),
)  # fmt: skip


@posix
class StandInTests(unittest.TestCase):
    def setUp(self):
        self.cards = cards.CardTests("folder")
        self.addCleanup(self.cards.doCleanups)
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        self.place = Path(made.name)

    def child(self, body: str, place: Path | None = None, **env: str) -> subprocess.Popen:
        """Another test process, which ends with this test at the latest. It speaks through a file:
        whatever it leaves running may hold a pipe open."""
        if not place:
            place = self.place / uuid.uuid4().hex
            place.mkdir()
        said = self.place / f"said-{uuid.uuid4().hex}"
        program = CHILD.format(root=str(ROOT), src=str(ROOT / "src"), said=str(said), limit=LONG)
        started = subprocess.Popen(
            [sys.executable, "-c", program + body], env=os.environ | {"TMPDIR": str(place)} | env,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )  # fmt: skip
        self.addCleanup(started.wait)
        self.addCleanup(started.kill)
        started.said = said
        return started

    def said(self, child: subprocess.Popen) -> str:
        """The child's one line, or nothing if it ended or took far too long."""
        comes_true(lambda: child.said.exists() or child.poll() is not None, LONG * 5)
        return child.said.read_text(encoding="utf-8") if child.said.exists() else ""

    @until_built
    def test_e1_a_call_starts_no_python_and_the_command_is_still_a_program(self):
        started = self.place / "started"
        python = self.place / "python"
        real, log = shlex.quote(sys.executable), shlex.quote(str(started))
        # Written in one piece, so that two that start at once do not mix.
        python.write_text(
            f'#!/bin/sh\nprintf "%s\\n" "$1 $2" >> {log}\nexec {real} "$@"\n', encoding="utf-8"
        )
        python.chmod(0o755)
        for name, command, run in (
            ("362", "tools.loop.story", lambda: gates._run(gates.World(347)).log),
            ("368", "tools.loop.start", lambda: self.cards.start(cards.World()).reads),
        ):
            with self.subTest(name):
                started.write_text("", encoding="utf-8")
                with mock.patch.object(sys, "executable", str(python)):
                    calls = len(run())
                lines = started.read_text(encoding="utf-8").splitlines()
                programs = [line for line in lines if line == f"-m {command}"]
                self.assertGreater(calls, 9, "E1: the command asks its `gh`")
                self.assertEqual(1, len(programs), "E1: the command runs as a program of its own")
                others = len(lines) - 1
                self.assertLessEqual(others, 1, f"E1: {calls} calls started Python {others} times")
        with self.subTest("eight first calls at once"):
            started.write_text("", encoding="utf-8")
            child = self.child(f"""
sys.executable = {str(python)!r}
from concurrent.futures import ThreadPoolExecutor
def first(_):
    return call(case.folder(cards.World()))
with ThreadPoolExecutor(8) as pool:
    say(len(list(pool.map(first, range(8)))))
""")
            self.assertEqual("8", self.said(child), "E1: they are answered")
            others = len(started.read_text(encoding="utf-8").splitlines())
            self.assertLessEqual(others, 1, f"E1: 8 calls at once started Python {others} times")

    def test_n2_worlds_that_are_asked_at_once_never_meet(self):
        names = [f"account-{number}" for number in range(4)]
        folders = {}
        for name in names:
            world = cards.World()
            world.data["login"] = name
            folders[name] = self.cards.folder(world)

        def both(name: str) -> tuple[str, str]:
            gh = folders[name] / "gh"
            body = json.dumps({"body": f"by {name}"}).encode()
            words = (*POST, f"{REPO}/issues/5/comments", "--input", "-")
            return name, ask(gh, "api", "user")[1] + ask(gh, *words, given=body)[1]

        with ThreadPoolExecutor(8) as pool:
            for name, said in pool.map(both, names * 6):
                here = set(re.findall(r"account-\d", said))
                self.assertEqual({name}, here, "N2: a call got another world's answer")
        for name, folder in folders.items():
            posted = [one["comment"]["body"] for one in cards._noted(folder, "posted")]
            self.assertEqual([f"by {name}"] * 6, posted, "N2: what another world was sent")
            self.assertEqual(6, len(cards._noted(folder, "reads")), "N2: another world's reads")

        def two(outer: Path) -> tuple[tuple, list]:
            other = gates.World(341)
            other.data["fail"] = ["issues/347?#1"]
            words = ("api", f"{REPO}/issues/347")
            inner = beside_gates(other, lambda gh: ask(gh, *words)[0])
            return (ask(outer, *words)[0], inner[0]), inner[1]

        (codes, inner), outer = beside_gates(gates.World(347), two)
        self.assertEqual((0, 1), codes, "N2: a read that fails in one world only")
        self.assertEqual((1, 1), (len(outer), len(inner)), "N2: each world's own log")
        # A world of `test_loop_start.py` changes the stand-in's own code, for itself alone.
        case = starts.StartTests("folder")
        self.addCleanup(case.doCleanups)
        plain, changed = cards.World(), cards.World()
        changed.data["modes"] = {cards.MERGE + cards.CARD: "100755"}
        both = [case.folder(world) / "gh" for world in (changed, plain, changed)]
        for gh, wanted in zip(both, ("100755", "100644", "100755"), strict=True):
            tree = json.loads(ask(gh, "api", f"{REPO}/git/trees/{cards.MERGE}")[1])["tree"]
            modes = {one["mode"] for one in tree if one["path"] == cards.CARD}
            self.assertEqual({wanted}, modes, "N2: one world's change reached another's call")

    def test_n2_one_test_process_does_not_end_anothers_calls(self):
        place, go = self.place / "shared", self.place / "go"
        place.mkdir()
        body = f"""
folder = case.folder(cards.World())
say(call(folder))
if os.environ["CARD_382"] == "stays":
    while not Path({str(go)!r}).exists():
        time.sleep(0.02)
    Path({str(go)!r} + ".answered").write_text(str(call(folder)))
case.doCleanups()
"""
        stays = self.child(body, place, CARD_382="stays")
        ends = self.child(body, place, CARD_382="ends")
        self.assertEqual(["True"] * 2, [self.said(stays), self.said(ends)], "N2: both are answered")
        ends.wait(LONG)
        go.touch()
        stays.wait(LONG * 2)
        self.assertTrue(Path(f"{go}.answered").exists(), "N2: the other's end ended its calls")

    @unittest.skipUnless(LINUX, "it looks for processes in /proc")
    def test_n3_no_process_or_file_is_left_however_a_test_process_ends(self):
        body = f"""
folder = case.folder(cards.World())
world = cards.World()
world.data["together"] = 2  # its call waits for another that never comes
waits = case.folder(world)
def files():
    return sum(1 for _ in Path(os.environ["TMPDIR"]).rglob("*"))
call(folder)
few = files()
for _ in range(30):
    call(folder)
limit = time.monotonic() + {LONG}
while files() > few + 5 and time.monotonic() < limit:  # the last call's own may take a moment
    time.sleep(0.05)
grown, how = files() - few, os.environ["HOW"]
if how == "in a call":
    words = [str(waits / "gh"), *{POST!r}, "{REPO}/issues/5/comments", "--input", "-"]
    asks = subprocess.Popen(words, stdin=subprocess.PIPE)
    asks.stdin.write(b'{{"body": "x"}}')
    asks.stdin.close()
    limit = time.monotonic() + {LONG}
    while not list(waits.glob("wants-*")) and time.monotonic() < limit:
        time.sleep(0.01)
say(folder.name, waits.name, grown)
if how != "ends":
    time.sleep(600)
case.doCleanups()
"""
        for how, end in (
            ("ends", None),
            ("interrupted", signal.SIGINT),
            ("killed", signal.SIGKILL),
            ("in a call", signal.SIGKILL),
        ):
            with self.subTest(how):
                mark, place = f"mark-{uuid.uuid4().hex}", self.place / how
                place.mkdir()
                child = self.child(body, place, CARD_382=mark, HOW=how)
                *worlds, grown = self.said(child).split() or [""]
                if end:
                    child.send_signal(end if worlds else signal.SIGKILL)
                self.assertEqual(2, len(worlds), "N3: the test process did not get that far")
                child.wait(LONG)
                gone = comes_true(lambda mark=mark: not processes(mark))
                self.assertTrue(gone, f"N3: still running: {processes(mark)}")
                self.assertLess(int(grown), 6, "N3: 30 calls that are over left files")
                # A killed test process leaves its own worlds, as it always did, and no more.
                left = {path.name for path in place.iterdir()}
                kept = set(worlds) if end == signal.SIGKILL else set()
                self.assertLessEqual(left, kept, "N3: files are left behind")

    def test_n3_a_call_that_is_killed_does_nothing_more(self):
        world = cards.World()
        world.data["together"] = 2
        folder = self.cards.folder(world)
        words = (*POST, f"{REPO}/issues/5/comments", "--input", "-")
        with subprocess.Popen(
            [str(folder / "gh"), *words], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL
        ) as call:
            call.stdin.write(b'{"body": "killed"}')
            call.stdin.close()
            waits = comes_true(lambda: bool(list(folder.glob("wants-*"))))
            call.kill()
        self.assertTrue(waits, "N3: the call waits for a second one")
        time.sleep(1)  # what is left of it may take a moment to end
        self.assertEqual(0, ask(folder / "gh", *words, given=b'{"body": "second"}')[0])
        time.sleep(0.5)  # and to do what it should not
        posted = [one["comment"]["body"] for one in cards._noted(folder, "posted")]
        self.assertEqual(["second"], posted, "N3: a killed call went on")

    def test_n4_every_call_gets_the_answer_it_got_before(self):
        def each(gh: Path) -> list[tuple[int, str, str]]:
            return [steady(ask(gh, *words)) for words in READS]

        def before(gh: Path) -> list[tuple[int, str, str]]:
            file, log = gh.parents[1] / "world.json", gh.parents[1] / "log"
            code = "import test_card_362 as it; "
            code += f"sys.exit(it.gh({str(file)!r}, {str(log)!r}, sys.argv[1:]))"
            return [steady(fresh(code, *words)) for words in READS]

        for name, change in (("whole", {}), ("cut", {"cut": ["issues/347?#1"]})):
            world = gates.World(347)
            world.data |= change
            (now, log), (then, wanted) = beside_gates(world, each), beside_gates(world, before)
            for words, one, other in zip(READS, now, then, strict=True):
                with self.subTest("362", world=name, words=words):
                    self.assertEqual(other, one, "N4: another answer")
            self.assertEqual(wanted, log, "N4: it writes down something else")

        now, then = (self.cards.folder(cards.World()) for _ in range(2))
        code = f"import test_card_368 as it; sys.exit(it.gh(it.Path({str(then)!r}), sys.argv[1:]))"
        for words, given in CALLS:
            with self.subTest("368", words=words, given=given[:40]):
                one = steady(ask(now / "gh", *words, given=given))
                self.assertEqual(steady(fresh(code, *words, given=given)), one, "N4")
        with self.subTest("a call that says nothing of input does not wait for any"):
            with subprocess.Popen(
                [str(now / "gh"), "api", "user"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL
            ) as call:
                ended = comes_true(lambda: call.poll() is not None)
                call.kill()
            self.assertTrue(ended, "N4: it waits for input")
            fresh(code, "api", "user")
        for kind in ("reads", "wrong", "posted"):
            one, other = (re.sub(r'_at": "[^"]+"', "", json.dumps(cards._noted(folder, kind)))
                          for folder in (now, then))  # fmt: skip
            self.assertEqual(other, one, f"N4: it writes down something else: {kind}")


class SameTests(unittest.TestCase):
    """Whatever else the build does, these see a test, a case or a check that went missing."""

    def test_n1_a_lost_test_or_case_or_a_weaker_check_is_named(self):
        for file in FILES:
            text = (ROOT / file).read_text(encoding="utf-8")
            self.assertEqual([], differences(file, text, text), "N1: the same file")
            tests = [name for name in parts(text) if ".test_" in name]
            self.assertGreater(len(tests), 17, "N1: its tests")
            method = r"(?m)^    def (test_\w+\()"
            for word, edit in (
                ("lost", r"    def no_\1"),
                ("changed", r"    @easy\n    def \1"),  # a mark that ends it at once
            ):
                with self.subTest(file, each_test_is=word):
                    found = differences(file, text, re.sub(method, edit, text))
                    missed = [name for name in tests if f"{word}: {name}" not in found]
                    self.assertEqual([], missed, "N1: tests that nobody would miss")
        gates_file, cards_file, starts_file = FILES
        accounts = 'for login in (AGENT, "someone", f"{OWNER}-bot", QUEUE):'
        exits = 'self.need(told.code != 0, f"{read} failed, and the exit code is 0", told)'
        seen = 0
        for file, old, new, name in (
            (gates_file, '("fail", "refused", "cut")', '("cut",)', "FAILURES"),
            (gates_file, accounts, "for login in (AGENT,):",
             "NeverTests.test_n1_another_accounts_approval_is_not_the_owners"),
            (gates_file, exits, "pass", "CardCase.each_failed_read_is_said"),
            (gates_file, "        return 99\n", "        return 0\n", "gh"),
            (cards_file, 'for how in ("refused", "fail", "cut")', 'for how in ("fail",)',
             "CardTests.test_n3_whatever_cannot_be_read_is_not_a_yes"),
            (cards_file, "self.assertEqual([], said.wrong,", "self.assertEqual([], [],",
             "CardTests.assert_says"),
            (gates_file, "        log.touch()\n", "        log.touch(), world.cut()\n", "_run"),
            (gates_file, "return Told(done.returncode,", "return Told(0,", "_run"),
            (cards_file, "folder = Path(made.name)", "folder = weaker(world, made.name)",
             "CardTests.folder"),
            (starts_file, "from tools.loop import start\n", "from tests.easy import start\n",
             "import start"),
            (starts_file, "StartTests(card.CardTests):", "StartTests(unittest.TestCase):",
             "class StartTests"),
            (starts_file, 'for number in ("0", "7a", "-1"):', 'for number in ("0",):',
             "AskTests.test_a_number_that_is_none"),
        ):  # fmt: skip
            with self.subTest(name):
                text = (ROOT / file).read_text(encoding="utf-8")
                if text.count(old) != 1:
                    continue  # a later card changed it, which is no fault of that card
                seen += 1
                found = differences(file, text, text.replace(old, new))
                self.assertEqual([f"changed: {name}"], found, "N1: it is named")
        self.assertGreater(seen, 3, "N1: too few of these edits can still be tried")
        text = (ROOT / gates_file).read_text(encoding="utf-8")
        easy = text.replace("def _run(", "from tests.easy import World\n\n\ndef _run(")
        self.assertEqual(["new: import World"], differences(gates_file, text, easy), "N1")
        for file, old, new in (  # and what the card allows is not named
            (
                gates_file,
                "        stand_in = place",
                "        code = words\n        stand_in = place",
            ),
            (gates_file, "stand_in.write_text(", "stand_in.write_text(quick, "),
            (cards_file, '(folder / "gh").write_text(', '(folder / "gh").write_text(quick, '),
        ):
            with self.subTest("allowed", new=new):
                text = (ROOT / file).read_text(encoding="utf-8")
                self.assertEqual([], differences(file, text, text.replace(old, new)), "N1")


class BudgetTests(unittest.TestCase):
    """This one runs on Windows too."""

    @until_built
    def test_n5_a_file_over_the_budget_is_named_and_fails_nothing(self):
        self.assertEqual(90, getattr(run_tests, "BUDGET", None), "N5: the budget, in seconds")
        with tempfile.TemporaryDirectory() as made:
            folder = Path(made).resolve()
            (folder / "tests").mkdir()
            (folder / "tests" / "__init__.py").touch()
            text = "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_a(self): pass\n"
            names = [f"test_{number}" for number in range(5)]
            for name in names:
                (folder / "tests" / f"{name}.py").write_text(text, encoding="utf-8")
            for budget, named in ((90, False), (0, True)):
                with self.subTest(budget=budget):
                    out, err = io.StringIO(), io.StringIO()
                    with (
                        mock.patch.object(run_tests, "BUDGET", budget),
                        contextlib.chdir(folder),
                        contextlib.redirect_stdout(out),
                        contextlib.redirect_stderr(err),
                    ):
                        code = run_tests.main([])
                    lines = err.getvalue().splitlines()
                    self.assertEqual((0, "OK"), (code, lines[-1]), "N5: it fails nothing")
                    said = [line for line in lines if line.startswith("Over the budget")]
                    self.assertEqual(int(named), len(said), f"N5: one line, or none: {lines}")
                    for name in names if named else ():
                        self.assertIn(f"tests/{name}.py", said[0], "N5: it names the file")
        text = (ROOT / "tools" / "loop" / "engineer.md").read_text(encoding="utf-8")
        said = [line for line in text.splitlines() if "Over the budget" in line]
        self.assertTrue(any("90 seconds" in line for line in said), "N5: a planner reads it there")


def compare(commit: str) -> int:
    """Say what a test file has lost, gained or changed since a commit. The lines on how `gh`
    is written may differ: read them."""
    worst = 0
    for file in (*FILES, OWN):
        shown = subprocess.run(["git", "show", f"{commit}:{file}"], cwd=ROOT, capture_output=True)
        if shown.returncode:
            print(f"{file}: could not be read at {commit}")
            worst = True
            continue
        old = shown.stdout.decode()
        new = (ROOT / file).read_text(encoding="utf-8")
        found = differences(file, old, new)
        count = sum(".test_" in name for name in parts(new))
        print(
            f"{file}: {count} tests written there, {len(found)} differences the card does not name"
        )
        print("".join(f"  {one}\n" for one in found), end="")
        for name, text in (("before", old), ("now", new)):
            for one in how_gh_is_written(text):
                print(f"  how it writes `gh`, {name}: {one}")
        worst |= bool(found)
    return worst


if __name__ == "__main__":
    sys.exit(compare(sys.argv[1]))
