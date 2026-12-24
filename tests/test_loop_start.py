"""Tests for `tools.loop.start`, beside those that Ryan approved with the card (test_card_368.py).

They use that file's made-up GitHub and its stand-in for `gh`, but run the command in this
process, so that coverage sees it.
"""

import contextlib
import io
import os
import unittest
from unittest import mock

from tools.loop import start

from tests import test_card_368 as card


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
            "{ask,answer}": [],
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


if __name__ == "__main__":
    unittest.main()
