"""One Python that stays ready for a test file and answers its pretend `gh`.

A test file holds the code of its own stand-in, and used to start a new Python for every call to
it. Here one Python imports that file once and forks for each call. The fork runs the same code
with that call's arguments, input, output and errors, so no change in memory reaches another call.

`gh` itself is a small `sh` script. It leaves its arguments in a file of its own, writes its name
to the pipe `calls`, and waits. It holds the pipe `<name>.life` open all the while, so the fork
sees it end, however it ends. The ready Python sees the test process end in the same way.

It runs on Linux and Mac. On Windows this file can only be imported.
"""

import atexit
import contextlib
import importlib
import os
import select
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BROKEN = 70  # the exit code of a call that got no answer
POLL = 0.05  # seconds between two looks at whether the ready Python still runs
STOP_WAIT = 10  # seconds it has to clean up when the test process ends
# The files of one call. Its name is free again when the last of them is gone.
LEFT = (".ask", ".in", ".out", ".err", ".done", ".life")

# It works with nothing on the path, and never needs `rm`: the fork cleans up. A name can still
# be taken by files of a killed call whose process number came round again: then it adds an x.
# The last two `cat` let go of its life (9), or one that nobody reads would outlive the script's.
SCRIPT = """#!/bin/sh
broken() {{ echo "gh stand-in: its Python gave no answer" >&2; exit {broken}; }}
call={folder}/$$
until {mkfifo} "$call.life" "$call.done" 2>/dev/null; do
  [ -p {folder}/calls ] || broken
  case $call in *xxx) broken ;; esac
  call=${{call}}x
done
exec 9<>"$call.life"
for word; do
  if [ "$word" = --input ]; then {cat} >"$call.in" || broken; break; fi
done
printf '%s\\0' {code} "$@" >"$call.ask" || broken
printf '%s\\n' "${{call##*/}}" >{folder}/calls || broken
read -r code <"$call.done" || broken
{cat} "$call.out" 9>&- || broken
{cat} "$call.err" >&2 9>&- || broken
exit "$code"
"""
WRITE = 'printf %s "$1" >"$2"'


# region In the test process


class Ready:
    """The Python that stays ready for one test file, as the test process sees it."""

    def __init__(self, file: Path) -> None:
        self.file, self.errors = file, ""
        self.folder = Path(tempfile.mkdtemp(prefix="warm-gh-"))
        os.mkfifo(self.folder / "calls")
        # Nobody else has this end of the pipe, so it closes when this process ends or is killed.
        theirs, self.ours = os.pipe()
        self.lock = threading.Lock()
        # UTF-8, as the tools' own calls had it: they pass on no locale.
        words = [sys.executable, "-I", "-S", "-X", "utf8", str(Path(__file__).resolve())]
        with (self.folder / "errors").open("wb") as errors:
            self.process = subprocess.Popen(
                [*words, str(self.folder), str(theirs), str(file)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=errors,
                pass_fds=(theirs,),
                start_new_session=True,
            )
        os.close(theirs)
        atexit.register(self.end)
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self) -> None:
        """If it ends too early, no call may wait for it."""
        while self.process.poll() is None:
            time.sleep(POLL)
        self._clear()

    def _clear(self) -> None:
        with self.lock, contextlib.suppress(FileNotFoundError):
            self.errors = (self.folder / "errors").read_text(encoding="utf-8", errors="replace")
            let_go(self.folder)

    def check(self) -> None:
        """A test that expects a failed read must not pass because nothing answers."""
        if self.process.poll() is not None:
            self._clear()
            code = self.process.returncode
            raise RuntimeError(
                f"the Python that answers `gh` for {self.file.name} has ended "
                f"(exit code {code}): {self.errors}"
            )

    def end(self) -> None:
        atexit.unregister(self.end)
        os.close(self.ours)
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.process.wait(STOP_WAIT)
            self._clear()  # it may have ended before it could clean up

    def write(self, place: Path, code: str) -> None:
        self.check()
        words = {name: shlex.quote(_program(name)) for name in ("mkfifo", "cat")}
        folder = shlex.quote(str(self.folder))
        text = SCRIPT.format(folder=folder, code=shlex.quote(code), broken=BROKEN, **words)
        # By another process: a program that another thread starts just then would hold a file
        # that this one has open, and a script that is open for writing cannot be run.
        subprocess.run(["/bin/sh", "-c", WRITE, "sh", text, str(place)], check=True)


_ready: dict[Path, Ready] = {}
_starting = threading.Lock()


