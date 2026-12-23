"""Tests for what the card of #347 leaves to the build (tools/loop/story.py).

They use the recorded stories and the forgeries of tests/test_card_347.py, but run the command in
this process, so that a world may hold more than one pull request of an issue."""

import copy
import dataclasses
import io
import json
import re
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qsl, unquote

from tools.loop import story, wait

from tests import test_card_347 as card
from tests.test_card_347 import (
    AGENT,
    ASKED,
    BUILD,
    CARD,
    CARD_FILE,
    CARD_MERGE,
    CHANGE_MERGE,
    EDITS,
    FINAL,
    LATER,
    MERGE,
    OWNER,
    RELEASE,
    REPO,
    WEB,
    World,
)
from tests.test_loop_guard_rules import CONFIG, review_body

SECOND = "2026-12-22T21:00:00Z"
FIRST_CARD = (
    f"yes, {OWNER} merged PR #338 at 2026-12-22 19:52:09 as {CARD_MERGE[:7]}, {WEB}/pull/338"
)
EARLY = "before 2026-12-21 22:19:00, when agents used that account too"
SETTING = "the one trusted account that agents do not use, in tools/loop_guard/config.toml"
NOTHING_READ = [f"{label}: not read" for label in (ASKED, BUILD, CARD, MERGE, RELEASE, EDITS)]


class GitHub(card.GitHub):
    """The card's stand-in, with every pull request that a test adds."""

    def _pulls(self):
        answers = self.world["answers"].items()
        return [found for path, found in answers if re.fullmatch(r"pulls/\d+", path)]


class Told:
    def __init__(self, code, out):
        self.code, self.lines = code, out.splitlines()
        self.answers = dict(line.split(": ", 1) for line in self.lines[1:7])
        self.failed = [line for line in self.lines if line.startswith("Could not read: ")]
        self.events = [line for line in self.lines if re.match(r"\d{4}-\d\d-\d\d ", line)]

    def said(self, *words):
        return [line for line in self.events if all(word in line for word in words)]


def tell(world, issue=None, config=CONFIG, failing=(), status=502):
    """Run the command in this process. `failing` holds the reads that fail."""

    def run(command, **options):
        if command[:2] != ["gh", "api"] or len(command) != 3:
            raise AssertionError(f"not a plain read: {command}")
        path, _, text = command[2].removeprefix(f"repos/{REPO}").lstrip("/").partition("?")
        query = dict(parse_qsl(text))
        try:
            if path in failing:
                raise card.NoAnswer(status)
            found = GitHub(world.data).answer(unquote(path), query)
        except card.NoAnswer as error:
            said = f"gh: secret text (HTTP {error.status})".encode()
            return subprocess.CompletedProcess(command, 1, b"", said)
        if isinstance(found, list):
            page, size = int(query["page"]), int(query["per_page"])
            found = found[(page - 1) * size : page * size]
        return subprocess.CompletedProcess(command, 0, json.dumps(found).encode(), b"")

    return run_with(run, issue or world.issue, config)


def run_with(run, issue, config=CONFIG):
    output = io.StringIO()
    with (
        mock.patch.object(wait.subprocess, "run", run),
        mock.patch.object(story.rules, "load_config", lambda text: config),
        redirect_stdout(output),
    ):
        code = story.main([str(issue)])
    return Told(code, output.getvalue())


def second_card(login, at=SECOND, text="# Card for #335, second version\n"):
    """Another pull request, #360, puts a new version of #335's card on main."""
    world = World(335)
    answers = world.answers
    for path in [path for path in answers if re.match(r"(pulls|issues)/338\b", path)]:
        answers[path.replace("338", "360")] = copy.deepcopy(answers[path])
    answers["pulls/360"].update(
        number=360, html_url=f"{WEB}/pull/360", merged_at=at, merge_commit_sha=LATER
    )
    answers["pulls/360"]["merged_by"] = {"login": login}
    world.commit().card(text)
    return world


