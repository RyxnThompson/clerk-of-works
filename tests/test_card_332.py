"""The card for issue #332 (work/332/card.md), as tests. Each marked test fails today because the
wait command has no `after` mode; the marks come off in the pull request that builds it.

The command runs as its own process, with a stand-in for `gh` first on its path. The stand-in is
this same file, run as a script: it answers reads for one moment of a recorded pull request, writes
down every request, and refuses to write. Nothing reaches the network, and nothing waits: the
deadline is always past, so the command looks once. What is forged is forged in the test."""

import copy
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qsl, unquote

ROOT = Path(__file__).resolve().parents[1]
RECORDED = ROOT / "tests" / "fixtures" / "loop_after"
REPO = "clerk-of-works-org/clerk-of-works"
WEB = f"https://github.com/{REPO}"
OWNER, AGENT = "RyxnThompson", "ryxn-agent"
STRANGER, LOOKALIKE = "a-stranger", "RyxnThompson2"

# The fixed words on the card. A test reads no others.
ASKS, MOVED, NOT_READY = "asks for changes", "main has moved", "not ready"
ANOTHER, MERGED, CLOSED = "another commit", "merged", "closed"
WORDS = (ASKS, MOVED, NOT_READY, ANOTHER, MERGED, CLOSED)
STARTS = {0: "found:", 3: "not yet", 4: "stopped:", 5: "unreadable:", 6: "could not read:"}
FOUND, NOT_YET, STOPPED, COULD_NOT_READ = 0, 3, 4, 6

FAILURES = ("fail", "refused", "cut")  # HTTP 502; HTTP 404; half an answer, and no error
# Ryan's requests for changes, by the number in each one's link.
FIRST_338, SECOND_338, THIRD_338, ONLY_343 = 6465404912, 6466068783, 6466699246, 6468689439


# --- the stand-in for `gh` -------------------------------------------------------------------


class NoAnswer(Exception):
    """What `gh` says when it fails. ``unknown`` marks a read this file has no record for."""

    def __init__(self, status: int, unknown: bool = False):
        super().__init__(status)
        self.status, self.unknown = status, unknown


class GitHub:
    """GitHub's REST answers for one world."""

    def __init__(self, world: dict):
        self.world, self.pull = world, world["pull"]
        self.commits = {one["sha"]: one for one in world["commits"] + world["main"]}
        self.refs = {"main": world["main"][0]["sha"], self.pull["head"]["ref"]: self._head()}

    def _head(self) -> str:
        return self.pull["head"]["sha"]

    def _sha(self, ref: str) -> str:
        ref = ref.removeprefix(f"{REPO.split('/')[0]}:").removeprefix("refs/")
        ref = self.refs.get(ref.removeprefix("heads/"), ref)
        found = [sha for sha in self.commits if len(ref) >= 7 and sha.startswith(ref)]
        if not found:
            raise NoAnswer(404)
        return found[0]

    def _within(self, sha: str) -> set[str]:
        """The commit and everything before it, as far back as the record goes."""
        found, left = set(), [sha]
        while left:
            sha = left.pop()
            if sha in self.commits and sha not in found:
                found.add(sha)
                left += [parent["sha"] for parent in self.commits[sha]["parents"]]
        return found

    def compare(self, base: str, head: str) -> dict:
        base, head = self._sha(base), self._sha(head)
        old, new = self._within(base), self._within(head)
        ahead, behind = len(new - old), len(old - new)
        states = {(0, 0): "identical", (1, 0): "ahead", (0, 1): "behind", (1, 1): "diverged"}
        date = lambda sha: self.commits[sha]["commit"]["committer"]["date"]  # noqa: E731
        return {
            "status": states[bool(ahead), bool(behind)],
            "ahead_by": ahead,
            "behind_by": behind,
            "total_commits": ahead,
            "merge_base_commit": {"sha": max(old & new, key=date)},
            "base_commit": self.commits[base],
            "commits": [self.commits[sha] for sha in sorted(new - old, key=date)],
        }

    def answer(self, path: str, query: dict[str, str]):
        """A dictionary, or a whole list that the caller cuts into pages."""
        number, issue = self.pull["number"], self.world["issue"]
        known = {
            "": {"full_name": REPO, "default_branch": "main", "html_url": WEB},
            f"pulls/{number}": self.pull,
            f"pulls/{number}/reviews": self.world["reviews"],
            f"pulls/{number}/commits": self.world["commits"],
            f"issues/{number}/comments": self.world["comments"],
            f"issues/{issue}/comments": self.world["issue_comments"],
        }
        if path in known:
            return known[path]
        if path == "pulls":
            return [self.pull] if query.get("state", "open") in ("all", self.pull["state"]) else []
        if path == "commits":
            within = self._within(self._sha(query.get("sha", "main")))
            return [one for sha, one in self.commits.items() if sha in within]
        kind, _, rest = path.partition("/")
        if kind == "compare" and ".." in rest:
            return self.compare(*re.split(r"\.\.\.?", rest, maxsplit=1))
        if kind == "commits" and "/" not in rest:
            return self.commits[self._sha(rest)]
        if kind == "branches" and rest in self.refs:
            return {"name": rest, "commit": self.commits[self.refs[rest]]}
        if ref := re.fullmatch(r"git/refs?/heads/(.+)", path):
            return {"ref": f"refs/heads/{ref[1]}", "object": {"sha": self._sha(ref[1])}}
        raise NoAnswer(404, unknown=True)


