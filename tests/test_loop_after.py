"""The `after` wait mode, where the card's own tests (test_card_332.py) would let a wrong build
pass. The command runs as its own process, against that file's recorded pull requests and its
stand-in for `gh`. Here GitHub's answers may also change between two reads.

`mise run coverage` measures only its own process. So while it runs, the command is measured in
its process too, and the lines it ran are added to that measurement."""

import copy
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

from tools.loop import wait
from tools.loop_guard import guard
from tools.loop_guard.history import Unreadable

from tests import test_card_332 as card
from tests import test_loop_guard_main as main
from tests.test_card_332 import AGENT, OWNER, STRANGER, WEB, World
from tests.test_loop_guard_github import REQUIRED
from tests.test_loop_guard_rules import CONFIG, REPO, review_body

PAST = "2026-12-22T12:00"
STOP = "LOOP STOPPED: a third review says changes."
READY_349 = "23:21:30"  # PR #349 with a `ready` on its head, and nothing to act on
ADDING = threading.Lock()


def measuring():
    """The coverage measurement this process is under, or None."""
    coverage = sys.modules.get("coverage")
    return coverage and coverage.Coverage.current()


def add_lines(file: Path) -> None:
    """Add the lines that the command ran to the measurement of this process."""
    from coverage import CoverageData

    ran = CoverageData(str(file))
    ran.read()
    with ADDING:
        measuring().get_data().update(ran)


