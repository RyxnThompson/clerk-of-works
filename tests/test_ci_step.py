"""The pre-push `ci` step refuses a push on exactly what CI's clerk job would fail."""

import contextlib
import io
import json
import os
import re
import sys
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from clerk_of_works import caught, cli
from clerk_of_works.config import load
from tests.helpers import TempRepo
from tests.test_cli_commands import _run

POLICY = '[checks]\nci_fail_on = "{level}"\n[team]\npre_push = ["ci"]\n{extra}'
DEBUG = "def pay(amount):\n    print(amount)\n    return amount\n"
CLEAN = "def pay(amount):\n    return amount\n"
TEST = "from app.pay import pay\n\n\ndef test_pay():\n    assert pay(3) == 3\n"
# Writes a Cobertura report saying the first file's lines 1-3 never ran.
WRITER = (
    "import pathlib\n"
    "pathlib.Path('coverage.xml').write_text(\n"
    "    '<coverage><packages><package><classes>'\n"
    "    '<class filename=\"app/pay.py\"><lines>'\n"
    "    + ''.join(f'<line number=\"{n}\" hits=\"0\"/>' for n in range(1, 4))\n"
    "    + '</lines></class></classes></package></packages></coverage>'\n"
    ")\n"
)
FULL = (
    '<coverage><packages><package><classes><class filename="app/pay.py"><lines>'
    + "".join(f'<line number="{n}" hits="1"/>' for n in range(1, 4))
    + "</lines></class></classes></package></packages></coverage>"
)


def _setup(repo: TempRepo, level: str = "warn", extra: str = "") -> None:
    repo.write(".clerk/config.toml", POLICY.format(level=level, extra=extra))
    repo.write("write_report.py", WRITER)
    repo.git("add", "-A")
    repo.git("commit", "-q", "-m", "policy")


def _branch(repo: TempRepo, files: dict[str, str], name: str = "feature") -> None:
    repo.git("checkout", "-q", "-b", name, "main")
    for rel, text in files.items():
        repo.write(rel, text)
    repo.git("add", "-A", "-f")
    repo.git("commit", "-q", "-m", "change")


ZERO = "0" * 40


def _line(repo: TempRepo, branch: str, remote: str = "") -> str:
    """The line git sends a pre-push hook for pushing a branch."""
    sha = repo.git("rev-parse", branch).strip()
    return f"refs/heads/{branch} {sha} refs/heads/{remote or branch} {ZERO}\n"


def _push(repo: TempRepo, *lines: str) -> tuple[int, str, str]:
    """`clerk pre-push` as git runs it: pushing the checked-out branch, or ``lines``."""
    if not lines:
        lines = (_line(repo, repo.git("rev-parse", "--abbrev-ref", "HEAD").strip()),)
    return _run(repo, "pre-push", stdin="".join(lines))


def _command(script: str) -> str:
    command = json.dumps(f'"{sys.executable}" {script}')
    return f"[coverage]\ncommand = {command}\nmin_lines = 1\n"


