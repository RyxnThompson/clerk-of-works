import unittest

from clerk_of_works import checks, config, git
from clerk_of_works.checks import quality, secrets
from clerk_of_works.git import FileChange
from tests.helpers import (
    FAKE_AWS_KEY,
    FAKE_GITHUB_TOKEN,
    PRIVATE_KEY_HEADER,
    TODO_WORD,
    TempRepo,
)


def _cfg(**checks_override):
    cfg = config.Config(root=config.Path("."), data=config._merge(config.DEFAULTS, {}))
    cfg.data["checks"].update(checks_override)
    return cfg


class SecretTests(unittest.TestCase):
    def test_known_token_formats_are_detected(self):
        for line in (
            f'key = "{FAKE_AWS_KEY}"',
            f"token: {FAKE_GITHUB_TOKEN}",
            PRIVATE_KEY_HEADER,
            "DATABASE_URL=postgres://admin:" + "S3cr3tP4ss" + "@db.internal:5432/app",
        ):
            with self.subTest(line=line):
                self.assertIsNotNone(secrets.scan_line(line))

    def test_high_entropy_assignment_is_detected(self):
        self.assertIsNotNone(secrets.scan_line('api_key = "' + "Zq8vL2mN9xR4tY7w" + '"'))

    def test_placeholders_and_env_lookups_are_not_flagged(self):
        for line in (
            'password = "changeme123"',
            'api_key = "your-api-key-here"',
            "password = os.environ['DB_PASSWORD']",
            'secret = "${SECRET}"',
            "postgres://user:${DB_PASS}@localhost/db",
        ):
            with self.subTest(line=line):
                self.assertIsNone(secrets.scan_line(line))

    def test_config_that_names_but_does_not_hold_a_secret_is_not_flagged(self):
        # Issue #30: keycloak-config-cli realm JSON, where comments are not possible.
        for line in (
            '"tokenUrl": "https://login.example.com/oauth2/v2.0/token",',
            '"clientSecret": "$(env:IDP_CLIENT_SECRET)",',
            '"clientSecretEnv": "IDP_CLIENT_SECRET",',
            'client_secret: "idp-secret-not-for-production",',
            '"passwordPolicy": "length(12) and digits(1)",',
            '"tokenEndpoint": "https://idp.internal/realms/app/protocol/openid-connect/token"',
        ):
            with self.subTest(line=line):
                self.assertIsNone(secrets.scan_line(line))

    def test_secret_keys_with_prefixes_and_any_case_are_detected(self):
        value = "Zq8vL2mN" + "9xR4tY7w"
        for line in (
            f'DB_PASSWORD="{value}"',
            f'"clientSecret": "{value}",',
            f"access_token = '{value}'",
            f'"apiKeyValue": "{value}"',
            f'"secret": "https://hooks.internal/x?sig={value}"',  # clerk:allow-secret
        ):
            with self.subTest(line=line):
                self.assertIsNotNone(secrets.scan_line(line))

    def test_allow_marker_suppresses_a_line(self):
        self.assertIsNone(secrets.scan_line(f'k = "{FAKE_AWS_KEY}"  # clerk:allow-secret'))

    def test_finding_never_contains_the_secret_value(self):
        [finding] = secrets.scan_text("app.py", [(3, f'key = "{FAKE_AWS_KEY}"')])
        self.assertNotIn(FAKE_AWS_KEY, finding.render())
        self.assertEqual((finding.line, finding.severity), (3, "block"))


