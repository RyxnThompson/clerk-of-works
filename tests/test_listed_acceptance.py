"""In CI an accepted policy-change stays in the report, marked accepted (issue #208)."""

import json
import unittest

from clerk_of_works import accept, tasks
from tests.helpers import TempRepo
from tests.test_base_policy import CONFIG, PRINTS, _branch, _run
from tests.test_own_acceptance import LOCAL, _env

RELAXED = '[checks]\ndebug-statements = "off"\n'
STRICT = '[checks]\nci_fail_on = "warn"\n'
CHANGE = 'branch changes its own clerk policy (checks.debug-statements: unset to "off");'
UNVERIFIED = "which CI cannot verify as a person's"
REVIEW = "a reviewer checks this change before merging"
PASSED = "clerk: 0 blocking, 0 warnings, 1 accepted (3 files, 10 added lines)"
PAY_TEST = "from app.pay import pay\n\n\ndef test_pay():\n    assert pay(3) == 3\n"
PAY = {CONFIG: RELAXED, "app/pay.py": PRINTS, "tests/test_pay.py": PAY_TEST}
PERSON = "clerk: accepted by a person for this change: debug-statements app/pay.py"


def _found(repo: TempRepo) -> list[dict]:
    _, out = _run(repo, "check", "--base", "main", "--format", "json")
    return json.loads(out)["findings"]


def _trailer(repo: TempRepo, *found: dict) -> str:
    """An empty commit that accepts each finding by trailer, as a branch can for itself."""
    lines = [f"{accept.TRAILER}: {f['fingerprint']} {f['rule']} (self)" for f in found]
    repo.git("commit", "-q", "--allow-empty", "-m", "accept\n\n" + "\n".join(lines))
    return repo.git("rev-parse", "--short", "HEAD").strip()


def _listed(by: str, ident: str) -> dict:
    return {
        "rule": "policy-change",
        "severity": "accepted",
        "message": f"accepted by {by}, {UNVERIFIED}; {CHANGE} it is judged by the base's",
        "path": CONFIG,
        "line": 2,
        "fix": REVIEW,
        "fingerprint": ident,
    }


def _line(by: str) -> str:
    return (
        f"{CONFIG}:2 [accepted] policy-change: accepted by {by}, {UNVERIFIED};"
        f" {CHANGE} it is judged by the base's | fix: {REVIEW}"
    )


class ListedAcceptanceTests(unittest.TestCase):
    def test_a_trailer_accepted_policy_change_stays_listed_in_ci_and_passes(self):
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, PAY)
            policy, debug = _found(repo)
            commit = _trailer(repo, policy, debug)
            by = f"commit trailer in {commit}"
            self.assertEqual(_found(repo), [_listed(by, policy["fingerprint"])])
            code, out = _run(repo, "check", "--base", "main")
            self.assertEqual(code, 0, out)
            # The other accepted finding is reported as before.
            self.assertEqual(out.splitlines()[:3], [PERSON, _line(by), PASSED])
            _, xml = _run(repo, "check", "--base", "main", "--format", "junit")
            self.assertIn('failures="0"', xml)
            self.assertIn("<system-out>[accepted] accepted by commit trailer", xml)
            with _env(ci=False):  # outside CI, as before: dropped, and said in one line
                self.assertEqual(_found(repo), [])
                out = _run(repo, "check", "--base", "main")[1]
            self.assertEqual(out.splitlines()[0], f"{PERSON} and policy-change {CONFIG}")

    def test_a_local_acceptance_is_listed_too_and_named(self):
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, {CONFIG: RELAXED})
            (policy,) = _found(repo)
            entry = {"id": policy["fingerprint"], "rule": "policy-change", "reason": "r"}
            repo.write(LOCAL, json.dumps([entry]))
            by = f"the local list {LOCAL}"
            self.assertEqual(_found(repo), [_listed(by, policy["fingerprint"])])
            self.assertEqual(_run(repo, "check", "--base", "main")[0], 0)

    def test_it_passes_where_warnings_fail_and_does_not_call_itself_a_warning(self):
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, {CONFIG: STRICT + 'debug-statements = "off"\n'}, base={CONFIG: STRICT})
            _trailer(repo, *_found(repo))
            code, out = _run(repo, "check", "--base", "main")
            self.assertEqual(code, 0, out)
            self.assertIn("clerk: 0 blocking, 0 warnings, 1 accepted (1 file, 1 added line)", out)
            self.assertNotIn("Strict mode", out)

    def test_a_trailer_for_another_rule_or_change_or_only_in_the_reflog_does_not_accept(self):
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, {CONFIG: RELAXED})
            (policy,) = _found(repo)
            _trailer(repo, {**policy, "rule": "change-size"}, {**policy, "fingerprint": "0" * 10})
            self.assertEqual(_found(repo), [policy])
            _trailer(repo, policy)
            repo.git("reset", "-q", "--hard", "HEAD~1")  # now only in the reflog
            by = accept.accepted_by(repo.root, "base", "main")
            self.assertEqual(by[policy["fingerprint"]][0], "change-size")
            self.assertEqual(_run(repo, "check", "--base", "main")[0], 1)

    def test_the_oldest_commit_that_accepts_is_the_one_named(self):
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, {CONFIG: RELAXED})
            (policy,) = _found(repo)
            first = _trailer(repo, policy)
            _trailer(repo, policy)
            by = {policy["fingerprint"]: ("policy-change", f"commit trailer in {first}")}
            self.assertEqual(accept.accepted_by(repo.root, "base", "main"), by)

    def test_the_grouped_view_still_shows_it_in_full_apart_from_one_that_blocks(self):
        todo = "".join(f"x{i} = {i}  # TO{'DO'} fix\n" for i in range(40))  # over 25 findings
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, {CONFIG: RELAXED, "app/a.py": todo, ".gitattributes": "*.bin binary\n"})
            commit = _trailer(repo, *(f for f in _found(repo) if f["path"] == CONFIG))
            code, out = _run(repo, "check", "--base", "main")
            self.assertEqual(code, 1, out)
            lines = out.splitlines()
            self.assertIn("[block] policy-change: 1 findings, most in .gitattributes (1)", lines)
            count = "clerk: 1 blocking, 41 warnings, 1 accepted (summary view)"
            self.assertEqual(lines[3:5], [_line(f"commit trailer in {commit}"), count])

    def test_the_job_summary_cannot_be_hidden_by_markup_in_the_branchs_own_text(self):
        hidden = '[checks]\n"x<!--" = "y"\n'
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, {CONFIG: hidden})
            _trailer(repo, *_found(repo))
            last = tasks.summary(repo.root, "", "main").splitlines()[-1]
            self.assertIn('(checks.x&lt;!--: unset to "y")', last)
            self.assertNotIn("<", last)

    def test_the_job_summary_lists_it(self):
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, PAY)
            before = tasks.summary(repo.root, "", "main").splitlines()
            commit = _trailer(repo, *_found(repo))
            after = tasks.summary(repo.root, "", "main").splitlines()
            self.assertNotIn("accepted", "\n".join(before))
            self.assertEqual(
                after[-2:],
                ["- 2 accepted finding(s)", f"- {_line(f'commit trailer in {commit}')}"],
            )
        off = '[checks]\npolicy-change = "off"\n'  # the base turns the rule off: nothing listed
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, {CONFIG: off + 'debug-statements = "off"\n'}, base={CONFIG: off})
            self.assertEqual(tasks.summary(repo.root, "", "main").splitlines()[-1][:9], "- 1 files")


if __name__ == "__main__":
    unittest.main()
