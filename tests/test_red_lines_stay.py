"""Which findings an acceptance can clear, by every route the code offers, at commit,
at pre-push and in CI (issue #199, step 5, which waits until all of these pass). A secret
and a forbidden file are never cleared. An accepted finding of another rule stays listed
in every output, with what accepted it. The cases marked as expected failures are the gap."""

import json
import re
import unittest

from clerk_of_works import accept, tasks, trailers
from tests.helpers import FAKE_AWS_KEY, TempRepo
from tests.test_ci_step import _push
from tests.test_cli_commands import _run
from tests.test_own_acceptance import LOCAL, _env

CONFIG = ".clerk/config.toml"
POLICY = '[checks]\nci_fail_on = "warn"\n[team]\npre_push = ["ci"]\n'
CHECKED = '[provenance]\nrequire_checked = "block"\n'
SECRET = {"app/settings.py": f'AWS_KEY = "{FAKE_AWS_KEY}"\n'}
ENV_FILE = {".env": "MODE=live\n"}
PRINTS = {
    "app/pay.py": "def pay(amount):\n    print(amount)\n    return amount\n",
    "tests/test_pay.py": "from app.pay import pay\n\n\ndef test_pay():\n    assert pay(3) == 3\n",
}
ROUTES = ("local list", "trailer", "file on the branch")
# A commit is not judged against a base, so no trailer is read there, and a list that an
# earlier commit of the branch added is read as the local list.
COMMIT_ROUTES = ("local list", "file on the branch")
STAGES = ("commit", "pre-push", "ci")
FORMATS = ("text", "json", "sarif", "junit", "codequality")


def _check(repo: TempRepo, stage: str, fmt: str = "json") -> tuple[int, str]:
    """The check each stage runs. Pre-push prints text only, so its code is what counts."""
    if stage == "pre-push":
        code, out, err = _push(repo)
        return code, out + err
    args = ("--staged",) if stage == "commit" else ("--base", "main")
    with _env(ci=stage == "ci"):
        code, out, err = _run(repo, "check", *args, "--format", fmt)
    return code, out + err


def _found(repo: TempRepo, stage: str) -> list[dict]:
    return json.loads(_check(repo, "ci" if stage == "pre-push" else stage)[1])["findings"]


def _start(repo: TempRepo, files: dict[str, str], stage: str, policy: str = POLICY) -> None:
    """``policy`` on main, then ``files`` on a branch: staged at commit, else committed."""
    repo.write(CONFIG, policy)
    repo.git("add", "-A")
    repo.git("commit", "-q", "-m", "policy")
    repo.git("checkout", "-q", "-b", "feature")
    for rel, text in files.items():
        repo.stage(rel, text)
    if stage != "commit":
        _commit(repo, "change")


def _commit(repo: TempRepo, message: str, *trailer_lines: str) -> None:
    lines = [f"{trailers.CHECKED_TRAILER}: 0.8.0", *trailer_lines]
    repo.git("commit", "-q", "--allow-empty", "-m", message + "\n\n" + "\n".join(lines))


def _entries(found: list[dict]) -> str:
    keys = ("fingerprint", "rule", "path")
    return json.dumps([{"id": f[keys[0]], "rule": f[keys[1]], "path": f[keys[2]]} for f in found])


def _accept_all(repo: TempRepo, route: str, stage: str, files: dict[str, str]) -> None:
    """Record an acceptance of every finding the stage reports, by ``route``. At commit
    the record goes in an earlier commit of the branch and ``files`` are staged again."""
    found = _found(repo, stage)
    if stage == "commit" and route != "local list":
        repo.git("reset", "-q")
    if route == "file on the branch":  # committed first: it changes the files of the change
        repo.stage(LOCAL, "[]")
        _commit(repo, "list")
        repo.write(LOCAL, _entries(found if stage == "commit" else _found(repo, stage)))
        repo.git("commit", "-q", "--amend", "--no-edit", LOCAL)
    elif route == "trailer":
        lines = [f"{f['fingerprint']} {f['rule']} (self)" for f in found]
        _commit(repo, "accept", *(f"{accept.TRAILER}: {line}" for line in lines))
    else:
        repo.write(LOCAL, _entries(found))
    if stage == "commit":
        repo.git("add", "-f", *files)


# What an acceptance is tried on: the rules that may report it (#133 may report a protected
# path at commit under either), the file it is reported on, the change, the base's policy.
PROTECTED = ("policy-change", "protected-paths")
FINDINGS = {
    "a secret": (("secrets",), "app/settings.py", SECRET, POLICY),
    "a forbidden file": (("forbidden-files",), ".env", ENV_FILE, POLICY),
    "a protected path change": (PROTECTED, CONFIG, {CONFIG: POLICY + "[limits]\nx = 9\n"}, POLICY),
    "a commit made without the hooks": (("unchecked-commit",), "", {}, POLICY + CHECKED),
}
# Cases that fail on main today, each with the issue that fixes it. The marker comes off
# when that issue lands: a marked case that passes is reported as an unexpected success.
AT_COMMIT = "#133: a protected-path change is not reported at commit"
CLEARED = "#138 step 3: a trailer or the local list still clears this at pre-push and in CI"
EXPECTED_FAILURES = {
    ("a protected path change", "commit", route): AT_COMMIT for route in COMMIT_ROUTES
}
EXPECTED_FAILURES |= {
    (name, stage, route): CLEARED
    for name in ("a protected path change", "a commit made without the hooks")
    for stage in ("pre-push", "ci")
    for route in ("local list", "trailer")
}


