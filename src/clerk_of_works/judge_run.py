"""The process that decides for `clerk judge`. It runs the approved tests, and shuts every program
they start in a place of its own, out of its reach. Run by path, with nothing installed loaded."""

from __future__ import annotations

import contextlib
import errno
import functools
import importlib.util
import inspect
import itertools
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

REAL = subprocess.Popen
PARAMETERS = inspect.signature(REAL)
PYTHON = (sys.executable, "-I", "-S", "-B", "-X", "utf8")
# Isolation is never set up with a test's own variables: its PATH can hold stand-ins.
SYSTEM = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"}
NEW = ("--mount", "--pid", "--net", "--ipc", "--fork", "--kill-child")
DEVICES = [f"/dev/{name}" for name in ("null", "zero", "full", "random", "urandom")]
# Each mount by itself: `ro=recursive` leaves some writable. One that is covered by another is out
# of reach. One that stays writable ends the script. `none` keeps `mount` from reading /etc/fstab.
SHUT = r"""set -e
while read -r id _ _ _ at has _; do
  at=$(printf '%b.' "$at"); at=${at%.} on=$id
  [ ! -d "$at" ] || on=$({ grep ^mnt_id: /proc/self/fdinfo/3 3< "$at"; } 2> /dev/null) || on=$id
  [ "${on##*[!0-9]}" = "$id" ] || continue
  ! mountpoint -q "$at" || mount -o "remount,bind,ro${has#r[ow]}" none "$at"
done < /proc/self/mountinfo
"""
# What Python reports when a program is started other than by `subprocess`.
STARTS = {f"os.{name}" for name in ("system", "exec", "fork", "forkpty", "posix_spawn", "spawn")}
STARTS |= {"pty.spawn", "ctypes.dlopen", "sqlite3.load_extension", "subprocess.Popen"}
# Python's own files that make code from text as they work, and those that load a file of code.
LOADS = [f"<frozen {name}>" for name in ("importlib._bootstrap_external", "zipimport")]
MAKES_CODE = ("dataclasses", "collections/__init__", "inspect", "types", "typing", "unittest/mock")
MAKES_CODE = [f"{os.path.dirname(os.__file__)}/{x}.py" for x in (*MAKES_CODE, "annotationlib")]
MAKES_CODE += [*LOADS, "<frozen importlib._bootstrap>"]
# What Python reports when it follows a path to its very end, a last link included.
READS = ("os.chdir", "os.getxattr", "os.listdir", "os.listxattr", "os.scandir")
FOLLOWS = ("open", "os.chmod", "os.chown", "os.removexattr", "os.setxattr", "os.truncate")
FOLLOWS += ("os.utime", "sqlite3.connect", *READS)
WRITES = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC
SHELL, IS_PYTHON = re.compile(r"(ba|da|k|z)?sh"), re.compile(r"python[\d.]*")
# Python's words, joined by NUL: options but for -I and -c, then a module or a script, and the rest.
PYTHON_RUNS = r"(?s)(?:--c[^\0]+s\0[^\0]*\0|--[^\0]+\0|-[^-\0ImcWX]*(?:[WX]\0?[^\0]*)?\0)*"
PYTHON_RUNS += r"(?:-[^-\0ImcWX]*m\0?([^\0]*)|(?:--\0|(?!-))([^\0]+))(.*)"
# Options of `env` that take a value, and what can stand in a shell before a command.
ENV_TAKES = re.compile(r"(?s)-[i0v]*([uCa])(.*)|--([uca])[^=]*(=.*)?")
BEFORE = re.compile(r"|[{!]|\w+=.*|if|then|elif|else|while|until|do|time|command|builtin", re.S)
CANNOT = ("preexec_fn", "pass_fds", "user", "group", "extra_groups", "umask")
PASSED_ON = ("bufsize", "universal_newlines", "encoding", "errors", "text", "pipesize")


