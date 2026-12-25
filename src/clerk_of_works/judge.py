"""`clerk judge`: does a build pass the approved copy of its tests, with no way to change how it is
judged? `judge_read` reads the tests, `judge_run` decides, and `judge_inside` starts the build."""

from __future__ import annotations

import collections
import io
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from clerk_of_works import git, judge_read, judge_run
from clerk_of_works.findings import shown

PASSES, REFUSED, COULD_NOT_JUDGE = "passes:", "refused:", "could not judge:"
EXITS = {PASSES: 0, REFUSED: 3, COULD_NOT_JUDGE: 6}
LINK, MODULE = "120000", "160000"  # how git marks a link, and another repository
TOPS = ("tests", "test")  # folders that hold tests alone, so that one can be swapped whole
WAYS = (["unshare"], ["unshare", "--user", "--map-root-user"], ["sudo", "-n", "unshare"])
END_WITH_CLERK = ("/usr/bin/setpriv", "--pdeathsig", "KILL", "--")  # even if Clerk is killed
NOT_THE_BUILD = (
    "This is not the build's fault. Approved tests may import only Python's own modules and their "
    "own folder, and start the build only with subprocess."
)
NOT_SHOWN = (
    "Not shown: that no build can cheat. These still pass: (1) a build that knows the tests' own "
    "data and answers only that; (2) one that forges what its test's temporary folder holds, or "
    "puts a link there as the test uses it; (3) a test that already passed before the build, which "
    "shows nothing; (4) an approved test that runs the build's text in a disguised way; (5) one "
    "that leaves the check to a program this command does not see as the tests' own, such as text "
    "for `python -c`, a script on standard input or one that another tool starts, whose modules a "
    "build can replace; (6) a build that can write to your git folder and move the base. Try cases "
    "of your own. Judge only on a machine you can throw away, never where your own files are."
)
WITH_SUDO = "Isolated with sudo, for that alone: no test and no program ran as administrator."


class Answer(Exception):
    """One of the answers, raised as soon as it is known."""

    def __init__(self, word: str, first: str, *more: str):
        super().__init__(first)
        self.word, self.lines = word, [f"{word} {first}", *more]


