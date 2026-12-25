"""Tests for the loop's wait command (tools/loop/wait.py and cli.py), with a stand-in for `gh`."""

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from tools.loop import cli, evidence, wait

from tests.test_loop_guard_rules import AGENT, CONFIG, HEAD, REPO, ROOT, report_body, review_body

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
SINCE = "2026-12-22T10:42:47Z"
OLD = "b" * 40
WEB = f"https://github.com/{REPO}"
CI = ("ci", "--commit", HEAD)
REVIEW = ("review", "--pull", "500", "--commit", HEAD, "--round", "0")
NEXT = ("head", "--round", "0")
NO_REVIEW = f"not yet: no review of {HEAD} for round 0"
NO_HEAD = "not yet: no head for issue 264, round 0"


def comment(body, login=AGENT, at="2026-12-22T11:00:00Z", number=1):
    link = f"{WEB}/issues/264#issuecomment-{number}"
    return {"user": {"login": login}, "created_at": at, "body": body, "html_url": link}


def review(body, commit=HEAD, login=AGENT, minute=0, state="COMMENTED", number=7):
    return {
        "user": {"login": login},
        "submitted_at": f"2026-12-22T11:{minute:02}:00Z",
        "body": body,
        "commit_id": commit,
        "state": state,
        "html_url": f"{WEB}/pull/500#pullrequestreview-{number}",
    }


def pull(body, login=AGENT, number=500, head=HEAD):
    return {
        "number": number,
        "user": {"login": login},
        "created_at": "2026-12-22T11:00:00Z",
        "head": {"sha": head},
        "body": body,
        "html_url": f"{WEB}/pull/{number}",
    }


def check(name, conclusion="success"):
    status = "completed" if conclusion else "in_progress"
    return {"name": name, "status": status, "conclusion": conclusion}


def checks(**changes):
    """Every required check passed, except as `changes` says. False leaves a check out."""
    wanted = dict.fromkeys(CONFIG.required_checks, "success") | changes
    return [check(name, result) for name, result in wanted.items() if result is not False]


def good_review(**extra):
    return review_body("ready", "0", **({"round": 0} | extra))


def stop(**extra):
    return comment("LOOP STOPPED: needs Ryan", **extra)


class Gh:
    """Stands in for `gh` and for time: a sleep moves the clock, and so does a slow read."""

    def __init__(self, comments=(), reviews=(), pulls=(), checks=()):
        self.lists = {
            "issues/264/comments": list(comments),
            "pulls/500/reviews": list(reviews),
            "pulls": list(pulls),
            f"commits/{HEAD}/check-runs": list(checks),
        }
        self.now = NOW
        self.sleeps = []
        self.calls = []
        self.broken = lambda path, turn: None  # returns an exception, an answer or None
        self.on_sleep = lambda: None

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += timedelta(seconds=seconds)
        self.on_sleep()

    def run(self, command, timeout, **options):
        self.calls.append(command)
        path, _, query = command[2].removeprefix(f"repos/{REPO}/").partition("?")
        trouble = self.broken(path, len(self.sleeps))
        if isinstance(trouble, subprocess.TimeoutExpired):
            self.now += timedelta(seconds=timeout)
        if isinstance(trouble, Exception):
            raise trouble
        if trouble is not None:
            return trouble
        page = int(re.search(r"\bpage=([0-9]+)$", query)[1])
        size = int(re.search(r"per_page=([0-9]+)", query)[1])
        found = self.lists[path][(page - 1) * size : page * size]
        answer = {"check_runs": found} if path.endswith("check-runs") else found
        return subprocess.CompletedProcess(command, 0, json.dumps(answer).encode(), b"")

    def wait(self, mode, until="2026-12-22T12:08", since=SINCE):
        """Run the command and return its exit code and what it printed."""
        arguments = [*mode, "--issue", "264", "--since", since, "--until", until]
        output = io.StringIO()
        with (
            mock.patch.object(wait.subprocess, "run", self.run),
            redirect_stdout(output),
        ):
            code = cli.main(arguments, self.clock, self.sleep)
        return code, output.getvalue().removesuffix("\n")


