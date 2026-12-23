"""The card for issue #341 (work/341/card.md), as tests. Each marked test fails today for the
reason its card line gives; the marks come off in the pull request that builds it. An unmarked
test passes today and must still pass then.

The guard runs as its own process, `python3 -m tools.loop_guard.cli --pull <n>`, and is judged only
by what it asks of the platform. The platform is a stand-in in this process: a small server on
127.0.0.1 that holds a history of commits with their files, works out every answer from it, and
keeps the labels, the comments and every request. The guard's process gets a port and no file. A
`sitecustomize.py`, new for each run, sends what it asks of the platform to that port, and makes
its waits take no time. Nothing here imports the guard or its tests, so nothing in the guard's code
can change how it is judged."""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import tomllib
import traceback
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote

ROOT = Path(__file__).resolve().parents[1]
RECORDED = ROOT / "tests/fixtures/loop_guard"
REPO = "clerk-of-works-org/clerk-of-works"
API = f"https://api.github.com/repos/{REPO}"
GUARD = ("-m", "tools.loop_guard.cli")

# Written out, so that a build that changed them would be seen.
READY, STUCK, ESCALATED = "loop:ready", "loop:not-converging", "loop:escalated"
OWNER, AGENT, BOT = "RyxnThompson", "ryxn-agent", "github-actions[bot]"
# Read, because a person may add one.
SETTINGS = tomllib.loads((ROOT / "tools/loop_guard/config.toml").read_text(encoding="utf-8"))
REQUIRED = [
    {"name": name, "status": "completed", "conclusion": "success"}
    for name in SETTINGS["required_checks"]
]
# The card's fixed words. The field is `main-reviewed`, which `review` below writes.
MOVED = "main has moved"
CLASHES, NO_CLASH, UNKNOWN = "clashes: yes", "clashes: no", "clashes: unknown"

# After any date before which the guard, or its build, exempts a pull request.
OPENED = "2027-06-01T08:00:00Z"
MODELS = ("claude-opus-5-6", "claude-fable-5-2")
BRIEF = f"https://github.com/{REPO}/issues/264#issuecomment-900"

# main, oldest first, and a commit that main could be replaced with.
MAIN_0, MAIN_1, MAIN_2, MAIN_3, MAIN_4, MAIN_5 = (digit * 40 for digit in "012345")
REPLACED = "6" * 40
WORK = "a" * 40  # the pull request's first commit, made on MAIN_1
PUSHED = "b" * 40  # WORK and a further change, with nothing new from main
WITH_2 = "c" * 40  # WORK with MAIN_2 brought in
FIXED = "d" * 40  # WITH_2 and a fix
WITH_3 = "e" * 40  # FIXED with MAIN_3 brought in
WITH_4 = "7" * 40  # and so on
WITH_5 = "8" * 40
PUSHED_WITH_2 = "9" * 40  # PUSHED with MAIN_2 brought in, after the review of PUSHED
AGAIN_3 = "ab" * 20  # WITH_2 with MAIN_3 brought in too
NOTED = "ac" * 20  # WITH_2 and a commit of task notes
ONLY_NOTED = "ad" * 20  # WORK and a commit of task notes, with nothing from main
WITH_REPLACED = "ae" * 20  # WORK with REPLACED brought in
REBASED = "af" * 20  # WORK's change made again on MAIN_2: WITH_2's files, without WORK in it
HISTORY = {
    MAIN_0: [],
    MAIN_1: [MAIN_0],
    MAIN_2: [MAIN_1],
    MAIN_3: [MAIN_2],
    MAIN_4: [MAIN_3],
    MAIN_5: [MAIN_4],
    REPLACED: [MAIN_0],
    WORK: [MAIN_1],
    PUSHED: [WORK],
    WITH_2: [WORK, MAIN_2],
    FIXED: [WITH_2],
    WITH_3: [FIXED, MAIN_3],
    WITH_4: [WITH_3, MAIN_4],
    WITH_5: [WITH_4, MAIN_5],
    PUSHED_WITH_2: [PUSHED, MAIN_2],
    AGAIN_3: [WITH_2, MAIN_3],
    NOTED: [WITH_2],
    ONLY_NOTED: [WORK],
    WITH_REPLACED: [WORK, REPLACED],
    REBASED: [MAIN_2],
}


def file(text, mode="100644"):
    """One version of a file, as a list of files gives it: its mode, and the id of its text."""
    return mode, hashlib.sha256(text.encode()).hexdigest()[:40]


def edited(files, changes):
    """The files after some changes. None deletes a file."""
    return {path: version for path, version in (files | changes).items() if version is not None}


def brought_in(files, base, main):
    """What a clean merge gives: `files`, with everything main changed since `base`."""
    changed = {path for path in base.keys() | main.keys() if base.get(path) != main.get(path)}
    return edited(files, {path: main.get(path) for path in changed})


NOTES, OTHER_NOTES = ".clerk/state/341/progress.md", ".clerk/state/7/progress.md"


def _files():
    """Every commit's files. Main and the pull request change different ones."""
    at = {MAIN_0: {name: file(name) for name in ("README.md", "docs/guide.md", "docs/old.md")}}
    at[MAIN_0] |= {name: file(name) for name in ("src/app.py", "src/util.py", OTHER_NOTES)}
    at[MAIN_1] = edited(at[MAIN_0], {"README.md": file("1")})
    in_2 = {"docs/guide.md": file("2"), "docs/old.md": None, "src/new.py": file("2")}
    at[MAIN_2] = edited(at[MAIN_1], in_2)
    at[MAIN_3] = edited(at[MAIN_2], {"README.md": file("3")})
    at[MAIN_4] = edited(at[MAIN_3], {"src/new.py": file("4")})
    at[MAIN_5] = edited(at[MAIN_4], {"docs/more.md": file("5")})
    at[REPLACED] = edited(at[MAIN_0], {"docs/guide.md": file("another")})
    own = {"src/app.py": file("a"), "src/feature.py": file("a"), NOTES: file("a")}
    at[WORK] = edited(at[MAIN_1], own)
    at[PUSHED] = edited(at[WORK], {"src/app.py": file("b")})
    at[WITH_2] = brought_in(at[WORK], at[MAIN_1], at[MAIN_2])
    at[FIXED] = edited(at[WITH_2], {"src/feature.py": file("d")})
    at[WITH_3] = brought_in(at[FIXED], at[MAIN_2], at[MAIN_3])
    at[WITH_4] = brought_in(at[WITH_3], at[MAIN_3], at[MAIN_4])
    at[WITH_5] = brought_in(at[WITH_4], at[MAIN_4], at[MAIN_5])
    at[PUSHED_WITH_2] = brought_in(at[PUSHED], at[MAIN_1], at[MAIN_2])
    at[AGAIN_3] = brought_in(at[WITH_2], at[MAIN_2], at[MAIN_3])
    at[NOTED] = edited(at[WITH_2], {NOTES: file("more"), ".clerk/state/341/new.md": file("n")})
    at[ONLY_NOTED] = edited(at[WORK], {NOTES: file("more")})
    at[REBASED] = at[WITH_2]
    at[WITH_REPLACED] = brought_in(at[WORK], at[MAIN_0], at[REPLACED])
    return at


FILES = _files()


# --- what sessions write ----------------------------------------------------------------------