class SecondVersionTests(unittest.TestCase):
    """Decision 2 (a): the newest version that the owner merged is the approved one."""

    def test_the_owner_merges_a_second_version(self):
        told = tell(second_card(OWNER))
        self.assertEqual(
            told.answers[BUILD],
            f"yes, {OWNER} merged PR #360 at 2026-12-22 21:00:00 as ddddddd, {WEB}/pull/360; "
            f"{OWNER} merged PR #338 at 2026-12-22 19:52:09 as 54fd487",
        )
        self.assertEqual(told.answers[CARD], "as approved")
        self.assertEqual((told.code, told.failed), (0, []))

    def test_another_account_merges_a_second_version(self):
        told = tell(second_card(AGENT))
        self.assertEqual(
            told.answers[BUILD],
            f"{FIRST_CARD}; {AGENT} merged PR #360 at 2026-12-22 21:00:00 as ddddddd, "
            "which is not approval",
        )
        self.assertEqual(told.answers[CARD], "changed")

    def test_a_card_that_left_main_is_changed(self):
        self.assertEqual(tell(World(335).commit().card(None)).answers[CARD],
                         "changed, it is no longer there")  # fmt: skip


class OwnerTests(unittest.TestCase):
    """N1: the owner is a setting, and there must be exactly one."""

    def test_no_owner_or_two_gives_no_yes(self):
        released = World(342).released("v0.9.0", CHANGE_MERGE, "2026-12-23T10:00:00Z")
        settings = ([AGENT], "none is"), ([OWNER, "other", AGENT], "more than one is")
        for accounts, count in settings:
            config = dataclasses.replace(CONFIG, trusted_authors=accounts)
            for world, unread in ((World(335), (BUILD, CARD)), (released, (MERGE, RELEASE))):
                with self.subTest(count=count, issue=world.issue):
                    told = tell(world, config=config)
                    self.assertEqual(told.code, wait.COULD_NOT_READ)
                    self.assertEqual(told.failed, [f"Could not read: {SETTING} ({count} set)"])
                    for label in (ASKED, BUILD, CARD, MERGE, RELEASE):
                        state = "not read" if label in unread else "missing"
                        self.assertEqual(told.answers[label], state, label)

    def test_the_setting_decides_and_no_name_is_in_the_code(self):
        config = dataclasses.replace(CONFIG, trusted_authors=["other", AGENT])
        told = tell(World(335), config=config)
        self.assertTrue(told.answers[BUILD].startswith(f"missing; {OWNER} merged PR #338"))
        self.assertEqual(told.answers[CARD], "not approved")
        self.assertTrue(
            tell(World(335).merged_by("other"), config=config)
            .answers[BUILD]
            .startswith("yes, other merged PR #338")
        )
        self.assertNotIn(OWNER, Path(story.__file__).read_text(encoding="utf-8"))