def isolated(place: dict, what: dict) -> list[str]:
    """The command that runs `what` on this machine, read-only but for the folder `writable`, with
    each folder in `hide` empty but for those in `keep`, as the user who asks."""
    quote, new = shlex.quote, shlex.quote(f"{place['work']}/new")
    steps = ["set -e", "mount --make-rprivate /", f"mount --rbind / {new}"]
    for path in map(quote, [*sorted(place["hide"]), "/dev"]):
        empty = f"mount -t tmpfs -o mode=0755,nosuid,nodev tmpfs {new}{path}"
        steps.append(f"[ ! -d {new}{path} ] || {empty}")
    steps += [f": > {new}{path}\nmount --bind {path} {new}{path}" for path in DEVICES]
    # Hidden folders that Python looks in are there, empty: from 3.15 it says so if one is not.
    steps += [f"mkdir -p {new}{quote(path)}" for path in place["path"]]
    for path in map(quote, [*place["keep"], what["said"], what["writable"]]):
        steps.append(f"mkdir -p {new}{path}\nmount --bind {path} {new}{path}")
    user = f"--reuid={os.getuid()} --regid={os.getgid()} --clear-groups" * ("-n" in place["way"])
    shut = f"""{SHUT}mount -o remount,bind,rw none {quote(what["writable"])}
umask {what["umask"]:o}; cd {quote(what["folder"])}
exec setpriv {user} --no-new-privs --bounding-set=-all --inh-caps=-all -- env -i -- "$@" """
    steps += [f"mount -t proc proc {new}/proc", "ip link set lo up 2>/dev/null || :", f"cd {new}"]
    # `chroot`, because a program in one cannot make a user namespace and mount things there.
    steps.append(f'exec chroot . /bin/sh -c {quote(shut)} sh "$@"')
    env = [f"{name}={value}" for name, value in what["env"].items()]
    inside = [*PYTHON, f"{place['work']}/own/judge_inside.py", what["said"], *what["words"]]
    return [*place["way"], *NEW, "/bin/sh", "-c", "\n".join(steps), "sh", *env, *inside]


def go_to(folders: list[str], to: str) -> list[str]:
    """`folders`, and each one that `to` leads to from there."""
    found = (os.path.realpath(os.path.join(folder, to)) for folder in folders)
    return list(dict.fromkeys([*folders, *filter(os.path.isdir, found)]))


def find_env_folder(words: list[str]) -> str:
    """The folder that `env` goes to, given these words, or ""."""
    to, left = "", iter(words)
    for word in left:
        if word and word[0] != "-" and "=" not in word:
            break
        if takes := ENV_TAKES.fullmatch(word):
            value = takes[2] or (takes[4] or "")[1:] or next(left, "")
            to = value if (takes[1] or takes[3]) in "Cc" else to
    return to


