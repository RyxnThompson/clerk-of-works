"""Tests for whose turn it is, beside those that Ryan approved with the card (test_card_410.py).

They use that file's made-up GitHub, but run the commands in this process, so that coverage sees it.
"""

import contextlib
import io
import json
import os
import subprocess
import time
import unittest
import urllib.error
import urllib.request
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest import mock

from tools.loop import cli as loop_cli
from tools.loop_guard import cli, guard, turn
from tools.loop_guard.history import History, Unreadable

from tests import test_card_410 as card
from tests.test_card_410 import BOT, OWNER, PASSES, PULL, REFUSED, WAITS

NOW = datetime(2026, 12, 25, 12, tzinfo=UTC)
HIS_NOW = turn.Facts(
    version="1" * 40,
    decider="decider",
    said=turn.WAITING,
    reviewed=True,
    holds_main=True,
    checks_passed=True,
    approved=False,
    draft=True,
    question=False,
    decision=False,
    news=NOW,
)


def judged(changed, at=NOW):
    return turn.work_out(replace(HIS_NOW, **changed), at)


class Story(card.Story):
    """The card's, with its commands run in this process."""

    git = card.GitHub

    def run(self, shown, module, *arguments):
        main = {"tools.loop_guard.cli": cli.main, "tools.loop.wait": loop_cli.main}[module]
        env = {"LOOP_TURN": shown, "GITHUB_TOKEN": ""}
        pretend = self.git(self.world)
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.dict(os.environ, env),
            mock.patch.object(urllib.request, "urlopen", pretend.open),
            mock.patch.object(subprocess, "run", pretend.gh),
            mock.patch.object(time, "sleep"),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = main(list(arguments))
        self.world = json.loads(json.dumps(self.world))  # as the card's, which goes by a file
        self.said, self.printed = (code, err.getvalue()), out.getvalue()


def ready(answer=WAITS):
    return Story().ci().review().main_check(answer)


class InThisProcess(card.CardTests):
    """The card's own tests."""

    def setUp(self):
        patch = mock.patch.object(card, "Story", Story)
        patch.start()
        self.addCleanup(patch.stop)


