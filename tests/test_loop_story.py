"""Tests for what the cards of #347 and #362 leave to the build (tools/loop/story.py).

They use the recorded stories and the forgeries of tests/test_card_347.py, but run the command in
this process, so that a world may hold more than one pull request of an issue."""

import base64
import copy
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
    POLICY_FILE,
    RELEASE,
    REPO,
    WEB,
    World,
)
from tests.test_loop_guard_rules import CONFIG, review_body

SECOND = "2026-12-22T21:00:00Z"
FIRST_CARD = f"yes, {OWNER} approved PR #338 at 2026-12-22 19:51:44, commit {FINAL[:7]}"
EARLY = "before 2026-12-21 22:19:00, when agents used that account too"
CHANGE = "2654f15"  # the final commit of PR #345, the change of #342
POLICY, UPLOAD = "Gate policy", "Approval to release"
LABELS = (POLICY, ASKED, BUILD, CARD, MERGE, UPLOAD, RELEASE, EDITS)
GATES = (BUILD, MERGE, UPLOAD)
FIELDS = (
    "policy",
    "decided by",
    "written by",
    "plan approved by",
    "version approved by",
    "changed by a person",
    "rests on",
)
NO_RECORD = ["  policy: not read, person", *[f"  {name}: not read" for name in FIELDS[1:]]]
NOTHING_READ = ["Gate policy: not read, treated as person", f"{ASKED}: not read"]
NOTHING_READ += [f"{BUILD}: not read", *NO_RECORD, f"{CARD}: not read"]
NOTHING_READ += [f"{MERGE}: not read", *NO_RECORD, f"{UPLOAD}: not read", *NO_RECORD]
NOTHING_READ += [f"{RELEASE}: not read", f"{EDITS}: not read"]


class GitHub(card.GitHub):
    """The card's stand-in, with every pull request that a test adds."""

    def _pulls(self):
        answers = self.world["answers"].items()
        return [found for path, found in answers if re.fullmatch(r"pulls/\d+", path)]

    def _content(self, path, ref):
        """A pull request's final commit holds what its merge put on main, or what `at` says."""
        if ref in self.world.get("at", {}):
            return self.world["at"][ref]
        merges = {one["head"]["sha"]: one["merge_commit_sha"] for one in self._pulls()}
        return super()._content(path, merges.get(ref) or ref)

    def _commit(self, ref):
        """With what it did to each file, as GitHub says."""
        found = super()._commit(ref)
        for file in found.get("files", []):
            versions = self.world["contents"][file["filename"]]
            left = next(one["answer"] for one in versions if one["since"] == found["sha"])
            file["status"] = "removed" if left is None else "modified"
        return found


class Told:
    def __init__(self, code, out):
        self.code, self.lines = code, out.splitlines()
        self.answers, self.records, record = {}, {}, {}
        for line in self.lines[1:]:
            label, _, value = line.partition(": ")
            if label in LABELS:
                self.answers[label] = value
                record = self.records[label] = {}
            elif line.startswith("  "):
                record[label.strip()] = value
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
            page, size = int(query.get("page", 1)), int(query["per_page"])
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


def policy(world, text, since=-1, path=POLICY_FILE):
    """A version of the policy file, newer than those the world has. None removes the file.
    `since` is the place of its commit on main: 0 is the newest, -1 the oldest."""
    file = None
    if text is not None:
        file = {"encoding": "base64", "content": base64.b64encode(text.encode()).decode()}
    versions = world.data["contents"].setdefault(path, [])
    if since == -1:
        versions.clear()
    versions.insert(0, {"since": world.data["commits"][since]["sha"], "answer": file})
    return world


def owned_by(owner):
    gates = "".join(f'{gate} = "person"\n' for gate in ("plan", "merge", "release"))
    return f'owner = "{owner}"\n[gates]\n{gates}'


def second(world, first, login, at=SECOND):
    """Pull request #360, merged as the newest commit on main: a copy of the world's own, with a
    final commit of its own. The owner approved it a minute before."""
    answers = world.answers
    for path in [path for path in answers if re.match(rf"(pulls|issues)/{world.number}\b", path)]:
        text = json.dumps(answers[path]).replace(first, "b" * 40)
        answers[path.replace(str(world.number), "360")] = json.loads(text)
    answers["pulls/360"].update(
        number=360, html_url=f"{WEB}/pull/360", merged_at=at, merge_commit_sha=LATER
    )
    answers["pulls/360"]["merged_by"] = {"login": login}
    answers["pulls/360"]["head"]["ref"] = "second"
    for review in answers["pulls/360/reviews"]:
        if review["state"] == "APPROVED":
            review["submitted_at"] = "2026-12-22T20:59:00Z"
    return world.commit()