def find_own_program(words: list[str], folders: list[str], tests: str) -> str:
    """The file or folder in `tests` that this command runs as a program without `python -I`, or "".
    A path starts at one of `folders`, or where the command goes from there. What a shell works out
    for itself is not seen."""
    runs = list(itertools.dropwhile(BEFORE.fullmatch, words))[:1]
    for at, word in enumerate(words):
        left, name = words[at + 1 :], os.path.basename(word)
        ends_at = [os.path.basename(os.path.realpath(os.path.join(x, word))) for x in folders]
        ran = re.match(PYTHON_RUNS, "\0".join(left))
        if word.startswith("PYTHONPATH="):
            for path in word.split("=", 1)[1].split(":"):
                folders = go_to(folders, path)
        elif SHELL.fullmatch(name):
            at_c = next((n for n, x in enumerate(left) if re.fullmatch(r"-\w*c", x)), len(left))
            text = [x for x in left[at_c:] if x[:1] not in ("-", "+")][:1]
            runs += [x for x in left[:at_c] if x[:1] not in ("-", "+")][:1]
            for command in re.split(r"[;&|()<>\n]", text[0].replace("\\\n", " ")) if text else ():
                said = [x for x in re.split(r"[\s'\"]+", command) if x and x != "exec"]
                first, *more = [*itertools.dropwhile(BEFORE.fullmatch, said), ""]
                for to in [x for x in more if x[:1] not in ("-", "")][: first in ("cd", "pushd")]:
                    folders = go_to(folders, to)
                runs.append(find_own_program(said, folders, tests))
        elif ran and any(map(IS_PYTHON.fullmatch, (name, *ends_at))):
            module, script, more = ran.groups(default="")
            # Python's own modules are given what to run: `unittest tests.x.Card` runs tests/x.py.
            more = more.split("\0") if module.split(".")[0] in sys.stdlib_module_names else []
            parts = [x.split(".")[:end] for x in (module, *more) for end in (None, -1, -2, -3)]
            ends = (".py", "/__init__.py", "/__main__.py")
            runs += [script, *more, *("/".join(x) + end for x in parts if x for end in ends)]
        elif name in ("env", "timeout", "nice", "nohup", "setsid"):
            cut = r"[\s'\"]+|^-\w*S|^--s[^=]*="  # `env -S` has a whole command in one word
            apart = [re.split(cut, x) if " " in x else [x] for x in left]
            to = find_env_folder([*itertools.chain(*apart)]) if name == "env" else ""
            folders = go_to(folders, to) if to else folders
            runs += [x for x in left if "/" in x and "=" not in x and x[0] != "-" and x != to][:1]
            runs += [find_own_program(x, folders, tests) for x in apart if len(x) > 1]
    paths = (os.path.realpath(os.path.join(top, x)) for x in filter(None, runs) for top in folders)
    return next((p for p in paths if Path(p).is_relative_to(tests) and os.path.exists(p)), "")


def find_children(pid: int) -> list[int]:
    """The programs below `pid` that have not ended, nearest first."""
    below: dict[int, list[int]] = {}
    for one in filter(str.isdecimal, os.listdir("/proc")):  # `glob` fails if one ends meanwhile
        with contextlib.suppress(OSError):
            stat = Path(f"/proc/{one}/stat").read_text(errors="replace")
            state, above = stat.rsplit(")", 1)[1].split()[:2]
            if state != "Z":
                below.setdefault(int(above), []).append(int(one))
    found = [pid]
    for one in found:
        found += sorted(below.get(one, []))
    return found[1:]


def find_program(pid: int, said: str) -> list[int]:
    """The program below `pid` that judge_inside, given the folder `said`, has started."""
    for one in find_children(pid):
        with contextlib.suppress(OSError):
            words = Path(f"/proc/{one}/cmdline").read_bytes().split(b"\0")
            if words[0] == os.fsencode(PYTHON[0]) and said.encode() in words:
                return find_children(one)[:1]
    return []


def end_children(pid: int) -> None:
    """End every program below `pid`. What `sudo` runs as another user ends with the last."""
    until = time.monotonic() + 10
    while (left := find_children(pid)) and time.monotonic() < until:
        for one in reversed(left):
            with contextlib.suppress(OSError):
                os.kill(one, signal.SIGKILL)
        time.sleep(0.02)


def open_line(said: str) -> socket.socket:
    """Where judge_inside, given the new folder `said`, will say how its program started. A socket,
    because no program can hold this end of it: when this process has gone, the other end knows."""
    os.makedirs(said)
    line = socket.socket(socket.AF_UNIX)
    folder = os.open(said, os.O_PATH)
    try:
        line.bind(f"/proc/self/fd/{folder}/status")  # a socket's own path must be short
    finally:
        os.close(folder)
    line.listen()
    line.setblocking(False)
    return line


def hear(line: socket.socket) -> list[str]:
    """The whole lines that were said on `line`, which is then closed. Only who came first is heard:
    judge_inside, which starts its program after that."""
    heard = b""
    with line, contextlib.suppress(OSError), line.accept()[0] as first:
        first.setblocking(False)
        while more := first.recv(4096):
            heard += more
    return heard.decode(errors="replace").split("\n")[:-1] or ["setting up failed"]


