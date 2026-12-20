"""Every accepted finding stays in the report, in every format, with what accepted it.
No output says who accepted it, because the clerk cannot tell (issue #138)."""

import json
import unittest
import unittest.mock

from clerk_of_works import accept, caught, tasks
from tests.helpers import TempRepo
from tests.test_base_policy import CONFIG, PRINTS, _branch, _run
from tests.test_listed_acceptance import PAY_TEST, REVIEW, STRICT, _found, _trailer
from tests.test_own_acceptance import LOCAL, _env

PAY = {"app/pay.py": PRINTS, "tests/test_pay.py": PAY_TEST}
UNKNOWN = "and the clerk cannot tell who wrote it"
BIG = "".join(f"value_{i} = {i}\n" for i in range(900))  # over the 800-line block limit


def _accepted(found: dict, by: str) -> dict:
    message = f"accepted by {by}, {UNKNOWN}; {found['message']}"
    return {**found, "severity": "accepted", "message": message, "fix": REVIEW}


class AcceptedShownTests(unittest.TestCase):
    def test_a_trailer_accepted_finding_of_any_rule_is_listed_in_every_format(self):
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, PAY, base={CONFIG: STRICT})
            (debug,) = _found(repo)
            self.assertEqual((debug["rule"], debug["severity"]), ("debug-statements", "warn"))
            self.assertEqual(_run(repo, "check", "--base", "main")[0], 1)
            commit = _trailer(repo, debug)
            shown = _accepted(debug, f'commit trailer in {commit} (reason given: "self")')
            self.assertEqual(_found(repo), [shown])
            code, out = _run(repo, "check", "--base", "main")
            self.assertEqual(code, 0, out)
            line = f"app/pay.py:2 [accepted] debug-statements: {shown['message']} | fix: {REVIEW}"
            count = "clerk: 0 blocking, 0 warnings, 1 accepted (2 files, 8 added lines)"
            self.assertEqual(out.splitlines()[:2], [line, count])
            self.assertNotIn("a person", out)
            _, xml = _run(repo, "check", "--base", "main", "--format", "junit")
            self.assertIn('failures="0"', xml)
            self.assertIn(f"<system-out>[accepted] accepted by commit trailer in {commit} ", xml)
            _, sarif = _run(repo, "check", "--base", "main", "--format", "sarif")
            (result,) = json.loads(sarif)["runs"][0]["results"]
            text = f"{shown['message']} Fix: {REVIEW}"
            self.assertEqual((result["level"], result["message"]["text"]), ("note", text))
            _, quality = _run(repo, "check", "--base", "main", "--format", "codequality")
            (issue,) = json.loads(quality)
            self.assertEqual((issue["severity"], issue["description"]), ("info", text))
            with _env(ci=False):  # a local run reports it the same way
                self.assertEqual(_found(repo), [shown])

    def test_the_job_summary_lists_every_accepted_finding_and_no_bare_count(self):
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, PAY, base={CONFIG: STRICT})
            (debug,) = _found(repo)
            before = tasks.summary(repo.root, "", "main")
            commit = _trailer(repo, debug)
            shown = _accepted(debug, f'commit trailer in {commit} (reason given: "self")')
            line = f"app/pay.py:2 [accepted] debug-statements: {shown['message']} | fix: {REVIEW}"
            after = tasks.summary(repo.root, "", "main")
            self.assertNotIn("accepted", before)
            self.assertEqual(after.splitlines()[-1], f"- `{line}`")
            self.assertNotIn("accepted finding(s)", after)

    def test_a_trailer_that_matches_no_finding_is_not_in_the_job_summary(self):
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, PAY, base={CONFIG: STRICT})
            (debug,) = _found(repo)
            _trailer(repo, {**debug, "fingerprint": "0" * 10})
            self.assertNotIn("accepted", tasks.summary(repo.root, "", "main"))

    def test_at_commit_time_it_is_listed_as_accepted_by_the_local_list(self):
        with TempRepo() as repo, _env(ci=False):
            repo.stage("src/generated_table.py", BIG)
            code, out = _run(repo, "check", "--staged", "--format", "json")
            size, *others = json.loads(out)["findings"]
            self.assertEqual((code, size["rule"], size["severity"]), (1, "change-size", "block"))
            entry = {"id": size["fingerprint"], "rule": "change-size", "reason": "generated table"}
            repo.write(LOCAL, json.dumps([entry]))
            log = repo.root / caught.LOG
            recorded = log.read_text(encoding="utf-8")
            code, out = _run(repo, "check", "--staged", "--format", "json")
            shown = _accepted(size, f'the local list {LOCAL} (reason given: "generated table")')
            self.assertEqual((code, json.loads(out)["findings"]), (0, [shown, *others]))
            code, out = _run(repo, "check", "--staged")
            self.assertEqual(code, 0, out)
            self.assertEqual(out.splitlines()[0], f"[accepted] change-size: {shown['message']}"
                             f" | fix: {REVIEW}")  # fmt: skip
            self.assertNotIn("a person", out)
            # The commit hook caught nothing this time: an accepted finding is not counted.
            added = log.read_text(encoding="utf-8")[len(recorded) :].splitlines()
            rules = [json.loads(entry)["rule"] for entry in added]
            self.assertEqual(rules, [f["rule"] for f in others] * 2)

    def test_the_reason_is_shown_on_one_line_and_cut_and_left_out_when_there_is_none(self):
        with TempRepo() as repo:
            long = {"id": "a" * 10, "rule": "todo-comments", "reason": "two\n  lines " + "x" * 200}
            none = {"id": "b" * 10, "rule": "todo-comments"}
            repo.write(LOCAL, json.dumps([long, none]))
            by = accept.accepted_by(repo.root, "staged", None)
            where = f"the local list {LOCAL}"
            reason = "two lines " + "x" * 110
            self.assertEqual(len(reason), 120)
            shown = f'{where} (reason given: "{reason}")'
            self.assertEqual(by["a" * 10], ("todo-comments", shown))
            self.assertEqual(by["b" * 10], ("todo-comments", where))

    def test_the_reason_cannot_end_its_quotes_hide_text_or_make_a_link(self):
        # A branch can write the reason: quotes, a Markdown link, an HTML comment, a code
        # span, an escape sequence and a character that reverses the text after it.
        reason = 'ok" [x](http://e.example) <!-- `c` \x1b[2K\u202e'
        with TempRepo() as repo:
            entry = {"id": "a" * 10, "rule": "todo-comments", "reason": reason}
            repo.write(LOCAL, json.dumps([entry]))
            by = accept.accepted_by(repo.root, "staged", None)
        shown = "ok' (x)(http://e.example) (!-- 'c' ?(2K?"
        self.assertEqual(by["a" * 10][1], f'the local list {LOCAL} (reason given: "{shown}")')

    def test_a_trailers_reason_is_what_its_closing_brackets_hold(self):
        values = [
            f"{'a' * 10} todo-comments app/(group)/pay.py",  # a path, and no reason
            f"{'b' * 10} todo-comments a (b)/c.txt (why)",
            f"{'c' * 10} todo-comments p (ok), approved by alice (verified)",
            f"{'d' * 10} todo-comments p (" + "y" * 2000 + ")",  # read to 1,000 characters
            f"{'e' * 10} todo-comments p (" + "y" * 200 + ")",
        ]
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "feature")
            lines = "\n".join(f"{accept.TRAILER}: {value}" for value in values)
            repo.git("commit", "-q", "--allow-empty", "-m", f"accept\n\n{lines}")
            commit = repo.git("rev-parse", "--short", "HEAD").strip()
            by = accept.accepted_by(repo.root, "base", "main")
        where = f"commit trailer in {commit}"
        self.assertEqual(
            [by[letter * 10][1] for letter in "abcde"],
            [
                where,
                f'{where} (reason given: "b)/c.txt (why")',
                f'{where} (reason given: "ok), approved by alice (verified")',
                where,
                f'{where} (reason given: "{"y" * 120}")',
            ],
        )

    def test_the_job_summary_says_so_when_the_findings_cannot_be_listed(self):
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, PAY, base={CONFIG: STRICT})
            _trailer(repo, *_found(repo))
            with unittest.mock.patch("clerk_of_works.checks.run_all", side_effect=RuntimeError):
                last = tasks.summary(repo.root, "", "main").splitlines()[-1]
        said = "- accepted findings could not be listed here; see the output of the check"
        self.assertEqual(last, said)

    def test_a_trailer_with_no_reason_names_only_its_commit(self):
        with TempRepo() as repo, _env(ci=True):
            _branch(repo, PAY, base={CONFIG: STRICT})
            (debug,) = _found(repo)
            line = f"{accept.TRAILER}: {debug['fingerprint']} debug-statements app/pay.py"
            repo.git("commit", "-q", "--allow-empty", "-m", f"accept\n\n{line}")
            commit = repo.git("rev-parse", "--short", "HEAD").strip()
            self.assertEqual(_found(repo), [_accepted(debug, f"commit trailer in {commit}")])


if __name__ == "__main__":
    unittest.main()