def second_card(login, text="# Card for #335, second version\n"):
    """Pull request #360 puts a new version of #335's card on main."""
    return second(World(335), FINAL, login).card(text)


def named(number, at="2026-12-22T19:55:00Z"):
    """The issue's timeline says that the pull request names it."""
    source = {
        "number": number,
        "html_url": f"{WEB}/pull/{number}",
        "pull_request": {"merged_at": None},
    }
    event = {"event": "cross-referenced", "actor": {"login": AGENT}, "created_at": at}
    return event | {"source": {"issue": source}}


def uploaded(world, state="approved", tag="v0.9.0", queued=("2026-12-23T10:05:00Z",)):
    """Release v0.9.0 of the change, and the owner's answer to its upload in run 71."""
    world.released("v0.9.0", CHANGE_MERGE, "2026-12-23T10:00:00Z", by=AGENT)
    run = {"id": 71, "path": ".github/workflows/release.yml", "head_branch": tag}
    run |= {"head_sha": CHANGE_MERGE, "html_url": f"{WEB}/actions/runs/71"}
    run |= {"created_at": "2026-12-23T10:00:02Z", "updated_at": "2026-12-23T10:06:00Z"}
    world.answers["actions/runs"] = {"total_count": 1, "workflow_runs": [run]}
    said = {"user": {"login": OWNER}, "state": state, "environments": [{"name": "pypi"}]}
    world.answers["actions/runs/71/approvals"] = [said]
    world.answers["deployments"] = [{"id": 5}]
    old = "https://github.com/someone/former/actions/runs/71"  # the repository's older name
    statuses = [{"state": "queued", "created_at": at, "log_url": f"{old}/job/1"} for at in queued]
    others = [
        {"state": "queued", "created_at": "2026-12-20T09:00:00Z", "log_url": f"{old}8/job/1"},
        {"state": "queued", "created_at": "2026-12-20T09:00:00Z", "log_url": ""},
        {"state": "waiting", "created_at": "2026-12-20T09:00:00Z", "log_url": f"{old}/job/1"},
    ]
    world.answers["deployments/5/statuses"] = statuses + others
    return world


def without_approval(world, number):
    reviews = world.answers[f"pulls/{number}/reviews"]
    reviews[:] = [one for one in reviews if one["state"] != "APPROVED"]
    return world


class SecondVersionTests(unittest.TestCase):
    """The newest version that the owner approved is the approved one, whoever merged it."""

    def test_the_owner_approves_a_second_version(self):
        for login in (OWNER, AGENT):
            told = tell(second_card(login))
            self.assertEqual(
                told.answers[BUILD],
                f"yes, {OWNER} approved PR #360 at 2026-12-22 20:59:00, commit bbbbbbb; "
                "PR #338: yes",
            )
            self.assertEqual(told.answers[CARD], "as approved")
            self.assertEqual((told.code, told.failed), (0, []))

    def test_a_second_version_merged_without_approval(self):
        for login in (OWNER, AGENT):
            told = tell(without_approval(second_card(login), 360))
            self.assertEqual(told.answers[BUILD], f"{FIRST_CARD}; PR #360: missing")
            self.assertEqual(told.answers[CARD], "changed")

    def test_neither_version_approved(self):
        world = without_approval(without_approval(second_card(AGENT), 360), 338)
        self.assertEqual(
            tell(world).answers[BUILD],
            f"missing, PR #360, {AGENT} merged it at 2026-12-22 21:00:00 as ddddddd, "
            "which is not approval, merged by its author; PR #338: missing",
        )

    def test_a_version_that_could_not_be_read_comes_before_one_not_approved(self):
        world = without_approval(second_card(AGENT), 360)
        for review in world.reviews:
            if review["state"] == "APPROVED":
                review["state"] = "DISMISSED"  # and no event says what it was
        told = tell(world)
        self.assertEqual(told.answers[BUILD], "not read, PR #338; PR #360: missing")
        self.assertEqual(told.answers[CARD], "not read")
        self.assertEqual(told.records[BUILD]["changed by a person"], "not read")
        self.assertEqual(told.code, wait.COULD_NOT_READ)

    def test_an_open_version_that_is_approved_counts_and_is_not_on_main(self):
        world = second_card(AGENT)
        world.data["commits"].pop(0)
        world.data["contents"][CARD_FILE].pop(0)
        gone = {"state": "open", "merged_at": None, "merge_commit_sha": None}
        world.answers["pulls/360"].update(gone, merged=False, merged_by=None)
        world.timeline.append(named(360))
        world.data["at"] = {"b" * 40: {"sha": "1" * 40}}
        told = tell(world)
        self.assertEqual(
            told.answers[BUILD],
            f"yes, {OWNER} approved PR #360 at 2026-12-22 20:59:00, commit bbbbbbb, "
            "not merged yet; PR #338: yes",
        )
        self.assertEqual(told.answers[CARD], "changed")
        world.answers["pulls/360"]["base"] = {"ref": "release"}  # not for main
        self.assertEqual(tell(world).answers[BUILD], FIRST_CARD)

    def test_a_card_that_left_main_is_changed(self):
        self.assertEqual(tell(World(335).commit().card(None)).answers[CARD],
                         "changed, it is no longer there")  # fmt: skip