class Case:
    """One build, and the approved tests it is judged by."""

    def __init__(self, root: Path, args):
        self.root, self.tests, self.limit = root, args.tests, args.limit
        self.until = time.monotonic() + args.limit
        self.top = args.tests.split("/")[0]
        for name in ("info/grafts", "shallow"):  # git believes these about what came before
            if os.path.lexists(root / self.git_says("rev-parse", "--git-path", name)):
                why = f"the git folder has a file {name}, so the past of a commit cannot be trusted"
                raise Answer(COULD_NOT_JUDGE, f"{why}. Judge in a new, full clone.")
        self.approved = self.find("--approved", args.approved)
        build = self.git_says("rev-parse", "HEAD") if args.build == "HEAD" else args.build
        self.build = self.find("--build", build)
        base = self.find_base(args.base)
        self.about = f"Build {self.build[:10]}, tests approved in {self.approved[:10]}, "
        self.about += f"{args.base} at {base[:10]}."
        try:
            self.git("merge-base", "--is-ancestor", self.approved, base)
        except git.GitError:
            raise self.unjudged(f"the approved commit is not in {args.base}") from None
        self.old, self.new = self.list(self.approved), self.list(self.build)
        if self.old.get(self.tests, "")[:3] != "100":
            raise self.unjudged(f"the approved commit has no file {self.tests}")
        self.source = self.read(self.old[self.tests])

    def find(self, option: str, name: str) -> str:
        """The commit with this id. Git would take a tag, a branch or a file of that name too."""
        if not re.fullmatch("[0-9a-fA-F]{7,64}", name):
            why = f"{option} takes a commit's id, of 7 characters or more, and not '{name}'."
            raise Answer(COULD_NOT_JUDGE, why)
        ids = self.git("rev-parse", f"--disambiguate={name.lower()}")
        kinds = self.git("cat-file", "--batch-check", data=ids).decode().splitlines()
        found = [kind.split()[0] for kind in kinds if kind.split()[1] == "commit"]
        if len(found) != 1:
            raise Answer(COULD_NOT_JUDGE, f"{len(found) or 'no'} commits here have the id {name}.")
        return found[0]

    def find_base(self, name: str) -> str:
        """The commit of one ref, by its full name: `origin/main` is a remote's branch, no other."""
        full = name if name.startswith("refs/") else f"refs/remotes/{name}"
        return self.find("--base", self.git_says("show-ref", "--verify", "--hash", full))

    def unjudged(self, why: str, *more: str) -> Answer:
        return Answer(COULD_NOT_JUDGE, f"{why}. {self.about}", *more)

    def git(self, *words: str, data: bytes = b"") -> bytes:
        """The one way git is called here: with nothing that shows a commit as it is not."""
        done = subprocess.run(
            git.command("-c", "core.commitGraph=false", *words),
            cwd=self.root,
            env={**git.without_hook_variables(os.environ), "GIT_NO_REPLACE_OBJECTS": "1"},
            input=data,
            capture_output=True,
            timeout=max(0, self.until - time.monotonic()),
        )
        if done.returncode:
            raise git.GitError(done.stderr.decode("utf-8", "replace").strip())
        return done.stdout

    def git_says(self, *words: str) -> str:
        return os.fsdecode(self.git(*words)).rstrip("\n")

    def list(self, commit: str) -> dict[str, str]:
        """The mode and id of every file in a commit, by its name."""
        listed = self.git("ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0")[:-1]
        return {os.fsdecode(x.split(b"\t", 1)[1]): x.split(b"\t")[0].decode() for x in listed}

    def read(self, entry: str) -> bytes:
        return self.git("cat-file", "blob", entry.split()[-1])

    def compare(self) -> None:
        """Refuse a build that changed the approved test file, but for its marks."""
        old, new = self.old[self.tests], self.new.get(self.tests, "")
        if new[:6] == old[:6] and judge_read.only_marks_gone(self.source, self.read(new)):
            return
        how = "changed" if new else "removed"
        raise Answer(REFUSED, f"the build {how} {self.tests}, the approved tests. {self.about}")

    def lay(self, files: dict[str, str], folder: str) -> None:
        """Write files as their commit has them. Git would obey the build's own settings: leave
        files out, change them, or start a filter that you have set up, which can be its file."""
        # Links last, so that nothing is written through one.
        laid = sorted(files.items(), key=lambda file: file[1][:6] == LINK)
        ids = "".join(f"{entry.split()[-1]}\n" for _, entry in laid if entry[:6] != MODULE)
        held = io.BytesIO(self.git("cat-file", "--batch", data=ids.encode()))
        for name, entry in laid:
            path = f"{folder}/{name}"
            if {"", ".", ".."} & {*name.split("/")}:  # `./tests` would be laid over `tests`
                raise ValueError(f"a commit names a file outside it: {name}")
            os.makedirs(path if entry[:6] == MODULE else os.path.dirname(path), exist_ok=True)
            if entry[:6] == MODULE:
                continue
            data = held.read(int(held.readline().split()[-1]))
            held.read(1)
            if entry[:6] == LINK:
                os.symlink(data, os.fsencode(path))
                continue
            Path(path).write_bytes(data)
            os.chmod(path, int(entry[3:6], 8))

    def lay_all(self, work: str) -> list[str]:
        """The build with the approved tests in it, and the package as it was approved. Returns
        the folders of the build, its tests and that package."""
        tree, package = f"{work}/tree", f"{work}/package"
        self.lay({n: e for n, e in self.new.items() if n.split("/")[0] != self.top}, tree)
        self.lay({n: e for n, e in self.old.items() if n.split("/")[0] == self.top}, tree)
        Path(tree, self.tests).write_bytes(judge_read.take_marks_off(self.source))
        source = {n: e for n, e in self.old.items() if n.startswith("src/")}
        self.lay(source or self.old, package)
        return [tree, f"{tree}/{self.top}", f"{package}/src" if source else package]

    def tell_not_used(self, modules: set[str]) -> list[str]:
        """What the build changed beside the approved tests, whose own copy was used."""
        names = {n for n in {*self.old, *self.new} - {self.tests} if n.split("/")[0] == self.top}
        names = {n for n in names if self.old.get(n) != self.new.get(n)}
        used = []
        for name in sorted(names):
            # tests/helpers.py and tests/helpers/__init__.py both stand for tests.helpers
            path, _, file = name.rpartition("/")
            path += "" if file.startswith("__init__.") else f"/{file.split('.')[0]}"
            used += [name] if path.replace("/", ".") in modules else []
        used += [f"{len(names) - len(used)} other"] if len(names) > len(used) else []
        what = "The approved copy was used. If the build needs its own, have that approved first."
        said = f"Not used: from the build's {self.top}/, {', '.join(used)}. {what}"
        return [said] if used else []


def find_python() -> set[str]:
    """The folders Python needs, and that of each link that leads to it."""
    found, at = {sys.prefix, sys.base_prefix, os.path.dirname(sys.executable)}, sys.executable
    while os.path.islink(at) and len(found) < 20:
        at = os.path.join(os.path.dirname(at), os.readlink(at))
        found.add(os.path.dirname(at))
    return {os.path.join(os.path.realpath(os.path.dirname(p)), os.path.basename(p)) for p in found}


