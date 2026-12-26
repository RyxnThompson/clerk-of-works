"""Unit tests for tools/main_check (issue #364), run in this process. The card's own tests
(test_card_364.py) judge the command from outside; these cover what they leave open."""

import io
import json
import os
import re
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from tools.main_check import cards, change, cli, github, rule, settings
from tools.main_check.settings import Trouble

from tests import test_card_364 as card
from tests import test_card_398 as planned

FOLDER = card.ROOT / "tools" / "main_check"
PERSON, SECOND, AGENT = card.PERSON, card.SECOND, card.AGENT
DEFINING = {"ci/build.yml": "b"}


class Odd(card.GitHub):
    """The card's stand-in, with some answers given as they are: {part of a path: answer}."""

    def __init__(self, test: unittest.TestCase, commit: str, **answers: object) -> None:
        super().__init__(test, commit)
        self.headers = answers.pop("headers", {})
        self.odd = answers
        self.queries: list[dict] = []

    def _handler(self) -> type:
        """The usual one, which also sends `headers` with every answer to a read."""
        hub = self

        class Handler(super()._handler()):
            def end_headers(self) -> None:
                for name, value in hub.headers.items() if self.command == "GET" else ():
                    self.send_header(name, value)
                super().end_headers()

        return Handler

    def answer(self, method: str, path: str, query: dict, body: bytes) -> tuple[int, object]:
        self.queries.append(query)
        name = path.rpartition("/")[2].replace("-", "_")
        if name in self.odd and method == "GET":
            answer = self.odd[name]
            return answer.pop(0) if isinstance(answer, list) else (200, answer["is"])
        return super().answer(method, path, query, body)


class MainCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = card.Repo(self)
        self.settings = self.repo.root / "settings.toml"
        self.settings.write_text(card.SETTINGS, encoding="utf-8")
        pause = mock.patch.object(github, "PAUSE", 0)
        pause.start()
        self.addCleanup(pause.stop)

    def look(self, hub: card.GitHub, commit: str, *options: str, **env: str) -> tuple[int, list]:
        whole = {
            "GITHUB_API_URL": hub.address,
            "GITHUB_REPOSITORY": card.REPOSITORY,
            "GITHUB_TOKEN": card.READ_KEY,
            "CHECK_TOKEN": card.CHECK_KEY,
            "GITHUB_EVENT_NAME": "workflow_run",
            "GITHUB_ACTOR": AGENT,
            "GITHUB_TRIGGERING_ACTOR": AGENT,
            "JOBS": card.jobs(),
        }
        arguments = ["--settings", str(self.settings), "--checkout", str(self.repo.root)]
        arguments += ["--main", self.repo.main, "--commit", commit, *options]
        out = io.StringIO()
        # The variables of this machine stay, as git needs some, but none that names a repository.
        kept = {k: v for k, v in os.environ.items() if not k.startswith("GIT")}
        with mock.patch.dict(os.environ, kept | whole | env, clear=True), redirect_stdout(out):
            code = cli.main(arguments)
        return code, out.getvalue().splitlines()

    def earlier(self, commit: str, **other: object) -> dict:
        return card.CardTests.earlier(self, commit, **other)

    def assert_said(self, wanted: str, said: tuple[int, list], hub: card.GitHub, posts: int = 1):
        """The exact first line, its exit code, and the check that was posted, if any."""
        kind = next(kind for kind in rule.EXITS if wanted.startswith(kind))
        self.assertEqual((rule.EXITS[kind], wanted), (said[0], said[1][0]))
        self.assertEqual(posts, len(hub.posted))
        if posts:
            check = hub.posted[0]
            self.assertEqual(wanted, check["output"]["title"])
            self.assertEqual(rule.CONCLUSIONS[kind], check["conclusion"])

    # --- what GitHub answers -------------------------------------------------------------------

    def test_an_answer_of_another_shape_is_never_a_pass(self):
        commit = self.repo.change({"src/a.py": "b"})
        good = card.GitHub(self, commit).pulls[0]
        shape = "GitHub's answer for pulls has an unexpected shape"
        one = "GitHub's answer for a pull request has an unexpected shape"
        cases = {
            "an object": ({}, shape),
            "null": (None, shape),
            "a list of words": (["x"], shape),
            "no state": ([{k: v for k, v in good.items() if k != "state"}], one),
            "no base": ([good | {"base": None}], one),
            "no number": ([good | {"number": None}], one),
        }
        for name, (answer, why) in cases.items():
            with self.subTest(name):
                hub = Odd(self, commit, pulls={"is": answer})
                self.assert_said(f"could not judge: {why}", self.look(hub, commit), hub)

    def test_an_odd_check_on_the_second_look_posts_nothing(self):
        commit = self.repo.change(DEFINING)
        good = self.earlier(commit)
        cases = {
            "a list": [good],
            "no count": {"check_runs": [good]},
            "fewer than counted": {"total_count": 2, "check_runs": [good]},
            "no name": {"total_count": 1, "check_runs": [{"id": 1, "app": {"id": 1}}]},
            "an app with no number": {"total_count": 1, "check_runs": [good | {"app": {}}]},
            "no id": {"total_count": 1, "check_runs": [good | {"id": None}]},
        }
        for name, answer in cases.items():
            with self.subTest(name):
                hub = Odd(self, commit, check_runs={"is": answer})
                hub.reviews = [card.review("APPROVED", commit)]
                code, lines = self.look(hub, commit, "--earlier")
                self.assertEqual((6, []), (code, hub.posted))
                self.assertRegex(lines[0], "^could not judge: GitHub's (answer|list) for ")

    def test_a_check_whose_app_is_gone_is_not_ours(self):
        commit = self.repo.change(DEFINING)
        hub = card.GitHub(self, commit)
        hub.checks = [self.earlier(commit), self.earlier(commit, id=60, app=None, external_id="")]
        with mock.patch.object(card.GitHub, "answer", _all_checks(hub)):
            code, _ = self.look(hub, commit, "--earlier")
        self.assertEqual((4, 1), (code, len(hub.posted)))

    def test_an_odd_review_is_no_approval_and_no_silence(self):
        commit = self.repo.change(DEFINING)
        yes = card.review("APPROVED", commit)
        odd = "GitHub's answer for a review has an unexpected shape"
        cases = {
            "a new state": ({"state": "MAYBE"}, "GitHub gave a review a state that is not known"),
            "no time": ({"submitted_at": None}, odd),
            "another form of time": ({"submitted_at": "2026-01-01 10:00:09"}, odd),
            "no user's name": ({"user": {}}, odd),
        }
        for name, (part, why) in cases.items():
            with self.subTest(name):
                hub = card.GitHub(self, commit)
                hub.checks, hub.reviews = [self.earlier(commit)], [yes, yes | part]
                said = self.look(hub, commit, "--earlier")
                self.assert_said(f"could not judge: {why}", said, hub)
        with self.subTest("an account that is gone, and a review not sent yet"):
            hub = card.GitHub(self, commit)
            unsent = {"state": "PENDING", "user": {"login": PERSON}}
            hub.checks, hub.reviews = [self.earlier(commit)], [yes | {"user": None}, unsent, yes]
            self.assertEqual(0, self.look(hub, commit, "--earlier")[0])

    def test_a_read_is_tried_three_times_and_the_post_once(self):
        commit = self.repo.change({"src/a.py": "b"})
        pulls = card.GitHub(self, commit).pulls
        bad = (502, {"message": "Bad Gateway"})
        hub = Odd(self, commit, pulls=[bad, bad, (200, pulls)])
        passed = "passes: the jobs passed, and nothing here needs a person"
        self.assert_said(passed, self.look(hub, commit), hub)
        hub = Odd(self, commit, pulls=[bad, bad, bad, (200, pulls)])
        why = "could not judge: GitHub answered HTTP 502 for pulls"
        self.assert_said(why, self.look(hub, commit), hub)
        hub = card.GitHub(self, commit)
        hub.broken = {"check-runs": "502"}
        code, lines = self.look(hub, commit)
        self.assertEqual("could not judge: GitHub answered HTTP 502 for check-runs", lines[0])
        self.assertEqual((6, 1), (code, sum(method == "POST" for method, _, _ in hub.asked)))

    def test_no_redirect_is_followed_so_no_token_goes_elsewhere(self):
        commit = self.repo.change({"src/a.py": "b"})
        elsewhere = card.GitHub(self, commit)
        hub = Odd(
            self, commit, headers={"Location": f"{elsewhere.address}/a"}, pulls=[(302, [])] * 3
        )
        said = self.look(hub, commit)
        self.assert_said("could not judge: GitHub answered HTTP 302 for pulls", said, hub)
        self.assertEqual([], elsewhere.asked)

    def test_a_short_page_is_not_the_last_when_github_names_another(self):
        commit = self.repo.change(DEFINING)
        yes, no = card.review("APPROVED", commit), card.review("CHANGES_REQUESTED", commit)
        hub = card.GitHub(self, commit)
        hub.checks = [self.earlier(commit)]
        whole = github.GitHub._page

        def page(self, path):
            if "/reviews" not in path:
                return whole(self, path)
            return ([yes], True) if path.endswith("&page=1") else ([no], False)

        with mock.patch.object(github.GitHub, "_page", page):
            self.assertEqual(4, self.look(hub, commit, "--earlier")[0])
        hub.posted.clear()
        with mock.patch.object(github.GitHub, "_page", lambda *_: ([], True)):
            said = self.look(hub, commit)
        self.assert_said("could not judge: GitHub's list for pulls does not end", said, hub)

    def test_the_link_to_another_page_is_read(self):
        commit = self.repo.change({"src/a.py": "b"})
        good = card.GitHub(self, commit).pulls
        first = [good[0] | {"head": {"sha": "f" * 40}}]
        pages = [(200, first), (200, good)]
        hub = Odd(self, commit, headers={"Link": '<http://x/>; rel="next"'}, pulls=pages)
        with mock.patch.object(github, "MOST_PAGES", 2):
            said = self.look(hub, commit)
        # Every answer here names another page, so it ends at the limit, having asked for two.
        self.assert_said("could not judge: GitHub's list for pulls does not end", said, hub)
        self.assertEqual([["1"], ["2"]], [query["page"] for query in hub.queries[:2]])

    def test_a_filter_in_the_address_is_not_trusted(self):
        commit = self.repo.change({"src/a.py": "b"})
        good = card.GitHub(self, commit).pulls[0]
        cases = {
            "another commit": good | {"head": {"sha": "f" * 40}},
            "closed": good | {"state": "closed"},
            "another base": good | {"base": {"ref": "side"}},
        }
        for name, pull in cases.items():
            with self.subTest(name):
                hub = Odd(self, commit, pulls={"is": [pull]})
                wanted = f"nothing posted: no open pull request into {card.BRANCH} has this commit"
                self.assert_said(wanted, self.look(hub, commit), hub, posts=0)

    def test_the_newest_check_is_by_number_not_by_place_in_the_list(self):
        commit = self.repo.change(DEFINING)
        hub = card.GitHub(self, commit)
        refused = self.earlier(commit, id=60, external_id="", conclusion="failure")
        hub.checks = [refused, self.earlier(commit)]
        wanted = "nothing posted: no full run has passed its jobs on this commit and main"
        self.assert_said(wanted, self.look(hub, commit, "--earlier"), hub, posts=0)

    def test_a_record_with_anything_more_in_it_does_not_count(self):
        commit = self.repo.change({"src/a.py": "b"})
        for more in ("0", " and more", ", ticked by a b", "\n"):
            with self.subTest(more):
                hub = card.GitHub(self, commit)
                record = self.earlier(commit)["external_id"] + more
                hub.checks = [self.earlier(commit, external_id=record)]
                said = self.look(hub, commit, "--earlier")
                self.assertEqual((0, []), (said[0], hub.posted))
                self.assertTrue(said[1][0].startswith("nothing posted:"))

    def test_a_missing_or_broken_variable_is_no_pass_and_is_not_shown(self):
        commit = self.repo.change({"src/a.py": "b"})
        cases = {
            "CHECK_TOKEN": "",
            "GITHUB_API_URL": "file:///etc",
            "GITHUB_REPOSITORY": "a/b/../c",
        }
        for name, value in cases.items():
            with self.subTest(name):
                hub = card.GitHub(self, commit)
                said = self.look(hub, commit, **{name: value})
                wanted = f"could not judge: {name} is missing or malformed"
                self.assert_said(wanted, said, hub, posts=0)
        hub = card.GitHub(self, commit)
        said = self.look(hub, commit, **{"GITHUB_TOKEN": "\n".join(["two", "lines-of-it"])})
        self.assert_said("could not judge: GITHUB_TOKEN is missing or malformed", said, hub)

    def test_it_asks_for_every_check_and_every_page(self):
        commit = self.repo.change(DEFINING)
        hub = Odd(self, commit)
        hub.checks = [self.earlier(commit)]
        self.look(hub, commit, "--earlier")
        wanted = {"filter": ["all"], "per_page": ["100"], "page": ["1"]}
        self.assertIn(wanted, hub.queries)
        first = {"state": ["open"], "base": [card.BRANCH], "per_page": ["100"], "page": ["1"]}
        self.assertEqual(first, hub.queries[0])

    # --- the rule ------------------------------------------------------------------------------

    def test_a_fault_of_its_own_is_said_and_posted_and_never_a_pass(self):
        commit = self.repo.change(DEFINING)
        why = "could not judge: the check itself has a fault (`RuntimeError`)"
        broken = mock.patch.object(change.Change, "to_decide", side_effect=RuntimeError("secret"))
        for options in ((), ("--earlier",)):
            with self.subTest(options), broken:
                hub = card.GitHub(self, commit)
                hub.checks = [self.earlier(commit, conclusion="success")]
                said = self.look(hub, commit, *options)
                self.assert_said(why, said, hub)
                self.assertNotIn("secret", json.dumps([said, hub.posted]))

    def test_short_ids_and_unreadable_settings_post_nothing(self):
        commit = self.repo.change({"src/a.py": "b"})
        hub = card.GitHub(self, commit)
        said = self.look(hub, commit[:12])
        ids = "could not judge: --main and --commit must be full commit ids"
        self.assert_said(ids, said, hub, posts=0)
        self.settings.write_text("check = ", encoding="utf-8")
        said = self.look(hub, commit)
        why = "could not judge: the settings could not be read (TOMLDecodeError)"
        self.assert_said(why, said, hub, posts=0)

    def test_a_commit_that_is_not_in_the_checkout_could_not_be_judged(self):
        hub = card.GitHub(self, "e" * 40)
        why = "could not judge: git merge-base failed: is the commit in the checkout?"
        self.assert_said(why, self.look(hub, "e" * 40), hub)

    def test_a_failed_job_is_refused_even_beside_one_that_did_not_run(self):
        commit = self.repo.change({"src/a.py": "b"})
        hub = card.GitHub(self, commit)
        said = self.look(hub, commit, JOBS=card.jobs(reader="failure", suite="skipped"))
        self.assert_said("refused: reader failed", said, hub)

    def test_a_job_that_did_not_run_is_named(self):
        commit = self.repo.change({"src/a.py": "b"})
        hub = card.GitHub(self, commit)
        said = self.look(hub, commit, JOBS=json.dumps({"reader": "success"}))
        wanted = "could not judge: reader, suite did not run to its end"
        self.assert_said(wanted, said, hub)
        hub.posted.clear()
        self.assert_said(wanted, self.look(hub, commit, JOBS="[" * 30_000), hub)

    def test_two_pull_requests_of_one_commit(self):
        commit = self.repo.change(DEFINING)
        yes, no = card.review("APPROVED", commit), card.review("CHANGES_REQUESTED", commit)
        by_agent = card.review("APPROVED", commit, AGENT)
        waits = "waiting for a person: what defines the checks"
        decided = f"passes: the jobs passed, and {PERSON} decided on what defines the checks"
        # Reviews of number 7, then of number 8, then the answer.
        cases = {
            "approved on the first": ([yes], [by_agent], decided),
            "approved on the second": ([], [yes], decided),
            "changes asked for on the other": ([yes], [no], waits),
            "changes asked for on the first": ([no], [yes], waits),
        }
        for name, (first, second, wanted) in cases.items():
            with self.subTest(name):
                hub = card.GitHub(self, commit)
                hub.pulls.append(hub.pulls[0] | {"number": 8})
                hub.checks, hub.reviews = [self.earlier(commit)], first
                with mock.patch.object(card.GitHub, "answer", _reviews_of_8(second)):
                    said = self.look(hub, commit, "--earlier")
                self.assert_said(wanted, said, hub)

    def test_the_author_of_a_pull_request_cannot_approve_it(self):
        commit = self.repo.change(DEFINING)
        hub = card.GitHub(self, commit)
        hub.pulls[0]["user"]["login"] = PERSON
        hub.checks, hub.reviews = [self.earlier(commit)], [card.review("APPROVED", commit)]
        self.assertEqual(4, self.look(hub, commit, "--earlier")[0])
        hub.posted.clear()
        hub.reviews.append(card.review("APPROVED", commit, SECOND))
        self.assertEqual(0, self.look(hub, commit, "--earlier")[0])

    def test_the_newest_review_is_by_time_not_by_place_in_the_list(self):
        commit = self.repo.change(DEFINING)
        late = "2026-01-01T12:00:00Z"
        for newest, code in (("APPROVED", 0), ("DISMISSED", 4)):
            with self.subTest(newest):
                other = {"APPROVED": "DISMISSED", "DISMISSED": "APPROVED"}[newest]
                hub = card.GitHub(self, commit)
                hub.checks = [self.earlier(commit)]
                hub.reviews = [card.review(newest, commit, at=late), card.review(other, commit)]
                self.assertEqual(code, self.look(hub, commit, "--earlier")[0])

    def test_an_approval_needs_a_check_of_ours_that_named_the_files(self):
        commit = self.repo.change(DEFINING)
        ran = {"external_id": "", "conclusion": "failure"}
        cases = {
            "it only said that it could not judge": {"conclusion": "failure"},
            "it named them at another main": {"external_id": f"jobs passed at {'d' * 40}"},
        }
        for name, first in cases.items():
            with self.subTest(name):
                hub = card.GitHub(self, commit)
                newest = self.earlier(commit, id=70, conclusion="failure")
                hub.checks = [self.earlier(commit, **first), self.earlier(commit, id=60, **ran)]
                hub.checks.append(newest)
                hub.reviews = [card.review("APPROVED", commit)]
                self.assertEqual(4, self.look(hub, commit, "--earlier")[0])

    def test_a_tick_does_not_count_on_the_second_look(self):
        commit = self.repo.change(DEFINING)
        hub = card.GitHub(self, commit)
        hub.checks = [self.earlier(commit)]
        ticked = card.BY_HAND | {"GITHUB_ACTOR": PERSON, "GITHUB_TRIGGERING_ACTOR": PERSON}
        self.assertEqual(4, self.look(hub, commit, "--earlier", **ticked)[0])

    def test_a_pass_that_a_person_decided_names_the_person_and_every_file(self):
        commit = self.repo.change(DEFINING | {"checks/test_a.py": None, "judge/new.py": "a"})
        hub = card.GitHub(self, commit)
        hub.checks, hub.reviews = [self.earlier(commit)], [card.review("APPROVED", commit)]
        _, lines = self.look(hub, commit, "--earlier")
        kinds = "what defines the checks, the judge's own code, existing tests"
        wanted = [
            f"passes: the jobs passed, and {PERSON} decided on {kinds}",
            "Not shown: that the tests are honest. The change's own code runs in them: "
            "`suite` can fake a pass.",
            f"Decided by {PERSON}:",
            "- what defines the checks: `ci/build.yml` (changed)",
            "- the judge's own code: `judge/new.py` (added)",
            "- existing tests: `checks/test_a.py` (deleted)",
        ]
        self.assertEqual(wanted, lines)
        self.assertEqual("\n".join(wanted[1:]), hub.posted[0]["output"]["summary"])

    def test_more_files_than_a_check_can_name_are_not_passed_over(self):
        name = "ci/" + "x" * 200
        commit = self.repo.change({f"{name}{n}": "b" for n in range(3)})
        hub = card.GitHub(self, commit)
        with mock.patch.object(rule, "LONGEST", 500):
            said = self.look(hub, commit)
        why = "there are more files for a person to decide on than a check can name"
        self.assert_said(f"could not judge: {why}", said, hub)

    # --- comments that can hide a finding -------------------------------------------------------

    def hides(self, commit: str) -> list[str]:
        """What a change is said to hide, without the words that are the same each time."""
        one = change.Change(self.repo.root, self.repo.main, commit)
        own = settings.load(self.settings)
        return [x.replace("`", "") for x in one.to_decide(own).get(change.HIDES, [])]

    def test_every_new_line_is_looked_at_and_no_other_in_gits_order(self):
        mark, own = f"# {card.LONG}", f"# {card.SECRET_MARK}"
        old = [mark, "a = 1", *card.FILLER, own, "b = 1", mark, "c = 1", *card.FILLER, mark]
        self.repo.main = self.repo.change({"src/b.py": card.text_of(*old), "src/c.py": "x"})
        new = [*old]
        new[1], new[11] = "a = 2", "c = 2"
        new[12:12] = ["", f"{own} {mark}", mark]
        files = {"src/b.py": card.text_of(*new), "src/a.py": mark, "src/c.py": None}
        wanted = [
            "src/a.py line 1, the scanner's",
            "src/b.py line 1, the scanner's, new code under it",
            "src/b.py line 11, the scanner's, new code under it",
            "src/b.py line 14, the scanner's",
            "src/b.py line 14, Clerk's own",
            "src/b.py line 15, the scanner's",
        ]
        self.assertEqual(wanted, self.hides(self.repo.change(files)))

    def test_a_link_that_becomes_a_file_is_all_new_and_so_is_a_file_that_becomes_a_link(self):
        text = f"x  # {card.SECRET_MARK}"
        for before, after in (("120000", "100644"), ("100644", "120000")):
            with self.subTest(before):
                self.repo.main = self.repo.change({"src/link": text}, mode=before)
                commit = self.repo.change({"src/link": text}, mode=after)
                self.assertEqual(["src/link line 1, Clerk's own"], self.hides(commit))

    def test_a_setting_of_git_does_not_change_which_lines_are_new(self):
        old = [f"# {card.LONG}", "x = 1", "y = 1", "z = 1"]
        self.repo.main = self.repo.change({"src/a.py": card.text_of(*old)})
        commit = self.repo.change({"src/a.py": card.text_of(*old[:2], "y = 2", "z = 1")})
        for name, value in {
            "color.ui": "always",
            "diff.interHunkContext": "9",
            "diff.context": "9",
            "diff.external": "false",
        }.items():
            self.repo.git("config", name, value)
        self.assertEqual([], self.hides(commit))
        commit = self.repo.change({"src/a.py": card.text_of(old[0], "x = 2", *old[2:])})
        found = ["src/a.py line 1, the scanner's, new code under it"]
        self.assertEqual(found, self.hides(commit))
        # Two changes with one old line between them stay two.
        old = ["a = 1", f"# {card.LONG}", "x = 1", "b = 1"]
        self.repo.main = self.repo.change({"src/a.py": card.text_of(*old)})
        commit = self.repo.change({"src/a.py": card.text_of("a = 2", old[1], "x = 2", "b = 1")})
        found = ["src/a.py line 2, the scanner's, new code under it"]
        self.assertEqual(found, self.hides(commit))

    def test_mains_text_that_is_not_there_is_a_trouble(self):
        self.repo.main = self.repo.change({"src/a.py": "lost"})
        commit = self.repo.change({"src/a.py": "b"})
        card.CardTests.lose(self, self.repo.main, "src/a.py")
        hub = card.GitHub(self, commit)
        why = "could not judge: git diff failed: is the commit in the checkout?"
        self.assert_said(why, self.look(hub, commit), hub)

    def test_a_new_file_whose_text_is_not_there_is_a_trouble(self):
        commit = self.repo.change({"src/new.py": f"# {card.LONG}"})
        card.CardTests.lose(self, commit, "src/new.py")
        hub = card.GitHub(self, commit)
        why = "could not judge: git cat-file failed: is the commit in the checkout?"
        self.assert_said(why, self.look(hub, commit), hub)

    def test_a_list_of_files_that_is_cut_off_is_never_a_shorter_list(self):
        commit = self.repo.change({"src/a.py": "b"})
        hub = card.GitHub(self, commit)
        whole = change.Change._git

        def cut(self, *command, **more):
            code, out = whole(self, *command, **more)
            return code, out.rpartition("src/a.py")[0] if command[0] == "diff-tree" else out

        with mock.patch.object(change.Change, "_git", cut):
            said = self.look(hub, commit)
        self.assert_said("could not judge: the check itself has a fault (`ValueError`)", said, hub)

    def test_no_file_line_or_place_is_left_out(self):
        both = f"x  // {card.SECRET_MARK} {card.LONG}"
        paths = "a.md a.json a.png a.lock a.ipynb checks/a.py tools/a.py .github/a.yml a"
        for path in paths.split():
            for mode in ("100644", "100755"):
                with self.subTest(path, mode=mode):
                    commit = self.repo.change({path: both}, mode=mode)
                    wanted = [f"{path} line 1, the scanner's", f"{path} line 1, Clerk's own"]
                    self.assertEqual(wanted, self.hides(commit))
        with self.subTest("a very long line, far down a file with many separate changes"):
            old = [f"line {n}" for n in range(1_000)]
            new = [f"{line} b" if n % 2 else line for n, line in enumerate(old)]
            self.repo.main = self.repo.change({"a.py": card.text_of(*old)})
            commit = self.repo.change({"a.py": card.text_of(*new, "x" * 9_000_000 + both)})
            wanted = ["a.py line 1001, the scanner's", "a.py line 1001, Clerk's own"]
            self.assertEqual(wanted, self.hides(commit))
        with self.subTest("a link that points elsewhere"):
            self.repo.main = self.repo.change({"link": "x"}, mode="120000")
            commit = self.repo.change({"link": both}, mode="120000")
            wanted = ["link line 1, the scanner's", "link line 1, Clerk's own"]
            self.assertEqual(wanted, self.hides(commit))
        with self.subTest("a submodule, whose commit is not here, that becomes a file"):
            self.repo.main = self.repo.change({"library": "gone"}, mode="160000")
            card.CardTests.lose(self, self.repo.main, "library")
            wanted = ["library line 1, the scanner's", "library line 1, Clerk's own"]
            self.assertEqual(wanted, self.hides(self.repo.change({"library": both})))

    def test_any_change_to_the_line_below_counts(self):
        mark = "#" + " " * 6_000 + card.LONG
        belows = {
            "spaces": "    x = 1",
            "a carriage return": "x = 1\r",
            "a blank line": "",
            "a NUL byte": "x = 2\0",
        }
        for path in ("src/a.py", "docs/a.md"):
            self.repo.main = self.repo.change({path: card.text_of(mark, "x = 1", "y = 1")})
            for name, below in belows.items():
                with self.subTest(name, path=path):
                    commit = self.repo.change({path: card.text_of(mark, below, "y = 1")})
                    wanted = [f"{path} line 1, the scanner's, new code under it"]
                    self.assertEqual(wanted, self.hides(commit))

    def test_a_replaced_object_is_read_as_it_was(self):
        commit = self.repo.change({"src/a.py": f"# {card.LONG}"})
        bad = self.repo.git("rev-parse", f"{commit}:src/a.py")
        good = self.repo.git("hash-object", "-w", "--stdin", text=b"fine")
        self.repo.git("replace", bad, good)
        self.assertEqual(["src/a.py line 1, the scanner's"], self.hides(commit))

    def test_more_lines_than_a_check_can_name_are_not_passed_over(self):
        commit = self.repo.change({"src/a.py": f"# {card.LONG}\n" * 2_000})
        hub = card.GitHub(self, commit)
        why = "there are more files for a person to decide on than a check can name"
        self.assert_said(f"could not judge: {why}", self.look(hub, commit), hub)

    def test_the_scanner_counts_the_line_below_unless_a_letter_or_digit_comes_first(self):
        after = {"# ": True, "\u0661 _ ": True, "\u00df ": True, "x ": False, "7": False}
        after["\\xe9 "] = False  # how a byte that is not UTF-8 is read: the scanner agrees
        for before, wanted in after.items():
            for mark in (card.SHORT, card.OLD_S.upper(), card.LONG + " a"):
                with self.subTest(ascii(before), mark=ascii(mark)):
                    self.assertEqual(wanted, change._counts_below(before + mark))

    # --- the card of a build (issue #398) ------------------------------------------------------

    def with_cards(self, files: dict, first: str = "Refs #90") -> tuple[str, card.GitHub]:
        """A pull request that names a card, in a project that has cards 80 and 90."""
        self.settings.write_text(card.SETTINGS + planned.CARDS, encoding="utf-8")
        plans = {"plans/90/plan.md": planned.plan("src/a.py, docs/doors/")}
        plans["plans/80/plan.md"] = planned.plan("src/a.py, src/b.py", "# A wall")
        self.repo.main = self.repo.change(plans)
        commit = self.repo.change(files)
        hub = card.GitHub(self, commit)
        hub.pulls[0]["body"] = first
        return commit, hub

    def again(self, hub: card.GitHub, commit: str, *options: str, **env: str) -> tuple[int, str]:
        """One more look: its exit code and title. GitHub keeps each check, a second apart."""
        hub.posted.clear()
        code, lines = self.look(hub, commit, *options, **env)
        facts = {"id": 50 + len(hub.checks), "app": {"id": card.OWN_APP}}
        at = f"2026-01-01T10:00:{10 + len(hub.checks)}Z"
        hub.checks += [check | facts | {"completed_at": at} for check in hub.posted]
        return code, lines[0]

    TICK = card.BY_HAND | {"GITHUB_ACTOR": PERSON, "GITHUB_TRIGGERING_ACTOR": PERSON}

    def test_the_whole_answer_for_a_file_outside_the_card(self):
        files = {"src/b.py": "b", "ci/build.yml": "b", "docs/doors/a": "b", "docs/doors/b": "b"}
        commit, hub = self.with_cards(files)
        code, lines = self.look(hub, commit)
        words = "OUTSIDE CARD #90 (2 files); what defines the checks"
        about = [
            f"Compared with card #90, as main has it: `{planned.TITLE}`",
            "- outside card #90: `ci/build.yml` (changed)",
            "- outside card #90: `src/b.py` (added)",
            "- on card #90 by its folder `docs/doors/`: 2 files",
            "- what defines the checks: `ci/build.yml` (changed)",
        ]
        self.assertEqual((4, f"waiting for a person: {words}", about), (code, lines[0], lines[2:]))
        record = f"jobs passed at {self.repo.main}, compared with #90"
        self.assertEqual(record, hub.posted[0]["external_id"])
        hub.checks = [self.earlier(commit, external_id=record)]
        hub.reviews = [card.review("APPROVED", commit)]
        hub.posted.clear()
        _, lines = self.look(hub, commit, "--earlier")
        both = f"the jobs passed, and {PERSON} decided on the card, what defines the checks"
        self.assertEqual(f"passes: {words.partition(';')[0]}; {both}", lines[0])
        self.assertEqual([f"Decided by {PERSON}:", *about], lines[2:])

    def test_a_kind_decided_beside_a_card_that_was_kept_does_not_say_that_the_card_was(self):
        commit, hub = self.with_cards({"src/a.py": f"# {card.LONG}"})
        code, lines = self.look(hub, commit, **self.TICK)
        words = f"the jobs passed, and {PERSON} decided on {change.HIDES}"
        self.assertEqual((0, f"passes: card #90 names every file; {words}"), (code, lines[0]))
        self.assertEqual(f"Decided by {PERSON}:", lines[3])

    def test_a_line_of_a_card_ends_only_where_github_ends_it(self):
        block = [planned.BLOCK, "files: src/a.py"]
        for end in ("\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"):
            with self.subTest(ascii(end)):
                text = end.join(["See below. <!--", f"```{block[0]}", block[1], "```", "-->"])
                self.assertEqual([], cards.listed(text, planned.BLOCK))

    def test_a_card_that_could_hide_its_list_is_found_in_a_moment(self):
        for text in (" " * 200_000, "1" * 200_000, "1. " * 70_000, "`" * 200_000, "- " * 99_999):
            started = time.monotonic()
            self.assertEqual([], cards.listed(text + "x", planned.BLOCK))
            self.assertLess(time.monotonic() - started, 5)

    def test_what_the_first_line_names(self):
        named = "OUTSIDE CARD #90 (1 file)"
        cases = {
            "Closes #90abc": named,
            "Refs _#90": named,
            "Refs #90, not #9000000000": named,
            "Refs #90\u0663": named,
            "Refs #900000000": "no card to compare with (#900000000 has none)",
            "Refs #90\r#80": named,
            "Refs x#90": "no card to compare with (the first line names none)",
            "Refs &#90;": "no card to compare with (the first line names none)",
            "Refs #090": "no card to compare with (the first line names none)",
            "Refs #80 #90": "no card to compare with (the first line names more than one)",
        }
        commit, hub = self.with_cards({"src/c.py": "b"})
        for first, words in cases.items():
            with self.subTest(first):
                hub.pulls[0]["body"], hub.posted[:] = first, []
                said = self.look(hub, commit)
                self.assert_said(f"waiting for a person: {words}", said, hub)
        hub.pulls[0]["body"], hub.posted[:] = ["Refs #90"], []
        why = "could not judge: GitHub's answer for a pull request has an unexpected shape"
        self.assert_said(why, self.look(hub, commit), hub)

    def test_a_tick_needs_the_card_to_have_been_on_show(self):
        with self.subTest("a check that could not judge showed no card"):
            commit, hub = self.with_cards({"src/b.py": "b"})
            with mock.patch.object(rule, "LONGEST", 20):
                code, title = self.again(hub, commit, **self.TICK)
            why = "there are more files for a person to decide on than a check can name"
            self.assertEqual((6, f"could not judge: {why}"), (code, title))
            passed = f"jobs passed at {self.repo.main}"
            self.assertEqual(f"{passed}, ticked by {PERSON}", hub.checks[0]["external_id"])
            self.assertEqual(4, self.again(hub, commit, "--earlier")[0], "it was for no card")
            del hub.checks[1:]
            self.assertEqual(4, self.again(hub, commit, **self.TICK)[0])
            self.assertEqual(0, self.again(hub, commit, **self.TICK)[0])
            ticked = f"{passed}, compared with #90, ticked by {PERSON}"
            self.assertEqual(ticked, hub.checks[2]["external_id"])
        with self.subTest("a tick for one card is gone for good once another was compared"):
            hub.pulls[0]["body"] = "Refs #80"
            wanted = "CARD CHANGED (#90 before, #80 now); card #80 names every file"
            said = self.again(hub, commit, "--earlier")
            self.assertEqual((4, f"waiting for a person: {wanted}"), said)
            hub.pulls[0]["body"] = "Refs #90"
            code, title = self.again(hub, commit, "--earlier")
            self.assertEqual(4, code)
            self.assertIn("CARD CHANGED (#80 before, #90 now)", title)

    def test_a_tick_is_for_the_card_on_show_when_its_run_began(self):
        # Checks at :10 and :11 seconds, and a job of the ticked run that began in between or after.
        usual = card.GitHub.answer
        jobs: list[dict] = []

        def answer(hub, method, path, query, body):
            if method == "GET" and path == f"commits/{self.repo.main}/check-runs":
                return 200, {"total_count": len(jobs), "check_runs": jobs}
            return usual(hub, method, path, query, body)

        def job(at: str, run: int = 77) -> dict:
            return {"details_url": f"https://x/actions/runs/{run}/job/1", "started_at": at}

        early, late = "2026-01-01T10:00:11Z", "2026-01-01T10:00:12Z"
        cases = {
            "the card changed while it ran": ([job(late), job(early)], 4),
            "it began once the new card was on show": ([job(late), job(early, 7)], 0),
            "GitHub does not say": ([job(early, 770)], 6),
        }
        for name, (found, code) in cases.items():
            with self.subTest(name), mock.patch.object(card.GitHub, "answer", answer):
                commit, hub = self.with_cards({"src/b.py": "b"})
                self.again(hub, commit)
                hub.pulls[0]["body"] = "Refs #80"
                self.again(hub, commit, "--earlier")
                jobs[:] = found
                said = self.again(hub, commit, GITHUB_RUN_ID="77", **self.TICK)
                self.assertEqual(code, said[0], said[1])

    def test_a_tick_needs_the_newest_check_and_not_any_to_show_the_card(self):
        commit, hub = self.with_cards({"src/b.py": "b"})
        for first in ("Refs #90", "Refs #80", "The build"):
            hub.pulls[0]["body"] = first
            self.again(hub, commit)
        hub.pulls[0]["body"] = "Refs #90"
        code, title = self.again(hub, commit, **self.TICK)
        self.assertEqual(4, code)
        self.assertIn("CARD CHANGED (no card before, #90 now); OUTSIDE", title)

    def test_every_folder_and_every_new_entry_has_its_line(self):
        self.with_cards({})
        path = "plans/90/plan.md"
        text = planned.plan("src/a.py, docs/a/, docs/b/, docs/a/x", "a`b")
        commit = self.repo.change({path: text})
        one = change.Change(self.repo.root, self.repo.main, commit)
        own = settings.load(self.settings)
        said = cards.compare(own, own.cards, one, github.Pull(7, AGENT, ""))
        new = [f"- new on the list: `{x}`" for x in ("docs/a/", "docs/b/", "docs/a/x")]
        self.assertEqual(new, [*said.lines])
        files = {"docs/a/x": "b", "docs/a/y": "b", "docs/b/x": "b"}
        two = change.Change(self.repo.root, commit, self.repo.change(files, parent=commit))
        said = cards.compare(own, own.cards, two, github.Pull(7, AGENT, "Refs #90"))
        wanted = ["Compared with card #90, as main has it: `a\\x60b`"]
        wanted += [f"- on card #90 by its folder `docs/{x}/`: 1 file" for x in "ab"]
        self.assertEqual(wanted, [*said.lines])

    def test_a_list_is_read_as_a_reader_sees_it_or_not_at_all(self):
        good = f"```{planned.BLOCK}\nfiles: src/a.py\n```\n"
        cases = {
            "a longer end": (good.replace("\n```\n", "\n`````\n"), ["src/a.py"]),
            "a later fence left open": (f"{good}```text\nx\n", ["src/a.py"]),
            "a shorter end is none": (f"````text\n```\n{good}````\n", []),
            "a name with more after it": (good.replace("\nfiles", " x\nfiles"), []),
            "a list and no block": ("# T\n\nfiles: src/a.py\n", None),
            "a list in another fence, and no block": ("```text\nfiles: src/a.py\n```\n", []),
            "front matter": (f'---\na: "\n{good}"\na: 1\n---\n', None),
            "a mark in the middle": (f"x\ufeff\n{good}", None),
        }
        for mark in ("+", "*", "-", "1.", "12)", ">", "\t", "\xa0", "> 1. -\t"):
            cases[f"a comment after {mark!a}"] = (f"{mark} <!--\n{good}", None)
        for space in (" ", "\t", "\xa0", "\x0c", "\u2003"):
            cases[f"a fence with {space!a} after it"] = (f"```text{space}\n```\n{good}", None)
        for entry in ("a\\b", "a]b", "a[b", "docs/", "docs/a//", "docs/../a"):
            cases[entry] = (good.replace("src/a.py", entry), None)
        for name, (text, wanted) in cases.items():
            with self.subTest(name):
                self.assertEqual(wanted, cards.listed(text, planned.BLOCK))

    def test_an_approval_of_a_check_that_showed_no_card_does_not_decide_on_one(self):
        # A person's own pull request waits for its files. Then an agent opens one of that commit.
        commit, hub = self.with_cards({"ci/build.yml": "b"})
        hub.pulls[0]["user"] = {"login": PERSON}
        said = self.again(hub, commit)
        self.assertEqual((4, "waiting for a person: what defines the checks"), said)
        self.assertEqual(f"jobs passed at {self.repo.main}", hub.checks[0]["external_id"])
        hub.pulls[0]["user"] = {"login": AGENT}
        hub.reviews = [card.review("APPROVED", commit, at="2026-01-01T10:00:30Z")]
        code, title = self.again(hub, commit, "--earlier")
        self.assertEqual(4, code)
        self.assertIn(": OUTSIDE CARD #90 (1 file); ", title)

    def test_an_approval_in_the_second_of_another_cards_check_does_not_count(self):
        commit, hub = self.with_cards({"src/b.py": "b"})
        self.again(hub, commit)
        hub.pulls[0]["body"] = "Refs #80"
        self.again(hub, commit)
        hub.pulls[0]["body"] = "Refs #90"
        hub.reviews = [card.review("APPROVED", commit, at=hub.checks[1]["completed_at"])]
        self.assertEqual(4, self.again(hub, commit, "--earlier")[0])
        # From before the other card was shown, it was given for this one.
        hub.reviews = [card.review("APPROVED", commit, at="2026-01-01T10:00:10Z")]
        self.assertEqual(4, self.again(hub, commit, "--earlier")[0])
        hub.checks[1]["completed_at"] = "2026-01-01T10:00:12Z"
        hub.reviews = [card.review("APPROVED", commit, at="2026-01-01T10:00:11Z")]
        self.assertEqual(0, self.again(hub, commit, "--earlier")[0])

    def test_two_pull_requests_say_first_what_waits_and_closing_one_keeps_the_decision(self):
        commit, hub = self.with_cards({"src/b.py": "b"}, "Refs #80")
        hub.pulls += [hub.pulls[0] | {"number": 8, "body": "Refs #90"}]
        hub.pulls += [hub.pulls[0] | {"number": 9, "body": "Refs #80 again"}]
        words = "OUTSIDE CARD #90 (1 file); card #80 names every file"
        self.assertEqual((4, f"waiting for a person: {words}"), self.again(hub, commit))
        both = f"jobs passed at {self.repo.main}, compared with #80 and #90"
        self.assertEqual(both, hub.checks[0]["external_id"])
        self.assertEqual(0, self.again(hub, commit, **self.TICK)[0])
        del hub.pulls[0], hub.pulls[1]
        code, title = self.again(hub, commit, "--earlier")
        decided = f"the jobs passed, and {PERSON} decided on the card"
        self.assertEqual((0, f"passes: OUTSIDE CARD #90 (1 file); {decided}"), (code, title))

    def test_a_person_needs_no_look_at_the_earlier_checks_and_no_card(self):
        commit, hub = self.with_cards({"src/b.py": "b"})
        hub.pulls[0]["user"], hub.broken = {"login": PERSON}, {"commits/": "502"}
        code, lines = self.look(hub, commit)
        self.assertEqual((0, "Not compared with a card"), (code, lines[-1].partition(":")[0]))

    def test_a_card_that_is_a_folder_or_a_link_is_a_trouble(self):
        path = "plans/90/plan.md"
        self.with_cards({})
        start = self.repo.main
        cases = {
            "a folder": {"files": {f"{path}/x": "b"}},
            "a link": {"files": {path: "b"}, "mode": "120000"},
            "a submodule": {"files": {path: "b"}, "mode": "160000"},
        }
        for name, how in cases.items():
            with self.subTest(name), self.assertRaisesRegex(Trouble, "no ordinary file"):
                parent = self.repo.change({path: None}, parent=start)
                commit = self.repo.change(how["files"], parent, how.get("mode", "100644"))
                change.Change(self.repo.root, start, commit).text(commit, path)

    # --- what git says -------------------------------------------------------------------------

    def test_a_submodule_that_asks_to_be_ignored_is_still_named(self):
        self.repo.git("read-tree", self.repo.main)
        modules = '[submodule "x"]\n\tpath = ci/x\n\turl = ./x\n\tignore = all\n'
        (self.repo.root / ".gitmodules").write_text(modules, encoding="utf-8")
        for commit in ("1" * 40, "2" * 40):
            self.repo.git("update-index", "--add", "--cacheinfo", f"160000,{commit},ci/x")
            tree = self.repo.git("write-tree")
            made = self.repo.git("commit-tree", tree, "-p", self.repo.main, "-m", "x")
            before, self.repo.main = self.repo.main, made
        self.repo.main = before
        hub = card.GitHub(self, made)
        code, lines = self.look(hub, made)
        self.assertEqual(4, code)
        self.assertIn("- what defines the checks: `ci/x` (changed)", lines)

    def test_a_name_that_holds_line_breaks_is_named_on_one_line_on_windows_too(self):
        # git on Windows leaves such a name out of a commit, and says nothing, unless told not to.
        self.repo.git("config", "core.protectNTFS", "false")
        commit = self.repo.change({"ci/x\npasses: all is well\n\npasses: y": "b"})
        hub = card.GitHub(self, commit)
        code, lines = self.look(hub, commit)
        self.assertEqual(4, code)
        named = "- what defines the checks: `ci/x\\npasses: all is well\\n\\npasses: y` (added)"
        self.assertEqual(named, lines[-1])

    def test_text_from_the_change_is_one_plain_line_in_a_code_span(self):
        cases = {
            "a`b": "`a\\x60b`",
            "a\nb": "`a\\nb`",
            "\u202eb": "`\\u202eb`",
            "ci/a.yml": "`ci/a.yml`",
        }
        for text, wanted in cases.items():
            self.assertEqual(wanted, change.quoted(text))

    def test_git_that_does_not_run_or_finish_is_a_trouble(self):
        one = change.Change(self.repo.root, self.repo.main, self.repo.main)
        for error in (OSError(), change.subprocess.TimeoutExpired("git", 1)):
            with (
                mock.patch.object(change.subprocess, "run", side_effect=error),
                self.assertRaisesRegex(Trouble, "^git merge-base did not run or finish$"),
            ):
                one.holds_main()