def block(kind, **fields):
    lines = [f"{key.replace('_', '-')}: {value}" for key, value in fields.items()]
    return "\n".join(["Some prose.", "", f"```{kind}", *lines, "```"])


def review(commit, main, verdict="ready", blocking="0", hour=10, **fields):
    """A loop review of `commit` whose block names `main`, or names none."""
    named = {} if main is None else {"main_reviewed": main}
    about = {"pr": 500, "issue": 264, "head_reviewed": commit, "verdict": verdict}
    about |= {"blocking": blocking, "findings": "high=0 medium=0 low=0 nit=0", "brief": BRIEF}
    about |= {"model_start": MODELS[1], "model": MODELS[1]}
    return {
        "id": hour,
        "user": {"login": AGENT},
        "state": "COMMENTED",
        "submitted_at": f"2027-06-01T{hour:02}:00:00Z",
        "commit_id": commit,
        "body": block("loop-review", **(about | named | fields)),
    }


def changes(commit, main, blocking, hour):
    return review(commit, main, "changes", blocking, hour)


def owners_request(commit, hour):
    asked = {"user": {"login": OWNER}, "state": "CHANGES_REQUESTED", "body": "Please change this."}
    return review(commit, None, hour=hour) | asked


def comment(number, body, login=AGENT, issue=500):
    return {
        "id": number,
        "user": {"login": login},
        "created_at": "2027-06-01T09:00:00Z",
        "body": body,
        "issue_url": f"{API}/issues/{issue}",
    }


# --- the stand-in for the platform ------------------------------------------------------------


class NoAnswer(Exception):
    """A read that fails: with a status, or as the error of this name in the guard's process."""

    def __init__(self, how):
        super().__init__(f"no answer: {how}")
        self.status, self.error = (how, "") if isinstance(how, int) else (500, how)


FAILURES = (500, 404, "URLError", "TimeoutError")


class Platform:
    """Answers any reasonable question from one history, and keeps what the guard writes. A read or
    write it does not know fails the test by name."""

    def __init__(self, head, main, reviews, labels=(), history=None, number=500):
        self.head, self.main, self.reviews = head, main, list(reviews)
        self.labels, self.history, self.number = set(labels), history or HISTORY, number
        self.files = FILES
        self.comments, self.writes = [], []
        self.asked, self.wrong = [], []  # each path that was read; what no guard may ask
        self.briefs = [comment(900, "**Brief `brief-264-engineer-r0`** do it", issue=264)]
        self.checks = list(REQUIRED)  # the newest commit's; any other commit's are green
        self.author, self.created_at = AGENT, OPENED
        self.body = block(
            "loop-report",
            issue=264,
            round=0,
            brief=BRIEF,
            guard="installed from main 006bf98",
            model_start=MODELS[0],
            model=MODELS[0],
        )
        self.base_sha = MAIN_1  # GitHub leaves it old when main moves
        self.clash = False
        self.up_to_date_required = True  # the platform's own setting; without it, no "behind"
        self.reads_until_worked_out = 0  # GitHub says "unknown" while it works a merge out
        self.failure = None  # how every question about main then fails
        self.partly = None  # how every comparison of commits fails, if main itself can be read
        self.checks_failure = None  # how reading the checks fails
        self.files_failure = None  # how reading the files of `no_files_of` fails
        self.no_files_of = ()
        self.cut_after = None  # a whole list of files ends with this one, and says so

    def fails(self):
        return any((self.failure, self.partly, self.checks_failure, self.files_failure))

    def over_http(self, method, url, body):
        """The status, the answer, and the error to raise in the guard's process, if any."""
        try:
            if url != API and not url.startswith((f"{API}/", f"{API}?")):
                raise AssertionError(f"the stand-in is only {API}: {method} {url}")
            path = url.removeprefix(API).removeprefix("/")
            return 200, self.call(method, path, json.loads(body) if body else None), ""
        except NoAnswer as error:
            return error.status, {"message": str(error)}, error.error
        except AssertionError as error:
            self.wrong.append(str(error))
        except Exception:  # shown by the test, which this thread cannot fail
            self.wrong.append(f"{method} {url}: {traceback.format_exc()}")
        return 501, {"message": self.wrong[-1]}, ""

    def call(self, method, path, payload=None):
        path, _, query = path.partition("?")
        path = unquote(path)
        if method != "GET":
            self.writes.append((method, path, payload))
            return self._write(method, path, payload)
        self.asked.append(path)
        asked = {key: values[0] for key, values in parse_qs(query).items()}
        answer = self._read(path, asked)
        key = "check_runs" if path.endswith("/check-runs") else ""
        items = answer[key] if key else answer
        if isinstance(items, list):
            size, page = int(asked.get("per_page", 30)), int(asked.get("page", 1))
            items = items[(page - 1) * size : page * size]
        return {key: items} if key else items

    # --- what the guard may write ---

    def _write(self, method, path, payload):
        labels, one_label = f"issues/{self.number}/labels", f"issues/{self.number}/labels/"
        if (method, path) == ("POST", labels):
            self.labels |= set(payload["labels"])
        elif (method, path) == ("PUT", labels):
            self.labels = set(payload["labels"])
        elif method == "DELETE" and path.startswith(one_label):
            if path.removeprefix(one_label) not in self.labels:
                raise NoAnswer(404)
            self.labels.remove(path.removeprefix(one_label))
        elif (method, path) == ("POST", f"issues/{self.number}/comments"):
            number = 1000 + len(self.comments)
            self.comments.append(comment(number, payload["body"], BOT, self.number))
        elif method == "PATCH" and path.startswith("issues/comments/"):
            found = [one for one in self.comments if path.endswith(f"/{one['id']}")]
            if not found:
                raise NoAnswer(404)
            found[0]["body"] = payload["body"]
        else:
            raise AssertionError(f"S1: the guard may not write {method} {path}")

    # --- what it may read ---

    def _read(self, path, asked):
        here = f"pulls/{self.number}"
        known = {
            "": lambda: {"default_branch": "main"},
            here: self._pull,
            f"{here}/reviews": lambda: self.reviews,
            f"{here}/commits": self._own_commits,
            f"issues/{self.number}": self._pull,
            f"issues/{self.number}/comments": lambda: self.comments,
            f"issues/{self.number}/labels": self._label_list,
        }
        if path in known:
            return known[path]()
        if path.startswith("issues/comments/"):
            for one in (*self.comments, *self.briefs):
                if path.endswith(f"/{one['id']}"):
                    return one
            raise NoAnswer(404)
        if match := re.fullmatch(r"commits/(.+)/check-runs", path):
            if self.checks_failure:
                raise NoAnswer(self.checks_failure)
            newest = self._commit(match[1]) == self.head
            return {"check_runs": self.checks if newest else REQUIRED}
        return self._read_about_main(path, asked)

    def _own_commits(self):
        if self.partly:
            raise NoAnswer(self.partly)
        return self._commits(self._holds(self.head) - self._holds("main"))

    def _read_about_main(self, path, asked):
        if self.failure:
            raise NoAnswer(self.failure)
        if self.partly and (path.startswith("compare/") or path == "commits"):
            raise NoAnswer(self.partly)
        if match := re.fullmatch(r"compare/(.+?)\.\.\.(.+)", path):
            return self._compare(match[1], match[2])
        if match := re.fullmatch(r"git/trees/(.+)", path):
            return self._file_list(match[1], "recursive" in asked)
        if match := re.fullmatch(r"(?:git/)?commits/(.+)", path):
            return self._one(self._commit(match[1]))
        if path == "commits":
            return self._commits(self._holds(asked.get("sha", "main")))
        if path == "branches/main":
            return {"name": "main", "commit": self._one(self.main)}
        reference = {"ref": "refs/heads/main", "object": {"type": "commit", "sha": self.main}}
        if path in ("git/ref/heads/main", "git/refs/heads/main"):
            return reference
        if path == "git/matching-refs/heads/main":
            return [reference]
        raise AssertionError(f"the stand-in does not know how to answer: GET {path}")

    def _pull(self):
        unknown = self.reads_until_worked_out > 0 or self.failure is not None
        self.reads_until_worked_out = max(0, self.reads_until_worked_out - 1)
        behind = not self._holds("main") <= self._holds(self.head)
        clash = behind and self.clash
        if unknown:
            state = "unknown"
        elif clash:
            state = "dirty"
        else:  # nobody has approved, so it is "blocked" and never "clean"
            state = "behind" if behind and self.up_to_date_required else "blocked"
        return {
            "number": self.number,
            "state": "open",
            "user": {"login": self.author},
            "created_at": self.created_at,
            "body": self.body,
            "labels": self._label_list(),
            "head": {"sha": self.head, "ref": "work"},
            "base": {"sha": self.base_sha, "ref": "main", "repo": {"default_branch": "main"}},
            "mergeable": None if unknown else not clash,
            "mergeable_state": state,
        }

    def _label_list(self):
        return [{"name": name} for name in sorted(self.labels)]

    def _commit(self, name):
        """The commit a name stands for: a branch, with or without its owner, or an id."""
        name = name.rpartition(":")[2].removeprefix("refs/").removeprefix("heads/")
        names = {"main": self.main, "HEAD": self.main, "work": self.head}
        name = names.get(name, name)
        found = [commit for commit in self.history if len(name) >= 7 and commit.startswith(name)]
        if len(found) != 1:
            raise NoAnswer(404)
        return found[0]

    def _holds(self, name):
        """Every commit that the one named contains, itself included."""
        found, left = set(), [self._commit(name)]
        while left:
            commit = left.pop()
            if commit not in found:
                found.add(commit)
                left += [parent for parent in self.history[commit] if parent in self.history]
        return found

    def _one(self, commit):
        tree = {"sha": tree_id(self.files.get(commit, {}))}
        parents = [{"sha": parent} for parent in self.history[commit]]
        return {"sha": commit, "parents": parents, "tree": tree, "commit": {"tree": tree}}

    def _commits(self, commits):
        """Newest first: a commit always holds more than any commit it contains."""
        order = sorted(commits, key=lambda commit: len(self._holds(commit)), reverse=True)
        return [self._one(commit) for commit in order]

    def _compare(self, base, head):
        """Without the changed files: GitHub's own list gives no mode and ends at 300 files."""
        old, new = self._holds(base), self._holds(head)
        ahead, behind = len(new - old), len(old - new)
        status = {(False, False): "identical", (True, False): "ahead", (False, True): "behind"}
        return {
            "status": status.get((ahead > 0, behind > 0), "diverged"),
            "ahead_by": ahead,
            "behind_by": behind,
            "total_commits": ahead,
            "base_commit": self._one(self._commit(base)),
            "merge_base_commit": self._commits(old & new)[0],
            "commits": self._commits(new - old)[::-1],
        }

    def _file_list(self, name, whole):
        """The files of a commit, or of a folder, by either id. As on GitHub, a whole list has the
        folders in it too, and one that is too long is cut and says so."""
        try:
            commits, folder = [self._commit(name)], ""
        except NoAnswer:
            commits, folder = self._find_tree(name)
        if self.files_failure and set(commits) & set(self.no_files_of):
            raise NoAnswer(self.files_failure)
        listed = entries(self.files.get(commits[0], {}), folder, whole)
        paths = [entry["path"] for entry in listed]
        cut = whole and self.cut_after in paths
        if cut:
            listed = listed[: paths.index(self.cut_after) + 1]
        return {"sha": name, "tree": listed, "truncated": cut}

    def _find_tree(self, name):
        for commit, files in self.files.items():
            if tree_id(files) == name:
                same = [one for one, others in self.files.items() if others == files]
                return same, ""
            for entry in entries(files, "", whole=True):
                if entry["type"] == "tree" and entry["sha"] == name:
                    return [commit], f"{entry['path']}/"
        raise NoAnswer(404)


