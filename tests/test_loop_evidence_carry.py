"""Tests for `evidence carry` beyond the card's own (tests/test_card_365.py): settings and git
answers that cannot be used, what a refusal leaves behind, and blocks that claim too much."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.loop import evidence, evidence_carry, evidence_steps
from tools.loop_guard.history import Unreadable

from tests import test_loop_evidence_compare as base

SHOWN = "matches: only main was added since; the result itself was not measured here"
LEFT = base.GATES.replace("test=pass", "test=ci").replace("coverage=pass", "coverage=ci")
REFUSED = "evidence: refused: nothing is carried, run every step: "
MAIN = "refs/remotes/origin/main"


class CarryCase(base.CompareCase):
    def setUp(self):
        super().setUp()
        self.checks = []
        found = evidence_steps.Outcome(True, "mutate", "out", "1 of 3 not noticed", ran_only=True)
        change = mock.patch.dict(evidence_steps.STEPS, mutation=lambda _: found)
        change.start()
        self.addCleanup(change.stop)
        self.repo.git("checkout", "-q", "-B", "work")

    def read(self, path):
        if "/check-runs" not in path:
            return super().read(path)
        self.asked.append(path)
        return {"check_runs": self.checks}

    def catch_up(self, path="src/theirs.py"):
        """Main gets one commit, and the branch brings it in."""
        self.repo.git("checkout", "-q", "--detach", MAIN)
        self.repo.stage(path, "y = 1\n")
        self.repo.git("commit", "-q", "-m", "main's")
        self.repo.git("update-ref", MAIN, "HEAD")
        self.repo.git("checkout", "-q", "work")
        self.repo.git("merge", "-q", "--no-edit", MAIN)

    def measured(self):
        """A commit with both long steps measured, before main came in."""
        self.measure("coverage", "mutation")
        source = self.head()
        self.catch_up()
        return source

    def carry(self, source):
        return self.call("carry", "--from", source)

    def refused(self, source, why):
        code, out, err = self.carry(source)
        self.assertEqual((2, ""), (code, out))
        self.assertTrue(err.startswith(REFUSED), err)
        self.assertIn(why, err)

    def nothing_kept(self):
        for step in ("coverage", "mutation"):
            self.assertIn("| did not run |", self.row(step))

    def passing(self):
        names = {name for names in evidence_carry.settings().ci.values() for name in names}
        self.checks = [{"name": n, "status": "completed", "conclusion": "success"} for n in names]

    def said(self, **changed):
        """`compare` on a block that is true for a merge, with these changes."""
        self.pull(base.described(self.fields(base=self.head(MAIN)) | changed))
        code, out, err = self.call("compare", "--pull", "6")
        return code, dict(line.split(": ", 1) for line in out.splitlines()), err


class RefusalTests(CarryCase):
    def test_settings_that_cannot_be_used_are_a_refusal(self):
        source = self.measured()
        good = evidence_carry.FILE.read_text(encoding="utf-8")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        file = Path(folder.name) / "carry.toml"
        cases = {
            "gone": None,
            "no toml": "[",
            "a name too many": f"other = 1\n{good}",
            "a name too few": good.replace("carried =", "# "),
            "nothing defines": good.partition("defining")[0] + "defining = []\n[ci]\na = ['b']\n",
            "nothing carried": good.replace('["mutation"]', "[]"),
            "a gate with no check": good.replace('["clerk"]', "[]"),
            "no gate": good.partition("test = ")[0],
        }
        for case, text in cases.items():
            with self.subTest(case), mock.patch.object(evidence_carry, "FILE", file):
                if text is not None:
                    file.write_text(text, encoding="utf-8")
                self.refused(source, "carry.toml")
                code, out, err = self.said(gates=LEFT, carried=f"mutation from {source}")
                self.assertEqual((2, {}), (code, out))
                self.assertIn("carry.toml", err)
        self.nothing_kept()

    def test_only_a_full_commit_id_is_taken(self):
        source = self.measured()
        for text in (source[:12], "HEAD~1", "--all", source.upper()):
            with self.subTest(text):
                self.assertEqual(2, self.call("carry", f"--from={text}")[0])
        self.refused(source[:12], "a full commit id")
        self.nothing_kept()

    def test_a_refused_checkout_says_that_nothing_is_carried(self):
        source = self.measured()
        self.repo.write("src/app.py", "x = 2\n")
        self.refused(source, "uncommitted changes")

    def test_a_refusal_drops_what_an_earlier_call_carried_and_keeps_what_ran(self):
        source = self.measured()
        self.assertEqual(0, self.carry(source)[0])
        self.measure("lint")
        self.refused(base.OTHER, "git could not show")
        self.nothing_kept()
        self.assertIn("| pass |", self.row("lint"))
        self.measure("coverage")
        self.refused(base.OTHER, "git could not show")
        self.assertIn("| pass |", self.row("coverage"))

    def test_a_write_that_fails_half_way_leaves_neither_result(self):
        source, keep, kept = self.measured(), evidence._keep, []

        def fails_second(branch, name, record):
            kept.append(name)
            if len(kept) == 2:
                raise OSError("disk full")
            return keep(branch, name, record)

        with mock.patch.object(evidence, "_keep", fails_second):
            self.refused(source, "disk full")
        self.assertEqual(["coverage", "mutation"], kept)
        self.nothing_kept()

    def test_git_answers_only_the_two_reads_it_knows(self):
        get = evidence_carry._from_git(self.repo.root)
        with self.assertRaisesRegex(Unreadable, "no answer"):
            get("git/ref/heads/main")

    def test_a_name_that_is_not_utf8_is_not_compared(self):
        listed = "100644 blob " + "a" * 40 + "\tsrc/\ufffd\0"
        with (
            mock.patch.object(evidence_carry.git, "run", return_value=listed),
            self.assertRaisesRegex(Unreadable, "not UTF-8"),
        ):
            evidence_carry._tree(self.repo.root, "HEAD")

    @unittest.skipIf(os.name == "nt", "links need rights on Windows")
    def test_a_link_in_the_place_of_a_folder_that_defines_the_checks(self):
        (self.repo.root / "mise").symlink_to("src")
        self.repo.git("add", "-f", "mise")
        self.repo.git("commit", "-q", "-m", "link")
        self.refused(self.measured(), "'mise'")


class TextTests(CarryCase):
    def test_a_carried_row_shows_no_time_and_a_step_says_it_did_not_run(self):
        source = self.measured()
        self.carry(source)
        for step, word in (("coverage", "ci"), ("mutation", "carried")):
            self.assertRegex(self.row(step), rf"\| {word}: .*{source}.*\|  \|$")
            code, out, _ = self.call(step)
            self.assertEqual(0, code)
            self.assertIn(f"{step}: {word}: ", out)


class ClaimTests(CarryCase):
    def test_a_gate_left_to_ci_needs_a_word_on_what_was_carried(self):
        """Else a branch that changed its own CI could leave its tests to it, unseen."""
        source = self.measured()
        self.measure("lint", "check-branch", "evals", "base")
        self.passing()
        code, said, _ = self.said(gates=LEFT)
        self.assertEqual(1, code)
        self.assertTrue(said["carried"].startswith("DIFFERENT"), said)
        code, said, _ = self.said(gates=LEFT, carried=f"mutation from {source}")
        self.assertEqual((0, SHOWN), (code, said["carried"]), said)
        self.assertEqual("matches: CI passed it on this commit", said["test"])

    def test_only_a_gate_that_the_settings_name_may_be_left(self):
        source = self.measured()
        self.measure()
        gates = LEFT.replace("lint=pass", "lint=ci")
        code, said, _ = self.said(gates=gates, carried=f"mutation from {source}")
        self.assertEqual((1, "unreadable"), (code, said["lint"]))

    def test_a_side_that_measured_needs_no_answer_about_the_checks(self):
        source = self.measured()
        self.measure()
        self.asked.clear()
        self.assertEqual(0, self.said(gates=LEFT, carried=f"mutation from {source}")[0])
        self.assertEqual(["pulls/6"], self.asked)

    def test_a_suite_that_was_stopped_here_is_no_pass_by_ci(self):
        source = self.measured()
        self.measure("lint", "check-branch", "evals", "base")
        self.stand_in("import time; time.sleep(60)")
        self.call("coverage", "--limit", "3")
        self.passing()
        code, said, _ = self.said(gates=LEFT, carried=f"mutation from {source}")
        self.assertEqual(1, code)
        for gate in ("test", "coverage"):
            self.assertTrue(said[gate].startswith("DIFFERENT"), said[gate])

    def test_an_answer_about_the_checks_of_another_shape_is_a_refusal(self):
        source = self.measured()
        self.carry(source)
        for checks in ([{}], [1], [{"name": [], "status": "completed", "conclusion": "success"}]):
            with self.subTest(checks=checks):
                self.checks = checks
                code, out, err = self.said(gates=LEFT, carried=f"mutation from {source}")
                self.assertEqual((2, {}), (code, out))
                self.assertIn("unexpected shape", err)

    def test_a_claim_in_another_form_is_unreadable_and_never_printed(self):
        source = self.measured()
        self.measure()
        for claim in (base.HOSTILE, "", source, f"coverage from {source}",
                      f"mutation from {source[:12]}", f"mutation from {source} "
                      f"mutation from {source}"):  # fmt: skip
            with self.subTest(claim):
                code, said, _ = self.said(gates=LEFT, carried=claim)
                self.assertEqual((1, "unreadable"), (code, said["carried"]))

    def test_a_claim_from_another_commit_than_the_one_carried_from(self):
        """Both hold by git, but the result was measured on only one of them."""
        between = self.head()
        self.commit()
        source = self.measured()
        self.carry(source)
        self.passing()
        self.measure("lint", "check-branch", "evals", "base")
        code, said, _ = self.said(gates=LEFT, carried=f"mutation from {source}")
        self.assertEqual((0, SHOWN), (code, said["carried"]))
        code, said, _ = self.said(gates=LEFT, carried=f"mutation from {between}")
        self.assertEqual(1, code)
        self.assertIn(f"here mutation from {source}", said["carried"])


if __name__ == "__main__":
    unittest.main()