class QualityTests(unittest.TestCase):
    def test_change_size_warn_means_warn(self):
        cfg = _cfg(**{"change-size": "warn"})
        large = [FileChange("a.py", added=[(i, "x") for i in range(900)])]
        self.assertEqual(quality.change_size(large, cfg)[0].severity, "warn")

    def test_deleted_files_do_not_count_towards_change_size(self):
        gone = FileChange("old/component.py", removed=["x"] * 5000, deleted=True)
        small = FileChange("a.py", added=[(i, "x") for i in range(10)])
        self.assertEqual(quality.change_size([gone, small], _cfg()), [])
        edited = FileChange("b.py", removed=["x"] * 900)
        [finding] = quality.change_size([gone, edited], _cfg())
        self.assertEqual(finding.severity, "block")
        self.assertIn("not counting 1 deleted files", finding.message)

    def test_change_size_warns_then_blocks(self):
        cfg = _cfg()
        medium = [FileChange("a.py", added=[(i, "x") for i in range(500)])]
        large = [FileChange("a.py", added=[(i, "x") for i in range(900)])]
        self.assertEqual(quality.change_size(medium, cfg)[0].severity, "warn")
        self.assertEqual(quality.change_size(large, cfg)[0].severity, "block")

    def test_lockfiles_do_not_count_towards_change_size(self):
        changes = [FileChange("package-lock.json", added=[(i, "x") for i in range(5000)])]
        self.assertEqual(quality.change_size(changes, _cfg()), [])

    def test_removing_assertions_while_changing_source_is_flagged(self):
        changes = [
            FileChange("src/app.py", added=[(1, "return 2")]),
            FileChange("tests/test_app.py", removed=["    assert add(1, 1) == 2"]),
        ]
        [finding] = quality.test_weakening(changes, _cfg())
        self.assertEqual(finding.rule, "test-weakening")

    def test_skipping_a_test_is_flagged(self):
        changes = [FileChange("tests/test_app.py", added=[(5, "@pytest.mark." + "skip")])]
        self.assertEqual(len(quality.test_weakening(changes, _cfg())), 1)

    def test_todo_needs_a_ticket(self):
        bare = [FileChange("a.py", added=[(1, f"# {TODO_WORD} tidy this")])]
        linked = [FileChange("a.py", added=[(1, f"# {TODO_WORD} ABC-123 tidy this")])]
        self.assertEqual(len(quality.todo_without_ticket(bare, _cfg())), 1)
        self.assertEqual(quality.todo_without_ticket(linked, _cfg()), [])

    def test_debug_statements_flagged_in_source_not_tests(self):
        line = [(1, "print" + "('here')")]
        self.assertEqual(len(quality.debug_statements([FileChange("a.py", added=line)], _cfg())), 1)
        self.assertEqual(
            quality.debug_statements([FileChange("tests/t.py", added=line)], _cfg()), []
        )

    def test_todo_outside_a_comment_is_ignored(self):
        for text in (f"Explain {TODO_WORD} usage in prose", f'_RE = r"({TODO_WORD}|FIXME)"'):
            with self.subTest(text=text):
                changes = [FileChange("a.py", added=[(1, text)])]
                self.assertEqual(quality.todo_without_ticket(changes, _cfg()), [])

    def test_cli_modules_may_print(self):
        line = [(1, "print" + "('usage')")]
        changes = [FileChange("src/tool/cli.py", added=line)]
        self.assertEqual(quality.debug_statements(changes, _cfg()), [])

    def test_changelog_fragment_in_internal_only_change_is_flagged(self):
        changes = [
            FileChange("changelog.d/99.fixed.md", added=[(1, "- Internal fix (#99).")]),
            FileChange("tests/test_app.py", added=[(1, "assert True")]),
        ]
        [finding] = quality.changelog_noise(changes, _cfg())
        self.assertEqual(finding.rule, "changelog-noise")
        self.assertEqual(finding.path, "changelog.d/99.fixed.md")

    def test_changelog_fragment_with_source_change_is_not_flagged(self):
        changes = [
            FileChange("changelog.d/99.fixed.md", added=[(1, "- A fix (#99).")]),
            FileChange("src/clerk_of_works/cli.py", added=[(10, "return 0")]),
        ]
        self.assertEqual(quality.changelog_noise(changes, _cfg()), [])

    def test_changelog_fragment_alone_is_not_flagged(self):
        changes = [
            FileChange("changelog.d/99.fixed.md", added=[(1, "- A fix (#99).")]),
        ]
        self.assertEqual(quality.changelog_noise(changes, _cfg()), [])

    def test_changelog_noise_matches_docs_and_scripts(self):
        changes = [
            FileChange("changelog.d/99.changed.md", added=[(1, "- Docs (#99).")]),
            FileChange("docs/README.md", added=[(1, "new line")]),
            FileChange("scripts/release.sh", added=[(1, "echo ok")]),
        ]
        [finding] = quality.changelog_noise(changes, _cfg())
        self.assertEqual(finding.rule, "changelog-noise")

    def test_changelog_noise_matches_evals_and_github(self):
        changes = [
            FileChange("changelog.d/99.changed.md", added=[(1, "- CI (#99).")]),
            FileChange("evals/test_eval.py", added=[(1, "pass")]),
            FileChange(".github/workflows/ci.yml", added=[(1, "steps:")]),
        ]
        [finding] = quality.changelog_noise(changes, _cfg())
        self.assertEqual(finding.rule, "changelog-noise")

    def test_changelog_noise_matches_standalone_markdown(self):
        changes = [
            FileChange("changelog.d/99.changed.md", added=[(1, "- Docs (#99).")]),
            FileChange("CONTRIBUTING.md", added=[(1, "new guidance")]),
        ]
        [finding] = quality.changelog_noise(changes, _cfg())
        self.assertEqual(finding.rule, "changelog-noise")

    def test_no_changelog_fragment_means_no_finding(self):
        changes = [
            FileChange("tests/test_app.py", added=[(1, "assert True")]),
        ]
        self.assertEqual(quality.changelog_noise(changes, _cfg()), [])

    def test_off_switches_a_check_off(self):
        changes = [FileChange("a.py", added=[(1, f"# {TODO_WORD} later")])]
        findings, _ = checks.run_all(changes, _cfg(**{"todo-without-ticket": "off"}))
        self.assertEqual(findings, [])


