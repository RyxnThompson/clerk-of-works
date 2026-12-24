"""The steps of the evidence command: what each one runs, and what counts as a pass.

Nothing here changes the repository. Steps that need other code beside the tests work in a
throwaway clone. The arguments, the stored results and the text are in evidence.py.
"""

import ast
import contextlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from tools.loop import evidence_runner as runner

from clerk_of_works import caught, config, gate, git

KEEP = 40  # lines of a step's output that are kept
STOP_WAIT = 20  # seconds an interrupted `clerk mutate` has to clean up
LEFT_RUNNING = "`clerk mutate` had to be killed, so its tests may still be running"
MISE = ("mise", "run")
MUTATE = ("-m", "clerk_of_works", "mutate")
CLEAR = "clerk: changed lines are well tested"
UNCOUNTED = ("tests/", "evals/")
_RAN = re.compile(r"^(?:\[[^\]]*\] )?Ran (\d+) tests? in .*$", re.MULTILINE)
_VERDICT = re.compile(r"^(?:\[[^\]]*\] )?(OK|FAILED|NO TESTS RAN)\b.*$", re.MULTILINE)
_TRIED = re.compile(r"^clerk: (\d+) selected.*$", re.MULTILINE)
_MISSED = re.compile(r"\b(\d+) (?:survived|on untested lines)")
_CAUGHT = re.compile(r"^\| (\S+) \| (\S+) \| (block|warn) \| (\d+) \|$", re.MULTILINE)


class StepFailed(Exception):
    """The step could not measure what it is for. The message says why."""


def _is_test(path: str) -> bool:
    return bool(re.fullmatch(r"tests/(.+/)?test[^/]*\.py", path))


@dataclass(frozen=True)
class Branch:
    root: Path
    commit: str
    base: str
    deadline: float = float("inf")  # on the monotonic clock

    def left(self) -> float:
        return max(1.0, self.deadline - time.monotonic())

    def changes(self) -> list[git.FileChange]:
        found = git.collect(self.root, "base", self.base)
        if unread := [change.unchecked for change in found if change.unchecked]:
            raise StepFailed(f"the branch's changes could not be read ({unread[0]})")
        return found

    def test_files(self) -> list[git.FileChange]:
        """The added and changed files that test discovery would load."""
        return [c for c in self.changes() if not c.deleted and _is_test(c.path)]

    def lost_test_files(self) -> list[str]:
        """A line for each test file that test discovery no longer finds."""
        lost = []
        for change in self.changes():
            if change.deleted and _is_test(change.path):
                lost.append(f"{change.path} was deleted.")
            elif change.old_path and _is_test(change.old_path) and not _is_test(change.path):
                lost.append(f"{change.old_path} is now {change.path}, which is not a test file.")
        return lost


@dataclass(frozen=True)
class Outcome:
    passed: bool
    command: str
    output: str
    why: str = ""  # why it failed, or why there was nothing to do
    facts: dict[str, str] = field(default_factory=dict)  # for the loop-report block
    ran_only: bool = False  # it passed, but only in that it ran: `why` says what it found


def noted(error: BaseException) -> str:
    """What was added to an exception on its way up, to end a message with."""
    return "".join(f"; {note}" for note in getattr(error, "__notes__", []))


def kept(text: str, most: int = KEEP) -> str:
    lines = text.strip().splitlines()
    cut = [f"(the last {most} of {len(lines)} lines)"] if len(lines) > most else []
    return "\n".join(cut + lines[-most:])


def _shell(words: Sequence[str]) -> str:
    return subprocess.list2cmdline(words) if sys.platform == "win32" else shlex.join(words)


def _environment() -> dict[str, str]:
    env = git.without_hook_variables(os.environ)
    env.pop("PYTHONPATH", None)  # the branch's code, not the caller's
    return env


def _child(words: Sequence[str], cwd: Path, env: dict[str, str], limit: float):
    return gate.run_in_group(f"{_shell(words)} <{os.devnull}", cwd, env, limit)


# region Steps that run a command as it is


def _shown(verdict: re.Match) -> str:
    """A test run's last line, without any words the code under test added to it."""
    count = r"(?:failures|errors|skipped|expected failures|unexpected successes)=\d+"
    counts = re.compile(rf" \({count}(?:, {count})*\)").match(verdict.string, verdict.end(1))
    return verdict[1] + (counts[0] if counts else "")


def _task(name: str, most: int = KEEP) -> Callable[[Branch], Outcome]:
    """A mise task. ``most`` is how many lines are worth keeping when it passes."""

    def step(branch: Branch) -> Outcome:
        done = _child((*MISE, name), branch.root, _environment(), branch.left())
        why = f"exit code {done.returncode}" if done.returncode else ""
        output = kept(f"{done.stdout.rstrip()}\n{done.stderr}", KEEP if why else most)
        return Outcome(not done.returncode, f"mise run {name}", output, why)

    return step


