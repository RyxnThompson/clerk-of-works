"""Run the test suite with several files at once, each in a process of its own.

It runs the files that `python -m unittest discover -s tests -t .` finds, from the folder it is
started in. It says OK only if every file ran all its tests, but for those it skips, and if they
are as many as `discover` finds. A file with no tests, tests in a package's __init__.py and a
linked folder are never OK. One file cannot see what another left in memory, so tests that need
that, or suffer from it, can end differently. Run it with: python tools/run_tests.py
"""

import argparse
import atexit
import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import dataclass
from pathlib import Path

WINDOWS = sys.platform == "win32"
STOP_WAIT = 5  # seconds a test process has to clean up once it is interrupted
POLL = 0.05
TOOL_LIMIT = 300  # seconds for coverage to join the files' results
BUDGET = 90  # seconds for one file, others beside it; over it the run names the file, no more
FINDING = "finding the tests"
COUNTS = ("failures", "errors", "skipped", "expected failures", "unexpected successes")
INTERRUPTED = 130


# region In a test process


class _Loader(unittest.TestLoader):
    """Loads all the test files, or only one, and remembers how many tests each gave."""

    def __init__(self, only: str) -> None:
        super().__init__()
        self.only = None if only == FINDING else os.path.abspath(only)
        self.files: dict[str, int] = {}

    def _match_path(self, path, full_path, pattern) -> bool:  # unittest says to override this
        wanted = self.only is None or os.path.abspath(full_path) == self.only
        return wanted and super()._match_path(path, full_path, pattern)

    def loadTestsFromModule(self, module, *args, **options):
        suite = super().loadTestsFromModule(module, *args, **options)
        self.files[_file_of(module.__name__)] = suite.countTestCases()
        return suite


class _Result(unittest.TextTestResult):
    def __init__(self, *args, **options) -> None:
        super().__init__(*args, **options)
        self.started: set[str] = set()

    def startTest(self, test) -> None:
        self.started.add(test.id())
        super().startTest(test)


def _file_of(module: str) -> str:
    path = module.replace(".", "/")
    return f"{path}/__init__.py" if os.path.isdir(path) else f"{path}.py"


def _names(suite) -> list[str]:
    """Each test's id. A suite forgets its tests as it runs them, so ask before."""
    if isinstance(suite, unittest.TestSuite):
        return [name for part in suite for name in _names(part)]
    return [suite.id()]


def _never_started(names: list[str], result: _Result) -> list[str]:
    """The tests that did not start, but for those whose class or module was skipped whole."""
    holders = [test.id() for test, _ in result.skipped if not test.countTestCases()]
    skipped = tuple(f"{name.partition('(')[2].rstrip(')')}." for name in holders)
    return [n for n in names if n not in result.started and not n.startswith(skipped)]


def _run_child(name: str, answer: Path) -> int:
    """Run one file's tests, or only count those of all files. Write down what happened."""
    loader = _Loader(name)
    suite = loader.discover("tests", "test*.py", ".")
    names = _names(suite)
    for test in names:  # a file that cannot be imported, or that skips itself, is one test
        if test.startswith("unittest.loader."):
            loader.files.setdefault(_file_of(test.split(".", 3)[3]), 1)
    said: dict = {"files": loader.files}
    passed = True
    if name != FINDING:
        warnings = None if sys.warnoptions else "default"  # as `python -m unittest` does
        result = unittest.TextTestRunner(resultclass=_Result, warnings=warnings).run(suite)
        passed = result.wasSuccessful()
        found = (result.failures, result.errors, result.skipped, result.expectedFailures)
        said["counts"] = [len(kind) for kind in (*found, result.unexpectedSuccesses)]
        said |= {"ran": result.testsRun, "passed": passed}
        said["lost"] = _never_started(names, result) if passed else []
    answer.write_text(json.dumps(said), encoding="utf-8")
    return 0 if passed else 1


def _end_with(runner: int, folder: Path) -> None:
    """End this process, and all it started, if the runner is gone, however it ended."""
    orphaned = threading.Event()

    def last() -> None:
        if orphaned.is_set():
            shutil.rmtree(folder, ignore_errors=True)
            os.killpg(0, signal.SIGKILL)

    def watch() -> None:
        os.read(runner, 1)  # nothing is ever written: it returns when the runner has ended
        orphaned.set()
        os.kill(os.getpid(), signal.SIGINT)
        time.sleep(STOP_WAIT)
        last()

    atexit.register(last)  # the first to register is the last to run
    threading.Thread(target=watch, daemon=True).start()


# endregion
# region The runner


@dataclass
class _Child:
    name: str
    process: subprocess.Popen
    answer: Path
    started: float

    @property
    def log(self) -> Path:
        return self.answer.with_suffix(".log")

    @property
    def data(self) -> Path:
        return self.answer.with_suffix(".data")


