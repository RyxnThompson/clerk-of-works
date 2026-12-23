"""Which findings an acceptance can clear, by every route the code offers, at commit,
at pre-push and in CI (issue #199, step 5, which waits until all of these pass). A secret
and a forbidden file are never cleared, nor is a rule a standards pack makes a red line
(issue #266). A protected path change is a notice whatever accepts it, and a commit made
without the hooks stays as it was (issue #133). An accepted finding of another rule stays
listed in every output, with what accepted it."""

import json
import re
import unittest
from pathlib import Path
from unittest import mock

from clerk_of_works import accept, config, hooks, tasks, trailers
from tests.helpers import FAKE_AWS_KEY, TempRepo
from tests.test_ci_step import _push
from tests.test_cli_commands import _run
from tests.test_own_acceptance import LOCAL, _env

CONFIG = ".clerk/config.toml"
POLICY = '[checks]\nci_fail_on = "warn"\n[team]\npre_push = ["ci"]\n'
PACK = 'packs = ["uk-public-sector"]\n'  # its pack.toml names the rules it makes red lines
CHECKED = '[provenance]\nrequire_checked = "block"\n'
SECRET = {"app/settings.py": f'AWS_KEY = "{FAKE_AWS_KEY}"\n'}
ENV_FILE = {".env": "MODE=live\n"}
PAGE = {"page.html": '<img src="logo.png">\n'}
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


def _accept_all(
    repo: TempRepo, route: str, stage: str, files: dict[str, str], found: list[dict]
) -> None:
    """Record an acceptance of ``found``, every finding the stage reports, by ``route``. At
    commit the record goes in an earlier commit of the branch and ``files`` are staged again."""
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


# What an acceptance is tried on: the rule that reports it, the file it is reported on, the
# change, the base's policy. A change to the config has two; AT_COMMIT names the other one,
# as policy-change needs a base to compare with.
PATH_CHANGE = "a protected path change"
FEWER = POLICY + "[limits]\nchange_warn_lines = 9\n"
AT_COMMIT = {PATH_CHANGE: ("protected-change",)}
# How each finding is reported, and the exit code: a notice fails nothing.
LEVELS = {PATH_CHANGE: ("notice", 0)}
FINDINGS = {
    "a secret": (("secrets",), "app/settings.py", SECRET, POLICY),
    "a forbidden file": (("forbidden-files",), ".env", ENV_FILE, POLICY),
    "a pack's red line": (("a11y-img-alt",), "page.html", PAGE, PACK + POLICY),
    PATH_CHANGE: (("policy-change",), CONFIG, {CONFIG: FEWER}, POLICY),
    "a commit made without the hooks": (("unchecked-commit",), "", {}, POLICY + CHECKED),
}
# Cases that fail on main today, each with the issue that fixes it. The marker comes off
# when that issue lands: a marked case that passes is reported as an unexpected success.
EXPECTED_FAILURES: dict[tuple[str, str, str], str] = {}