@contextlib.contextmanager
def _put_back(*paths: Path) -> Iterator[None]:
    """Leave files that a command rewrites as they were."""
    before = {path: path.read_bytes() if path.is_file() else None for path in paths}
    try:
        yield
    finally:
        for path, data in before.items():
            if data is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(data)


def coverage(branch: Branch) -> Outcome:
    """The whole suite under coverage, so this is the test result as well."""
    root, command = branch.root, "mise run coverage"
    with _put_back(root / ".coverage", root / "coverage.xml"):
        done = _child((*MISE, "coverage"), root, _environment(), branch.left())
    ran = list(_RAN.finditer(done.stderr))
    verdict = _VERDICT.search(done.stderr, ran[-1].end()) if ran else None
    if not verdict or not int(ran[-1][1]):
        why = "it never said how many tests ran" if not verdict else "no tests ran"
        output = kept(f"{done.stdout.rstrip()}\n{done.stderr}")
        return Outcome(False, command, output, why, {"test": "fail"})
    facts = {"test": "pass" if verdict[1] == "OK" else "fail"}
    if done.returncode or facts["test"] == "fail":
        why = f"exit code {done.returncode}, tests: {_shown(verdict)}"
        return Outcome(False, command, kept(f"{done.stdout.rstrip()}\n{done.stderr}"), why, facts)
    # The tests print lines of their own first; a warning may be on any line, so then keep all.
    said = CLEAR if done.stdout.rstrip().endswith(CLEAR) else done.stdout
    return Outcome(True, command, kept(f"{ran[-1][0]}\n{_shown(verdict)}\n{said}"), "", facts)


# endregion
# region Steps in a throwaway clone


@contextlib.contextmanager
def _clone(branch: Branch, commit: str) -> Iterator[tuple[Path, dict[str, str]]]:
    """A clone at ``commit`` in a temporary folder, and an environment that imports its code."""
    with tempfile.TemporaryDirectory(prefix="evidence-", ignore_cleanup_errors=True) as folder:
        copy, scratch = Path(folder).resolve() / "copy", Path(folder).resolve() / "tmp"
        scratch.mkdir()
        git.run(branch.root, "clone", "-q", "--shared", "--no-checkout", ".", str(copy))
        git.run(copy, "checkout", "-q", "--detach", commit)
        env = _environment()
        env["PYTHONPATH"] = os.pathsep.join([str(copy / "src"), str(copy)])
        env.update(dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(scratch)))
        env["PATH"] = os.pathsep.join([str(Path(_python(branch.root)).parent), env["PATH"]])
        yield copy, env


