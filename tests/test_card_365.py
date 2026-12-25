"""The card for issue #365 (work/365/card.md), as tests. The card is a trial and builds nothing, so
all of these pass today and none is marked. They keep the trial away from main, and they hold that
today's `main-check` lets nothing through a queue.

`main-check` runs as its own process, over a small repository in a temporary folder and a stand-in
for GitHub on this machine, both from the tests of #364. Nothing reaches the network, so all of it
runs on Windows too."""

import json
import re
import unittest
from pathlib import Path

from tests import test_card_364 as base

ROOT = Path(__file__).resolve().parents[1]
TRIAL = "queue-trial"


def block(language: str) -> str:
    """The card's one block in this language, as a person pastes it."""
    text = (ROOT / "work" / "365" / "card.md").read_text(encoding="utf-8")
    found = re.findall(rf"(?ms)^```{language}\n(.*?)^```$", text)
    if len(found) != 1:
        raise AssertionError(f"the card holds {len(found)} {language} blocks, not one")
    return found[0]


class TrialTests(unittest.TestCase):
    def rule(self, kind: str) -> dict:
        found = [one for one in json.loads(block("json"))["rules"] if one["type"] == kind]
        self.assertEqual(1, len(found), f"one {kind} rule")
        return found[0]["parameters"]

    def test_n1_the_ruleset_names_the_trial_branch_and_no_other(self):
        rules = json.loads(block("json"))
        only = {"ref_name": {"include": [f"refs/heads/{TRIAL}"], "exclude": []}}
        self.assertEqual(only, rules["conditions"], "N1: which branches the ruleset is for")
        self.assertEqual(("branch", TRIAL), (rules["target"], rules["name"]), "N1: its name")
        self.assertEqual("active", rules["enforcement"], "N1: a rule that is off shows nothing")
        self.assertEqual([], rules["bypass_actors"], "N1: nobody goes round it")

    def test_n1_the_workflow_starts_only_for_the_trial_branch(self):
        starts = re.findall(r"(?m)^on: (.*)$", block("yaml"))
        wanted = f"{{pull_request: {{branches: [{TRIAL}]}}, merge_group: {{branches: [{TRIAL}]}}}}"
        self.assertEqual([wanted], starts, "N1: what starts it")

    def test_n1_the_queue_asks_every_change_to_pass_and_lands_one_at_a_time(self):
        queue = self.rule("merge_queue")
        wanted = {"merge_method": "SQUASH", "grouping_strategy": "ALLGREEN"}
        wanted |= {"min_entries_to_merge": 1, "max_entries_to_merge": 1}
        self.assertEqual(wanted, {name: queue[name] for name in wanted}, "N1: the queue's settings")
        self.assertGreaterEqual(queue["max_entries_to_build"], 2, "N1: 0 stops the queue")
        # The workflow waits up to 15 minutes in the queue. One that takes longer has failed.
        self.assertGreater(queue["check_response_timeout_minutes"], 25, "N1: time to answer")

    def test_n1_the_trial_asks_for_an_approval_as_main_does(self):
        asked = self.rule("pull_request")
        for name in ("dismiss_stale_reviews_on_push", "require_code_owner_review"):
            self.assertIs(True, asked[name], f"N1: {name}")
        self.assertIs(True, asked["require_last_push_approval"], "N1: the last push is approved")
        self.assertEqual(1, asked["required_approving_review_count"], "N1: one approval")
        self.assertEqual(["squash"], asked["allowed_merge_methods"], "N1: squash only")

    def test_n1_the_required_check_is_the_job_that_the_workflow_runs(self):
        checks = self.rule("required_status_checks")
        names = [one["context"] for one in checks["required_status_checks"]]
        jobs = re.findall(r"(?m)^  (\S+):$", block("yaml").partition("\njobs:\n")[2])
        self.assertEqual(jobs, names, "N1: or the queue waits for a check that never comes")
        self.assertIs(False, checks["strict_required_status_checks_policy"], "N1: no rounds")

    def test_n3_the_workflow_can_only_read_and_keeps_no_sign_in(self):
        text = block("yaml")
        allowed = re.findall(r"(?m)^ *permissions: (.*)$", text)
        self.assertEqual(["{contents: read, pull-requests: read}"], allowed, "N3: permissions")
        self.assertNotIn("write", text, "N3: no right to write anywhere")
        self.assertNotIn("secrets", text, "N3: no secret")
        self.assertIn("persist-credentials: false", text, "N3: git keeps no token")
        used = re.findall(r"uses: (\S+)", text)
        self.assertEqual(1, len(used), "N3: one action")
        ours = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn(f"uses: {used[0]} ", ours, "N3: the one that ci.yml already pins")

    def test_n3_nothing_of_a_pull_request_is_pasted_into_a_command(self):
        for command in re.findall(r"(?ms)run: \|\n(.*?)(?=^      - |\Z)", block("yaml")):
            self.assertNotIn("${{", command, "N3: values reach the shell as variables")

    def test_n1_the_trials_check_fails_on_the_clash_and_only_there(self):
        """Or a change that must be thrown out lands, and Ryan is told the wrong thing."""
        text = block("yaml")
        for word in ("if:", "continue-on-error"):
            self.assertIsNone(re.search(rf"(?m)^ *-? *{word}", text), f"N1: {word} hides a failure")
        last = text.rpartition("run: |\n")[2]
        lines = [line.strip() for line in last.strip().splitlines()]
        wanted = ["wait=240", "if [ -e trial/six ]; then wait=900; fi"]
        wanted += ['if [ "$GITHUB_EVENT_NAME" = merge_group ]; then sleep "$wait"; fi']
        wanted += ["if [ -e trial/one ] && [ -e trial/two ]; then exit 1; fi"]
        self.assertEqual(wanted, lines, "N1: the last step")

    def test_n1_an_agent_may_queue_on_the_trial_branch_only(self):
        text = (ROOT / "work" / "365" / "card.md").read_text(encoding="utf-8")
        leave = f"**Merging this card is Ryan's leave for T5 and T6, on `{TRIAL}` only.**"
        self.assertEqual(1, text.count(leave), "N1: what an agent may do")


