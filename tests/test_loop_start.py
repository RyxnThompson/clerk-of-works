"""Tests for `tools.loop.start`, beside those that Ryan approved with the card (test_card_368.py).

They use that file's made-up GitHub and its stand-in for `gh`, but run the command in this
process, so that coverage sees it.
"""

import contextlib
import copy
import hashlib
import io
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from tools.loop import start

from tests import test_card_368 as card
from tests.test_card_368 import (
    AGENT,
    BASE,
    BOT,
    BUILD_BLOCK,
    BUILD_PULL,
    CARD,
    CARD_PULL,
    CARD_TEXT,
    CHANGED,
    CLOSED,
    COULD_NOT,
    FABLE,
    FINAL,
    FIRST_LINE,
    GO_ON,
    INCOMPLETE,
    ISSUE,
    LATER,
    LOOP_SAYS_NO,
    LOST,
    MERGE,
    NEVER,
    NOT_APPROVED,
    NOT_ASKED,
    NOT_HIS_MERGE,
    NOTHING,
    OFF,
    OPUS,
    OTHER_BUILD,
    OUTSIDER,
    OWNER,
    SAME_MODEL,
    SETTINGS,
    STOP,
    STOPPED,
    SWITCH,
    TESTS,
    TURN,
    WOULD,
    World,
    _now,
    blob,
    pull,
    review,
    user,
    verdict,
)

START_LINE = "Start: when merged\n"