def refused(status=404):
    error = f"gh: secret text (HTTP {status})".encode()
    return subprocess.CompletedProcess([], 1, b'{"message": "secret text"}', error)


class WaitCase(unittest.TestCase):
    def assert_not_yet(self, gh, mode, line):
        self.assertEqual(gh.wait(mode), (wait.NOT_YET, line))
        self.assertEqual(gh.now, NOW + timedelta(minutes=8))


class ReviewTests(WaitCase):
    found = (wait.FOUND, f"found: review {WEB}/pull/500#pullrequestreview-7")
    unreadable = (
        wait.UNREADABLE,
        f"unreadable: the block of review {WEB}/pull/500#pullrequestreview-7",
    )

    def test_review_of_this_commit_and_round(self):
        for body in (good_review(), review_body(round=0), good_review().replace("\n", "\r\n")):
            with self.subTest(body=body):
                gh = Gh(reviews=[review(body)])
                self.assertEqual(gh.wait(REVIEW), self.found)
                self.assertEqual(gh.sleeps, [])

    def test_nothing_yet(self):
        gh = Gh()
        self.assert_not_yet(gh, REVIEW, NO_REVIEW)
        self.assertEqual(gh.sleeps, [60] * 8)

    def test_review_that_arrives_during_the_wait(self):
        gh = Gh()
        gh.on_sleep = lambda: gh.lists["pulls/500/reviews"].append(review(good_review()))
        self.assertEqual(gh.wait(REVIEW), self.found)
        self.assertEqual(gh.sleeps, [60])

    def test_what_is_not_an_answer(self):
        reviews = {
            "older round": review(good_review(round=1)),
            "older commit": review(good_review(), commit=OLD),
            "stranger": review(good_review(), login="stranger"),
            "person": review(good_review(), login="RyxnThompson"),
            "brief": review(f"**Brief `brief-264-reviewer-r0`**\n{good_review()}"),
            "empty reply": review(""),
            "draft": review(good_review(), state="PENDING") | {"submitted_at": None},
            "dismissed": review(good_review(), state="DISMISSED"),
        }
        for name, given in reviews.items():
            with self.subTest(name):
                self.assert_not_yet(Gh(reviews=[given]), REVIEW, NO_REVIEW)

    def test_later_round_of_the_same_commit(self):
        first = review(review_body(round=0), number=6)
        later = (*REVIEW[:-1], "1")
        line = f"not yet: no review of {HEAD} for round 1"
        self.assert_not_yet(Gh(reviews=[first]), later, line)
        second = review(good_review(round=1), minute=5)
        self.assertEqual(Gh(reviews=[first, second]).wait(later), self.found)

    def test_block_that_cannot_be_read_is_not_a_quiet_not_yet(self):
        block = good_review()
        bodies = {
            "two blocks": f"{block}\n{block}",
            "quoted": "\n".join(f"> {line}" for line in block.splitlines()),
            "in another fence": f"````markdown\n{block}\n````",
            "in an HTML comment": f"<!--\n{block}\n-->",
            "no block": "Verdict: ready.",
            "verdict": review_body("ready for Ryan", "0", round=0),
            "ready with blockers": review_body("ready", "2", round=0),
            "no round": review_body("ready", "0"),
            "round not a number": good_review(round="0, then 1"),
            "names another commit": good_review(head_reviewed=OLD),
        }
        for name, body in bodies.items():
            with self.subTest(name):
                self.assertEqual(Gh(reviews=[review(body)]).wait(REVIEW), self.unreadable)

    def test_newer_review_corrects_an_unreadable_one(self):
        broken = review("no block", number=6)
        gh = Gh(reviews=[broken, review(good_review(), minute=1)])
        self.assertEqual(gh.wait(REVIEW), self.found)

    def test_reads_past_the_first_hundred(self):
        replies = [review("", number=number) for number in range(100, 250)]
        gh = Gh(reviews=[*replies, review(good_review(), minute=9)])
        self.assertEqual(gh.wait(REVIEW), self.found)