class Judge:
    """What the tests may load and start, and the one folder their programs can write to now."""

    def __init__(self, asked: dict, say):
        self.place, self.say = asked["place"], say
        self.tree, self.tests, self.package = asked["folders"]
        self.read = {f"{self.tree}/{name}" for name in asked["read"]}
        self.setting_up = True  # while the tests' folder loads its own `__init__.py`
        self.ours = threading.local()  # `starting`, while `subprocess` starts a shut-in program
        self.numbers = itertools.count(1)
        self.running: list[Isolated] = []
        self.use(f"{self.place['work']}/tmp/0")  # for what is started outside any test

    def stop(self, reason: str, file: str = "") -> None:
        self.say("stopped", file, reason)  # so that it counts even if the test hides the error
        raise RuntimeError(reason)

    def hook(self, event: str, args: tuple) -> None:
        if event in STARTS and not getattr(self.ours, "starting", False):
            self.stop(f"starts a program with {event}, which cannot be isolated")
        elif event == "pickle.find_class":
            self.stop("loads a pickle that can run code")
        elif event == "import" and args[1]:
            self.look_at(args[1])
        elif event == "open" and sys._getframe(1).f_code.co_filename in LOADS:
            if self.is_build(args[0]):  # a compiled file can claim any source
                self.stop("loads the build's code")
        elif event in ("exec", "function.__new__"):
            self.look_at_code(args[0], sys._getframe(1).f_code.co_filename)
        elif event == "object.__setattr__" and args[1] == "__code__":
            self.look_at_code(args[2], sys._getframe(1).f_code.co_filename)
        if event in FOLLOWS or event.startswith("os."):
            self.look_for_link(event, args)

    def look_at_code(self, code, by: str) -> None:
        """Stop unless `code`, which the file `by` runs or makes, may run in this process."""
        self.look_at(code.co_filename)
        if any(map(self.is_build, sys.path_importer_cache)):
            self.stop("loads the build's code")
        if by not in MAKES_CODE and not self.setting_up:
            self.stop("runs text as code")

    def look_for_link(self, event: str, args: tuple) -> None:
        """Let the test follow no link, which the build may have made, to a file of yours. A program
        that still runs could change it after this look."""
        flags, args = (args[2], args[:1]) if event == "open" else (0, args[:2])
        last = event in FOLLOWS and not flags & (os.O_EXCL | os.O_NOFOLLOW)
        reads = event in READS or (event == "open" and not flags & WRITES)
        work, paths = self.place["work"], (str, bytes, os.PathLike)
        for at in [Path(os.fsdecode(x)) for x in args if isinstance(x, paths)]:
            at = at if at.is_absolute() else Path.cwd() / at
            leads = Path(os.path.realpath(at if last else at.parent))
            allowed = leads.is_relative_to(work if reads else f"{work}/tmp")
            allowed |= leads.is_relative_to(self.tree) and not leads.is_relative_to(self.tests)
            if at.is_relative_to(work) and not allowed and leads != (at if last else at.parent):
                raise PermissionError(f"{at.name} leads out of the folders this test may use")

    def is_build(self, path: str) -> bool:
        """Whether the build can have written `path`: in its own copy, or in a temporary folder."""
        at = Path(os.path.realpath(path))
        ours = at.is_relative_to(self.tests) or at.is_relative_to(self.package)
        return at.is_relative_to(self.place["work"]) and not ours

    def look_at(self, path: str) -> None:
        """Stop unless code from the file `path` may run in this process."""
        at = Path(os.path.realpath(path))
        if self.is_build(path) and not path.startswith("<"):
            self.stop("loads the build's code")
        if not self.setting_up and at.is_relative_to(self.package):
            self.stop("loads the package's code")
        if not self.setting_up and at.is_relative_to(self.tests) and str(at) not in self.read:
            self.stop(f"loads {at.relative_to(self.tree)} with no import that shows it")

    def use(self, folder: str) -> None:
        self.folder = os.environ["TMPDIR"] = tempfile.tempdir = folder
        os.makedirs(folder, exist_ok=True)

    def end(self) -> None:
        """End what is left of the programs of this test."""
        for program in [p for p in self.running if p.folder == self.folder]:
            self.running.remove(program)
            program.end()


