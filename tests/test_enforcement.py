"""Untested changes, commented-out code, debug output, strict CI and project linters."""

import contextlib
import io
import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from clerk_of_works import cli, setup
from clerk_of_works.checks import CHANGE_CHECKS, comments, quality
from clerk_of_works.config import load
from clerk_of_works.git import FileChange
from clerk_of_works.rules import RULES
from tests.helpers import TempRepo


def _change(path: str, lines: list[str]) -> FileChange:
    return FileChange(path, added=list(enumerate(lines, start=1)))


class UntestedChangeTests(unittest.TestCase):
    def setUp(self):
        self.config = load(Path("."))
        self.code = [f"total += item_{i}" for i in range(25)]

    def test_new_code_without_any_test_warns_once(self):
        changes = [_change("src/a.py", self.code), _change("src/b.go", self.code[:5])]
        [finding] = quality.untested_change(changes, self.config)
        self.assertEqual(finding.message, "30 lines of new code and no test changed")
        self.assertEqual(finding.path, "src/a.py")

    def test_a_test_in_any_language_satisfies_it(self):
        for test in ("tests/test_a.py", "src/test/java/AppTest.java", "spec/a_spec.rb",
                     "pkg/a_test.go", "web/a.test.ts"):  # fmt: skip
            with self.subTest(test=test):
                changes = [_change("src/a.py", self.code), _change(test, ["x"])]
                self.assertEqual(quality.untested_change(changes, self.config), [])

    def test_small_changes_comments_and_migrations_do_not_count(self):
        comments_only = ["# note"] * 30 + ["x = 1"] * 5
        self.assertEqual(quality.untested_change([_change("a.py", comments_only)], self.config), [])
        migration = _change("app/migrations/0002_add.py", self.code)
        self.assertEqual(quality.untested_change([migration], self.config), [])


class CommentedOutCodeTests(unittest.TestCase):
    CASES = {  # noqa: RUF012
        "python block": (
            "a.py",
            ["# validate(order)", "# if not order.items:", "#     raise X()"],
            1,
        ),
        "go block": ("a.go", ["// if err != nil {", "//     return err", "// }"], 1),
        "ruby calls": ("a.rb", ["# user.save!", "# notify(user)"], 1),
        "js": ("a.ts", ["// const total = sum(items);", "// return total;"], 1),
        "one line": ("a.go", ["// fmt.Println(x)"], 0),
        "prose": ("a.py", ["# Return early if empty, because callers", "# expect None."], 0),
        "example": ("a.ts", ["// Example:", "// const x = parse(input);", "// render(x);"], 0),
        "indented example": ("a.go", ["//\tr := mux.NewRouter()", "//\tr.Host(h)"], 0),
        "doc comment": ("a.rs", ["/// let x = foo();", "/// bar(x);"], 0),
        "licence": ("a.java", ["// Copyright (c) 2026 Crown copyright", "// Licensed MIT"], 0),
    }

    def test_runs_of_code_in_comments(self):
        for name, (path, lines, expected) in self.CASES.items():
            with self.subTest(name):
                found = list(comments._runs(path, list(enumerate(lines, start=1))))
                self.assertEqual(len(found), expected)

    def test_heredoc_lines_are_not_comments(self):
        with TempRepo() as repo:
            text = "page = <<~CSS\n  #header {margin: 0;}\n  #footer {margin: 0;}\nCSS\n"
            repo.write("app/page.rb", text)
            changes = [_change("app/page.rb", text.split("\n"))]
            self.assertEqual(comments.commented_out_code(changes, load(repo.root)), [])


class DebugStatementTests(unittest.TestCase):
    def test_examples_in_docstrings_and_comments_are_not_debug_output(self):
        with TempRepo() as repo:
            text = 'def f():\n    """Use it like:\n    print(f())\n    """\n    print("live")\n'
            repo.write("app/f.py", text)
            found = quality.debug_statements(
                [_change("app/f.py", text.split("\n"))], load(repo.root)
            )
            self.assertEqual([f.line for f in found], [5])