def find_place(case: Case, work: str) -> dict:
    """What a program of the build sees: nothing in your own folders but the Python that runs it."""
    common = case.git_says("rev-parse", "--git-common-dir")
    hide = ["/run", "/tmp", "/var/tmp", "/home", "/root", Path.home(), case.root, work]
    hide = {os.path.realpath(path) for path in [*hide, tempfile.gettempdir(), case.root / common]}
    hide = {path for path in hide if path != "/" and os.path.isdir(path)}
    within = lambda path, others: any(Path(path).is_relative_to(x) for x in others)  # noqa: E731
    # A folder of Python's is shown again, unless something else that is hidden is inside it.
    python = [p for p in find_python() if within(p, hide) and not any(within(h, {p}) for h in hide)]
    keep = [*sorted(python), *(f"{work}/{name}" for name in ("tree", "home", "own", "tmp/0"))]
    path = [p for p in sys.path if os.path.isabs(p) and os.path.isdir(p)]
    return {"way": [], "hide": sorted(hide), "keep": keep, "work": work, "path": path}


def isolate(case: Case, place: dict, allow_sudo: bool) -> None:
    """Find a way to isolate programs that works here, by trying each one."""
    if not sys.platform.startswith("linux"):
        raise case.unjudged("programs cannot be isolated on this system: that needs Linux")
    what = {"words": ["/bin/sh", "-c", "exit 7"], "env": {}, "folder": "/", "umask": 0o022}
    what["writable"], tried = f"{place['work']}/tmp/0", []
    for way in WAYS if allow_sudo else WAYS[:2]:
        # `sudo` is the one program that is looked for on your own PATH.
        place["way"] = [shutil.which(way[0]) or way[0], *way[1:]] if way[0] == "sudo" else way
        what["said"] = f"{place['work']}/said/try-{len(tried)}"
        line = judge_run.open_line(what["said"])
        try:
            done = subprocess.run(
                judge_run.isolated(place, what), cwd="/", env=judge_run.SYSTEM,
                stdin=subprocess.DEVNULL, capture_output=True, start_new_session=True,
                timeout=min(60, max(1, case.until - time.monotonic())),
            )  # fmt: skip
            code, why = done.returncode, done.stderr.decode(errors="replace").strip()
        except (OSError, subprocess.TimeoutExpired) as error:
            code, why = None, str(error)
        heard = judge_run.hear(line)
        if code == 7 and heard == ["started"]:
            return
        tried.append(f"  Tried {' '.join(way)}: {heard[0]}. {why}")
    how = "" if allow_sudo else "; --allow-sudo lets it use administrator rights for that alone"
    raise case.unjudged(f"programs cannot be isolated here{how}", *tried)


def run(case: Case, place: dict, files: dict[str, str]) -> dict[str, dict[str, str]]:
    """Run the approved tests in a process of their own. Returns what it said: for each kind of
    news, the tests and why. "late" is there if the time ran out first."""
    work = place["work"]
    asked = {"place": place, "folders": case.lay_all(work), "read": list(files.values())}
    asked |= {"module": case.tests[:-3].replace("/", "."), "above": os.getpid()}
    Path(asked_for := f"{work}/asked.json").write_text(json.dumps(asked))
    tree = asked["folders"][0]
    env = {"PATH": os.environ.get("PATH", os.defpath), "LANG": os.environ.get("LANG", "C.UTF-8")}
    source = f"{tree}/src" if os.path.isdir(f"{tree}/src") else tree
    env |= {"HOME": f"{work}/home", "TMPDIR": f"{work}/tmp/0", "PYTHONPATH": source}
    ours, theirs = os.pipe()
    with open(ours, "rb", buffering=0) as said:
        judge = subprocess.Popen(
            [*END_WITH_CLERK, *judge_run.PYTHON, judge_run.__file__, asked_for, str(theirs)],
            cwd=tree, env=env, pass_fds=(theirs,), start_new_session=True, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )  # fmt: skip
        os.close(theirs)
        try:
            return listen(said, case.until)
        finally:
            if judge.poll() is None:
                judge.send_signal(signal.SIGSTOP)  # so that it starts nothing more
                judge_run.end_children(judge.pid)
                judge.kill()
            judge.wait()


def listen(said, until: float) -> dict[str, dict[str, str]]:
    heard, text = collections.defaultdict(dict), b""
    while select.select([said], [], [], max(0, until - time.monotonic()))[0]:
        if not (more := said.read(65536)):
            return heard
        *lines, text = (text + more).split(b"\n")
        for what, name, why in map(json.loads, lines):
            heard["start"] = {name: ""} if what == "start" else heard["start"]
            heard[what].setdefault(name, why)
    heard["late"][""] = ""
    return heard