def _all_checks(hub: card.GitHub):
    """GitHub's list of checks as it is. The card's stand-in cannot hold one with no app."""
    usual = card.GitHub.answer

    def answer(self, method, path, query, body):
        if method == "GET" and path.endswith("check-runs"):
            return 200, {"total_count": len(hub.checks), "check_runs": hub.checks}
        return usual(self, method, path, query, body)

    return answer


def _reviews_of_8(reviews: list[dict]):
    usual = card.GitHub.answer

    def answer(self, method, path, query, body):
        if path == "pulls/8/reviews":
            return 200, reviews
        return usual(self, method, path, query, body)

    return answer


class SettingsTests(unittest.TestCase):
    def load(self, text: str) -> settings.Settings:
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "config.toml"
            file.write_text(text, encoding="utf-8")
            return settings.load(file)

    def test_a_setting_that_is_empty_missing_unknown_or_of_another_kind_is_refused(self):
        good = card.SETTINGS
        self.assertEqual(card.CHECK, self.load(good).check)
        names = "the settings lack a name, or hold one that is not known"
        cases = {
            good.replace('reads = ["reader"]', ""): names,
            good + "more = 1": names,
            good.replace("4242", '"4242"'): "the setting `app` is empty or of the wrong kind",
            good.replace("4242", "true"): "the setting `app` is empty or of the wrong kind",
            good.replace('["suite"]', "[]"): "the setting `runs` is empty or of the wrong kind",
            good.replace('["suite"]', '"suite"'): (
                "the setting `runs` is empty or of the wrong kind"
            ),
            good.replace('["suite"]', '[""]'): "the setting `runs` is empty or of the wrong kind",
            good.replace(f'"{card.CHECK}"', '""'): (
                "the setting `check` is empty or of the wrong kind"
            ),
            good.replace("Finding-Accepted", "a,b"): "a name in `claims` is no trailer's name",
        }
        for text, why in cases.items():
            with self.subTest(why, text=text), self.assertRaises(Trouble) as caught:
                self.load(text)
            self.assertEqual(why, str(caught.exception))

    def test_the_table_of_cards(self):
        good = card.SETTINGS + planned.CARDS
        self.assertIsNone(self.load(card.SETTINGS).cards)
        self.assertEqual(planned.BLOCK, self.load(good).cards.block)
        block = f'block = "{planned.BLOCK}"'
        names = "the settings of `cards` lack a name, or hold one that is not known"
        cases = {
            good.replace(block, ""): names,
            good + "more = 1": names,
            card.SETTINGS + "[cards]": names,
            good.replace(block, 'block = ""'): "the setting `block` is empty or of the wrong kind",
            good.replace('own = ["', 'own = ["", "'): (
                "the setting `own` is empty or of the wrong kind"
            ),
            good.replace('card = "plans/{issue}', 'card = "plans/{Issue}'): (
                "the setting `card` does not hold `{issue}`"
            ),
            "cards = 1\n" + card.SETTINGS: "the setting `cards` is empty or of the wrong kind",
        }
        for text, why in cases.items():
            with self.subTest(why, text=text), self.assertRaises(Trouble) as caught:
                self.load(text)
            self.assertEqual(why, str(caught.exception))

    def test_a_pattern(self):
        cases = [
            ("ci/**", "ci/a", True),
            ("ci/**", "ci/a/b\nc", True),
            ("ci/**", "xci/a", False),
            ("ci/**", "ci", False),
            ("**/.gitattributes", ".gitattributes", True),
            ("**/.gitattributes", "a/b/.gitattributes", True),
            ("**/.gitattributes", "a/x.gitattributes", False),
            ("a/*.py", "a/b.py", True),
            ("a/*.py", "a/b/c.py", False),
            ("a?c", "abc", True),
            ("a?c", "a/c", False),
            ("a.c", "abc", False),
        ]
        for pattern, path, wanted in cases:
            with self.subTest(pattern, path=path):
                self.assertEqual(wanted, settings.matches(path, ["other", pattern]))


