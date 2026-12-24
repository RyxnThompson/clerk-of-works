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
import shlex
import shutil
import signal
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
# of reach. One that stays writable ends the script.
SHUT = r"""set -e
while read -r _ _ _ _ at has _; do
  at=$(printf '%b.' "$at"); at=${at%.}
  ! mountpoint -q "$at" || mount -o "remount,bind,ro${has#r[ow]}" "$at"
done < /proc/self/mountinfo
"""
# What Python reports when a program is started other than by `subprocess`.
STARTS = {f"os.{name}" for name in ("system", "exec", "fork", "forkpty", "posix_spawn", "spawn")}
STARTS |= {"pty.spawn", "ctypes.dlopen", "subprocess.Popen"}
# What Python reports when it follows a path to its very end, a last link included.
FOLLOWS = ("open", "os.chmod", "os.listdir", "os.scandir", "os.truncate", "sqlite3.connect")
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
    for path in map(quote, [*place["keep"], what["said"], what["writable"]]):
        steps.append(f"mkdir -p {new}{path}\nmount --bind {path} {new}{path}")
    user = f"--reuid={os.getuid()} --regid={os.getgid()} --clear-groups"
    user = user if "-n" in place["way"] else ""  # after `sudo`
    shut = f"""{SHUT}mount -o remount,bind,rw {quote(what["writable"])}
umask {what["umask"]:o}; cd {quote(what["folder"])}
exec setpriv {user} --no-new-privs --bounding-set=-all --inh-caps=-all -- env -i "$@" """
    steps += [f"mount -t proc proc {new}/proc", "ip link set lo up 2>/dev/null || :", f"cd {new}"]
    # `chroot`, because a program in one cannot make a user namespace and mount things there.
    steps.append(f'exec chroot . /bin/sh -c {quote(shut)} sh "$@"')
    env = [f"{name}={value}" for name, value in what["env"].items()]
    inside = [*PYTHON, f"{place['work']}/own/judge_inside.py", what["said"], *what["words"]]
    return [*place["way"], *NEW, "/bin/sh", "-c", "\n".join(steps), "sh", *env, *inside]


def find_children(pid: int) -> list[int]:
    """The programs below `pid` that have not ended, nearest first."""
    below: dict[int, list[int]] = {}
    for entry in Path("/proc").glob("[0-9]*/stat"):
        with contextlib.suppress(OSError):
            state, above = entry.read_text(errors="replace").rsplit(")", 1)[1].split()[:2]
            if state != "Z":
                below.setdefault(int(above), []).append(int(entry.parent.name))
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


def open_line(said: str) -> int:
    """Where judge_inside, given the new folder `said`, will say how its program started."""
    os.makedirs(said)
    os.mkfifo(f"{said}/status", 0o600)
    return os.open(f"{said}/status", os.O_RDONLY | os.O_NONBLOCK)


def hear(line: int) -> list[str]:
    """The whole lines that were said on `line`, which is then closed."""
    with open(line, "rb") as said:
        return (said.read() or b"").decode(errors="replace").split("\n")[:-1] or [
            "setting up failed"
        ]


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

    def stop(self, reason: str) -> None:
        self.say("stopped", why=reason)  # so that it counts even if the test hides the error
        raise RuntimeError(reason)

    def hook(self, event: str, args: tuple) -> None:
        if event in STARTS and not getattr(self.ours, "starting", False):
            self.stop(f"starts a program with {event}, which cannot be isolated")
        elif event == "exec":
            self.look_at(args[0].co_filename)
            if any(map(self.is_build, sys.path_importer_cache)):
                self.stop("loads the build's code")
        elif event == "import" and args[1]:
            self.look_at(args[1])
        # A compiled file can claim any source, so it is known by its own name.
        elif event == "open" and str(args[0]).endswith(".pyc") and self.is_build(args[0]):
            self.stop("loads the build's code")
        if event in FOLLOWS or event.startswith("os."):
            self.look_for_link(event, args[:2])

    def look_for_link(self, event: str, paths: tuple) -> None:
        """Fail a test that would follow a link, which the build may have left in its temporary
        folder, to a file of yours."""
        for path in paths:
            if isinstance(path, (str, bytes, os.PathLike)):
                at = Path(os.path.abspath(os.fsdecode(path)))
                leads = os.path.realpath(at if event in FOLLOWS else at.parent)
                work = self.place["work"]
                if at.is_relative_to(f"{work}/tmp") and not Path(leads).is_relative_to(work):
                    raise PermissionError(f"{at.name} leads out of the test's temporary folder")

    def is_build(self, path: str) -> bool:
        at = Path(os.path.realpath(path))
        return at.is_relative_to(self.tree) and not at.is_relative_to(self.tests)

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
    line = -1

    def __init__(self, *args, **options):
        asked = PARAMETERS.bind(*args, **options).arguments
        cannot = CANNOT if asked.get("shell") else (*CANNOT, "executable")
        for name in cannot:
            if asked.get(name) not in (None, (), -1):
                self.judge.stop(f"starts a program with {name}, which cannot be isolated")
        self.folder, self.signalled = self.judge.folder, False
        self.said = f"{self.judge.place['work']}/said/{next(self.judge.numbers)}"
        command = isolated(self.judge.place, self.describe(asked))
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
        what = {"words": words, "env": env, "folder": folder, "umask": umask}
        return what | {"said": self.said, "writable": self.folder}

    @property
    def returncode(self) -> int | None:
        """The program's own exit code, by what judge_inside said of it."""
        if self.code is None or self.line < 0:
            return self.code
        first, *more = hear(self.line)
        self.line = -1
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
        self.signalled = True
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
    os.set_inheritable(line, False)
    lock = threading.Lock()

    def say(what: str, name: str = "", why: str = "") -> None:
        with lock, open(line, "wb", closefd=False) as out:
            out.write(json.dumps([what, name, why]).encode() + b"\n")

    run(asked, say)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))