class StrictCiTests(unittest.TestCase):
    def test_ci_fail_on_applies_only_to_branches_in_ci(self):
        config = load(Path("."))
        config.data["checks"]["ci_fail_on"] = "warn"
        with mock.patch.dict(os.environ, {"CI": "true"}):
            self.assertEqual(cli._fail_on(config, False, "base"), "warn")
            self.assertEqual(cli._fail_on(config, False, "staged"), "block")
        with mock.patch.dict(os.environ, {"CI": "", "TF_BUILD": "True"}):
            self.assertEqual(cli._fail_on(config, False, "base"), "warn")  # Azure Pipelines
        with mock.patch.dict(os.environ, {"CI": "", "TF_BUILD": "False"}):
            self.assertEqual(cli._fail_on(config, False, "base"), "block")  # any case
        clean = {k: v for k, v in os.environ.items() if k not in ("CI", "TF_BUILD", "JENKINS_URL")}
        with mock.patch.dict(os.environ, clean, clear=True):
            self.assertEqual(cli._fail_on(config, False, "base"), "block")
            self.assertEqual(cli._fail_on(config, True, "base"), "warn")

    def test_new_projects_fail_on_warnings_in_ci(self):
        with TempRepo() as repo, contextlib.redirect_stdout(io.StringIO()):
            cli.main(["-C", str(repo.root), "init", "--agents", "claude"])
            self.assertEqual(load(repo.root).section("checks")["ci_fail_on"], "warn")