class OwnerTests(unittest.TestCase):
    """N1 and N4: the owner is the one the gate policy names, and there must be exactly one."""

    def test_no_owner_or_two_gives_no_yes(self):
        released = World(342).released("v0.9.0", CHANGE_MERGE, "2026-12-23T10:00:00Z")
        no_owner = "it names no owner, or one that agents use"
        for text, why in (
            (owned_by(AGENT), no_owner),
            (owned_by(AGENT.upper()), no_owner),
            (owned_by("  "), no_owner),
            (f'owner = ["{OWNER}", "other"]', no_owner),
            ("[gates]", no_owner),
            ("owner: other", "it is not a TOML file"),
            (None, ""),
        ):
            for world in (World(335), copy.deepcopy(released)):
                with self.subTest(text=text, issue=world.issue):
                    made = world.data["commits"][-1]["sha"][:7]
                    told = tell(policy(world, text))
                    self.assertEqual(told.code, wait.COULD_NOT_READ)
                    said = f"Could not read: the gate policy at {made} ({why})"
                    none = f"Could not read: the gate policy (main has no {POLICY_FILE})"
                    self.assertEqual(told.failed, [said if text else none])
                    self.assertEqual(told.answers[POLICY], "not read, treated as person")
                    self.assertEqual(told.answers[ASKED], "missing")
                    release = told.answers[RELEASE]
                    if world.issue == 335:
                        self.assertEqual(release, "missing")
                    else:
                        self.assertTrue(release.startswith("yes, v0.9.0 holds PR #345, "), release)
                    self.assertEqual(
                        told.answers[CARD], "not read" if world.issue == 335 else "missing"
                    )
                    for label in GATES:
                        self.assertEqual(told.answers[label], "not read")
                        self.assertEqual(
                            [f"  {name}: {said}" for name, said in told.records[label].items()],
                            NO_RECORD,
                        )

    def test_a_policy_in_a_shape_that_github_gives_for_a_large_file(self):
        world = World(335)
        world.data["contents"][POLICY_FILE][0]["answer"] |= {"encoding": "none", "content": ""}
        self.assertEqual(tell(world).answers[BUILD], "not read")

    def test_the_setting_decides_and_no_name_is_in_the_code(self):
        told = tell(policy(World(335), owned_by("other")))
        self.assertTrue(told.answers[BUILD].startswith(f"missing, PR #338, {OWNER} merged it"))
        self.assertEqual(told.answers[CARD], "not approved")
        world = policy(World(335), owned_by("other"))
        for review in world.reviews:
            if review["state"] == "APPROVED":
                review["user"]["login"] = "Other"  # capitals do not matter to the platform
        self.assertTrue(tell(world).answers[BUILD].startswith("yes, Other approved PR #338"))
        self.assertNotIn(OWNER, Path(story.__file__).read_text(encoding="utf-8"))

    def test_a_deleted_account_is_nobody(self):
        """GitHub shows every deleted account as ghost, and so does the story."""
        world = policy(World(335), owned_by("ghost"))
        for review in world.reviews:
            review["user"] = None
        self.assertTrue(tell(world).answers[BUILD].startswith("missing, "))

    def test_settings_that_are_not_accepted_are_named(self):
        text = f'plan = "rules"\nowner = "{OWNER}"\n[gates]\nmerge = "rules"\nplan = "person"\n'
        told = tell(policy(World(342), f'{text}deploy = "person"\n'))
        self.assertEqual(
            told.answers[POLICY].partition(", ")[2],
            f"owner {OWNER}, not accepted, so a person decides: merge, release, deploy, plan",
        )
        used = [told.records[label]["policy"].partition(", ")[2] for label in GATES]
        refused = "person, its setting was not accepted"
        self.assertEqual(used, ["person", refused, refused])
        self.assertEqual((told.answers[MERGE][:4], told.code), ("yes,", 0))
        told = tell(policy(World(342), f'owner = "{OWNER}"\ngates = "person"'))
        self.assertIn(": plan, merge, release", told.answers[POLICY])


