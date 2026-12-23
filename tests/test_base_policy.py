"""A branch is judged by its base branch's policy, not by its own (issue #130)."""

import contextlib
import io
import json
import os
import unittest
import unittest.mock
from pathlib import Path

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
            self.assertEqual(code, 0, out)
            first, finding = json.loads(out)["findings"]
            self.assertEqual((first["rule"], first["path"]), ("protected-change", CONFIG))
            finding.pop("fingerprint")
            self.assertEqual(
                finding,
                {
                    "rule": "policy-change",
                    "severity": "notice",
                    "message": "branch changes its own clerk policy"
                    ' (checks.debug-statements: unset to "off"); it is judged by the base\'s',
                    "path": CONFIG,
                    "line": 2,
                    "fix": "a person reviews this change before it is merged",
                },
            )

    def test_long_config_change_names_three_settings(self):
        settings = "".join(f"s{n} = {n}\n" for n in range(1, 6))
        with TempRepo() as repo:
            _branch(repo, {CONFIG: settings})
            _, out = _run(repo, "check", "--base", "main")
            self.assertIn("(s1: unset to 1; s2: unset to 2; s3: unset to 3 and 2 more)", out)
        with TempRepo() as repo:
            _branch(repo, {CONFIG: "".join(settings.splitlines(True)[:3])})
            _, out = _run(repo, "check", "--base", "main")
            self.assertIn("(s1: unset to 1; s2: unset to 2; s3: unset to 3)", out)

    def test_moving_the_config_away_or_into_place_is_reported(self):
        # Git sees a file moved over the config as an edit of the config.
        cases = (
            (CONFIG, ".clerk/old.toml", f"branch moves {CONFIG} to .clerk/old.toml;"),
            (
                ".clerk/spare.toml",
                CONFIG,
                'branch changes its own clerk policy (checks.debug-statements: unset to "block");',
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
                self.assertIn(f"[notice] policy-change: {message}", out)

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

    def test_attributes_that_hide_a_diff_are_named(self):
        for line in ("*.py -diff", "src/** binary"):
            with self.subTest(line=line), TempRepo() as repo:
                _branch(repo, {"sub/.gitattributes": line + "\n"})
                _, out = _run(repo, "check", "--base", "main")
                self.assertIn("sub/.gitattributes:1 [notice] policy-change", out)
                self.assertIn(line, out)

    def test_other_attributes_are_quiet(self):
        # The clerk ignores diff drivers, and !diff leaves git to judge by content.
        quiet = (
            "* text=auto eol=lf",
            "CHANGELOG.md merge=union",
            "*.sh diff",
            "*.py diff=python",
            "*.psd filter=lfs diff=lfs merge=lfs -text",
            "*.go !diff",
        )
        for line in quiet:
            with self.subTest(line=line), TempRepo() as repo:
                _branch(repo, {".gitattributes": line + "\n"})
                self.assertNotIn("policy-change", _rules(repo))

    def test_edits_that_change_no_setting_are_quiet(self):
        base = '[checks]\nci_fail_on = "warn"\nchange-size = "warn"\n'
        edits = {
            "comment on a setting": base.replace('"warn"\nc', '"warn"  # in CI\nc'),
            "settings reordered": '[checks]\nchange-size = "warn"\nci_fail_on = "warn"\n',
            "line endings only": base.replace("\n", "\r\n"),
        }
        for name, text in edits.items():
            with self.subTest(name), TempRepo() as repo:
                # Keep the endings as written: Windows runners set core.autocrlf.
                repo.git("config", "core.autocrlf", "false")
                repo.stage(CONFIG, base)
                repo.git("commit", "-q", "-m", "config")
                repo.git("checkout", "-q", "-b", "feature")
                (repo.root / CONFIG).write_bytes(text.encode())
                repo.git("commit", "-q", "-am", "edit")
                self.assertNotIn("policy-change", _rules(repo))

    def test_names_settings_changed_and_removed(self):
        with TempRepo() as repo:
            _branch(
                repo,
                {CONFIG: '[checks]\ndebug-statements = "off"\n'},
                base={CONFIG: '[checks]\ndebug-statements = "warn"\nchange-size = "block"\n'},
            )
            _, out = _run(repo, "check", "--base", "main")
            self.assertIn(
                '(checks.change-size: "block" to unset; checks.debug-statements: "warn" to "off")',
                out,
            )

    def test_compares_with_where_the_branch_left_the_base(self):
        """A later config change on the base is not the branch's."""
        with TempRepo() as repo:
            _branch(repo, {CONFIG: '[checks]\ndebug-statements = "off"\n'})
            repo.git("checkout", "-q", "main")
            repo.stage(CONFIG, '[checks]\nchange-size = "block"\n')
            repo.git("commit", "-q", "-m", "base moves on")
            repo.git("checkout", "-q", "feature")
            _, out = _run(repo, "check", "--base", "main")
            self.assertIn('(checks.debug-statements: unset to "off");', out)

    def test_a_value_of_another_type_is_a_change(self):
        with TempRepo() as repo:
            _branch(repo, {CONFIG: "[checks]\nx = 1\n"}, base={CONFIG: "[checks]\nx = true\n"})
            _, out = _run(repo, "check", "--base", "main")
            self.assertIn("(checks.x: true to 1)", out)

    def test_config_that_is_not_toml_is_named_by_its_lines(self):
        with TempRepo() as repo:
            _branch(repo, {CONFIG: "[checks\n"}, base={CONFIG: "[checks]\n"})
            _, out = _run(repo, "check", "--base", "main")
            self.assertIn("(adds [checks, removes [checks])", out)

    def test_not_reported_at_commit_time(self):
        with TempRepo() as repo:
            repo.stage(".gitattributes", "*.py -diff\n")
            findings, _ = checks.run_all(git.collect(repo.root, "staged"), load(repo.root))
            self.assertNotIn("policy-change", [f.rule for f in findings])


class AttributesCannotHideLinesTests(unittest.TestCase):
    def _added(self, changes: list[git.FileChange], path: str) -> list[str]:
        return [text for _, text in next(c for c in changes if c.path == path).added]

    def test_base_mode_reads_a_file_marked_minus_diff(self):
        with TempRepo() as repo:
            _branch(repo, {".gitattributes": "*.py -diff\n", "app/pay.py": PRINTS})
            changes = git.collect(repo.root, "base", "main")
            self.assertIn("    print(amount)", self._added(changes, "app/pay.py"))

    def test_staged_mode_reads_a_file_marked_binary(self):
        pay = Path("app/pay.py")
        with TempRepo() as repo:
            # Bytes, not text: `binary` also turns off line-ending conversion, so on
            # Windows a text write (\r\n) would differ on every line, not just the new ones.
            (repo.root / pay).parent.mkdir(parents=True)
            (repo.root / pay).write_bytes(b"x = 1\n")
            repo.git("add", pay.as_posix())
            repo.git("commit", "-q", "-m", "pay")
            repo.write(".gitattributes", "*.py binary\n")
            (repo.root / pay).write_bytes(("x = 1\n" + PRINTS).encode())
            repo.git("add", ".gitattributes", pay.as_posix())
            changes = git.collect(repo.root, "staged")
            self.assertEqual(self._added(changes, "app/pay.py")[0], "def pay(amount):")
            self.assertFalse(next(c for c in changes if c.path == "app/pay.py").binary)

    def test_worktree_mode_reads_a_file_marked_minus_diff(self):
        with TempRepo() as repo:
            repo.stage("app/pay.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "pay")
            repo.write(".gitattributes", "*.py -diff\n")
            repo.write("app/pay.py", "x = 2\n")
            changes = git.collect(repo.root, "worktree")
            self.assertEqual(self._added(changes, "app/pay.py"), ["x = 2"])

    def test_attributes_the_project_already_set_still_hide_lines(self):
        """They are the project's policy, as its config is: vendored or data files."""
        with TempRepo() as repo:
            _branch(repo, {"vendor/lib.py": PRINTS}, base={".gitattributes": "vendor/** -diff\n"})
            base = git.collect(repo.root, "base", "main")
            repo.write("vendor/lib.py", PRINTS + "x = 1\n")
            repo.git("add", "vendor/lib.py")
            for mode, changes in (("base", base), ("staged", git.collect(repo.root, "staged"))):
                with self.subTest(mode):
                    change = next(c for c in changes if c.path == "vendor/lib.py")
                    self.assertTrue(change.binary)
                    self.assertEqual(change.added, [])

    def test_only_paths_the_project_marked_stay_hidden(self):
        with TempRepo() as repo:
            _branch(
                repo,
                {".gitattributes": "vendor/** -diff\napp/** -diff\n", "app/pay.py": PRINTS},
                base={".gitattributes": "vendor/** -diff\n"},
            )
            changes = git.collect(repo.root, "base", "main")
            self.assertIn("    print(amount)", self._added(changes, "app/pay.py"))

    def test_a_textconv_driver_does_not_rewrite_what_is_checked(self):
        with TempRepo() as repo:
            repo.git("config", "diff.hide.textconv", "true")
            repo.stage(".gitattributes", "*.py diff=hide\n")
            repo.git("commit", "-q", "-m", "attrs")
            repo.stage("app/pay.py", PRINTS)
            changes = git.collect(repo.root, "staged")
            self.assertIn("    print(amount)", self._added(changes, "app/pay.py"))

    @unittest.skipIf(os.name == "nt", "Windows file names cannot hold : or *")
    def test_a_file_named_like_a_pathspec_is_read_literally(self):
        with TempRepo() as repo:
            _branch(repo, {".gitattributes": "*.py -diff\n", ":(glob)*.py": PRINTS})
            repo.stage("other.py", "x = 1\n")
            repo.git("commit", "-q", "-m", "other")
            changes = git.collect(repo.root, "base", "main")
            paths = sorted(c.path for c in changes)
            self.assertEqual(paths, [".gitattributes", ":(glob)*.py", "other.py"])
            self.assertIn("    print(amount)", self._added(changes, ":(glob)*.py"))

    def test_a_renamed_hidden_file_still_shows_its_lines(self):
        with TempRepo() as repo:
            repo.stage("app/pay.py", PRINTS)
            repo.git("commit", "-q", "-m", "pay")
            repo.git("checkout", "-q", "-b", "feature")
            repo.write(".gitattributes", "*.py -diff\n")
            repo.git("mv", "app/pay.py", "app/money.py")
            repo.write("app/money.py", PRINTS + "print('moved')\n")
            repo.git("add", "-A")
            repo.git("commit", "-q", "-m", "move")
            changes = git.collect(repo.root, "base", "main")
            self.assertIn("print('moved')", self._added(changes, "app/money.py"))

    def test_a_real_binary_file_stays_binary(self):
        with TempRepo() as repo:
            data = b"\x00\x01PNG" + b"print(1)\n" * 3
            _branch(repo, {".gitattributes": "*.dat binary\n"})
            (repo.root / "pic.dat").write_bytes(data)
            repo.git("add", "pic.dat")
            repo.git("commit", "-q", "-m", "pic")
            change = next(c for c in git.collect(repo.root, "base", "main") if c.path == "pic.dat")
            self.assertTrue(change.binary)
            self.assertEqual(change.added, [])
            self.assertTrue(change.raw)


if __name__ == "__main__":
    unittest.main()