class GuardTests(unittest.TestCase):
    def test_unset_shows_nothing_of_it(self):
        story = ready(PASSES).look("")
        self.assertEqual((story.label, story.assigned, story.lines), (True, False, []))
        self.assertFalse(ready(WAITS).look("").label)

    def test_a_switch_that_is_no_known_word_is_refused(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            Story().look("yes")

    def test_a_dry_run_says_whose_turn_and_writes_nothing(self):
        story = ready()
        story.run("on", "tools.loop_guard.cli", "--dry-run", "--repository", card.REPO,
                  "--pull", str(PULL))  # fmt: skip
        self.assertIn(turn.HIS, story.printed)
        self.assertEqual(story.world["writes"], [])

    def test_main_that_moved_twice_is_not_called_a_missing_review(self):
        story = ready().main_moves().push(main=True).ci().main_moves().look()
        self.assertIn("bring main in", story.lines[0])

    def test_work_added_and_main_moved_needs_a_review(self):
        story = ready().push().ci().main_moves().look()
        self.assertIn("a review", story.lines[0])

    def test_someone_else_assigned_him_and_he_stays(self):
        story = Story().ci()
        story.world["pull"]["assignees"] = [{"login": OWNER}]
        self.assertTrue(story.look().assigned)

    def test_an_assignment_that_github_ignores_is_red_and_tried_again(self):
        class Ignores(card.GitHub):
            def change(self, method, path, data):
                if path.endswith("/assignees"):
                    return self.world["pull"]
                return super().change(method, path, data)

        story = ready()
        story.git = Ignores
        self.assertEqual(story.look().said[0], 1)
        story.git = card.GitHub
        self.assertTrue(story.look().assigned)
        self.assertEqual(story.world["notices"], ["assigned"])

    def test_an_approval_counts_from_the_first_time_main_check_asked(self):
        story = ready().owner("APPROVED").main_check(WAITS).look()
        self.assertIn("is reading your approval", story.lines[0])

    def test_only_a_later_verdict_takes_an_approval_back(self):
        story = ready(PASSES).owner("APPROVED").owner("COMMENTED").look()
        self.assertNotIn("approve this version", story.lines[0])
        # GitHub no longer says what a dismissed one was, so the guard reads it as a request.
        self.assertIn("a review", story.owner("DISMISSED").look().lines[0])

    def test_what_the_line_says_of_the_draft_and_of_a_refusal(self):
        story = ready(PASSES).owner("APPROVED").look()
        self.assertIn("ended the draft", story.lines[0])
        story.world["pull"]["draft"] = False
        self.assertNotIn("draft", story.look().lines[0])
        self.assertIn("which said `refused:`", story.main_check(REFUSED).look().lines[0])

    def test_a_deleted_account_and_a_check_of_no_app(self):
        story = ready().comment("gone", "hello")
        story.world["comments"][-1]["user"] = None
        story.world["checks"][0]["app"] = None
        with mock.patch.object(card.GitHub, "read", _without_apps(card.GitHub.read)):
            self.assertTrue(story.look("stuck").label)

    def test_a_workflows_comment_is_no_news_and_a_persons_is(self):
        for who, told in ((BOT, ["named"]), ("someone", [])):
            with self.subTest(who):
                story = Story().ci().review().older(6).comment(who, "hello").look("stuck")
                self.assertEqual(story.world["notices"], told)

    def test_a_closed_one_is_left_alone_and_says_so(self):
        story = ready()
        story.world["pull"]["state"] = "closed"
        self.assertIn("not open", story.look().printed)

    def test_a_missing_commit_is_an_answer_and_a_failed_read_is_not(self):
        for code, failed in ((404, False), (422, False), (502, True)):
            with self.subTest(code):
                github = guard.GitHub(card.REPO, "")
                history = History(github.get, newest="a" * 40)
                error = urllib.error.HTTPError("u", code, "no", {}, None)
                with (
                    mock.patch.object(urllib.request, "urlopen", side_effect=error),
                    mock.patch.object(time, "sleep"),
                ):
                    self.assertFalse(history.main_came_in_between("b" * 40, "c" * 40))
                self.assertEqual(history.failed, failed)

    def test_an_answer_of_an_odd_shape_is_a_failed_read(self):
        for answer in ({}, {"merge_base_commit": {"sha": "short"}}):
            with self.subTest(answer):
                history = History(lambda _, given=answer: given, newest="a" * 40)
                self.assertFalse(history.main_came_in_between("b" * 40, "c" * 40))
                self.assertTrue(history.failed)
        history = History(lambda _: {"truncated": False}, newest="a" * 40)
        self.assertRaises(Unreadable, history._files, "b" * 40)
        self.assertTrue(history.failed)

    def test_a_list_cut_short_is_no_failed_read(self):
        history = History(lambda _: {"truncated": True, "tree": []}, newest="a" * 40)
        self.assertRaises(Unreadable, history._files, "b" * 40)
        self.assertFalse(history.failed)


def _without_apps(read):
    """GitHub's list, for a check whose app is gone: the made-up one groups by its number."""

    def answer(self, path, query):
        gone = [one for one in self.world["checks"] if one["app"] is None]
        for one in gone:
            one["app"] = {"id": 0}
        found = json.loads(json.dumps(read(self, path, query)))
        for one in gone:
            one["app"] = None
        for one in found["check_runs"] if query and "check_runs" in found else []:
            one["app"] = one["app"] if one["app"]["id"] else None
        return found

    return answer


class TurnTests(unittest.TestCase):
    def test_the_first_lacking_is_named_and_a_question_comes_before_all(self):
        lacking = {
            "question": True,
            "decision": True,
            "reviewed": False,
            "holds_main": False,
            "checks_passed": False,
            "said": turn.REFUSED,
        }
        names = ("a question", "a decision", "a review", "bring main in", "the checks", "decider")
        for name in names:
            with self.subTest(name):
                self.assertEqual(judged(lacking).awaited, name)
            lacking.pop(next(iter(lacking)))
        self.assertTrue(judged(lacking).his)

    def test_four_hours_to_the_second(self):
        late = NOW + turn.QUIET
        for waits in ({"reviewed": False}, {"decision": True}, {"approved": True}):
            with self.subTest(waits):
                self.assertTrue(judged(waits, late).stuck)
                early = late - timedelta(seconds=1)
                self.assertFalse(judged(waits, early).stuck)
        for never in ({}, {"question": True}, {"approved": True, "said": turn.PASSES},
                      {"reviewed": False, "news": None}):  # fmt: skip
            with self.subTest(never):
                self.assertFalse(judged(never, late).stuck)

    def test_main_moving_is_news_only_when_main_is_awaited(self):
        late = NOW + turn.QUIET
        moved = {"holds_main": False, "main_moved": late}
        self.assertFalse(judged(moved, late).stuck)
        self.assertTrue(judged(moved | {"reviewed": False}, late).stuck)


if __name__ == "__main__":
    unittest.main()
