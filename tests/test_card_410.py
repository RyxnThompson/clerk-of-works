"""The card for issue #410 (work/410/card.md), as tests. Each marked test fails today; the marks
come off in the pull request that builds it. Those without a mark are controls that pass today.

The guard's command runs as its own process, with a pretend GitHub in place of the network: this
same file, which answers reads from a small made-up world and keeps what is written. Nothing here
imports the code under test or another test. All of it runs on Windows too.

A notice is what would make the owner's phone buzz: being newly assigned, being asked for a review,
or a new comment that names him. The real one, with GitHub's own notices, is step 3 of his list.
"""

import copy
import io
import json
import os
import re
import runpy
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
REPO = "clerk-of-works-org/clerk-of-works"
GUARD = ROOT / "tools/loop_guard"
DRAFT = GUARD / "loop-turn.yml"
OWNER, AGENT, BOT = "RyxnThompson", "ryxn-agent", "github-actions[bot]"
PULL, ISSUE, BRIEF = 500, 410, 900
CHECKS = tomllib.loads((GUARD / "config.toml").read_text(encoding="utf-8"))["required_checks"]
DECIDER = tomllib.loads((ROOT / "tools/main_check/config.toml").read_text(encoding="utf-8"))

# The fixed words on the card. A test reads no others.
READY = "loop:ready"
HIS, NOT_HIS = "**Your turn:**", "**Not your turn:**"
NEEDED = "**Your answer is needed:**"
REVIEW, CHECK, MAIN, ANSWER = "a review", "the checks", "bring main in", "main-check"
DECISION, QUESTION = "a decision", "a question"
AGAIN, READING, MERGE = "approve this version", "is reading your approval", "merge once"
STUCK = "Stuck: nothing to approve or merge yet"
NO_LINE = "If no line says whose turn it is"
MARKER = "<!-- loop-guard -->"

PASSES = "passes: the jobs passed, and nothing here needs a person"
WAITS = "waiting for a person: existing tests"
REFUSED = "refused: main-tests failed"
COULD_NOT = "could not judge: main-tests did not run to its end"
ENDS = {PASSES: "success", WAITS: "action_required", REFUSED: "failure", COULD_NOT: "failure"}
NOT_BUILT = unittest.expectedFailure  # the marks: the build takes each one off


# --- the pretend GitHub, in the command's own process ------------------------------------------