def decide(case: Case, heard: dict[str, dict[str, str]], more: list[str]) -> Answer:
    """The answer, by what each test in the approved file did."""
    tests = judge_read.find_tests(case.source)
    failed = [f"  {name}: {why.strip()[:300]}" for name, why in heard["failed"].items()]
    now = next(iter(heard["start"] or [case.tests]))
    lost = [x for x in tests if x not in heard["passed"] or tests.count(x) > 1]
    why = ""
    if heard["stopped"]:
        file, why = next(iter(heard["stopped"].items()))
        why, more = f"{file or case.tests} {why}", [NOT_THE_BUILD, *more]
    elif heard["late"]:
        why = f"{now} was still running when the time ran out ({case.limit} seconds)"
    elif not heard["done"]:
        why = f"{now} ended the process that judges it"
    elif failed:
        first = f"{len(failed)} of {len(tests)} tests failed in {case.tests}. {case.about}"
        return Answer(REFUSED, first, *failed, *more)
    elif heard["skipped"]:
        why = "{} was skipped, or is still marked to fail: {}"
        why = why.format(*next(iter(heard["skipped"].items())))
    elif lost or not tests:
        why = f"{lost[0]} did not run" if lost else f"{case.tests} holds no tests"
    if why:
        return case.unjudged(why, *failed, *more)
    first = f"{len(tests)} of {len(tests)} tests in {case.tests}. {case.about}"
    return Answer(PASSES, first, *more, NOT_SHOWN)


def use_folder(use):
    """What `use` gives back for a new folder, which is gone afterwards, also when Clerk is told to
    end by SIGTERM or Ctrl+C. One that comes while the folder is made or removed waits for that."""
    asked, within = [], False

    def leave(sig, _=None):
        nonlocal within
        asked.append(sig)
        if within:
            within = False
            end(sig)

    def end(sig):
        raise KeyboardInterrupt if sig == signal.SIGINT else SystemExit(128 + sig)

    here = threading.current_thread() is threading.main_thread()
    own = (signal.SIG_DFL, signal.default_int_handler)
    sigs = [x for x in (signal.SIGTERM, signal.SIGINT) if here and signal.getsignal(x) in own]
    before = {sig: signal.signal(sig, leave) for sig in sigs}
    held = tempfile.TemporaryDirectory(prefix="clerk-judge-", ignore_cleanup_errors=True)
    try:
        try:
            within = True
            if asked:
                end(asked[0])
            given = use(os.path.realpath(held.name))
        finally:
            within = False
    finally:
        until = time.monotonic() + 5
        held.cleanup()
        # A program that is just ending can still write there.
        while os.path.exists(held.name) and time.monotonic() < until:
            time.sleep(0.05)
            held.cleanup()
        for sig, handler in before.items():
            signal.signal(sig, handler)
    if asked:
        end(asked[0])
    return given


def judge(root: Path, args) -> Answer:
    if args.limit < 1:
        raise Answer(COULD_NOT_JUDGE, f"--limit is {args.limit}, and must be 1 second or more.")
    case = Case(root, args)
    case.compare()
    if case.top not in TOPS or not case.tests.endswith(".py"):
        raise case.unjudged(f"{case.tests} is not a Python file in tests/ or test/, at the top")
    read = judge_read.read_tests
    files, problem = read(case.tests, set(case.old), lambda f: case.read(case.old[f]))
    if problem:
        raise case.unjudged(problem, NOT_THE_BUILD)

    def judge_in(work: str) -> tuple[dict, dict]:
        for name in ("new", "tree", "home", "own", "tmp/0"):
            os.makedirs(f"{work}/{name}")
        shutil.copy(Path(judge_run.__file__).with_name("judge_inside.py"), f"{work}/own")
        place = find_place(case, work)
        isolate(case, place, args.allow_sudo)
        return place, run(case, place, files)

    place, heard = use_folder(judge_in)
    more = case.tell_not_used({case.top, *files})
    return decide(case, heard, [*more, *([WITH_SUDO] if "-n" in place["way"] else [])])


def answer(root: Path, args) -> tuple[list[str], int]:
    """What to print, the answer first, and the exit code, as `EXITS` has it."""
    try:
        said = judge(root, args)
    except Answer as early:
        said = early
    except subprocess.TimeoutExpired:
        said = Answer(COULD_NOT_JUDGE, f"{args.tests} ran out of time ({args.limit} seconds).")
    except (git.GitError, OSError, ValueError, OverflowError, RecursionError) as error:
        said = Answer(COULD_NOT_JUDGE, f"{args.tests}: {error}")
    return [shown(line) for line in said.lines], EXITS[said.word]
