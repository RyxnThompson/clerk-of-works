"""Tests for the loop guard's rule (tools/loop_guard/rules.py): blocks in, decision out."""

import json
import unittest
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from tools.loop_guard import rules
from tools.loop_guard.history import History

ROOT = Path(__file__).resolve().parent.parent
CONFIG = rules.load_config((ROOT / "tools/loop_guard/config.toml").read_text(encoding="utf-8"))
REPO = "clerk-of-works-org/clerk-of-works"
AGENT = "ryxn-agent"
HEAD = "a" * 40
MAIN = "e" * 40  # main's newest commit, which every commit here holds
BRIEF = f"https://github.com/{REPO}/issues/264#issuecomment-900"
NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)
COMMENTS = {
    900: rules.Entry(AGENT, NOW, "**Brief `brief-264-engineer-r0`** do it", issue=264),
    901: rules.Entry(AGENT, NOW, "**Brief `brief-9-engineer-r0`** other issue", issue=9),
    902: rules.Entry(AGENT, NOW, "Just a comment", issue=264),
    903: rules.Entry("stranger", NOW, "**Brief `brief-264-fake`** mine", issue=264),
    904: rules.Entry(AGENT, NOW, "**Brief `brief-264-fix-r1`** on the PR", issue=500),
}


def block(kind, **fields):
    lines = [f"{key.replace('_', '-')}: {value}" for key, value in fields.items()]
    return "\n".join(["Some prose.", "", f"```{kind}", *lines, "```"])


def review_body(verdict="changes", blocking="1", **extra):
    fields = {
        "pr": 500,
        "issue": 264,
        "head_reviewed": HEAD,
        "main_reviewed": MAIN,
        "verdict": verdict,
        "blocking": blocking,
        "findings": "high=0 medium=0 low=0 nit=0",
        "brief": BRIEF,
    }
    return block("loop-review", **(fields | extra))


def report_body(**extra):
    fields = {"issue": 264, "round": 0, "brief": BRIEF, "guard": "installed from main 006bf98"}
    return block("loop-report", **(fields | extra))


def without(body, key):
    return "\n".join(line for line in body.splitlines() if not line.startswith(f"{key}:"))


def series(*bodies, **changes):
    """A pull request whose reviews are `bodies`, each on its own commit, the last on the head."""
    commits = [f"{number:040x}" for number in range(1, len(bodies))] + [HEAD]
    reviews = tuple(
        rules.Entry(AGENT, NOW.replace(hour=10 + number), body, commit, state="COMMENTED")
        for number, (body, commit) in enumerate(zip(bodies, commits, strict=False))
    )
    pull = rules.Pull(500, AGENT, NOW, HEAD, report_body(), reviews, (), ci_green=True)
    return replace(pull, **changes)


def main_has_not_moved(path):
    """The platform's answer to a read about main, when it has not moved since any commit here."""
    key = "object" if path == "git/ref/heads/main" else "merge_base_commit"
    return {key: {"sha": MAIN}}


def decide(pull, find_comment=COMMENTS.get):
    return rules.decide(pull, CONFIG, REPO, find_comment, History(main_has_not_moved))


def naming_main(reviews):
    """Recorded reviews, from before the field existed, with the main they were made on."""
    named = f"\nmain-reviewed: {MAIN}\nverdict: ready"
    return [one | {"body": one["body"].replace("\nverdict: ready", named)} for one in reviews]


def recorded(number):
    path = ROOT / f"tests/fixtures/loop_guard/pr-{number}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    reviews = naming_main(data["reviews"])
    return rules.pull_from_api(data["pull"], reviews, data["comments"], ci_green=True)


