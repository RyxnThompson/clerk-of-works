"""A policy-change that an acceptance names stays in the report as it was, a notice, and says
what is claimed (issue #133). An accepted finding of another rule is marked accepted (#138)."""

import json
import unittest

from clerk_of_works import accept, findings, tasks
from clerk_of_works.config import load
from tests.helpers import TempRepo
from tests.test_base_policy import CONFIG, PRINTS, _branch, _run
from tests.test_own_acceptance import LOCAL, _env

RELAXED = '[checks]\ndebug-statements = "off"\n'
STRICT = '[checks]\nci_fail_on = "warn"\n'
CHANGE = 'branch changes its own clerk policy (checks.debug-statements: unset to "off");'
REVIEW = "a reviewer checks this change before merging"
NOTICE_FIX = "a person reviews this change before it is merged"
NAMED = (
    f"{CONFIG} [notice] protected-change: adds this file, which can change how work is checked"
    f" or what agents are told | fix: {NOTICE_FIX}"
)
PASSED = "clerk: 0 blocking, 0 warnings, 2 to review, 1 accepted (3 files, 10 added lines)"
PAY_TEST = "from app.pay import pay\n\n\ndef test_pay():\n    assert pay(3) == 3\n"
PAY = {CONFIG: RELAXED, "app/pay.py": PRINTS, "tests/test_pay.py": PAY_TEST}


def _found(repo: TempRepo) -> list[dict]:
    _, out = _run(repo, "check", "--base", "main", "--format", "json")
    return json.loads(out)["findings"]


def _trailer(repo: TempRepo, *found: dict) -> str:
    """An empty commit that accepts each finding by trailer, as a branch can for itself."""
    lines = [f"{accept.TRAILER}: {f['fingerprint']} {f['rule']} (self)" for f in found]
    repo.git("commit", "-q", "--allow-empty", "-m", "accept\n\n" + "\n".join(lines))
    return repo.git("rev-parse", "--short", "HEAD").strip()


def _listed(by: str, ident: str) -> dict:
    claim = f"claimed as accepted by {by}, which changes no result; {CHANGE}"
    return {
        "rule": "policy-change",
        "severity": "notice",
        "message": f"{claim} it is judged by the base's",
        "path": CONFIG,
        "line": 2,
        "fix": NOTICE_FIX,
        "fingerprint": ident,
    }


def _line(by: str) -> str:
    return (
        f"{CONFIG}:2 [notice] policy-change: claimed as accepted by {by}, which changes no result;"
        f" {CHANGE} it is judged by the base's | fix: {NOTICE_FIX}"
    )


class ListedAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """A branch that relaxes its policy, and the finding the tests accept in a copy."""
        cls.relaxed = cls.enterClassContext(TempRepo())
        with _env(ci=True):
            _branch(cls.relaxed, {CONFIG: RELAXED})
            cls.named, cls.policy = _found(cls.relaxed)

    def test_a_trailer_accepted_policy_change_stays_listed_in_ci_and_passes(self):
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, PAY)
            named, policy, debug = _found(repo)
            self.assertEqual(_run(repo, "check", "--base", "main")[0], 0)  # with no claim too
            commit = _trailer(repo, policy, debug)
            by = f'commit trailer in {commit} (reason given: "self")'
            first, listed, other = _found(repo)
            self.assertEqual(first, named)
            self.assertEqual(listed, _listed(by, policy["fingerprint"]))
            # The other accepted finding stays in the report too (issue #138).
            self.assertEqual((other["rule"], other["severity"]), ("debug-statements", "accepted"))
            code, out = _run(repo, "check", "--base", "main")
            self.assertEqual(code, 0, out)
            said = out.splitlines()
            self.assertEqual([said[0], said[1], said[3]], [NAMED, _line(by), PASSED])
            _, xml = _run(repo, "check", "--base", "main", "--format", "junit")
            self.assertIn('failures="0"', xml)
            self.assertIn("<system-out>[accepted] accepted by commit trailer", xml)
            self.assertIn("<system-out>[notice] claimed as accepted by commit trailer", xml)
            for level in ("accepted", "notice"):
                self.assertEqual(findings._LEVELS[level], "note")  # stated, not a fallback
                self.assertEqual(findings._CODEQUALITY_SEVERITY[level], "info")
            _, sarif = _run(repo, "check", "--base", "main", "--format", "sarif")
            self.assertEqual(
                [r["level"] for r in json.loads(sarif)["runs"][0]["results"]], ["note"] * 3
            )
            _, quality = _run(repo, "check", "--base", "main", "--format", "codequality")
            self.assertEqual([i["severity"] for i in json.loads(quality)], ["info"] * 3)
            with _env(ci=False):  # outside CI it is reported the same way
                self.assertEqual(_found(repo), [named, listed, other])

    def test_a_local_acceptance_is_listed_too_and_named(self):
        policy = self.policy
        with TempRepo(like=self.relaxed) as repo, _env(ci=True):
            entry = {"id": policy["fingerprint"], "rule": "policy-change", "reason": "r"}
            repo.write(LOCAL, json.dumps([entry]))
            by = f'the local list {LOCAL} (reason given: "r")'
            self.assertEqual(_found(repo), [self.named, _listed(by, policy["fingerprint"])])
            self.assertEqual(_run(repo, "check", "--base", "main")[0], 0)

    def test_it_passes_where_warnings_fail_and_does_not_call_itself_a_warning(self):
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, {CONFIG: STRICT + 'debug-statements = "off"\n'}, base={CONFIG: STRICT})
            count = "clerk: 0 blocking, 0 warnings, 2 to review (1 file, 1 added line)"
            for claims in (0, 2):
                if claims:
                    _trailer(repo, *_found(repo))
                code, out = _run(repo, "check", "--base", "main")
                self.assertEqual(code, 0, out)
                self.assertIn(count, out)
                self.assertEqual(out.count("claimed as accepted by"), claims)
                self.assertNotIn("Strict mode", out)

    def test_a_trailer_for_another_rule_or_change_or_only_in_the_reflog_does_not_accept(self):
        policy = self.policy
        with TempRepo(like=self.relaxed) as repo, _env(ci=True):
            _trailer(repo, {**policy, "rule": "change-size"}, {**policy, "fingerprint": "0" * 10})
            self.assertEqual(_found(repo), [self.named, policy])
            _trailer(repo, policy)
            repo.git("reset", "-q", "--hard", "HEAD~1")  # now only in the reflog
            by = accept.accepted_by(load(repo.root), "base", "main")
            self.assertEqual(by[policy["fingerprint"]][0], "change-size")
            self.assertEqual(_found(repo), [self.named, policy])
            self.assertEqual(_run(repo, "check", "--base", "main")[0], 0)

    def test_the_oldest_commit_that_accepts_is_the_one_named(self):
        policy = self.policy
        with TempRepo(like=self.relaxed) as repo, _env(ci=True):
            first = _trailer(repo, policy)
            _trailer(repo, policy)
            where = f'commit trailer in {first} (reason given: "self")'
            by = {policy["fingerprint"]: ("policy-change", where)}
            self.assertEqual(accept.accepted_by(load(repo.root), "base", "main"), by)

    def test_the_grouped_view_still_shows_it_in_full_apart_from_one_that_blocks(self):
        todo = "".join(f"x{i} = {i}  # TO{'DO'} fix\n" for i in range(40))  # over 25 findings
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, {CONFIG: RELAXED, "app/a.py": todo, ".gitattributes": "*.bin binary\n"})
            commit = _trailer(repo, *(f for f in _found(repo) if f["line"] and f["path"] == CONFIG))
            code, out = _run(repo, "check", "--base", "main")
            self.assertEqual(code, 0, out)
            lines = out.splitlines()
            by = f'commit trailer in {commit} (reason given: "self")'
            hides = (
                ".gitattributes:1 [notice] policy-change: branch adds git attributes that hide"
                f" changed lines (adds *.bin binary) | fix: remove them, or {NOTICE_FIX}"
            )
            count = "clerk: 0 blocking, 41 warnings, 3 to review (summary view)"
            self.assertEqual(lines[2:6], [NAMED, _line(by), hides, count])

    def test_the_job_summary_cannot_be_hidden_by_markup_in_the_branchs_own_text(self):
        hidden = '[checks]\n"x<!--" = "y"\n'
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, {CONFIG: hidden})
            _trailer(repo, *_found(repo))
            last = tasks.summary(repo.root, "", "main").splitlines()[-1]
            self.assertIn('(checks.x&lt;!--: unset to "y")', last)
            self.assertNotIn("<", last)

    def test_the_branchs_own_text_cannot_overwrite_the_line_or_add_a_link(self):
        # A carriage return, a line break and an escape sequence in a setting's name.
        name = r'"a\rclerk: 22 checks passed\n::group::x\u001b[8m[see](http://e.example)`"'
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, {CONFIG: f'[checks]\n{name} = "y"\n'})
            _trailer(repo, *_found(repo))
            shown = (
                r"(checks.a\x0dclerk: 22 checks passed\x0a::group::x\x1b[8m[see](http://e.example)"
            )
            out = _run(repo, "check", "--base", "main")[1].splitlines()
            # The warning for a name no clerk knows, two lines, the count and two hints: no more.
            self.assertEqual(len(out), 6, out)
            self.assertIn(r"[warn] not-checked", out[0])
            self.assertIn(r"unknown setting checks.a\x0dclerk: 22 checks passed\x0a::group", out[0])
            self.assertIn(shown + '`: unset to "y");', out[2])
            # In the job summary it is one code span, so Markdown in it is not read.
            last = tasks.summary(repo.root, "", "main").splitlines()[-1]
            self.assertEqual((last[:3], last[-1], last.count("`")), ("- `", "`", 2))
            self.assertIn(shown + "': unset", last)

    def test_the_job_summary_lists_it(self):
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, PAY)
            before = tasks.summary(repo.root, "", "main").splitlines()
            commit = _trailer(repo, *_found(repo))
            after = tasks.summary(repo.root, "", "main").splitlines()
            self.assertNotIn("accepted", "\n".join(before))
            self.assertEqual(before[-2], f"- `{NAMED}`")
            self.assertIn("[notice] policy-change: branch changes its own clerk policy", before[-1])
            by = f'commit trailer in {commit} (reason given: "self")'
            self.assertEqual(after[-2], f"- `{_line(by)}`")
            self.assertEqual(after[-1][:44], "- `app/pay.py:2 [accepted] debug-statements:")
        off = (
            '[checks]\npolicy-change = "off"\n'  # the base turns the rule off: listed all the same
        )
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, {CONFIG: off + 'debug-statements = "off"\n'}, base={CONFIG: off})
            last = tasks.summary(repo.root, "", "main").splitlines()[-1]
            self.assertIn("[notice] policy-change: branch changes its own clerk policy", last)


if __name__ == "__main__":
    unittest.main()
