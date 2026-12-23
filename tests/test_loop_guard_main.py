"""Unit tests for how the loop guard follows main (issue #341): history.py, and what rules.py and
guard.py do with it. The card's own tests (test_card_341.py) judge the guard from outside."""

import http.client
import io
import json
import re
import unittest
import urllib.error
from contextlib import redirect_stdout
from dataclasses import replace
from unittest import mock

from tools.loop_guard import cli, guard, rules
from tools.loop_guard.history import History, Unreadable

from tests.test_loop_guard_github import BOT, FOLDER, FakeGitHub, comment, http_error, review
from tests.test_loop_guard_rules import (
    AGENT,
    COMMENTS,
    CONFIG,
    HEAD,
    NOW,
    REPO,
    report_body,
    review_body,
)

OLD, NEW, NEWER = "1" * 40, "2" * 40, "3" * 40  # main, oldest first
WORK, MERGED, FIXED = HEAD, "b" * 40, "c" * 40  # reviewed; with NEW brought in; and a fix
SIDE = "d" * 40  # another branch from OLD
PARENTS = {
    OLD: [],
    NEW: [OLD],
    NEWER: [NEW],
    WORK: [OLD],
    MERGED: [WORK, NEW],
    FIXED: [MERGED],
    SIDE: [OLD],
}
BASE = {"kept": "0", "ours": "0", "mains": "0"}
FILES = {
    OLD: BASE,
    NEW: BASE | {"mains": "2"},
    WORK: BASE | {"ours": "a"},
    MERGED: {"kept": "0", "ours": "a", "mains": "2"},
}


class World:
    """Answers reads about commits from PARENTS and a set of files, and counts them."""

    def __init__(self, main=NEW, files=FILES, broken=()):
        self.main, self.files, self.broken, self.asked = main, files, broken, []

    def holds(self, commit):
        return {commit}.union(*map(self.holds, PARENTS[commit]))

    def get(self, path):
        self.asked.append(path)
        if any(part in path for part in self.broken):
            raise Unreadable("broken")
        if path == "git/ref/heads/main":
            return {"object": {"sha": self.main}}
        if match := re.fullmatch(r"compare/(\w+)\.\.\.(\w+)\?per_page=1", path):
            both = self.holds(match[1]) & self.holds(match[2])
            return {"merge_base_commit": {"sha": max(both, key=lambda one: len(self.holds(one)))}}
        commit = re.fullmatch(r"git/trees/(\w+)\?recursive=1", path)[1]
        tree = [
            {"path": name, "mode": "100644", "type": "blob", "sha": text}
            for name, text in self.files[commit].items()
        ]
        tree.append({"path": "folder", "mode": "040000", "type": "tree", "sha": commit})
        return {"tree": tree, "truncated": False}

    def history(self, clashes=None):
        return History(self.get, clashes=lambda: clashes)