class ConfigTests(unittest.TestCase):
    def test_red_lines_cannot_be_switched_off(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", '[checks]\nsecrets = "off"\n')
            cfg = config.load(repo.root)
            self.assertEqual(cfg.severity("secrets"), "block")
            self.assertTrue(any("red line" in w for w in cfg.warnings))

    def test_invalid_toml_falls_back_to_defaults(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", "[limits\n")
            cfg = config.load(repo.root)
            self.assertEqual(cfg.section("limits")["change_warn_lines"], 400)
            self.assertTrue(cfg.warnings)


class EndToEndCheckTests(unittest.TestCase):
    def test_staged_secret_and_env_file_block(self):
        with TempRepo() as repo:
            repo.stage("app.py", f'KEY = "{FAKE_AWS_KEY}"\n')
            repo.stage(".env", "X=1\n")
            changes = git.collect(repo.root, "staged")
            findings, _ = checks.run_all(changes, config.load(repo.root))
            rules = {f.rule for f in findings if f.severity == "block"}
            self.assertEqual(rules, {"secrets", "forbidden-files"})

    def test_clean_change_passes(self):
        with TempRepo() as repo:
            repo.stage("app.py", "def add(a, b):\n    return a + b\n")
            findings, ran = checks.run_all(git.collect(repo.root, "staged"), config.load(repo.root))
            self.assertEqual(findings, [])
            self.assertGreater(ran, 0)

    def test_audit_of_a_large_codebase_is_not_a_change_size_failure(self):
        with TempRepo() as repo:
            repo.stage("big.py", "x = 1\n" * 2000)
            repo.git("commit", "-q", "-m", "big")
            changes = git.collect(repo.root, "all")
            findings, _ = checks.run_all(changes, config.load(repo.root), audit=True)
            self.assertEqual(findings, [])

    def test_worktree_mode_includes_untracked_files(self):
        with TempRepo() as repo:
            repo.write("new.py", f'TOKEN = "{FAKE_GITHUB_TOKEN}"\n')
            findings, _ = checks.run_all(git.collect(repo.root, "worktree"), config.load(repo.root))
            self.assertEqual([f.rule for f in findings], ["secrets"])

    def test_check_plan_reports_skipped_with_reasons(self):
        with TempRepo() as repo:
            cfg = config.load(repo.root)
            will_run, skipped = checks.check_plan(cfg, audit=False, branch=False)
            self.assertIn("secrets", will_run)
            self.assertIn("unused-code", skipped)
            self.assertEqual(skipped["unused-code"], "branch mode only")

    def test_check_plan_audit_skips_diff_only(self):
        with TempRepo() as repo:
            cfg = config.load(repo.root)
            will_run, skipped = checks.check_plan(cfg, audit=True)
            self.assertIn("change-size", skipped)
            self.assertEqual(skipped["change-size"], "not applicable in audit mode")
            self.assertNotIn("change-size", will_run)
            self.assertIn("changelog-noise", skipped)


if __name__ == "__main__":
    unittest.main()