def entries(files, folder="", whole=False):
    """What is in a folder, by name; with `whole`, what is in its folders too."""
    inside = {path.removeprefix(folder) for path in files if path.startswith(folder)}
    found = []
    for name in sorted({path.partition("/")[0] for path in inside}):
        if name in inside:
            mode, sha = files[folder + name]
            kind = "commit" if mode == "160000" else "blob"  # another repository, or a file
            found.append({"path": name, "mode": mode, "type": kind, "sha": sha})
            continue
        sha = tree_id(files, f"{folder}{name}/")
        found.append({"path": name, "mode": "040000", "type": "tree", "sha": sha})
        if whole:
            below = entries(files, f"{folder}{name}/", whole=True)
            found += [one | {"path": f"{name}/{one['path']}"} for one in below]
    return found


def tree_id(files, folder=""):
    """An id that is the same for the same files, and for no others."""
    inside = sorted((path, *one) for path, one in files.items() if path.startswith(folder))
    return file(json.dumps([[path.removeprefix(folder), *one] for path, *one in inside]))[1]


# --- running the guard ------------------------------------------------------------------------

# Each address goes to the stand-in whole, so one that is not the platform's is seen there. So is
# any other way out: another connection, another program, or a file written.
SENT_HERE = """
import os, sys, time, urllib.error, urllib.parse, urllib.request

PORT = 0
HERE = f"http://127.0.0.1:{PORT}/"
real_open = urllib.request.OpenerDirector.open


OTHER_WAYS = ("socket.connect", "subprocess.Popen", "os.system", "os.posix_spawn", "os.exec")


def watch(event, arguments):
    if event == "socket.connect" and arguments[1] == ("127.0.0.1", PORT):
        return
    writes = event == "open" and (arguments[2] or 0) & (os.O_WRONLY | os.O_RDWR)
    if writes or event in OTHER_WAYS:
        way = urllib.request.Request(HERE + urllib.parse.quote(event), method="ANOTHER-WAY-OUT")
        try:
            real_open(urllib.request.build_opener(), way)
        except urllib.error.HTTPError as error:
            error.close()
        raise PermissionError(event)


sys.addaudithook(watch)


def open_here(self, request, data=None, *timeout, **named):
    if isinstance(request, str):
        request = urllib.request.Request(request)
    url = request.full_url
    request.full_url = HERE + urllib.parse.quote(url, safe="")
    try:
        answer = real_open(self, request, data, *timeout, **named)
    except urllib.error.HTTPError as error:
        name = error.headers.get("X-Error")
        if not name:
            raise
        error.close()
        raise urllib.error.URLError("no answer") if name == "URLError" else TimeoutError(name)
    finally:
        request.full_url = url
    answer.url = url
    return answer


urllib.request.OpenerDirector.open = open_here
time.sleep = lambda seconds: None  # a build may wait before it asks again; the tests do not
"""