class ConvergenceTests(unittest.TestCase):
    def test_no_review_yet_sets_nothing(self):
        self.assertEqual(decide(series()), rules.Decision(frozenset(), (), ()))

    def test_first_changes_review_is_round_one(self):
        self.assertEqual(
            decide(series(review_body(blocking="3"))),
            rules.Decision(frozenset({"loop:round-1"}), (), ()),
        )

    def test_falling_count_goes_ahead(self):
        decision = decide(series(review_body(blocking="3"), review_body(blocking="1")))
        self.assertEqual(decision, rules.Decision(frozenset({"loop:round-2"}), (), ()))

    def assert_did_not_fall(self, before, after):
        decision = decide(series(review_body(blocking=before), review_body(blocking=after)))
        self.assertEqual(decision.labels, {"loop:round-2", "loop:not-converging"})
        self.assertEqual(decision.problems, (rules.NOT_FALLING.format(before=before, after=after),))

    def test_flat_count_is_not_converging(self):
        self.assert_did_not_fall("2", "2")

    def test_rising_count_is_not_converging(self):
        self.assert_did_not_fall("1", "2")

    def test_counts_compare_as_numbers_not_text(self):
        decision = decide(series(review_body(blocking="10"), review_body(blocking="9")))
        self.assertEqual(decision.labels, {"loop:round-2"})

    def test_third_changes_review_is_not_converging_even_when_falling(self):
        pull = series(*(review_body(blocking=count) for count in ("3", "2", "1")))
        decision = decide(pull)
        self.assertEqual(decision.labels, {"loop:round-3", "loop:not-converging"})
        self.assertEqual(decision.problems, (rules.TOO_MANY_ROUNDS.format(changes=3, limit=2),))

    def test_ready_with_green_ci_on_the_head(self):
        decision = decide(series(review_body(blocking="1"), review_body("ready", "0")))
        self.assertEqual(
            decision, rules.Decision(frozenset({"loop:round-1", "loop:ready"}), (), ())
        )

    def test_ready_waits_for_ci(self):
        decision = decide(series(review_body("ready", "0"), ci_green=False))
        self.assertEqual(decision, rules.Decision(frozenset(), (), ()))

    def test_ready_for_an_older_commit_is_not_ready(self):
        decision = decide(series(review_body("ready", "0"), head="b" * 40))
        self.assertEqual(decision.labels, frozenset())

    def test_strangers_review_is_ignored(self):
        pull = series(review_body("ready", "0"))
        stranger = replace(pull.reviews[0], author="stranger")
        self.assertEqual(decide(replace(pull, reviews=(stranger,))).labels, frozenset())

    def test_empty_replies_and_approvals_are_not_rounds(self):
        pull = series(review_body(blocking="1"), "", "Looks good, merging.")
        approval = replace(pull.reviews[2], state="APPROVED")
        decision = decide(replace(pull, reviews=(*pull.reviews[:2], approval)))
        self.assertEqual(decision.labels, {"loop:round-1"})


