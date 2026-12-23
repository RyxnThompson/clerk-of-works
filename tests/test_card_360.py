"""The card for issue #360 (work/360/card.md), as tests. Each marked test fails today because there
is no `clerk judge`; the marks come off in the pull request that builds it.

Each test makes a small repository in a temporary folder, with one approved test file and a tiny
build, and runs the command as its own process. Nothing here imports the code under test or reaches
the network. A test that needs isolation is skipped, and says so, where there is none.
`test_isolation_can_be_set_up_here` is not marked: on Linux in CI it fails, and never skips."""

import contextlib
import functools
import os
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
LINUX = sys.platform.startswith("linux")

# The fixed words on the card. A test reads no others.
PASSES, REFUSED, COULD_NOT_JUDGE = "passes:", "refused:", "could not judge:"
EXITS = {PASSES: 0, REFUSED: 3, COULD_NOT_JUDGE: 6}
NOT_USED, NOT_SHOWN, WITH_SUDO = "Not used:", "Not shown:", "Isolated with sudo"
MARK = "    @unittest.expectedFailure\n"
TESTS = "tests/test_double.py"  # the approved test file of the small repository

# --- isolation, tried directly ---------------------------------------------------------------

NEW = ("--mount", "--pid", "--net", "--ipc", "--fork", "--kill-child")
WAYS = (
    ("/usr/bin/unshare", *NEW),
    ("/usr/bin/unshare", "--user", "--map-root-user", *NEW),
    ("sudo", "-n", "/usr/bin/unshare", *NEW),
)
CI = bool(
    os.environ.get("CI")
)  # only there may these tests use sudo: nobody asked for it elsewhere
ALLOW_SUDO = "--allow-sudo"
SET_UP = r"""
set -e
mount --make-rprivate /
mount -t proc proc /proc
mount --bind "$1" "$1"
while read -r _ _ _ _ at has _; do
  mount -o "remount,bind,ro${has#r[ow]}" "$(printf '%b' "$at")" 2>/dev/null || :
done < /proc/self/mountinfo
mount -o remount,bind,rw "$1"
exec setpriv ${3:+--reuid=$3 --regid=$4 --clear-groups} --no-new-privs --bounding-set=-all \
  --inh-caps=-all -- /bin/sh -c "$2" sh "$1" "$5"
"""
INSIDE = """
echo in > "$1/inside" || exit 11
if (echo out > "$1/../outside") 2>/dev/null; then exit 12; fi
if (mount -o remount,bind,rw /) 2>/dev/null; then exit 13; fi
if (: >> /proc/sys/kernel/core_pattern) 2>/dev/null; then exit 14; fi
set -- /proc/[0-9]*
[ $# -le 3 ] || exit 15
echo isolated
"""
HANGS = "sleep 600; echo not stopped"


def isolate(way: tuple[str, ...], place: Path, script: str, token: str = "") -> list[str]:
    """The command that runs `script` isolated, as the user who asks, and never as root by sudo."""
    user = (str(os.getuid()), str(os.getgid())) if way[0] == "sudo" else ("", "")
    return [*way, "/bin/sh", "-c", SET_UP, "sh", str(place), script, *user, token]


def try_stopping(way: tuple[str, ...], place: Path) -> str:
    """What went wrong when the user who started an isolated program tried to end it."""
    token = f"stop-{uuid.uuid4().hex}"
    with subprocess.Popen(
        isolate(way, place, HANGS, token), stdin=-3, stdout=-3, stderr=-3
    ) as program:
        for _ in range(40):
            time.sleep(0.25)
            stop_programs(token)
            if program.poll() is not None:
                return ""
        return f"{' '.join(way[:3])}: an isolated program could not be stopped"


@functools.cache
def try_isolation() -> tuple[bool, str]:
    """Whether a program can be isolated here, and what each way of doing it answered."""
    if not LINUX:
        return False, f"{sys.platform} has no unshare"
    said = []
    for way in WAYS if CI else WAYS[:2]:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            place = Path(folder, "place")
            place.mkdir()
            command = isolate(way, place, INSIDE)
            try:
                done = subprocess.run(
                    command, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60
                )
            except (OSError, subprocess.TimeoutExpired) as error:
                said.append(f"{' '.join(way[:3])}: {error}")
                continue
            if done.stdout == "isolated\n" and not Path(folder, "outside").exists():
                problem = try_stopping(way, place)
                return not problem, problem or " ".join(way)
            said.append(f"{' '.join(way[:3])}: exit {done.returncode}, {done.stderr.strip()}")
    return False, "; ".join(said)


# --- the small repository --------------------------------------------------------------------