class HistoryTests(unittest.TestCase):
    def test_which_main_a_commit_holds(self):
        history = World(NEWER).history()
        self.assertEqual(history.newest(), NEWER)
        self.assertEqual(history.main_held_by(MERGED), NEW)
        self.assertTrue(history.holds(MERGED, WORK))
        self.assertFalse(history.holds(WORK, MERGED))

    def test_each_answer_is_asked_for_once(self):
        world = World()
        history = world.history()
        for _ in range(2):
            history.main_held_by(WORK)
        self.assertEqual(world.asked, ["git/ref/heads/main", f"compare/{NEW}...{WORK}?per_page=1"])

    def test_a_read_that_failed_is_not_tried_again(self):
        world = World(broken=["git/ref"])
        history = world.history()
        for _ in range(2):
            with self.assertRaises(Unreadable):
                history.main_held_by(WORK)
        self.assertEqual(world.asked, ["git/ref/heads/main"])

    def test_a_main_that_the_caller_read_is_not_read_again(self):
        world = World()
        self.assertEqual(History(world.get, newest=OLD).newest(), OLD)
        self.assertEqual(world.asked, [])

    def test_a_branch_name_is_quoted(self):
        asked = []
        history = History(lambda path: asked.append(path) or {"object": {"sha": NEW}}, "a b?c/d")
        history.newest()
        self.assertEqual(asked, ["git/ref/heads/a%20b%3Fc/d"])

    def test_an_id_that_is_not_one_is_never_part_of_an_address(self):
        world = World()
        for wrong in ("", "main", "../../user", WORK + "0", WORK[:6], WORK.upper()):
            for pair in ((wrong, WORK), (WORK, wrong)):
                with self.subTest(pair), self.assertRaises(Unreadable):
                    world.history().merge_base(*pair)
        self.assertEqual(world.asked, [])

    def test_an_answer_of_another_shape_is_unreadable(self):
        for answer in (None, [], {}, {"object": None}, {"object": {"sha": 1}}, {"object": {}}):
            with self.subTest(answer), self.assertRaises(Unreadable):
                History(lambda _, answer=answer: answer).newest()
        for sha in (NEW[:7], "main", NEW + "0"):
            with self.subTest(sha), self.assertRaises(Unreadable):
                History(lambda _, sha=sha: {"object": {"sha": sha}}).newest()

    def test_main_came_in_between(self):
        for before, after, came in (
            (WORK, MERGED, True),
            (WORK, FIXED, True),
            (WORK, SIDE, False),
            (MERGED, FIXED, False),
            (MERGED, WORK, False),  # it went back to an older one
        ):
            with self.subTest(before=before, after=after):
                history = World(NEWER).history()
                self.assertIs(history.main_came_in_between(before, after), came)
        broken = World(broken=["compare"]).history()
        self.assertIs(broken.main_came_in_between(WORK, MERGED), False)


class OnlyMainTests(unittest.TestCase):
    def added(self, main=NEW, head=MERGED, **files):
        named = {"old": OLD, "new": NEW, "work": WORK, "merged": MERGED}
        changed = {named[name]: FILES[named[name]] | more for name, more in files.items()}
        return World(main, FILES | changed).history().only_main_was_added(WORK, head)

    def test_a_clean_merge(self):
        self.assertTrue(self.added())

    def test_a_file_that_differs_from_a_clean_merge(self):
        for path in ("kept", "ours", "mains", "more"):
            with self.subTest(path):
                self.assertFalse(self.added(merged={path: "other"}))

    def test_a_file_changed_on_both_sides(self):
        for result in ("0", "a", "2", "both"):
            with self.subTest(result):
                self.assertFalse(self.added(new={"ours": "2"}, merged={"ours": result}))
        self.assertFalse(self.added(new={"ours": "a"}))  # alike

    def test_only_task_notes_may_differ(self):
        for path, may in ((".clerk/state/1/a.md", True), (".clerk/state", False)):
            with self.subTest(path):
                self.assertIs(self.added(merged={path: "other"}), may)

    def test_it_applies_only_when_main_was_brought_in(self):
        self.assertFalse(self.added(main=OLD))
        self.assertFalse(self.added(main=NEWER))
        self.assertFalse(self.added(head=SIDE))

    def test_the_head_must_hold_the_reviewed_commit_whatever_its_files(self):
        with mock.patch.dict(PARENTS, {SIDE: [NEW]}):
            world = World(files=FILES | {SIDE: FILES[MERGED]})
            self.assertFalse(world.history().only_main_was_added(WORK, SIDE))

    def test_task_notes_alone_when_main_has_not_moved(self):
        noted = FILES[WORK] | {".clerk/state/1/a.md": "more"}
        with mock.patch.dict(PARENTS, {SIDE: [WORK]}):
            world = World(OLD, FILES | {SIDE: noted})
            self.assertFalse(world.history().only_main_was_added(WORK, SIDE))

    def test_a_file_whose_mode_alone_differs(self):
        world = World()

        def get(path):
            answer = world.get(path)
            if f"trees/{MERGED}" in path:
                answer["tree"][0]["mode"] = "100755"
            return answer

        self.assertFalse(History(get).only_main_was_added(WORK, MERGED))

    def test_a_list_of_files_that_is_not_whole(self):
        world = World()
        for change in ({"truncated": True}, {"truncated": None}, {"tree": None}, {"tree": [{}]}):
            with self.subTest(change):

                def get(path, change=change):
                    return world.get(path) | (change if MERGED in path and "tree" in path else {})

                self.assertFalse(History(get).only_main_was_added(WORK, MERGED))

    def test_a_list_without_the_word_truncated(self):
        def get(path):
            answer = World().get(path)
            answer.pop("truncated", None)
            return answer

        self.assertFalse(History(get).only_main_was_added(WORK, MERGED))

    def test_files_that_cannot_be_read_are_not_a_clean_merge(self):
        for commit in (OLD, NEW, WORK, MERGED):
            with self.subTest(commit):
                history = World(broken=[f"trees/{commit}"]).history()
                self.assertFalse(history.only_main_was_added(WORK, MERGED))