class StrictParseTests(unittest.TestCase):
    def assert_unreadable(self, *bodies):
        decision = decide(series(*bodies))
        self.assertIn("loop:not-converging", decision.labels)
        self.assertNotIn("loop:ready", decision.labels)
        self.assertEqual(decision.problems[0], rules.UNREADABLE)

    def test_missing_block(self):
        self.assert_unreadable("Verdict: ready. No blockers.")

    def test_unreadable_verdict_from_pr_263(self):
        self.assert_unreadable(review_body("meets step 1; no blockers", "0"))

    def test_verdict_must_match_exactly(self):
        for verdict in ("Ready", "ready.", "`ready`", "ready for Ryan", "changes needed", ""):
            with self.subTest(verdict=verdict):
                self.assert_unreadable(review_body(verdict, "0"))

    def test_blocking_must_be_a_whole_number(self):
        for blocking in (
            "none",
            "1.5",
            "-1",
            "+1",
            "0 (none)",
            "one",
            "",
            "\u0661",
            "00",
            "9" * 5000,
        ):
            with self.subTest(blocking=blocking[:10]):
                self.assert_unreadable(review_body("changes", blocking))

    def test_missing_verdict_or_blocking(self):
        for key in ("verdict", "blocking"):
            with self.subTest(key=key):
                self.assert_unreadable(without(review_body("ready", "0"), key))

    def test_malformed_round(self):
        self.assert_unreadable(review_body("ready", "0", round="build step 1"))

    def test_repeated_strict_field(self):
        body = review_body("changes", "0").replace("blocking: 0", "blocking: 0\nverdict: ready")
        self.assert_unreadable(body)

    def test_two_blocks_in_one_review(self):
        self.assert_unreadable(review_body("changes", "2") + "\n" + review_body("ready", "0"))

    def test_ready_with_blockers_contradicts_itself(self):
        self.assert_unreadable(review_body("ready", "2"))

    def test_block_shown_inside_another_fence_does_not_count(self):
        quoted = "````text\n" + review_body("ready", "0") + "\n````"
        self.assert_unreadable(quoted)

    def test_windows_line_endings_are_read(self):
        body = review_body("ready", "0").replace("\n", "\r\n")
        self.assertEqual(decide(series(body)).labels, {"loop:ready"})

    def test_unreadable_earlier_review_cannot_show_a_fall(self):
        decision = decide(series("no block here", review_body(blocking="1")))
        self.assertEqual(decision.labels, {"loop:round-1", "loop:not-converging"})
        self.assertEqual(decision.problems, (rules.PREVIOUS_UNREADABLE,))

    def test_new_review_of_the_same_commit_corrects_an_unreadable_one(self):
        pull = series("no block here", review_body("ready", "0"))
        first = replace(pull.reviews[0], commit=HEAD)
        decision = decide(replace(pull, reviews=(first, pull.reviews[1])))
        self.assertEqual(decision, rules.Decision(frozenset({"loop:ready"}), (), ()))

    def test_comment_corrects_an_unreadable_review_of_the_same_commit(self):
        fix = rules.Entry(AGENT, NOW.replace(hour=20), review_body("ready", "0"))
        pull = series(review_body("fine", "0"), comments=(fix,))
        self.assertEqual(decide(pull), rules.Decision(frozenset(), (), ()))
        other = replace(fix, body=review_body(blocking="1", head_reviewed="b" * 40))
        self.assertEqual(
            decide(replace(pull, comments=(other,))).problems, (rules.PREVIOUS_UNREADABLE,)
        )

    def test_block_inside_an_html_comment_is_not_read(self):
        block = review_body("ready", "0").partition("\n\n")[2]
        for body in (
            f"<!--\n{block}\n-->",
            f"  <!-- note\n\n{block}\n\n-->\nDone.",
            f"<!--\n{block}",
        ):
            with self.subTest(body=body[:12]):
                self.assert_unreadable(body)

    def test_html_comment_shown_in_a_fence_hides_nothing(self):
        body = "```html\n<!--\n```\n" + review_body("ready", "0")
        self.assertEqual(decide(series(body)).labels, {"loop:ready"})

    def test_block_after_an_html_comment_is_read(self):
        body = "<!-- one line -->\n<!--\ntwo\n-->\n" + review_body("ready", "0")
        self.assertEqual(decide(series(body)).labels, {"loop:ready"})

    def test_inline_code_does_not_open_a_fence(self):
        body = "```foo``` is the option\n" + review_body("ready", "0")
        self.assertEqual(decide(series(body)).labels, {"loop:ready"})

    def test_a_line_with_text_does_not_close_a_fence(self):
        quoted = "```text\n```python\n```loop-review\nverdict: ready\nblocking: 0\n```"
        self.assert_unreadable(quoted)