class StopTests(WaitCase):
    def test_stop_ends_every_mode(self):
        given = {"reviews": [review(good_review())], "checks": checks()}
        for mode in (CI, REVIEW, NEXT):
            for login in ("ryxn-agent", "RyxnThompson"):
                with self.subTest(mode=mode[0], login=login):
                    gh = Gh(comments=[stop(login=login)], **given)
                    line = f"stopped: {WEB}/issues/264#issuecomment-1"
                    self.assertEqual(gh.wait(mode), (wait.STOPPED, line))

    def test_stop_after_the_first_hundred_comments(self):
        chatter = [comment("text", number=number) for number in range(100, 250)]
        self.assertEqual(Gh(comments=[*chatter, stop()]).wait(NEXT)[0], wait.STOPPED)

    def test_what_is_not_a_stop(self):
        comments = {
            "older than the brief": stop(at="2026-12-22T10:42:46Z"),
            "same second as the brief": stop(at=SINCE),
            "stranger": stop(login="stranger"),
            "deleted account": stop() | {"user": None},
            "quoted": comment("> LOOP STOPPED: earlier"),
            "mentioned": comment("Look for LOOP STOPPED: <reason>"),
        }
        for name, given in comments.items():
            with self.subTest(name):
                self.assert_not_yet(Gh(comments=[given]), REVIEW, NO_REVIEW)


class CiTests(WaitCase):
    def test_all_passed(self):
        extra = [check("loop-guard", None), check("extra", "skipped"), check("more", "neutral")]
        gh = Gh(checks=[*checks(), *extra])
        line = f"found: CI on {HEAD} finished, all passed"
        self.assertEqual(gh.wait(CI), (wait.FOUND, line))

    def test_failed_checks_are_named(self):
        given = [*checks(windows="failure", clerk="skipped"), check("odd\nname", "timed_out")]
        line = f"found: CI on {HEAD} finished, FAILED: clerk, odd?name, windows"
        self.assertEqual(Gh(checks=given).wait(CI), (wait.FOUND, line))

    def test_failed_loop_guard_is_ignored(self):
        gh = Gh(checks=[*checks(), check("loop-guard", "failure")])
        self.assertEqual(gh.wait(CI)[1], f"found: CI on {HEAD} finished, all passed")

    def test_windows_not_started_however_many_checks_there_are(self):
        given = [*checks(windows=False), *[check("loop-guard")] * 20]
        self.assert_not_yet(Gh(checks=given), CI, f"not yet: CI on {HEAD} waits for windows")

    def test_a_check_still_running(self):
        given = [*checks(), check("extra", None)]
        self.assert_not_yet(Gh(checks=given), CI, f"not yet: CI on {HEAD} waits for extra")

    def test_reads_past_the_first_hundred(self):
        given = [*[check("loop-guard")] * 150, *checks(windows="failure")]
        self.assertEqual(
            Gh(checks=given).wait(CI)[1], f"found: CI on {HEAD} finished, FAILED: windows"
        )


class HeadTests(WaitCase):
    found = (wait.FOUND, f"found: PR 500 head {HEAD} {WEB}/pull/500")
    unreadable = (wait.UNREADABLE, f"unreadable: the block of {WEB}/pull/500")

    def test_head_named_by_the_block(self):
        body = report_body(head=HEAD)
        for text in (body, report_body(head=HEAD[:7]), body.replace("\n", "\r\n")):
            with self.subTest(text=text):
                self.assertEqual(Gh(pulls=[pull(text)]).wait(NEXT), self.found)

    def test_what_is_not_the_next_head(self):
        body = report_body(head=HEAD)
        pulls = {
            "pending": pull(report_body(head="pending")),
            "older commit": pull(report_body(head=OLD)),
            "other round": pull(report_body(head=HEAD, round=1)),
            "other issue": pull(report_body(head=HEAD, issue=26)),
            "stranger": pull(body, login="stranger"),
            "no description": pull(None),
            "brief": pull(f"**Brief `brief-264-engineer-r0`**\n{body}"),
            "quoted": pull("\n".join(f"> {line}" for line in body.splitlines())),
            "in another fence": pull(f"````markdown\n{body}\n````"),
        }
        for name, given in pulls.items():
            with self.subTest(name):
                self.assert_not_yet(Gh(pulls=[given]), NEXT, NO_HEAD)

    def test_block_that_cannot_be_read(self):
        body = report_body(head=HEAD)
        for text in (
            f"{body}\n{body}",
            report_body(head=f"`{HEAD}`"),
            report_body(head=HEAD, round="0 (first)"),
            report_body(),
        ):
            with self.subTest(text=text):
                self.assertEqual(Gh(pulls=[pull(text)]).wait(NEXT), self.unreadable)

    def test_broken_block_of_another_issue_is_not_ours(self):
        body = report_body(issue=9, head=HEAD)
        self.assert_not_yet(Gh(pulls=[pull(f"{body}\n{body}")]), NEXT, NO_HEAD)

    def test_reads_past_the_first_hundred(self):
        others = [pull("", number=number) for number in range(600, 750)]
        gh = Gh(pulls=[*others, pull(report_body(head=HEAD))])
        self.assertEqual(gh.wait(NEXT), self.found)