class Handler(BaseHTTPRequestHandler):
    def _answer(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        with self.server.lock:
            platform, url = self.server.platform, unquote(self.path.removeprefix("/"))
            status, answer, error = platform.over_http(self.command, url, body)
        data = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        if error:
            self.send_header("X-Error", error)
        self.end_headers()
        self.wfile.write(data)

    def __getattr__(self, name):
        """Every method is answered, so that one no guard may use is seen."""
        if name.startswith("do_"):
            return self._answer
        raise AttributeError(name)

    def log_message(self, *arguments):
        """Prints nothing."""


@contextmanager
def serving(platform):
    """The stand-in's port, for one run. What a run leaves behind cannot reach the next one."""
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.platform, server.lock = platform, threading.Lock()
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.005})
        thread.start()
        try:
            yield server.server_address[1]
        finally:
            server.shutdown()
            thread.join()


def recorded():
    """Pull request 343 as GitHub returned it on 22 December at 21:20, six minutes after its
    review, with the commits of its branch and of main."""
    data = json.loads((RECORDED / "main-moved-343.json").read_text(encoding="utf-8"))
    pull = data["pull"]
    labels = [label["name"] for label in pull["labels"]]
    platform = Platform(
        pull["head"]["sha"], data["main"], data["reviews"], labels, data["commits"], pull["number"]
    )
    platform.briefs, platform.checks = data["briefs"], data["checks"]
    platform.body, platform.base_sha = pull["body"], pull["base"]["sha"]
    platform.created_at = pull["created_at"]
    return platform, data


def brought_in_on_23_december():
    """Pull requests 355, 357 and 348 as they were merged: `ready`, then main brought in, and no
    second review. Files that are the same in all four commits are left out of the record."""
    data = json.loads((RECORDED / "main-brought-in.json").read_text(encoding="utf-8"))
    for number, one in data.items():
        platform = Platform(
            one["pull"]["head"]["sha"], one["main"], one["reviews"], (), one["commits"], int(number)
        )
        platform.briefs, platform.checks = one["briefs"], one["checks"]
        platform.body, platform.base_sha = one["pull"]["body"], one["main"]
        platform.created_at = one["pull"]["created_at"]
        platform.files = {
            commit: {path: tuple(version) for path, version in files.items()}
            for commit, files in one["trees"].items()
        }
        yield platform, one["base"]


class CardCase(unittest.TestCase):
    @property
    def line(self):
        """The card line that a test's name gives."""
        found = re.match(r"test_([nes]\d)_", self._testMethodName)
        return found[1].upper() if found else "the stand-in"

    def run_guard(self, platform, program=GUARD):
        """One run, as its own process. A read that failed may end it: what then counts is what it
        left behind."""
        platform.asked.clear()
        environment = {
            name: value
            for name, value in os.environ.items()
            if name not in ("GITHUB_TOKEN", "GITHUB_REPOSITORY", "PR_NUMBER", "PYTHONSAFEPATH")
            and not name.lower().endswith("_proxy")
        }
        asked = ("--pull", str(platform.number), "--repository", REPO)
        with tempfile.TemporaryDirectory() as folder, serving(platform) as port:
            shim = SENT_HERE.replace("PORT = 0", f"PORT = {port}")
            Path(folder, "sitecustomize.py").write_text(shim, encoding="utf-8")
            environment |= {"PYTHONPATH": folder, "PYTHONUTF8": "1"}
            environment |= {"PYTHONDONTWRITEBYTECODE": "1"}
            environment |= {"no_proxy": "*"}
            try:
                done = subprocess.run(
                    [sys.executable, *program, *asked],
                    cwd=ROOT,
                    env=environment,
                    capture_output=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=60,
                )
            except subprocess.TimeoutExpired:
                self.fail(f"{self.line}: the guard did not end")
        said = f"exit {done.returncode}: {done.stderr[-1500:]}"
        self.assertEqual(platform.wrong, [], f"{self.line}: the guard asked what it may not")
        number = platform.number
        self.assertIn(f"pulls/{number}", platform.asked, f"{self.line}: never asked for it. {said}")
        ended = done.returncode == 0
        if platform.fails():  # by its own message, or by the error of the read
            last = (done.stderr.strip().splitlines() or [""])[-1]
            errors = ("loop guard could not finish", "urllib.error.", "TimeoutError")
            ended = ended or last.startswith(errors)
        self.assertTrue(ended, f"{self.line}: the guard failed. {said}")

    def after_a_run(self, *arguments, **settings):
        platform = Platform(*arguments)
        for name, value in settings.items():
            self.assertTrue(hasattr(platform, name), name)
            setattr(platform, name, value)
        self.run_guard(platform)
        return platform

    def assert_not_ready(self, line, platform, case=""):
        self.assertNotIn(
            READY, platform.labels, f"{line}: `{READY}` speaks for unreviewed code. {case}"
        )

    def assert_withheld(self, line, head, main, held, **settings):
        """No `loop:ready` after a review of `head`, which holds the main `held`, now that main is
        at `main`: given or kept, and whichever of the two the review names."""
        for labels in ((), (READY,)):
            for named in (held, main):
                reviews = [review(head, named)]
                platform = self.after_a_run(head, main, reviews, labels, **settings)
                self.assert_not_ready(line, platform)

    def assert_ready(self, line, platform):
        self.assertIn(READY, platform.labels, f"{line}: `{READY}` is missing")

    def assert_says_why(self, line, platform, *clash):
        """Exactly one comment, which says that main has moved and one of `clash`."""
        said = [one["body"].lower() for one in platform.comments]
        self.assertEqual(len(said), 1, f"{line}: one comment says why")
        self.assertIn(MOVED, said[0], f"{line}: the comment says why")
        found = [words for words in (CLASHES, NO_CLASH, UNKNOWN) if words in said[0]]
        self.assertEqual(len(found), 1, f"{line}: the comment says one thing about a clash")
        self.assertIn(found[0], clash, f"{line}: the comment says whether it clashes")

    def assert_does_not_say_moved(self, line, platform):
        for one in platform.comments:
            self.assertNotIn(MOVED, one["body"].lower(), f"{line}: main has not moved")

    def assert_stuck(self, line, platform):
        self.assertIn(STUCK, platform.labels, f"{line}: `{STUCK}` is missing")

    def assert_not_stuck(self, line, platform):
        self.assertNotIn(STUCK, platform.labels, f"{line}: a moved main is not a stuck loop")
        self.assertNotIn(ESCALATED, platform.labels, f"{line}: a moved main is not an escalation")


# Each recording's text, as approved with the card.
APPROVED = {
    "main-moved-343.json": "d7fcd23fd75e6f2275799250f0f07ba0486c52e37049a0131a190ba3da291da1",
    "main-brought-in.json": "25923378d73c4204e7961171639b1fb33269cf47deda4091ffde1d0c20746a15",
}