class ReadyTests(unittest.TestCase):
    """Ways a pull request must not be marked ready."""

    def assert_not_ready(self, pull, *labels):
        self.assertEqual(decide(pull).labels, set(labels))

    def test_block_that_names_another_commit(self):
        # The engineer pushed while the review was being written.
        self.assert_not_ready(series(review_body("ready", "0", head_reviewed="b" * 40)))

    def test_block_that_names_no_commit(self):
        for body in (
            without(review_body("ready", "0"), "head-reviewed"),
            review_body("ready", "0", head_reviewed=""),
            review_body("ready", "0", head_reviewed="a"),
        ):
            with self.subTest(body=body):
                self.assert_not_ready(series(body))

    def test_comment_never_gives_ready(self):
        # GitHub records no commit for a comment, so only its own text names one.
        for head in (HEAD, "a" * 7):
            comment = rules.Entry(AGENT, NOW, review_body("ready", "0", head_reviewed=head))
            with self.subTest(head=head):
                self.assert_not_ready(series(comments=(comment,)))

    def test_review_github_recorded_on_another_commit(self):
        # Its block names the head, but GitHub's own record does not.
        pull = series(review_body("ready", "0"))
        elsewhere = replace(pull.reviews[0], commit="b" * 40)
        self.assert_not_ready(replace(pull, reviews=(elsewhere,)))

    def test_push_after_a_ready_review(self):
        pull = series(review_body("ready", "0"))
        self.assert_not_ready(pull, "loop:ready")
        self.assert_not_ready(replace(pull, head="c" * 40))

    def test_ready_after_a_count_that_did_not_fall_still_needs_a_person(self):
        for before, after in (("1", "2"), ("2", "2")):
            with self.subTest(before=before, after=after):
                pull = series(
                    review_body(blocking=before),
                    review_body(blocking=after),
                    review_body("ready", "0"),
                )
                self.assert_not_ready(pull, "loop:round-2", "loop:not-converging")
                decision = decide(pull)
                problem = rules.NOT_FALLING.format(before=before, after=after)
                self.assertEqual(decision.problems, (problem,))
                self.assertIn(rules.NEEDS_PERSON, decision.comment)

    def test_reviews_in_the_same_second_go_to_the_safe_side(self):
        ready, one, two = (
            review_body("ready", "0"),
            review_body(blocking="1"),
            review_body(blocking="2"),
        )
        stopped = {"loop:round-1", "loop:not-converging"}
        for bodies, labels in (
            ((ready, one), stopped),
            ((one, two), {"loop:round-2", "loop:not-converging"}),
            ((one, "no block"), stopped),
        ):
            pull = series(*bodies)
            tied = tuple(replace(review, at=NOW, commit=HEAD) for review in pull.reviews)
            for reviews in (tied, tied[::-1]):
                with self.subTest(labels=labels, reviews=reviews):
                    self.assert_not_ready(replace(pull, reviews=reviews), *labels)

    def test_short_commit_id_of_the_head(self):
        pull = series(review_body("ready", "0", head_reviewed="a" * 7))
        self.assert_not_ready(pull, "loop:ready")

    def test_dismissed_review(self):
        pull = series(review_body("ready", "0"))
        dismissed = replace(pull.reviews[0], state="DISMISSED")
        self.assert_not_ready(replace(pull, reviews=(dismissed,)))

    def test_later_request_for_changes_without_a_block(self):
        pull = series(review_body("ready", "0"), "")
        refusal = replace(pull.reviews[1], state="CHANGES_REQUESTED")
        self.assert_not_ready(
            replace(pull, reviews=(pull.reviews[0], refusal)), "loop:not-converging"
        )

    def test_ready_after_the_round_limit_still_needs_a_person(self):
        pull = series(
            *(review_body(blocking=n) for n in ("4", "3", "2")), review_body("ready", "0")
        )
        self.assert_not_ready(pull, "loop:round-3", "loop:not-converging")

    def test_newer_review_posted_as_a_comment(self):
        # The review of pull request 270 was posted this way.
        later = rules.Entry(AGENT, NOW.replace(hour=20), review_body(blocking="9"))
        pull = series(review_body("ready", "0"), comments=(later,))
        self.assert_not_ready(pull, "loop:round-1", "loop:not-converging")

    def test_review_block_shown_in_a_brief(self):
        brief = rules.Entry(AGENT, NOW, "**Brief `brief-1`**\n" + review_body("ready", "0"))
        self.assert_not_ready(series(comments=(brief,)))

    def test_reviews_are_read_in_time_order(self):
        pull = series(review_body("ready", "0"), review_body(blocking="1"))
        self.assert_not_ready(
            replace(pull, reviews=pull.reviews[::-1]), "loop:round-1", "loop:not-converging"
        )