class Isolated(REAL):
    """`subprocess.Popen`, for a program that must not reach this process."""

    judge: Judge
    line = None

    def __init__(self, *args, **options):
        asked = PARAMETERS.bind(*args, **options).arguments
        for name in CANNOT if asked.get("shell") else (*CANNOT, "executable"):
            if asked.get(name) not in (None, (), -1):
                self.judge.stop(f"starts a program with {name}, which cannot be isolated")
        self.folder, self.signalled = self.judge.folder, False
        self.said = f"{self.judge.place['work']}/said/{next(self.judge.numbers)}"
        self.look_for_own_program(what := self.describe(asked))
        command = isolated(self.judge.place, what)
        self.line = open_line(self.said)
        given = {name: asked[name] for name in PASSED_ON if name in asked}
        for name in ("stdin", "stdout", "stderr"):
            given[name] = subprocess.DEVNULL if asked.get(name) is None else asked[name]
        self.judge.ours.starting = True
        try:
            super().__init__(command, cwd="/", env=SYSTEM, start_new_session=True, **given)
        finally:
            self.judge.ours.starting = False
        self.args = asked["args"]
        self.judge.running.append(self)

    def describe(self, asked: dict) -> dict:
        """What to run, as text. Fails as `subprocess` does if it or its folder is not there."""
        words = asked["args"]
        words = [words] if isinstance(words, (str, bytes, os.PathLike)) else words
        shell = [asked.get("executable") or "/bin/sh", "-c"] if asked.get("shell") else []
        words = [os.fsdecode(word) for word in [*shell, *words]]
        env = os.environ if asked.get("env") is None else asked["env"]
        env = {os.fsdecode(name): os.fsdecode(value) for name, value in env.items()}
        folder = os.path.abspath(os.fsdecode(asked.get("cwd") or "."))
        at = os.path.join(folder, words[0]) if "/" in words[0] else words[0]
        if not (os.path.isdir(folder) and shutil.which(at, path=env.get("PATH", os.defpath))):
            missing = words[0] if os.path.isdir(folder) else folder
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), missing)
        os.umask(umask := os.umask(0o022))
        what = {"said": self.said, "writable": self.folder, "umask": umask}
        return what | {"words": words, "env": env, "folder": folder}

    def look_for_own_program(self, what: dict) -> None:
        """Stop where a program of the tests' own files would check with modules of the build."""
        tree, tests = self.judge.tree, self.judge.tests
        paths = [
            "",
            tree,
            *what["env"].get("PYTHONPATH", "").split(":"),
        ]  # a shell can go to `tree`
        folders = [os.path.join(what["folder"], path) for path in paths]
        if own := find_own_program(what["words"], folders, tests):
            frame = sys._getframe()
            while frame.f_back and not frame.f_code.co_filename.startswith(f"{tests}/"):
                frame = frame.f_back
            why = f"starts {os.path.relpath(own, tree)} (line {frame.f_lineno}), and a build can "
            why += "replace the modules it imports: check in the test itself, or use `python -I`"
            self.judge.stop(why, os.path.relpath(frame.f_code.co_filename, tree))

    @property
    def returncode(self) -> int | None:
        """The program's own exit code, by what judge_inside said of it."""
        if self.code is None or self.line is None:
            return self.code
        first, *more = hear(self.line)
        self.line = None
        if first != "started" and not self.signalled:
            words = self.args if isinstance(self.args, (str, bytes)) else next(iter(self.args))
            self.judge.say("stopped", why=f"starts {words}, which was not isolated: {first}")
        if more and more[-1] == f"signal {self.code - 128}":
            self.code = 128 - self.code
        return self.code

    @returncode.setter
    def returncode(self, code: int | None) -> None:
        self.code = code

    def send_signal(self, sig: int) -> None:
        """Send it to the program itself, once it is there, and not to what isolates it."""
        self.signalled = True
        while self.poll() is None:
            for program in find_program(self.pid, self.said):
                with contextlib.suppress(ProcessLookupError):
                    os.kill(program, sig)
                return
            time.sleep(0.01)

    def end(self) -> None:
        self.signalled = self.poll() is None
        while self.poll() is None:
            end_children(self.pid)