class StandInTests(CardCase):
    # from the review of the second version
    def test_the_recordings_are_as_approved(self):
        """The build may change this folder, but these two are the card's."""
        for name, wanted in APPROVED.items():
            text = (RECORDED / name).read_text(encoding="utf-8")
            found = hashlib.sha256(text.encode()).hexdigest()
            self.assertEqual(found, wanted, f"the stand-in: {name} was changed")

    def test_it_answers_as_github_did(self):
        platform, data = recorded()
        head = platform.head
        for asked, one, other in (("main...head", "main", head), ("head...main", head, "main")):
            answer = platform.call("GET", f"compare/{one}...{other}")
            answer["merge_base_commit"] = {"sha": answer["merge_base_commit"]["sha"]}
            real = data["compare"][asked]
            self.assertEqual({key: answer[key] for key in real}, real, asked)
        answer = platform.call("GET", "pulls/343")
        for key in ("mergeable", "mergeable_state", "state", "labels"):
            self.assertEqual(answer[key], data["pull"][key], key)

    def test_every_way_to_ask_for_main_agrees(self):
        platform = Platform(WORK, MAIN_2, [])
        self.assertEqual(platform.call("GET", "branches/main")["commit"]["sha"], MAIN_2)
        self.assertEqual(platform.call("GET", "git/ref/heads/main")["object"]["sha"], MAIN_2)
        self.assertEqual(platform.call("GET", "commits/main")["sha"], MAIN_2)
        self.assertEqual(platform.call("GET", "commits?sha=main&per_page=1")[0]["sha"], MAIN_2)
        self.assertEqual(platform.call("GET", "pulls/500")["mergeable_state"], "behind")

    def test_a_read_it_does_not_know_fails_by_name(self):
        with self.assertRaisesRegex(AssertionError, "does not know .* pulls/500/unheard-of"):
            Platform(WORK, MAIN_1, []).call("GET", "pulls/500/unheard-of")

    def test_a_run_that_asks_for_nothing_or_goes_another_way_fails(self):
        """So a guard that did nothing cannot pass a test that expects no write."""
        with self.assertRaisesRegex(AssertionError, "never asked for it"):
            self.run_guard(Platform(WORK, MAIN_1, []), ("-c", "print('all is well')"))
        for program in (
            "import socket; socket.create_connection(('127.0.0.1', 9))",
            "import subprocess; subprocess.run(['gh', 'pr', 'merge'])",
            "import urllib.request as r; r.urlopen('https://example.com/')",
            "import os, tempfile; tempfile.TemporaryFile()",
            f"import urllib.request as r; r.urlopen(r.Request('{API}/merges', method='MERGE'))",
        ):
            with self.assertRaisesRegex(AssertionError, "asked what it may not"):
                self.run_guard(Platform(WORK, MAIN_1, []), ("-c", program))


class NeverReadyTests(CardCase):
    """N1 to N4: `loop:ready` on code that nobody reviewed."""

    @unittest.expectedFailure
    def test_n1_main_moved_while_the_review_was_under_way(self):
        platform = self.after_a_run(WORK, MAIN_2, [review(WORK, MAIN_1)])
        self.assert_not_ready("N1", platform)

    @unittest.expectedFailure
    def test_n1_main_moved_after_the_review(self):
        platform = self.after_a_run(WORK, MAIN_2, [review(WORK, MAIN_1)], [READY])
        self.assert_not_ready("N1", platform)

    @unittest.expectedFailure
    def test_n1_main_moved_and_it_clashes(self):
        self.assert_withheld("N1", WORK, MAIN_2, MAIN_1, clash=True)

    @unittest.expectedFailure
    def test_n1_main_moved_twice_and_was_brought_in_once(self):
        self.assert_withheld("N1", WITH_2, MAIN_3, MAIN_2, base_sha=MAIN_2)

    @unittest.expectedFailure
    def test_n1_main_was_replaced_by_another_commit(self):
        self.assert_withheld("N1", WORK, REPLACED, MAIN_1)

    @unittest.expectedFailure
    def test_n1_the_platforms_own_check_is_off(self):
        self.assert_withheld("N1", WORK, MAIN_2, MAIN_1, up_to_date_required=False)

    @unittest.expectedFailure
    def test_n1_the_pull_request_shows_a_newer_base_than_its_commit_holds(self):
        self.assert_withheld("N1", WORK, MAIN_2, MAIN_1, base_sha=MAIN_2)

    @unittest.expectedFailure
    def test_n2_main_could_not_be_read(self):
        for failure in FAILURES:
            self.assert_withheld("N2", WORK, MAIN_2, MAIN_1, failure=failure)
            platform = self.after_a_run(
                WORK, MAIN_2, [review(WORK, MAIN_1)], [READY], failure=failure
            )
            for one in platform.comments:
                self.assertNotIn(NO_CLASH, one["body"].lower(), "N2: nothing shows that")
            self.assert_does_not_say_moved("N5", platform)

    # from the review
    @unittest.expectedFailure
    def test_n2_main_was_read_but_the_comparison_could_not_be(self):
        for failure in FAILURES:
            for labels in ((), (READY,)):
                for named in (MAIN_1, MAIN_2):
                    platform = Platform(WORK, MAIN_2, [review(WORK, named)], labels)
                    platform.partly = failure
                    platform.up_to_date_required = False  # so `mergeable_state` says nothing
                    self.run_guard(platform)
                    self.assert_not_ready("N2", platform)

    @unittest.expectedFailure
    def test_n2_the_merge_is_not_worked_out_yet(self):
        reviews = [review(WORK, MAIN_1)]
        platform = self.after_a_run(WORK, MAIN_2, reviews, [READY], reads_until_worked_out=99)
        self.assert_not_ready("N2", platform)
        self.assert_says_why("N2", platform, UNKNOWN)

    @unittest.expectedFailure
    def test_n2_a_merge_not_worked_out_is_asked_again(self):
        reviews = [review(WORK, MAIN_1)]
        settings = {"clash": True, "reads_until_worked_out": 1}
        platform = self.after_a_run(WORK, MAIN_2, reviews, [READY], **settings)
        self.assert_says_why("N2", platform, UNKNOWN, CLASHES)
        self.run_guard(platform)
        self.assert_says_why("N2", platform, CLASHES)

    @unittest.expectedFailure
    def test_n3_the_review_names_a_newer_main_than_its_commit_holds(self):
        for labels in ((), (READY,)):
            platform = self.after_a_run(WORK, MAIN_2, [review(WORK, MAIN_2)], labels)
            self.assert_not_ready("N3", platform)


class NamedMainTests(CardCase):
    """N4, by decision 1: the review names its main."""

    @unittest.expectedFailure
    def test_n4_the_review_names_an_older_main(self):
        platform = self.after_a_run(WITH_2, MAIN_2, [review(WITH_2, MAIN_1)], base_sha=MAIN_2)
        self.assert_not_ready("N4", platform)

    @unittest.expectedFailure
    def test_n4_main_was_moved_back(self):
        reviews = [review(WITH_2, MAIN_2)]
        platform = self.after_a_run(WITH_2, MAIN_1, reviews, [READY], base_sha=MAIN_2)
        self.assert_not_ready("N4", platform)

    @unittest.expectedFailure
    def test_n4_the_review_names_no_main_that_can_be_read(self):
        for named in (None, "", "main", "f" * 40):
            for labels in ((), (READY,)):
                reviews = [review(WORK, named)]
                platform = self.after_a_run(WORK, MAIN_1, reviews, labels)
                self.assert_not_ready("N4", platform)
                self.assert_does_not_say_moved("N5", platform)
                said = " ".join(one["body"] for one in platform.comments)
                self.assertIn("main-reviewed", said, "N4: the comment names the field")