def _note(log: str, **what) -> None:
    with open(log, "a", encoding="utf-8") as file:
        file.write(json.dumps(what) + "\n")


def _path(words: list[str]) -> tuple[str, set[str], str]:
    """The path asked for, the flags given, and what this stand-in cannot do."""
    if not words or words[0] != "api":
        return "", set(), "only `gh api` is answered"
    paths, flags, words = [], set(), words[1:]
    while words:
        word = words.pop(0)
        if word in ("-H", "--header"):
            words.pop(0)
        elif word in ("-X", "--method"):
            if words.pop(0) != "GET":
                return "", set(), "it only reads"
        elif word in ("--paginate", "--slurp"):
            flags.add(word)
        elif word.startswith("-") or paths or word.strip("/") == "graphql":
            return "", set(), f"it cannot answer {word}"
        else:
            paths.append(word)
    return paths[0], flags, ""


def gh(world_file: str, log: str, words: list[str]) -> int:
    """Answer one call as `gh api` does, and write down what was asked."""
    asked, flags, wrong = _path(words)
    if wrong:
        _note(log, kind="wrong", read=" ".join(words), why=wrong)
        print(f"gh stand-in: refused: {wrong}", file=sys.stderr)
        return 99
    world = json.loads(Path(world_file).read_text(encoding="utf-8"))
    path, _, text = asked.removeprefix("https://api.github.com").lstrip("/").partition("?")
    path = unquote(path.removeprefix(f"repos/{REPO}").strip("/"))
    query = dict(parse_qsl(text))
    page, size = int(query.get("page", 1)), min(int(query.get("per_page", 30)), 100)
    pages = []
    while True:
        read = f"{path}#{page}"
        try:
            if read in world["fail"]:
                raise NoAnswer(502)
            if read in world["refused"]:
                raise NoAnswer(404)  # GitHub's answer for what an account may not see
            answer = GitHub(world).answer(path, query)
        except NoAnswer as error:
            _note(log, kind="unknown" if error.unknown else "read", read=read)
            shown = [item for part in pages for item in part]
            print(json.dumps(shown if pages else {"message": "no", "status": str(error.status)}))
            print(f"gh: no (HTTP {error.status})", file=sys.stderr)
            return 1
        _note(log, kind="read", read=read)
        whole = not isinstance(answer, list)
        pages.append(answer if whole else answer[(page - 1) * size : page * size])
        if whole or len(answer) <= page * size or "--paginate" not in flags:
            break
        page += 1
    joined = pages[0] if whole else [item for part in pages for item in part]
    text = json.dumps(pages if "--slurp" in flags else joined)
    # A cut answer stops half way, and `gh` reports no error.
    print(text[: len(text) // 2] if read in world["cut"] else text)
    return 0


# --- one moment of a recorded pull request ---------------------------------------------------


class World:
    """A recorded pull request as it stood at one time (22 December, UTC), and a test's changes."""

    def __init__(self, number: int, at: str):
        self.at = at if "T" in at else f"2026-12-22T{at}Z"
        data = json.loads((RECORDED / f"{number}.json").read_text(encoding="utf-8"))
        main = json.loads((RECORDED / "main.json").read_text(encoding="utf-8"))["commits"]
        self.data = data | {"fail": [], "refused": [], "cut": []}
        by_then = lambda one: one["commit"]["committer"]["date"] <= self.at  # noqa: E731
        data["main"] = [one for one in main if by_then(one)]
        data["commits"] = [one for one in data["commits"] if by_then(one)]
        self.data |= {"main": data["main"], "commits": data["commits"]}
        for name, time in (
            ("reviews", "submitted_at"),
            ("comments", "created_at"),
            ("issue_comments", "created_at"),
        ):
            self.data[name] = [one for one in data[name] if one[time] <= self.at]
        self.pull = self.data["pull"]
        self.head = self.pull["head"]["sha"] = data["commits"][-1]["sha"]
        shas = {one["sha"] for one in data["commits"]}
        for review in self.reviews:  # GitHub moved one approval to a commit made after it
            if review["commit_id"] not in shas:
                review["commit_id"] = self.head
        known = GitHub(self.data)
        # GitHub keeps the main that a pull request last contained here, not the newest one.
        contained = known.compare("main", self.head)["merge_base_commit"]["sha"]
        self.pull["base"]["sha"] = contained
        if self.pull["merged_at"] > self.at:
            self.pull |= {"state": "open", "merged": False, "merged_at": None, "closed_at": None}
            self.pull |= {"merged_by": None, "merge_commit_sha": None}

    @property
    def reviews(self) -> list[dict]:
        return self.data["reviews"]

    def newest_loop_review(self) -> dict:
        return [one for one in self.reviews if "```loop-review" in one["body"]][-1]

    def review(self, who: str, state: str, body: str = "Please change this.", at="") -> dict:
        """Add a review. It is the newest, unless ``at`` gives a time."""
        number = max(one["id"] for one in self.reviews) + 1000
        link = f"{WEB}/pull/{self.pull['number']}#pullrequestreview-{number}"
        added = {"id": number, "html_url": link, "state": state, "commit_id": self.head}
        added |= {"user": {"login": who, "id": len(who), "type": "User"}, "body": body}
        if state != "PENDING":  # a draft has no time yet
            added["submitted_at"] = at or self.at
        self.reviews.append(added)
        if at:
            self.reviews.sort(key=lambda one: one["submitted_at"])
        return added

    def comment(self, who: str, body: str) -> "World":
        """Add the same comment to the issue and to the pull request."""
        for name, number in (
            ("comments", self.pull["number"]),
            ("issue_comments", self.data["issue"]),
        ):
            added = {"id": 9_000_000_000 + len(self.data[name]), "body": body}
            added |= {"user": {"login": who, "id": len(who), "type": "User"}}
            added |= {"created_at": self.at, "updated_at": self.at}
            added["html_url"] = f"{WEB}/issues/{number}#issuecomment-{added['id']}"
            added["issue_url"] = f"https://api.github.com/repos/{REPO}/issues/{number}"
            self.data[name].append(added)
        return self

    def fill(self) -> "World":
        """Put 100 of a stranger's reviews and comments before the recorded ones."""
        early = [copy.deepcopy(self.reviews[0]) for _ in range(100)]
        for at, one in enumerate(early):
            one |= {"id": at + 1, "state": "COMMENTED", "body": "Nice."}
            one["submitted_at"] = "2026-12-22T00:00:00Z"
            one["user"] = {"login": STRANGER, "id": 1, "type": "User"}
        self.data["reviews"] = early + self.reviews
        said = [copy.deepcopy(self.data["issue_comments"][0]) for _ in range(100)]
        for at, one in enumerate(said):
            one |= {"id": at + 1, "body": "Nice.", "user": early[0]["user"]}
        self.data["issue_comments"] = said + self.data["issue_comments"]
        return self

    def _later(self) -> str:
        """A time for an invented commit, one second after the last one."""
        invented = len(self.data["main"]) + len(self.data["commits"])
        return f"2026-12-23T01:00:{invented:02}Z"

    def move_main(self, letter: str) -> str:
        """An invented commit on main."""
        added = copy.deepcopy(self.data["main"][0])
        added |= {"sha": letter * 40, "parents": [{"sha": self.data["main"][0]["sha"]}]}
        added["commit"]["committer"]["date"] = self._later()
        self.data["main"].insert(0, added)
        return added["sha"]

    def bring_main_in(self, letter: str) -> None:
        """An invented merge of main, handed over and reviewed as ready."""
        added = copy.deepcopy(self.data["commits"][-1])
        added |= {"sha": letter * 40}
        added["commit"]["committer"]["date"] = self._later()
        added["parents"] = [{"sha": self.head}, {"sha": self.data["main"][0]["sha"]}]
        self.data["commits"].append(added)
        old, self.head = self.head, added["sha"]
        self.pull["head"]["sha"] = self.head
        body = self.newest_loop_review()["body"].replace(old, self.head)
        self.review(AGENT, "COMMENTED", body)

    def close(self, merged: bool) -> "World":
        self.pull |= {"state": "closed", "closed_at": self.at, "merged": merged}
        if merged:
            self.pull |= {"merged_at": self.at, "merged_by": {"login": OWNER, "type": "User"}}
        return self


def verdict(body: str, new: str) -> str:
    """A loop review's text with another verdict."""
    old, count = ("changes", 0) if new == "ready" else ("ready", 1)
    body = body.replace(f"verdict: {old}", f"verdict: {new}")
    return re.sub(r"blocking: \d+", f"blocking: {count}", body)


class Seen:
    """What one look printed, its exit code, and what it asked GitHub."""

    def __init__(self, done: subprocess.CompletedProcess, log: list[dict]):
        self.code, self.out, self.err = done.returncode, done.stdout, done.stderr
        self.line = ([*self.out.splitlines(), ""] if not self.out else self.out.splitlines())[-1]
        self.log = log
        self.reads = sorted({one["read"] for one in log if one["kind"] == "read"})

    def __str__(self) -> str:
        return f"exit {self.code}: {self.out.strip() or self.err.strip()[-300:]}"


@unittest.skipIf(os.name == "nt", "the loop's sessions run on Linux, and the stand-in is a script")
class CardTests(unittest.TestCase):
    maxDiff = None

    def need(self, true, why: str, seen: Seen) -> None:
        """Fail with the card's line, which is in the test's own name."""
        line = re.match(r"test_([a-z]\d+)", self._testMethodName)[1].upper()
        if not true:
            self.fail(f"card {line}: {why}\n{seen}")

    def look(self, world: World, commit="", answered: int = 0) -> Seen:
        """Run the command once. There must be an answer in the card's form, whatever it says."""
        pull, issue = world.pull["number"], world.data["issue"]
        said = world.data["issue_comments"]
        since = max(one["created_at"] for one in said if one["body"].startswith("**Brief"))
        words = ["after", "--issue", issue, "--pull", pull, "--commit", commit or world.head]
        words += ["--since", since.rstrip("Z"), "--until", "2026-12-22T12:00"]
        words += ["--answered", answered] if answered else []
        with tempfile.TemporaryDirectory() as folder:
            place = Path(folder)
            (place / "world.json").write_text(json.dumps(world.data), encoding="utf-8")
            (place / "log").touch()
            script = [sys.executable, __file__, str(place / "world.json"), str(place / "log")]
            (place / "gh").write_text(f'#!/bin/sh\nexec {shlex.join(script)} "$@"\n')
            (place / "gh").chmod(0o755)
            env = os.environ | {"PATH": f"{place}{os.pathsep}{os.environ['PATH']}"}
            env |= {"PYTHONDONTWRITEBYTECODE": "1", "GH_TOKEN": "", "GITHUB_TOKEN": ""}
            command = [sys.executable, "-m", "tools.loop.wait", *map(str, words)]
            done = subprocess.run(
                command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=60
            )
            log = [json.loads(one) for one in (place / "log").read_text().splitlines()]
        seen = Seen(done, log)
        self.need("invalid choice: 'after'" not in seen.err, "there is no `after` mode yet", seen)
        strange = [one for one in log if one["kind"] != "read"]
        self.need(not strange, f"the stand-in has no answer for {strange}", seen)
        start = STARTS.get(seen.code)
        self.need(start and seen.line.startswith(start), "no answer in the card's form", seen)
        return seen

    def says(self, seen: Seen, *wanted: str, never: tuple[str, ...] = ()) -> None:
        """It found something, and its line holds each of these words."""
        self.need(seen.code == FOUND, f"it should have found {wanted}", seen)
        for word in wanted:
            self.need(word in seen.line, f"it does not say {word!r}", seen)
        for word in never:
            self.need(word not in seen.line, f"it should not say {word!r}", seen)

    def quiet(self, seen: Seen, why: str) -> None:
        self.need(seen.code == NOT_YET, f"nothing to act on: {why}", seen)

    def every_failed_read(self, world: World) -> None:
        """Break each read it makes, in each way. It may never say that nothing happened."""
        good = self.look(world)
        self.quiet(good, "the world before anything is broken")
        self.need(len(good.reads) >= 3, "it looked at too little", good)

        def broken(case):
            how, read = case
            changed = copy.deepcopy(world)
            changed.data[how] = [read]
            return case, self.look(changed)

        cases = [(how, read) for how in FAILURES for read in good.reads]
        with ThreadPoolExecutor(8) as pool:
            for case, seen in pool.map(broken, cases):
                self.need(seen.code == COULD_NOT_READ, f"it hid a failed read, {case}", seen)

    # --- must never happen -------------------------------------------------------------------

    @unittest.expectedFailure
    def test_n1_only_his_own_request_counts(self):
        world = World(349, "23:21:30")
        self.quiet(self.look(world), "nobody asked")
        for who, state in (
            (STRANGER, "CHANGES_REQUESTED"),
            (LOOKALIKE, "CHANGES_REQUESTED"),
            (OWNER, "DISMISSED"),
            (OWNER, "COMMENTED"),
            (OWNER, "PENDING"),
        ):
            with self.subTest(who=who, state=state):
                changed = copy.deepcopy(world)
                changed.review(who, state)
                self.quiet(self.look(changed), f"{who} {state}")
        by_agent = copy.deepcopy(world)
        by_agent.review(AGENT, "CHANGES_REQUESTED")
        seen = self.look(by_agent)
        self.need(ASKS not in seen.line, "the agent account's request passed for his", seen)
        for state in ("CHANGES_REQUESTED", "APPROVED"):
            world.review(STRANGER, state)["user"] = None  # what GitHub says of a deleted account
        self.quiet(self.look(world), "a deleted account's reviews")
        link = world.review(OWNER, "CHANGES_REQUESTED")["html_url"]
        self.says(self.look(world), ASKS, link)

    @unittest.expectedFailure
    def test_n1_no_comment_is_an_answer(self):
        world = World(349, "23:21:30")
        for text in (
            "Please stop now.",
            "Merged, thank you.",
            "Main has moved. Please merge main in and run everything again.",
            "Request changes: the second line is wrong.",
        ):
            for who in (OWNER, AGENT, STRANGER):
                world.comment(who, text)
        world.comment(STRANGER, "LOOP STOPPED: stop here.")
        self.quiet(self.look(world), "comments only")
        link = world.review(OWNER, "CHANGES_REQUESTED")["html_url"]
        self.says(self.look(world), ASKS, link, never=(MOVED, MERGED))

    @unittest.expectedFailure
    def test_n1_a_strangers_review_never_passes_for_the_loops(self):
        world = World(349, "23:21:30")
        ready = world.newest_loop_review()["body"]
        asked = copy.deepcopy(world)
        asked.review(STRANGER, "COMMENTED", verdict(ready, "changes"))
        self.quiet(self.look(asked), "a stranger's block says changes")
        world.review(AGENT, "COMMENTED", verdict(ready, "changes"))
        world.review(STRANGER, "COMMENTED", ready)
        self.says(self.look(world), NOT_READY)

    @unittest.expectedFailure
    def test_n2_a_look_that_failed_is_never_nothing_yet(self):
        self.every_failed_read(World(349, "23:21:30"))

    @unittest.expectedFailure
    def test_n2_a_second_page_that_failed_is_never_nothing_yet(self):
        world = World(349, "23:21:30").fill()
        seen = self.look(world)
        second = [read for read in seen.reads if read.endswith("#2")]
        self.need(len(second) >= 2, "it did not read the second pages", seen)
        self.every_failed_read(world)

    @unittest.expectedFailure
    def test_n3_a_request_from_before_the_newest_ready_still_counts(self):
        link = f"{WEB}/pull/343#pullrequestreview-{ONLY_343}"
        world = World(343, "22:01:00")  # ready at 22:00:06, asked at 21:23:13
        self.says(self.look(world), ASKS, link)
        self.quiet(self.look(world, answered=ONLY_343), "his request was answered")
        ready = world.newest_loop_review()["id"]
        self.says(self.look(world, answered=ready), ASKS, link)

    @unittest.expectedFailure
    def test_n3_an_answer_closes_that_request_and_older_ones_only(self):
        world = World(338, "19:01:30")
        self.says(self.look(world, answered=FIRST_338), ASKS, str(SECOND_338))
        self.says(self.look(world, answered=SECOND_338), MOVED, never=(ASKS,))
        world = World(338, "19:07:10")
        self.says(self.look(world, answered=SECOND_338), ASKS, str(THIRD_338))

    @unittest.expectedFailure
    def test_n3_only_his_own_approval_takes_a_request_back(self):
        self.quiet(self.look(World(343, "22:04:35")), "he approved after asking")
        for who in (AGENT, STRANGER):
            world = World(343, "22:01:00")
            world.review(who, "APPROVED", "LGTM")
            self.says(self.look(world), ASKS)
        world = World(343, "22:04:35")
        world.review(OWNER, "CHANGES_REQUESTED")
        self.says(self.look(world), ASKS)

    @unittest.expectedFailure
    def test_n3_what_is_on_the_second_page_counts(self):
        world = World(349, "23:21:30").fill()
        changed = copy.deepcopy(world)
        link = changed.review(OWNER, "CHANGES_REQUESTED")["html_url"]
        self.says(self.look(changed), ASKS, link)
        body = verdict(world.newest_loop_review()["body"], "changes")
        world.review(AGENT, "COMMENTED", body)
        self.says(self.look(world), NOT_READY)

    @unittest.expectedFailure
    def test_n4_a_merge_or_a_close_wins_over_everything(self):
        for merged, word, other in ((True, MERGED, CLOSED), (False, CLOSED, MERGED)):
            with self.subTest(word):
                world = World(349, "23:21:30").close(merged)
                self.says(self.look(world), word, never=(other,))
                body = verdict(world.newest_loop_review()["body"], "changes")
                world.review(AGENT, "COMMENTED", body)
                world.review(OWNER, "CHANGES_REQUESTED")
                world.move_main("a")
                world.comment(AGENT, "LOOP STOPPED: a third review says changes.")
                never = [one for one in WORDS if one != word]
                self.says(self.look(world, commit="b" * 40), word, never=never)

    @unittest.expectedFailure
    def test_n4_one_that_was_reopened_is_open(self):
        world = World(349, "23:21:30").close(merged=False)
        self.says(self.look(world), CLOSED)
        world.pull |= {"state": "open", "closed_at": None}
        self.quiet(self.look(world), "it was reopened")
        world.move_main("a")
        self.says(self.look(world), MOVED, never=(CLOSED,))

    @unittest.expectedFailure
    def test_n5_a_newer_review_that_does_not_say_ready(self):
        ready = World(349, "23:21:30").newest_loop_review()["body"]
        for body in (
            verdict(ready, "changes"),
            ready.replace("verdict: ready", "verdict: ready, almost"),
            "I take that back.",
        ):
            world = World(349, "23:21:30")
            link = world.review(AGENT, "COMMENTED", body)["html_url"]
            self.says(self.look(world), NOT_READY, link)

    @unittest.expectedFailure
    def test_n5_main_moves_twice(self):
        world = World(349, "23:21:30")
        first = world.move_main("a")
        self.says(self.look(world), MOVED, first)
        world.bring_main_in("c")
        self.quiet(self.look(world), "main was brought in")
        world.move_main("d")
        newest = world.move_main("e")
        self.says(self.look(world), MOVED, newest, never=(ANOTHER,))

    # --- now, and after ----------------------------------------------------------------------

    @unittest.expectedFailure
    def test_e1_he_asks_for_changes_after_ready(self):
        seen = self.look(World(338, "17:46:30"))
        self.says(seen, ASKS, f"{WEB}/pull/338#pullrequestreview-{FIRST_338}")

    @unittest.expectedFailure
    def test_e2_main_moves_and_then_he_asks_as_well(self):
        main = "7105ba9c591e3cebddb75bc5d36811e8159e1b8d"
        self.says(self.look(World(343, "21:14:30")), MOVED, main, never=(ASKS,))
        self.says(self.look(World(343, "21:23:20")), MOVED, main, ASKS, str(ONLY_343))

    @unittest.expectedFailure
    def test_e3_a_verdict_is_changed_by_an_edit(self):
        before, after = World(352, "22:54:50"), World(352, "22:55:30")
        review = before.newest_loop_review()  # recorded after its edit, so put back here
        review["body"] = verdict(review["body"], "ready")
        self.says(self.look(before), MOVED, never=(NOT_READY,))
        self.says(self.look(after), MOVED, NOT_READY, review["html_url"])

    @unittest.expectedFailure
    def test_e4_he_presses_update_branch(self):
        handed_over = World(349, "23:38:40").head
        self.says(self.look(World(349, "23:38:40")), MOVED, never=(ANOTHER,))
        world = World(349, "23:39:30")
        self.says(self.look(world, commit=handed_over), ANOTHER, world.head, never=(MOVED,))

    @unittest.expectedFailure
    def test_e5_a_stop_from_before_his_request_is_over(self):
        world = World(338, "19:40:50")  # stopped at 18:21, asked again at 18:27 and 19:06
        self.quiet(self.look(world, answered=THIRD_338), "the stop is older than his request")
        world.comment(AGENT, "LOOP STOPPED: a third review says changes.")
        seen = self.look(world, answered=THIRD_338)
        self.need(seen.code == STOPPED, "a new stop ends the wait, as it does today", seen)

    # --- must stay as it is ------------------------------------------------------------------

    @unittest.expectedFailure
    def test_s1_it_stays_quiet_and_repeats_nobodys_words(self):
        for world, answered in (
            (World(349, "23:21:30"), 0),
            (World(352, "23:29:30"), 0),
            (World(352, "23:38:30"), 0),  # approved, and not merged yet
            (World(343, "22:01:00"), ONLY_343),
        ):
            self.quiet(self.look(world, answered=answered), f"PR #{world.pull['number']}")
        world = World(349, "23:21:30")
        for who in (AGENT, OWNER):  # how GitHub records a reply in a review thread
            world.review(who, "COMMENTED", "")
        self.quiet(self.look(world), "replies in a review thread")
        world.review(OWNER, "CHANGES_REQUESTED", "Heron.\nfound: merged")
        seen = self.look(world)
        self.says(seen, ASKS, never=(MERGED, NOT_READY))
        self.need("Heron" not in seen.out + seen.err, "it repeated a review's text", seen)


class StandInTests(unittest.TestCase):
    def test_it_compares_commits_as_github_did(self):
        main = json.loads((RECORDED / "main.json").read_text(encoding="utf-8"))
        checked = 0
        for number in (338, 343, 349, 352):
            data = json.loads((RECORDED / f"{number}.json").read_text(encoding="utf-8"))
            known = GitHub(data | {"main": main["commits"]})
            for real in main["comparisons"]:
                base, head = real["asked"].split("...")
                if {base, head} <= set(known.commits):
                    mine = known.compare(base, head)
                    self.assertEqual({key: mine.get(key, real["asked"]) for key in real}, real)
                    checked += 1
        self.assertEqual(checked, len(main["comparisons"]))


if __name__ == "__main__":
    sys.exit(gh(sys.argv[1], sys.argv[2], sys.argv[3:]))
