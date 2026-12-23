"""The loop guard's reading of an owner's review (issue #342).

An owner is a trusted account that agents do not use. Their Request changes is a request, not a
loop review whose block is missing.
"""

import json
import unittest
from dataclasses import replace
from datetime import UTC, datetime

from tools.loop_guard import rules
from tools.loop_guard.history import History

from tests.test_loop_guard_rules import (
    AGENT,
    COMMENTS,
    CONFIG,
    HEAD,
    NOW,
    REPO,
    ROOT,
    decide,
    main_has_not_moved,
    naming_main,
    report_body,
    review_body,
)

OWNER = "RyxnThompson"
OLD = "b" * 40
OLDER = "c" * 40
CUT_OFF = datetime(2026, 12, 21, 22, 19, tzinfo=UTC)


def at(hour):
    return NOW.replace(hour=hour)


def loop(hour, verdict="ready", blocking="0", commit=HEAD):
    body = review_body(verdict, blocking, head_reviewed=commit)
    return rules.Entry(AGENT, at(hour), body, commit, state="COMMENTED")


def changes(hour, blocking, commit=OLD):
    return loop(hour, "changes", blocking, commit)


def owner(hour, state="CHANGES_REQUESTED", body="Please change this.", commit=OLD):
    return rules.Entry(OWNER, at(hour), body, commit, state=state)


def pull_of(*reviews, **fields):
    pull = rules.Pull(500, AGENT, NOW, HEAD, report_body(), reviews, (), ci_green=True)
    return replace(pull, **fields)


class OwnerTest(unittest.TestCase):
    def assert_decision(self, pull, *labels, problems=()):
        decision = decide(pull)
        self.assertEqual((decision.labels, decision.problems), (set(labels), problems))


class PullRequest338Tests(OwnerTest):
    """The reviews of pull request 338, as GitHub returned them, one more at each step."""

    def test_labels_after_each_review(self):
        path = ROOT / "tests/fixtures/loop_guard/pr-338.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        reviews = naming_main(data["reviews"])
        whole = rules.pull_from_api(data["pull"], reviews, data["comments"], ci_green=True)
        briefs = {brief["id"]: rules.comment_from_api(brief) for brief in data["briefs"]}
        round_1, round_2, ready = "loop:round-1", "loop:round-2", "loop:ready"
        expected = [
            {round_1},  # loop review: changes
            {round_1, ready},  # loop review: ready
            {round_1},  # the owner asks for changes
            {round_2},  # loop review: changes, blocking 1
            {round_2},  # the owner asks for changes
            {round_2, ready},  # loop review: ready
            {round_2},  # the owner asks for changes
            {round_2, ready},  # loop review: ready
        ]
        self.assertEqual(len(whole.reviews), len(expected))
        for step, labels in enumerate(expected, start=1):
            reviews = whole.reviews[:step]
            pull = replace(whole, reviews=reviews, head=reviews[-1].commit)
            with self.subTest(step=step):
                history = History(main_has_not_moved)
                decision = rules.decide(pull, CONFIG, REPO, briefs.get, history)
                self.assertEqual((decision.labels, decision.problems), (labels, ()))


class NoFalseReadyTests(OwnerTest):
    def test_dismissed_request_still_counts(self):
        pull = pull_of(loop(10), owner(11, "DISMISSED", "", HEAD))
        self.assert_decision(pull)

    def test_review_already_under_way_when_the_owner_asked(self):
        pull = pull_of(owner(10, commit=HEAD), loop(11))
        self.assert_decision(pull)

    def test_request_with_a_pasted_ready_block(self):
        pasted = review_body("ready", "0")
        pull = pull_of(changes(10, "1"), owner(11, body=pasted, commit=HEAD))
        self.assert_decision(pull, "loop:round-1")

    def test_ready_review_older_than_the_request(self):
        self.assert_decision(pull_of(loop(10), owner(11)))

    def test_commit_of_an_earlier_request(self):
        pull = pull_of(owner(9, commit=HEAD), owner(10), loop(11))
        self.assert_decision(pull)


