"""A branch is judged by its base branch's policy, not by its own (issue #130)."""

import contextlib
import io
import json
import unittest
import unittest.mock

from clerk_of_works import checks, cli, git
from clerk_of_works.config import load
from tests.helpers import TempRepo

CONFIG = ".clerk/config.toml"
PRINTS = "def pay(amount):\n    print(amount)\n    return amount\n"


def _branch(repo: TempRepo, files: dict[str, str], base: dict[str, str] | None = None) -> None:
    """Commit ``base`` on main, then ``files`` on a feature branch."""
    for rel, text in (base or {}).items():
        repo.write(rel, text)
    if base:
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "base")
    repo.git("checkout", "-q", "-b", "feature")
    for rel, text in files.items():
        repo.write(rel, text)
    repo.git("add", "-A", "-f")
    repo.git("commit", "-q", "-m", "change")


def _run(repo: TempRepo, *args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = cli.main(["-C", str(repo.root), *args])
    return code, out.getvalue()


def _rules(repo: TempRepo) -> list[str]:
    _, out = _run(repo, "check", "--base", "main", "--format", "json")
    return [f["rule"] for f in json.loads(out)["findings"]]


class LoadFromRefTests(unittest.TestCase):
    def test_reads_the_config_committed_at_the_ref(self):
        with TempRepo() as repo:
            _branch(
                repo,
                {CONFIG: '[checks]\ndebug-statements = "off"\n'},
                base={CONFIG: '[checks]\ndebug-statements = "block"\n'},
            )
            self.assertEqual(load(repo.root).severity("debug-statements"), "off")
            self.assertEqual(load(repo.root, ref="main").severity("debug-statements"), "block")

    def test_defaults_when_the_ref_has_no_config(self):
        with TempRepo() as repo:
            _branch(repo, {CONFIG: '[checks]\ndebug-statements = "off"\n'})
            self.assertEqual(load(repo.root, ref="main").severity("debug-statements"), "warn")

    def test_warns_when_the_ref_cannot_be_read(self):
        with TempRepo() as repo:
            config = load(repo.root, ref="no-such-branch")
            self.assertEqual(
                config.warnings, ["cannot read base no-such-branch; using the default rules"]
            )

    def test_warns_when_git_cannot_run(self):
        with TempRepo() as repo:
            root = load(repo.root).root
            with unittest.mock.patch("clerk_of_works.config.subprocess.run", side_effect=OSError):
                config = load(root, ref="main")
            self.assertEqual(config.warnings, ["cannot read base main; using the default rules"])

    def test_red_lines_still_hold_in_a_base_config(self):
        with TempRepo() as repo:
            _branch(repo, {"a.txt": "a\n"}, base={CONFIG: '[checks]\nsecrets = "off"\n'})
            config = load(repo.root, ref="main")
            self.assertEqual(config.severity("secrets"), "block")
            self.assertTrue(config.warnings)


class CheckUsesBasePolicyTests(unittest.TestCase):
    def test_branch_cannot_switch_off_a_check_for_itself(self):
        with TempRepo() as repo:
            _branch(repo, {CONFIG: '[checks]\ndebug-statements = "off"\n', "app/pay.py": PRINTS})
            self.assertIn("debug-statements", _rules(repo))

    def test_branch_cannot_turn_a_block_into_a_warning_in_ci(self):
        with TempRepo() as repo:
            _branch(
                repo,
                {CONFIG: '[checks]\nci_fail_on = "block"\n', "app/pay.py": PRINTS},
                base={CONFIG: '[checks]\nci_fail_on = "warn"\npolicy-change = "off"\n'},
            )
            with unittest.mock.patch.dict("os.environ", {"CI": "true"}):
                code, out = _run(repo, "check", "--base", "main")
            self.assertEqual(code, 1, out)
            self.assertIn("debug-statements", out)

    def test_staged_and_worktree_checks_still_use_the_working_config(self):
        with TempRepo() as repo:
            repo.stage(CONFIG, '[checks]\ndebug-statements = "off"\n')
            repo.git("commit", "-q", "-m", "config")
            repo.stage("app/pay.py", PRINTS)
            _, out = _run(repo, "check")
            self.assertNotIn("debug-statements", out)

    def test_scan_uses_the_base_policy_unless_scanning_the_worktree(self):
        with TempRepo() as repo:
            _branch(repo, {CONFIG: '[checks]\nsecurity-issue = "off"\n'})
            for args, expected in ((["--base", "main"], "block"), (["--worktree"], "off")):
                with (
                    self.subTest(args=args),
                    unittest.mock.patch.object(cli.security, "scan", return_value=[]) as scan,
                ):
                    _run(repo, "scan", *args)
                    self.assertEqual(scan.call_args[0][0].severity("security-issue"), expected)

    def test_scan_reads_the_config_from_the_base_it_diffs_against(self):
        """In CI there is often no local main, only origin/main."""
        with TempRepo() as repo:
            repo.stage(CONFIG, '[checks]\nsecurity-issue = "warn"\n')
            repo.git("commit", "-q", "-m", "config")
            repo.git("remote", "add", "origin", str(repo.root))
            repo.git("update-ref", "refs/remotes/origin/main", "main")
            _branch(repo, {CONFIG: "[checks]\n"})
            repo.git("branch", "-D", "main")
            with unittest.mock.patch.object(cli.security, "scan", return_value=[]) as scan:
                _, out = _run(repo, "scan", "--base", "main")
            self.assertEqual(scan.call_args[0][0].severity("security-issue"), "warn", out)

    def test_coverage_uses_the_base_policy(self):
        with TempRepo() as repo:
            lines = "".join(f"x{n} = {n}\n" for n in range(1, 11))
            _branch(repo, {CONFIG: '[checks]\ndiff-coverage = "off"\n', "app/core.py": lines})
            rows = "".join(f'<line number="{n}" hits="0"/>' for n in range(1, 11))
            repo.write(
                "coverage.xml",
                f'<coverage><packages><package><classes><class filename="app/core.py">'
                f"<lines>{rows}</lines></class></classes></package></packages></coverage>",
            )
            code, out = _run(repo, "coverage", "--base", "main")
            self.assertEqual(code, 1, out)
            self.assertIn("diff-coverage", out)


class PolicyChangeTests(unittest.TestCase):
    def test_config_change_is_named(self):
        with TempRepo() as repo:
            _branch(repo, {CONFIG: '[checks]\ndebug-statements = "off"\n'})
            code, out = _run(repo, "check", "--base", "main", "--format", "json")
            self.assertEqual(code, 1, out)
            finding = json.loads(out)["findings"][0]
            finding.pop("fingerprint")
            self.assertEqual(
                finding,
                {
                    "rule": "policy-change",
                    "severity": "block",
                    "message": "branch changes its own clerk policy"
                    ' (adds [checks]; debug-statements = "off"); it is judged by the base\'s',
                    "path": CONFIG,
                    "line": 2,
                    "fix": "a person reviews it and accepts it with `clerk accept <id>`",
                },
            )

    def test_long_config_change_names_three_settings(self):
        settings = "".join(f"s{n} = {n}\n" for n in range(1, 6))
        with TempRepo() as repo:
            _branch(repo, {CONFIG: settings})
            _, out = _run(repo, "check", "--base", "main")
            self.assertIn("adds s1 = 1; s2 = 2; s3 = 3 and 2 more", out)
        with TempRepo() as repo:
            _branch(repo, {CONFIG: "".join(settings.splitlines(True)[:3])})
            _, out = _run(repo, "check", "--base", "main")
            self.assertIn("adds s1 = 1; s2 = 2; s3 = 3)", out)

    def test_moving_the_config_away_or_into_place_is_reported(self):
        # Git sees a file moved over the config as an edit of the config.
        cases = (
            (CONFIG, ".clerk/old.toml", f"branch moves {CONFIG} to .clerk/old.toml;"),
            (
                ".clerk/spare.toml",
                CONFIG,
                'branch changes its own clerk policy (adds debug-statements = "block");',
            ),
        )
        for old, new, message in cases:
            with self.subTest(old=old, new=new), TempRepo() as repo:
                repo.stage(old, '[checks]\ndebug-statements = "block"\n')
                if old != CONFIG:
                    repo.stage(CONFIG, "[checks]\n")
                repo.git("commit", "-q", "-m", "config")
                repo.git("checkout", "-q", "-b", "feature")
                if old != CONFIG:
                    repo.git("rm", "-q", CONFIG)
                repo.git("mv", old, new)
                repo.git("commit", "-q", "-m", "move")
                _, out = _run(repo, "check", "--base", "main")
                self.assertIn(f"[block] policy-change: {message}", out)

    def test_a_later_config_edit_needs_a_new_acceptance(self):
        with TempRepo() as repo:
            _branch(repo, {CONFIG: '[checks]\nchange-size = "warn"\n'})
            first = json.loads(_run(repo, "check", "--base", "main", "--format", "json")[1])
            repo.write(CONFIG, '[checks]\nchange-size = "warn"\ndebug-statements = "off"\n')
            repo.git("commit", "-q", "-am", "relax more")
            second = json.loads(_run(repo, "check", "--base", "main", "--format", "json")[1])
            ids = [doc["findings"][0]["fingerprint"] for doc in (first, second)]
            self.assertNotEqual(ids[0], ids[1])

    def test_removed_config_is_reported(self):
        with TempRepo() as repo:
            repo.stage(CONFIG, '[checks]\ndebug-statements = "block"\n')
            repo.git("commit", "-q", "-m", "config")
            repo.git("checkout", "-q", "-b", "feature")
            repo.git("rm", "-q", CONFIG)
            repo.git("commit", "-q", "-m", "drop config")
            self.assertIn("policy-change", _rules(repo))

    def test_comment_only_config_change_is_quiet(self):
        with TempRepo() as repo:
            _branch(
                repo,
                {CONFIG: "# Our settings.\n[checks]\n"},
                base={CONFIG: "[checks]\n"},
            )
            self.assertNotIn("policy-change", _rules(repo))

    def test_not_reported_at_commit_time(self):
        with TempRepo() as repo:
            repo.stage(CONFIG, '[checks]\ndebug-statements = "off"\n')
            findings, _ = checks.run_all(git.collect(repo.root, "staged"), load(repo.root))
            self.assertNotIn("policy-change", [f.rule for f in findings])


if __name__ == "__main__":
    unittest.main()