def write(place: Path, file: str, code: str) -> str:
    """Write a `gh` that runs this code for each call, and give the code back. In the code, `it`
    is the test file and `sys.argv[1:]` are the call's arguments."""
    path = Path(file).resolve()
    with _starting:  # several threads may make their first world at once
        if path not in _ready:
            _ready[path] = Ready(path)
        # The next world would notice that it has ended: this is for the last one of each module.
        unittest.addModuleCleanup(_ready[path].check)
    _ready[path].write(place, code)
    return code


def _program(name: str) -> str:
    """Its full path: the system's own first, whatever a session put before it."""
    found = shutil.which(name, path=os.defpath) or shutil.which(name)
    if not found:
        raise RuntimeError(f"the stand-in for `gh` needs {name}")
    return found


# endregion
# region On either side


def let_go(folder: Path) -> None:
    """Remove the folder, and end the wait of every call that still waits in it."""
    over = folder.with_name(f"{folder.name}-over")
    folder.rename(over)  # from here on, a call that looks for a file finds none, and fails
    held = [os.open(path, os.O_RDWR) for path in over.iterdir() if path.is_fifo()]
    time.sleep(POLL)  # one that was about to wait finds the pipe open too
    for pipe in held:
        os.close(pipe)
    shutil.rmtree(over, ignore_errors=True)


# endregion
# region In the ready Python


def _serve(folder: Path, runner: int, file: Path) -> None:
    """Fork for each call, until the test process is gone. No threads here: it forks."""
    sys.path[:0] = [str(file.parent), str(ROOT), str(ROOT / "src")]
    try:
        it = importlib.import_module(file.stem)
    except BaseException:
        if select.select([runner], [], [], 0)[0]:  # nobody is left to do it
            let_go(folder)
        raise
    signal.signal(signal.SIGCHLD, signal.SIG_IGN)  # nobody waits for the forks
    calls = os.open(folder / "calls", os.O_RDWR)  # so that it stays open between calls
    ends = os.pipe()  # nobody else keeps the second end, so the forks see this process end
    while True:
        readable, _, _ = select.select([calls, runner], [], [])
        if runner in readable:  # nothing is ever written there: it has closed
            let_go(folder)
            os.killpg(0, signal.SIGKILL)
        for name in os.read(calls, 1 << 20).decode().split():  # all of them, so none is cut
            _fork(folder / name, it, ends)


def _fork(call: Path, it: object, ends: tuple[int, int]) -> None:
    # Opened before the fork: if that ends without an answer, the script's wait ends too.
    done = os.open(f"{call}.done", os.O_RDWR)
    life = os.open(f"{call}.life", os.O_RDONLY | os.O_NONBLOCK)
    if not os.fork():
        try:
            os.close(ends[1])
            _answer(call, it, done, (life, ends[0]))
        finally:
            os._exit(1)
    os.close(done)
    os.close(life)


def _answer(call: Path, it: object, done: int, lives: tuple[int, int]) -> None:
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    with contextlib.suppress(BlockingIOError):  # it would wait, so the script is still there
        os.read(lives[0], 1)
        _end_call(call)  # the script ended before its turn came
    watch = threading.Thread(target=_watch_call, args=(call, lives), daemon=True)
    watch.start()
    code, *words = Path(f"{call}.ask").read_bytes().split(b"\0")[:-1]
    given = Path(f"{call}.in")
    for number, path, how in (
        (0, given if given.exists() else os.devnull, os.O_RDONLY),
        (1, f"{call}.out", os.O_WRONLY | os.O_CREAT),
        (2, f"{call}.err", os.O_WRONLY | os.O_CREAT),
    ):
        os.dup2(os.open(path, how, 0o600), number)
    sys.argv = ["-c", *map(os.fsdecode, words)]
    ended = _run(os.fsdecode(code), it)
    sys.stdout.flush()
    sys.stderr.flush()
    os.write(done, f"{ended & 0xFF}\n".encode())
    watch.join()  # the script still has to read what was said


def _watch_call(call: Path, lives: tuple[int, int]) -> None:
    """Once the script or the ready Python is gone, however it ended, the call ends too."""
    select.select(lives, [], [])  # nothing is ever written: one of them has closed
    _end_call(call)


def _end_call(call: Path) -> None:
    """End this fork, and leave no file."""
    for kind in LEFT:
        with contextlib.suppress(OSError):
            os.unlink(f"{call}{kind}")
    os._exit(0)


def _run(code: str, it: object) -> int:
    """Run the code as `python -c` does, and give its exit code."""
    try:
        exec(code, {"__name__": "__main__", "sys": sys, "it": it})
    except SystemExit as end:
        if isinstance(end.code, int | None):
            return end.code or 0
        print(end.code, file=sys.stderr)
        return 1
    except BaseException:
        traceback.print_exc()
        return 1
    return 0


# endregion

if __name__ == "__main__":
    _serve(Path(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3]))
