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

from tests import test_card_332 as card
from tests.test_card_332 import AGENT, OWNER, STRANGER, WEB, World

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


if __name__ == "__main__":
    unittest.main()