def _python(root: Path) -> str:
    """The project's own Python, which has the development tools some tests need."""
    inside = Path("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    own = root / ".venv" / inside
    return str(own if own.is_file() else sys.executable)


def _tests_in(root: Path, commit: str, path: str) -> list[tuple[str, str]]:
    """(class, method) for each test written in a file, in order."""
    try:
        tree = ast.parse(git.run(root, "show", f"{commit}:{path}").removeprefix("\ufeff"))
    except (SyntaxError, ValueError) as error:
        raise StepFailed(f"{path} at {commit} cannot be parsed: {error}") from None
    found = [
        (kind.name, item.name)
        for kind in _inside(tree.body, ast.ClassDef)
        for item in _inside(kind.body, (ast.FunctionDef, ast.AsyncFunctionDef))
        if item.name.startswith("test")
    ]
    return list(dict.fromkeys(found))


def _inside(body: list, kinds) -> Iterator:
    """The definitions in a body, those under an ``if``, ``try`` or ``with`` included."""
    for node in body:
        if isinstance(node, kinds):
            yield node
        elif isinstance(node, (ast.If, ast.Try, ast.With)):
            for name in ("body", "orelse", "finalbody"):
                yield from _inside(getattr(node, name, []), kinds)
            for handler in getattr(node, "handlers", []):
                yield from _inside(handler.body, kinds)


def _new_tests(branch: Branch, files: list[git.FileChange]) -> tuple[list[list[str]], list[str]]:
    """Each new test as [module, class, method], and a line for each file that moved."""
    tests, moved = [], []
    there = set(git.run(branch.root, "ls-tree", "-r", "-z", "--name-only", branch.base).split("\0"))
    for change in files:
        old = _tests_in(branch.root, branch.base, change.path) if change.path in there else []
        module = change.path.removesuffix(".py").replace("/", ".")
        for test in _tests_in(branch.root, branch.commit, change.path):
            if test not in old:
                tests.append([module, *test])
        if change.old_path:
            moved.append(f"{change.path} was {change.old_path}: all its tests count as new.")
    return tests, moved


def base(branch: Branch) -> Outcome:
    """The new tests, run on the merge base's code."""
    command = "the new tests, with the merge base's copy of everything outside tests/"
    files = branch.test_files()
    tests, moved = _new_tests(branch, files)
    moved += branch.lost_test_files()
    if not tests:
        why = "nothing to do, because the changed test files hold no new test"
        why = why if files else "nothing to do, because no test file added or changed"
        return Outcome(True, command, "\n".join(moved), why, {"fails-on-main": _split(0, 0)})
    with _clone(branch, branch.base) as (copy, env):
        git.run(copy, "rm", "-r", "-q", "--ignore-unmatch", "--", "tests")
        git.run(copy, "checkout", branch.commit, "--", "tests")
        question, answer = copy.parent / "tests.json", copy.parent / "answer.json"
        question.write_text(json.dumps(tests), encoding="utf-8")
        words = (_python(branch.root), "-P", runner.__file__, str(question), str(answer))
        done = _child(words, copy, env, branch.left())
        if done.returncode or not answer.is_file():
            why = f"the run ended early, with exit code {done.returncode}"
            return Outcome(False, command, kept(f"{done.stdout}\n{done.stderr}"), why)
        said = json.loads(answer.read_text(encoding="utf-8"))
        if not Path(said["clerk"] or ".").resolve().is_relative_to(copy):
            raise StepFailed(f"clerk_of_works was imported from {said['clerk']}, not from the copy")
    return _counted(command, tests, said, [*moved, _about(files)])


def _about(files: list[git.FileChange]) -> str:
    return (
        f"Changed test files: {len(files)}. Edited and inherited tests are not counted, nor are "
        "tests made while the file runs or test classes inside a function or another class."
    )


def _split(failing: int, not_loaded: int) -> str:
    """The block's `fails-on-main`: the total and its two parts."""
    total = failing + not_loaded
    return f"{total} ({failing} fail there, {not_loaded} cannot be loaded there)"


def _counted(command: str, tests: list[list[str]], said: dict, notes: list[str]) -> Outcome:
    named: dict[str, list[str]] = {group: [] for group in runner.GROUPS}
    for test, (group, why) in zip(tests, said["outcomes"], strict=True):
        named[group].append(".".join(test) + (f" ({why})" if why else ""))
    counts = [len(names) for names in named.values()]
    if sum(counts) != len(tests):
        raise StepFailed(f"the counts {counts} do not add up to {len(tests)} new tests")
    failing = len(named[runner.FAILS]) + len(named[runner.NOT_LOADED])
    lines = [
        f"New tests: {len(tests)} = "
        + " + ".join(f"{len(names)} {group}" for group, names in named.items()),
        f"Fail on the base: {failing} ({len(named[runner.FAILS])} fail there and "
        f"{len(named[runner.NOT_LOADED])} cannot be loaded there)",
    ]
    if not failing:
        lines.append("None fails on the base. The standing instructions ask for at least one.")
    for group in (runner.PASSES, runner.OTHER):
        lines += [f"{group}: {name}" for name in named[group]]
    lines += [f"{module} cannot be loaded there: {why}" for module, why in said["broken"].items()]
    split = _split(len(named[runner.FAILS]), len(named[runner.NOT_LOADED]))
    return Outcome(True, command, "\n".join(lines + notes), "", {"fails-on-main": split})


def _with_test_command(text: str, command: str) -> str:
    """A Clerk config with this mutation test command, and nothing else changed."""
    settings = tomllib.loads(text)
    wanted = settings | {"mutation": settings.get("mutation", {}) | {"test_command": command}}
    line = f"test_command = {json.dumps(command, ensure_ascii=False)}"
    if "mutation" in settings:
        text = re.sub(r"(?m)^\s*test_command\s*=.*$", "", text)
        text = re.sub(r"(?m)^\[mutation\].*$", lambda header: f"{header[0]}\n{line}", text)
    else:
        text = f"{text}\n[mutation]\n{line}\n"
    with contextlib.suppress(tomllib.TOMLDecodeError):
        if tomllib.loads(text) == wanted:
            return text
    raise StepFailed("the mutation test command could not be set in .clerk/config.toml")


def mutation(branch: Branch) -> Outcome:
    """`clerk mutate` on the changed lines, with only the changed test files to notice."""
    command, python = f"clerk mutate --base {branch.base}", _python(branch.root)
    modules = [change.path.removesuffix(".py").replace("/", ".") for change in branch.test_files()]
    tests = (python, "-m", "unittest", "--failfast", *modules)
    if not modules:  # no test command: it fails, unless there is nothing to mutate either
        tests = (python, "-c", "raise SystemExit(1)")
    with _clone(branch, branch.commit) as (copy, env):
        file = copy / ".clerk" / "config.toml"
        file.parent.mkdir(exist_ok=True)
        text = file.read_text(encoding="utf-8") if file.is_file() else ""
        file.write_text(_with_test_command(text, _shell(tests)), encoding="utf-8")
        limit = config.load(copy).section("mutation")["max_mutants"]
        done = _interruptible((python, *MUTATE, "--base", branch.base), copy, env, branch.left())
    if "clerk: nothing to mutate in the changed code" in done.stdout.splitlines():
        why = "nothing to do, because no changed line holds anything `clerk mutate` can change"
        return Outcome(True, command, "", why)
    tried = _TRIED.search(done.stdout)
    if not tried:
        why = "no result from clerk mutate, or its tests failed before any change"
        why = why if modules else "no test command: the branch changes code but no test file"
        return Outcome(False, command, kept(f"{done.stdout}\n{done.stderr}"), why)
    head = "Not noticed by the changed test files; other tests may notice:\n"
    head = "" if "clerk: every mutant was caught" in done.stdout.splitlines() else head
    foot = f"Tried: {tried[1]}. The limit is {limit}. Test files used: {len(modules)}."
    missed = sum(int(count) for count in _MISSED.findall(tried[0]))
    why = f"{missed} of {tried[1]} not noticed"
    return Outcome(True, command, f"{head}{done.stdout.strip()}\n{foot}", why, ran_only=True)


def _interruptible(words: Sequence[str], cwd: Path, env: dict[str, str], limit: float):
    """Like _child, but interrupts first: `clerk mutate` starts tests in a group of their own,
    which only it can stop. Windows stops the whole tree instead, whatever its groups."""
    if sys.platform == "win32":
        return _child(words, cwd, env, limit)
    pipes = dict(stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    process = subprocess.Popen(
        words, cwd=cwd, env=env, encoding="utf-8", errors="replace", start_new_session=True, **pipes
    )
    try:
        out, err = process.communicate(timeout=limit)
    except BaseException as stopped:
        process.send_signal(signal.SIGINT)
        try:
            process.communicate(timeout=STOP_WAIT)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            for pipe in (process.stdout, process.stderr):
                pipe.close()  # not read to the end: what still runs may hold them open
            stopped.add_note(LEFT_RUNNING)
        raise
    return subprocess.CompletedProcess(words, process.returncode, out, err)


# endregion
# region Steps that only count


def size(branch: Branch) -> Outcome:
    """Added and removed lines in source and docs. A file deleted whole is not counted."""
    ours = [change for change in branch.changes() if not change.path.startswith(UNCOUNTED)]
    files = [change for change in ours if not change.deleted]
    added = sum(len(change.added) for change in files)
    removed = sum(len(change.removed) for change in files)
    output = (
        f"{added} added + {removed} removed = {added + removed} lines in {len(files)} files. "
        f"Not counted: tests/, evals/ and {len(ours) - len(files)} files deleted whole."
    )
    return Outcome(True, "lines changed since the merge base, from git", output)


def catches(branch: Branch) -> Outcome:
    """What Clerk caught here, and what the commits' own Clerk-Caught lines say."""
    said = caught.summary(branch.root, branch.base)
    rows = [f"{row[1]}/{row[2]}/{row[3]}={row[4]}" for row in _CAUGHT.finditer(said)]
    log = git.run(branch.root, "log", f"{branch.base}..{branch.commit}", "--format=%B")
    lines = [line for line in log.splitlines() if line.lower().startswith("clerk-caught")]
    output = "\n".join([said, "", "Clerk-Caught lines in the commits:", *(lines or ["none"])])
    facts = {"catches": ", ".join(rows) or "none"}
    return Outcome(True, f"clerk caught --since {branch.base}", output, "", facts)


# endregion

STEPS: dict[str, Callable[[Branch], Outcome]] = {
    "lint": _task("lint"),
    "check-branch": _task("check:branch"),
    "evals": _task("evals", 6),
    "coverage": coverage,
    "base": base,
    "mutation": mutation,
    "size": size,
    "catches": catches,
}

SHORT = 540  # ends before a call in the foreground does, which may last 600
LIMITS: dict[str, int] = {  # seconds, unless --limit says otherwise
    "lint": SHORT,
    "check-branch": SHORT,
    "evals": SHORT,
    "coverage": 1500,  # the whole suite: up to 779 one file at a time, and it grows
    "base": SHORT,  # only the new tests
    "mutation": 5400,  # the changed test files, once for each of 10 mutants and once before
    "size": SHORT,
    "catches": SHORT,
}