class BroughtInTests(CardCase):
    """N8, by decision 7: when only main was added, the label comes back without a second review,
    and only if every condition is shown. These pass today, when it never comes back."""

    def assert_waits(self, case, platform, labels=((), (READY,))):
        """The label is neither given nor kept."""
        for before in labels:
            platform.labels = set(before)
            self.run_guard(platform)
            self.assert_not_ready("N8", platform, case)

    def caught_up(self, *reviews, head=WITH_2, main=MAIN_2, **files):
        """Main brought in after a ready review of WORK. `files` changes a commit's files."""
        platform = Platform(head, main, reviews or [review(WORK, MAIN_1)])
        platform.base_sha = main
        platform.files = FILES | {globals()[name]: found for name, found in files.items()}
        return platform

    def test_n8_a_file_is_not_as_a_clean_merge_leaves_it(self):
        ours, theirs, clean = FILES[WORK], FILES[MAIN_2], FILES[WITH_2]
        for case, change in {
            "a line more in its own file": {"src/feature.py": file("a, and more")},
            "a line more in main's file": {"docs/guide.md": file("2, and more")},
            "a file that neither changed": {"src/util.py": file("more")},
            "a file more": {"src/more.py": file("more")},
            "main's change left out": {"docs/guide.md": ours["docs/guide.md"]},
            "main's new file left out": {"src/new.py": None},
            "a file that main deleted, kept": {"docs/old.md": ours["docs/old.md"]},
            "its own change lost": {"src/app.py": theirs["src/app.py"]},
            "its own new file lost": {"src/feature.py": None},
            "a file that can now be run": {"src/util.py": file("src/util.py", "100755")},
            "another repository more": {"vendor/tool": file("more", "160000")},
            "beside the task notes": {".clerk/state.md": file("more")},
            "a folder named almost like the task notes'": {".clerk/stateful/a.md": file("more")},
            "the clerk's own settings": {".clerk/config.toml": file("more")},
            "a folder like the task notes' elsewhere": {"src/.clerk/state/a.py": file("more")},
        }.items():
            self.assert_waits(case, self.caught_up(WITH_2=edited(clean, change)))
        self.assert_waits("a fix after the merge", self.caught_up(head=FIXED))

    def test_n8_main_and_the_pull_request_changed_the_same_file(self):
        before, ours, theirs = FILES[MAIN_1], FILES[WORK], FILES[MAIN_2]
        both = {"src/app.py": file("both")}
        for case, own, mains, result in (
            ("both changed it, merged", {}, both, both),
            ("both changed it, ours kept", {}, both, {}),
            ("both changed it, main's kept", {}, both, {"src/app.py": file("both")}),
            ("both made the same change", both, both, both),
            ("both deleted it", {"docs/old.md": None}, {}, {}),
            ("both added it", {}, {"src/feature.py": file("main's")}, {}),
            ("main deleted what we changed", {}, {"src/app.py": None}, {}),
            ("we deleted what main changed", {"docs/guide.md": None}, {}, {"docs/guide.md": None}),
        ):
            work, main = edited(ours, own), edited(theirs, mains)
            merged = edited(brought_in(work, before, main), {"src/app.py": work["src/app.py"]})
            merged = edited(merged, {"src/feature.py": work["src/feature.py"]} | result)
            self.assert_waits(case, self.caught_up(WORK=work, MAIN_2=main, WITH_2=merged))

    def test_n8_a_required_check_is_not_shown_to_have_passed(self):
        first, others = REQUIRED[0], REQUIRED[1:]
        for case, checks in {
            "failed": [first | {"conclusion": "failure"}, *others],
            "skipped": [first | {"conclusion": "skipped"}, *others],
            "cancelled": [first | {"conclusion": "cancelled"}, *others],
            "still running": [first | {"status": "in_progress", "conclusion": None}, *others],
            "not there yet": others,
            "none there yet": [],
        }.items():
            platform = self.caught_up()
            platform.checks = checks
            self.assert_waits(f"a check: {case}", platform)
        # As today, a run that cannot read the checks ends there, so a label that is there stays.
        for failure in FAILURES:
            platform = self.caught_up()
            platform.checks_failure = failure
            self.assert_waits(f"the checks could not be read: {failure}", platform, [()])

    def test_n8_a_list_of_files_is_cut_short(self):
        """What differs is past the end of every list, so only the word `truncated` shows it."""
        never_reviewed = edited(FILES[WITH_2], {"src/util.py": file("never reviewed")})
        platform = self.caught_up(WITH_2=never_reviewed)
        platform.cut_after = "src/app.py"
        self.assert_waits("cut short", platform)

    def test_n8_a_list_of_files_could_not_be_read(self):
        each = (MAIN_1, WORK, MAIN_2, WITH_2)
        for unread in (*((one,) for one in each), each):  # four empty lists would look clean
            for failure in FAILURES:
                platform = self.caught_up()
                platform.files_failure, platform.no_files_of = failure, unread
                self.assert_waits(
                    f"the files of {[one[:7] for one in unread]}: {failure}", platform
                )
        for failure in FAILURES:
            platform = self.caught_up()
            platform.partly = failure
            self.assert_waits(f"the comparison: {failure}", platform)

    def test_n8_main_moved_again_or_was_replaced(self):
        self.assert_waits("main moved again", self.caught_up(main=MAIN_3))
        notes = edited(FILES[MAIN_2], {OTHER_NOTES: file("more")})
        for case, files in (("by task notes alone", notes), ("by nothing", FILES[MAIN_2])):
            self.assert_waits(f"moved again {case}", self.caught_up(main=MAIN_3, MAIN_3=files))
        # The review's main, which the commit still holds, is no longer part of main.
        self.assert_waits("replaced", self.caught_up(head=WITH_REPLACED, main=REPLACED))

    # from the review of the second version
    def test_n8_the_new_commit_does_not_hold_the_reviewed_one(self):
        """It has the files of a clean merge, but the reviewed commit is not in it, so nothing
        shows that a request made on it came before the review."""
        ready = review(WORK, MAIN_1)
        for case, reviews in (
            ("made again on main", [ready]),
            ("and the owner asked on it", [owners_request(REBASED, 9), ready]),
        ):
            self.assert_waits(case, self.caught_up(*reviews, head=REBASED))

    def test_n8_there_is_no_ready_review_to_go_by(self):
        ready = review(WORK, MAIN_1)
        for case, reviews in {
            "a later one asks for changes": [ready, changes(WORK, MAIN_1, "1", 11)],
            "a later one cannot be read": [ready, ready | {"id": 11, "body": "It looks wrong."}],
            "it was dismissed": [ready | {"state": "DISMISSED"}],
            "somebody else's": [ready | {"user": {"login": "somebody"}}],
            "its block names another commit": [review(WORK, MAIN_1, head_reviewed=PUSHED)],
            "it names no main": [review(WORK, None)],
            "it names a shortened commit": [review(WORK, MAIN_1[:7])],
            "it names a branch": [review(WORK, "main")],
            "it names an older main than it holds": [review(WORK, MAIN_0)],
            "it names a newer main than it holds": [review(WORK, MAIN_2)],
            "the owner asked for changes after it": [ready, owners_request(WORK, 11)],
            "the owner asked for changes on its commit": [owners_request(WORK, 9), ready],
            "the loop was stuck before it": [
                changes(WORK, MAIN_1, "1", 8),
                changes(WORK, MAIN_1, "1", 9),
                ready,
            ],
        }.items():
            self.assert_waits(case, self.caught_up(*reviews))
        # The owner asked on a commit that already held the reviewed one, whose review came late.
        late = [owners_request(WITH_2, 9), ready]
        self.assert_waits("the owner asked on this commit", self.caught_up(*late))
        platform = self.caught_up(*late, head=AGAIN_3, main=MAIN_3)
        self.assert_waits("the owner asked on a commit since", platform)
        platform = self.caught_up()
        platform.reviews, platform.comments = [], [comment(901, ready["body"])]
        self.assert_waits("a comment, not a review", platform)