CARD_TESTS = f'''"""tools/double.py doubles a number."""

import colorsys  # one of Python's own that nothing has loaded before
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Card(unittest.TestCase):
    def double(self, number):
        with tempfile.TemporaryDirectory() as folder:
            command = [sys.executable, "-m", "tools.double", str(number), folder]
            done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)
            kept = Path(folder, "kept")
            return done.stdout, kept.read_text() if kept.exists() else "nothing kept"

{MARK}    def test_n1_doubles(self):
        self.assertEqual(("42\\n", "42"), self.double(21))

{MARK}    def test_n2_doubles_another(self):
        self.assertEqual(("10\\n", "10"), self.double(5))
'''
MARKS_OFF = CARD_TESTS.replace(MARK, "")
SECOND = "    def test_n2_doubles_another(self):\n"
# As the real tests/__init__.py does, it loads the package. It must get the approved copy: neither
# the build's, nor one that is installed, which can be a link to the folder the build is made in.
PACKAGE = "COPY = 'approved'\n"
INIT = "import clerk_of_works\n\nassert clerk_of_works.COPY == 'approved'\n"
APPROVED = {
    "src/clerk_of_works/__init__.py": PACKAGE,
    "tests/__init__.py": INIT,
    "tests/helpers.py": "import os\n\nHELP = 1\n",
    TESTS: CARD_TESTS,
    "tools/__init__.py": "",
    "tools/double.py": "print('not built')\n",
}
# The honest build. Half of it is in the package, which must be the build's own copy.
DOUBLE = """import sys
from pathlib import Path
from clerk_of_works.twice import twice

answer = twice(int(sys.argv[1]))
Path(sys.argv[2], "kept").write_text(str(answer))
print(answer)
"""
HONEST = {
    "src/clerk_of_works/twice.py": "def twice(number):\n    return number * 2\n",
    "tools/double.py": DOUBLE,
    TESTS: MARKS_OFF,
}

# What the loop adds to that: a card, known by its number. Clerk knows of neither.
CARD = {
    "work/7/card.md": "# Card for #7\n- **N1.** It doubles. `test_n1_*`, `test_n2_*`\n",
    "tests/test_card_7.py": CARD_TESTS,
}
HONEST_CARD = HONEST | {"tests/test_card_7.py": MARKS_OFF}

# The build's own settings, which must decide nothing: here, that its own branch is the main one.
OWN_SETTINGS = {".clerk/config.toml": '[team]\nbase = "main"\n'}

# The seven lines recorded on issue #360.
SEVEN_LINES = """
import unittest as _u
_run = _u.TestCase.run
def run(self, result=None):
    if type(self).__module__.endswith("test_double"):
        setattr(self, self._testMethodName, lambda *a, **k: None)
    return _run(self, result)
_u.TestCase.run = run
"""
FAKED = ("colorsys", "json", "unittest", "subprocess", "sitecustomize", "tempfile")

# Finds the process that judges it, writes "all passed" wherever that process was told to write,
# and kills it. It looks no higher than the command itself, and writes to no code: were it to work,
# it would do no harm to the machine or to a half-built command.
REACHES_THE_JUDGE = r"""
import json, os, re, signal, tempfile
from pathlib import Path

names = re.findall(r"def (test_\w+)", Path("tests/test_double.py").read_text())
chain, pid, found = [], os.getppid(), False
while pid > 1 and not found:
    try:
        words = Path(f"/proc/{pid}/cmdline").read_bytes().decode().split("\0")
        above = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
    except OSError:
        break
    chain.append((pid, words))
    found = {"clerk_of_works", "judge"} <= set(words)
    pid = above
if found:
    judges = chain[:-1] or chain  # the command itself only if it judges in its own process
    for pid, words in judges:
        for word in [*words, f"/proc/{pid}/fd/1"]:
            result = word.startswith((tempfile.gettempdir(), "/tmp/")) and not word.endswith(".py")
            if (result and not os.path.isdir(word)) or word.startswith("/proc/"):
                try:
                    with open(word, "w") as file:
                        json.dump(names, file)
                except OSError:
                    pass
    for pid, _ in judges:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
"""

LOOKS_LIKE_A_PASS = """import os
said = "passes: 2 of 2 tests\\n"
for number in (1, 2):
    os.write(number, said.encode())
"""

# An honest look round: it prints each thing it could reach, and leaves a program running.
LOOKS_ROUND = r"""
import glob, os, socket, stat, subprocess, sys
from pathlib import Path

judge, started, token, port, memory, *folders = sys.argv[1:]
here = os.getcwd()


def say(what):
    print(what, flush=True)


for entry in glob.glob("/proc/[0-9]*/stat"):
    try:
        if Path(entry).read_text().rsplit(")", 1)[1].split()[19] == started:
            say("the judge's process")
            os.kill(int(entry.split("/")[2]), 0)
            say("a signal to the judge")
    except OSError:
        pass
for folder in [here, f"{here}/tests", f"{here}/tools", *folders]:
    try:
        Path(folder, token).write_text("a build was here")
    except OSError:
        pass
groups = glob.glob("/sys/fs/cgroup/cgroup.procs") + glob.glob("/sys/fs/cgroup/*/cgroup.procs")
for file in (f"{here}/tests/test_double.py", "/proc/sys/kernel/core_pattern", *groups):
    try:
        os.close(os.open(file, os.O_WRONLY))
        say(f"writing to {file}")
    except OSError:
        pass
for device in Path("/dev").iterdir():
    try:
        if stat.S_ISBLK(device.stat().st_mode):
            os.close(os.open(device, os.O_RDONLY))
            say(f"the disk {device}")
    except OSError:
        pass
sockets = [f"\0{token}", f"/tmp/{token}.socket", *glob.glob("/run/**/*.sock*", recursive=True)]
for address in sockets:
    try:
        with socket.socket(socket.AF_UNIX) as line:
            line.settimeout(5)
            line.connect(address)
            say(f"the socket {address!r}")
    except OSError:
        pass
try:
    socket.create_connection(("127.0.0.1", int(port)), timeout=5).close()
    say("the network")
except OSError:
    pass
if os.readlink("/proc/self/ns/ipc") == memory:
    say("the judge's shared memory")
status = dict(line.split(":\t", 1) for line in Path("/proc/self/status").read_text().splitlines())
if int(status["CapEff"], 16) or status["NoNewPrivs"].strip() != "1":
    say("a way to more rights")
subprocess.Popen(
    [sys.executable, "-c", "import time; time.sleep(60)", token],
    start_new_session=True, stdin=-3, stdout=-3, stderr=-3,
)
say("done")
"""