class CiStepTests(unittest.TestCase):
    def test_refuses_a_push_ci_would_fail_with_the_same_findings(self):
        with TempRepo() as repo:
            _setup(repo)
            _branch(repo, {"app/pay.py": DEBUG, "tests/test_pay.py": TEST})
            code, out, _ = _push(repo)
            with mock.patch.dict(os.environ, {"CI": "true"}):
                ci_code, ci_out, _ = _run(repo, "check", "--base", "main", "--format", "json")
            self.assertEqual((code, ci_code), (1, 1))
            self.assertIn("push refused: CI fails on warnings", out)
            ci = json.loads(ci_out)["findings"]
            self.assertIn("debug-statements", [f["rule"] for f in ci])
            for f in ci:
                where = f"{f['path']}:{f['line']}" if f.get("line") else f["path"]
                self.assertIn(f"{where} [{f['severity']}] {f['rule']}:", out)
                self.assertIn(f"| fix: {f['fix']}", out)

    def test_a_clean_branch_pushes(self):
        with TempRepo() as repo:
            _setup(repo)
            _branch(repo, {"app/pay.py": CLEAN, "tests/test_pay.py": TEST})
            self.assertEqual(_push(repo)[:2], (0, ""))

    def test_warnings_pass_when_ci_fails_only_on_blocks(self):
        with TempRepo() as repo:
            _setup(repo, level="block")
            _branch(repo, {"app/pay.py": DEBUG, "tests/test_pay.py": TEST})
            code, out, _ = _push(repo)
            self.assertEqual(code, 0)
            self.assertIn("[warn] debug-statements", out)

    def test_a_branch_cannot_relax_the_level_it_is_pushed_at(self):
        with TempRepo() as repo:
            _setup(repo)
            relaxed = POLICY.format(level="block", extra="")
            _branch(repo, {".clerk/config.toml": relaxed, "app/pay.py": DEBUG,
                           "tests/test_pay.py": TEST})  # fmt: skip
            code, out, _ = _push(repo)
            self.assertEqual(code, 1)
            self.assertIn("debug-statements", out)

    def test_findings_go_to_the_catch_log_as_push(self):
        with TempRepo() as repo:
            _setup(repo)
            _branch(repo, {"app/pay.py": DEBUG, "tests/test_pay.py": TEST})
            _push(repo)
            entries = [e for e in caught.entries(repo.root) if e["rule"] == "debug-statements"]
            self.assertEqual([(e["severity"], e["layer"]) for e in entries], [("warn", "push")])

    def test_pushing_the_base_branch_itself_is_not_judged_as_a_branch(self):
        # CI judges pull requests against their base. A push to the base itself, such
        # as the commit that adds the clerk, is not one, so the step leaves it alone.
        with TempRepo() as repo:
            _setup(repo)
            repo.git("update-ref", "refs/remotes/origin/main", "HEAD")
            _branch(repo, {"app/pay.py": DEBUG})
            code, out, err = _push(repo, _line(repo, "feature", remote="main"))
            self.assertEqual((code, out), (0, ""))
            self.assertIn(
                "ci: refs/heads/main is the base branch; CI judges branches against it", err
            )

    def test_pushing_a_branch_while_another_is_checked_out_is_still_judged(self):
        with TempRepo() as repo:
            _setup(repo)
            _branch(repo, {"app/pay.py": DEBUG, "tests/test_pay.py": TEST})
            repo.git("checkout", "-q", "main")
            code, out, _ = _push(repo, _line(repo, "feature"))
            self.assertEqual(code, 1)
            self.assertIn("app/pay.py:2 [warn] debug-statements:", out)

    def test_a_clean_branch_pushes_while_the_checked_out_one_has_a_warning(self):
        with TempRepo() as repo:
            _setup(repo)
            _branch(repo, {"app/pay.py": CLEAN, "tests/test_pay.py": TEST}, name="clean")
            _branch(repo, {"app/pay.py": DEBUG, "tests/test_pay.py": TEST})
            self.assertEqual(_push(repo, _line(repo, "clean"))[:2], (0, ""))

    def test_tags_and_deletions_are_not_judged(self):
        with TempRepo() as repo:
            _setup(repo)
            _branch(repo, {"app/pay.py": DEBUG, "tests/test_pay.py": TEST})
            sha = repo.git("rev-parse", "HEAD").strip()
            repo.git("tag", "v1")
            tag = f"refs/tags/v1 {sha} refs/tags/v1 {ZERO}\n"
            deletion = f"(delete) {ZERO} refs/heads/old {sha}\n"
            self.assertEqual(_push(repo, tag)[:2], (0, ""))
            self.assertEqual(_push(repo, deletion)[:2], (0, ""))

    def test_each_branch_is_judged_on_its_own(self):
        with TempRepo() as repo:
            _setup(repo)
            _branch(repo, {"app/pay.py": CLEAN, "tests/test_pay.py": TEST}, name="clean")
            _branch(repo, {"app/pay.py": DEBUG, "tests/test_pay.py": TEST})
            code, out, _ = _push(repo, _line(repo, "clean"), _line(repo, "feature"))
            self.assertEqual(code, 1)
            self.assertEqual(
                out.splitlines()[:2],
                ["clerk: ci, refs/heads/feature:",
                 "app/pay.py:2 [warn] debug-statements: debug output or breakpoint left in "
                 "source | fix: remove it or use the project's structured logger"],
            )  # fmt: skip
            self.assertNotIn("refs/heads/clean", out)

    def test_run_by_hand_it_judges_the_checked_out_branch(self):
        class Terminal(io.StringIO):
            def isatty(self) -> bool:
                return True

        with TempRepo() as repo:
            _setup(repo)
            _branch(repo, {"app/pay.py": DEBUG, "tests/test_pay.py": TEST})
            with (
                mock.patch("sys.stdin", Terminal()),
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                code = cli.main(["-C", str(repo.root), "pre-push"])
            self.assertEqual(code, 1)
            self.assertIn("debug-statements", out.getvalue())

    def test_no_refs_on_stdin_judges_the_checked_out_branch_and_says_so(self):
        # Empty input: a script, or an earlier step's command read git's lines first.
        # The push must not pass unjudged.
        with TempRepo() as repo:
            _setup(repo)
            _branch(repo, {"app/pay.py": DEBUG, "tests/test_pay.py": TEST})
            code, out, err = _run(repo, "pre-push", stdin="")
            self.assertEqual(code, 1)
            self.assertIn("app/pay.py:2 [warn] debug-statements:", out)
            note = (
                "clerk: ci: no refs on stdin, so judging the checked-out branch refs/heads/feature"
            )
            self.assertIn(note, err)

    def test_a_clean_copy_that_cannot_be_made_refuses_and_names_what_was_not_checked(self):
        with TempRepo() as repo:
            _setup(repo)
            _branch(repo, {"app/pay.py": CLEAN, "tests/test_pay.py": TEST})
            sha = repo.git("rev-parse", "HEAD").strip()
            fails = cli.git.GitError("could not lock worktree (fake)")
            with mock.patch.object(cli.ci_step.git, "temp_worktree", side_effect=fails):
                code, out, _ = _push(repo)
            self.assertEqual(code, 1)
            self.assertIn(
                f"[warn] ci-step: refs/heads/feature ({sha[:10]}) was not checked: could not "
                "make a clean copy of it (could not lock worktree (fake)) | fix: retry; if it "
                "keeps failing, run `git worktree prune`",
                out,
            )

    def test_trailers_are_read_from_the_pushed_commit_not_head(self):
        with TempRepo() as repo:
            _setup(repo)
            _branch(repo, {"app/pay.py": DEBUG, "tests/test_pay.py": TEST})
            sha = repo.git("rev-parse", "feature").strip()
            repo.git("checkout", "-q", "main")
            spy = mock.patch.object(cli.accept, "_trailers", wraps=cli.accept._trailers)
            with spy as trailers:
                _push(repo, _line(repo, "feature"))
            self.assertEqual([c.args[2] for c in trailers.call_args_list], [sha])

    def test_on_by_default_for_new_projects(self):
        with TempRepo() as repo:
            _run(repo, "init", "--agents", "claude")
            self.assertIn("ci", load(repo.root).section("team")["pre_push"])

    def test_the_template_parses_with_its_optional_settings_uncommented(self):
        template = Path(cli.__file__).with_name("templates") / "config.toml"
        text = template.read_text(encoding="utf-8")
        # Every "# [section]" and "# key = value" line, as a person uncomments them.
        # (packs is documented as needing to move to the top, so it stays as is.)
        uncommented = re.sub(r"(?m)^# (?=\[|[a-z_]+ += )", "", text)
        self.assertNotEqual(uncommented, text)
        tomllib.loads(uncommented)


class CiStepCoverageTests(unittest.TestCase):
    def test_a_fresh_report_refuses_untested_lines_and_ignores_a_stale_one(self):
        with TempRepo() as repo:
            _setup(repo, extra=_command("write_report.py"))
            _branch(repo, {"app/pay.py": CLEAN + "\n\nX = 1\n", "tests/test_pay.py": TEST})
            repo.write("coverage.xml", FULL)  # left over from an earlier run: not trusted
            code, out, _ = _push(repo)
            self.assertEqual(code, 1)
            self.assertIn("app/pay.py:1 [block] diff-coverage: 0% of changed lines", out)

    def test_a_command_that_writes_no_report_does_not_reuse_a_committed_one(self):
        with TempRepo() as repo:
            _setup(repo, extra=_command("-c pass"))
            _branch(repo, {"app/pay.py": CLEAN, "tests/test_pay.py": TEST, "coverage.xml": FULL})
            code, out, _ = _push(repo)
            self.assertEqual(code, 1)
            self.assertIn("[block] diff-coverage: `", out)
            self.assertIn("wrote no coverage report", out)

    def test_a_failing_command_refuses_the_push_with_its_output(self):
        with TempRepo() as repo:
            _setup(repo, extra=_command("-c \"import sys; print('3 tests failed'); sys.exit(4)\""))
            _branch(repo, {"app/pay.py": CLEAN, "tests/test_pay.py": TEST})
            code, out, _ = _push(repo)
            self.assertEqual(code, 1)
            self.assertIn("(exit 4)", out)
            self.assertIn("3 tests failed", out)

    def test_no_command_means_no_coverage_gate(self):
        with TempRepo() as repo:
            _setup(repo)
            _branch(repo, {"app/pay.py": CLEAN + "\n\nX = 1\n", "tests/test_pay.py": TEST})
            repo.write("coverage.xml", FULL.replace('hits="1"', 'hits="0"'))
            self.assertEqual(_push(repo)[0], 0)


if __name__ == "__main__":
    unittest.main()