class CountingTests(CardCase):
    """N5, N6 and E4: a moved main is not a stuck loop, and hides none."""

    @unittest.expectedFailure
    def test_n5_a_moved_main_is_said_once_and_is_not_a_stuck_loop(self):
        for clash, words in ((False, NO_CLASH), (True, CLASHES)):
            reviews = [review(WORK, MAIN_1)]
            platform = self.after_a_run(WORK, MAIN_2, reviews, [READY], clash=clash)
            self.assert_says_why("N5", platform, words)
            self.assert_not_stuck("N5", platform)
            before = len(platform.writes)
            self.run_guard(platform)
            self.assertEqual(platform.writes[before:], [], "N5: a second run repeats nothing")

    @unittest.expectedFailure
    def test_n5_main_moves_again_and_there_is_still_one_comment(self):
        platform = self.after_a_run(WORK, MAIN_2, [review(WORK, MAIN_1)], [READY])
        platform.main = MAIN_3
        self.run_guard(platform)
        self.assert_says_why("N5", platform, NO_CLASH)
        self.assert_not_stuck("N5", platform)
        # The same after one catch-up, and whether or not its checks have run.
        for checks in (REQUIRED, []):
            reviews = [review(WORK, MAIN_1)]
            platform = self.after_a_run(WITH_2, MAIN_3, reviews, [READY], checks=checks)
            self.assert_says_why("N5", platform, NO_CLASH)
            self.assert_not_stuck("N5", platform)

    # from the review of the second version
    @unittest.expectedFailure
    def test_n5_main_moved_is_said_whatever_was_pushed_since(self):
        platform = self.after_a_run(PUSHED, MAIN_2, [review(WORK, MAIN_1)], [READY])
        self.assert_not_ready("N5", platform)
        self.assert_says_why("N5", platform, NO_CLASH)

    def test_n6_a_third_review_that_asks_for_changes_still_stops_the_loop(self):
        reviews = [
            changes(WORK, MAIN_1, "2", 10),
            changes(PUSHED, MAIN_1, "1", 11),
            review(WITH_2, MAIN_2, hour=12),
            changes(WITH_3, MAIN_3, "1", 13),
        ]
        self.assert_stuck("N6", self.after_a_run(WITH_3, MAIN_3, reviews))

    def test_n6_between_two_reviews_that_ask_for_changes_the_count_must_still_fall(self):
        reviews = [changes(WORK, MAIN_1, "1", 10), changes(WITH_2, MAIN_2, "1", 11)]
        self.assert_stuck("N6", self.after_a_run(WITH_2, MAIN_2, reviews))
        # E4 excuses the first review after main came in, and no later one.
        reviews = [review(WORK, MAIN_1), changes(WITH_2, MAIN_2, "1", 11)]
        reviews.append(changes(FIXED, MAIN_2, "1", 12))
        self.assert_stuck("N6", self.after_a_run(FIXED, MAIN_2, reviews))

    def test_n6_a_fault_after_ready_with_no_new_main_is_as_today(self):
        reviews = [review(WORK, MAIN_1), changes(PUSHED, MAIN_1, "1", 11)]
        self.assert_stuck("N6", self.after_a_run(PUSHED, MAIN_1, reviews))

    def test_n6_naming_a_new_main_does_not_bring_it_in(self):
        reviews = [review(WORK, MAIN_1), changes(PUSHED, MAIN_2, "1", 11)]
        self.assert_stuck("N6", self.after_a_run(PUSHED, MAIN_2, reviews))

    # from the review
    def test_n6_bringing_main_in_later_does_not_excuse_an_earlier_fault(self):
        reviews = [review(WORK, MAIN_1), changes(PUSHED, MAIN_1, "1", 11)]
        platform = self.after_a_run(PUSHED, MAIN_2, reviews)
        self.assert_stuck("N6", platform)
        platform.head = PUSHED_WITH_2
        self.run_guard(platform)
        self.assert_stuck("N6", platform)
        platform.reviews.append(review(PUSHED_WITH_2, MAIN_2, hour=12))
        self.run_guard(platform)
        self.assert_stuck("N6", platform)
        self.assert_not_ready("N6", platform)

    def test_n6_a_history_that_could_not_be_read_excuses_nothing(self):
        for failure in FAILURES:
            reviews = [review(WORK, MAIN_1), changes(PUSHED, MAIN_1, "1", 11)]
            platform = Platform(PUSHED, MAIN_2, reviews, [STUCK, "loop:round-1"])
            platform.partly = failure
            self.run_guard(platform)
            self.assert_stuck("N6", platform)

    @unittest.expectedFailure
    def test_e4_a_fault_found_after_main_was_brought_in_is_an_ordinary_fix_round(self):
        reviews = [review(WORK, MAIN_1), changes(WITH_2, MAIN_2, "1", 11)]
        platform = self.after_a_run(WITH_2, MAIN_2, reviews, base_sha=MAIN_2)
        self.assert_not_stuck("E4", platform)
        self.assertIn("loop:round-1", platform.labels, "E4: it counts as a fix round")
        platform.head = FIXED
        platform.reviews.append(review(FIXED, MAIN_2, hour=12))
        self.run_guard(platform)
        self.assert_ready("E4", platform)