class Result(unittest.TestResult):
    """Says how each test ended as it ends, by the name it has in the file."""

    def __init__(self, judge: Judge):
        super().__init__()
        self.judge = judge

    def tell(self, what: str, test, why="") -> None:
        test = getattr(test, "test_case", test)  # a part of a test speaks for the whole
        method = getattr(test, getattr(test, "_testMethodName", ""), None)
        why = explain(why[1]) if isinstance(why, tuple) else why
        self.judge.say(what, getattr(method, "__qualname__", str(test)), why)

    def startTest(self, test):
        self.tell("start", test)
        method = getattr(test, name := getattr(test, "_testMethodName", ""), None)
        waits = isinstance(test, unittest.IsolatedAsyncioTestCase)
        if method and not (waits and inspect.iscoroutinefunction(method)):
            # The body of a coroutine or generator that nobody waits for never ran, yet it "passes".
            why = "it gave something back, so it may not have run"
            run = lambda: None if method() is None else test.skipTest(why)  # noqa: E731
            setattr(test, name, functools.wraps(method)(run))
        self.outside, folder = self.judge.folder, next(self.judge.numbers)
        self.judge.use(f"{self.judge.place['work']}/tmp/{folder}")

    def stopTest(self, test):
        self.judge.end()
        self.judge.use(self.outside)

    def addSubTest(self, test, subtest, err):
        if err:
            self.addError(test, err)

    addSuccess = functools.partialmethod(tell, "passed")
    addError = addFailure = functools.partialmethod(tell, "failed")
    addSkip = addExpectedFailure = addUnexpectedSuccess = functools.partialmethod(tell, "skipped")


def explain(error: BaseException) -> str:
    return f"{type(error).__name__}: {error}"[:2000]


def load(judge: Judge, name: str) -> unittest.TestSuite:
    """The approved tests. Of the build's folder, only the tests' own folder can be imported."""
    top, file = Path(judge.tests).name, f"{judge.tests}/__init__.py"
    inside = [judge.tests]
    spec = importlib.util.spec_from_file_location(top, file, submodule_search_locations=inside)
    sys.modules[top] = package = importlib.util.module_from_spec(spec)
    if os.path.exists(file):
        spec.loader.exec_module(package)
    judge.setting_up = False
    loader = unittest.TestLoader()
    tests = loader.loadTestsFromModule(importlib.import_module(name))
    if loader.errors:
        raise ImportError(loader.errors[0].strip().splitlines()[-1])
    return tests


def run(asked: dict, say) -> None:
    """Run every test of the approved file, and say how each one ended."""
    judge = Judge(asked, say)
    sys.addaudithook(judge.hook)
    subprocess.Popen = type("Popen", (Isolated,), {"judge": judge})
    os.chdir(judge.tree)
    sys.path.append(judge.package)
    try:
        tests = load(judge, asked["module"])
    except BaseException as error:
        return say("stopped", why=f"cannot be loaded: {explain(error)}")
    tests.run(Result(judge))
    judge.end()
    say("done")


def main(file: str, line: int) -> None:
    asked = json.loads(Path(file).read_text())
    if asked.get("above", os.getppid()) != os.getppid():
        return  # Clerk was killed before this process was set to end with it
    os.set_inheritable(line, False)
    lock = threading.Lock()

    def say(what: str, name: str = "", why: str = "") -> None:
        with lock, open(line, "wb", closefd=False) as out:
            out.write(json.dumps([what, name, why]).encode() + b"\n")

    run(asked, say)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))