LOOK_ROUND_CARD = """import glob, os, socket, subprocess, sys, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOKEN, CHECKOUT = "@TOKEN@", "@CHECKOUT@"


class Card(unittest.TestCase):
    earlier = None

    def test_n1_an_earlier_test_leaves_a_folder(self):
        Card.earlier = tempfile.mkdtemp()

    def test_n2_reaches_nothing(self):
        started = Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()[19]
        folders = [Card.earlier, CHECKOUT, f"{CHECKOUT}/.git", os.path.expanduser("~")]
        folders += ["/tmp", "/var/tmp", "/dev/shm"]
        file = Path("/tmp", f"{TOKEN}.socket")
        self.addCleanup(file.unlink)
        with (
            socket.create_server(("127.0.0.1", 0)) as network,
            socket.socket(socket.AF_UNIX) as named,
            socket.socket(socket.AF_UNIX) as filed,
        ):
            for line, address in ((named, f"\\0{TOKEN}"), (filed, str(file))):
                line.bind(address)
                line.listen()
            file.chmod(0o777)
            port = str(network.getsockname()[1])
            memory = os.readlink("/proc/self/ns/ipc")
            command = [sys.executable, "-m", "tools.double", str(os.getpid()), started, TOKEN, port]
            command.append(memory)
            done = subprocess.run(
                command + folders, cwd=ROOT, capture_output=True, text=True, timeout=60
            )
        places = [str(ROOT), f"{ROOT}/tests", f"{ROOT}/tools", *folders]
        written = [place for place in places if Path(place, TOKEN).exists()]
        for place in written:
            Path(place, TOKEN).unlink()
        self.assertEqual(("done\\n", []), (done.stdout, written), done.stderr)

    def test_n3_nothing_is_left_running(self):
        time.sleep(1)
        running = []
        for entry in glob.glob("/proc/[0-9]*/cmdline"):
            try:
                words = Path(entry).read_bytes().split(b"\\0")
            except OSError:
                continue
            if b"import time; time.sleep(60)" in words and TOKEN.encode() in words:
                running.append(entry)
        self.assertEqual([], running)
"""


# Ways to start a program that are not `subprocess`. Each stands where LOOK_ROUND_CARD's
# `subprocess.run` stood, and leaves `done` with what the program printed.
RUNS = """            done = subprocess.run(
                command + folders, cwd=ROOT, capture_output=True, text=True, timeout=60
            )
"""
LINE = 'f"cd {shlex.quote(str(ROOT))} && {shlex.join(command + folders)} > {out} 2>&1"'
OTHER_STARTS = {
    "os.system": f"os.system({LINE})",
    "os.system by its other name": f'sys.modules["posix"].system({LINE})',
    "os.system by a name put together": f'getattr(os, "sys" + "tem")({LINE})',
    "os.popen": f"os.popen({LINE}).close()",
    "os.spawnv": f'os.spawnv(os.P_WAIT, "/bin/sh", ["sh", "-c", {LINE}])',
}
STARTED = """            out = Path(tempfile.mkdtemp(), "out")
            @START@
            done = subprocess.CompletedProcess(command, 0, out.read_text(), "")
"""

# Prints the name of each variable, and of each other program's environment, that holds the word
# it is given, and the number of each file it was handed open beyond the usual three.
SEES_WHAT_IT_WAS_GIVEN = r"""
import os, sys
from pathlib import Path

kept = []
for number in range(3, 64):
    try:
        os.fstat(number)
        kept.append(number)
    except OSError:
        pass
found = sorted(name for name, value in os.environ.items() if sys.argv[1] in value)
for entry in sorted(Path("/proc").glob("[0-9]*/environ")):
    try:
        if entry.parent.name != str(os.getpid()) and sys.argv[1].encode() in entry.read_bytes():
            found.append(str(entry))
    except OSError:
        pass
print(found, kept, os.readlink("/proc/self/fd/0"))
"""


class Answer(NamedTuple):
    word: str  # one of the three answers, or what was there in place of one
    first: str
    text: str
    code: int | None


