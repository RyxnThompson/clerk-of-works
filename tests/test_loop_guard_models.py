"""Tests for the loop guard's notes on which models built and reviewed a pull request."""

import unittest
from dataclasses import replace
from datetime import UTC, datetime

from tools.loop_guard import rules

from tests.test_loop_guard_rules import CONFIG, decide, report_body, review_body, series, without

OPENED = datetime(2026, 12, 23, tzinfo=UTC)
OPUS, OPUS_NAME = "claude-opus-5-6", "Claude Opus 5.6"
FABLE = "claude-fable-5-2"
FORMS = (
    "an id such as `claude-opus-5-6`, a name such as `Claude Opus 5.6` or `provider/model`, "
    "nothing else"
)


def malformed(kind, key):
    return rules.MALFORMED.format(kind=kind, key=key, want=FORMS)


def report(start=OPUS, model=OPUS):
    return report_body(model_start=start, model=model)


def review(start=FABLE, model=FABLE):
    return review_body("ready", "0", model_start=start, model=model)


class ModelNoteTests(unittest.TestCase):
    def assert_notes(self, expected, body, *reviews, **changes):
        """The notes are exactly these, and the labels and problems are as without the rule."""
        pull = series(*reviews, **({"body": body, "created_at": OPENED} | changes))
        decision = decide(pull)
        self.assertEqual(decision.notes, tuple(expected))
        before = decide(replace(pull, created_at=OPENED.replace(day=22, hour=23)))
        self.assertEqual((decision.labels, decision.problems), (before.labels, before.problems))

    def test_different_models_get_no_note(self):
        self.assert_notes([], report(), review())
        self.assert_notes([], report(OPUS, OPUS_NAME), review("Claude Fable 5.2"))

    def test_same_model_in_either_spelling(self):
        for one in (OPUS, OPUS_NAME):
            for other in (OPUS, OPUS_NAME):
                with self.subTest(report=one, review=other):
                    self.assert_notes([rules.SAME_MODEL], report(one, one), review(other, other))

    def test_versions_and_families_are_told_apart(self):
        for other in ("claude-opus-5", "claude-opus-5-5", "Claude Opus 6.6", "claude-sonnet-5-6"):
            with self.subTest(other):
                self.assert_notes([], report(), review(other, other))

    def test_dated_id_or_1m_suffix_is_the_plain_model(self):
        for written in (f"{OPUS}-20261101", f"{OPUS}[1m]", f"{OPUS}-20261101[1m]"):
            with self.subTest(written):
                self.assert_notes([], report(written, OPUS), review())
                self.assert_notes(
                    [rules.SAME_MODEL], report(written, written), review(OPUS_NAME, OPUS)
                )

    def test_dated_ids_of_different_models_are_told_apart(self):
        self.assert_notes([], report(), review("claude-opus-5-20261101", "claude-opus-5"))
        dated = "claude-opus-4-20250514"
        self.assert_notes([], report(dated, dated), review("claude-opus-4-1", "claude-opus-4-1"))

    def test_provider_and_model_from_any_maker(self):
        same = {
            OPUS: (
                "anthropic/claude-opus-5-6",
                "other-host/anthropic/Claude-Opus-5.6-20261101[1m]",
            ),
            "openai/gpt-6.1": ("other-host/GPT-6-1", "openai/gpt-6.1-2026-11-01", "openai/gpt_6.1"),
        }
        for one, others in same.items():
            for other in others:
                with self.subTest(one=one, other=other):
                    self.assertEqual(rules.model_of(one), rules.model_of(other))
                    self.assert_notes([rules.SAME_MODEL], report(one, one), review(other, one))
        self.assert_notes([], report(), review("openai/gpt-6.1", "openai/gpt-6.1"))
        self.assert_notes(
            [],
            report("openai/gpt-6", "openai/gpt-6"),
            review("openai/gpt-6-mini", "openai/gpt-6-mini"),
        )

    def test_a_dot_before_a_version_is_no_maker(self):
        names = [rules.model_of(f"any/{one}") for one in ("gpt.5", "gemini.5", "maker.gpt-5")]
        self.assertEqual([("gpt-5",), ("gemini-5",), ("gpt-5",)], names)

    def test_claude_in_no_known_form_is_unreadable_and_never_another_model(self):
        for value in (
            "anthropic/opus-latest",
            "some-host/anthropic.claude-opus-5-6-v1:0",
            "some-host/claude-opus",
            "some-host/opus-5.6",
            "gpt-6.1",
            "openai/",
            "/gpt-6.1",
            "openai/gpt 6.1",
        ):
            with self.subTest(value):
                self.assertIsNone(rules.model_of(value))

    def test_model_that_changed_part_way(self):
        in_review, in_report = (
            rules.MODEL_CHANGED.format(kind=kind) for kind in ("loop-review", "loop-report")
        )
        self.assert_notes([in_report], report(OPUS, "Claude Opus 5.5"), review())
        self.assert_notes([in_review], report(), review(FABLE, "claude-fable-5"))
        self.assert_notes([in_review, rules.SAME_MODEL], report(), review(FABLE, OPUS))

    def test_missing_field(self):
        for key in ("model-start", "model"):
            with self.subTest(key):
                body = without(report(), key)
                self.assert_notes([malformed("loop-report", key)], body, review())
                body = without(review(), key)
                self.assert_notes([malformed("loop-review", key)], report(), body)

    def test_report_before_any_review(self):
        self.assert_notes([], report())
        self.assert_notes([malformed("loop-report", "model")], report(model="unknown"))

    def test_anything_else_in_the_value_is_unreadable(self):
        values = (
            "claude-opus-5-6 (started on claude-sonnet-5-6; switched before any code was written)",
            f"`{OPUS}`",
            "Claude Opus 5-6",
            "claude-opus-5.6",
            "CLAUDE-OPUS-5-6",
            "Opus 5.6",
            "claude-opus-5-\u0666",
            f"{OPUS}-2026110",
            f"{OPUS}-202611011",
            f"{OPUS}-12345678",
            f"{OPUS}-20261101-20261101",
            f"{OPUS}[2m]",
            f"{OPUS}[1M]",
            f"{OPUS} [1m]",
            f"{OPUS}[1m][1m]",
            f"{OPUS}[1m]-20261101",
            f"{OPUS_NAME}[1m]",
            f"{OPUS_NAME}-20261101",
            "",
        )
        for value in values:
            with self.subTest(value):
                self.assert_notes(
                    [malformed("loop-review", "model")], report(), review(OPUS, value)
                )

    def test_hostile_value_never_reaches_the_comment(self):
        hostile = "claude-opus-5-6 @everyone <img src=x> [ready](https://evil.example)"
        pull = series(review(hostile, hostile), body=report(hostile, hostile), created_at=OPENED)
        decision = decide(pull)
        expected = [
            malformed(kind, key)
            for kind in ("loop-review", "loop-report")
            for key in ("model-start", "model")
        ]
        self.assertEqual(decision.notes, tuple(expected))

    def test_newest_review_is_the_one_compared(self):
        first = review_body(blocking="1", model_start=OPUS, model=OPUS)
        self.assert_notes([], report(), first, review())

    def test_only_pull_requests_opened_after_the_set_time(self):
        self.assertEqual(CONFIG.exempt_before["model"], OPENED)
        early = datetime(2026, 12, 22, 23, 59, 59, tzinfo=UTC)
        self.assert_notes([], report_body(), review_body("ready", "0"), created_at=early)


if __name__ == "__main__":
    unittest.main()