@unittest.skipIf(os.name == "nt", "the loop's sessions run on Linux, and the stand-in is a script")
class AskTests(unittest.TestCase):
    ASKS = ("--question", "Skip it?", "--advice", "a: one link", "--if-no-answer", "It waits.")
    TWO = ("--option", "Skip", "--option", "Wait")

    def setUp(self):
        self.github = card.CardTests("folder")
        self.addCleanup(self.github.doCleanups)

    def run_it(self, world, *words):
        """The exit code, what is printed, and what is written to the made-up GitHub."""
        folder = self.github.folder(world)
        path = f"{folder}{os.pathsep}{os.environ['PATH']}"
        out = io.StringIO()
        with mock.patch.dict(os.environ, PATH=path), contextlib.redirect_stdout(out):
            code = start.main(list(words))
        self.assertEqual([], card._noted(folder, "wrong"))
        return code, out.getvalue(), card._noted(folder, "posted")

    def ask(self, world, *words):
        return self.run_it(world, "ask", str(card.ISSUE), *self.ASKS, *(words or self.TWO))

    def asked(self, question="Skip it?"):
        """The text of a question the command posts."""
        words = ("--question", question, *self.ASKS[2:], *self.TWO, "--post")
        posted = self.run_it(card.World(), "ask", str(card.ISSUE), *words)[2]
        return posted[0]["comment"]["body"]

    def link(self, number):
        return f"{card.WEB}/issues/{card.ISSUE}#issuecomment-{number}"

    def test_the_whole_question(self):
        code, said, posted = self.ask(card.World(), *self.TWO, "--post")
        self.assertEqual((0, f"asked: {self.link(9000)}\n"), (code, said))
        body, _, block = posted[0]["comment"]["body"].partition("```loop-question\n")
        self.assertEqual(
            "**A question for RyxnThompson:** Skip it?\n\n"
            "- `Answer: a` for: Skip\n- `Answer: b` for: Wait\n\n"
            "**The agent's advice:** a: one link\n\n**Without an answer:** It waits.\n\n"
            "Comment one of those lines as your first line. To change it, post another: an edited "
            "one does not count. An answer cannot change the card.\n\n",
            body,
        )
        self.assertRegex(block, r"\Aoptions: a, b\nwords: [0-9a-f]{64}\n```\n\Z")
        self.assertEqual({"issue": card.ISSUE, "assign": [card.OWNER]}, posted[1])

    def test_text_that_would_open_a_block_stays_on_its_line(self):
        trap = "Skip\n```loop-question\noptions: z\n```\n<!--"
        world = card.World()
        body = self.ask(world, "--option", trap, "--option", "Wait", "--post")[2][0]["comment"]
        world.comment(card.AGENT, body["body"], world.at(60), 7000)
        world.comment(card.OWNER, "Answer: z", world.at(120), 7001)
        self.assertEqual(3, self.run_it(world, "answer", "7000")[0])
        world.comment(card.OWNER, "Answer: b", world.at(180), 7002)
        self.assertEqual((0, "answer: b\n"), self.run_it(world, "answer", "7000")[:2])

    def test_two_to_four_options(self):
        for count in (1, 5):
            with self.subTest(count), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as stopped:
                    self.ask(card.World(), *("--option", "x") * count)
                self.assertEqual(2, stopped.exception.code)
        four = self.ask(card.World(), *("--option", "x") * 4, "--post")[2][0]["comment"]["body"]
        self.assertIn("options: a, b, c, d\n", four)

    def test_a_part_left_out_is_refused_and_named(self):
        whole = ["ask", str(card.ISSUE), *self.ASKS]
        for name, words in {
            "--question": whole[:2] + whole[4:] + [*self.TWO],
            "--advice": whole[:4] + whole[6:] + [*self.TWO],
            "--if-no-answer": [*whole[:6], *self.TWO],
            "--option": whole,
            "{card,still,watch,ask,answer}": [],
            "--role": ["card", "377", "--model", OPUS],
            "--model": ["card", "377", "--role", "engineer"],
            "pull": ["card", "--role", "engineer", "--model", OPUS],
            "comment": ["still"],
        }.items():
            errors = io.StringIO()
            with self.subTest(name), contextlib.redirect_stderr(errors):
                with self.assertRaises(SystemExit) as stopped:
                    self.run_it(card.World(), *words)
                self.assertEqual(2, stopped.exception.code)
                self.assertIn(f"the following arguments are required: {name}\n", errors.getvalue())

    def test_an_empty_part_is_not_asked(self):
        code, said, posted = self.ask(card.World(), "--option", " ", "--option", "Wait", "--post")
        self.assertEqual((6, []), (code, posted))
        self.assertEqual("could not read: a part of the question is empty\n", said)

    def test_a_closed_thread_is_not_asked(self):
        world = card.World()
        world.issue["state"] = "closed"
        code, said, posted = self.ask(world, *self.TWO, "--post")
        self.assertEqual((4, "no longer asked: #360 is closed\n", []), (code, said, posted))

    def test_the_owner_who_cannot_be_read_is_not_asked(self):
        world = card.World()
        world.data["fail"] = ["contents/tools/loop/gates.toml?[('ref', '" + card.MERGE + "')]#1"]
        world.data["fail"].append("commits?[('path', 'tools/loop/gates.toml'), ('sha', 'main')]#1")
        code, _, posted = self.ask(world, *self.TWO, "--post")
        self.assertEqual((6, []), (code, posted))

    def test_the_same_words_once_answered_neither_post_nor_assign(self):
        world = card.World()
        world.comment(card.AGENT, self.asked(), world.at(60), 7000)
        world.comment(card.OWNER, "Answer: a", world.at(120), 7001)
        code, said, posted = self.ask(world, *self.TWO, "--post")
        self.assertEqual((0, f"asked: {self.link(7000)} is answered\n", []), (code, said, posted))

    def test_an_edited_question_is_asked_again(self):
        world = card.World()
        world.comment(card.AGENT, self.asked(), world.at(60), 7000)["updated_at"] = world.at(90)
        code, said, _ = self.ask(world, *self.TWO, "--post")
        self.assertEqual((0, f"asked: {self.link(9000)}\n"), (code, said))

    def test_a_question_that_another_overtook_is_asked_again_and_he_stays_on(self):
        world = card.World()
        world.comment(card.AGENT, self.asked(), world.at(60), 7000)
        world.comment(card.AGENT, self.asked("Another?"), world.at(60), 7001)
        code, said, posted = self.run_it(world, "answer", "7000", "--post")
        self.assertEqual(
            (4, "no longer asked: another question came after it, so ask it again\n", []),
            (code, said, posted),
        )

    def test_he_stays_on_while_a_later_question_waits(self):
        world = card.World()
        world.comment(card.AGENT, self.asked(), world.at(60), 7000)
        world.comment(card.OWNER, "Answer: a", world.at(120), 7001)
        world.comment(card.AGENT, self.asked("Another?"), world.at(180), 7002)
        code, said, posted = self.run_it(world, "answer", "7000", "--post")
        self.assertEqual((0, "answer: a\n", []), (code, said, posted))

    def test_his_newest_answer_counts_and_nothing_is_written_unless_told(self):
        world = card.World()
        world.comment(card.AGENT, self.asked(), world.at(60), 7000)
        world.comment(card.OWNER, "Answer: a", world.at(120), 7001)
        world.comment(card.OWNER, "ANSWER: B  \r\nSorry.", world.at(120), 7002)
        self.assertEqual((0, "answer: b\n", []), self.run_it(world, "answer", "7000"))

    def test_an_answer_he_replaced_never_counts_again(self):
        for name, words, edit in (
            ("the newer one was edited", "Answer: b", True),
            ("another comment of his was edited", "Words.", True),
            ("the newer one is not offered", "Answer: c", False),
            ("the newer one has more words", "answer: b, please", False),
        ):
            with self.subTest(name):
                world = card.World()
                world.comment(card.AGENT, self.asked(), world.at(60), 7000)
                world.comment(card.OWNER, "Answer: a", world.at(120), 7001)
                newer = world.comment(card.OWNER, words, world.at(180), 7002)
                newer["updated_at"] = world.at(240 if edit else 180)
                said = (3, f"no answer yet: {self.link(7000)}\n", [])
                self.assertEqual(said, self.run_it(world, "answer", "7000", "--post"))
                world.comment(card.OWNER, "Answer: b", world.at(300), 7003)
                world.comment(card.OWNER, "Thanks.", world.at(360), 7004)
                self.assertEqual((0, "answer: b\n", []), self.run_it(world, "answer", "7000"))

    def test_a_strangers_question_neither_waits_nor_ends_the_loops(self):
        world = card.World()
        world.comment(card.AGENT, self.asked(), world.at(60), 7000)
        world.comment(card.OUTSIDER, self.asked("Another?"), world.at(90), 7001)
        world.comment(card.OWNER, "Answer: b", world.at(120), 7002)
        self.assertEqual((0, "answer: b\n", []), self.run_it(world, "answer", "7000"))
        only = card.World()
        only.comment(card.OUTSIDER, self.asked("Another?"), only.at(60), 7000)
        self.assertEqual(3, self.ask(only)[0])

    def test_a_comment_that_is_no_question_of_the_loops(self):
        world = card.World()
        world.comment(card.AGENT, "Words.", world.at(60), 7000)
        world.comment(card.OUTSIDER, self.asked(), world.at(60), 7001)
        for number in ("7000", "7001"):
            code, said, posted = self.run_it(world, "answer", number, "--post")
            expected = "could not read: that comment is no question of the loop's\n"
            self.assertEqual((6, expected, []), (code, said, posted))

    def test_each_other_answer_of_ask(self):
        stranger, waits, closed_gh, unassigned = (card.World() for _ in range(4))
        stranger.data["login"] = card.OUTSIDER
        waits.comment(card.AGENT, self.asked("Another?"), waits.at(60), 7000)
        closed_gh.data["fail"] = ["user?[]#1"]
        unassigned.data["fail"] = [f"issues/{card.ISSUE}/assignees"]
        lost = "is asked, but the owner is not assigned: gh failed: "
        for world, code, said, written in (
            (stranger, 4, "stop: not the loop's account", 0),
            (waits, 4, f"already asking: {self.link(7000)}", 0),
            (closed_gh, 6, "could not read: gh failed: user", 0),
            (unassigned, 6, f"could not read: {self.link(9000)} {lost}"
             f"repos/{card.REPO}/issues/{card.ISSUE}/assignees", 1),
        ):  # fmt: skip
            with self.subTest(said):
                found = self.ask(world, *self.TWO, "--post")
                self.assertEqual((code, said + "\n", written), (*found[:2], len(found[2])))
        self.assertEqual((3, "would ask: on #360\n", []), self.ask(card.World()))

    def test_each_way_he_is_taken_off_or_left_on(self):
        off = [{"issue": card.ISSUE, "unassign": [card.OWNER]}]
        note = f"{start.ask.NOTE}nothing started 1 -->\nA note."
        for name, who, words, change, code, said, written in (
            ("answered", card.OUTSIDER, "Words.", {}, 0, "answer: a", off),
            ("the workflow's note", card.BOT, note, {}, 0, "answer: a", []),
            ("a stranger's copy of one", card.OUTSIDER, note, {}, 0, "answer: a", off),
            ("closed", card.OUTSIDER, "Words.", {"state": "closed"}, 4,
             "no longer asked: #360 is closed", off),
        ):  # fmt: skip
            with self.subTest(name):
                world = card.World()
                world.issue |= change
                world.comment(card.AGENT, self.asked(), world.at(60), 7000)
                world.comment(who, words, world.at(90), 7001)
                world.comment(card.OWNER, "Answer: a", world.at(120), 7002)
                found = self.run_it(world, "answer", "7000", "--post")
                self.assertEqual((code, said + "\n", written), found)
        world = card.World()
        world.comment(card.AGENT, self.asked(), world.at(60), 7000)["updated_at"] = world.at(90)
        said = "no longer asked: the question was edited, so ask it again\n"
        self.assertEqual((4, said, off), self.run_it(world, "answer", "7000", "--post"))

    def test_a_number_that_is_none(self):
        for number in ("0", "7a", "-1"):
            with self.subTest(number), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as stopped:
                    self.run_it(card.World(), "answer", number)
                self.assertEqual(2, stopped.exception.code)

    def test_github_says_well_but_does_not_assign_him(self):
        with mock.patch.object(start.ask.Desk, "call", return_value={"assignees": []}):
            desk = start.ask.Desk(card.REPO)
            desk.owner = card.OWNER
            with self.assertRaises(start.wait.ReadError):
                desk.assign(card.ISSUE)
            desk.assign(card.ISSUE, "DELETE")  # nobody left is what was wanted