class ProjectLintTests(unittest.TestCase):
    def test_pipeline_templates_carry_the_projects_lint_command(self):
        with TempRepo() as repo:
            repo.write("package.json", '{"scripts": {"lint": "eslint ."}}')
            for ci in ("github", "gitlab", "azure"):
                with self.subTest(ci=ci):
                    [action] = [a for a in setup._ci(repo.root, ci) if a.kind == "create"]
                    self.assertIn("npm run lint", action.content)
                    self.assertNotIn("__PROJECT_LINT__", action.content)

    def test_doctor_reports_hooks_can_find_clerk_ok(self):
        from clerk_of_works import adapters

        with TempRepo() as repo:
            launcher = repo.root / adapters.LAUNCHER_PATH
            launcher.parent.mkdir(parents=True, exist_ok=True)
            launcher.write_text(adapters.LAUNCHER)
            launcher.chmod(0o755)
            fake_home = repo.root / "fakehome"
            local_bin = fake_home / ".local/bin"
            local_bin.mkdir(parents=True)
            stub = local_bin / "clerk"
            stub.write_text("#!/bin/sh\necho clerk 0.0.0\n")
            stub.chmod(0o755)
            with mock.patch.dict(os.environ, {"HOME": str(fake_home)}):
                lines = setup.doctor(repo.root)
            hook_lines = [ln for ln in lines if "hooks can find clerk" in ln]
            self.assertEqual(len(hook_lines), 1)
            self.assertTrue(hook_lines[0].startswith("ok"))

    def test_doctor_reports_hooks_cannot_find_clerk(self):
        import shutil
        import tempfile

        from clerk_of_works import adapters

        sh = shutil.which("sh")
        if not sh:
            self.skipTest("sh not found")

        with TempRepo() as repo:
            launcher = repo.root / adapters.LAUNCHER_PATH
            launcher.parent.mkdir(parents=True, exist_ok=True)
            launcher.write_text(adapters.LAUNCHER)
            launcher.chmod(0o755)
            fake_home = repo.root / "fakehome"
            fake_home.mkdir(parents=True)
            with tempfile.TemporaryDirectory() as tmp_bin:
                try:
                    os.symlink(sh, os.path.join(tmp_bin, "sh"))
                except OSError:
                    self.skipTest("os.symlink requires Developer Mode on Windows")
                with (
                    mock.patch.dict(os.environ, {"HOME": str(fake_home)}),
                    mock.patch.object(os, "defpath", tmp_bin),
                ):
                    lines = setup.doctor(repo.root)
            hook_lines = [ln for ln in lines if "hooks can find clerk" in ln]
            self.assertEqual(len(hook_lines), 1)
            self.assertTrue(hook_lines[0].startswith("fix"))

    def test_doctor_reports_the_launcher_by_whether_init_would_rewrite_it(self):
        from clerk_of_works import adapters

        probe = '  probe) run --version; echo "clerk-not-found"; exit 0 ;;\n'
        self.assertIn(probe, adapters.LAUNCHER)
        stale = adapters.LAUNCHER.replace(probe, "")  # as written before the probe was added
        cases = {
            "missing": (None, "fix  hook launcher: run `clerk init`"),
            "stale": (
                stale,
                "fix  hook launcher: not the one this clerk writes"
                " (from an older clerk, or edited); run `clerk init`",
            ),
            "current": (adapters.LAUNCHER, "ok   hook launcher"),
        }
        for name, (text, expected) in cases.items():
            with self.subTest(name), TempRepo() as repo:
                if text is not None:
                    (repo.root / ".clerk/bin").mkdir(parents=True)
                    (repo.root / adapters.LAUNCHER_PATH).write_text(text)
                lines = setup.doctor(repo.root)
                [line] = [ln for ln in lines if ln[5:].startswith("hook launcher")]
                self.assertEqual(line, expected)

    def test_doctor_skips_hook_find_check_with_a_launcher_init_would_rewrite(self):
        # An older launcher has no probe, so its answer says nothing about PATH.
        with TempRepo() as repo:
            repo.write(".clerk/bin/hook", "#!/bin/sh\necho clerk-of-works is not installed\n")
            lines = setup.doctor(repo.root)
            hook_lines = [ln for ln in lines if "hooks can find clerk" in ln]
            self.assertEqual(hook_lines, [])

    def test_doctor_reports_a_probe_that_crashes_as_hooks_cannot_find_clerk(self):
        # A launcher sh cannot parse prints no "clerk-not-found", only an error.
        from clerk_of_works import adapters

        crashed = subprocess.CompletedProcess([], 2, stdout="", stderr="Syntax error")
        with TempRepo() as repo:
            repo.write(adapters.LAUNCHER_PATH, adapters.LAUNCHER)
            with mock.patch.object(setup.subprocess, "run", return_value=crashed):
                lines = setup.doctor(repo.root)
            [line] = [ln for ln in lines if "hooks can find clerk" in ln]
            self.assertEqual(
                line,
                "fix  hooks can find clerk: hooks started without your shell's PATH can't find"
                " clerk: install with pipx, uv tool or mise, or into .venv",
            )

    def test_doctor_skips_hook_find_check_without_launcher(self):
        with TempRepo() as repo:
            lines = setup.doctor(repo.root)
            hook_lines = [ln for ln in lines if "hooks can find clerk" in ln]
            self.assertEqual(len(hook_lines), 0)

    def test_doctor_reports_fetch_prune_unset(self):
        with TempRepo() as repo:
            repo.git("remote", "add", "origin", repo.root.as_posix())
            lines = setup.doctor(repo.root)
            prune_lines = [ln for ln in lines if "fetch.prune" in ln]
            self.assertTrue(prune_lines)
            self.assertTrue(any("merged branches" in ln for ln in prune_lines))

    def test_doctor_reports_fetch_prune_set(self):
        with TempRepo() as repo:
            repo.git("remote", "add", "origin", repo.root.as_posix())
            repo.git("config", "fetch.prune", "true")
            lines = setup.doctor(repo.root)
            prune_lines = [ln for ln in lines if "fetch.prune" in ln]
            self.assertTrue(prune_lines)
            self.assertTrue(any(ln.startswith("ok") for ln in prune_lines))

    def test_doctor_skips_fetch_prune_without_remote(self):
        with TempRepo() as repo:
            lines = setup.doctor(repo.root)
            self.assertFalse(any("fetch.prune" in ln for ln in lines))

    def test_doctor_warns_when_task_state_is_git_ignored(self):
        # A deny-by-default .gitignore loses task handoffs silently (#226).
        with TempRepo() as repo:
            repo.write(".gitignore", "*\n")
            lines = setup.doctor(repo.root)
            [state] = [ln for ln in lines if ".clerk/state/" in ln]
            self.assertTrue(state.startswith("warn"), state)
            self.assertIn("handoff", state)

    def test_doctor_ok_when_task_state_is_not_git_ignored(self):
        with TempRepo() as repo:
            repo.write(".gitignore", "*\n!/.clerk/\n!/.clerk/state/\n!/.clerk/state/**\n")
            lines = setup.doctor(repo.root)
            [state] = [ln for ln in lines if ".clerk/state/" in ln]
            self.assertTrue(state.startswith("ok"), state)

    def test_doctor_warns_when_nested_task_state_is_git_ignored(self):
        # State lives in .clerk/state/<id>/, which `*` re-ignores under `!/.clerk/state/*`.
        with TempRepo() as repo:
            repo.write(".gitignore", "*\n!/.clerk/\n!/.clerk/state/\n!/.clerk/state/*\n")
            lines = setup.doctor(repo.root)
            [state] = [ln for ln in lines if ".clerk/state/" in ln]
            self.assertEqual(state.split()[0], "warn")

    def test_doctor_warns_when_json_task_state_is_git_ignored(self):
        # Allowing only the notes still loses the json files teammates' overlap checks read.
        md_only = "*\n!/.clerk/\n!/.clerk/state/\n!/.clerk/state/*/\n!/.clerk/state/*/*.md\n"
        for gitignore in (md_only, "*.json\n"):
            with self.subTest(gitignore=gitignore), TempRepo() as repo:
                repo.write(".gitignore", gitignore)
                lines = setup.doctor(repo.root)
                [state] = [ln for ln in lines if ".clerk/state/" in ln]
                self.assertEqual(state.split()[0], "warn")

    def test_task_state_check_stays_quiet_when_git_fails(self):
        with TempRepo() as repo:
            for failure in ((None, ""), (128, "")):
                with mock.patch.object(setup.git, "run_with_code", return_value=failure):
                    self.assertEqual(setup._task_state_status(repo.root), [])

    def test_doctor_skips_task_state_check_outside_git(self):
        with TempRepo(init_git=False) as repo:
            lines = setup.doctor(repo.root)
            self.assertFalse(any(".clerk/state/" in ln for ln in lines))

    def test_doctor_notices_a_pipeline_without_a_linter(self):
        with TempRepo() as repo:
            self.assertIsNone(setup.lint_in_ci(repo.root))
            repo.write(
                ".github/workflows/ci.yml", "steps:\n  - run: npm test\n  # - run: npm run lint\n"
            )
            self.assertFalse(setup.lint_in_ci(repo.root))
            self.assertIn("no lint command was detected", "\n".join(setup._lint_status(repo.root)))
            repo.write(".gitlab-ci.yml", "test:\n  script:\n    - ruff check .\n")
            self.assertTrue(setup.lint_in_ci(repo.root))

    def test_doctor_shows_yaml_block_when_pre_commit_config_lacks_clerk(self):
        with TempRepo() as repo:
            repo.write(".pre-commit-config.yaml", "repos: []\n")
            lines = setup.doctor(repo.root)
            hook_lines = [ln for ln in lines if "pre-commit-config" in ln]
            self.assertTrue(hook_lines)
            combined = "\n".join(hook_lines)
            self.assertIn("repo: local", combined)
            self.assertIn("clerk-pre-commit", combined)

    def test_doctor_ok_when_pre_commit_config_has_clerk(self):
        from clerk_of_works import adapters

        with TempRepo() as repo:
            repo.write(
                ".pre-commit-config.yaml",
                f"repos:\n- repo: local\n  hooks:\n  - entry: sh {adapters.LAUNCHER_PATH}\n",
            )
            # Install both hook files so doctor is fully happy.
            for name in ("pre-push", "prepare-commit-msg"):
                hook = repo.root / ".git" / "hooks" / name
                hook.write_text("#!/bin/sh\n")
            lines = setup.doctor(repo.root)
            hook_lines = [ln for ln in lines if "pre-commit-config" in ln]
            self.assertTrue(hook_lines)
            self.assertTrue(any(ln.startswith("ok") for ln in hook_lines))

    def test_doctor_warns_when_pre_commit_hook_files_missing(self):
        from clerk_of_works import adapters

        with TempRepo() as repo:
            repo.write(
                ".pre-commit-config.yaml",
                f"repos:\n- repo: local\n  hooks:\n  - entry: sh {adapters.LAUNCHER_PATH}\n",
            )
            lines = setup.doctor(repo.root)
            combined = "\n".join(lines)
            self.assertIn("hook not installed", combined)
            self.assertIn(setup.PRE_COMMIT_INSTALL_HINT, combined)


class RuleDocsTests(unittest.TestCase):
    def test_every_check_is_explained_without_claiming_python_only(self):
        for rule in CHANGE_CHECKS:
            with self.subTest(rule=rule):
                self.assertIn(rule, RULES)
                # e.g. "A new or changed Python function...": the rule's subject is Python.
                self.assertNotRegex(RULES[rule]["what"], r"^An? [\w\s-]*\bPython\b")


if __name__ == "__main__":
    unittest.main()