class PolicyChangeTests(unittest.TestCase):
    """N8: a change to the policy file never chooses who may approve it."""

    def changing(self, before, after, **file):
        """PR #345 also changes the policy file. Someone it names approved it, the owner did not."""
        world = without_approval(World(342), 345)
        if before is None:
            del world.data["contents"][POLICY_FILE]
        world.pull["changed_files"] += 1
        entry = {"filename": POLICY_FILE, "status": "modified"} | file
        world.answers["pulls/345/files"].append(entry)
        world.reviews.append(
            {
                "id": 7,
                "state": "APPROVED",
                "user": {"login": "someone"},
                "submitted_at": "2026-12-22T20:57:54Z",
                "commit_id": world.pull["head"]["sha"],
                "html_url": f"{WEB}/pull/345#pullrequestreview-7",
                "body": "",
            }
        )
        return policy(world, after, since=0)

    def test_it_is_judged_by_the_version_before_it(self):
        told = tell(self.changing("", owned_by("someone")))
        oldest = World(342).data["commits"][-1]["sha"][:7]
        self.assertEqual(told.answers[POLICY], f"{CHANGE_MERGE[:7]}, owner someone")
        self.assertEqual(told.answers[MERGE][:7], "missing")
        self.assertEqual(told.records[MERGE]["policy"], f"{oldest}, person")
        self.assertEqual(told.records[BUILD]["policy"], f"{CHANGE_MERGE[:7]}, person")

    def test_the_first_policy_judges_its_own_change(self):
        told = tell(self.changing(None, owned_by("someone"), status="added"))
        self.assertEqual(told.answers[MERGE][:12], "yes, someone")

    def test_a_rebase_that_puts_two_commits_on_main(self):
        """The parent of the last one already holds the change's own policy."""
        world = self.changing("", owned_by("someone"))
        earlier = world.data["commits"][1]["sha"]
        world.data["contents"][POLICY_FILE][0]["since"] = earlier
        world.answers[f"commits/{earlier}/pulls"] = [world.pull]
        self.assertEqual(tell(world).answers[MERGE][:7], "missing")

    def test_a_file_moved_there_after_a_policy_was_removed(self):
        """What the moved file said was never the policy. The one before the removal was."""
        world = self.changing("", None, status="renamed", previous_filename="old.toml")
        world.data["contents"][POLICY_FILE].pop(0)
        policy(world, None, since=5)
        policy(world, owned_by("someone"), since=0)
        policy(world, owned_by("someone"), path="old.toml")
        self.assertEqual(tell(world).answers[MERGE][:7], "missing")

    def test_a_change_that_moves_the_policy_away(self):
        """Main then has none, so nothing is approved, that change included."""
        world = self.changing("", None, filename="new.toml", status="renamed",
                              previous_filename=POLICY_FILE)  # fmt: skip
        told = tell(world)
        self.assertEqual([told.answers[label] for label in GATES], ["not read"] * 3)
        self.assertEqual(
            told.failed, [f"Could not read: the gate policy (main has no {POLICY_FILE})"]
        )
        self.assertEqual(told.code, wait.COULD_NOT_READ)

    def test_a_refused_read_of_the_version_before_it_is_not_its_removal(self):
        world = self.changing("", owned_by("someone"))
        oldest = world.data["commits"][-1]
        world.data["contents"][POLICY_FILE][1]["answer"] = None  # a 404 either way
        file = {"filename": POLICY_FILE, "status": "added"}
        world.answers[f"commits/{oldest['sha']}"] = oldest | {"files": [file]}
        told = tell(world)
        self.assertEqual((told.answers[MERGE], told.code), ("not read", wait.COULD_NOT_READ))
        file["status"] = "removed"
        self.assertEqual(tell(world).answers[MERGE][:12], "yes, someone")

    def test_a_version_before_it_with_an_empty_answer_is_not_its_removal(self):
        world = self.changing("", owned_by("someone"))
        world.data["contents"][POLICY_FILE][1]["answer"] = {}
        told = tell(world)
        self.assertEqual((told.answers[MERGE], told.code), ("not read", wait.COULD_NOT_READ))
        self.assertEqual(len(told.failed), 1)

    def test_only_a_commit_that_says_so_removed_the_version_before_it(self):
        """GitHub cuts a long list of files, so one that does not name the policy shows nothing."""
        world = self.changing("", owned_by("someone"))
        oldest = world.data["commits"][-1]
        world.data["contents"][POLICY_FILE][1]["answer"] = None  # a 404 either way
        others = [{"filename": f"docs/{n}.md", "status": "removed"} for n in range(300)]
        for files in ({}, {"files": None}, {"files": []}, {"files": others}):
            with self.subTest(files=str(files)[:40]):
                world.answers[f"commits/{oldest['sha']}"] = oldest | files
                told = tell(world)
                self.assertEqual(told.answers[MERGE], "not read")
                self.assertEqual((len(told.failed), told.code), (1, wait.COULD_NOT_READ))
        moved = {"filename": "a.toml", "status": "renamed", "previous_filename": POLICY_FILE}
        world.answers[f"commits/{oldest['sha']}"] = oldest | {"files": [moved]}
        self.assertEqual(tell(world).answers[MERGE][:12], "yes, someone")

    def test_or_its_pull_request_says_so(self):
        for status, web, said in (
            ("removed", WEB, "yes, someone"),
            ("modified", WEB, "not read"),
            ("removed", "https://github.com/other/fork", "not read"),
        ):
            with self.subTest(status=status, web=web):
                world = self.changing("", owned_by("someone"))
                oldest = world.data["commits"][-1]["sha"]
                world.data["contents"][POLICY_FILE][1]["answer"] = None
                world.answers[f"commits/{oldest}"] = {"sha": oldest}
                one = {"number": 9, "changed_files": 1, "html_url": f"{web}/pull/9"}
                world.answers[f"commits/{oldest}/pulls"] = [one]
                head = {"sha": "9" * 40, "ref": "nine"}
                more = {"head": head, "merge_commit_sha": oldest, "merged": True}
                world.answers["pulls/9"] = one | more
                world.answers["pulls/9/files"] = [{"filename": POLICY_FILE, "status": status}]
                self.assertEqual(tell(world).answers[MERGE][: len(said)], said)

    def test_a_change_that_moves_the_policy_away_before_another_is_added(self):
        """Main has a policy again, but the one before the move judges the move."""
        world = self.changing("", None, filename="new.toml", status="renamed",
                              previous_filename=POLICY_FILE)  # fmt: skip
        newer = copy.deepcopy(world.data["commits"][0]) | {"sha": "f" * 40}
        world.data["commits"].insert(0, newer)
        told = tell(policy(world, owned_by("someone"), since=0))
        self.assertEqual(told.answers[POLICY], "fffffff, owner someone")
        self.assertEqual(told.answers[MERGE][:7], "missing")

    def test_main_before_the_merge_is_its_first_parent(self):
        """The second is the change's own branch, which already holds the policy it brings."""
        world = self.changing("", owned_by("someone"))
        first, own = world.data["commits"][1]["sha"], "d" * 40
        parents = [{"sha": first}, {"sha": own}]
        world.answers[f"commits/{CHANGE_MERGE}"] = {"sha": CHANGE_MERGE, "parents": parents}
        told = tell(world)
        self.assertEqual((told.answers[MERGE][:7], told.code), ("missing", 0))

    def test_a_merge_with_no_parent_is_an_odd_answer(self):
        world = self.changing("", owned_by("someone"))
        world.answers[f"commits/{CHANGE_MERGE}"] = {"sha": CHANGE_MERGE, "parents": []}
        told = tell(world)
        self.assertEqual((told.answers[MERGE], told.code), ("not read", wait.COULD_NOT_READ))

    def test_a_version_before_it_that_cannot_be_used(self):
        world = self.changing("", owned_by("someone"))
        world.data["contents"][POLICY_FILE][1]["answer"]["content"] = "?"
        told = tell(world)
        self.assertEqual((told.answers[MERGE], told.code), ("not read", wait.COULD_NOT_READ))
        self.assertEqual(told.records[MERGE]["policy"], "not read, person")
        self.assertEqual(told.answers[POLICY], f"{CHANGE_MERGE[:7]}, owner someone")