def loop(commit=WORK, named=OLD, hour=10, verdict="ready", blocking="0", state="COMMENTED"):
    body = review_body(verdict, blocking, head_reviewed=commit, main_reviewed=named)
    return rules.Entry(AGENT, NOW.replace(hour=hour), body, commit, state=state)


def asked(commit, hour=9):
    return rules.Entry("RyxnThompson", NOW.replace(hour=hour), "", commit, "CHANGES_REQUESTED")


class RuleTests(unittest.TestCase):
    def decide(self, *reviews, head=WORK, world=None, clashes=False, **fields):
        pull = rules.Pull(500, AGENT, NOW, head, report_body(), reviews, (), ci_green=True)
        pull, history = replace(pull, **fields), (world or World()).history(clashes)
        decision = rules.decide(pull, CONFIG, REPO, COMMENTS.get, history)
        self.assertIs(rules.is_ready(pull, CONFIG, history), "loop:ready" in decision.labels)
        return decision

    def assert_off(self, decision, *notes, waits=""):
        self.assertNotIn("loop:ready", decision.labels)
        self.assertEqual((decision.notes, decision.waits_for), (notes, waits))

    def test_ready_when_main_has_not_moved(self):
        decision = self.decide(loop(), world=World(OLD))
        self.assertEqual((decision.labels, decision.waits_for), ({"loop:ready"}, ""))
        self.assertEqual(decision.cleared, rules.render(rules.CLEARED))

    def test_main_moved_says_what_is_known_of_a_clash(self):
        for clashes, word in ((True, "yes"), (False, "no"), (None, "unknown")):
            with self.subTest(word):
                note = rules.MAIN_MOVED.format(clashes=word)
                self.assertIn(f"clashes: {word}.", note)
                self.assert_off(self.decide(loop(), clashes=clashes), note)

    def test_a_clash_is_only_asked_about_when_main_moved(self):
        history = World(OLD).history()
        history.clashes = mock.Mock()
        pull = rules.Pull(500, AGENT, NOW, WORK, report_body(), (loop(),), (), ci_green=True)
        rules.decide(pull, CONFIG, REPO, COMMENTS.get, history)
        history.clashes.assert_not_called()

    def test_main_that_cannot_be_read(self):
        for broken in (["git/ref"], ["compare"]):
            self.assert_off(self.decide(loop(), world=World(broken=broken)), rules.MAIN_UNREADABLE)

    def test_moved_is_still_said_when_the_reviews_own_main_cannot_be_read(self):
        world = World(NEWER, broken=[f"compare/{NEWER}...{WORK}"])
        moved = rules.MAIN_MOVED.format(clashes="no")
        self.assert_off(self.decide(loop(), head=MERGED, world=world), moved)

    def test_a_named_main_that_does_not_fit(self):
        for named in (NEW, OLD[:7], "", "main"):
            with self.subTest(named):
                decision = self.decide(loop(named=named), world=World(OLD))
                waits = rules.WAITS_FOR_REVIEW
                self.assert_off(decision, rules.MAIN_NOT_NAMED, waits=waits)
                self.assertIn(waits, decision.comment)

    def test_main_brought_in(self):
        self.assertEqual(self.decide(loop(), head=MERGED).labels, {"loop:ready"})
        waiting = self.decide(loop(), head=MERGED, ci_green=False)
        self.assert_off(waiting, waits=rules.WAITS_FOR_CHECKS)
        self.assertEqual(waiting.comment, "")
        self.assertTrue(waiting.cleared.count(rules.WAITS_FOR_CHECKS))
        self.assert_off(self.decide(loop(), head=FIXED, world=World(files=FILES | {FIXED: {}})),
                        waits=rules.WAITS_FOR_REVIEW)  # fmt: skip

    def test_the_owner_asked_on_a_commit_that_already_held_the_reviewed_one(self):
        review_waits = rules.WAITS_FOR_REVIEW
        self.assert_off(self.decide(asked(MERGED), loop(), head=MERGED), waits=review_waits)
        self.assertEqual(self.decide(asked(SIDE), loop(), head=MERGED).labels, {"loop:ready"})
        self.assert_off(self.decide(asked(""), loop(), head=MERGED), rules.MAIN_UNREADABLE)

    def test_one_that_was_not_ready_hears_nothing_and_nothing_is_read(self):
        for reviews in ((), (loop(verdict="changes", blocking="1"),), (loop(state="DISMISSED"),)):
            world = World()
            decision = self.decide(*reviews, world=world)
            self.assert_off(decision, waits=rules.WAITS_FOR_REVIEW)
            self.assertEqual((decision.comment, world.asked), ("", []))

    def test_a_stuck_loop_hears_that_main_moved_and_stays_stuck(self):
        changes = [loop(hour=hour, verdict="changes", blocking="1") for hour in (9, 10)]
        decision = self.decide(*changes, loop(hour=11))
        self.assertEqual(decision.labels, {"loop:round-2", "loop:not-converging"})
        self.assertEqual(decision.notes, (rules.MAIN_MOVED.format(clashes="no"),))
        self.assertIn(rules.NEEDS_PERSON, decision.comment)
        stuck = self.decide(*changes, loop(hour=11), world=World(OLD))
        self.assertEqual((stuck.notes, stuck.waits_for), ((), ""))

    def test_a_fault_after_main_was_brought_in_is_a_fix_round(self):
        fault = loop(MERGED, NEW, 11, "changes", "1")
        for before, stuck in (
            (loop(), False),
            (loop(state="DISMISSED"), True),
            (loop(verdict="changes", blocking="1"), True),
        ):
            labels = self.decide(before, fault, head=MERGED).labels
            self.assertEqual("loop:not-converging" in labels, stuck)
        labels = self.decide(loop(), loop(SIDE, OLD, 11, "changes", "1"), head=SIDE).labels
        self.assertIn("loop:not-converging", labels)


