"""The first process in the place where one program of a build runs (see `judge_run`). It starts the
program, and says on `line`, which the judge reads, that it did and by what signal it ended."""

import ctypes
import os
import select
import shutil
import signal
import socket
import sys
import threading
from pathlib import Path


def end_with_the_judge(line: int) -> None:
    """Once the other end of `line` is closed the judge has gone, and everything here ends."""
    waits = select.poll()
    waits.register(line, 0)
    waits.poll()
    os._exit(1)


def main(said: str, *words: str) -> int:
    # As it was given: Python adds a variable of its own where none sets the language.
    given = os.fsdecode(Path("/proc/self/environ").read_bytes()).split("\0")[:-1]
    # The program runs as the same user: without this it could hold this process still. After it,
    # only root can read the file above.
    ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE
    folder = os.open(said, os.O_PATH)
    with socket.socket(socket.AF_UNIX) as joined:
        joined.connect(f"/proc/self/fd/{folder}/status")
        line = joined.detach()
    os.close(folder)
    # Said before the program runs, so the program cannot be first with an answer of its own.
    os.write(line, b"started\n" if shutil.which(words[0]) else b"it is hidden there\n")
    env = dict(variable.split("=", 1) for variable in given)
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    if not (program := os.fork()):
        try:
            for number in (signal.SIGPIPE, signal.SIGXFSZ):  # as `subprocess` puts them back
                signal.signal(number, signal.SIG_DFL)
            os.execvpe(words[0], words, env)
        finally:
            os._exit(127)
    threading.Thread(target=end_with_the_judge, args=(line,), daemon=True).start()
    while (ended := os.wait())[0] != program:
        pass
    code = os.waitstatus_to_exitcode(ended[1])
    if code < 0:  # the first process cannot end by a signal of its own
        os.write(line, f"signal {-code}\n".encode())
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    os._exit(main(*sys.argv[1:]))