class OtherFieldTests(unittest.TestCase):
    def test_format_drift_is_a_note_not_an_escalation(self):
        body = review_body(
            "ready",
            "0",
            findings="high 0, medium 0, low 2, nit 2",
            round=1,
            base="7458270",
            follow_ups="5 (one; two)",
            clerk_caught_8aa9b3e="false block",
        )
        decision = decide(series(body))
        self.assertEqual(decision.labels, {"loop:ready"})
        self.assertEqual(decision.problems, ())
        note = rules.MALFORMED.format(
            kind="loop-review", key="findings", want="`high=0 medium=0 low=0 nit=0`"
        )
        self.assertEqual(decision.notes, (note,))

    def test_untrusted_text_never_reaches_the_comment(self):
        marker = "@everyone <img src=x>"
        body = review_body(marker, marker, findings=marker, brief=marker, issue=marker)
        decision = decide(series(body, body=report_body(brief=marker, guard=marker, round=marker)))
        self.assertEqual(len(decision.problems), 3)
        self.assertEqual(len(decision.notes), 4)
        self.assertNotIn("everyone", decision.comment)
        self.assertNotIn("<img", decision.comment)


class BriefLinkTests(unittest.TestCase):
    def assert_escalated(self, reason, **changes):
        decision = decide(series(**changes))
        self.assertEqual(decision.labels, {"loop:escalated"})
        self.assertEqual(decision.problems, (rules.BRIEF.format(kind="loop-report", why=reason),))

    def test_valid_link_on_the_issue_or_the_pull_request(self):
        on_pull = f"https://github.com/{REPO}/pull/500#issuecomment-904"
        old_name = BRIEF.replace(REPO, "RyxnThompson/clerk-of-works")
        for link in (BRIEF, on_pull, old_name):
            with self.subTest(link=link):
                self.assertEqual(decide(series(body=report_body(brief=link))).problems, ())

    def test_missing_field(self):
        self.assert_escalated(rules.NO_LINK, body=without(report_body(), "brief"))

    def test_unreadable_link(self):
        for link in ("in the chat", BRIEF + " (see there)", BRIEF.replace("https", "http")):
            with self.subTest(link=link):
                self.assert_escalated(rules.NO_LINK, body=report_body(brief=link))

    def test_comment_that_does_not_exist(self):
        link = BRIEF.replace("900", "999")
        self.assert_escalated(rules.NO_COMMENT, body=report_body(brief=link))

    def test_comment_on_another_issue(self):
        link = f"https://github.com/{REPO}/issues/9#issuecomment-901"
        self.assert_escalated(rules.ELSEWHERE, body=report_body(brief=link))

    def test_link_that_names_this_issue_for_another_issues_comment(self):
        link = BRIEF.replace("900", "901")
        self.assert_escalated(rules.ELSEWHERE, body=report_body(brief=link))

    def test_comment_in_another_repository(self):
        link = BRIEF.replace(REPO, "someone/else")
        self.assert_escalated(rules.ELSEWHERE, body=report_body(brief=link))

    def test_comment_that_is_not_a_brief(self):
        link = BRIEF.replace("900", "902")
        self.assert_escalated(rules.NOT_A_BRIEF, body=report_body(brief=link))

    def first_line_is_a_brief(self, line):
        comment = rules.Entry(AGENT, NOW, line + "\nDo it.", issue=264)
        return not decide(series(), {900: comment}.get).problems

    def test_both_styles_of_brief_header(self):
        for line in (
            "**Brief `brief-264-engineer-r0-20261221-2316`** (Ryan's go-ahead)",
            "**brief-264-r1** (fix round 1, engineer)",
            "**brief-264-review-r0** (reviewer, round 0)",
            "**Brief `brief-264s5-reviewer-r0-20261220-2218`**: REVIEWER",
        ):
            with self.subTest(line=line):
                self.assertTrue(self.first_line_is_a_brief(line))

    def test_first_line_without_a_bold_brief_id(self):
        for line in (
            "**Brief** for the engineer",
            "**Brief `264-engineer-r0`**",
            "brief-264-r1 (not bold)",
            "**brief-264**",
            "**brief-engineer-r0**",
            "Intro\n**brief-264-r1**",
            "**ENGINEER, `brief-293-r1`: stopped before writing.**",
            "**brief-293-r1, addendum: tests never count.**",
        ):
            with self.subTest(line=line):
                self.assertFalse(self.first_line_is_a_brief(line))

    def test_brief_id_for_another_issue(self):
        for line in ("**brief-999-r1** (engineer)", "**Brief `brief-2640-engineer-r0`**"):
            comment = rules.Entry(AGENT, NOW, line, issue=264)
            decision = decide(series(), {900: comment}.get)
            with self.subTest(line=line):
                problem = rules.BRIEF.format(kind="loop-report", why=rules.OTHER_ISSUE)
                self.assertEqual(decision.problems, (problem,))

    def test_brief_written_by_a_stranger(self):
        link = BRIEF.replace("900", "903")
        self.assert_escalated(rules.NOT_TRUSTED, body=report_body(brief=link))

    def test_review_block_is_checked_too(self):
        decision = decide(series(without(review_body(), "brief")))
        self.assertEqual(decision.labels, {"loop:round-1", "loop:escalated"})
        problem = rules.BRIEF.format(kind="loop-review", why=rules.NO_LINK)
        self.assertEqual(decision.problems, (problem,))

    def test_agents_pull_request_with_no_loop_block_is_escalated(self):
        decision = decide(series(body="Just a description"))
        self.assertEqual(decision.labels, {"loop:escalated"})
        self.assertEqual(decision.problems, (rules.NO_REPORT,))
        self.assertEqual(decision.notes, ())

    def test_newest_report_wins_and_a_brief_is_not_a_report(self):
        older = rules.Entry(AGENT, NOW.replace(hour=10), report_body())
        brief = rules.Entry(
            AGENT, NOW.replace(hour=11), "**Brief `brief-1`**\n" + report_body(brief="")
        )
        pull = series(body=report_body(brief=""), comments=(older, brief))
        self.assertEqual(decide(pull), rules.Decision(frozenset(), (), ()))

    def test_newest_report_is_by_time_and_from_a_trusted_account(self):
        good = rules.Entry(AGENT, NOW.replace(hour=12), report_body())
        bad = rules.Entry(AGENT, NOW.replace(hour=11), report_body(brief=""))
        stranger = rules.Entry("stranger", NOW.replace(hour=13), report_body(brief=""))
        for comments in ((good, bad, stranger), (stranger, bad, good)):
            with self.subTest(authors=[comment.author for comment in comments]):
                self.assertEqual(decide(series(comments=comments)).labels, frozenset())

    def test_brief_in_the_older_style_is_not_a_report(self):
        brief = rules.Entry(AGENT, NOW, "**brief-297-r1** (now)\n" + report_body(brief=""))
        self.assertEqual(decide(series(comments=(brief,))).labels, frozenset())

    def test_exempt_pull_request(self):
        opened = datetime(2026, 12, 20, 22, 26, 59, tzinfo=UTC)
        self.assertEqual(decide(series(body="", created_at=opened)).labels, frozenset())
        opened = opened.replace(minute=27, second=0)
        self.assertEqual(decide(series(body="", created_at=opened)).labels, {"loop:escalated"})

    def test_other_accounts_pull_request_with_no_loop_block_gets_nothing(self):
        for author in ("RyxnThompson", "dependabot[bot]", "stranger"):
            for review in ("Thanks, merging soon.", ""):
                with self.subTest(author=author, review=review):
                    pull = series(review, author=author, body="Fix a typo")
                    self.assertEqual(decide(pull), rules.Decision(frozenset(), (), ()))

    def test_other_accounts_pull_request_with_a_loop_block_is_judged(self):
        reported = series(author="RyxnThompson", body=report_body(brief=""))
        self.assertEqual(decide(reported).labels, {"loop:escalated"})
        counts = [review_body(blocking="1"), review_body(blocking="2")]
        reviewed = decide(series(*counts, author="RyxnThompson", body="No report"))
        self.assertEqual(reviewed.labels, {"loop:round-2", "loop:not-converging"})


