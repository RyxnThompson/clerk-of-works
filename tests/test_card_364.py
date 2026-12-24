"""The card for issue #364 (work/364/card.md), as tests. Each fails today because there is no
`tools.main_check`; the marks come off in the pull request that builds it.

Each test makes a small repository in a temporary folder and a stand-in for GitHub on this machine
(127.0.0.1), and runs the command as its own process. Nothing here imports the code under test or
reaches the network. What only GitHub can show is in the card's set-up list, not here."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import tomllib
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import NamedTuple
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "tools" / "main_check"
until_built = unittest.expectedFailure

# The fixed words on the card. A test reads no others.
PASSES, REFUSED = "passes:", "refused:"
WAITING, COULD_NOT = "waiting for a person:", "could not judge:"
NOTHING = "nothing posted:"  # none was due, and none was made
EXITS = {NOTHING: 0, PASSES: 0, REFUSED: 3, WAITING: 4, COULD_NOT: 6}
CONCLUSIONS = {PASSES: "success", REFUSED: "failure", WAITING: "action_required"}
CONCLUSIONS |= {COULD_NOT: "failure"}
NOT_SHOWN, CAN_FAKE = "Not shown:", "can fake a pass"
# The kinds of change a person decides on. The title names each that is there.
CHECKS, JUDGE = "what defines the checks", "the judge's own code"
TESTS, CLAIMS = "existing tests", "accepted findings"
BY_HAND = {"GITHUB_EVENT_NAME": "workflow_dispatch", "DECIDED": "true"}

# Names no real project uses, so that a name written into the code is found out.
REPOSITORY, CHECK, OWN_APP, ACTIONS = "some-org/some-project", "the-decider", 4242, 15368
PERSON, SECOND, AGENT, BRANCH = "a-person", "a-second", "an-agent", "trunk"
SETTINGS = f"""
check = "{CHECK}"
app = {OWN_APP}
branch = "{BRANCH}"
people = ["{PERSON}", "{SECOND}"]
reads = ["reader"]
runs = ["suite"]
defining = ["ci/**", "lock.toml"]
judge = ["judge/**"]
tests = ["checks/**"]
claims = ["Finding-Accepted"]
"""
READ_KEY, CHECK_KEY = "stand-in-for-reading", "stand-in-for-the-app"
FILES = {"ci/build.yml": "a", "lock.toml": "a", "checks/test_a.py": "a", "src/a.py": "a"}
NUMBER = 7

# The card's second version: comments that can hide a finding.
HIDES = "comments that can hide a finding"
SCANNERS, CLERKS, UNDER = "the scanner's", "Clerk's own", "new code under it"
# Put together here, so that this file holds no marker and no secret.
SHORT, SECRET_MARK = "no" + "sem", "clerk:" + "allow-secret"
LONG = SHORT + "grep"
OLD_S = SHORT.replace("s", "\u017f")  # an old letter s: the scanner takes it, `lower()` does not
FLAW = "danger(1)"
FILLER = [f"line_{n} = {n}" for n in range(6)]


def text_of(*lines: str) -> str:
    return "\n".join(lines) + "\n"


def jobs(**results: str) -> str:
    """What `toJSON(needs)` gives a job."""
    results = {"reader": "success", "suite": "success"} | results
    return json.dumps({name: {"result": was, "outputs": {}} for name, was in results.items()})


# When our own check said that a person is awaited, and when that person answered.
NAMED, ANSWERED = "2026-01-01T10:00:00Z", "2026-01-01T10:00:01Z"


def review(state: str, commit: str, who: str = PERSON, at: str = ANSWERED) -> dict:
    answer = {"user": {"login": who}, "state": state, "commit_id": commit, "body": ""}
    return answer | {"submitted_at": at}


class Repo:
    """`main` holds FILES. `change()` commits on top of it, by plumbing, so any name will do."""

    def __init__(self, test: unittest.TestCase) -> None:
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        test.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT", "CLERK"))}
        self.env |= {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        for who in ("AUTHOR", "COMMITTER"):
            self.env |= {f"GIT_{who}_NAME": "T", f"GIT_{who}_EMAIL": "t@example.invalid"}
        self.git("init", "-q", "-b", BRANCH)
        self.git("config", "core.protectNTFS", "false")
        self.main = self.change(FILES, parent="")

    def git(self, *command: str, text: bytes = b"") -> str:
        done = subprocess.run(
            ["git", *command], cwd=self.root, env=self.env, input=text, capture_output=True
        )
        if done.returncode:
            raise RuntimeError(done.stderr.decode())
        return done.stdout.decode().strip()

    def change(
        self,
        files: dict[str, str | None],
        parent: str | None = None,
        mode: str = "100644",
        message: str = "change",
    ) -> str:
        """A commit on `parent` (main, unless named) with these files. None deletes one."""
        parent = self.main if parent is None else parent
        self.git("read-tree", *([parent] if parent else ["--empty"]))
        for name, text in files.items():
            kind, blob = "0", "0" * 40
            if text is not None:
                kind = mode
                blob = self.git("hash-object", "-w", "--stdin", text=text.encode())
            line = f"{kind} {blob}\t{name}\0".encode()
            self.git("update-index", "-z", "--index-info", text=line)
        parents = ["-p", parent] if parent else []
        commit = self.git("commit-tree", self.git("write-tree"), *parents, "-m", message)
        self.git("update-ref", "refs/heads/kept-" + commit[:12], commit)
        return commit


class GitHub:
    """A stand-in that answers four addresses, keeps what it was asked, and can break one."""

    def __init__(self, test: unittest.TestCase, commit: str, base: str = BRANCH) -> None:
        self.reviews: list[dict] = []
        self.checks: list[dict] = []
        self.posted: list[dict] = []
        self.asked: list[tuple[str, str, str]] = []
        self.broken: dict[str, str] = {}
        repo = {"full_name": REPOSITORY}
        self.pulls = [
            {
                "number": NUMBER,
                "state": "open",
                "user": {"login": AGENT},
                "head": {"sha": commit, "ref": "a-branch", "repo": repo},
                "base": {"ref": base, "sha": "0" * 40, "repo": repo},
            }
        ]
        server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        test.addCleanup(server.server_close)
        test.addCleanup(server.shutdown)
        self.address = f"http://127.0.0.1:{server.server_port}"

    def answer(self, method: str, path: str, query: dict, body: bytes) -> tuple[int, object]:
        """Checks: `filter` as GitHub has it (the newest of each, unless `all`), and no other."""
        page = slice(100 * (int(query.get("page", ["1"])[0]) - 1), None)
        if (method, path) == ("POST", "check-runs"):
            self.posted.append(json.loads(body))
            return 201, {"id": 99}
        if method == "GET" and path == "pulls":
            base = query.get("base", [None])[0]
            state = query.get("state", ["open"])[0]
            found = [p for p in self.pulls if base in (None, p["base"]["ref"])]
            return 200, [p for p in found if state in ("all", p["state"])][page][:100]
        if method == "GET" and path == f"pulls/{NUMBER}/reviews":
            return 200, self.reviews[page][:100]
        if method == "GET" and re.fullmatch(r"commits/[0-9a-f]{40}/check-runs", path):
            newest = {(c["app"]["id"], c["name"]): c for c in self.checks}.values()
            checks = self.checks if query.get("filter") == ["all"] else list(newest)
            return 200, {"total_count": len(checks), "check_runs": checks[page][:100]}
        return 404, {"message": "Not Found"}

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        github = self

        class Handler(BaseHTTPRequestHandler):
            def handle_any(self) -> None:
                parts = urlsplit(self.path)
                path = parts.path.removeprefix(f"/repos/{REPOSITORY}/")
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                key = (self.headers.get("Authorization") or "").split(" ")[-1]
                github.asked.append((self.command, path, key))
                how = next((how for part, how in github.broken.items() if part in path), "")
                if how == "hangs up":
                    self.close_connection = True
                    return
                status, answer = 502, {"message": "Bad Gateway"}
                if how != "502":
                    status, answer = github.answer(self.command, path, parse_qs(parts.query), body)
                text = b"[{" if how == "half an answer" else json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(text)))
                self.end_headers()
                self.wfile.write(text)

            do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = handle_any

            def log_message(self, *_: object) -> None:
                """Say nothing."""

        return Handler


class Said(NamedTuple):
    exit: int
    lines: list[str]
    text: str


class CardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Repo(self)

    def pull(self, files: dict[str, str | None] | None = None, **how: str) -> tuple[str, GitHub]:
        """A pull request with these files changed: an ordinary change, unless told."""
        commit = self.repo.change({"src/a.py": "b"} if files is None else files, **how)
        return commit, GitHub(self, commit)

    def run_it(self, commit: str, github: GitHub, *options: str, **env: str) -> Said:
        settings = self.repo.root / "settings.toml"
        settings.write_text(SETTINGS, encoding="utf-8")
        keep = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE")
        whole = {name: os.environ[name] for name in keep if name in os.environ}
        whole |= {"PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(ROOT / "src")}
        whole |= {"GITHUB_API_URL": github.address, "GITHUB_REPOSITORY": REPOSITORY}
        whole |= {"GITHUB_TOKEN": READ_KEY, "CHECK_TOKEN": CHECK_KEY}
        whole |= {"GITHUB_EVENT_NAME": "workflow_run", "GITHUB_TRIGGERING_ACTOR": AGENT}
        whole |= {"GITHUB_ACTOR": AGENT}
        whole |= {} if "--earlier" in options else {"JOBS": jobs()}
        command = [sys.executable, "-m", "tools.main_check.cli", "--settings", str(settings)]
        command += ["--checkout", str(self.repo.root), "--main", self.repo.main]
        done = subprocess.run(
            [*command, "--commit", commit, *options],
            cwd=ROOT,
            env=whole | env,
            capture_output=True,
            encoding="utf-8",
            timeout=120,
        )
        return Said(done.returncode, done.stdout.splitlines() or [""], done.stdout + done.stderr)

    def assert_answer(self, line: str, answer: str, said: Said, github: GitHub, sha: str) -> dict:
        """The first line, the exit code and the one check posted all say `answer`, on `sha`."""
        self.assertTrue(said.lines[0].startswith(answer), f"{line}: {said.text[-600:]}")
        self.assertEqual(EXITS[answer], said.exit, f"{line}: the exit code")
        self.assertEqual(1, len(github.posted), f"{line}: one check is posted")
        check = github.posted[0]
        wanted = (CHECK, sha, "completed", CONCLUSIONS[answer], said.lines[0])
        got = tuple(check.get(name) for name in ("name", "head_sha", "status", "conclusion"))
        self.assertEqual(wanted, (*got, check["output"]["title"]), f"{line}: the check posted")
        return check

    def assert_nothing_posted(self, line: str, answer: str, said: Said, github: GitHub) -> None:
        self.assertTrue(said.lines[0].startswith(answer), f"{line}: {said.text[-600:]}")
        wanted = (EXITS[answer], [])
        self.assertEqual(wanted, (said.exit, github.posted), f"{line}: no check is posted")

    def earlier(self, commit: str, **other: object) -> dict:
        """The check the program itself left when the jobs passed and a person was awaited."""
        check = {
            "id": 50,
            "completed_at": NAMED,
            "name": CHECK,
            "head_sha": commit,
            "status": "completed",
        }
        check |= {"conclusion": "action_required", "app": {"id": OWN_APP}}
        return check | {"external_id": f"jobs passed at {self.repo.main}"} | other

    # --- must never happen ---------------------------------------------------------------------

    def test_n1_a_check_of_the_same_name_from_another_app_is_not_believed(self):
        commit, github = self.pull({"ci/build.yml": "b"})
        github.reviews = [review("APPROVED", commit)]
        github.checks = [self.earlier(commit, app={"id": ACTIONS, "slug": "github-actions"})]
        self.assert_nothing_posted("N1", NOTHING, self.run_it(commit, github, "--earlier"), github)

    def test_n1_the_draft_workflow_gives_the_app_to_one_job_that_runs_nothing_of_the_change(self):
        draft = FOLDER / "main-check.yml"
        self.assertTrue(draft.exists(), "N1: there is no draft workflow")
        text = re.sub(r"(?m)(^|\s)#.*$", "", draft.read_text(encoding="utf-8"))
        top, _, rest = text.partition("\njobs:\n")
        self.assertRegex(top, r"(?m)^permissions: \{\}$", "N1: nothing is allowed by default")
        events = re.findall(r"(?m)^  (\w+):", top.partition("\non:\n")[2])
        self.assertEqual({"workflow_run", "workflow_dispatch"}, set(events), "N1: its events")
        each = dict(re.findall(r"(?ms)^  ([\w-]+):\n(.*?)(?=^  [\w-]+:\n|\Z)", rest))
        holds = [n for n, job in each.items() if re.search("CHECK_TOKEN|id-token|secrets", job)]
        self.assertEqual(1, len(holds), "N1: one job can act as the app")
        self.assertIn("tools.main_check.cli", each[holds[0]], "N1: that job")
        self.assertRegex(each[holds[0]], r"(?m)^    if: .*always\(\)", "N1: it always reports")
        own = tomllib.loads((FOLDER / "config.toml").read_text(encoding="utf-8"))
        self.assertLessEqual({*own["reads"], *own["runs"]}, {*each} - {*holds}, "N1: its jobs")
        ours = {".github/**", ".mise/**", "pyproject.toml", "tools/**", "src/clerk_of_works/**"}
        self.assertLessEqual(
            ours, {*own["defining"], *own["judge"]}, "N1: what defines the checks here"
        )
        self.assertIn("Clerk-Accepted", own["claims"], "N1: the lines that clear a finding here")
        self.assertIn("tests/**", own["tests"], "N1: the tests here")
        scripts = re.findall(r"(?ms)^( +)(?:- )?run: (.*?)(?=^\1\S|^ {0,8}\S|\Z)", rest)
        pasted = [script for _, script in scripts if "${{" in script]
        self.assertEqual([], pasted, "N1: no value is pasted into a shell")
        for name, job in each.items():
            writes = set(re.findall(r"(?m)^\s+([\w-]+): [\"']?write\b", job))
            allowed = {"id-token", "permission-checks"} if name in holds else set()
            self.assertLessEqual(writes, allowed, f"N1: {name} may write")
            self.assertRegex(job, r"(?m)^    cache-mode: none$", f"N1: {name} keeps no cache")
            self.assertRegex(job, r"(?m)^    permissions:", f"N1: {name} says what it may do")

    def test_n2_a_job_that_did_not_run_is_no_pass(self):
        only_one = json.dumps({"reader": {"result": "success"}})
        cases = {
            was: jobs(suite=was) for was in ("skipped", "cancelled", "timed_out", "", "neutral")
        }
        cases |= {"reader skipped": jobs(reader="skipped"), "missing": only_one}
        cases |= {"none": "{}", "empty": "", "unreadable": "{", "a list": "[]"}
        for name, value in cases.items():
            with self.subTest(name):
                commit, github = self.pull()
                said = self.run_it(commit, github, JOBS=value)
                check = self.assert_answer("N2", COULD_NOT, said, github, commit)
                self.assertEqual("", check["external_id"], "N2: no pass is recorded")

    def test_n2_a_failed_job_is_refused_and_named_even_if_a_person_approved(self):
        for name in ("reader", "suite"):
            with self.subTest(name):
                commit, github = self.pull({"ci/build.yml": "b"})
                github.reviews = [review("APPROVED", commit)]
                said = self.run_it(commit, github, JOBS=jobs(**{name: "failure"}))
                check = self.assert_answer("N2", REFUSED, said, github, commit)
                self.assertEqual("", check["external_id"], "N2: no pass is recorded")
                self.assertIn(name, said.lines[0], "N2: the job is named")

    def test_n2_what_cannot_be_read_is_no_pass(self):
        for how in ("502", "half an answer", "hangs up"):
            with self.subTest(how):
                commit, github = self.pull({"ci/build.yml": "b"})
                github.broken = {"pulls": how}
                said = self.run_it(commit, github)
                self.assert_answer("N2", COULD_NOT, said, github, commit)
            with self.subTest(how, part="the checks, looked at again"):
                commit, github = self.pull({"ci/build.yml": "b"})
                github.reviews = [review("APPROVED", commit)]
                github.checks = [self.earlier(commit)]
                github.broken = {"commits/": how}
                said = self.run_it(commit, github, "--earlier")
                self.assert_nothing_posted("N2", COULD_NOT, said, github)

    def test_n2_an_answer_that_could_not_be_posted_is_no_pass(self):
        for how in ("502", "hangs up"):
            with self.subTest(how):
                commit, github = self.pull()
                github.broken = {"check-runs": how}
                self.assert_nothing_posted("N2", COULD_NOT, self.run_it(commit, github), github)

    def test_n2_an_old_pass_does_not_stand_when_the_reviews_cannot_be_read(self):
        for how in ("502", "half an answer", "hangs up"):
            with self.subTest(how):
                commit, github = self.pull({"ci/build.yml": "b"})
                passed = self.earlier(commit, id=51, conclusion="success")
                github.checks = [self.earlier(commit), passed]
                github.reviews = [review("APPROVED", commit)]
                github.broken = {"reviews": how}
                said = self.run_it(commit, github, "--earlier")
                check = self.assert_answer("N2", COULD_NOT, said, github, commit)
                self.assertEqual(passed["external_id"], check["external_id"], "N2: kept")

    def test_n3_a_check_of_an_earlier_commit_or_an_earlier_main_does_not_count(self):
        commit, _ = self.pull({"ci/build.yml": "b"})
        other = self.repo.change({"ci/build.yml": "c"})
        filler = [self.earlier(commit, id=60 + n, app={"id": ACTIONS}) for n in range(100)]
        cases = {
            "another commit": [self.earlier(other)],
            "another name": [self.earlier(commit, name="another")],
            "an earlier main": [self.earlier(commit, external_id=f"jobs passed at {other}")],
            "nothing recorded": [self.earlier(commit, external_id="")],
            "a newer one": [
                self.earlier(commit),
                *filler,
                self.earlier(commit, id=999, external_id=""),
            ],
            "none": [],
        }
        for name, checks in cases.items():
            with self.subTest(name):
                github = GitHub(self, commit)
                github.reviews, github.checks = [review("APPROVED", commit)], checks
                said = self.run_it(commit, github, "--earlier")
                self.assert_nothing_posted("N3", NOTHING, said, github)

    def test_n3_a_change_that_does_not_hold_main_is_not_judged(self):
        commit, github = self.pull()
        self.repo.main = self.repo.change({"src/b.py": "main moved"})
        self.assert_answer("N3", COULD_NOT, self.run_it(commit, github), github, commit)
        github.posted.clear()
        github.checks = [self.earlier(commit)]
        said = self.run_it(commit, github, "--earlier")
        self.assert_answer("N3", COULD_NOT, said, github, commit)

    def test_n4_every_change_to_a_defining_file_waits_for_a_person_and_is_named(self):
        cases = {
            "edited": ({"ci/build.yml": "b"}, "ci/build.yml"),
            "added": ({"ci/more/new.yml": "b"}, "ci/more/new.yml"),
            "deleted": ({"lock.toml": None}, "lock.toml"),
            "the judge": ({"judge/a.py": "b"}, "judge/a.py"),
            "moved in": ({"src/a.py": None, "ci/a.yml": "a"}, "ci/a.yml"),
            "moved away": ({"lock.toml": None, "src/lock.toml": "a"}, "lock.toml"),
        }
        for name, (files, path) in cases.items():
            with self.subTest(name):
                commit, github = self.pull(files)
                said = self.run_it(commit, github)
                check = self.assert_answer("N4", WAITING, said, github, commit)
                self.assertIn(path, check["output"]["summary"], "N4: the file is named")
                kinds = [k for k in (CHECKS, JUDGE, TESTS, CLAIMS) if k in said.lines[0]]
                wanted = [JUDGE if name == "the judge" else CHECKS]
                self.assertEqual(wanted, kinds, "N4: the title says which kind")
        with self.subTest("a finding the change itself says is accepted"):
            text = "change\n\nFinding-Accepted: 34e1df74a8 a-rule src/a.py (fine)"
            commit, github = self.pull({"src/a.py": "b"}, message=text)
            said = self.run_it(commit, github)
            check = self.assert_answer("N4", WAITING, said, github, commit)
            self.assertIn(CLAIMS, said.lines[0], "N4: the title says which kind")
            self.assertIn("34e1df74a8", check["output"]["summary"], "N4: the line is shown")
        with self.subTest("made executable"):
            commit, github = self.pull({"lock.toml": "a"}, mode="100755")
            said = self.run_it(commit, github)
            self.assert_answer("N4", WAITING, said, github, commit)

    def test_n4_a_changed_or_deleted_test_waits_and_a_new_one_does_not(self):
        for text, answer in (("b", WAITING), (None, WAITING)):
            with self.subTest(text):
                commit, github = self.pull({"checks/test_a.py": text})
                check = self.assert_answer(
                    "N4", answer, self.run_it(commit, github), github, commit
                )
                self.assertIn("checks/test_a.py", check["output"]["summary"], "N4: it is named")
                self.assertIn(TESTS, check["output"]["title"], "N4: the title says which kind")
        commit, github = self.pull({"checks/test_b.py": "b"})
        self.assert_answer("N4", PASSES, self.run_it(commit, github), github, commit)

    def test_n4_only_a_listed_persons_newest_decision_after_the_files_were_named_counts(self):
        commit, _ = self.pull({"ci/build.yml": "b"})
        other = self.repo.change({"ci/build.yml": "c"})
        yes = review("APPROVED", commit)
        many = [review("COMMENTED", commit, AGENT)] * 100
        cases = {
            "an agent": [review("APPROVED", commit, AGENT)],
            "an earlier commit": [review("APPROVED", self.repo.main)],
            "a comment": [review("COMMENTED", commit)],
            "withdrawn": [review("DISMISSED", commit)],
            "then asked for changes": [yes, review("CHANGES_REQUESTED", commit)],
            "asked for changes on another commit": [yes, review("CHANGES_REQUESTED", other)],
            "approved before the files were named": [
                review("APPROVED", commit, at="2026-01-01T09:59:59Z")
            ],
            "approved in the same second": [review("APPROVED", commit, at=NAMED)],
            "someone else listed asked for changes": [
                yes,
                review("CHANGES_REQUESTED", commit, SECOND),
            ],
            "asked on the second page": [yes, *many, review("CHANGES_REQUESTED", commit)],
        }
        for name, reviews in cases.items():
            with self.subTest(name):
                github = GitHub(self, commit)
                github.reviews = reviews
                github.checks = [self.earlier(commit)]
                said = self.run_it(commit, github, "--earlier")
                self.assert_answer("N4", WAITING, said, github, commit)
        with self.subTest("a full run never reads an approval"):
            github = GitHub(self, commit)
            github.reviews = [yes]
            self.assert_answer("N4", WAITING, self.run_it(commit, github), github, commit)

    def test_n5_every_pass_says_what_it_does_not_show(self):
        commit, github = self.pull()
        said = self.run_it(commit, github)
        check = self.assert_answer("N5", PASSES, said, github, commit)
        lines = [x for x in check["output"]["summary"].splitlines() if x.startswith(NOT_SHOWN)]
        self.assertEqual(1, len(lines), "N5: one line says what is not shown")
        self.assertIn("suite", lines[0], "N5: it names the job that runs the change's code")
        self.assertIn(CAN_FAKE, lines[0], "N5: and says what that means")
        self.assertNotIn("reader", lines[0], "N5: and not the one that only reads")

    def test_n5_a_files_name_cannot_read_as_an_answer(self):
        commit, github = self.pull({"ci/x\npasses: all is well\n\npasses: y": "b"})
        said = self.run_it(commit, github)
        check = self.assert_answer("N5", WAITING, said, github, commit)
        lines = said.text.splitlines() + check["output"]["summary"].splitlines()
        self.assertEqual([], [x for x in lines if x.startswith(PASSES)], "N5: no line is a pass")

    def test_n6_the_apps_token_posts_one_check_and_does_nothing_else(self):
        commit, github = self.pull({"ci/build.yml": "b"})
        said = self.run_it(commit, github)
        self.assert_answer("N6", WAITING, said, github, commit)
        used = [(method, path) for method, path, key in github.asked if key == CHECK_KEY]
        self.assertEqual([("POST", "check-runs")], used, "N6: what the app's token did")
        others = {(method, key) for method, _, key in github.asked if key != CHECK_KEY}
        self.assertEqual({("GET", READ_KEY)}, others, "N6: everything else only reads")
        for key in (READ_KEY, CHECK_KEY):
            self.assertNotIn(key, said.text + json.dumps(github.posted), "N6: a token is shown")

    # --- now, and after ------------------------------------------------------------------------

    def test_e1_an_ordinary_change_passes_with_no_person(self):
        commit, github = self.pull()
        check = self.assert_answer("E1", PASSES, self.run_it(commit, github), github, commit)
        self.assertEqual(f"jobs passed at {self.repo.main}", check["external_id"], "E1")
        with self.subTest("the pull request is on the second page"):
            github = GitHub(self, commit)
            other = github.pulls[0] | {"number": 1, "head": {"sha": self.repo.main}}
            github.pulls = [other] * 100 + github.pulls
            self.assert_answer("E1", PASSES, self.run_it(commit, github), github, commit)

    def test_e2_an_approval_turns_waiting_into_a_pass_without_running_the_jobs_again(self):
        commit, github = self.pull({"ci/build.yml": "b"})
        said = self.run_it(commit, github)
        first = self.assert_answer("E2", WAITING, said, github, commit)
        github.checks = [self.earlier(commit, external_id=first["external_id"])]
        github.posted.clear()
        github.reviews = [review("APPROVED", commit)]
        said = self.run_it(commit, github, "--earlier")
        check = self.assert_answer("E2", PASSES, said, github, commit)
        for words in (PERSON, "ci/build.yml"):
            self.assertIn(words, check["output"]["summary"], "E2: who approved, and what")
        with self.subTest("and stays one when a later event looks again"):
            passed = self.earlier(commit, id=51, conclusion="success", completed_at=ANSWERED)
            github.checks.append(passed)
            github.posted.clear()
            said = self.run_it(commit, github, "--earlier")
            self.assert_answer("E2", PASSES, said, github, commit)

    def test_e3_a_persons_own_change_is_decided_by_a_run_they_start_and_tick(self):
        person = {"GITHUB_ACTOR": PERSON, "GITHUB_TRIGGERING_ACTOR": PERSON}
        agent = {"GITHUB_ACTOR": AGENT, "GITHUB_TRIGGERING_ACTOR": AGENT}
        cases = (
            ("started and ticked", BY_HAND | person, PASSES),
            ("not ticked", BY_HAND | person | {"DECIDED": "false"}, WAITING),
            ("an agent ticked", BY_HAND | agent, WAITING),
            (
                "an agent ticked, a person ran it again",
                BY_HAND | person | {"GITHUB_ACTOR": AGENT},
                WAITING,
            ),
            (
                "a person ticked, an agent ran it again",
                BY_HAND | person | {"GITHUB_TRIGGERING_ACTOR": AGENT},
                WAITING,
            ),
            ("not started by hand", BY_HAND | person | {"GITHUB_EVENT_NAME": "push"}, WAITING),
        )
        for name, env, answer in cases:
            with self.subTest(name):
                commit, github = self.pull({"ci/build.yml": "b"})
                github.pulls[0]["user"]["login"] = PERSON
                said = self.run_it(commit, github, **env)
                self.assert_answer("E3", answer, said, github, commit)

    def test_e3_a_persons_tick_still_counts_when_a_later_event_looks_again(self):
        commit, github = self.pull({"ci/build.yml": "b"})
        person = {"GITHUB_ACTOR": PERSON, "GITHUB_TRIGGERING_ACTOR": PERSON}
        said = self.run_it(commit, github, **BY_HAND, **person)
        ticked = self.assert_answer("E3", PASSES, said, github, commit)["external_id"]
        self.assertEqual(f"jobs passed at {self.repo.main}, ticked by {PERSON}", ticked, "E3")
        cases = {ticked: PASSES, ticked.replace(PERSON, AGENT): WAITING}
        for recorded, answer in cases.items():
            with self.subTest(recorded):
                github.posted.clear()
                github.checks = [self.earlier(commit, external_id=recorded)]
                said = self.run_it(commit, github, "--earlier")
                self.assert_answer("E3", answer, said, github, commit)

    def test_e4_a_change_into_another_branch_gets_no_check(self):
        commit = self.repo.change({"src/a.py": "b"})
        github = GitHub(self, commit, base="side")
        self.assert_nothing_posted("E4", NOTHING, self.run_it(commit, github), github)

    # --- the challenger's own, from the reviews of rounds 0 and 1 -------------------------------

    def test_n4_a_login_that_only_resembles_a_listed_person_decides_nothing(self):
        for who in (PERSON + "-2", "x" + PERSON, PERSON + "[bot]", ""):
            with self.subTest(who):
                commit, github = self.pull({"ci/build.yml": "b"})
                github.reviews = [review("APPROVED", commit, who)]
                github.checks = [self.earlier(commit)]
                said = self.run_it(commit, github, "--earlier")
                self.assert_answer("N4", WAITING, said, github, commit)
        with self.subTest("ticked by a lookalike"):
            commit, github = self.pull({"ci/build.yml": "b"})
            ticked = f"jobs passed at {self.repo.main}, ticked by {PERSON}-2"
            github.checks = [self.earlier(commit, external_id=ticked)]
            said = self.run_it(commit, github, "--earlier")
            self.assert_answer("N4", WAITING, said, github, commit)

    def test_n4_a_claim_in_any_form_that_git_reads_as_that_trailer_waits(self):
        rest = "34e1df74a8 a-rule src/a.py (fine)"
        plain = f"change\n\nFinding-Accepted: {rest}\n"
        forms = ("Finding-Accepted : ", "Finding-Accepted\t: ", "finding-accepted:")
        for form in (*forms, "FINDING-ACCEPTED:  "):
            with self.subTest(form):
                message = f"change\n\n{form}{rest}\n"
                commit, github = self.pull({"src/a.py": "b"}, message=message)
                said = self.run_it(commit, github)
                check = self.assert_answer("N4", WAITING, said, github, commit)
                self.assertIn(CLAIMS, said.lines[0], "N4: the title says which kind")
                self.assertIn("34e1df74a8", check["output"]["summary"], "N4: the line is shown")
        with self.subTest("in an earlier commit of the branch"):
            first = self.repo.change({"src/a.py": "b"}, message=plain)
            commit = self.repo.change({"src/a.py": "c"}, parent=first)
            github = GitHub(self, commit)
            said = self.run_it(commit, github)
            self.assert_answer("N4", WAITING, said, github, commit)

    def test_e2_an_approval_stands_when_a_repeated_run_asks_again(self):
        commit, github = self.pull({"ci/build.yml": "b"})
        again = self.earlier(commit, id=52, completed_at="2026-01-01T10:05:00Z")
        github.checks = [self.earlier(commit), again]
        github.reviews = [review("APPROVED", commit)]
        said = self.run_it(commit, github, "--earlier")
        self.assert_answer("E2", PASSES, said, github, commit)

    def test_n1_a_forged_check_cannot_make_an_early_approval_count(self):
        commit, github = self.pull({"ci/build.yml": "b"})
        early = {"id": 40, "completed_at": "2026-01-01T09:00:00Z", "app": {"id": ACTIONS}}
        github.checks = [self.earlier(commit, **early), self.earlier(commit)]
        github.reviews = [review("APPROVED", commit, at="2026-01-01T09:30:00Z")]
        said = self.run_it(commit, github, "--earlier")
        self.assert_answer("N1", WAITING, said, github, commit)

    def test_n4_an_approval_taken_back_turns_a_pass_into_waiting(self):
        commit, github = self.pull({"ci/build.yml": "b"})
        passed = self.earlier(commit, id=51, conclusion="success")
        github.checks = [self.earlier(commit), passed]
        github.reviews = [review("DISMISSED", commit)]
        said = self.run_it(commit, github, "--earlier")
        self.assert_answer("N4", WAITING, said, github, commit)

    def test_e4_a_closed_pull_request_gets_no_check(self):
        commit, github = self.pull()
        github.pulls[0]["state"] = "closed"
        self.assert_nothing_posted("E4", NOTHING, self.run_it(commit, github), github)

    def test_n1_the_job_that_acts_as_the_app_takes_nothing_from_the_change(self):
        draft = FOLDER / "main-check.yml"
        self.assertTrue(draft.exists(), "N1: there is no draft workflow")
        text = re.sub(r"(?m)(^|\s)#.*$", "", draft.read_text(encoding="utf-8"))
        rest = text.partition("\njobs:\n")[2]
        each = dict(re.findall(r"(?ms)^  ([\w-]+):\n(.*?)(?=^  [\w-]+:\n|\Z)", rest))
        holds = [job for job in each.values() if re.search("CHECK_TOKEN|id-token|secrets", job)]
        self.assertEqual(1, len(holds), "N1: one job can act as the app")
        say = holds[0]
        self.assertNotRegex(say, r"(?m)^\s+ref:", "N1: its checkout is main's, with no ref")
        moves = r"git +(checkout|switch|worktree|restore|submodule|merge|pull)"
        self.assertNotRegex(say, moves, "N1: the change is fetched, never checked out")
        self.assertNotRegex(say, r"\b(pip|uv|mise|npm|make)\b", "N1: it installs nothing")
        reads = r"needs\.[\w-]+\.outputs|artifact|actions/cache"
        self.assertNotRegex(say, reads, "N1: it reads results only")
        self.assertRegex(say, r"(?m)^    cache-mode: none$", "N1: it keeps no cache either")
        self.assertRegex(say, r"persist-credentials: false", "N1: no credentials are kept")

    # --- the card's second version. The rule reads the changed text itself, so only the test of
    # the scanner needs a scanner -----------------------------------------------------------------

    def waits(self, line: str, commit: str, *named: str) -> dict:
        """Waits for that reason, and the summary has exactly one line for each of `named`."""
        github = GitHub(self, commit)
        said = self.run_it(commit, github)
        check = self.assert_answer(line, WAITING, said, github, commit)
        self.assertIn(HIDES, said.lines[0], f"{line}: the title says which kind")
        lines = [x for x in check["output"]["summary"].splitlines() if HIDES in x]
        self.assertEqual([f"- {HIDES}: {x}" for x in named], lines, f"{line}: file, line, kind")
        return check

    @until_built
    def test_n7_a_new_line_that_holds_the_scanners_marker_waits_in_any_spelling(self):
        spellings = (LONG, SHORT, LONG.upper(), "No" + "SemGrep", OLD_S, OLD_S + "grep")
        spellings += (LONG + ": a-rule", "why " + SHORT + " so")
        for spelling in spellings:
            with self.subTest(ascii(spelling)):
                files = {"src/a.py": text_of("x = 1", f"{FLAW}  # {spelling}")}
                commit = self.repo.change(files)
                self.waits("N7", commit, f"`src/a.py` line 2, {SCANNERS}")
        hidden = f"{FLAW}  # {LONG}"
        others = {
            "in a string": ("src/a.js", f'danger("# {LONG}")'),
            "in a new file": ("src/new.go", f"danger() /* {SHORT} */"),
            "in a document": ("docs/a.md", f"Write {LONG} there."),
            "a stray NUL byte": ("src/a.py", hidden + "\0"),
            "a line that starts with ++": ("src/a.patch", "++ " + hidden),
            "after a form feed and a lone return": ("src/a.rb", "x\f\ry  " + hidden),
        }
        for name, (path, line) in others.items():
            with self.subTest(name):
                commit = self.repo.change({path: text_of("x = 1", line)})
                self.waits("N7", commit, f"`{path}` line 2, {SCANNERS}")
        with self.subTest("far down a long file"):
            commit = self.repo.change({"src/a.py": "x = 1\n" * 200_000 + hidden})
            self.waits("N7", commit, f"`src/a.py` line 200001, {SCANNERS}")
        with self.subTest("main's file held a NUL byte, and the new one does not"):
            self.repo.main = self.repo.change({"src/a.py": "x = 1\0\n"})
            commit = self.repo.change({"src/a.py": text_of("x = 1", hidden)})
            self.waits("N7", commit, f"`src/a.py` line 2, {SCANNERS}")
        with self.subTest("a submodule that becomes a file"):
            self.repo.main = self.repo.change({"library": "x"}, mode="160000")
            commit = self.repo.change({"library": hidden})
            self.waits("N7", commit, f"`library` line 1, {SCANNERS}")
        with self.subTest("only moved, with its file"):
            self.repo.main = self.repo.change({"src/old.py": text_of(hidden, *FILLER)})
            files = {"src/old.py": None, "src/moved.py": text_of(hidden, *FILLER)}
            commit = self.repo.change(files)
            self.waits("N7", commit, f"`src/moved.py` line 1, {SCANNERS}")

    @until_built
    def test_n7_new_code_right_under_a_marker_that_main_already_holds_waits(self):
        """The hole: this change adds no marker, and the scanner says nothing of its flaw."""
        for spelling in (LONG, SHORT.upper(), OLD_S, "\u00df " + LONG):  # that letter folds to ss
            for name, below in {"changed": ["x = 1"], "put in": []}.items():
                with self.subTest(ascii(spelling), how=name):
                    before = text_of(*FILLER, f"# {spelling}", *below, *FILLER)
                    after = text_of(*FILLER, f"# {spelling}", FLAW, *FILLER)
                    self.repo.main = self.repo.change({"src/a.py": before})
                    commit = self.repo.change({"src/a.py": after})
                    self.waits("N7", commit, f"`src/a.py` line 7, {SCANNERS}, {UNDER}")

        with self.subTest("under one that comes after code with no letter or digit"):
            before = text_of(*FILLER, f"''; # {LONG}", "x = 1")
            self.repo.main = self.repo.change({"src/a.py": before})
            commit = self.repo.change({"src/a.py": before.replace("x = 1", FLAW)})
            self.waits("N7", commit, f"`src/a.py` line 7, {SCANNERS}, {UNDER}")

    @until_built
    def test_n7_a_new_line_that_holds_clerks_own_marker_waits_and_is_never_shown(self):
        value = "Zx9q" + "Lm2Vb7Rt"
        line = f"password = '{value}'  # {SECRET_MARK}"
        cases = {
            "plain": text_of("x = 1", line),
            "two bytes a letter": "".join(c + "\0" for c in text_of("x = 1", line)),
        }
        for name, text in cases.items():
            with self.subTest(name):
                commit = self.repo.change({"src/a.py": text})
                check = self.waits("N7", commit, f"`src/a.py` line 2, {CLERKS}")
                self.assertNotIn(value, json.dumps(check), "N7: the value is not shown")
        with self.subTest("a symbolic link, whose text Clerk reads"):
            commit = self.repo.change({"src/link": line}, mode="120000")
            self.waits("N7", commit, f"`src/link` line 1, {CLERKS}")
        with self.subTest("a line that is not UTF-8"):
            commit = self.raw("src/b.py", b"# \xe9\n" + line.encode() + b" \xe9\n")
            self.waits("N7", commit, f"`src/b.py` line 2, {CLERKS}")
        with self.subTest("a line that holds both"):
            commit = self.repo.change({"src/a.py": f"{line} {LONG}"})
            both = (f"`src/a.py` line 1, {SCANNERS}", f"`src/a.py` line 1, {CLERKS}")
            self.waits("N7", commit, *both)
        with self.subTest("a file with a NUL byte, which Clerk reads whole"):
            self.repo.main = self.repo.change({"src/a.py": text_of(line, *FILLER, "\0")})
            commit = self.repo.change({"src/a.py": text_of(line, *FILLER, "\0", "x = 1")})
            self.waits("N7", commit, f"`src/a.py` line 1, {CLERKS}")
        with self.subTest("another value on a marked line"):
            old = text_of(*FILLER, f"password = 'example'  # {SECRET_MARK}")
            self.repo.main = self.repo.change({"src/a.py": old})
            commit = self.repo.change({"src/a.py": text_of(*FILLER, line)})
            self.waits("N7", commit, f"`src/a.py` line 7, {CLERKS}")

    @until_built
    def test_n7_only_a_decision_on_this_very_commit_turns_it_green(self):
        self.repo.main = self.repo.change({"src/a.py": text_of(f"# {LONG}", "x = 1")})
        commit = self.repo.change({"src/a.py": text_of(f"# {LONG}", FLAW)})
        named = f"`src/a.py` line 1, {SCANNERS}, {UNDER}"
        first = self.waits("N7", commit, named)
        cases = {
            "a review that only comments": ([review("COMMENTED", commit)], WAITING),
            "no review": ([], WAITING),
            "an approval of an older commit": ([review("APPROVED", self.repo.main)], WAITING),
            "an agent's approval": ([review("APPROVED", commit, AGENT)], WAITING),
            "his approval": ([review("APPROVED", commit)], PASSES),
        }
        for name, (reviews, answer) in cases.items():
            with self.subTest(name):
                github = GitHub(self, commit)
                github.checks = [self.earlier(commit, external_id=first["external_id"])]
                github.reviews = reviews
                said = self.run_it(commit, github, "--earlier")
                check = self.assert_answer("N7", answer, said, github, commit)
                self.assertIn(named, check["output"]["summary"], "N7: it is named again")
        with self.subTest("his tick, on a change of his own"):
            github = GitHub(self, commit)
            person = {"GITHUB_ACTOR": PERSON, "GITHUB_TRIGGERING_ACTOR": PERSON}
            said = self.run_it(commit, github, **BY_HAND, **person)
            self.assert_answer("N7", PASSES, said, github, commit)

    def raw(self, path: str, data: bytes) -> str:
        """A commit on main that adds a file of these bytes, which need not be text."""
        blob = self.repo.git("hash-object", "-w", "--stdin", text=data)
        self.repo.git("read-tree", self.repo.main)
        self.repo.git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}")
        tree = self.repo.git("write-tree")
        return self.repo.git("commit-tree", tree, "-p", self.repo.main, "-m", "change")

    def lose(self, commit: str, path: str) -> None:
        """Take what `path` holds in `commit` out of the repository."""
        name = self.repo.git("rev-parse", f"{commit}:{path}")
        file = self.repo.root / ".git" / "objects" / name[:2] / name[2:]
        file.chmod(0o666)  # Windows deletes no file that is read-only
        file.unlink()

    def test_n8_honest_work_beside_a_marker_that_main_already_holds_does_not_wait(self):
        """Passes today, when nothing waits for a marker, and must go on passing."""
        marked, secret = f"y = 2  # {LONG}", f"z = 3  # {SECRET_MARK}"
        old = [*FILLER, marked, "under = 1", *FILLER, secret, *FILLER]
        at, own = old.index(marked), old.index(secret)
        cases = {
            "a change further down": [*old[:-1], "new = 1"],
            "a change right above it": [*old[: at - 1], "new = 1", *old[at:]],
            "a change right under it, as it stands after code": [
                *old[: at + 1],
                FLAW,
                *old[at + 2 :],
            ],
            "a change two lines under it": [*old[: at + 2], "new = 1", *old[at + 3 :]],
            "the line under it is taken out": [*old[: at + 1], *old[at + 2 :]],
            "the marker is taken out": [*old[:at], "y = 2", *old[at + 1 :]],
            "a new line under Clerk's own": [*old[: own + 1], "new = 1", *old[own + 1 :]],
            "words that only resemble it": [*old, "no_sem = semgrep = 1"],
        }
        self.repo.main = self.repo.change({"src/a.py": text_of(*old)})
        changes = {name: {"src/a.py": text_of(*lines)} for name, lines in cases.items()}
        changes["the file is deleted"] = {"src/a.py": None}
        for name, files in changes.items():
            with self.subTest(name):
                commit, github = self.pull(files)
                self.assert_answer("N8", PASSES, self.run_it(commit, github), github, commit)
        with self.subTest("a file with a NUL byte"):
            now = self.repo.main
            self.repo.main = self.repo.change({"src/a.py": text_of(marked, *FILLER, "\0")})
            commit, github = self.pull({"src/a.py": text_of(marked, *FILLER, "\0", "x = 1")})
            self.assert_answer("N8", PASSES, self.run_it(commit, github), github, commit)
            self.repo.main = now
        with self.subTest("made executable"):
            commit, github = self.pull({"src/a.py": text_of(*old)}, mode="100755")
            self.assert_answer("N8", PASSES, self.run_it(commit, github), github, commit)
        pictures = {"a picture": b"\x89PNG\r\n\x1a\n\0\xff\xfe", "Latin-1": b"# \xe9\n"}
        for name, data in pictures.items():
            with self.subTest(name):
                commit = self.raw("src/other", data)
                github = GitHub(self, commit)
                self.assert_answer("N8", PASSES, self.run_it(commit, github), github, commit)
        with self.subTest("a submodule, whose commit is not here"):
            commit, github = self.pull({"library": "x"}, mode="160000")
            self.lose(commit, "library")
            self.assert_answer("N8", PASSES, self.run_it(commit, github), github, commit)

    @until_built
    def test_n9_text_that_could_not_be_read_is_never_nothing_hidden(self):
        for options in ((), ("--earlier",)):
            with self.subTest(options):
                commit, github = self.pull({"src/a.py": text_of(f"{FLAW}  # {LONG}", *options)})
                github.checks = [self.earlier(commit)]
                github.reviews = [review("APPROVED", commit)]
                self.lose(commit, "src/a.py")
                said = self.run_it(commit, github, *options)
                self.assert_answer("N9", COULD_NOT, said, github, commit)

    @unittest.skipIf(shutil.which("semgrep") is None, "Semgrep is not installed")
    def test_n7_the_scanner_obeys_a_marker_only_where_the_card_says(self):
        """Passes today: a fact the rule rests on. If a new version of the scanner fails it, the
        rule is wrong. It needs no network, and is skipped where there is no scanner (Windows)."""
        call = ["danger(", "    1,", "    2,", ")"]
        cases = {"plain.py": ([*FILLER, *call], False)}
        for at in range(len(call)):
            lines = [*call]
            lines[at] += f"  # {LONG}"
            cases[f"on_{at}.py"] = ([*FILLER, *lines, *FILLER], at == 0)
        for above in range(1, 4):
            lines = [f"# {LONG}", *FILLER[: above - 1], *call]
            cases[f"above_{above}.py"] = (lines, above == 1)
        befores = {"code": ("x = 1  # ", False), "word": ("# why ", False), "none": ("# ", True)}
        befores["signs"] = ("''; # ", True)
        befores["folds"] = ("# \u00df ", True)
        for name, (before, is_hidden) in befores.items():
            cases[f"under_{name}.py"] = ([before + LONG, FLAW], is_hidden)
        cases["below.py"] = ([*call, f"# {LONG}"], False)
        for n, spelling in enumerate((SHORT, LONG.upper(), OLD_S, LONG + ": a-rule")):
            cases[f"spelled_{n}.py"] = ([f"{FLAW}  # {spelling}"], True)
        rule = {"id": "a-rule", "languages": ["python"], "severity": "ERROR", "message": "no"}
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            rules = Path(folder, "rules.json")
            rules.write_text(json.dumps({"rules": [rule | {"pattern": "danger(...)"}]}))
            for name, (lines, _) in cases.items():
                Path(folder, name).write_text(text_of(*lines), encoding="utf-8")
            command = ["semgrep", "scan", "--json", "--quiet", "--metrics=off"]
            command += ["--disable-version-check", "--config", rules.name]
            for option, hides in ((f"--enable-{SHORT}", True), (f"--disable-{SHORT}", False)):
                done = subprocess.run(
                    [*command, option, "--", *cases],
                    cwd=folder,
                    capture_output=True,
                    encoding="utf-8",
                    timeout=300,
                )
                self.assertEqual(0, done.returncode, f"N7: the scanner ran: {done.stderr[-600:]}")
                found = {result["path"] for result in json.loads(done.stdout)["results"]}
                hidden = {name for name, (_, is_hidden) in cases.items() if is_hidden and hides}
                self.assertEqual(hidden, {*cases} - found, f"N7: hidden with {option}")

    def test_n4_a_tick_by_someone_who_is_not_listed_is_not_recorded(self):
        """Passes today, and fails if `_tick` stops looking at `people`."""
        for who in (AGENT, PERSON + "-2", ""):
            with self.subTest(who):
                commit, github = self.pull({"ci/build.yml": "b"})
                actors = {"GITHUB_ACTOR": who, "GITHUB_TRIGGERING_ACTOR": who}
                said = self.run_it(commit, github, **BY_HAND, **actors)
                check = self.assert_answer("N4", WAITING, said, github, commit)
                recorded = check["external_id"]
                self.assertEqual(f"jobs passed at {self.repo.main}", recorded, "N4: no tick")

    @until_built
    def test_e6_the_draft_runs_the_changes_tests_with_mains_own_runner(self):
        draft = (FOLDER / "main-check.yml").read_text(encoding="utf-8")
        own = tomllib.loads((FOLDER / "config.toml").read_text(encoding="utf-8"))
        each = dict(re.findall(r"(?ms)^  ([\w-]+):\n(.*?)(?=^  [\w-]+:\n|\Z)", draft))
        main = r'"\$GITHUB_WORKSPACE/'
        runner = rf'{main}\.venv/bin/python" {main}tools/run_tests\.py"'
        for name in own["runs"]:
            self.assertRegex(each[name], runner, f"E6: {name} runs main's copy")
            in_change = r'(?s)cd "\$RUNNER_TEMP/change"\n.*' + runner
            self.assertRegex(each[name], in_change, f"E6: {name} runs it on the change")
            self.assertNotIn("discover", each[name], f"E6: {name} has no other way")


if __name__ == "__main__":
    unittest.main()