class DraftTests(unittest.TestCase):
    """The draft workflow and the settings a person copies."""

    def setUp(self) -> None:
        self.text = (FOLDER / "main-check.yml").read_text(encoding="utf-8")
        jobs = self.text.partition("\njobs:\n")[2]
        self.jobs = dict(re.findall(r"(?ms)^  ([\w-]+):\n(.*?)(?=^  [\w-]+:\n|\Z)", jobs))

    def test_the_settings_name_what_the_card_lists(self):
        own = settings.load(FOLDER / "config.toml")
        listed = (card.ROOT / "work" / "364" / "card.md").read_text(encoding="utf-8")
        line = next(x for x in listed.splitlines() if x.startswith("- `defining` at first"))
        defining = line.partition("`judge`")[0]
        names = {*re.findall(r"`([^`]+)`", defining)} - {"defining"}
        names -= {".semgrepignore", ".gitattributes"}
        self.assertLessEqual(names | {"**/.semgrepignore", "**/.gitattributes"}, {*own.defining})
        # Other names for the same tools' settings, which would otherwise pass as a new file.
        others = ".mise.toml mise.local.toml .mise.local.toml mise/config.toml .config/mise.toml"
        others += " .tool-versions .python-version .coveragerc .ruff.toml tests/ruff.toml"
        for path in (*others.split(), "tests/pyproject.toml", "zizmor.yml", ".lycheeignore"):
            self.assertTrue(settings.matches(path, own.defining), path)
        self.assertEqual(
            (["src/clerk_of_works/**"], ["tests/**", "evals/**"]), (own.judge, own.tests)
        )
        self.assertEqual(("main-check", "main"), (own.check, own.branch))

    def test_what_the_readme_says_to_add_reads_the_cards_of_this_repository(self):
        text = (FOLDER / "README.md").read_text(encoding="utf-8")
        found = re.findall(r"(?ms)^   ```toml\n(.*?)^   ```$", text)
        self.assertEqual(1, len(found), "the README has one block of settings to add")
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "config.toml"
            file.write_text(card.SETTINGS + re.sub(r"(?m)^   ", "", found[0]), encoding="utf-8")
            own = settings.load(file).cards
        path = own.card.replace("{issue}", "398")
        self.assertEqual("work/398/card.md", path)
        self.assertTrue(settings.matches("tests/test_card_398.py", [own.own[1].format(issue=398)]))
        entries = cards.listed((card.ROOT / path).read_text(encoding="utf-8"), own.block)
        self.assertIn("tools/main_check/cards.py", entries)

    def test_mains_clerk_judges_in_the_changes_folder_and_nothing_else_runs_there(self):
        clerk = '"$GITHUB_WORKSPACE/.venv/bin/clerk"'
        path = 'PATH="$GITHUB_WORKSPACE/.venv/bin:$PATH"'
        scripts = self.jobs["main-clerk"].split('cd "$RUNNER_TEMP/change"\n')[1:]
        ran = [[x.strip() for x in script.splitlines()[:2]] for script in scripts]
        wanted = [[path, f'{clerk} {what} --base "$GITHUB_SHA"'] for what in ("check", "scan")]
        self.assertEqual(wanted, ran)
        self.assertIn('CI: "true"', self.jobs["main-clerk"])

    def test_the_jobs_that_hold_the_change_can_only_read(self):
        for name in ("main-clerk", "main-tests"):
            with self.subTest(name):
                job = self.jobs[name]
                self.assertIn("    permissions:\n      contents: read\n    ", job)
                self.assertNotRegex(job, "secrets|environment:|github.token|id-token")
                self.assertIn("persist-credentials: false", job)

    def test_every_job_that_uses_the_commit_checks_its_form_first(self):
        for name, job in self.jobs.items():
            with self.subTest(name):
                check = job.index('[[ "$COMMIT" =~ ^[0-9a-f]{40}$ ]] || {')
                self.assertLess(check, job.index('git fetch --no-tags origin "$COMMIT"'))

    def test_the_second_look_skips_the_other_jobs(self):
        full = (
            "github.event_name == 'workflow_dispatch' || (github.event.workflow_run.name == 'ci' "
            "&& github.event.workflow_run.event == 'pull_request')"
        )
        for name in ("main-clerk", "main-tests"):
            self.assertIn(f"    if: {full}\n", self.jobs[name])
        review = (
            "(github.event.workflow_run.name == 'loop-guard' && "
            "github.event.workflow_run.event == 'pull_request_review')"
        )
        self.assertIn(f"    if: always() && ({full} || {review})\n", self.jobs["say"])
        self.assertIn("    needs: [main-clerk, main-tests]\n", self.jobs["say"])


if __name__ == "__main__":
    unittest.main()