class FailureTests(WaitCase):
    def failing(self, paths, trouble, turns=range(99)):
        gh = Gh(reviews=[review(good_review())])
        gh.broken = lambda path, turn: trouble if path in paths and turn in turns else None
        return gh

    def test_either_read_failing_every_time_is_never_not_yet(self):
        stops, answer = "issues/264/comments", "pulls/500/reviews"
        for path, name in ((stops, "stops"), (answer, "answer")):
            with self.subTest(name):
                line = f"could not read: the {name} (HTTP 404)"
                if name == "stops":
                    line += f"; seen but not confirmed: review {WEB}/pull/500#pullrequestreview-7"
                gh = self.failing([path], refused())
                self.assertEqual(gh.wait(REVIEW), (wait.COULD_NOT_READ, line))

    def test_an_answer_is_shown_when_the_stops_cannot_be_read(self):
        gh = Gh(checks=checks())
        gh.broken = lambda path, turn: refused() if path == "issues/264/comments" else None
        code, line = gh.wait(CI)
        seen = f"seen but not confirmed: CI on {HEAD} finished, all passed"
        self.assertEqual(
            (code, line), (wait.COULD_NOT_READ, f"could not read: the stops (HTTP 404); {seen}")
        )
        self.assertNotIn("found", line)

    def test_an_unreadable_answer_is_not_shown(self):
        gh = self.failing(["issues/264/comments"], refused())
        gh.lists["pulls/500/reviews"] = [review("no block")]
        self.assertEqual(gh.wait(REVIEW)[1], "could not read: the stops (HTTP 404)")

    def test_the_last_reason_is_the_one_shown(self):
        gh = Gh()
        gh.broken = lambda path, turn: refused(500 + turn) if path == "pulls/500/reviews" else None
        self.assertEqual(gh.wait(REVIEW)[1], "could not read: the answer (HTTP 508)")

    def test_one_failed_read_is_tried_again(self):
        for path in ("issues/264/comments", "pulls/500/reviews"):
            with self.subTest(path):
                gh = self.failing([path], refused(502), turns=[0])
                self.assertEqual(gh.wait(REVIEW), ReviewTests.found)
                self.assertEqual(gh.sleeps, [60])

    def quiet(self, path, turns, trouble=None):
        gh = self.failing([path], trouble or refused(502), turns)
        gh.lists["pulls/500/reviews"] = []
        return gh

    def test_either_read_failing_the_last_three_turns_is_could_not_read(self):
        stops, answer = "issues/264/comments", "pulls/500/reviews"
        for path, name in ((stops, "stops"), (answer, "answer")):
            with self.subTest(name):
                gh = self.quiet(path, range(6, 99))
                line = f"could not read: the {name} (HTTP 502)"
                self.assertEqual(gh.wait(REVIEW), (wait.COULD_NOT_READ, line))
                self.assertEqual(gh.now, NOW + timedelta(minutes=8))

    def test_fewer_than_three_failures_in_a_row_are_not_yet(self):
        for path in ("issues/264/comments", "pulls/500/reviews"):
            for turns in (range(7, 99), range(1, 7), (0, 1, 3, 4, 7, 8)):
                with self.subTest(path=path, turns=turns):
                    self.assert_not_yet(self.quiet(path, turns), REVIEW, NO_REVIEW)

    def test_a_short_wait_is_not_yet_unless_every_turn_failed(self):
        for until, turns in (("12:01", (1,)), ("12:01", (0,)), ("12:02", (1, 2))):
            with self.subTest(until=until, turns=turns):
                gh = self.quiet("pulls/500/reviews", turns)
                result = gh.wait(REVIEW, f"2026-12-22T{until}")
                self.assertEqual(result, (wait.NOT_YET, NO_REVIEW))

    def test_gh_that_goes_missing_part_way_is_could_not_read(self):
        gh = self.quiet("pulls/500/reviews", range(2, 99), FileNotFoundError())
        line = "could not read: the answer (gh is not installed)"
        self.assertEqual(gh.wait(REVIEW), (wait.COULD_NOT_READ, line))

    def test_an_answer_is_given_however_many_stop_reads_failed_before_it(self):
        gh = self.quiet("issues/264/comments", range(1, 99))
        gh.on_sleep = lambda: (
            gh.lists["pulls/500/reviews"].append(review(good_review()))
            if len(gh.sleeps) == 5
            else None
        )
        self.assertEqual(gh.wait(REVIEW), ReviewTests.found)

    def test_stop_counts_even_when_the_answer_cannot_be_read(self):
        gh = self.failing(["pulls/500/reviews"], refused())
        gh.lists["issues/264/comments"] = [stop()]
        self.assertEqual(gh.wait(REVIEW)[0], wait.STOPPED)

    def test_failed_second_page_is_a_failed_read(self):
        gh = Gh(comments=[comment("text")] * 100)
        run = gh.run
        gh.run = lambda command, **options: (
            refused() if command[2].endswith("&page=2") else run(command, **options)
        )
        line = "could not read: the stops (HTTP 404)"
        self.assertEqual(gh.wait(REVIEW), (wait.COULD_NOT_READ, line))

    def test_missing_gh_does_not_wait(self):
        both = ["issues/264/comments", "pulls/500/reviews"]
        gh = self.failing(both, FileNotFoundError("gh"))
        why = "gh is not installed"
        line = f"could not read: the stops ({why}); the answer ({why})"
        self.assertEqual(gh.wait(REVIEW), (wait.COULD_NOT_READ, line))
        self.assertEqual(gh.sleeps, [])

    def test_hanging_gh_ends_within_thirty_seconds_of_the_deadline(self):
        both = ["issues/264/comments", "pulls/500/reviews"]
        for until in ("2026-12-22T12:08", "2026-12-22T12:00:10", "2026-12-22T11:00"):
            with self.subTest(until):
                gh = self.failing(both, subprocess.TimeoutExpired("gh", 1))
                self.assertEqual(gh.wait(REVIEW, until)[0], wait.COULD_NOT_READ)
                deadline = max(NOW, datetime.fromisoformat(until).replace(tzinfo=UTC))
                self.assertLess(gh.now - deadline, timedelta(seconds=30))

    def test_answers_of_the_wrong_kind(self):
        path = "pulls/500/reviews"
        for text in (b"<html>", b"", b'{"message": "moved"}', b'["text"]', b"[{}]", b"null"):
            with self.subTest(text):
                gh = self.failing([path], subprocess.CompletedProcess([], 0, text, b""))
                code, line = gh.wait(REVIEW)
                self.assertEqual(code, wait.COULD_NOT_READ)
                self.assertRegex(line, r"\Acould not read: the answer \([^()<>]+\)\Z")


