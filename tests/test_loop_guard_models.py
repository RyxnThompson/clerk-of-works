"""Tests for the loop guard's notes on which models built and reviewed a pull request."""

import unittest
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest import mock

from tools.loop import roles as session
from tools.loop import start, tokens
from tools.loop_guard import guard, roles, rules

from tests.test_loop_guard_rules import CONFIG, decide, report_body, review_body, series, without

OPENED = datetime(2026, 12, 23, tzinfo=UTC)
OPUS, OPUS_NAME = "claude-opus-5-6", "Claude Opus 5.6"
FABLE = "claude-fable-5-2"
OPUS_ID, FABLE_ID = f"anthropic/{OPUS}", f"anthropic/{FABLE}"
FORMS = (
    "an id such as `maker/model-1.2` or `model-1-2`, or a name such as `Model 1.2`, with its "
    "number and nothing else"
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
        self.assertEqual(["gpt-5", "gemini-5", "gpt-5"], names)

    def test_a_name_that_can_become_another_model_or_is_not_whole_is_unreadable(self):
        for value in (
            "anthropic/opus-latest",
            "maker/model-6-latest-20261101",
            "some-host/claude-opus",
            "openai/",
            "/gpt-6.1",
            "a//gpt-6.1",
            "gpt--6",
            "gpt-6-",
            "6-codex",
            "g\u212apt-6",
            "x/" + "a1" * 49 + "a",
        ):
            with self.subTest(value):
                self.assertIsNone(rules.model_of(value))
        self.assertIsNotNone(rules.model_of("x/" + "a1" * 49))

    def test_every_maker_s_name_is_read_without_knowing_the_maker(self):
        for value, name in {
            "gpt-6.1": "gpt-6-1",
            "openai/gpt 6.1": "gpt-6-1",
            "Opus 5.6": "opus-5-6",
            "some-host/opus-5.6": "opus-5-6",
            "claude-opus-5.6": "claude-opus-5-6",
            "some-host/anthropic.claude-opus-5-6-v1:0": "claude-opus-5-6",
            "eu.anthropic.claude-opus-5-6-20261101-v1:0[1M]": "claude-opus-5-6",
            "gpt_6_20261101": "gpt-6",
            "local/llama:70b": "llama-70b",
            "x/a-v3.0": "a-v3",
            "Model 4.0": "model-4",
            "model-10": "model-10",
        }.items():
            with self.subTest(value):
                self.assertEqual(name, rules.model_of(value))

    def test_two_names_that_may_be_one_model(self):
        for one, other, wanted in (
            ("opus-5-6", OPUS, True),
            ("gpt-6-codex", "host/my-gpt-6-codex", True),
            ("gpt-6", "gpt-6-mini", False),
            ("gpt-6", "my-gpt-60", False),
            ("gpt-6", "mygpt-6", False),
            ("gpt-6", "", False),
            ("", "", False),
        ):
            with self.subTest(one=one, other=other):
                self.assertEqual(wanted, rules.may_be_one(one, other))
                self.assertEqual(wanted, rules.may_be_one(other, one))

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
            "claude-opus-5-\u0666",
            f"{OPUS}[2m]",
            f"{OPUS} [1m]",
            f"{OPUS}[1m][1m]",
            f"{OPUS}[1m]-20261101",
            "",
        )
        for value in values:
            with self.subTest(value):
                self.assert_notes(
                    [malformed("loop-review", "model")], report(), review(OPUS, value)
                )

    def test_other_spellings_are_the_same_model(self):
        for value in (
            "Claude Opus 5-6",
            "claude-opus-5.6",
            "CLAUDE-OPUS-5-6",
            f"{OPUS}[1M]",
            f"{OPUS_NAME}[1m]",
            f"{OPUS_NAME}-20261101",
        ):
            with self.subTest(value):
                self.assert_notes([rules.SAME_MODEL], report(), review(OPUS, value))

    def test_a_shorter_name_or_a_broken_date_is_another_name(self):
        changed = rules.MODEL_CHANGED.format(kind="loop-review")
        self.assert_notes([changed, rules.SAME_MODEL], report(), review(OPUS, "Opus 5.6"))
        for value in (
            f"{OPUS}-2026110",
            f"{OPUS}-202611011",
            f"{OPUS}-12345678",
            f"{OPUS}-20261101-20261101",
        ):
            with self.subTest(value):
                self.assert_notes([changed], report(), review(OPUS, value))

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