class _Children:
    """Starts test processes, and leaves none running."""

    def __init__(self, folder: Path, coverage: bool) -> None:
        self.folder, self.coverage = folder, coverage
        self.running: list[_Child] = []
        self.pipe = None if WINDOWS else os.pipe()  # its other end closes when the runner ends

    def __enter__(self) -> "_Children":
        return self

    def __exit__(self, *_) -> None:
        try:
            self._stop()
        finally:  # a second Ctrl-C comes here: a test process ends itself once the pipe closes
            for end in self.pipe or ():
                os.close(end)

    def _stop(self) -> None:
        """Let each test process clean up first, where it can be asked to."""
        for child in self.running:
            if not WINDOWS:
                child.process.send_signal(signal.SIGINT)
        deadline = time.monotonic() + (0 if WINDOWS else STOP_WAIT)
        for child in self.running:
            with contextlib.suppress(subprocess.TimeoutExpired):
                child.process.wait(max(0.0, deadline - time.monotonic()))
            _kill(child.process)

    def start(self, name: str, number: int) -> None:
        answer = self.folder / f"{number}.json"
        words = [sys.executable]
        if self.coverage and name != FINDING:
            words += ["-m", "coverage", "run", f"--data-file={answer.with_suffix('.data')}"]
        words += [__file__, "--child", name, "--answer", str(answer)]
        group: dict = {}
        if self.pipe:
            words += ["--runner", str(self.pipe[0])]
            group = {"start_new_session": True, "pass_fds": self.pipe[:1]}
        with answer.with_suffix(".log").open("wb") as log:
            try:
                process = subprocess.Popen(
                    words, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **group
                )
            except OSError as error:
                raise SystemExit(f"not OK: {name}: it did not start: {error}") from None
        self.running.append(_Child(name, process, answer, time.monotonic()))

    def ended(self) -> list[_Child]:
        done = [child for child in self.running if child.process.poll() is not None]
        for child in done:
            _kill(child.process)  # what its tests left running
        self.running = [child for child in self.running if child not in done]
        return done


def _kill(process: subprocess.Popen) -> None:
    """A test process and what it started."""
    if WINDOWS:
        words = ["taskkill", "/T", "/F", "/PID", str(process.pid)]
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(words, capture_output=True, timeout=STOP_WAIT)
    else:
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def test_files() -> list[str]:
    """The files `discover` would load, largest first: a large file tends to be a slow one."""
    found = [
        path
        for path in Path("tests").rglob("test*.py")
        if path.stem.isidentifier()
        and all((folder / "__init__.py").is_file() for folder in path.parents[:-2])
    ]
    return [path.as_posix() for path in sorted(found, key=lambda p: (-p.stat().st_size, str(p)))]


def _run_all(files: list[str], jobs: int, children: _Children) -> dict[str, tuple[_Child, float]]:
    """Each file, and the count of all tests, with how many seconds it took."""
    waiting = [FINDING, *files]
    done = {}
    parent = os.getppid()
    while waiting or children.running:
        if os.getppid() != parent:  # mise gives a task its own group, so a time-out misses it
            raise KeyboardInterrupt
        while waiting and len(children.running) < jobs:
            children.start(waiting.pop(0), len(done) + len(children.running))
        for child in children.ended():
            done[child.name] = child, time.monotonic() - child.started
        time.sleep(POLL)
    return done