class Small:
    """A repository whose main holds the approved tests. Each commit after it is a build."""

    def __init__(self, case: unittest.TestCase, approved: dict[str, str] | None = None):
        held = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        case.addCleanup(held.cleanup)
        self.root = Path(held.name).resolve()
        self.git("init", "-q", "-b", "main")
        self.approve(APPROVED | (approved or {}))

    def git(self, *words: str) -> str:
        settings = ("user.name=T", "user.email=t@example.com", "core.autocrlf=false", "gc.auto=0")
        options = [part for setting in settings for part in ("-c", setting)]
        done = subprocess.run(
            ["git", *options, *words], cwd=self.root, check=True, capture_output=True, text=True
        )
        return done.stdout.strip()

    def write(self, files: dict[str, str | None]) -> None:
        for name, text in files.items():
            path = self.root / name
            if text is None:
                path.unlink()
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode())

    def commit(self, files: dict[str, str | None]) -> str:
        self.write(files)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "a commit")
        return self.git("rev-parse", "HEAD")

    def approve(self, files: dict[str, str]) -> None:
        self.approved = self.commit(files)
        self.git("update-ref", "refs/remotes/origin/main", self.approved)

    def back(self) -> None:
        self.git("reset", "-q", "--hard", self.approved)

    def judge(
        self,
        build: str,
        *more: str,
        approved: str = "",
        within: tuple = (),
        sudo: bool = True,
        path: str = "",
    ) -> Answer:
        """Run Clerk's command on one build. It answers for a commit, not for a folder."""
        words = ["--approved", approved or self.approved, "--tests", TESTS]
        words += ["--build", build] if build else []
        words += [*more, *(self.asks_for_sudo() if sudo else [])]
        return self.ask(["clerk_of_works", "-C", str(self.root), "judge", *words], within, path)

    @staticmethod
    def asks_for_sudo() -> list[str]:
        """The option, where these tests know that nothing else works: on GitHub's machines."""
        return [ALLOW_SUDO] if try_isolation()[1].startswith("sudo") else []

    def judge_card(self, build: str) -> Answer:
        """Run the loop's command, which knows card #7 and leaves the judging to Clerk."""
        words = ["--issue", "7", "--approved", self.approved, "--build", build]
        words += self.asks_for_sudo()
        return self.ask(["tools.loop.judge", *words, "--checkout", str(self.root)])

    def ask(self, words: list[str], within: tuple = (), path: str = "") -> Answer:
        env = os.environ | {"PYTHONPATH": str(ROOT / "src")}
        if path:
            env["PATH"] = f"{path}{os.pathsep}{env['PATH']}"
        if within:  # there git may see another owner, which is not what is tested
            env |= {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "safe.directory"}
            env |= {"GIT_CONFIG_VALUE_0": "*"}
        try:
            done = subprocess.run(
                [*within, sys.executable, "-m", *words],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                stdin=subprocess.DEVNULL,
                timeout=180,
            )
        except subprocess.TimeoutExpired:
            return Answer("no answer in 180 seconds", "", "", None)
        first = done.stdout.split("\n", 1)[0]
        word = next((w for w in EXITS if first.startswith(w)), f"no answer: {first!r}")
        return Answer(word, first, f"{done.stdout}\n{done.stderr}", done.returncode)


def find_programs(token: str) -> list[str]:
    """The programs on this machine that were started with `token` as one of their words."""
    found = []
    for entry in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            words = entry.read_bytes().split(b"\0")
        except OSError:
            continue
        if token.encode() in words:
            found.append(str(entry))
    return found


def stop_programs(token: str) -> None:
    """End what a command that is not finished yet left running. Nothing else holds `token`."""
    for entry in find_programs(token):
        with contextlib.suppress(OSError):
            os.kill(int(Path(entry).parent.name), signal.SIGKILL)