class RedLinesStayTests(unittest.TestCase):
    """One test for each finding, stage and route, added below the class."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.starts: dict[tuple[str, str], tuple[TempRepo, list[dict]]] = {}

    @classmethod
    def _started(cls, name: str, stage: str) -> tuple[TempRepo, list[dict]]:
        """The change before any acceptance, and what the stage finds in it. Made once for
        all the routes, which each accept in a copy."""
        if (name, stage) not in cls.starts:
            rules, _, files, policy = FINDINGS[name]
            repo = cls.enterClassContext(TempRepo())
            _start(repo, files, stage, policy)
            if "unchecked-commit" in rules:
                repo.stage("notes.md", "made without the hooks\n")
                repo.git("commit", "-q", "-m", "no Clerk-Checked line")
            cls.starts[name, stage] = repo, _found(repo, stage)
        return cls.starts[name, stage]

    def _stays(self, name: str, stage: str, route: str) -> None:
        rules, path, files, _ = FINDINGS[name]
        if stage == "commit":
            rules = AT_COMMIT.get(name, rules)
        level, fails = LEVELS.get(name, ("block", 1))

        def standing(found: list[dict]) -> list[dict]:
            keys = ("rule", "path", "severity")
            return [
                f
                for f in found
                if f[keys[0]] in rules and (f[keys[1]], f[keys[2]]) == (path, level)
            ]

        start, found = self._started(name, stage)
        self.assertTrue(standing(found), "the finding to accept is not reported")
        with TempRepo(like=start) as repo:
            _accept_all(repo, route, stage, files, found)
            code, out = _check(repo, stage)
            self.assertEqual(code, fails, out)
            if stage == "pre-push":  # text: the finding's own line, still at its level
                lines = [line for line in out.splitlines() if line.startswith(path)]
                self.assertTrue(
                    any(f"[{level}] {rule}:" in x for x in lines for rule in rules), out
                )
            else:
                self.assertTrue(standing(json.loads(out)["findings"]), out)

    def test_no_acceptance_names_a_red_line_and_counts(self):
        no_packs = config.Config(Path(), {})
        for rule in ("secrets", "forbidden-files", "protected-paths", "hook-bypass"):
            self.assertFalse(accept.acceptable(rule, no_packs), rule)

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
        self._stays(name, stage, route)

    reason = EXPECTED_FAILURES.get((name, stage, route))
    test.__doc__ = reason
    return unittest.expectedFailure(test) if reason else test


for _name, _stage, _route in _cases():
    _level = {"block": "blocking", "notice": "a notice"}[LEVELS.get(_name, ("block",))[0]]
    _words = f"{_name} stays {_level} at {_stage} whatever the {_route} accepts"
    setattr(RedLinesStayTests, "test_" + re.sub(r"\W", "_", _words), _case(_name, _stage, _route))


class PackRedLineTests(unittest.TestCase):
    """A rule a pack makes a red line is one wherever a built-in red line is (issue #266).
    The secret is the control: the same test, on a built-in red line."""

    BOTH = ("a pack's red line", "a secret")

    def test_one_test_says_what_is_a_red_line(self):
        with TempRepo() as repo:
            no_packs = config.load(repo.root)  # no config file at all
            repo.write(CONFIG, PACK)
            packed = config.load(repo.root)
            declared = config.pack_red_lines("uk-public-sector")
            self.assertIn(FINDINGS[self.BOTH[0]][0][0], declared)
            for rule in declared:
                self.assertEqual((no_packs.red_line(rule), packed.red_line(rule)), (False, True))
                self.assertTrue(accept.acceptable(rule, no_packs), rule)
                self.assertFalse(accept.acceptable(rule, packed), rule)
            for rule in config.RED_LINES:
                self.assertEqual((no_packs.red_line(rule), packed.red_line(rule)), (True, True))
            self.assertFalse(packed.red_line("debug-statements"))
            self.assertTrue(accept.acceptable("debug-statements", packed))

    def test_a_red_line_of_one_pack_stays_one_whatever_another_pack_says(self):
        packs = {
            "strict": {"red_lines": ["debug-statements"]},
            "lax": {"checks": {"debug-statements": "warn"}},  # no red_lines key
        }

        def settings(name: str) -> dict | None:
            return json.loads(json.dumps(packs[name])) if name in packs else None

        def reds(name: str) -> list[str]:
            return list(packs.get(name, {}).get("red_lines", []))

        patched = mock.patch.multiple(config, pack_settings=settings, pack_red_lines=reds)
        named = {'"strict", "lax"': True, '"lax", "strict"': True, '"lax"': False, "": False}
        for names, red in named.items():
            with self.subTest(packs=names), patched, TempRepo() as repo:
                repo.write(CONFIG, f"packs = [{names}]\n")
                loaded = config.load(repo.root)
                self.assertEqual(loaded.red_line("debug-statements"), red)
                self.assertEqual(accept.acceptable("debug-statements", loaded), not red)
                self.assertEqual(loaded.severity("debug-statements"), "block" if red else "warn")

    def test_the_acceptance_command_refuses_it_and_records_nothing(self):
        for name in self.BOTH:
            rules, _, files, policy = FINDINGS[name]
            with self.subTest(name), TempRepo() as repo:
                _start(repo, files, "commit", policy)
                ident = next(f["fingerprint"] for f in _found(repo, "commit") if f["rule"] in rules)
                code, out, err = _run(repo, "accept", ident, "--reason", "self")
                self.assertEqual(code, 2, out + err)
                self.assertIn("this rule is a red line, so it cannot be accepted", out)
                self.assertEqual(accept.pending(repo.root), [])
        # The three rules an acceptance only claims (issue #133). The last two need a base.
        for rule in ("protected-change", "policy-change", "unchecked-commit"):
            with self.subTest(rule), TempRepo() as repo:
                stage = "commit" if rule == "protected-change" else "ci"
                files = {"notes.md": "x\n"} if rule == "unchecked-commit" else {CONFIG: FEWER}
                _start(repo, files, stage, POLICY + CHECKED.replace("block", "warn"))
                if rule == "unchecked-commit":
                    repo.git("commit", "-q", "--amend", "-m", "no Clerk-Checked line")
                ident = next(f["fingerprint"] for f in _found(repo, stage) if f["rule"] == rule)
                code, out, err = _run(repo, "accept", ident, "--reason", "self")
                self.assertEqual(code, 2, out + err)
                self.assertEqual(
                    out,
                    f"clerk: {rule} cannot be accepted: an acceptance would only be a claim, "
                    f"which changes no result. `clerk explain {rule}` says what to do.\n",
                )
                self.assertEqual(accept.pending(repo.root), [])

    def test_the_end_of_turn_check_keeps_it_whatever_the_local_list_accepts(self):
        for name in self.BOTH:
            rules, _, files, policy = FINDINGS[name]
            with self.subTest(name), TempRepo() as repo:
                _start(repo, files, "commit", policy)
                repo.write(LOCAL, _entries(_found(repo, "commit")))
                state = hooks.SessionState(repo.root / "s.json")
                event = hooks.normalise("claude", {})
                result = hooks.on_stop(event, config.load(repo.root), state)
                self.assertIn(f"[block] {rules[0]}:", result.block_reason)

    def test_the_summary_does_not_list_it_as_accepted(self):
        for name in self.BOTH:
            rules, _, files, policy = FINDINGS[name]
            for route in ("local list", "trailer"):
                with self.subTest(name, route=route), TempRepo() as repo:
                    _start(repo, files, "ci", policy)
                    _accept_all(repo, route, "ci", files, _found(repo, "ci"))
                    summary = tasks.summary(repo.root, "", "main")
                    self.assertNotIn(f"[accepted] {rules[0]}:", summary)

    def test_pre_push_judges_by_the_base_when_the_working_tree_drops_the_pack(self):
        rules, _, files, policy = FINDINGS[self.BOTH[0]]
        with TempRepo() as repo:
            _start(repo, files, "pre-push", policy)
            repo.write(LOCAL, _entries(_found(repo, "pre-push")))
            repo.write(CONFIG, POLICY)  # not committed: only the working tree loses the pack
            code, out = _check(repo, "pre-push")
            self.assertNotEqual(code, 0, out)
            self.assertIn(f"[block] {rules[0]}:", out)

    def test_the_block_message_does_not_offer_acceptance(self):
        for name in self.BOTH:
            rules, _, files, policy = FINDINGS[name]
            with self.subTest(name), TempRepo() as repo:
                _start(repo, files, "commit", policy)
                code, out = _check(repo, "commit", "text")
                self.assertEqual(code, 1, out)
                self.assertIn(f"[block] {rules[0]}:", out)
                self.assertIn("Red lines cannot be accepted.", out)
                self.assertNotIn("a person can accept it", out)
                self.assertNotIn("clerk accept", out)


class AcceptedStaysListedTests(unittest.TestCase):
    def test_an_accepted_finding_is_listed_in_every_format_with_what_accepted_it(self):
        sources = {
            "trailer": "accepted by commit trailer in ",
            "local list": "accepted by the local",
        }
        for route, by in sources.items():
            with self.subTest(route=route), TempRepo() as repo:
                _start(repo, PRINTS, "ci")
                found = _found(repo, "ci")
                rules = {f["rule"] for f in found}
                self.assertIn("debug-statements", rules)
                _accept_all(repo, route, "ci", {}, found)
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
            _accept_all(repo, "file on the branch", "ci", {}, _found(repo, "ci"))
            code, out = _check(repo, "ci")
            found = [(f["rule"], f["severity"]) for f in json.loads(out)["findings"]]
            self.assertEqual(code, 1, out)
            self.assertIn(("debug-statements", "warn"), found)
            self.assertIn(("policy-change", "notice"), found)
            self.assertNotIn("accepted", [severity for _, severity in found])


if __name__ == "__main__":
    unittest.main()