class GitHub:
    """Answers for one world. A read it does not know is noted, and fails the test."""

    def __init__(self, world):
        self.world = world

    def holds(self, commit):
        """The commit and all it was made from."""
        found, todo = [], [commit]
        while todo:
            one = todo.pop(0)
            if one not in found:
                found.append(one)
                todo += self.world["parents"][one]
        return found

    def read(self, path, query):
        world, pull = self.world, self.world["pull"]
        lists = {
            "pulls": [pull],
            f"pulls/{PULL}/reviews": world["reviews"],
            f"issues/{PULL}/comments": world["comments"],
            f"issues/{PULL}/timeline": [],
            f"issues/{ISSUE}/comments": [],
        }
        if path in lists:
            size, page = int(query.get("per_page", 30)), int(query.get("page", 1))
            return lists[path][(page - 1) * size : page * size]
        if path in (f"pulls/{PULL}", f"issues/{PULL}"):
            return pull
        if path == f"issues/comments/{BRIEF}":
            return world["brief"]
        if path == "git/ref/heads/main":
            return {"object": {"sha": world["main"]}}
        if found := re.fullmatch(r"commits/([^/]+)/check-runs", path):
            size, page = int(query.get("per_page", 30)), int(query.get("page", 1))
            some = [one for one in world["checks"] if one["head_sha"] == found[1]]
            if query.get("filter") != "all":  # GitHub gives the latest of each name and app
                newest = {(one["name"], one["app"]["id"]): one for one in some}
                some = list(newest.values())
            return {"total_count": len(some), "check_runs": some[(page - 1) * size : page * size]}
        if found := re.fullmatch(r"compare/(\w+)\.\.\.(\w+)", path):
            one, other = (world["main"] if ref == "main" else ref for ref in found.groups())
            mine = self.holds(one)
            base = next(sha for sha in self.holds(other) if sha in mine)
            ahead = len(set(self.holds(other)) - set(mine))
            lacked = [sha for sha in reversed(self.holds(other)) if sha not in mine]
            commits = [self.read(f"commits/{sha}", {}) for sha in lacked]  # the oldest first
            return {"merge_base_commit": {"sha": base}, "ahead_by": ahead, "commits": commits}
        if found := re.fullmatch(r"git/trees/(\w+)", path):
            tree = [{"path": name, "mode": "100644", "type": "blob", "sha": text}
                    for name, text in world["trees"][found[1]].items()]  # fmt: skip
            return {"truncated": False, "tree": tree}
        if found := re.fullmatch(r"commits/(\w+)", path):
            sha = world["main"] if found[1] == "main" else found[1]
            by = {"date": world["dates"][sha]}
            return {"sha": sha, "commit": {"committer": by, "author": by}}
        world["unknown"].append(path)
        raise LookupError(path)

    def change(self, method, path, data):
        world, pull = self.world, self.world["pull"]
        world["writes"].append([method, path, data])
        names = {one["name"] for one in pull["labels"]}
        people = {one["login"] for one in pull["assignees"]}
        if path == f"issues/{PULL}/labels" and method == "POST":
            names |= set(data["labels"])
        elif path.startswith(f"issues/{PULL}/labels/") and method == "DELETE":
            names.discard(path.rpartition("/")[2])
        elif path == f"issues/{PULL}/assignees" and method == "POST":
            world["notices"] += ["assigned"] if OWNER in set(data["assignees"]) - people else []
            people |= set(data["assignees"])
        elif path == f"issues/{PULL}/assignees" and method == "DELETE":
            people -= set(data["assignees"])
        elif path == f"issues/{PULL}/comments" and method == "POST":
            world["notices"] += ["named"] if f"@{OWNER}" in data["body"] else []
            add_comment(world, BOT, data["body"], datetime.now(UTC))
            return world["comments"][-1]
        elif path.startswith("issues/comments/") and method == "PATCH":
            number = int(path.rpartition("/")[2])
            mine = next(one for one in world["comments"] if one["id"] == number)
            mine["body"] = data["body"]
        else:
            world["others"].append(f"{method} {path}")
        pull["labels"] = [{"name": name} for name in sorted(names)]
        pull["assignees"] = [{"login": name} for name in sorted(people)]
        return pull

    def fails(self, method, path):
        """Whether this request is one that the test wants to fail."""
        return any(f"{method} {path}".startswith(one) for one in self.world["fail"])

    def gh(self, command, **_):
        """`gh api <path>`, which only the sessions' tools use, and here only to read."""
        path, _, query = command[2].removeprefix(f"repos/{REPO}/").partition("?")
        answer = json.dumps(self.read(path, dict(parse_qsl(query)))).encode()
        return subprocess.CompletedProcess(command, 0, answer, b"")

    def open(self, request, *_, **__):
        if isinstance(request, str):
            request = urllib.request.Request(request)
        address = urlsplit(request.full_url)
        path = unquote(address.path).removeprefix(f"/repos/{REPO}/")
        if self.fails(request.get_method(), path):
            raise urllib.error.HTTPError(request.full_url, 502, "Bad Gateway", {}, None)
        try:
            if request.get_method() == "GET":
                answer = self.read(path, dict(parse_qsl(address.query)))
            else:
                data = json.loads(request.data or b"{}")
                answer = self.change(request.get_method(), path, data)
        except LookupError:
            raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None) from None
        made = io.BytesIO(json.dumps(answer).encode())
        made.url, made.status, made.headers = request.full_url, 200, {}
        return made


def add_comment(world, who, body, at):
    number = 1000 + len(world["comments"])
    world["comments"].append({
        "id": number, "user": {"login": who}, "created_at": at.isoformat(),
        "updated_at": at.isoformat(), "body": body, "html_url": f"https://x.invalid/{number}",
        "issue_url": f"https://api.github.com/repos/{REPO}/issues/{PULL}",
    })  # fmt: skip