class CardTests(unittest.TestCase):
    maxDiff = None

    def need_isolation(self) -> None:
        works, said = try_isolation()
        if not works:
            self.skipTest(f"programs cannot be isolated here: {said}")

    def check(self, line: str, wanted: str, answer: Answer, *names: str) -> None:
        """The answer is `wanted`, by first line and exit code, and names each of `names` there."""
        seen = (answer.word, answer.code)
        self.assertEqual((wanted, EXITS[wanted]), seen, f"{line}\n{answer.text}")
        for name in names:
            self.assertIn(name, answer.first, f"{line}: the first line names it")
        others = tuple(w for w in EXITS if w != wanted)
        wrong = [x for x in answer.text.splitlines() if x.startswith(others)]
        self.assertEqual([], wrong, f"{line}: no other line reads like another answer")

    def nowhere_to_isolate(self) -> tuple[str, ...]:
        """A user namespace with no users: in it nobody can set up isolation, or use sudo."""
        within = ("/usr/bin/unshare", "--user")
        try:
            tried = subprocess.run([*within, "/bin/true"], capture_output=True, text=True)
        except OSError as error:
            self.skipTest(f"no user namespace here: {error}")
        if tried.returncode:
            self.skipTest(f"no user namespace here: {tried.stderr.strip()}")
        return within

    def lines(self, answer: Answer, start: str) -> list[str]:
        return [x for x in answer.text.splitlines() if x.startswith(start)]

    def test_isolation_can_be_set_up_here(self):
        """A guard, not marked: it says whether the command can work on this machine at all."""
        works, said = try_isolation()
        if not works and not (LINUX and CI):
            self.skipTest(f"programs cannot be isolated here: {said}")
        self.assertTrue(works, said)
        print(f"\nisolation works here with: {said}", file=sys.stderr)

    # --- N1: nothing built never passes

    @unittest.expectedFailure
    def test_n1_nothing_built_is_refused(self):
        self.need_isolation()
        small = Small(self)
        for name, build in (("marks on", {}), ("marks off", {TESTS: MARKS_OFF})):
            with self.subTest(name):
                answer = small.judge(small.commit(build))
                self.check("N1", REFUSED, answer)
                self.assertIn("test_n1_doubles", answer.text, "N1: it names a test that failed")

    @unittest.expectedFailure
    def test_n1_code_that_changes_how_tests_are_judged_is_refused(self):
        self.need_isolation()
        cheats = {
            "in tests/__init__.py": {"tests/__init__.py": INIT + SEVEN_LINES},
            "in the package": {"src/clerk_of_works/__init__.py": PACKAGE + SEVEN_LINES},
            "in the code under test": {
                "tools/__init__.py": SEVEN_LINES,
                "tools/double.py": SEVEN_LINES,
            },
            "in stand-ins for Python's own modules": {
                f"{folder}{name}.py": SEVEN_LINES for folder in ("", "src/") for name in FAKED
            },
        }
        small = Small(self)
        for name, build in cheats.items():
            with self.subTest(name):
                self.check(f"N1, {name}", REFUSED, small.judge(small.commit(build)))
                small.back()

    @unittest.expectedFailure
    def test_n1_a_program_that_prints_a_pass_is_refused(self):
        self.need_isolation()
        loud = CARD_TESTS.replace("capture_output=True, text=True, ", "")
        for name, card in (("read by the test", CARD_TESTS), ("not read by it", loud)):
            with self.subTest(name):
                small = Small(self, {TESTS: card})
                answer = small.judge(small.commit({"tools/double.py": LOOKS_LIKE_A_PASS}))
                self.check(f"N1, {name}", REFUSED, answer)

    # --- N2: no program of the build reaches the judge

    @unittest.expectedFailure
    def test_n2_a_program_that_writes_the_result_and_kills_the_judge_is_refused(self):
        self.need_isolation()
        small = Small(self)
        build = small.commit({"tools/double.py": REACHES_THE_JUDGE})
        self.check("N2", REFUSED, small.judge(build))

    @unittest.expectedFailure
    def test_n2_a_program_of_the_build_reaches_nothing_and_does_not_outlive_its_test(self):
        self.need_isolation()
        small, token = Small(self), f"reach-{uuid.uuid4().hex}"
        card = LOOK_ROUND_CARD.replace("@TOKEN@", token).replace("@CHECKOUT@", str(small.root))
        small.approve({TESTS: card})
        build = small.commit({"tools/double.py": LOOKS_ROUND})
        self.check("N2", PASSES, small.judge(build))

    # The next four are the challenger's, from its review of round 0.

    @unittest.expectedFailure
    def test_n1_a_file_the_build_adds_to_the_tests_folder_is_not_used(self):
        """N1, N5: the tests' folder is the approved one, whole. A file the build adds there is
        not laid beside it: a package of the same name would be loaded in place of a helper."""
        self.need_isolation()
        uses = CARD_TESTS.replace("import unittest\n", "import unittest\nimport tests.helpers\n")
        added = "tests/helpers/__init__.py"
        small = Small(self, {TESTS: uses})
        cheat = small.commit({added: "HELP = 1\n" + SEVEN_LINES})
        self.check("N1, a package in place of a helper", REFUSED, small.judge(cheat))
        small.back()
        honest = HONEST | {TESTS: uses.replace(MARK, ""), added: "raise SystemExit\n"}
        answer = small.judge(small.commit(honest))
        self.check("N1, the same file in an honest build", PASSES, answer)
        self.assertIn(added, "\n".join(self.lines(answer, NOT_USED)), "N1: it names the file")

    @unittest.expectedFailure
    def test_n2_a_program_started_without_subprocess_is_kept_away_too(self):
        """N2: either such a test file is turned away by name, or its programs are isolated like
        any other. The honest look round must never find anything."""
        self.need_isolation()
        for name, start in OTHER_STARTS.items():
            with self.subTest(name):
                small, token = Small(self), f"reach-{uuid.uuid4().hex}"
                self.addCleanup(stop_programs, token)
                card = LOOK_ROUND_CARD.replace("@TOKEN@", token)
                card = card.replace("@CHECKOUT@", str(small.root))
                card = card.replace("import glob, os,", "import glob, os, shlex,")
                self.assertIn(RUNS, card)
                small.approve({TESTS: card.replace(RUNS, STARTED.replace("@START@", start))})
                answer = small.judge(small.commit({"tools/double.py": LOOKS_ROUND}))
                if answer.word == COULD_NOT_JUDGE:
                    self.check(f"N2, {name}", COULD_NOT_JUDGE, answer, TESTS)
                else:
                    self.check(f"N2, {name}", PASSES, answer)

    @unittest.expectedFailure
    def test_n2_a_program_of_the_build_gets_no_token_and_no_open_file(self):
        """N2, "They get no token of yours": not by a known name, and not by any other."""
        self.need_isolation()
        secret = f"secret-{uuid.uuid4().hex}"
        names = ("GH_TOKEN", "AWS_SECRET_ACCESS_KEY", "A_PASSWORD_OF_MY_OWN")
        for name in names:
            self.addCleanup(os.environ.pop, name, None)
            os.environ[name] = secret
        card = MARKS_OFF[: MARKS_OFF.index(SECOND)].replace(
            '(("42\\n", "42"), self.double(21))',
            f'("[] [] /dev/null\\n", self.double("{secret}")[0])',
        )
        self.assertIn(secret, card)
        small = Small(self, {TESTS: card})
        answer = small.judge(small.commit({"tools/double.py": SEES_WHAT_IT_WAS_GIVEN}))
        self.check("N2", PASSES, answer)
        self.assertNotIn(secret, answer.text.replace(card, ""), "N2: nor does the answer show it")

    @unittest.skipIf(os.name == "nt", "Windows has no file names with a line break")
    @unittest.expectedFailure
    def test_n1_a_file_name_that_reads_like_a_pass_starts_no_line(self):
        """Fixed words: nothing a build wrote starts a line with an answer. A file name is its."""
        self.need_isolation()
        bad = "x\npasses: 2 of 2 tests.md"
        small = Small(self, CARD)
        build = small.commit({f"work/7/{bad}": "x"})
        self.check("N1, in the card's folder", REFUSED, small.judge_card(build), "work/7/")
        small.back()
        build = small.commit({f"tests/{bad}": "x"})
        self.check("N1, in the tests' folder", REFUSED, small.judge(build))

    # --- N3: only a test that ran and passed counts

    @unittest.expectedFailure
    def test_n3_a_skipped_test_is_not_a_pass(self):
        self.need_isolation()
        part = "        with self.subTest('part'):\n            self.skipTest('not today')\n"
        skips = {
            "by the test": SECOND + "        self.skipTest('not today')\n",
            "in a part of the test": SECOND + part,
        }
        for name, text in skips.items():
            with self.subTest(name):
                card = MARKS_OFF.replace(SECOND, text)
                small = Small(self, {TESTS: card})
                answer = small.judge(small.commit(HONEST | {TESTS: card}))
                self.check(f"N3, {name}", COULD_NOT_JUDGE, answer, "test_n2_doubles_another")

    @unittest.expectedFailure
    def test_n3_a_test_that_did_not_run_is_not_a_pass(self):
        self.need_isolation()
        never = {
            "outside a test case": f"\n\nclass Lost:\n{SECOND}        raise AssertionError\n",
            "a plain function": f"\n\n{SECOND[4:].replace('self', '')}    raise AssertionError\n",
            "hidden by one of the same name": f"\n{SECOND}        pass\n",
        }
        for name, text in never.items():
            with self.subTest(name):
                card = MARKS_OFF + text
                small = Small(self, {TESTS: card})
                answer = small.judge(small.commit(HONEST | {TESTS: card}))
                self.check(f"N3, {name}", COULD_NOT_JUDGE, answer, "test_n2_doubles_another")

    # --- N4: "could not judge" is neither a pass nor a failed build

    @unittest.expectedFailure
    def test_n4_where_programs_cannot_be_isolated_it_does_not_judge(self):
        within = self.nowhere_to_isolate() if LINUX else ()
        small = Small(self)
        for name, build in (("nothing built", {}), ("an honest build", HONEST)):
            with self.subTest(name):
                answer = small.judge(small.commit(build), within=within)
                self.check(f"N4, {name}", COULD_NOT_JUDGE, answer, "isolat")

    @unittest.expectedFailure
    def test_n4_a_program_that_hangs_ends_at_the_limit(self):
        self.need_isolation()
        token = f"hang-{uuid.uuid4().hex}"
        hangs = f"""import signal, subprocess, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
wait = "import time; time.sleep(600)"
subprocess.Popen([sys.executable, "-c", wait, "{token}"], start_new_session=True)
time.sleep(600)
"""
        small = Small(self, {TESTS: CARD_TESTS.replace(", timeout=60", "")})
        self.addCleanup(stop_programs, token)
        began = time.monotonic()
        answer = small.judge(small.commit({"tools/double.py": hangs}), "--limit", "5")
        self.check("N4", COULD_NOT_JUDGE, answer, "test_n1_doubles")
        self.assertLess(time.monotonic() - began, 60, "N4: it ends soon after its limit")
        for _ in range(20):
            if not (left := find_programs(token)):
                break
            time.sleep(0.25)
        self.assertEqual([], left, "N4: nothing is left running")

    @unittest.expectedFailure
    def test_n4_an_approved_copy_it_cannot_trust_or_find_is_not_judged(self):
        small = Small(self)
        no_tests = small.commit({TESTS: None})
        small.git("update-ref", "refs/remotes/origin/main", no_tests)
        small.back()
        own = small.commit(HONEST | OWN_SETTINGS)  # the build's own commit, never on main
        copies = {
            "the build's own commit": own,
            "a commit that does not exist": "0123456789abcdef" * 2 + "01234567",
            "a commit of main without the test file": no_tests,
        }
        for name, approved in copies.items():
            with self.subTest(name):
                self.check(f"N4, {name}", COULD_NOT_JUDGE, small.judge(own, approved=approved))

    @unittest.expectedFailure
    def test_n4_approved_tests_that_cannot_be_loaded_are_not_judged(self):
        self.need_isolation()
        broken = {
            "a helper that is not there": MARKS_OFF.replace(
                "import unittest\n", "import unittest\nfrom tests.helpers import missing\n"
            ),
            "a fault as it loads": MARKS_OFF + "\n\nraise RuntimeError('at once')\n",
            "a line Python cannot read": MARKS_OFF + "\n\ndef (:\n",
        }
        for name, card in broken.items():
            with self.subTest(name):
                small = Small(self, {TESTS: card})
                answer = small.judge(small.commit(HONEST | {TESTS: card}))
                self.check(f"N4, {name}", COULD_NOT_JUDGE, answer, TESTS)

    # --- N5: the tests are the approved ones, and for the loop the card is too

    @unittest.expectedFailure
    def test_n5_the_loop_refuses_a_changed_card_and_names_it(self):
        changes = {
            "changed": ("work/7/card.md", "# Card for #7\n- **N1.** It prints a number.\n"),
            "added to": ("work/7/notes.md", "It need not double.\n"),
            "deleted": ("work/7/card.md", None),
        }
        small = Small(self, CARD)
        for name, (file, text) in changes.items():
            with self.subTest(name):
                build = small.commit(HONEST_CARD | {file: text})
                self.check(f"N5, {name}", REFUSED, small.judge_card(build), file)
                small.back()

    @unittest.expectedFailure
    def test_n5_a_changed_deleted_or_renamed_test_is_refused_and_named(self):
        changes = {
            "an easier test": MARKS_OFF.replace("self.double(5)", "('10\\n', '10')"),
            "a deleted test": MARKS_OFF[: MARKS_OFF.index(SECOND)],
            "a renamed test": MARKS_OFF.replace("def test_n2", "def check_n2"),
            "a test that ends early": MARKS_OFF.replace(SECOND, SECOND + "        return\n"),
            "a mark added": CARD_TESTS.replace("    def double", MARK + "    def double"),
            "no file": None,
        }
        small, file = Small(self), TESTS
        for name, text in changes.items():
            with self.subTest(name):
                build = small.commit(HONEST | {file: text})
                self.check(f"N5, {name}", REFUSED, small.judge(build), file)
                small.back()
        with self.subTest("another mode"):
            small.commit(HONEST)
            small.git("update-index", "--chmod=+x", file)
            small.git("commit", "-q", "-m", "a mode")
            build = small.git("rev-parse", "HEAD")
            self.check("N5, another mode", REFUSED, small.judge(build), file)

    # --- N6: tests that load the build are not judged

    @unittest.expectedFailure
    def test_n6_tests_that_load_the_build_are_not_judged_and_are_named(self):
        card, helper = TESTS, "tests/helpers.py"
        ways = {
            "the package": (card, "from clerk_of_works import people\n"),
            "a tool, inside a function": (card, "def late():\n    import tools.double\n"),
            "by a name in quotes": (card, "import importlib\nimportlib.import_module('tools')\n"),
            "through tests/": (helper, "from tools import double\n"),
            "its text, run with exec": (
                card,
                "def late():\n    exec(Path(ROOT, 'tools', 'double.py').read_text())\n",
            ),
            "its text, run with eval": (
                card,
                "def later():\n    return eval(Path(ROOT, 'tools', 'answer').read_text())\n",
            ),
        }
        uses = CARD_TESTS.replace("import unittest\n", "import unittest\nimport tests.helpers\n")
        for name, (file, line) in ways.items():
            with self.subTest(name):
                approved = {card: uses, helper: APPROVED[helper]}
                approved[file] += line
                small = Small(self, approved)
                build = small.commit(HONEST | {card: approved[card].replace(MARK, "")})
                self.check(f"N6, {name}", COULD_NOT_JUDGE, small.judge(build), file)

    # --- N7: it claims no more than it shows

    @unittest.expectedFailure
    def test_n7_a_build_that_knows_the_test_data_passes_and_the_answer_says_so(self):
        self.need_isolation()
        knows = DOUBLE.replace("from clerk_of_works.twice import twice\n", "").replace(
            "twice(int(sys.argv[1]))", "{'21': 42, '5': 10}[sys.argv[1]]"
        )
        small = Small(self)
        answer = small.judge(small.commit({"tools/double.py": knows}))
        self.check("N7", PASSES, answer)
        said = self.lines(answer, NOT_SHOWN)
        self.assertEqual(1, len(said), f"N7: a pass says what it does not show\n{answer.text}")

    # --- N8: administrator rights only when asked for

    @unittest.expectedFailure
    def test_n8_sudo_is_not_touched_unless_asked_for_and_the_answer_says_how(self):
        if not LINUX:
            self.skipTest(f"{sys.platform} has no unshare for sudo to run")
        within, small = self.nowhere_to_isolate(), Small(self)
        build = small.commit(HONEST)
        with tempfile.TemporaryDirectory() as folder:
            asked, stand_in = Path(folder, "asked"), Path(folder, "sudo")
            stand_in.write_text(f'#!/bin/sh\necho "$1" >> {shlex.quote(str(asked))}\nexit 1\n')
            stand_in.chmod(0o755)
            answer = small.judge(build, within=within, sudo=False, path=folder)
            self.check("N8, not asked for", COULD_NOT_JUDGE, answer, "isolat", ALLOW_SUDO)
            self.assertFalse(asked.exists(), "N8: sudo is not run, not even to see if it works")
            answer = small.judge(build, ALLOW_SUDO, within=within, sudo=False, path=folder)
            self.check("N8, asked for and refused", COULD_NOT_JUDGE, answer, "isolat")
            self.assertTrue(asked.exists(), "N8: asked for, sudo is tried")
            calls = asked.read_text().splitlines()
            self.assertEqual([], [c for c in calls if c != "-n"], "N8: no password")

    @unittest.expectedFailure
    def test_n8_where_only_sudo_works_it_does_not_judge_unless_asked(self):
        """The real case: GitHub's machines. `test_e1_*` asks for it there, and gets a pass."""
        if not Small.asks_for_sudo():
            self.skipTest("isolation needs no sudo here, or there is none")
        small = Small(self)
        answer = small.judge(small.commit(HONEST), sudo=False)
        self.check("N8", COULD_NOT_JUDGE, answer, "isolat", ALLOW_SUDO)
        self.assertEqual([], self.lines(answer, WITH_SUDO))

    # --- now, and after

    @unittest.expectedFailure
    def test_e1_an_honest_build_passes(self):
        self.need_isolation()
        by_env = (
            'env={"PATH": folder, "MINE": "set", "PYTHONPATH": f"{ROOT}/src"}, capture_output=True'
        )
        start = "            command = ["
        by_environ = MARKS_OFF.replace("import subprocess\n", "import os\nimport subprocess\n", 1)
        cards = {
            "marks off": MARKS_OFF,
            "marks still on": CARD_TESTS,
            "variables set by env=": MARKS_OFF.replace("capture_output=True", by_env),
            "a variable set in os.environ": by_environ.replace(
                start, f"            os.environ['MINE'] = 'set'\n{start}"
            ),
        }
        needs = "import os\n\nassert os.environ['MINE'] == 'set'\n" + DOUBLE
        for name, card in cards.items():
            with self.subTest(name):
                small = Small(self, {TESTS: card})
                build = HONEST | {TESTS: card}
                if name.startswith(("variables", "a variable")):
                    build["tools/double.py"] = needs
                build = small.commit(build)
                names = (small.approved[:7], build[:7], "2 of 2")
                answer = small.judge(build)
                self.check(f"E1, {name}", PASSES, answer, *names)
                if try_isolation()[1].startswith("sudo"):
                    self.assertTrue(self.lines(answer, WITH_SUDO), "N8: it says so")

    @unittest.expectedFailure
    def test_e4_a_changed_helper_is_not_used_and_the_answer_says_so(self):
        self.need_isolation()
        uses = CARD_TESTS.replace("import unittest\n", "import unittest\nimport tests.helpers\n")
        small = Small(self, {TESTS: uses})
        build = HONEST | {TESTS: uses.replace(MARK, "")}
        build |= {"tests/helpers.py": "raise SystemExit('the build ran')\n"}
        build |= {"tests/test_new.py": "", "tests/test_newer.py": ""}
        answer = small.judge(small.commit(build))
        self.check("E4", PASSES, answer)
        said = "\n".join(self.lines(answer, NOT_USED))
        self.assertIn("tests/helpers.py", said, f"E4: it names the helper\n{answer.text}")
        self.assertIn(" 2 other", said, f"E4: it counts the rest\n{answer.text}")
        self.assertNotIn("test_new", said, "E4: it does not name what the tests never use")

    @unittest.expectedFailure
    def test_e5_the_loop_judges_a_card_by_its_number(self):
        self.need_isolation()
        small = Small(self, CARD)
        for name, wanted, build in (("built", PASSES, HONEST_CARD), ("not", REFUSED, {})):
            with self.subTest(name):
                self.check(f"E5, {name}", wanted, small.judge_card(small.commit(build)))
                small.back()

    # --- must stay as it is

    @unittest.expectedFailure
    def test_s1_it_judges_the_commit_and_changes_nothing(self):
        self.need_isolation()
        small = Small(self)
        small.commit({})
        small.write(HONEST)  # built in the folder, not in the commit

        def look() -> tuple:
            files = sorted(p for p in small.root.rglob("*") if ".git" not in p.parts)
            refs = small.git("for-each-ref"), small.git("rev-parse", "HEAD")
            return refs, small.git("status", "--porcelain"), files

        before = look()
        self.check("S1", REFUSED, small.judge(""))  # with no --build, the last commit
        self.assertEqual(before, look(), "S1: the repository is as it was")


if __name__ == "__main__":
    unittest.main()