class ExactVersionTests(unittest.TestCase):
    """N2 and N7: which version the owner approved, by the push log of the branch."""

    MERGED = f"missing, PR #345, {OWNER} merged it at 2026-12-22 20:58:02 as 7105ba9, "
    MERGED += "which is not approval"
    APPROVED = f"yes, {OWNER} approved PR #345 at 2026-12-22 20:57:54, commit {CHANGE}"

    def told(self, log=None, review=None, repo="absent"):
        world = World(342)
        approval = next(one for one in world.reviews if one["state"] == "APPROVED")
        approval.update(review or {})
        if repo != "absent":
            world.pull["head"]["repo"] = repo
        if log is not None:
            world.answers["activity"] = [
                {"after": after, "timestamp": f"2026-12-22T{at}Z"} for after, at in log
            ]
        return tell(world)

    def final(self):
        return World(342).pull["head"]["sha"]

    def test_the_line_and_the_record(self):
        told = self.told()
        self.assertEqual(told.answers[MERGE], f"{self.APPROVED}, says Closes #342")
        record = told.records[MERGE]
        self.assertEqual(tuple(record), FIELDS)
        self.assertEqual(
            [record[name] for name in FIELDS[1:6]],
            [f"person {OWNER}", AGENT, "missing", OWNER, "no"],
        )
        self.assertRegex(record["rests on"], rf"^{WEB}/pull/345#pullrequestreview-\d+$")

    def test_what_the_branch_held(self):
        final, other, gone = self.final(), "a" * 40, "0" * 40
        exact, void = f"{self.APPROVED}, says Closes #342", f"; {CHANGE} was not approved"
        early = f"; {OWNER} approved an earlier version at 2026-12-22 20:57:54{void}"
        aaaaaaa = f"; {OWNER} approved aaaaaaa at 2026-12-22 20:57:54{void}"
        says = ", says Closes #342"
        for name, log, said in (
            ("the final commit", [(final, "20:00:00")], exact),
            ("then the branch was deleted", [(gone, "20:30:00"), (final, "20:00:00")], exact),
            ("oldest first", [(other, "19:00:00"), (final, "20:00:00")], exact),
            ("another", [(final, "20:57:55"), (other, "20:00:00")], self.MERGED + aaaaaaa + says),
            ("in the same second", [(final, "20:57:54")], self.MERGED + early + says),
            ("a full log with the final commit after it", [(final, "20:57:58")] * 100,
             self.MERGED + early + says),
        ):  # fmt: skip
            with self.subTest(name):
                told = self.told(log)
                self.assertEqual((told.answers[MERGE], told.code), (said, 0))

    def test_no_push_is_recorded_before_the_approval(self):
        other = "a" * 40
        why = ", no push record shows which version that was, says Closes #342"
        shown = f"not shown{self.APPROVED[3:]}{why}"
        for log in ([], [(other, "20:57:58")] * 99):
            told = self.told(log)
            self.assertEqual((told.answers[MERGE], told.code), (shown, 0))
            self.assertEqual(told.records[MERGE]["version approved by"], "not shown")
            self.assertIn("#pullrequestreview-", told.records[MERGE]["rests on"])
        told = self.told([(other, "20:57:58")] * 100)
        self.assertEqual(told.answers[MERGE], "not read, PR #345, says Closes #342")
        self.assertEqual(
            told.failed,
            ["Could not read: the push log of PR #345 (it does not go back to the approval)"],
        )
        self.assertEqual(told.records[MERGE]["written by"], AGENT)

    def test_a_branch_of_another_repository(self):
        """This repository may have a branch of that name too, and its log says nothing here."""
        log = [(self.final(), "20:00:00")]
        for repo, state in (
            ({"full_name": "someone/clerk-of-works"}, "not shown"),
            (None, "not shown"),  # deleted since
            ({"full_name": REPO.title()}, "yes"),
        ):
            with self.subTest(repo=repo):
                told = self.told(log, repo=repo)
                self.assertEqual(told.answers[MERGE].partition(",")[0], state)

    def test_what_the_review_names(self):
        final = [(self.final(), "20:00:00")]
        told = self.told(final, {"commit_id": "c" * 40})
        self.assertIn(f"{OWNER} approved ccccccc at ", told.answers[MERGE])
        self.assertEqual(self.told(final, {"commit_id": None}).answers[MERGE][:7], "missing")

    def test_reviews_of_the_same_second_are_in_the_platforms_order(self):
        world = World(342)
        approval = next(one for one in world.reviews if one["state"] == "APPROVED")
        request = approval | {"state": "CHANGES_REQUESTED", "id": 8}
        world.reviews.insert(0, request)
        told = tell(world)
        self.assertEqual(told.answers[MERGE][:4], "yes,")
        asked = f"yes, {OWNER} asked for changes at 2026-12-22 20:57:54"
        self.assertEqual(told.records[MERGE]["changed by a person"], asked)
        world.reviews.append(world.reviews.pop(0))
        self.assertEqual(tell(world).answers[MERGE], f"{self.MERGED}, says Closes #342")

    def test_only_what_came_before_the_merge_counts(self):
        final = [(self.final(), "20:00:00")]
        for second, state in (("01", "yes"), ("02", "missing"), ("03", "missing")):
            told = self.told(final, {"submitted_at": f"2026-12-22T20:58:{second}Z"})
            self.assertEqual(told.answers[MERGE].partition(",")[0], state, second)

    def test_a_request_from_before_agents_had_their_own_account(self):
        review = {"state": "CHANGES_REQUESTED", "submitted_at": "2026-12-21T22:18:00Z"}
        told = self.told(review=review)
        self.assertEqual(told.answers[MERGE], f"{self.MERGED}, says Closes #342")
        said = told.records[MERGE]["changed by a person"]
        self.assertEqual(said, "not shown, agents used that account too then")

    def test_a_dismissed_approval(self):
        world = World(342)
        approval = next(one for one in world.reviews if one["state"] == "APPROVED")
        approval["state"] = "DISMISSED"
        event = {"event": "review_dismissed", "created_at": "2026-12-22T20:57:57Z"}
        event["dismissed_review"] = {"review_id": approval["id"], "state": "approved"}
        world.answers["issues/345/timeline"].append(event)
        when = "at 2026-12-22 20:57:54, since dismissed"
        told = tell(world)
        self.assertEqual(
            told.answers[MERGE],
            f"{self.MERGED}; {OWNER} approved {CHANGE} {when}, says Closes #342",
        )
        self.assertEqual((told.records[MERGE]["changed by a person"], told.code), ("no", 0))
        # Void either way, so a push log that does not reach back changes nothing.
        log = [{"after": "a" * 40, "timestamp": "2026-12-22T20:57:58Z"}] * 100
        world.answers["activity"] = log
        told = tell(world)
        self.assertIn(f"approved an earlier version {when}, says", told.answers[MERGE])
        self.assertEqual((told.failed, told.code), ([], 0))