class GuardLineTests(unittest.TestCase):
    def notes(self, **changes):
        decision = decide(series(**changes))
        self.assertEqual((decision.labels, decision.problems), (frozenset(), ()))
        return decision.notes

    def test_installed_from_main(self):
        for guard in ("installed from main 006bf98", "installed from main " + "0" * 40):
            with self.subTest(guard=guard):
                self.assertEqual(self.notes(body=report_body(guard=guard)), ())

    def test_missing_line_is_a_comment_only(self):
        self.assertEqual(self.notes(body=without(report_body(), "guard")), (rules.GUARD,))

    def test_branch_copy_is_a_comment_only(self):
        copies = (
            "branch copy, .venv/bin/clerk",
            "clerk 0.8.0, installed from this branch (mise run setup)",
            "should be installed from main, but ran the branch copy",
            "never installed from main",
            "installed from main",
            "installed from main? no, the branch copy",
            "installed from main 006bf98, then the branch copy",
            "clerk 0.8.0, installed from main 006bf98",
            "not installed from main",
            "installed from main-fixes",
            "installed from maintenance",
        )
        for guard in copies:
            with self.subTest(guard=guard):
                self.assertEqual(self.notes(body=report_body(guard=guard)), (rules.GUARD,))

    def test_exempt_pull_request(self):
        body = report_body(guard="branch copy")
        opened = datetime(2026, 12, 21, 20, 35, 59, tzinfo=UTC)
        self.assertEqual(self.notes(body=body, created_at=opened), ())
        opened = opened.replace(minute=36, second=0)
        self.assertEqual(self.notes(body=body, created_at=opened), (rules.GUARD,))