def _answer(child: _Child) -> dict:
    try:
        return json.loads(child.answer.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _problem(child: _Child, said: dict, expected: dict[str, int], coverage: bool) -> str:
    """Why a file is no pass, or nothing."""
    code, name = child.process.returncode, child.name
    if not said:
        return f"it gave no result (exit code {code})"
    found = said["files"].get(name, 0)
    if not found:
        return "it has no tests"
    if not said["passed"]:
        return "tests failed"
    if said["lost"]:
        return f"{len(said['lost'])} of its {found} tests did not run: {', '.join(said['lost'])}"
    if code:
        return f"its tests passed, then it ended with exit code {code}"
    if expected and found != expected.get(name, 0):
        return f"it has {found} tests, and `discover` finds {expected.get(name, 0)}"
    if coverage and not child.data.is_file():
        return "it left no coverage data"
    return ""


def _combine(done: list[_Child]) -> str:
    """Join the files' coverage into the usual .coverage. Why that failed, or nothing."""
    words = [sys.executable, "-m", "coverage", "combine", "-q", *(str(c.data) for c in done)]
    ran = subprocess.run(
        words, capture_output=True, text=True, errors="replace", timeout=TOOL_LIMIT
    )
    return f"coverage combine: {ran.stdout}{ran.stderr}".strip() if ran.returncode else ""


def _verdict(passed: bool, counts: list[int]) -> str:
    shown = [f"{name}={count}" for name, count in zip(COUNTS, counts, strict=True) if count]
    return ("OK" if passed else "FAILED") + (f" ({', '.join(shown)})" if shown else "")


def _report(files: list[str], done: dict, coverage: bool) -> tuple[list[str], str, bool]:
    """What to say about the run, its last line, and whether it passed."""
    code = done[FINDING][0].process.returncode
    answers = {name: _answer(child) for name, (child, _) in done.items()}
    listed = answers[FINDING].get("files", {})
    expected = {name: tests for name, tests in listed.items() if tests or name in files}
    found = expected and not code
    problems = {} if found else {FINDING: f"`discover` gave no list of tests (exit code {code})"}
    totals, ran = [0] * len(COUNTS), 0
    for name in files:
        said = answers.get(name, {})
        if why := _problem(done[name][0], said, expected, coverage):
            problems[name] = why
        ran += said.get("ran", 0)
        totals = [a + b for a, b in zip(totals, said.get("counts", [0, 1, 0, 0, 0]), strict=True)]
    problems |= dict.fromkeys(
        expected.keys() - set(files), "`discover` finds it, and it did not run"
    )
    for name in problems:
        if name in done:
            log = done[name][0].log.read_text(errors="replace")  # in the tests' own encoding
            sys.stdout.write(f"===== {name}: {problems[name]}\n{log.rstrip()}\n\n")
    if coverage and not problems and (why := _combine([done[name][0] for name in files])):
        problems["coverage"] = why
    slowest = sorted(files, key=lambda name: -done[name][1])
    times = [f"{name} {done[name][1]:.0f} s" for name in slowest]
    over = [time for name, time in zip(slowest, times, strict=True) if done[name][1] > BUDGET]
    lines = [f"not OK: {name}: {why}" for name, why in problems.items()]
    lines += [f"Over the budget of {BUDGET} s for one file: {', '.join(over)}"] if over else []
    lines += [
        "Slowest: " + ", ".join(times[:3]),
        f"Tests that `discover` finds: {sum(expected.values())}, in files: {len(expected)}. "
        f"Files run: {len(files)}.",
        f"Ran {ran} tests",
    ]
    return lines, _verdict(not problems, totals), not problems


def run(jobs: int, coverage: bool) -> int:
    started = time.monotonic()
    files = test_files()
    if coverage:  # an old result must not pass for this one
        subprocess.run([sys.executable, "-m", "coverage", "erase"], check=True, timeout=TOOL_LIMIT)
    with tempfile.TemporaryDirectory(prefix="run-tests-", ignore_cleanup_errors=True) as folder:
        with _Children(Path(folder), coverage) as children:
            try:
                done = _run_all(files, jobs, children)
            except KeyboardInterrupt as stopped:
                stopped.add_note(", ".join(child.name for child in children.running))
                raise
        lines, verdict, passed = _report(files, done, coverage)
    sys.stdout.flush()
    lines[-1] += f" in {time.monotonic() - started:.3f}s"
    sys.stderr.write("\n".join([*lines, "", verdict]) + "\n")
    return 0 if passed else 1


# endregion


def _at_least_one(text: str) -> int:
    if (number := int(text)) < 1:
        raise ValueError("too few")
    return number


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    cores = os.cpu_count() or 1
    help_jobs = "files to run at once, default: one for each core, here %(default)s"
    parser.add_argument("--jobs", type=_at_least_one, default=cores, help=help_jobs)
    help_coverage = "measure coverage too, and leave the result in .coverage"
    parser.add_argument("--coverage", action="store_true", help=help_coverage)
    parser.add_argument("--child", help=argparse.SUPPRESS)
    parser.add_argument("--answer", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--runner", type=int, help=argparse.SUPPRESS)
    options = parser.parse_args(arguments)
    if not options.child:
        try:
            return run(options.jobs, options.coverage)
        except KeyboardInterrupt as stopped:
            running = "".join(getattr(stopped, "__notes__", []))
            sys.stderr.write(f"interrupted: the tests have no result. Still running: {running}\n")
            return INTERRUPTED
    if options.runner is not None:
        _end_with(options.runner, options.answer.parent)
    here = Path(__file__).resolve().parent
    sys.path[:] = [entry for entry in sys.path if Path(entry or ".").resolve() != here]
    return _run_child(options.child, options.answer)


if __name__ == "__main__":
    if "--child" not in sys.argv:  # the tests get the usual handler
        signal.signal(signal.SIGTERM, signal.default_int_handler)  # stop them, then clean up
        sys.stdout.reconfigure(errors="replace")  # a test's output must not stop the report
    sys.exit(main())