class NotApprovalTests(unittest.TestCase):
    def test_a_merge_into_another_branch(self):
        world = World(335)
        world.pull["base"]["ref"] = "release"
        told = tell(world)
        self.assertEqual((told.answers[BUILD], told.answers[CARD]), ("missing", "not approved"))
        self.assertEqual(len(told.said("19:52:09", f"{OWNER} merged PR #338 into release")), 1)
        world = World(342)
        world.pull["base"]["ref"] = "release"
        self.assertEqual(tell(world).answers[MERGE], "missing")

    def test_a_pull_request_of_another_repository(self):
        """It says `Closes #335` and has the number of one here that the owner did merge."""
        world = World(335)
        world.pull["body"] = "Closes #335"
        world.answers["pulls/338/files"][-1]["filename"] = "a.md"  # no card: it would be the change
        world.data["contents"] = {}
        self.assertTrue(tell(world).answers[MERGE].startswith("yes, "))
        for one in world._mentions():
            one["html_url"] = "https://github.com/someone/else/pull/338"
        told = tell(world)
        self.assertEqual(told.answers[MERGE], "missing")
        self.assertEqual(len(told.said("named #335 in PR #338 of another repository")), 1)
        self.assertEqual(told.said("merged"), [])

    def test_words_that_do_not_close_the_issue(self):
        hidden = [
            "<!--\nCloses #342\n-->",
            "```\nCloses #342\n```",
            "~~~text\nCloses #342",
            "> Closes #342",
            "It Closes #342",
            "Closes #3420",
            "Closes other/one#342",
            None,
        ]
        for body in hidden:
            with self.subTest(body=body):
                world = World(342)
                world.pull["body"] = body
                self.assertEqual(tell(world).answers[MERGE], "missing")

    def test_words_that_do(self):
        for body in ("Fixes #342", "Text\r\nResolves #342.\r\n", "```\nx\n```\nCloses #342",
                     "<!-- a note -->\nCloses #342"):  # fmt: skip
            with self.subTest(body=body):
                world = World(342)
                world.pull["body"] = body
                self.assertIn("yes, ", tell(world).answers[MERGE])

    def test_a_card_that_says_closes_is_not_the_change(self):
        world = World(335)
        world.pull["body"] = "Closes #335"
        told = tell(world.released("v0.9.0", CARD_MERGE, "2026-12-23T10:00:00Z"))
        self.assertEqual(
            told.answers[MERGE], "missing; PR #338 says Closes #335, but it holds the card"
        )
        self.assertEqual(told.answers[RELEASE], "missing")

    def test_closing_words_first_seen_in_the_second_of_the_merge(self):
        world = World(342)
        for event in world.timeline:
            if event.get("source", {}).get("issue", {}).get("number") == 345:
                event["created_at"] = world.pull["merged_at"]
        self.assertEqual(
            tell(world).answers[MERGE],
            "missing; PR #345 says Closes #342, but the issue shows that only after the merge",
        )


class CouldNotReadTests(unittest.TestCase):
    def assert_nothing_read(self, told, issue, why):
        self.assertEqual(told.code, wait.COULD_NOT_READ)
        self.assertEqual(
            told.lines,
            [f"#{issue} not read", *NOTHING_READ, f"Could not read: issue #{issue} ({why})"],
        )

    def test_gh_is_not_on_the_path(self):
        run = mock.Mock(side_effect=FileNotFoundError)
        self.assert_nothing_read(run_with(run, 335), 335, "gh is not installed")

    def test_a_number_that_does_not_exist(self):
        told = tell(World(335), issue=99999)
        self.assert_nothing_read(told, 99999, "HTTP 404: it does not exist, or may not be read")

    def test_a_number_that_is_a_pull_request(self):
        told = tell(World(335), issue=338)
        self.assert_nothing_read(told, 338, "it is a pull request, not an issue")

    def test_an_issue_that_moved_to_another_number(self):
        world = World(335)
        world.story["html_url"] = f"{WEB}/issues/9"
        self.assert_nothing_read(tell(world), 335, "GitHub answered with another record")

    def test_one_failed_read_changes_only_the_answers_that_depend_on_it(self):
        built = World(335), {
            "issues/335/comments": (),
            "issues/335/timeline": (MERGE, RELEASE),
            "": (BUILD, CARD),  # the repository's own record, which names the default branch
            "commits": (BUILD, CARD),
            f"commits/{CARD_MERGE}/pulls": (BUILD, CARD),
            "pulls/338": (BUILD, CARD, MERGE, RELEASE),
            "pulls/338/files": (BUILD, CARD),
            "pulls/338/reviews": (),
            "pulls/338/comments": (),
            "issues/338/comments": (),
            f"contents/{CARD_FILE}": (CARD,),
        }  # fmt: skip
        world = World(342).released("v0.9.0", CHANGE_MERGE, "2026-12-23T10:00:00Z")
        released = (
            world,
            {
                "releases": (RELEASE,),
                f"compare/{CHANGE_MERGE}...refs/tags/v0.9.0": (RELEASE,),
                "pulls/345/files": (MERGE, RELEASE),
            },
        )
        for world, reads in (built, released):
            good = tell(world).answers
            for read, unread in reads.items():
                with self.subTest(read):
                    told = tell(world, failing=(read,))
                    self.assertEqual(told.answers, good | dict.fromkeys(unread, "not read"))
                    self.assertEqual((told.code, bool(told.failed)), (wait.COULD_NOT_READ, True))
                    self.assertNotIn("secret text", "\n".join(told.lines))

    def test_a_list_that_is_refused_is_not_an_absent_one(self):
        told = tell(World(335), failing=("issues/335/comments",), status=404)
        self.assertEqual(told.failed, ["Could not read: the comments on #335 (HTTP 404)"])

    def test_a_list_of_files_that_github_cut(self):
        world = World(335)
        world.pull["changed_files"] = 4
        told = tell(world)
        self.assertEqual((told.answers[BUILD], told.answers[CARD]), ("not read", "not read"))
        self.assertEqual(
            told.failed,
            ["Could not read: the files of PR #338 (GitHub gave only part of the list)"],
        )

    def test_a_record_of_an_unexpected_shape(self):
        world = World(335)
        del world.pull["merged_by"]
        told = tell(world)
        self.assertEqual((told.answers[BUILD], told.answers[CARD]), ("not read", "not read"))
        self.assertEqual(told.code, wait.COULD_NOT_READ)

    def test_a_comparison_with_no_answer(self):
        world = World(342).released("v0.9.0", CHANGE_MERGE, "2026-12-23T10:00:00Z")
        with mock.patch.object(GitHub, "_compare", lambda *ignored: {"status": "odd"}):
            self.assertEqual(tell(world).answers[RELEASE], "not read")