def pretend(file, arguments):
    """Run the guard's command against the world in this file, and write the world back."""
    world = json.loads(Path(file).read_text(encoding="utf-8"))
    urllib.request.urlopen = GitHub(world).open
    time.sleep = lambda _: None
    subprocess.run = GitHub(world).gh
    sys.path.insert(0, str(ROOT))
    sys.argv = arguments
    try:
        runpy.run_module(arguments[0], run_name="__main__")
    finally:
        Path(file).write_text(json.dumps(world), encoding="utf-8")


# --- one pull request, and what happens to it --------------------------------------------------


class Story:
    """Events in their order, a minute apart, and a look by the guard whenever a test asks."""

    def __init__(self, author=AGENT):
        self.at = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=90)
        main, head = "a" * 40, "1" * 40
        self.world = {
            "main": main, "parents": {main: [], head: [main]},
            "dates": {main: self.now(), head: self.now()},
            "trees": {main: {"x": "0"}, head: {"x": "0", "y": "1"}},
            "reviews": [], "comments": [], "checks": [], "brief": {},
            "writes": [], "notices": [], "others": [], "unknown": [], "fail": [],
        }  # fmt: skip
        add_comment(self.world, AGENT, f"**Brief `brief-{ISSUE}-engineer-r0`** do it", self.at)
        brief = self.world["comments"].pop() | {"id": BRIEF}
        brief["issue_url"] = f"https://api.github.com/repos/{REPO}/issues/{ISSUE}"
        self.world["brief"] = brief
        link = f"https://github.com/{REPO}/issues/{ISSUE}#issuecomment-{BRIEF}"
        self.link = link
        body = (
            f"Closes #{ISSUE}\n\n```loop-report\nissue: {ISSUE}\npr: {PULL}\nround: 0\n"
            f"brief: {link}\nmodel-start: claude-opus-5-6\nmodel: claude-opus-5-6\n"
            "guard: installed from main aaaaaaa\n```\n"
        )
        self.world["pull"] = {
            "number": PULL, "user": {"login": author}, "created_at": self.now(), "state": "open",
            "head": {"sha": head}, "draft": True, "merged": False, "mergeable": True,
            "base": {"ref": "main", "repo": {"default_branch": "main"}},
            "labels": [], "assignees": [], "body": body if author == AGENT else "Mine.",
            "html_url": f"https://github.com/{REPO}/pull/{PULL}", "requested_reviewers": [],
        }  # fmt: skip

    def now(self):
        self.at += timedelta(minutes=1)
        return self.at.isoformat().replace("+00:00", "Z")

    @property
    def head(self):
        return self.world["pull"]["head"]["sha"]

    def check(self, name, end="success", app=15368, title=None):
        at, number = self.now(), len(self.world["checks"]) + 1
        self.world["checks"].append({
            "id": number, "name": name, "head_sha": self.head, "app": {"id": app},
            "status": "completed" if end else "in_progress", "conclusion": end,
            "started_at": at, "completed_at": at if end else None, "output": {"title": title},
        })  # fmt: skip
        return self

    def ci(self, end="success"):
        for name in CHECKS[:-1]:
            self.check(name)
        return self.check(CHECKS[-1], end)

    def main_check(self, title, app=DECIDER["app"]):
        return self.check(DECIDER["check"], ENDS[title], app, title)

    def review(self, verdict="ready", state="COMMENTED", who=AGENT, block=True):
        held = GitHub(self.world).read(f"compare/{self.world['main']}...{self.head}", {})
        text = (
            f"```loop-review\npr: {PULL}\nissue: {ISSUE}\nbrief: {self.link}\nround: 0\n"
            f"head-reviewed: {self.head}\nmain-reviewed: {held['merge_base_commit']['sha']}\n"
            f"model-start: claude-fable-5-2\nmodel: claude-fable-5-2\nverdict: {verdict}\n"
            f"blocking: {int(verdict != 'ready')}\n"
            "findings: high=0 medium=0 low=0 nit=0\n```\n"
        )
        self.world["reviews"].append({
            "id": len(self.world["reviews"]) + 1, "user": {"login": who}, "state": state,
            "submitted_at": self.now(), "commit_id": self.head, "body": text if block else "",
            "html_url": f"https://x.invalid/r{len(self.world['reviews'])}",
        })  # fmt: skip
        return self

    def owner(self, state):
        return self.review(state=state, who=OWNER, block=False)

    def push(self, main=False):
        """A new commit: work, or only main brought in."""
        old, world = self.head, self.world
        new = str(int(old[0]) + 1) * 40
        world["parents"][new] = [old, world["main"]] if main else [old]
        brought = world["trees"][world["main"]] if main else {"y": new}
        world["trees"][new] = world["trees"][old] | brought
        world["dates"][new] = self.now()
        world["pull"]["head"]["sha"] = new
        return self

    def main_moves(self):
        world, old = self.world, self.world["main"]
        new = chr(ord(old[0]) + 1) * 40
        world["parents"][new], world["dates"][new] = [old], self.now()
        world["trees"][new] = world["trees"][old] | {"z": new}
        world["main"] = new
        return self

    def comment(self, who, body):
        self.now()
        add_comment(self.world, who, body, self.at)
        return self

    def older(self, hours):
        """The same story, begun that many hours earlier."""

        def back(found):
            at = datetime.fromisoformat(found[0]) - timedelta(hours=hours)
            return at.isoformat().replace("+00:00", "Z")

        text = json.dumps(self.world)
        self.world = json.loads(re.sub(r"20\d\d-\d\d-\d\dT[\d:.]+(?:Z|\+00:00)", back, text))
        return self

    def look(self, shown="on"):
        """One look by the guard."""
        self.run(shown, "tools.loop_guard.cli", "--repository", REPO, "--pull", str(PULL))
        return self

    def after(self):
        """What a session is told when it asks what happened after `ready`."""
        given = f"after --issue {ISSUE} --since 2020-01-01T00:00 --until 2020-01-01T00:00"
        given += f" --pull {PULL} --commit {self.head}"
        self.run("", "tools.loop.wait", *given.split())
        return self.printed

    def run(self, shown, *arguments):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder, "world.json")
            file.write_text(json.dumps(self.world), encoding="utf-8")
            command = [sys.executable, __file__, str(file), *arguments]
            env = os.environ | {"LOOP_TURN": shown, "GITHUB_TOKEN": ""}
            done = subprocess.run(
                command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=60
            )
            self.world = json.loads(file.read_text(encoding="utf-8"))
        self.said, self.printed = (done.returncode, done.stderr[-600:]), done.stdout

    def look_with(self, *fail):
        """One look in which these requests fail, as when GitHub is down for a moment."""
        self.world["fail"] = list(fail)
        self.look()
        self.world["fail"] = []
        return self

    # what he sees

    @property
    def label(self):
        return READY in [one["name"] for one in self.world["pull"]["labels"]]

    @property
    def assigned(self):
        return OWNER in [one["login"] for one in self.world["pull"]["assignees"]]

    @property
    def lines(self):
        """Every line anywhere on the pull request that says whose turn it is."""
        texts = [self.world["pull"]["body"], *(one["body"] for one in self.world["comments"])]
        lines = [line for text in texts for line in text.splitlines()]
        return [line for line in lines if line.startswith((HIS, NOT_HIS, NEEDED))]