def settings(apart="model", **models):
    models = (
        dict.fromkeys(roles.PLAN, "a/plan-1") | {"engineer": OPUS_ID, "reviewer": FABLE_ID} | models
    )
    lines = "".join(f'{role} = "{name}"\n' for role, name in models.items())
    return f'apart = "{apart}"\n[roles]\n{lines}'


class SettingsTests(unittest.TestCase):
    """What the card's own tests run as a program, here part by part."""

    def test_what_makes_the_file_unusable(self):
        for text, why in {
            "x": "it is not TOML",
            'apart = "model"': "its keys must be apart and roles",
            settings("off"): "apart must be one of model, maker, none",
            settings(judge="a/b-1"): "its roles must be planner, challenger, engineer, reviewer",
            settings(engineer="b-1"): "the engineer needs a readable maker/model",
            settings(engineer="a/b 1"): "the engineer needs a readable maker/model",
            settings().replace(f'"{OPUS_ID}"', "6"): "the engineer needs a readable maker/model",
        }.items():
            with self.subTest(why), self.assertRaises(roles.Unusable) as caught:
                roles.load(text)
            self.assertEqual(f"the settings cannot be used ({why})", str(caught.exception))

    def test_how_far_apart_a_pair_is(self):
        for apart, reviewer, found in (
            ("model", OPUS_ID, [roles.SAME_MODEL]),
            ("model", FABLE_ID, []),
            ("maker", OPUS_ID, [roles.SAME_MODEL, roles.SAME_MAKER]),
            ("maker", "host/eu.Anthropic.other-1", [roles.SAME_MAKER]),
            ("maker", "host/us-gov.anthropic.other-1-v1:0", [roles.SAME_MAKER]),
            ("maker", "openai/gpt-6", []),
            ("none", OPUS_ID, []),
        ):
            with self.subTest(apart=apart, reviewer=reviewer):
                chosen = roles.load(settings(apart, reviewer=reviewer))
                self.assertEqual(found, chosen.too_close("reviewer"))
        self.assertEqual([roles.SAME_MODEL], roles.load(settings()).too_close("planner"))

    def test_what_a_brief_says(self):
        block = f"\n\n```loop-start\nengineer: {OPUS_ID}\nreviewer: {FABLE_ID}\n```\n"
        pair = {"engineer": OPUS_ID, "reviewer": FABLE_ID}
        for first, role, models in (
            ("**Brief `brief-264-engineer-start-abc`**", "engineer", pair),
            ("**brief-264-engineer-r0**", "engineer", None),
            ("**brief-264-planner-start-abc**", "planner", None),
            ("**brief-264-r1**", "", None),
            ("**brief-264-engineering-r1**", "", None),
            ("brief-264-engineer-start-abc", "", None),
        ):
            with self.subTest(first):
                self.assertEqual(role, roles.brief_role(first + block))
                self.assertEqual(models, roles.recorded(first + block))
        self.assertIsNone(roles.recorded("**brief-264-engineer-start-abc**" + block * 2))

    def test_the_guard_s_notes(self):
        chosen, blocks = roles.load(settings()), {"loop-report": {"model": FABLE}}
        blocks["loop-review"] = {"model": "Claude Fable 5.2"}
        wanted = roles.NOT_CHOSEN.format(kind="loop-report", role="engineer", unusable="")
        self.assertEqual([wanted], roles.notes(blocks, chosen, lambda block: ""))
        self.assertEqual([], roles.notes({"loop-report": {"model": "best"}}, chosen, str))
        now = " Now the settings cannot be used (x)."
        wanted = [
            roles.NOT_CHOSEN.format(kind=kind, role=role, unusable=now)
            for kind, role in (("loop-report", "engineer"), ("loop-review", "reviewer"))
        ]
        self.assertEqual(wanted, roles.notes(blocks, roles.Unusable("x"), lambda block: ""))

    def test_a_stranger_s_record_chooses_nothing(self):
        text = "**brief-264-engineer-start-abc**\n\n```loop-start\nengineer: x/other-9\n```\n"
        link = "https://github.com/a/b/issues/264#issuecomment-7"
        blocks = {"loop-report": {"model": "other-9", "brief": link}}
        for author, count in ((CONFIG.agent_authors[0], 0), ("stranger", 1)):
            with self.subTest(author):
                brief = rules.Entry(author, OPENED, text)
                notes = guard.model_notes(blocks, CONFIG, {7: brief}.get)
                self.assertEqual(count, len(notes))

    def test_an_older_pull_request_has_no_models_to_judge(self):
        for opened, kinds in ((OPENED, 2), (OPENED.replace(day=22), 0)):
            with self.subTest(opened):
                pull = series(review(), body=report(), created_at=opened)
                self.assertEqual(kinds, len(decide(pull).blocks))

    def test_a_card_s_own_name_for_either_role_must_be_the_settings_one(self):
        chosen = roles.load(settings())
        plain = {"engineer": "settings", "reviewer": "settings"}
        for named, reasons in (
            ({}, []),
            ({"engineer": OPUS, "reviewer": FABLE}, []),
            ({"engineer": "openai/gpt-7"}, ["not the settings' model"]),
            ({"reviewer": "openai/gpt-7"}, ["not the settings' model"]),
        ):
            with self.subTest(named):
                desk = SimpleNamespace(roles_in={"m": chosen}.get)
                card = SimpleNamespace(block=plain | named, desk=desk, merge="m")
                found = start.Card.models.func(card)
                self.assertEqual((chosen.pair("engineer"), reasons), found)

    def test_a_session_hears_every_reason(self):
        def ask(own, text="**brief-264-engineer-r0**", **chosen):
            comment = {"user": {"login": CONFIG.agent_authors[0]}, "body": text}
            comment["created_at"] = "2026-12-26T00:00:00Z"
            desk = SimpleNamespace(
                records=SimpleNamespace(one=lambda what, path: comment),
                config=CONFIG,
                roles_as_of=lambda moment: roles.load(settings(**chosen)),
            )
            return session.check(desk, SimpleNamespace(role="engineer", brief=7, model=own))

        self.assertEqual(("yes:", f"engineer {OPUS_ID}, reviewer {FABLE_ID}"), ask(OPUS))
        both = f"not the model chosen for the engineer ({OPUS_ID}); {roles.SAME_MODEL}"
        self.assertEqual(("no:", both), ask(FABLE, reviewer=OPUS_ID))
        half = f"**brief-264-engineer-start-a**\n\n```loop-start\nengineer: {OPUS_ID}\n```\n"
        self.assertEqual(("no:", "the start record does not name both models"), ask(OPUS, half))

    def test_the_count_knows_every_form_of_a_chosen_name(self):
        for name, shown in {
            "acme/zeta-7[1m]": "zeta-7-1m",
            "acme/eu.acme.zeta-7-v1:0": "eu-acme-zeta-7-v1-0",
            "host/acme.zeta-7": "acme-zeta-7",
        }.items():
            chosen = roles.load(settings(engineer=name))
            with (
                self.subTest(name),
                mock.patch.object(guard, "chosen_models", return_value=chosen),
            ):
                self.assertEqual(shown, tokens._chosen()["zeta-7"])
                self.assertIsNotNone(rules.model_of(shown))


if __name__ == "__main__":
    unittest.main()