class EventTests(unittest.TestCase):
    def test_inline_review_comments_are_in_the_story(self):
        told = tell(World(335))
        lines = told.said("commented on a line of PR #338")
        links = {one["html_url"] for one in World(335).answers["pulls/338/comments"]}
        self.assertEqual((len(lines), len(links)), (12, 12))
        self.assertEqual({line.rpartition(", ")[2] for line in lines}, links)
        self.assertEqual(len(told.said("commented on PR #338")), 7)

    def test_a_card_that_nobody_linked_to_the_issue_is_found(self):
        world = World(335)
        world.timeline[:] = [one for one in world.timeline if "source" not in one]
        told = tell(world)
        self.assertEqual(told.answers[BUILD], FIRST_CARD)
        self.assertEqual(len(told.said(f"{AGENT} opened PR #338")), 1)

    def test_a_pull_request_closed_without_a_merge(self):
        world = World(335).unmerged()
        world.pull.update(state="closed", closed_at=SECOND)
        world.answers["issues/338"]["closed_by"] = {"login": OWNER}
        told = tell(world)
        self.assertEqual(len(told.said(f"21:00:00 {OWNER} closed PR #338 without merging it")), 1)
        self.assertEqual(told.answers[BUILD], "missing")

    def review_line(self, **changes):
        world = World(335)
        world.reviews[:] = [world.reviews[-2] | changes]
        lines = tell(world).said("reviewed PR #338")
        return [line.split("PR #338", 1)[1].rpartition(", ")[0] for line in lines]

    def test_what_a_review_says(self):
        def ready(commit):
            return review_body("ready", "0", head_reviewed=commit)

        old = "b" * 40
        two = f"{ready(FINAL)}\n{ready(FINAL)}"
        for name, changes, said in (
            ("ready", {"body": ready(FINAL)}, ", says ready, names cf7835a"),
            ("its text names an older commit", {"body": ready(old)},
             ", says ready, names cf7835a, but its text names bbbbbbb, an older commit"),
            ("its text names none", {"body": ready("\x1b[2K")},
             ", says ready, names cf7835a, but its text names no commit"),
            ("two blocks", {"body": two}, ", names cf7835a"),
            ("ready with blockers", {"body": review_body("ready", "2")}, ", names cf7835a"),
            ("in a comment", {"body": f"<!--\n{ready(FINAL)}\n-->"}, ", names cf7835a"),
            ("in words", {"body": "verdict: ready"}, ", names cf7835a"),
            ("dismissed", {"body": ready(FINAL), "state": "DISMISSED"},
             ", since dismissed, says ready, names cf7835a"),
            ("no commit", {"body": "", "commit_id": None}, ", names no commit, an older commit"),
        ):  # fmt: skip
            with self.subTest(name):
                self.assertEqual(self.review_line(**changes), [said])
        self.assertEqual(self.review_line(state="PENDING", submitted_at=None), [])

    def test_the_owners_account_before_agents_had_their_own(self):
        before = "2026-12-21T22:00:00Z"
        world = World(342).merged_at(before)
        told = tell(world.released("v0.9.0", CHANGE_MERGE, "2026-12-21T22:10:00Z"))
        merged = f"{OWNER} merged PR #345 at 2026-12-21 22:00:00 as 7105ba9, {EARLY}"
        self.assertEqual(
            told.answers[MERGE], f"not shown, {merged}, says Closes #342, {WEB}/pull/345"
        )
        for words in ("merged PR #345", "published v0.9.0"):
            self.assertEqual(len(told.said(words, "agents used this account too then")), 1)
        self.assertEqual(told.said(AGENT, "agents used this account"), [])

    def test_accounts_are_named_and_never_people_or_roles(self):
        released = World(342).released("v0.9.0", CHANGE_MERGE, "2026-12-23T10:00:00Z")
        for world in (World(335), released, World(335).merged_by(AGENT), second_card(AGENT)):
            text = "\n".join(tell(world).lines[1:])
            self.assertNotRegex(text, r"(?i)\b(ryan|owner|engineer|reviewer|planner|you|person)\b")

    def test_a_deleted_account(self):
        world = World(335)
        world.comments[0]["user"] = None
        self.assertEqual(len(tell(world).said("ghost commented on #335")), 1)

    def test_text_made_to_look_like_the_commands_own(self):
        self.assertEqual(story.plain("a\r\n\x1b[2K\u2028b\u202e   c\ud800"), "a [2K b c")
        self.assertEqual(story.plain("x" * 200), "x" * 119 + "…")
        name = "x: yes, y\n2026-12-22 merged"
        self.assertEqual(story.account({"login": name}), "x??yes??y?2026-12-22?merged")
        self.assertEqual(story.account({"login": "dependabot[bot]"}), "dependabot[bot]")