def all_true(answer=WAITS):
    return Story().ci().review().main_check(answer)


class CardTests(unittest.TestCase):
    maxDiff = None

    def shows(self, story, his, line, words=""):
        """The label, the assignment and the one line all say the same."""
        world = story.world
        self.assertEqual(world["unknown"], [], f"{line}: a read the pretend GitHub does not know")
        self.assertEqual(world["others"], [], f"{line}: N3: a write that is not a signal")
        self.assertEqual((story.label, story.assigned), (his, his), f"{line}: label, assigned")
        self.assertEqual(len(story.lines), 1, f"{line}: one line says whose turn: {story.said}")
        starts = HIS if his else NEEDED if words in (DECISION, QUESTION) else NOT_HIS
        self.assertTrue(story.lines[0].startswith(starts), (line, story.lines))
        self.assertTrue(story.lines[0].endswith(f"({story.head[:7]})."), (line, story.lines))
        self.assertIn(words, story.lines[0], line)
        # Nothing but what is so: a line that named everything would be no help.
        kinds = {HIS: (AGAIN, READING), NOT_HIS: (REVIEW, CHECK, MAIN, ANSWER)}
        said = [one for one in kinds.get(starts, (DECISION, QUESTION)) if one in story.lines[0]]
        self.assertLessEqual(len(said), 1, f"N7, {line}: {story.lines}")
        if his:
            self.assertIn(MERGE, story.lines[0], f"N7, {line}")
        if words == MERGE:
            self.assertEqual(said, [], f"N7, {line}: he approved, and it counts")

    def heard(self, story, times, line):
        self.assertEqual(len(story.world["notices"]), times, f"{line}: {story.world['notices']}")

    @NOT_BUILT
    def test_n1_told_only_when_all_of_it_is_true_of_this_version(self):
        def on_the_version_before(story):
            return story.ci().review().main_check(WAITS).push().ci().review()

        for name, story, words in (
            ("only opened", Story(), REVIEW),
            ("no review", Story().ci().main_check(PASSES), REVIEW),
            ("a review that asks for changes", Story().ci().review("changes").main_check(PASSES),
             REVIEW),
            ("a check still runs", Story().ci(None).review().main_check(WAITS), CHECK),
            ("a check failed", Story().ci("failure").review().main_check(WAITS), CHECK),
            ("main-check is silent", Story().ci().review(), ANSWER),
            ("main-check refused", all_true(REFUSED), ANSWER),
            ("main-check could not judge", all_true(COULD_NOT), ANSWER),
            ("another app's main-check", Story().ci().review().main_check(PASSES, 15368), ANSWER),
            ("it answered on the version before", on_the_version_before(Story()), ANSWER),
            ("main moved first", all_true().main_moves(), MAIN),
        ):  # fmt: skip
            with self.subTest(name):
                self.shows(story.look(), False, f"N1, {name}", words)
                self.heard(story, 0, f"N1, {name}")

    @NOT_BUILT
    def test_n1_every_sign_is_taken_back_when_it_stops_being_true(self):
        for name, change, words in (
            ("a new commit", lambda story: story.push(), REVIEW),
            ("main moved", lambda story: story.main_moves(), MAIN),
            ("he asks for changes", lambda story: story.owner("CHANGES_REQUESTED"), REVIEW),
            ("a later review", lambda story: story.review("changes"), DECISION),
            ("a check runs again", lambda story: story.check(CHECKS[0], None), CHECK),
            ("main-check refuses", lambda story: story.main_check(REFUSED), ANSWER),
        ):
            with self.subTest(name):
                story = all_true().look()
                self.shows(story, True, f"N1, before {name}")
                self.shows(change(story).look(), False, f"N1, {name}", words)
                self.heard(story, 1, f"N1, {name}: taking back is silent")

    @NOT_BUILT
    def test_n2_a_run_cut_short_never_loses_the_notice_or_leaves_it_wrong(self):
        comment, assign = "issues/comments/", f"issues/{PULL}/assignees"
        for name, fail in (
            ("the comment", [f"PATCH {comment}"]),
            ("the assignment", [f"POST {assign}"]),
        ):
            with self.subTest(f"telling him, without {name}"):
                begun = Story().ci().review().look().main_check(WAITS).look_with(*fail)
                self.shows(copy.deepcopy(begun).look(), True, f"N2, cut before {name}")
                self.assertTrue(copy.deepcopy(begun).look().world["notices"], f"N2, {name}")
                self.shows(begun.push().look(), False, f"N1, cut before {name}, then a commit")
        for name, fail in (
            ("the comment", [f"PATCH {comment}"]),
            ("the assignment", [f"DELETE {assign}"]),
        ):
            with self.subTest(f"taking it back, without {name}"):
                begun = all_true().look().main_check(REFUSED).look_with(*fail)
                self.shows(copy.deepcopy(begun).look(), False, f"N1, taken back, without {name}")
                again = begun.main_check(WAITS).look().look()
                self.shows(again, True, f"N2, taken back without {name}, then his again")
        for read in ("GET git/ref/", "GET compare/", "GET commits/"):
            with self.subTest(f"nothing changes when {read} fails"):
                story = all_true().look()
                before = copy.deepcopy(story.world)
                story.look_with(read)
                self.assertNotEqual(story.said[0], 0, f"N1, {read}: the run must be red")
                self.assertEqual(story.world["writes"], before["writes"], f"N4, {read}")
                self.heard(story.look(), 1, f"N4, {read} failed once")

    @NOT_BUILT
    def test_e1_to_e5_the_five_cases_in_their_order(self):
        with self.subTest("E1 and E2: #402 at 17:07 and #403 at 18:01, just opened"):
            for story in (Story(), Story().ci(None)):
                self.shows(story.look(), False, "E1, E2")
                self.heard(story, 0, "E1, E2")
        with self.subTest("E3: #403 at 19:00, the review is ready and main-check is silent"):
            story = Story().ci().review().look()
            self.shows(story, False, "E3", ANSWER)
            self.shows(story.main_check(WAITS).look(), True, "E3, at 19:04", AGAIN)
            self.heard(story, 1, "E3")
        with self.subTest("E4: #402 at 20:44, main-check asks and there is no review"):
            story = Story().ci().main_check(WAITS).look()
            self.shows(story, False, "E4", REVIEW)
        with self.subTest("E5: #402 at 21:10, the review comes and it is his turn"):
            self.shows(story.review().look(), True, "E5", AGAIN)
            self.heard(story, 1, "E5")
            story.owner("APPROVED").main_check(PASSES).look()
            self.shows(story, True, "E5, approved", MERGE)
            self.heard(story, 1, "E5, approved")

    @NOT_BUILT
    def test_n2_his_turn_is_shown_whatever_comes_last(self):
        steps = {
            "checks": Story.ci,
            "review": Story.review,
            "main-check": lambda story: story.main_check(WAITS),
        }
        for last in steps:
            with self.subTest(f"{last} last, and only the sweep looks"):
                story = Story()
                for name, step in steps.items():
                    if name != last:
                        step(story)
                self.shows(story.look("stuck"), False, "N2, before")
                steps[last](story)
                self.shows(story.look("stuck"), True, f"N2, {last} last")
                self.heard(story, 1, f"N2, {last} last")
        with self.subTest("nothing needs a person"):
            self.shows(all_true(PASSES).look(), True, "N2, passes", AGAIN)
        with self.subTest("only main was added to a reviewed version"):
            story = all_true().look().main_moves().look().push(main=True).ci().look()
            self.shows(story, False, "N2, only main", ANSWER)
            self.shows(story.main_check(WAITS).look(), True, "N2, only main")
            self.heard(story, 2, "N2, a new version is a new notice")

    @NOT_BUILT
    def test_n6_a_workflow_looks_when_it_should_and_starts_no_circle(self):
        self.assertTrue(DRAFT.is_file(), "N2: there is no tools/loop_guard/loop-turn.yml")
        text = DRAFT.read_text(encoding="utf-8")
        starts = re.search(r"^on:\n(.*?)^\S", text, re.M | re.S)[1]
        heard = re.search(r"^ +workflows: \[(.*)\]", starts, re.M)[1].split(", ")
        self.assertEqual({"ci", DECIDER["check"]} - set(heard), set(), "N2: what wakes it")
        self.assertRegex(starts, r"types: \[completed\]", "N2: when they end")
        self.assertRegex(starts, r"cron: .+ \* \* \* \*", "N2: also by the clock")
        self.assertIn("tools.loop_guard.cli --open", text, "N2: every open pull request")
        self.assertIn("conclusion != 'skipped'", text, "N2: a skipped run says nothing new")
        self.assertIn("cancel-in-progress: false", text, "N2: no run is cut short by the next")
        self.assertIn("checks: read", text, "N1: it can read the checks")
        self.assertIn('LOOP_TURN: "stuck"', text, "N5: it says what is stuck")
        for name in ("loop-guard.yml", "loop-guard-main.yml"):
            other = (GUARD / name).read_text(encoding="utf-8")
            self.assertTrue('LOOP_TURN: "on"' in other, f"N1: {name} keeps the old rule")
        self.assertIn("group: loop-guard-${{ matrix.pull }}", text, "N4: never two at once")
        self.assertIn("ref: ${{ github.event.repository.default_branch }}", text, "N3: main's code")
        name = re.search(r"^name: (.+)$", DRAFT.read_text(encoding="utf-8"), re.M)[1].strip()
        for file in ("tools/main_check/main-check.yml", ".github/workflows/main-check.yml"):
            text = (ROOT / file).read_text(encoding="utf-8")
            heard = re.search(r"^ +workflows: \[(.*)\]", text, re.M)[1].split(", ")
            self.assertNotIn(name, heard, f"N6: {file} would run after every {name}")

    @NOT_BUILT
    def test_n3_a_sign_is_all_it_ever_writes(self):
        self.assertTrue(DRAFT.is_file(), "N3: there is no tools/loop_guard/loop-turn.yml")
        text = DRAFT.read_text(encoding="utf-8")
        given = set(re.findall(r"^ +([a-z-]+: write)\b", text, re.M))
        self.assertEqual(given, {"pull-requests: write", "issues: write"}, "N3: what it may write")
        self.assertNotRegex(text, r"write-all|secrets\.", "N3: what it may write")
        for answer in (WAITS, PASSES):
            story = all_true(answer).look().push().look()
            self.assertTrue(story.world["notices"], "N3: he was never told")
            self.assertEqual(story.world["others"], [], "N3: a write that is not a sign")
            self.assertTrue(story.world["pull"]["draft"], "N3: he alone ends the draft")

    def test_n3_nothing_that_decides_reads_a_sign(self):
        """A control: true today, and it must stay so."""
        live = ROOT / ".github/workflows/main-check.yml"
        for file in [live, *(ROOT / "tools/main_check").glob("*.*")]:
            if file.suffix in (".py", ".yml", ".toml"):
                text = file.read_text(encoding="utf-8").lower()
                for sign in ("loop:", "assignee", 'draft"', "loop-turn", "your turn"):
                    self.assertFalse(sign in text, f"N3: {file.name} reads {sign}")

    @NOT_BUILT
    def test_n4_he_hears_once_for_each_version(self):
        story = all_true().look()
        self.heard(story, 1, "N4: told")
        story.look().look("stuck").owner("APPROVED").look().main_check(PASSES).look()
        self.heard(story, 1, "N4: more looks, and his own approval")
        story.world["pull"]["assignees"] = []  # he took himself off
        self.heard(story.look(), 1, "N4: he took himself off")
        story.push().look().ci().review().main_check(WAITS).look().look()
        self.shows(story, True, "N4, the next version")
        self.heard(story, 2, "N4: the next version")
        with self.subTest("a version that was ready before anything looked"):
            fresh = all_true().look().push().ci().review().main_check(WAITS).look()
            self.shows(fresh, True, "N4, ready before a look")
            self.heard(fresh, 2, "N4: ready before a look")
        with self.subTest("taken back, then true again: decision 2"):
            story.main_check(REFUSED).look().main_check(WAITS).look()
            self.shows(story, True, "N4, true again")
            self.heard(story, 3, "N4: taken back, then true again")
        with self.subTest("assigned already, by a question"):
            story = Story().ci().review()
            story.world["pull"]["assignees"] = [{"login": OWNER}]
            self.heard(story.main_check(WAITS).look(), 1, "N4: GitHub is silent on a second one")

    @NOT_BUILT
    def test_n5_a_loop_that_went_quiet_is_told_once(self):
        flat = Story().ci().review("changes").push().ci().review("changes").push()
        flat.ci().review().main_check(WAITS)
        for name, begun, words in (
            ("main-check never answers", Story().ci().review(), ANSWER),
            ("main moved and nobody is left", all_true().look().main_moves(), MAIN),
            ("no review comes", Story().ci().main_check(WAITS), REVIEW),
            ("the rounds do not converge", flat, DECISION),
        ):
            with self.subTest(name):
                before = len(begun.world["notices"])
                early = copy.deepcopy(begun).older(1).look("stuck")
                self.heard(early, before, f"N5, {name}: too early")
                story = begun.older(6).look("stuck").look("stuck")
                self.shows(story, False, f"N5, {name}", words)
                self.assertEqual(story.world["notices"][before:], ["named"], f"N5, {name}")
                told = [one["body"] for one in story.world["comments"] if STUCK in one["body"]]
                self.assertEqual(len(told), 1, f"N5, {name}")
        with self.subTest("his turn in between, then main moves and nobody is left"):
            story = Story().ci().review().older(6).look("stuck")
            story.main_check(WAITS).look("stuck").main_moves().older(6).look("stuck")
            self.assertEqual(story.world["notices"], ["named", "assigned", "named"], "N5: again")
        with self.subTest("main keeps moving and nobody is left"):
            story = all_true().look().older(1).main_moves().older(3).main_moves().older(3)
            story.main_moves().look("stuck")
            self.assertEqual(story.world["notices"], ["assigned", "named"], "N5: main moves on")
        with self.subTest("a review or a first commit of main is news"):
            for story in (Story().ci().main_check(WAITS).older(6).review("changes"),
                          all_true().look().older(6).main_moves()):  # fmt: skip
                before = len(story.world["notices"])
                self.heard(story.look("stuck"), before, "N5: something just happened")
        with self.subTest("main-check never reads his approval"):
            story = all_true().look().owner("APPROVED").older(6).look("stuck").look("stuck")
            self.shows(story, True, "N5, approved", READING)
            self.assertEqual(story.world["notices"], ["assigned", "named"], "N5: approved")
        with self.subTest("his turn is not stuck, however long he takes"):
            self.heard(all_true().look().older(30).look("stuck"), 1, "N5: he may take his time")

    @NOT_BUILT
    def test_n7_the_line_says_what_to_do_and_a_question_keeps_him(self):
        early = Story().ci().owner("APPROVED").review().main_check(WAITS).look()
        self.shows(early, True, "N7, approved before main-check asked", AGAIN)
        self.shows(all_true().owner("APPROVED").look(), True, "N7, approved after", READING)
        asked = "**A question**\n\n```loop-question\noptions: a, b\nwords: 1\n```\n"
        self.shows(all_true(PASSES).look(), True, "N7, passes and not approved", AGAIN)
        story = all_true().look().comment(AGENT, asked).push().look()
        self.assertEqual((story.label, story.assigned), (False, True), "N7: a question waits")
        self.assertTrue(story.lines[0].startswith(NEEDED), f"N7, a question: {story.lines}")
        self.assertIn(QUESTION, story.lines[0], "N7, a question")
        self.shows(story.comment(OWNER, "Answer: a").look(), False, "N7, answered")
        story = Story().ci().review().comment(AGENT, asked).main_check(WAITS).look()
        self.assertFalse(story.label, "N7: his answer may still change the version")
        self.assertTrue(story.lines[0].startswith(NEEDED), f"N7, a question: {story.lines}")
        self.shows(story.comment(OWNER, "Answer: a").look(), True, "N7, answered, and his turn")
        self.heard(story, 1, "N7, answered, and his turn")
        guards = [one for one in story.world["comments"] if one["user"]["login"] == BOT]
        first = guards[0]["body"].splitlines()
        self.assertEqual(first[0], MARKER, "N7: the guard's own comment")
        over = all_true()
        over.world["pull"]["state"] = "closed"
        self.assertEqual(over.look().world["writes"], [], "N7: a closed one is left alone")
        mine = Story(OWNER).ci().main_check(WAITS).look()
        self.assertEqual((mine.assigned, mine.lines), (False, []), "N7: his own pull request")

    @NOT_BUILT
    def test_n3_the_sessions_go_by_the_facts_and_set_no_sign(self):
        engineer, reviewer = (
            (ROOT / "tools/loop" / name).read_text(encoding="utf-8")
            for name in ("engineer.md", "reviewer.md")
        )
        self.assertTrue("-F draft=true" in engineer, "N1: a build does not open as a draft")
        # Between this build's merge and the owner's switch, a session still has to tell him.
        self.assertTrue(NO_LINE in engineer, "N2: nobody tells him until the switch is on")
        for name, text in (("engineer.md", engineer), ("reviewer.md", reviewer)):
            self.assertFalse("ready_for_review" in text, f"N4: {name} ends a draft")
            old = "`ready`, assign him"
            self.assertFalse(old in text, f"N4: {name} assigns him at `ready`")
            for sign in (".labels[].name", "look at the label"):
                self.assertFalse(sign in text, f"N3: {name} skips a review because of a sign")
        story = all_true().main_moves().push(main=True).ci().main_check(WAITS)
        self.assertIn("not yet:", story.after(), "N3: the facts say that no review is needed")
        story = all_true().push().ci().main_check(WAITS)
        self.assertIn("not ready", story.after(), "N3: the facts say that it needs a review")


if __name__ == "__main__":
    pretend(sys.argv[1], sys.argv[2:])