class OwnerRequestTests(OwnerTest):
    def test_owners_come_from_the_two_lists(self):
        config = replace(CONFIG, trusted_authors=["maintainer", "bot"], agent_authors=["bot"])
        ready = replace(loop(10), author="bot", body=review_body("ready", "0"))
        asked = replace(owner(11), author="maintainer")
        pull = pull_of(ready, asked, author="bot", body="")
        history = History(main_has_not_moved)
        decision = rules.decide(pull, config, REPO, COMMENTS.get, history)
        self.assertNotIn("loop:ready", decision.labels)
        self.assertNotIn(rules.UNREADABLE, decision.problems)

    def test_request_whatever_its_text_holds(self):
        for body in ("", "Please change this.", review_body("changes", "4"), "```loop-review"):
            with self.subTest(body=body[:20]):
                pull = pull_of(changes(10, "1"), owner(11, body=body))
                self.assert_decision(pull, "loop:round-1")

    def test_ready_again_from_a_newer_review_of_another_commit(self):
        pull = pull_of(changes(10, "1"), owner(11), loop(12))
        self.assert_decision(pull, "loop:round-1", "loop:ready")

    def test_request_dismissed_before_it_was_answered(self):
        pull = pull_of(changes(10, "1"), owner(11, "DISMISSED", ""))
        self.assert_decision(pull, "loop:round-1")

    def test_request_dismissed_after_it_was_answered(self):
        pull = pull_of(changes(10, "1"), owner(11, "DISMISSED", ""), loop(12))
        self.assert_decision(pull, "loop:round-1", "loop:ready")

    def test_ordinary_words_change_nothing(self):
        for state in ("COMMENTED", "APPROVED"):
            with self.subTest(state=state):
                pull = pull_of(loop(10), owner(11, state, "Do not merge.", HEAD))
                self.assert_decision(pull, "loop:ready")

    def test_owners_other_review_with_a_block_is_read_as_today(self):
        for state in ("COMMENTED", "APPROVED", "DISMISSED"):
            with self.subTest(state=state):
                body = review_body("changes", "2", head_reviewed=OLD)
                pull = pull_of(owner(10, state, body))
                self.assert_decision(pull, "loop:round-1")

    def test_request_before_any_loop_review(self):
        self.assert_decision(pull_of(owner(10)))
        self.assert_decision(pull_of(owner(10), loop(11)), "loop:ready")

    def test_two_requests_in_a_row(self):
        asked = (changes(9, "2"), owner(10, commit=OLDER), owner(11))
        self.assert_decision(pull_of(*asked, loop(12, commit=OLD), head=OLD), "loop:round-1")
        self.assert_decision(pull_of(*asked, loop(12)), "loop:round-1", "loop:ready")

    def test_newest_request_is_the_one_to_answer(self):
        pull = pull_of(owner(9, commit=OLDER), loop(10), owner(11))
        self.assert_decision(pull)

    def test_same_second_is_not_newer(self):
        for reviews in ((owner(10), loop(10)), (loop(10), owner(10))):
            with self.subTest(first=reviews[0].author):
                self.assert_decision(pull_of(*reviews))

    def test_cut_off(self):
        asked = replace(owner(10, "COMMENTED", "Do not merge."), at=CUT_OFF.replace(minute=18))
        asked = replace(asked, at=asked.at.replace(second=59))
        self.assert_decision(pull_of(asked), "loop:not-converging", problems=(rules.UNREADABLE,))
        self.assert_decision(pull_of(replace(asked, at=CUT_OFF)))

    def test_request_before_the_cut_off_is_read_as_today(self):
        early = replace(owner(10), at=CUT_OFF.replace(hour=21))
        self.assert_decision(pull_of(early), "loop:not-converging", problems=(rules.UNREADABLE,))


class LimitsStartAgainTests(OwnerTest):
    def test_third_changes_review_after_a_request_is_a_new_count(self):
        pull = pull_of(changes(9, "3"), changes(10, "2"), owner(11), changes(12, "1"))
        self.assert_decision(pull, "loop:round-3")

    def test_limit_holds_within_one_owner_round(self):
        pull = pull_of(changes(9, "5"), owner(10), *(changes(11 + n, str(3 - n)) for n in range(3)))
        problem = rules.TOO_MANY_ROUNDS.format(changes=3, limit=2)
        self.assert_decision(pull, "loop:round-4", "loop:not-converging", problems=(problem,))

    def test_rise_across_a_request_is_allowed_and_one_after_it_is_not(self):
        across = pull_of(changes(9, "1"), owner(10), changes(11, "3"))
        self.assert_decision(across, "loop:round-2")
        after = replace(across, reviews=(*across.reviews, changes(12, "3")))
        problem = rules.NOT_FALLING.format(before=3, after=3)
        self.assert_decision(after, "loop:round-3", "loop:not-converging", problems=(problem,))

    def test_problems_from_before_a_request_are_dropped(self):
        unreadable = replace(changes(9, "1"), body="No block here.")
        for before, labels in (
            ((unreadable,), ()),
            ((changes(8, "1"), changes(9, "2")), ("loop:round-2",)),
        ):
            with self.subTest(reviews=len(before)):
                self.assert_decision(pull_of(*before, owner(10)), *labels)

    def test_unreadable_review_before_a_request_cannot_block_the_next(self):
        unreadable = replace(changes(9, "1"), body="No block here.", commit=OLDER)
        pull = pull_of(unreadable, owner(10), changes(11, "1"))
        self.assert_decision(pull, "loop:round-1")


class OtherAccountsTests(OwnerTest):
    def test_agents_request_changes_reads_as_today(self):
        refusal = replace(owner(11), author=AGENT)
        self.assert_decision(
            pull_of(loop(10), refusal), "loop:not-converging", problems=(rules.UNREADABLE,)
        )

    def test_agents_cannot_restart_the_count(self):
        pasted = review_body("changes", "3", head_reviewed=OLD)
        refusal = replace(owner(10, body=pasted), author=AGENT)
        pull = pull_of(changes(9, "2"), refusal)
        problem = rules.NOT_FALLING.format(before=2, after=3)
        self.assert_decision(pull, "loop:round-2", "loop:not-converging", problems=(problem,))

    def test_strangers_request_changes_is_ignored(self):
        pull = pull_of(loop(10), replace(owner(11), author="stranger"))
        self.assert_decision(pull, "loop:ready")

    def test_owners_review_leaves_a_pull_request_outside_the_loop_alone(self):
        for author in (OWNER, "stranger"):
            for state in ("CHANGES_REQUESTED", "DISMISSED", "COMMENTED"):
                with self.subTest(author=author, state=state):
                    pull = pull_of(owner(10, state), author=author, body="Fix a typo")
                    self.assertEqual(decide(pull), rules.Decision(frozenset(), (), ()))


if __name__ == "__main__":
    unittest.main()