class TimeTests(WaitCase):
    def test_past_time_reads_once(self):
        for given, code in (([], wait.NOT_YET), ([review(good_review())], wait.FOUND)):
            with self.subTest(code=code):
                gh = Gh(reviews=given)
                self.assertEqual(gh.wait(REVIEW, "2026-12-22T00:00")[0], code)
                self.assertEqual((gh.sleeps, len(gh.calls)), ([], 2))

    def test_last_sleep_is_shortened_and_the_deadline_is_read(self):
        gh = Gh()
        gh.wait(REVIEW, "2026-12-22T12:01:30Z")
        self.assertEqual((gh.sleeps, len(gh.calls)), ([60, 30], 6))

    def test_across_midnight(self):
        gh = Gh()
        gh.now = datetime(2026, 12, 22, 23, 58, tzinfo=UTC)
        self.assertEqual(gh.wait(REVIEW, "2026-12-23T00:03")[0], wait.NOT_YET)
        self.assertEqual(gh.now, datetime(2026, 12, 23, 0, 3, tzinfo=UTC))

    def assert_refused(self, reason, **times):
        gh, errors = Gh(), io.StringIO()
        with redirect_stderr(errors), self.assertRaises(SystemExit) as caught:
            gh.wait(REVIEW, **times)
        self.assertEqual((caught.exception.code, gh.calls), (2, []))
        self.assertIn(reason, errors.getvalue())

    def test_too_far_ahead(self):
        self.assert_refused("--until is more than 8 minutes ahead", until="2026-12-22T12:08:01")

    def test_times_that_are_not_full_utc(self):
        for until in ("2026-12-22", "12:05", "soon", "2026-12-22T12:05+01:00"):
            with self.subTest(until):
                self.assert_refused("argument --until", until=until)

    def test_since_in_the_future(self):
        self.assert_refused("--since is in the future", since="2026-12-22T12:00:01")