class SeveralChangesTests(unittest.TestCase):
    """N1: every merged change needs its own approval."""

    def two(self):
        world = second(World(342), World(342).pull["head"]["sha"], AGENT)
        world.timeline.append(named(360))
        return world

    def test_both_approved(self):
        told = tell(self.two())
        self.assertEqual(
            told.answers[MERGE],
            f"yes, {OWNER} approved PR #360 at 2026-12-22 20:59:00, commit bbbbbbb, "
            "says Closes #342; PR #345: yes",
        )

    def test_one_that_is_not(self):
        for number, other in ((345, 360), (360, 345)):
            said = tell(without_approval(self.two(), number)).answers[MERGE]
            self.assertTrue(said.startswith(f"missing, PR #{number}, "), said)
            self.assertTrue(said.endswith(f"; PR #{other}: yes"), said)

    def test_an_open_one_does_not_count_beside_a_merged_one(self):
        world = without_approval(self.two(), 360)
        world.answers["pulls/360"].update(state="open", merged=False, merged_at=None)
        self.assertEqual(
            tell(world).answers[MERGE], f"{ExactVersionTests.APPROVED}, says Closes #342"
        )
        world.pull["merged"] = False  # closed, never merged
        said = tell(world).answers[MERGE]
        self.assertEqual(said, "missing, PR #360, not merged yet, says Closes #342")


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
        del world.data["contents"][CARD_FILE]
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
        later, by_policy = (MERGE, UPLOAD, RELEASE), (POLICY, BUILD, CARD, MERGE, UPLOAD)
        built = World(335), {
            "issues/335/comments": (),
            "issues/335/timeline": (BUILD, CARD, *later),
            "": by_policy,  # the repository's own record, which names the default branch
            "commits": by_policy,
            f"contents/{POLICY_FILE}": by_policy,
            f"commits/{CARD_MERGE}/pulls": (BUILD, CARD),
            "pulls/338": (BUILD, CARD, *later),
            "pulls/338/files": (BUILD, CARD),
            "pulls/338/reviews": (BUILD, CARD),
            "activity": (BUILD, CARD),
            "pulls/338/comments": (),
            "issues/338/comments": (),
            f"contents/{CARD_FILE}": (CARD,),
        }  # fmt: skip
        released = uploaded(World(342)), {
            "releases": (UPLOAD, RELEASE),
            f"compare/{CHANGE_MERGE}...refs/tags/v0.9.0": (UPLOAD, RELEASE),
            "pulls/345/files": later,
            "pulls/345/reviews": (MERGE,),
            "activity": (MERGE,),
            "commits/refs/tags/v0.9.0": (UPLOAD,),
            "actions/runs": (UPLOAD,),
            "actions/runs/71/approvals": (UPLOAD,),
            "deployments": (UPLOAD,),
            "deployments/5/statuses": (UPLOAD,),
        }  # fmt: skip
        for world, reads in (built, released):
            good = tell(world).answers
            for read, unread in reads.items():
                with self.subTest(read):
                    told = tell(world, failing=(read,))
                    now = {label: said.partition(",")[0] for label, said in told.answers.items()}
                    kept = {name: told.answers[name] for name in LABELS if name not in unread}
                    self.assertEqual(set(now), set(LABELS))
                    self.assertEqual({now[label] for label in unread} - {"not read"}, set())
                    self.assertEqual(kept, {label: good[label] for label in kept})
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
        for lose in (lambda pull: pull.pop("merged_by"), lambda pull: pull["head"].pop("sha")):
            world = World(335)
            lose(world.pull)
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
        approved = f"{OWNER} approved PR #345 at 2026-12-21 21:59:00, commit {CHANGE}, {EARLY}"
        self.assertEqual(told.answers[MERGE], f"not shown, {approved}, says Closes #342")
        for words in ("merged PR #345", "published v0.9.0"):
            self.assertEqual(len(told.said(words, "agents used this account too then")), 1)
        self.assertEqual(told.said(AGENT, "agents used this account"), [])

    def test_accounts_are_named_and_no_role_but_owner_and_person(self):
        released = World(342).released("v0.9.0", CHANGE_MERGE, "2026-12-23T10:00:00Z")
        for world in (World(335), released, World(335).merged_by(AGENT), second_card(AGENT)):
            text = "\n".join(tell(world).lines[1:])
            self.assertNotRegex(text, r"(?i)\b(ryan|engineer|reviewer|planner|you)\b")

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

    def test_only_an_early_release_by_the_owner_may_be_an_agents(self):
        for by, at, noted in (
            (OWNER, "2026-12-23T10:00:00Z", False),
            (AGENT, "2026-12-21T22:10:00Z", False),
            (OWNER, "2026-12-21T22:10:00Z", True),
        ):
            world = World(342).merged_at("2026-12-21T22:00:00Z")
            said = tell(world.released("v0.9.0", CHANGE_MERGE, at, by=by)).answers[RELEASE]
            self.assertEqual("agents used that account too" in said, noted, said)