class RedLinesStayTests(unittest.TestCase):
    """One test for each finding, stage and route, added below the class."""

    def _still_blocks(self, name: str, stage: str, route: str) -> None:
        rules, path, files, policy = FINDINGS[name]

        def blocking(found: list[dict]) -> list[dict]:
            keys = ("rule", "path", "severity")
            return [
                f
                for f in found
                if f[keys[0]] in rules and (f[keys[1]], f[keys[2]]) == (path, "block")
            ]

        with TempRepo() as repo:
            _start(repo, files, stage, policy)
            if "unchecked-commit" in rules:
                repo.stage("notes.md", "made without the hooks\n")
                repo.git("commit", "-q", "-m", "no Clerk-Checked line")
            self.assertTrue(blocking(_found(repo, stage)), "the finding to accept is not reported")
            _accept_all(repo, route, stage, files)
            code, out = _check(repo, stage)
            self.assertNotEqual(code, 0, out)
            if stage == "pre-push":  # text: the finding's own line, still marked as blocking
                lines = [line for line in out.splitlines() if line.startswith(path)]
                self.assertTrue(any(f"[block] {rule}:" in x for x in lines for rule in rules), out)
            else:
                self.assertTrue(blocking(json.loads(out)["findings"]), out)

    def test_no_acceptance_names_a_red_line_and_counts(self):
        for rule in ("secrets", "forbidden-files", "protected-paths", "hook-bypass"):
            self.assertFalse(accept.acceptable(rule), rule)

    def test_every_expected_failure_names_a_case_that_runs(self):
        self.assertEqual(set(EXPECTED_FAILURES) - set(_cases()), set())


def _cases() -> list[tuple[str, str, str]]:
    """Every finding at every stage by every route. A commit made without the hooks has
    no commit stage: the commit hook is what it skipped."""
    stages = {name: STAGES[name == "a commit made without the hooks" :] for name in FINDINGS}
    return [
        (name, stage, route)
        for name in FINDINGS
        for stage in stages[name]
        for route in (COMMIT_ROUTES if stage == "commit" else ROUTES)
    ]


def _case(name: str, stage: str, route: str):
    def test(self: RedLinesStayTests) -> None:
        self._still_blocks(name, stage, route)

    reason = EXPECTED_FAILURES.get((name, stage, route))
    test.__doc__ = reason
    return unittest.expectedFailure(test) if reason else test


for _name, _stage, _route in _cases():
    _words = f"{_name} stays blocking at {_stage} whatever the {_route} accepts"
    setattr(RedLinesStayTests, "test_" + re.sub(r"\W", "_", _words), _case(_name, _stage, _route))


class AcceptedStaysListedTests(unittest.TestCase):
    def test_an_accepted_finding_is_listed_in_every_format_with_what_accepted_it(self):
        sources = {
            "trailer": "accepted by commit trailer in ",
            "local list": "accepted by the local",
        }
        for route, by in sources.items():
            with self.subTest(route=route), TempRepo() as repo:
                _start(repo, PRINTS, "ci")
                rules = {f["rule"] for f in _found(repo, "ci")}
                self.assertIn("debug-statements", rules)
                _accept_all(repo, route, "ci", {})
                for fmt in FORMATS:
                    code, out = _check(repo, "ci", fmt)
                    self.assertEqual(code, 0, out)
                    for rule in rules:
                        self.assertIn(rule, out, fmt)
                    self.assertGreaterEqual(out.count(by), len(rules), (fmt, out))
                    self.assertNotIn("a person", out)
                with _env(ci=True):
                    summary = tasks.summary(repo.root, "", "main")
                self.assertGreaterEqual(summary.count(by), len(rules), summary)

    def test_a_list_the_branch_commits_accepts_nothing_and_is_reported(self):
        with TempRepo() as repo:
            _start(repo, PRINTS, "ci")
            _accept_all(repo, "file on the branch", "ci", {})
            code, out = _check(repo, "ci")
            found = [(f["rule"], f["severity"]) for f in json.loads(out)["findings"]]
            self.assertEqual(code, 1, out)
            self.assertIn(("debug-statements", "warn"), found)
            self.assertIn(("policy-change", "block"), found)
            self.assertNotIn("accepted", [severity for _, severity in found])


if __name__ == "__main__":
    unittest.main()