class PlatformTests(unittest.TestCase):
    """guard.py: the reads about main, and the comment."""

    def setUp(self):
        self.sleep = mock.patch.object(guard.time, "sleep").start()
        self.addCleanup(mock.patch.stopall)

    def answers(self, *answers):
        github = guard.GitHub(REPO, "")
        github.call = mock.Mock(side_effect=answers)
        return github

    def test_a_failed_read_is_tried_again(self):
        broken = http_error(502)
        failures = (broken, TimeoutError(), http.client.IncompleteRead(b""), ValueError())
        for failure in failures:
            with self.subTest(failure):
                self.assertEqual(self.answers(failure, failure, {"a": 1}).get("x"), {"a": 1})
                github = self.answers(*[failure] * 3, {"a": 1})
                with self.assertRaises(Unreadable):
                    github.get("x")
                self.assertEqual(github.call.mock_calls, [mock.call("GET", "x")] * 3)
        self.assertTrue(broken.closed)
        self.assertEqual(self.sleep.call_count, 4 * len(failures))

    def test_a_merge_that_is_not_worked_out_is_asked_again(self):
        unknown = {"mergeable": None}
        for answers, clashes in (
            ([{"mergeable": True}], False),
            ([{"mergeable": False}], True),
            ([unknown] * 4 + [{"mergeable": False}], True),
            ([unknown] * 5 + [{"mergeable": True}], None),
            ([{}] * 5, None),
            ([None], None),
            ([[]], None),
            (["odd"], None),
            ([urllib.error.URLError("no")] * 3, None),
        ):
            with self.subTest(answers):
                self.assertIs(self.answers(*answers).clashes(5), clashes)
        self.sleep.reset_mock()
        self.answers(*[unknown] * 5).clashes(5)
        self.assertEqual(self.sleep.call_count, 4)

    def test_only_a_comment_that_is_there_says_what_it_waits_for(self):
        ready = review(review_body("ready", "0"))
        github = FakeGitHub([ready], checks=[])
        guard.run(github, 500, CONFIG, False)
        self.assertEqual(github.writes, [])
        github = FakeGitHub([ready], [comment(7, rules.render("old"), BOT)], checks=[])
        guard.run(github, 500, CONFIG, False)
        text = rules.render(f"{rules.CLEARED} {rules.WAITS_FOR_CHECKS}")
        self.assertEqual(github.writes, [("PATCH", "issues/comments/7", {"body": text})])

    def test_the_open_pull_requests_into_the_default_branch(self):
        def pull(number, ref):
            return {"number": number, "base": {"ref": ref, "repo": {"default_branch": "main"}}}

        github = FakeGitHub()
        github.answers["pulls"] = [pull(7, "main"), pull(8, "other"), pull(9, "main")]
        with (
            mock.patch.dict("os.environ", {"GITHUB_REPOSITORY": REPO}, clear=True),
            mock.patch.object(guard, "GitHub", return_value=github),
            redirect_stdout(io.StringIO()) as printed,
        ):
            self.assertEqual(cli.main(["--open"]), 0)
        self.assertEqual((json.loads(printed.getvalue()), github.writes), ([7, 9], []))