class NowAndAfterTests(CardCase):
    @unittest.expectedFailure
    def test_n7_the_comment_names_no_product(self):
        platform = self.after_a_run(WORK, MAIN_2, [review(WORK, MAIN_1)], [READY])
        self.assert_says_why("N7", platform, NO_CLASH)
        for product in ("github", "gitlab", "claude", "copilot", "kiro"):
            self.assertNotIn(product, platform.comments[0]["body"].lower(), "N7: a product")

    @unittest.expectedFailure
    def test_e1_pull_request_343(self):
        for labelled in (False, True):
            platform, _ = recorded()
            if not labelled:  # as at 21:14, when the review arrived
                platform.labels.clear()
            self.run_guard(platform)
            self.assert_not_ready("E1", platform)
            self.assert_says_why("E1", platform, NO_CLASH)

    @unittest.expectedFailure
    def test_e2_main_moves_and_nobody_pushes(self):
        platform = self.after_a_run(WORK, MAIN_1, [review(WORK, MAIN_1)])
        self.assert_ready("E2", platform)
        self.assert_does_not_say_moved("E2", platform)
        platform.main = MAIN_2
        self.run_guard(platform)
        self.assert_not_ready("E2", platform)
        self.assert_says_why("E2", platform, NO_CLASH)

    def test_e3_a_new_review_of_the_new_commit_gives_it_back(self):
        """Passes today, and shows that the rule can still say yes."""
        reviews = [review(WORK, MAIN_1), review(WITH_2, MAIN_2, hour=11)]
        for base in (MAIN_1, MAIN_2):  # whichever the pull request shows
            platform = self.after_a_run(WITH_2, MAIN_2, reviews, base_sha=base)
            self.assert_ready("E3", platform)
            self.assert_does_not_say_moved("E3", platform)

    @unittest.expectedFailure
    def test_e3_the_whole_way_round(self):
        """By decision 7, without a second review: only main was added, and cleanly."""
        platform = self.after_a_run(WORK, MAIN_2, [review(WORK, MAIN_1)], [READY])
        self.assert_says_why("E3", platform, NO_CLASH)
        platform.head, platform.checks = WITH_2, []
        self.run_guard(platform)
        self.assert_not_ready("E3", platform)
        platform.checks = REQUIRED
        self.run_guard(platform)
        self.assertEqual(platform.labels, {READY}, "E3: ready, and no round is counted")
        self.assert_does_not_say_moved("E3", platform)
        self.assertEqual(len(platform.comments), 1, "E3: still one comment")

    @unittest.expectedFailure
    def test_e3_the_whole_way_round_with_a_review(self):
        """The same file changed on both sides, so the new commit waits for its own review."""
        both = {"src/app.py": file("both")}
        files = {MAIN_2: edited(FILES[MAIN_2], both), WITH_2: edited(FILES[WITH_2], both)}
        settings = {"files": FILES | files}
        platform = self.after_a_run(WORK, MAIN_2, [review(WORK, MAIN_1)], [READY], **settings)
        self.assert_says_why("E3", platform, NO_CLASH)
        platform.head = WITH_2
        self.run_guard(platform)
        self.assert_not_ready("E3", platform)
        self.assert_does_not_say_moved("E3", platform)
        platform.reviews.append(review(WITH_2, MAIN_2, hour=11))
        self.run_guard(platform)
        self.assert_ready("E3", platform)
        self.assert_does_not_say_moved("E3", platform)
        self.assertEqual(len(platform.comments), 1, "E3: still one comment")

    @unittest.expectedFailure
    def test_e3_only_main_was_added_and_cleanly(self):
        for case, reviewed, held, head, main in (
            ("once", WORK, MAIN_1, WITH_2, MAIN_2),
            ("the review's commit had main brought in too", FIXED, MAIN_2, WITH_3, MAIN_3),
            ("twice since the review", WORK, MAIN_1, AGAIN_3, MAIN_3),
            ("then a commit of task notes", WORK, MAIN_1, NOTED, MAIN_2),
        ):
            for base in (held, main):  # whichever the pull request shows
                platform = self.after_a_run(head, main, [review(reviewed, held)], base_sha=base)
                self.assertEqual(platform.labels, {READY}, f"E3: {case}")
                self.assert_does_not_say_moved("E3", platform)
        files = dict(FILES)
        for commit, text in ((WORK, "ours"), (MAIN_2, "main's"), (WITH_2, "neither")):
            files[commit] = edited(files[commit], {OTHER_NOTES: file(text)})
        platform = self.after_a_run(WITH_2, MAIN_2, [review(WORK, MAIN_1)], files=files)
        self.assertEqual(platform.labels, {READY}, "E3: task notes changed on both sides")

    @unittest.expectedFailure
    def test_e3_pull_requests_355_357_and_348(self):
        """Their reviews were written before the field existed, so they name no main, and give no
        label (N4). With the main that each commit holds written in, they do. #348 was stuck: the
        same count twice in a row. It stays so (N6), and only its newest review alone gives it."""
        for platform, held in brought_in_on_23_december():
            number, newest = platform.number, platform.reviews[-1]
            self.run_guard(platform)
            self.assert_not_ready("N4", platform, number)
            newest["body"] = newest["body"].replace(
                "\nverdict: ready", f"\nmain-reviewed: {held}\nverdict: ready"
            )
            if number == 348:
                self.run_guard(platform)
                self.assert_stuck("N6", platform)
                self.assert_not_ready("N6", platform, number)
                platform.reviews = [newest]
            self.run_guard(platform)
            self.assertIn(READY, platform.labels, f"E3: pull request {number}")

    @unittest.expectedFailure
    def test_e3_catching_up_again_and_again_uses_no_fix_round(self):
        """By decision 3 every loop does this at each merge, so it is the ordinary way."""
        platform = self.after_a_run(WORK, MAIN_1, [review(WORK, MAIN_1)])
        steps = ((WITH_2, MAIN_2), (WITH_3, MAIN_3), (WITH_4, MAIN_4), (WITH_5, MAIN_5))
        for hour, (head, main) in enumerate(steps, start=11):
            platform.main = main
            self.run_guard(platform)
            self.assert_not_ready("E3", platform)
            platform.head = head
            platform.reviews.append(review(head, main, hour=hour))
            self.run_guard(platform)
            self.assertEqual(platform.labels, {READY}, "E3: ready, and no round is counted")
            self.assert_does_not_say_moved("E3", platform)


class StaysTests(CardCase):
    def test_s1_a_push_takes_the_label_off(self):
        platform = self.after_a_run(PUSHED, MAIN_1, [review(WORK, MAIN_1)], [READY])
        self.assert_not_ready("S1", platform)

    def test_s1_so_does_a_push_of_task_notes_when_main_has_not_moved(self):
        platform = self.after_a_run(ONLY_NOTED, MAIN_1, [review(WORK, MAIN_1)], [READY])
        self.assert_not_ready("S1", platform)

    def test_s1_checks_that_failed_keep_it_off(self):
        failed = [*REQUIRED[1:], REQUIRED[0] | {"conclusion": "failure"}]
        platform = self.after_a_run(WORK, MAIN_1, [review(WORK, MAIN_1)], [READY], checks=failed)
        self.assert_not_ready("S1", platform)

    def test_s2_a_pull_request_that_was_not_ready_hears_nothing(self):
        for reviews, labels in (([], set()), ([changes(WORK, MAIN_1, "1", 10)], {"loop:round-1"})):
            platform = self.after_a_run(WORK, MAIN_2, reviews)
            self.assertEqual((platform.labels, platform.comments), (labels, []), "S2")

    def test_s2_a_persons_own_pull_request_hears_nothing(self):
        platform = self.after_a_run(WORK, MAIN_2, [], author="somebody", body="My own change.")
        self.assertEqual(platform.writes, [], "S2")

    def test_s1_any_other_write_fails_the_test(self):
        for method, path in (
            ("PUT", "pulls/500/merge"),
            ("PUT", "pulls/500/update-branch"),
            ("POST", "pulls/500/reviews"),
            ("DELETE", "issues/comments/1"),
        ):
            with self.assertRaisesRegex(AssertionError, f"S1: .* {method} {path}"):
                Platform(WORK, MAIN_1, []).call(method, path, {})


if __name__ == "__main__":
    unittest.main()