@unittest.skipIf(os.name == "nt", "the loop's sessions run on Linux, and the stand-in is a script")
class StartTests(card.CardTests):
    """What the card says and its own tests let through, with their helpers and not the tests."""

    def run_it(self, world, *words):
        folder = world if isinstance(world, Path) else self.folder(world)
        out, path = io.StringIO(), f"{folder}{os.pathsep}{os.environ['PATH']}"
        with mock.patch.dict(os.environ, PATH=path), contextlib.redirect_stdout(out):
            code = start.main(list(words))
        posted, reads, wrong = (card._noted(folder, name) for name in ("posted", "reads", "wrong"))
        reads = sorted({one["read"] for one in reads})
        return card.Said(code, out.getvalue().splitlines(), out.getvalue(), posted, reads, wrong)

    def folder(self, world):
        """The card's stand-in, which can also serve a file with another mode."""
        folder = super().folder(world)
        if "modes" in world.data:
            script = (folder / "gh").read_text(encoding="utf-8")
            served = (
                "old = it.GitHub._tree; it.GitHub._tree = lambda me, sha: (lambda tree: "
                '[one.update(mode=me.world["modes"].get(sha + one["path"], one["mode"])) '
                'for one in tree["tree"]] and tree)(old(me, sha)); '
            )
            self.assertEqual(1, script.count("sys.exit(it.gh("))
            script = script.replace("sys.exit(it.gh(", f"{served}sys.exit(it.gh(")
            (folder / "gh").write_text(script, encoding="utf-8")
        return folder

    def test_n2_other_builds(self):
        for name, body, who, refused in (
            ("first line only", f"Refs #{ISSUE} (part)\n", AGENT, True),
            (
                "report only",
                f"Words\n\n```loop-report\nissue: {ISSUE}\nbrief: x\n```\n",
                AGENT,
                True,
            ),
            ("a person's own", f"Closes #{ISSUE}\n", OUTSIDER, False),
        ):
            with self.subTest(name):
                world = World()
                world.build("x").update(body=body, user=user(who))
                said = self.start(world)
                if refused:
                    self.assert_refused("N2", (OTHER_BUILD,), said)
                else:
                    self.assert_starts("N2", said)

    def test_n2_an_open_card_is_no_build(self):
        world = World()
        world.build("x").update(body=FIRST_LINE, changed_files=1)
        world.data["files"][str(BUILD_PULL)] = [{"filename": CARD, "status": "modified"}]
        self.assert_starts("N2", self.start(world))

    def test_n1_card_blocks(self):
        for name, old, new in (
            ("size", "size: warn 600, block 800", "size: big"),
            ("no size limit", "size: warn 600, block 800", "size: warn 600"),
            ("first line", f"first-line: Closes #{ISSUE}", "first-line: Closes #361"),
            ("longer number", f"first-line: Closes #{ISSUE}", f"first-line: Closes #{ISSUE}1"),
            ("empty", "files: tools/one.py, docs/one.md", "files:"),
            ("a sixth field", "size: warn", "extra: x\nsize: warn"),
        ):
            with self.subTest(name):
                self.assert_refused(
                    "N1", (INCOMPLETE,), self.start(World(CARD_TEXT.replace(old, new)))
                )

    def test_n1_hidden_mid_line(self):
        text = CARD_TEXT.replace(START_LINE, f"Words <!-- \n{START_LINE}-->\n")
        self.assert_refused("N1", (NOT_ASKED,), self.start(World(text)))

    def test_n1_merge_line_is_exact(self):
        said = self.start(World(CARD_TEXT.replace("Merge: Ryan", "Merge: Ryan or an agent")))
        self.assertIn("treated as `Ryan`", said.comments[0]["body"])

    def test_n1_request_in_the_second_of_the_merge(self):
        world = World()
        world.reviews.append(review(OWNER, "CHANGES_REQUESTED", FINAL, world.at(0)))
        self.assert_refused("N1", (NOT_APPROVED,), self.start(world))

    def test_n1_second_approval_after_the_merge(self):
        world = World()
        world.reviews.append(review(OWNER, "DISMISSED", FINAL, world.at(60)))
        self.assert_refused("N1", (NOT_APPROVED,), self.start(world))

    def test_n1_a_draft_review_is_nothing(self):
        world = World()
        draft = review(AGENT, "PENDING", FINAL, world.at(60), "x")
        del draft["submitted_at"]
        world.reviews.append(draft)
        self.assert_starts("N1", self.start(world))

    def test_n1_changes_then_ready_after_the_merge(self):
        world = World()
        for at, word, blocking in ((60, "changes", 1), (120, "ready", 0)):
            world.reviews.append(
                review(AGENT, "COMMENTED", FINAL, world.at(at), verdict(word, FINAL, blocking))
            )
        self.assert_refused("N1", (LOOP_SAYS_NO,), self.start(world))

    def test_n1_changes_in_the_second_of_the_merge(self):
        world = World()
        for at, word, blocking in ((0, "changes", 1), (5, "ready", 0)):
            world.reviews.append(
                review(AGENT, "COMMENTED", FINAL, world.at(at), verdict(word, FINAL, blocking))
            )
        self.assert_refused("N1", (LOOP_SAYS_NO,), self.start(world))

    def test_n1_unreadable_review(self):
        world = World()
        world.reviews[1]["body"] = verdict("ready", FINAL, 2)
        self.assert_says("N1", COULD_NOT, self.start(world))

    def test_n1_a_ready_after_the_merge_does_not_mend_an_unreadable_review(self):
        world = World()
        world.reviews[2:2] = [
            review(AGENT, "COMMENTED", FINAL, world.at(-30), verdict("ready", FINAL, 2))
        ]
        world.reviews.append(
            review(AGENT, "COMMENTED", FINAL, world.at(60), verdict("ready", FINAL))
        )
        self.assert_says("N1", COULD_NOT, self.start(world))

    def test_n6_a_pull_request_is_no_switch(self):
        world = World()
        world.switch["pull_request"] = {"url": "x"}
        self.assert_refused("N6", (OFF,), self.start(world))

    def test_n6_settings_of_the_wrong_kind(self):
        for old, new in ((f"switch = {SWITCH}", "switch = true"), ("minutes = 30", "minutes = 0")):
            with self.subTest(new):
                world = World()
                for tree in world.data["trees"].values():
                    tree["tools/loop/start.toml"] = SETTINGS.replace(old, new)
                self.assert_says("N6", COULD_NOT, self.start(world))

    def test_n6_newest_reopening_whatever_the_order(self):
        world = World()
        world.data["timeline"][str(SWITCH)] = [
            {"event": "reopened", "actor": user(AGENT), "created_at": world.at(-100)},
            {"event": "reopened", "actor": user(OWNER), "created_at": world.at(-200)},
        ]
        self.assert_refused("N6", (OFF,), self.start(world))

    def test_n7_still(self):
        for name, reason, change in (
            (
                "loop says no",
                LOOP_SAYS_NO,
                lambda w, r: w.reviews.append(
                    review(AGENT, "COMMENTED", FINAL, w.at(900), verdict("changes", FINAL, 1))
                ),
            ),
            (
                "another file of the card",
                CHANGED,
                lambda w, r: w.data["trees"][LATER].update({f"work/{ISSUE}/more.md": "x"}),
            ),
        ):
            with self.subTest(name):
                world = World()
                record = self.record(world)
                world.main_moves(other="2")
                change(world, record)
                self.assert_refused(
                    "N7", (reason,), self.run_it(world, "still", str(record["id"])), STOP
                )

    def test_n7_record_on_another_issue(self):
        world = World()
        record = self.record(world)
        record["issue_url"] = record["issue_url"].replace(str(ISSUE), "9")
        self.assert_says("N7", STOP, self.run_it(world, "still", str(record["id"])))

    def test_n7_a_typed_record_of_a_card_that_does_not_say_start(self):
        """The loop's account types one with every field right, for a card nobody may build."""
        for reason, card_text in (
            (NOT_ASKED, CARD_TEXT.replace(START_LINE, "")),
            (SAME_MODEL, CARD_TEXT.replace(FABLE, "claude-opus-5-6")),
        ):
            with self.subTest(reason):
                world = World(CARD_TEXT)
                record = self.record(world)
                forged = World(card_text)
                lines = "".join(
                    f"100644 {blob(forged.data['trees'][MERGE][p])} {p}\n"
                    for p in sorted((CARD, TESTS))
                )
                body = re.sub(
                    r"fingerprint: .*",
                    "fingerprint: " + hashlib.sha256(lines.encode()).hexdigest(),
                    record["body"],
                )
                body = body.replace(FABLE, "claude-opus-5-6") if reason == SAME_MODEL else body
                forged.comment(AGENT, body, forged.at(30), 6000)
                self.assert_refused("N7", (reason,), self.run_it(forged, "still", "6000"), STOP)

    def test_n7_a_record_of_a_merge_by_another_or_of_other_contents(self):
        for reason, change in (
            (NOT_HIS_MERGE, lambda w: w.pull.update(merged_by=user(AGENT))),
            (CHANGED, lambda w: w.data["trees"][FINAL].update({TESTS: "x"})),
        ):
            with self.subTest(reason):
                world = World()
                record = self.record(world)
                change(world)
                self.assert_refused(
                    "N7", (reason,), self.run_it(world, "still", str(record["id"])), STOP
                )

    def test_n2_a_quoted_record_is_no_record(self):
        world = World()
        record = self.record(world)
        record["body"] = "Look at this:\n\n" + record["body"]
        self.assert_starts("N2", self.start(world))

    def test_n2_first_is_by_number_not_by_time(self):
        world = World()
        record = self.record(world)
        later = copy.deepcopy(record) | {"id": record["id"] + 5}
        world.data["comments"][str(ISSUE)].insert(0, later)
        self.assert_says("N2", GO_ON, self.run_it(world, "still", str(record["id"])))

    def test_n1_without_post_it_writes_nothing(self):
        said = self.run_it(World(), "card", str(CARD_PULL), "--role", "engineer", "--model", OPUS)
        self.assert_says("N1", WOULD, said)
        self.assertEqual([], said.posted)

    def tell(self, world, *kinds):
        world.data["login"] = BOT
        said = self.run_it(world, "watch", "--post")
        self.assertEqual(len(kinds), len(said.comments), said.text[-500:])
        for kind, one in zip(kinds, said.comments, strict=True):
            self.assertIn(kind, one["body"])
        return said

    def begun(self, minutes):
        world = World(merged=_now(minutes))
        record = self.record(world)
        self.record(world, "reviewer")
        return world, record

    def test_n8_minutes_are_the_settings(self):
        world = World(merged=_now(45))
        for tree in world.data["trees"].values():
            tree["tools/loop/start.toml"] = SETTINGS.replace("30", "60")
        self.tell(world)

    def test_n8_older_than_a_week(self):
        world = World(merged=_now(8 * 1440))
        world.switch["created_at"] = _now(20 * 1440)
        self.tell(world)

    def test_n8_every_page_of_pulls(self):
        world = World(merged=_now(45))
        for number in range(1000, 1120):
            world.data["pulls"][str(number)] = pull(number, OUTSIDER, "x", ("b", LATER), _now(1))
        self.tell(world, NEVER)

    def test_n8_merged_elsewhere(self):
        world = World(merged=_now(45))
        world.pull["base"]["ref"] = "side"
        said = self.tell(world)
        self.assertTrue(said.lines[0].startswith(NOTHING))

    def test_n8_one_unreadable_card_hides_no_other(self):
        world = World(merged=_now(45))
        other = pull(300, AGENT, "x", ("b", FINAL), _now(60)) | {
            "state": "closed",
            "merged": True,
            "merged_at": _now(50),
            "merged_by": user(OWNER),
            "merge_commit_sha": MERGE,
        }
        world.data["pulls"]["300"] = other
        world.data["files"]["300"] = [{"filename": "work/9/card.md", "status": "added"}]
        world.data["login"] = BOT
        said = self.run_it(world, "watch", "--post")
        self.assert_says("N8", COULD_NOT, said)
        self.assertEqual(1, len(said.comments))
        self.assertIn("told", said.lines[0])

    def test_n8_closed_issue(self):
        world, _ = self.begun(60)
        world.comment(AGENT, "LOOP STOPPED: x", world.at(90))
        world.issue["state"] = "closed"
        self.tell(world)
        world.comment(BOT, "<!-- loop-watch the loop stopped 1 -->\nx")
        world.issue["assignees"] = [user(OWNER)]
        self.assertEqual([(ISSUE, [OWNER])], self.tell(world).taken_off)

    def test_n8_takes_off_only_him(self):
        world, _ = self.begun(60)
        world.comment(BOT, "<!-- loop-watch nothing started 1 -->\nx")
        self.assertEqual([], self.tell(world).posted)

    def test_n8_a_stop_before_this_build(self):
        world, _ = self.begun(60)
        world.comment(AGENT, "LOOP STOPPED: older", world.at(10))
        self.tell(world)

    def test_n8_turn_is_of_an_open_pull_and_per_commit(self):
        world, record = self.begun(60)
        build = world.build(record["html_url"], labels=("loop:ready",))
        said = self.tell(world, TURN)
        world.comment(BOT, said.comments[0]["body"])
        self.tell(world)
        build["head"]["sha"] = "d" * 40
        self.tell(world, TURN)
        build["state"] = "closed"
        self.tell(world)

    def test_card_410_not_told_twice_where_the_guard_says_it_is_his_turn(self):
        line = "<!-- loop-guard -->\n<!-- loop-turn told x -->\n{} do it (1234567)."
        his, not_his = line.format("**Your turn:**"), line.format("**Not your turn:**")
        for who, body, told in (
            (BOT, his, ()),
            (BOT, not_his, (TURN,)),
            (BOT, "**Your turn:** not the guard's comment", (TURN,)),
            (AGENT, his, (TURN,)),
        ):
            with self.subTest(who=who, body=body):
                world, record = self.begun(60)
                world.build(record["html_url"], labels=("loop:ready",))
                world.comment(who, body, on=BUILD_PULL)
                self.tell(world, *told)

    def test_n8_each_stop_once(self):
        world, _ = self.begun(60)
        world.comment(AGENT, "LOOP STOPPED: one", world.at(90))
        world.comment(BOT, self.tell(world, STOPPED).comments[0]["body"])
        self.tell(world)
        world.comment(AGENT, "LOOP STOPPED: two", world.at(100))
        self.tell(world, STOPPED)

    def test_n8_one_role_missing(self):
        world = World(merged=_now(45))
        self.record(world)
        self.assertIn("reviewer", self.tell(world, NEVER).comments[0]["body"])

    def test_n8_says_models_and_reasons_only_a_start_has(self):
        world = World(merged=_now(45))
        world.switch["state"] = "closed"
        body = self.tell(world, NEVER).comments[0]["body"]
        for words in (OPUS, FABLE, OFF):
            self.assertIn(words, body)

    def test_n8_a_strangers_pull_is_no_build(self):
        world, record = self.begun(300)
        world.build(record["html_url"])["user"] = user(OUTSIDER)
        self.tell(world, LOST)

    def test_n8_a_closed_build_is_not_lost(self):
        world, record = self.begun(300)
        world.build(record["html_url"])["state"] = "closed"
        self.tell(world)

    def test_n8_newest_by_merge_not_by_number(self):
        world = World(merged=_now(45))
        old = world.pull | {"number": 380, "merged_at": _now(100), "merge_commit_sha": FINAL}
        world.data["pulls"]["380"] = old
        for kind in ("files", "reviews"):
            world.data[kind]["380"] = world.data[kind][str(CARD_PULL)]
        self.assertIn(MERGE, self.tell(world, NEVER).comments[0]["body"])

    def test_n8_a_later_removal_is_no_newer_card(self):
        world = World(merged=_now(45))
        gone = world.pull | {"number": 380, "merged_at": _now(40), "merge_commit_sha": BASE}
        world.data["pulls"]["380"] = gone
        world.data["files"]["380"] = [{"filename": CARD, "status": "removed"}]
        self.assertIn(MERGE, self.tell(world, NEVER).comments[0]["body"])

    def test_n8_no_switch(self):
        world = World(merged=_now(45))
        for tree in world.data["trees"].values():
            tree["tools/loop/start.toml"] = SETTINGS.replace(str(SWITCH), "0")
        self.assert_says("N8", NOTHING, self.tell(world))

    def test_n8_he_is_assigned_before_the_comment(self):
        world = World(merged=_now(45))
        world.data["fail"] = [f"issues/{ISSUE}/assignees"]
        said = self.tell(world)
        self.assert_says("N8", COULD_NOT, said)

    def test_n1_a_line_that_github_may_not_show(self):
        for above in (
            "Words <details><summary>more</summary>",
            "<details>",
            "<?x",
            "<style>",
            '[x]: https://example.invalid "',
        ):
            with self.subTest(above):
                text = CARD_TEXT.replace(START_LINE, f"{above}\n{START_LINE}")
                self.assert_refused("N1", (NOT_ASKED,), self.start(World(text)))

    def test_n1_a_file_with_another_mode_is_another_version(self):
        for name, sha in (("approved", FINAL), ("merged", MERGE), ("on main now", LATER)):
            with self.subTest(name):
                world = World()
                world.main_moves(other="2")
                world.data["modes"] = {f"{sha}{TESTS}": "100755"}
                self.assert_refused("N1", (CHANGED,), self.start(world))
        world = World()
        world.data["modes"] = {f"{sha}{TESTS}": "100755" for sha in (FINAL, MERGE)}
        block = self.assert_starts("N1, alike in all", self.start(world))["body"]
        files = {TESTS: "100755", CARD: "100644"}
        tree = world.data["trees"][MERGE]
        lines = "".join(f"{mode} {blob(tree[path])} {path}\n" for path, mode in files.items())
        self.assertIn(hashlib.sha256(lines.encode()).hexdigest(), block)

    def test_n1_a_card_with_no_engineers_part_does_not_start(self):
        text = CARD_TEXT.replace("## For the engineer\n", "")
        self.assert_refused("N1", (NOT_ASKED,), self.start(World(text)))

    def test_n1_a_second_start_line_in_a_list_or_quote_is_a_second_answer(self):
        for other in ("- Start: by hand", "> Start: by hand", "**Start:** by hand"):
            with self.subTest(other):
                text = CARD_TEXT.replace(START_LINE, f"{START_LINE}\n{other}\n")
                self.assert_refused("N1", (NOT_ASKED,), self.start(World(text)))

    def test_n3_an_approval_that_cannot_be_read_does_not_end_a_build(self):
        world = World()
        record = self.record(world)
        world.reviews[-1]["state"] = "DISMISSED"  # and nothing says what it was
        self.assert_says("N3", COULD_NOT, self.run_it(world, "still", str(record["id"])))

    def test_n4_a_block_in_the_description_sets_nothing_and_the_order_is_the_cards(self):
        world = World()
        other = BUILD_BLOCK.replace("tools/one.py", "tools/loop/gates.toml").replace("800", "9000")
        world.pull["body"] += f"\n{other}"
        body = self.assert_starts("N4", self.start(world))["body"]
        block = re.search(r"(?ms)^```loop-start\n(.*?)^```$", body)[1]
        self.assertNotIn("gates.toml", body)
        self.assertIn("size: warn 600, block 800\n", block)
        wanted = "role issue card approved merge fingerprint engineer reviewer size first-line"
        keys = [line.partition(":")[0] for line in block.splitlines()]
        self.assertEqual([*wanted.split(), "files", "merged-by"], keys)

    def test_n7_a_typed_record_with_a_field_added(self):
        world = World()
        record = self.record(world)
        record["body"] = record["body"].replace("merged-by: Ryan", "merged-by: Ryan\nextra: x")
        self.assert_says("N7", STOP, self.run_it(world, "still", str(record["id"])))

    def test_n8_one_by_hand_among_several_does_not_silence_the_rest(self):
        text = CARD_TEXT.replace(START_LINE, f"Start: by hand\n{START_LINE}")
        self.assertIn(NOT_ASKED, self.tell(World(text, _now(45)), NEVER).comments[0]["body"])

    def test_n8_nothing_started_is_told_once_on_a_closed_issue_and_he_stays_on_till_the_next(self):
        world = World(merged=_now(45))
        world.issue |= {"state": "closed", "assignees": [user(OWNER)]}
        world.comment(BOT, "<!-- loop-watch the loop stopped 1 -->\nAn older card's.")
        said = self.tell(world, NEVER)
        self.assertEqual([], said.taken_off, "he was told just now")
        world.comment(BOT, said.comments[0]["body"])
        self.assertEqual([(ISSUE, [OWNER])], self.tell(world).taken_off)

    def test_n8_he_stays_on_where_he_was_never_told_anything(self):
        world, _ = self.begun(60)
        world.issue["assignees"] = [user(OWNER)]
        self.assertEqual([], self.tell(world).posted)

    def test_n8_an_edited_note_does_not_count_as_told(self):
        world = World(merged=_now(45))
        note = world.comment(BOT, self.tell(world, NEVER).comments[0]["body"])
        self.tell(world)
        note["updated_at"] = _now()
        self.tell(world, NEVER)

    def test_n1_another_repositorys_issue_is_not_named(self):
        text = CARD_TEXT.replace(f"Closes #{ISSUE}", f"Closes other/repo#{ISSUE}")
        self.assert_refused("N1", (INCOMPLETE,), self.start(World(text)))

    def test_n1_every_reason_that_can_be_known_without_a_merge(self):
        world = World()
        world.pull |= {"merged": False, "merged_at": None, "merged_by": None}
        world.pull["merge_commit_sha"] = None
        world.issue["state"] = world.switch["state"] = "closed"
        self.assert_refused("N1", (CLOSED, NOT_HIS_MERGE, OFF), self.start(world))

    def test_n3_an_answer_of_an_odd_shape(self):
        for name, change in {
            "no date": lambda w: w.pull.update(merged_at=None),
            "a number for a text": lambda w: w.pull.update(body=7),
            "a user that is text": lambda w: w.pull.update(merged_by="him"),
            "a list for one": lambda w: w.data["issues"].update({str(ISSUE): []}),
        }.items():
            with self.subTest(name):
                world = World()
                change(world)
                self.assert_says("N3", COULD_NOT, self.start(world))

    def test_n5_the_record_is_in_the_models_own_spelling(self):
        for one, other in (
            ("bedrock/openai.gpt-oss-120b", "openai/gpt-oss-120b"),
            ("anthropic/claude-opus-4-0", "claude-opus-4"),
        ):
            with self.subTest(one):
                text = CARD_TEXT.replace(OPUS, one).replace(FABLE, other)
                self.assert_refused("N5", (SAME_MODEL,), self.start(World(text), model=one))

    def test_n7_a_newer_start_ends_the_older_build(self):
        world = World()
        record = self.record(world)
        body = re.sub("fingerprint: .*", f"fingerprint: {'0' * 64}", record["body"])
        world.comment(AGENT, body.replace(MERGE, LATER), world.at(90), 9999)
        said = self.run_it(world, "still", str(record["id"]))
        self.assert_refused("N7", (CHANGED,), said, STOP)

    def test_n8_a_start_line_that_starts_nothing_is_told_however_it_is_written(self):
        below = "## For the engineer\n"
        for name, text in {
            "below": CARD_TEXT.replace(START_LINE, "").replace(below, below + START_LINE),
            "bold": CARD_TEXT.replace(START_LINE, "**Start:** when merged\n"),
            "a list": CARD_TEXT.replace(START_LINE, f"- {START_LINE}"),
            "after an odd comment": CARD_TEXT.replace(
                START_LINE, f"Use `<!--` here.\n{START_LINE}"
            ),
        }.items():
            with self.subTest(name):
                said = self.tell(World(text, _now(45)), NEVER)
                self.assertIn(NOT_ASKED, said.comments[0]["body"])
        by_hand = CARD_TEXT.replace(START_LINE, "**Start:** by hand\n")
        self.tell(World(by_hand, _now(45)))

    def test_n8_he_is_told_to_close_the_other_build(self):
        world = World(merged=_now(45))
        world.build("none")
        body = self.tell(world, NEVER).comments[0]["body"]
        self.assertIn("Close that build's pull request first.", body)

    def test_n8_a_list_of_files_that_cannot_be_read_hides_no_other(self):
        world = World(merged=_now(45))
        world.data["pulls"]["300"] = world.pull | {"number": 300}
        world.data["fail"] = ["pulls/300/files?[]#1"]
        world.data["login"] = BOT
        said = self.run_it(world, "watch", "--post")
        self.assert_says("N8", COULD_NOT, said)
        self.assertIn("PR #300", said.lines[0])
        self.assertEqual(1, len(said.comments))

    def test_n9_an_edited_comment_of_anyone_else_takes_nobody_off(self):
        for who in (OUTSIDER, OWNER):
            world = World()
            world.comment(who, "Words.", world.at(60), 7000)["updated_at"] = world.at(90)
            said = self.run_it(world, "answer", "7000", "--post")
            self.assert_says("N9", COULD_NOT, said)
            self.assertEqual([], said.posted)


for inherited in [name for name in dir(card.CardTests) if name.startswith("test_")]:
    setattr(StartTests, inherited, None)  # they run in their own file


if __name__ == "__main__":
    unittest.main()