class SecondDraftTests(unittest.TestCase):
    """The draft that runs the guard on every open pull request when main moves."""

    text = (FOLDER / "loop-guard-main.yml").read_text(encoding="utf-8")
    first = (FOLDER / "loop-guard.yml").read_text(encoding="utf-8")

    def test_header_says_where_to_copy_it(self):
        self.assertIn("copy to `.github/workflows/loop-guard-main.yml`", self.text.splitlines()[0])

    def test_it_starts_when_main_moves_and_only_then(self):
        found = re.search(r"\non:\n(.*?)\n\n", self.text, re.DOTALL)
        self.assertEqual(found[1], "  push:\n    branches: [main]")

    def test_one_run_at_a_time_with_the_first_workflow(self):
        group = r"group: loop-guard-\$\{\{ (.+) \}\}\n +cancel-in-progress: false\n"
        self.assertEqual(re.findall(group, self.first), ["github.event.pull_request.number"])
        self.assertEqual(re.findall(group, self.text), ["matrix.pull"])
        self.assertIn("fail-fast: false", self.text)

    def test_its_permissions_are_the_first_ones(self):
        self.assertIn("\npermissions: {}\n", self.text)
        granted = [re.findall(r"^ +([a-z-]+: (?:read|write))\b", text, re.MULTILINE)
                   for text in (self.first, self.text)]  # fmt: skip
        self.assertEqual(granted[1], ["pull-requests: read", "contents: read", *granted[0]])

    def test_it_runs_the_default_branch_and_no_event_value_in_a_script(self):
        refs = re.findall(r"^\s+ref: (.+)$", self.text, re.MULTILINE)
        self.assertEqual(refs, ["${{ github.event.repository.default_branch }}"] * 2)
        self.assertEqual(self.text.count("persist-credentials: false"), 2)
        scripts = re.findall(r"run: (?:\|\n)?((?:.+\n?)+)", self.text)
        self.assertEqual(len(scripts), 2)
        self.assertNotIn("${{", "".join(scripts))


if __name__ == "__main__":
    unittest.main()