class QueueCommitTests(base.CardTests):
    """What today's `main-check` says of a commit that a queue makes from approved work."""

    def setUp(self) -> None:
        super().setUp()
        self.first = self.repo.change({"src/a.py": "b"})
        self.second = self.repo.change({"src/new.py": "c"})

    def queued(self) -> tuple[str, base.GitHub]:
        """Both changes, one commit each on main. Each pull request is approved and has a pass."""
        one = self.repo.change({"src/a.py": "b"}, message="first (#7)")
        both = self.repo.change({"src/new.py": "c"}, parent=one, message="second (#8)")
        github = base.GitHub(self, self.first)
        github.pulls.append(github.pulls[0] | {"number": 8, "head": {"sha": self.second}})
        github.reviews = [base.review("APPROVED", self.first)]
        return both, github

    def test_n2_a_queues_commit_gets_no_check_so_the_queue_waits(self):
        commit, github = self.queued()
        for options in ((), ("--earlier",)):
            with self.subTest(options=options):
                said = self.run_it(commit, github, *options)
                self.assert_nothing_posted("N2", base.NOTHING, said, github)

    def test_n2_a_person_who_starts_it_by_hand_gets_no_pass_either(self):
        commit, github = self.queued()
        said = self.run_it(commit, github, GITHUB_ACTOR=base.PERSON, **base.BY_HAND)
        self.assert_nothing_posted("N2", base.NOTHING, said, github)

    def test_n2_the_change_itself_is_still_judged(self):
        """So that the two above cannot pass because nothing is ever judged."""
        github = base.GitHub(self, self.first)
        self.assert_answer("N2", base.PASSES, self.run_it(self.first, github), github, self.first)


# Its own tests belong to #364, and would run a second time here.
for _name in [name for name in dir(base.CardTests) if name.startswith("test_")]:
    setattr(QueueCommitTests, _name, None)


if __name__ == "__main__":
    unittest.main()