class CommandTests(unittest.TestCase):
    def test_reads_only_and_from_the_named_repository(self):
        gh = Gh(reviews=[review(good_review())])
        gh.wait(REVIEW)
        query = "per_page=100&page=1"
        self.assertEqual(
            gh.calls,
            [
                ["gh", "api", f"repos/{REPO}/issues/264/comments?{query}"],
                ["gh", "api", f"repos/{REPO}/pulls/500/reviews?{query}"],
            ],
        )
        gh = Gh()
        gh.wait((*NEXT, "--repo", "RyxnThompson/clerk-of-works"), "2026-12-22T00:00")
        self.assertTrue(gh.calls[0][2].startswith("repos/RyxnThompson/clerk-of-works/issues/"))

    @unittest.skipIf(os.name == "nt", "the stand-in is a script with a #! line")
    def test_real_process_with_a_stand_in_gh_on_the_path(self):
        cases = {
            "": (6, "could not read: the stops (gh is not installed); the answer (gh is not"),
            "print('[]')": (3, NO_HEAD),
            "sys.exit('gh: Forbidden (HTTP 403)')": (6, "could not read: the stops (HTTP 403);"),
        }
        for script, (code, line) in cases.items():
            with self.subTest(script), tempfile.TemporaryDirectory() as folder:
                if script:
                    gh = Path(folder, "gh")
                    gh.write_text(f"#!{sys.executable}\nimport sys\n{script}\n", encoding="utf-8")
                    gh.chmod(0o755)
                times = ["--since", SINCE, "--until", "2026-12-22T00:00"]
                done = subprocess.run(
                    [sys.executable, "-m", "tools.loop.wait", *NEXT, "--issue", "264", *times],
                    cwd=ROOT,
                    env={"PATH": folder},
                    capture_output=True,
                    text=True,
                )
                self.assertEqual((done.returncode, done.stderr), (code, ""))
                self.assertTrue(done.stdout.startswith(line), done.stdout)

    def test_gh_that_hangs_is_stopped(self):
        started = time.monotonic()
        give_up_at = datetime.now(UTC) + timedelta(seconds=0.5)
        reader = wait.Reader(REPO, give_up_at, lambda: datetime.now(UTC))
        real, sleeper = subprocess.run, [sys.executable, "-c", "import time; time.sleep(30)"]
        slow = mock.patch.object(wait.subprocess, "run", lambda _, **given: real(sleeper, **given))
        with slow, self.assertRaisesRegex(wait.ReadError, "gh took too long"):
            reader.get("pulls")
        self.assertLess(time.monotonic() - started, 10)

    def test_shortened_commit_and_odd_repository_are_usage_errors(self):
        for mode in (("ci", "--commit", HEAD[:7]), (*NEXT, "--repo", "../x/y")):
            with (
                self.subTest(mode),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as caught,
            ):
                Gh().wait(mode)
            self.assertEqual(caught.exception.code, 2)

    def test_exit_codes_differ_and_leave_out_those_of_errors(self):
        codes = (
            wait.FOUND,
            wait.NOT_YET,
            wait.STOPPED,
            wait.UNREADABLE,
            wait.COULD_NOT_READ,
        )
        self.assertEqual(codes, (0, 3, 4, 5, 6))

    def standing(self, module, parse):
        """{file: each command of one tool shown in it, as the tool's own parser reads it}"""
        values = {
            "<n>": "264",
            "<pr>": "500",
            "<round>": "0",
            "<full commit>": HEAD,
            "<since>": SINCE,
            "<until>": "2026-12-22T12:08",
            "<path>": "checkout",
            "<pr-folder>": "checkout",
            "<link>": f"{WEB}/issues/264#issuecomment-1",
            "<answered>": "6465404912",
        }
        shown = {}
        for name in ("engineer.md", "reviewer.md"):
            text = (ROOT / "tools/loop" / name).read_text(encoding="utf-8")
            lines = re.findall(rf"python3 -m {module} (.*?)\)`?$", text, re.MULTILINE)
            for number, line in enumerate(lines):
                for placeholder, value in values.items():
                    line = line.replace(placeholder, value)
                lines[number] = parse(line.replace('"', "").split())
            shown[name] = lines
        return shown

    def test_standing_files_only_show_commands_that_parse(self):
        modes = set()
        parsed = self.standing(r"tools\.loop\.wait", cli._parser().parse_args)
        for name, commands in parsed.items():
            for options in commands:
                self.assertEqual(options.issue, 264)
                modes.add((name, options.mode))
        engineer, reviewer = "engineer.md", "reviewer.md"
        wanted = {(engineer, "ci"), (engineer, "review"), (engineer, "head")}
        wanted |= {(engineer, "after"), (reviewer, "after")}
        self.assertEqual(modes, wanted | {(reviewer, "head"), (reviewer, "review")})

    def test_standing_files_show_exactly_these_evidence_calls(self):
        parsed = self.standing(r"tools\.loop\.evidence", evidence._parser().parse_args)
        steps = ["lint", "check-branch", "evals", "coverage", "base"]
        engineer = [*steps, "mutation", "size", "catches", "text", "compare", "carry"]
        wanted = {"engineer.md": engineer, "reviewer.md": [*steps, "compare"]}
        self.assertEqual({name: [o.call for o in found] for name, found in parsed.items()}, wanted)
        for found in parsed.values():
            self.assertEqual({str(options.checkout) for options in found}, {"checkout"})

    def test_the_pull_request_opens_with_its_block(self):
        """The loop guard escalates an agent's pull request that opens without one, for good."""
        text = (ROOT / "tools/loop/engineer.md").read_text(encoding="utf-8")
        written = text.index("Before you open it, write the evidence")
        self.assertLess(written, text.index("tools.loop.evidence text"))
        self.assertIn("leave out `--pr <pr>`", text)
        self.assertNotIn("Once it is open, write the evidence", text)

    def test_a_gate_that_still_fails_stops_the_engineer(self):
        """`compare` cannot exit 0 after a failed gate, so there must be a way out."""
        text = (ROOT / "tools/loop/engineer.md").read_text(encoding="utf-8")
        gates = "`lint`, `check-branch`, `evals`, `coverage` or `base`"
        self.assertIn(f"If {gates} still fails and your change cannot fix it, stop", text)

    def test_the_mise_commands_the_steps_replace_are_gone(self):
        for name in ("engineer.md", "reviewer.md"):
            text = (ROOT / "tools/loop" / name).read_text(encoding="utf-8")
            self.assertNotRegex(text, r"mise run (test|lint|check:branch|evals|coverage)\b")


if __name__ == "__main__":
    unittest.main()