class RecordedReviewTests(unittest.TestCase):
    """The reviews of 20 December, as GitHub returned them."""

    def test_issue_239_reviews_have_no_block_so_go_to_a_person_from_the_first(self):
        # Agents opened these from Ryan's account, so they are replayed as an agent's.
        first, *others = (replace(recorded(n), author=AGENT) for n in (252, 255, 258))
        for pull in (replace(first, reviews=first.reviews[:1]), first, *others):
            with self.subTest(pull=pull.number, reviews=len(pull.reviews)):
                decision = decide(pull)
                self.assertEqual(decision.labels, {"loop:not-converging"})
                self.assertEqual(decision.problems, (rules.UNREADABLE,))

    def test_issue_239_reviews_as_a_persons_get_nothing(self):
        for number in (252, 255, 258):
            with self.subTest(pull=number):
                self.assertEqual(decide(recorded(number)), rules.Decision(frozenset(), (), ()))

    def test_issue_239_counts_stop_on_the_review_of_the_second_fix_round(self):
        # Blockers each review of #252 listed in prose, written as today's block.
        bodies = [review_body(blocking=count) for count in ("2", "1", "2")]
        labels = [decide(series(*bodies[:rounds])).labels for rounds in (1, 2, 3)]
        stopped = {"loop:round-3", "loop:not-converging"}
        self.assertEqual(labels, [{"loop:round-1"}, {"loop:round-2"}, stopped])

    def test_pr_263_is_unreadable_until_its_correcting_comment(self):
        pull = recorded(263)
        self.assertEqual(decide(replace(pull, comments=())).labels, {"loop:not-converging"})
        self.assertEqual(decide(pull).labels, frozenset())  # a comment never gives ready

    def test_prs_262_and_265_are_ready_with_a_note_on_findings(self):
        for number, notes in ((262, 1), (265, 1)):
            with self.subTest(pull=number):
                decision = decide(recorded(number))
                self.assertEqual(decision.labels, {"loop:ready"})
                self.assertEqual((decision.problems, len(decision.notes)), ((), notes))


if __name__ == "__main__":
    unittest.main()