class UploadTests(unittest.TestCase):
    """The owner's approval of the upload decides a release."""

    PUBLISHED = f"missing, v0.9.0, {AGENT} published it at 2026-12-23 10:00:00, "
    PUBLISHED += "which is not approval"

    def test_the_line_and_the_record(self):
        told = tell(uploaded(World(342)))
        self.assertEqual(
            told.answers[UPLOAD],
            f"yes, {OWNER} approved v0.9.0 at 2026-12-23 10:05:00, commit {CHANGE_MERGE[:7]}",
        )
        said = [f"person {OWNER}", AGENT, "missing", OWNER, "no", f"{WEB}/actions/runs/71"]
        self.assertEqual(list(told.records[UPLOAD].values())[1:], said)
        self.assertEqual((told.code, told.failed), (0, []))

    def test_what_is_not_an_approval_of_it(self):
        told = tell(uploaded(World(342), state="rejected"))
        self.assertEqual(told.answers[UPLOAD], self.PUBLISHED)
        refused = f"yes, {OWNER} refused it"
        self.assertEqual(told.records[UPLOAD]["changed by a person"], refused)
        told = tell(uploaded(World(342), tag="v0.8.9"))  # the same commit, for another tag
        self.assertEqual(told.answers[UPLOAD], self.PUBLISHED)
        self.assertEqual(told.records[UPLOAD]["written by"], AGENT)

    def test_a_refusal_from_before_agents_had_their_own_account(self):
        world = uploaded(World(342), state="rejected")
        run = world.answers["actions/runs"]["workflow_runs"][0]
        run["created_at"] = "2026-12-21T22:18:00Z"  # and run again since
        said = tell(world).records[UPLOAD]["changed by a person"]
        self.assertEqual(said, "not shown, agents used that account too then")

    def test_no_time_is_recorded(self):
        told = tell(uploaded(World(342), queued=()))
        self.assertEqual(told.answers[UPLOAD], "not read, v0.9.0")
        why = "when the upload of v0.9.0 was approved (no record says)"
        self.assertEqual(told.failed, [f"Could not read: {why}"])
        self.assertEqual(told.code, wait.COULD_NOT_READ)

    def test_run_again_the_first_time_is_shown(self):
        times = "2026-12-23T11:00:00Z", "2026-12-23T10:05:00Z"
        told = tell(uploaded(World(342), queued=times))
        self.assertIn(" at 2026-12-23 10:05:00", told.answers[UPLOAD])
        times = "2026-12-23T11:00:00Z", "2026-12-21T22:18:00Z"
        told = tell(uploaded(World(342), queued=times))
        self.assertRegex(told.answers[UPLOAD], rf"^not shown, .*{EARLY}$")
        self.assertEqual(told.records[UPLOAD]["decided by"], "not shown")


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