def look(world, *more, commit="", until=PAST, then=None, reads=0):
    """Run the command: (exit code, last line, the reads it made). With ``then``, GitHub answers
    from that world once ``reads`` reads were made."""
    with tempfile.TemporaryDirectory() as folder:
        place = Path(folder)
        for name, one in (("before", world), ("later", then or world)):
            (place / name).write_text(json.dumps(one.data), encoding="utf-8")
        log = place / "log"
        log.touch()
        answer = shlex.join([sys.executable, card.__file__])
        (place / "gh").write_text(
            f'#!/bin/sh\ncd {shlex.quote(folder)}\nworld=before\n'
            f'[ "$(wc -l < log)" -ge {reads if then else 10**6} ] && world=later\n'
            f'exec {answer} "$PWD/$world" "$PWD/log" "$@"\n'
        )  # fmt: skip
        (place / "gh").chmod(0o755)
        env = os.environ | {"PATH": f"{place}{os.pathsep}{os.environ['PATH']}"}
        env |= {"PYTHONDONTWRITEBYTECODE": "1", "GH_TOKEN": "", "GITHUB_TOKEN": ""}
        words = ["--issue", world.data["issue"], "--pull", world.pull["number"]]
        words += ["--commit", commit or world.head, "--since", "2026-12-22T12:00"]
        measured = ["coverage", "run", f"--data-file={place / 'lines'}", "-m"]
        run = [sys.executable, "-m", *(measured if measuring() else [])]
        command = [*run, "tools.loop.wait", "after", *map(str, words)]
        done = subprocess.run(
            [*command, "--until", until, *map(str, more)],
            cwd=card.ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if measuring():
            add_lines(place / "lines")
        made = [json.loads(line)["read"] for line in log.read_text().splitlines()]
    return done.returncode, (done.stdout.splitlines() or [done.stderr])[-1], made


def link(number: int, pull: int) -> str:
    return f"{WEB}/pull/{pull}#pullrequestreview-{number}"


@unittest.skipIf(os.name == "nt", "the loop's sessions run on Linux, and the stand-in is a script")
class AfterTests(unittest.TestCase):
    maxDiff = None

    def says(self, line: str, *asked, code=card.FOUND, **how) -> None:
        self.assertEqual(look(*asked, **how)[:2], (code, line))

    def stops(self, world: World) -> None:
        code, line, _ = look(world)
        self.assertEqual((code, line.partition(" ")[0]), (card.STOPPED, "stopped:"))

    # --- his requests ------------------------------------------------------------------------

    def test_every_open_request_is_shown_oldest_first(self):
        world = World(338, "19:07:10")
        first, second, third = (
            link(number, 338) for number in (card.FIRST_338, card.SECOND_338, card.THIRD_338)
        )
        moved = "main has moved " + world.data["main"][0]["sha"]
        self.says(f"found: asks for changes {first} {second} {third}; {moved}", world)
        answered = ("--answered", card.FIRST_338)
        self.says(f"found: asks for changes {second} {third}; {moved}", world, *answered)
        self.says(f"found: {moved}", world, "--answered", card.THIRD_338)

    def test_two_requests_in_the_same_second_are_told_apart(self):
        world = World(349, READY_349)
        first, second = (world.review(OWNER, "CHANGES_REQUESTED") for _ in range(2))
        world.reviews.reverse()  # GitHub promises no order
        both = f"{first['html_url']} {second['html_url']}"
        self.says(f"found: asks for changes {both}", world)
        answered = ("--answered", first["id"])
        self.says(f"found: asks for changes {second['html_url']}", world, *answered)

    def test_an_answered_request_stays_answered_when_he_dismisses_it(self):
        world = World(349, READY_349)
        older = world.review(OWNER, "CHANGES_REQUESTED", at="2026-12-22T23:21:31Z")
        world.at = "2026-12-22T23:21:32Z"
        world.comment(AGENT, STOP)  # over too, as his answered request is newer
        answered = world.review(OWNER, "CHANGES_REQUESTED", at="2026-12-22T23:21:33Z")
        words = ("--answered", answered["id"])
        nothing = f"not yet: nothing new on PR 349 at {world.head}"
        self.says(nothing, world, *words, code=card.NOT_YET)
        answered["state"] = "DISMISSED"
        self.says(nothing, world, *words, code=card.NOT_YET)
        newer = world.review(OWNER, "CHANGES_REQUESTED", at="2026-12-22T23:21:34Z")
        self.says(f"found: asks for changes {newer['html_url']}", world, *words)
        # Dismissed, and not the one answered: it was withdrawn, so it closes nothing.
        answered["state"], newer["state"] = "CHANGES_REQUESTED", "DISMISSED"
        both = f"{older['html_url']} {answered['html_url']}"
        self.says(f"found: asks for changes {both}", world)

    def test_another_commit_does_not_hide_his_request(self):
        handed_over = World(349, "23:38:40").head
        world = World(349, "23:39:30")
        asked = world.review(OWNER, "CHANGES_REQUESTED")["html_url"]
        line = f"found: asks for changes {asked}; another commit {world.head}"
        self.says(line, world, commit=handed_over)

    def test_the_number_answered_must_be_one(self):
        for wrong in ("none", "0", "-1", f"{card.FIRST_338}x", "9" * 19):
            with self.subTest(wrong):
                code, _, made = look(World(338, "17:46:30"), "--answered", wrong)
                self.assertEqual((code, made), (2, []))

    # --- a stop ------------------------------------------------------------------------------

    def test_only_his_own_request_ends_a_stop(self):
        world = World(349, READY_349).comment(AGENT, STOP)
        later = "2026-12-22T23:21:40Z"
        for who, state in (
            (STRANGER, "CHANGES_REQUESTED"),
            (OWNER, "COMMENTED"),
            (OWNER, "DISMISSED"),
            (OWNER, "APPROVED"),
        ):
            with self.subTest(who=who, state=state):
                changed = copy.deepcopy(world)
                changed.review(who, state, at=later)
                self.stops(changed)
        ready = copy.deepcopy(world)
        ready.review(AGENT, "COMMENTED", world.newest_loop_review()["body"], at=later)
        self.stops(ready)
        same_second = copy.deepcopy(world)
        same_second.review(OWNER, "CHANGES_REQUESTED")
        self.stops(same_second)
        asked = world.review(OWNER, "CHANGES_REQUESTED", at=later)["html_url"]
        self.says(f"found: asks for changes {asked}", world)

    # --- the loop's review -------------------------------------------------------------------

    def test_a_ready_for_another_commit_is_not_ready(self):
        ready = World(349, READY_349).newest_loop_review()["body"]
        by_block = World(349, READY_349)
        other = by_block.data["commits"][0]["sha"]
        body = ready.replace(by_block.head, other)
        shown = by_block.review(AGENT, "COMMENTED", body)["html_url"]
        self.says(f"found: not ready {shown}", by_block)
        by_github = World(349, READY_349)
        added = by_github.review(AGENT, "COMMENTED", ready)
        added["commit_id"] = other
        self.says(f"found: not ready {added['html_url']}", by_github)

    def test_no_review_by_the_loop_is_not_ready(self):
        world = World(349, READY_349)
        world.review(STRANGER, "COMMENTED", "Nice.")
        del world.reviews[:-1]
        self.says(f"found: not ready {WEB}/pull/349", world)

    # --- merged or closed --------------------------------------------------------------------

    def test_merged_or_closed_wins_over_every_failed_read_but_its_own(self):
        for merged, word in ((True, "merged"), (False, "closed")):
            world = World(349, READY_349)
            others = [read for read in look(world)[2] if read != "pulls/349#1"]
            self.assertGreater(len(others), 3)
            for how in card.FAILURES:
                with self.subTest(word=word, how=how):
                    changed = copy.deepcopy(world).close(merged)
                    changed.data[how] = others
                    self.says(f"found: {word}", changed)
                    changed.data[how] = ["pulls/349#1"]
                    self.assertEqual(look(changed)[0], card.COULD_NOT_READ)

    def test_his_merge_is_never_reported_as_main_having_moved(self):
        """He may merge between any two reads, and that moves main."""
        world = World(349, READY_349)
        merged = copy.deepcopy(world).close(merged=True)
        merged.move_main("a")
        for reads in range(len(look(world)[2]) + 1):
            with self.subTest(reads=reads):
                code, line, _ = look(world, then=merged, reads=reads)
                nothing = f"not yet: nothing new on PR 349 at {world.head}"
                self.assertIn((code, line), ((0, "found: merged"), (3, nothing)))

    # --- a look that failed ------------------------------------------------------------------

    def test_the_last_look_decides_whether_it_could_read(self):
        world = World(349, READY_349)
        reads = look(world)[2]
        whole = len(reads)

        def two_looks(case):
            broken, last = case
            failing = copy.deepcopy(world)
            failing.data["fail"] = [broken]
            before, then = (world, failing) if last else (failing, world)
            until = datetime.now(UTC) + timedelta(seconds=8)  # time for one slow look, no more
            until = until.strftime("%Y-%m-%dT%H:%M:%S")
            # A look that fails ends at the broken read, so count to there.
            first = whole if last else reads.index(broken) + 1
            return case, look(before, until=until, then=then, reads=first)

        stops = f"issues/{world.data['issue']}/comments#1"
        cases = [(read, last) for read in ("pulls/349/reviews#1", stops) for last in (True, False)]
        with ThreadPoolExecutor(len(cases)) as pool:
            for (broken, last), (code, line, made) in pool.map(two_looks, cases):
                with self.subTest(broken=broken, last=last):
                    self.assertGreater(len(made), whole)
                    wanted = card.COULD_NOT_READ if last else card.NOT_YET
                    self.assertEqual(code, wanted, line)
                    self.assertTrue(re.match("could not read:|not yet:", line), line)


class CaughtUp(wait.Reader):
    """GitHub's answers after main was brought into a pull request that was ready: `head` is
    handed over, and the newest review is of WORK, which it holds."""

    def __init__(self, head=main.MERGED, newest=main.NEW, files=main.FILES, broken=()):
        super().__init__(REPO, datetime.max.replace(tzinfo=UTC), lambda: datetime.now(UTC))
        self.head, self.broken, self.asked = head, broken, []
        self.world = main.World(newest, files)
        self.checks = REQUIRED
        self.reviews = [self.review(review_body("ready", "0", main_reviewed=main.OLD))]

    def review(self, body, commit=main.WORK, author=AGENT, state="COMMENTED", hour=10):
        return {
            "id": hour,
            "user": {"login": author},
            "state": state,
            "submitted_at": f"2026-12-23T{hour}:00:00Z",
            "commit_id": commit,
            "body": body,
            "html_url": f"{WEB}/pull/500#pullrequestreview-{hour}",
        }

    def get(self, path):
        self.asked.append(path)
        if any(part in path for part in self.broken):
            raise wait.ReadError("HTTP 500")
        name = path.partition("?")[0]
        if name == "pulls/500":
            return {
                "number": 500,
                "state": "open",
                "merged": False,
                "user": {"login": AGENT},
                "created_at": "2026-12-23T08:00:00Z",
                "body": "",
                "head": {"sha": self.head},
                "html_url": f"{WEB}/pull/500",
            }
        if name == "commits/main":
            return {"sha": self.world.main}
        if name == f"commits/{self.head}/check-runs":
            return {"check_runs": self.checks}
        lists = {"pulls/500/reviews": self.reviews, "issues/500/comments": []}
        lists["issues/341/comments"] = []
        if name in lists:
            return lists[name]
        try:
            answer = self.world.get(path)
        except Unreadable:
            raise wait.ReadError("HTTP 404") from None
        if name.startswith("compare/"):
            one, other = name.removeprefix("compare/").split("...")
            answer["ahead_by"] = len(self.world.holds(other) - self.world.holds(one))
        return answer

    def says(self, commit=""):
        since = datetime(2026, 12, 23, tzinfo=UTC)
        over = wait.HandOver(341, since, 500, commit or self.head)
        return wait.check_after(self, CONFIG, over).line


class CaughtUpTests(unittest.TestCase):
    """The commit handed over only adds main to a reviewed one, so no review is of it."""

    nothing = f"not yet: nothing new on PR 500 at {main.MERGED}"
    not_ready = f"found: not ready {WEB}/pull/500#pullrequestreview-10"

    def test_it_is_not_called_not_ready(self):
        self.assertEqual(CaughtUp().says(), self.nothing)

    def test_when_the_check_fails_it_is(self):
        both = main.FILES | {main.NEW: main.FILES[main.NEW] | {"ours": "2"}}
        cases = {"both sides changed a file": CaughtUp(files=both)}
        cases["the checks"] = CaughtUp()
        cases["the checks"].checks = REQUIRED[1:]
        cases["no main is named"] = CaughtUp()
        cases["no main is named"].reviews[0]["body"] = review_body("ready", "0", main_reviewed="")
        cases["the loop is stuck"] = stuck = CaughtUp()
        changes = review_body("changes", "1", main_reviewed=main.OLD)
        stuck.reviews = [stuck.review(changes, hour=hour) for hour in (8, 9)] + stuck.reviews
        for reader in cases.values():
            for one in reader.reviews[:-1]:
                one["submitted_at"] = f"2026-12-23T0{one['id']}:00:00Z"
        for case, reader in cases.items():
            with self.subTest(case):
                self.assertEqual(reader.says(), self.not_ready)

    def test_the_check_that_waits_for_the_owner_is_left_out_only_from_its_own_app(self):
        decider = guard.decider()
        waits = {"name": decider.check, "status": "completed", "conclusion": "action_required"}
        for app, line in ((decider.app, self.nothing), (15368, self.not_ready)):
            with self.subTest(app):
                reader = CaughtUp()
                reader.checks = [*REQUIRED, waits | {"app": {"id": app}}]
                self.assertEqual(reader.says(), line)

    def test_when_the_check_cannot_be_read_it_is(self):
        for part in ("check-runs", "git/trees", "issues/500/comments", f"...{main.WORK}"):
            with self.subTest(part):
                self.assertEqual(CaughtUp(broken=[part]).says(), self.not_ready)

    def test_when_main_moves_again_that_is_said(self):
        line = f"{self.not_ready}; main has moved {main.NEWER}"
        self.assertEqual(CaughtUp(newest=main.NEWER).says(), line)

    def test_it_is_about_the_commit_handed_over(self):
        reader = CaughtUp(head=main.FIXED)
        reader.checks = []
        line = f"found: another commit {main.FIXED}"
        self.assertTrue(reader.says(main.MERGED).endswith(f"another commit {main.FIXED}"))
        self.assertEqual(reader.says(main.WORK), line)

    def test_the_owners_pasted_block_does_not_speak_for_the_loop(self):
        ready = review_body("ready", "0", main_reviewed=main.OLD)
        for head, newest in ((main.WORK, main.OLD), (main.MERGED, main.NEW)):
            with self.subTest(head):
                reader = CaughtUp(head=head, newest=newest)
                reader.reviews = [
                    reader.review(review_body("changes", "1", head_reviewed=head), head),
                    reader.review(ready, author=OWNER, hour=11),
                ]
                self.assertEqual(reader.says(), self.not_ready)

    def test_a_draft_review_is_left_out(self):
        reader = CaughtUp()
        draft = reader.review("", state="PENDING", hour=11)
        reader.reviews.append(draft | {"submitted_at": None})
        self.assertEqual(reader.says(), self.nothing)

    def test_nothing_more_is_read_when_the_review_is_of_the_commit(self):
        reader = CaughtUp(head=main.WORK, newest=main.OLD)
        self.assertEqual(reader.says(), f"not yet: nothing new on PR 500 at {main.WORK}")
        self.assertFalse([path for path in reader.asked if "trees" in path or "check" in path])


if __name__ == "__main__":
    unittest.main()