class ReleaseTests(unittest.TestCase):
    def test_the_line(self):
        world = World(342).released("v0.9.0", CHANGE_MERGE, "2026-12-23T10:00:00Z", by=AGENT)
        world.data["releases"][0]["prerelease"] = True
        told = tell(world)
        self.assertEqual(
            told.answers[RELEASE],
            f"yes, pre-release v0.9.0 holds PR #345, {AGENT} published it at 2026-12-23 10:00:00, "
            f"{WEB}/releases/tag/v0.9.0",
        )
        self.assertEqual(len(told.said(f"10:00:00 {AGENT} published pre-release v0.9.0")), 1)


class ArgumentTests(unittest.TestCase):
    def test_wrong_arguments(self):
        for words in ([], ["x"], ["-1"], ["335/comments"], ["335", "--repo", "a/b/../c"]):
            with self.subTest(words), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as stopped:
                    story.main(words)
                self.assertEqual(stopped.exception.code, 2)

    def test_another_name_for_the_repository(self):
        asked = []

        def run(command, **options):
            asked.append(command)
            return subprocess.CompletedProcess(command, 1, b"", b"")

        with mock.patch.object(wait.subprocess, "run", run), redirect_stdout(io.StringIO()):
            code = story.main(["335", "--repo", "one/two"])
        self.assertEqual((code, asked), (6, [["gh", "api", "repos/one/two/issues/335"]]))
