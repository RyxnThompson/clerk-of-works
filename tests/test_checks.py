import random
import string
import unittest
from unittest import mock

from clerk_of_works import checks, config, git
from clerk_of_works.checks import files, quality, secrets
from clerk_of_works.git import FileChange
from tests.helpers import (
    FAKE_ANTHROPIC_KEY,
    FAKE_AWS_KEY,
    FAKE_GITHUB_TOKEN,
    FAKE_NPM_TOKEN,
    FAKE_OPENAI_KEY,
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

    def test_ai_provider_and_package_tokens_are_detected(self):
        for line in (
            f'ANTHROPIC_API_KEY = "{FAKE_ANTHROPIC_KEY}"',
            f'client = OpenAI(api_key="{FAKE_OPENAI_KEY}")',
            f"//registry.npmjs.org/:_authToken={FAKE_NPM_TOKEN}",
        ):
            with self.subTest(line=line):
                self.assertIsNotNone(secrets.scan_line(line))

    def test_provider_token_patterns_do_not_flag_ordinary_text(self):
        for line in (
            'name = "sk-helper"',
            "sku = 'ABC-1234567890'",
            'url = "https://sdk.example.gov.uk/download"',
            "task_id = 'SK-42'",
        ):
            with self.subTest(line=line):
                self.assertIsNone(secrets.scan_line(line))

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

    def _caught(self, path: str, value: str) -> bool:
        """Whether a value with no quotes is caught, under a key that names a secret."""
        return bool(secrets.scan_text(path, [(1, f"password={value}")]))

    def test_an_unquoted_value_of_words_and_short_numbers_is_a_name(self):
        """#134: where the card draws the line between a secret's name and a secret."""
        quiet = (
            "database-login-v12", "database-login-123", "team/logins-20250101",
            "k8s-x1y-db-login-key",
            "getSecretFromVault", "getSecretFromVault()", "&databaseLogin", "ab/cd#database_login",
            "Contrase\u00f1aNueva", "certs/server9k2x.pem",
            "^[a-zA-Z0-9]{8,20}$",
            "file:logins9x8y7z", "@Login.Vault(a9x8y7z6)", "$LOGIN_9X8Y7Z6",
        )  # fmt: skip
        caught = (
            "database-login1234", "database-2024", "databaselogin1", "a1b-2c3-login-d4e",
            "gEtSeCrEtVaLuE",
            "database#login", "login9x8y7z6.pem", "login(9x8y7z6", "$login9x8y7z6",
            "Contrase\u00f1a12345",
        )  # fmt: skip
        self.assertEqual([v for v in quiet if self._caught("a.yml", v)], [])
        self.assertEqual([v for v in caught if not self._caught("a.properties", v)], [])

    def test_random_letters_of_mixed_case_are_mostly_caught(self):
        """A run of capitals is one piece, and the capital before small letters starts the next."""
        pick = random.Random(134)
        values = ["".join(pick.choices(string.ascii_letters, k=24)) for _ in range(300)]
        missed = sum(not self._caught("a.yml", value) for value in values)
        self.assertLess(missed, 120)  # some average three letters a piece, as names do
        self.assertFalse(self._caught("a.yml", "parseHTTPServerLogin"))

    def test_every_way_to_say_where_an_unquoted_secret_is_kept(self):
        end = "x9Wp4" + "Kq7Lm2T"  # no word, so only what stands before or after it is quiet
        places = ("run", "etc", "home", "root", "var", "opt", "mnt", "usr", "tmp", "secrets")
        starts = ["~/", "./", "../", *(f"/{place}/" for place in places)]
        starts += ["[", "{", "%(", "#{", "projects/"]
        starts += [f"{s}:" for s in ("arn", "vault", "ssm", "secretsmanager", "env", "file")]
        values = [start + end for start in starts]
        values += [f"%{end}%", f"@{end}@", f"^{end}$", f"ENC({end})z", f"ref[{end}]"]
        values += [f"a/{end}.key", "DATABASE_LOGIN_9", f"https://host.internal/{end}"]
        values += ["AgB" + end * 30]
        self.assertEqual([v for v in values if self._caught("a.yml", v)], [])
        near = [f"/srv/{end}", f"a/{end}.Key", f"a/{end}.verylong"]
        near += [f"AgB{end * 10}", f"AgZ{end * 30}"]
        self.assertEqual([v for v in near if not self._caught("a.yml", v)], [])

    def test_the_parts_of_an_unquoted_name(self):
        quiet = (
            "$database-login", "&database-login", "!database-login", "@database-login",
            "*database-login", "database:2024:login", "database:20241", "team/20241",
            "\u043f\u0430\u0440\u043e\u043b\u044c-login7", "a1b-database-login",
        )  # fmt: skip
        caught = ("k8s-mongouplink", "a1bc-database-login", "database-login-a1b-2c3")
        self.assertEqual([v for v in quiet if self._caught("a.yml", v)], [])
        self.assertEqual([v for v in caught if not self._caught("a.yml", v)], [])

    def test_a_key_file_in_any_folder_is_a_place(self):
        """This and the next five: the groups Ryan added on #415."""
        quiet = (
            "$HOME/.ssh/id_ed25519", "keys/id_ed25519", ".ssh/id_ed25519", "id_ed25519",
            "/Users/sam/.ssh/id_ed25519_work", "keys/ssh_host_ed25519_key",
        )  # fmt: skip
        caught = ("keys/id_9xR4tY7w", "keys/id_ed25519x9Wp4Kq", "Zq8vid_ed25519")
        self.assertEqual([v for v in quiet if self._caught("a.yml", v)], [])
        self.assertEqual([v for v in caught if not self._caught("a.yml", v)], [])

    def test_variables_joined_or_with_two_dollar_signs_are_a_place(self):
        quiet = (
            "$CI_PROJECT_NAME-$CI_ENVIRONMENT_SLUG", "$$MYSQL_ROOT_PASSWORD",
            "$CI_USER:$CI_JOB_TOKEN",
            "$NAMESPACE$RELEASE_2", "$namespace-$release", "$ROOT/tokens/$ENVIRONMENT",
        )  # fmt: skip
        caught = ("$ecr3t-$Pa55wdX", "Kd$Wq$Zx$Rt$Lm", "Pa$$word$Xyz", "$NAMESPACE-9xR4tY7w")
        self.assertEqual([v for v in quiet if self._caught("a.yml", v)], [])
        self.assertEqual([v for v in caught if not self._caught("a.yml", v)], [])

    def test_a_script_s_variable_before_a_bracket_or_a_quote_is_a_place(self):
        value = "Zq8vL2mN" + "9xR4tY7w"
        quiet = (
            "(export TOKEN=$DEPLOY_TOKEN)",
            'echo "a password=$DB_PASSWORD"x',
            "x=$(env TOKEN=$NAMESPACE-$RELEASE)",
            'echo "a password=\\"$DB_PASSWORD\\""',
        )
        caught = (f"(export TOKEN={value})", f'echo "a password={value}"x', "TOKEN=$ecr3tPa55wd)")
        self.assertEqual([t for t in quiet if secrets.scan_text("a.sh", [(1, t)])], [])
        self.assertEqual([t for t in caught if not secrets.scan_text("a.sh", [(1, t)])], [])
        self.assertTrue(self._caught("a.yml", "$DEPLOY_TOKEN)x9"))

    def test_a_script_s_command_in_backticks_is_a_place(self):
        self.assertFalse(self._caught("a.sh", "`generate_password x`"))
        self.assertTrue(self._caught("a.yml", "`generate_password`"))

    def test_a_script_s_variable_before_another_sign_is_a_place(self):
        value = "Zq8vL2mN" + "9xR4tY7w"
        quiet = ("helm x --set password=$DB_PASSWORD,user=$DB_USER", "TOKEN=$DEPLOY_TOKEN>out.txt",
                 "TOKEN=$DEPLOY_TOKENS[1]")  # fmt: skip
        self.assertEqual([t for t in quiet if secrets.scan_text("a.sh", [(1, t)])], [])
        self.assertTrue(secrets.scan_text("a.sh", [(1, f"x --set password={value},user=$DB_USER")]))
        self.assertTrue(self._caught("a.yml", "$DEPLOY_TOKENS[1]x9"))

    def test_a_double_bracket_or_a_hiera_lookup_is_a_place(self):
        quiet = ("((db_password))", "((vault/team9x8:db.password))", "%{hiera('db_password')}")
        caught = ("((db_password9x8y7z", "(db_password9x8y7z)", "%{db_password9x8y7z")
        self.assertEqual([v for v in quiet if self._caught("a.yml", v)], [])
        self.assertEqual([v for v in caught if not self._caught("a.yml", v)], [])

    def test_where_an_unquoted_value_starts_and_ends(self):
        value = "Zq8vL2mN" + "9xR4tY7w"
        found = {
            ("a.yml", f"{{password: {value}, user: app}}"),
            ("a.yml", f"  - export db_password={value}"),
            ("a.ini", f"password{' ' * 40}={' ' * 40}{value}\r"),
            ("Dockerfile", f"RUN DB_PASSWORD={value}&& make"),
            ("a.sh", f"make x|DB_PASSWORD={value} DB_TOKEN={value}"),
            ("a\\b\\prod.ENV", f"DB_PASSWORD={value};"),
            (".npmrc.sample.j2", f"_auth={value}"),
            ("run.zsh", f"pass={value}"),
            ("Containerfile.prod", f"RUN make x DB_PASSWORD={value}|sh"),
            ("a.yml", f'{{user: app, "password": {value}}}'),
            ("a.yml", f"DBPass: {value}"),
            ("a.ini", f"\ufeffpassword={value}"),
            ("a.ini", f"\ufffd\ufffdpassword={value}"),
            ("a.sh", f'"DB_PASSWORD={value[:8]}"'),
        }
        quiet = {
            ("a.yml", f"password: #{value}"),
            ("a.yml", f"note: a, password: {value}"),
            ("a.ini", f"note=a password={value}"),
            ("a.ini", f"$password={value}"),
            ("a.ini", f"_auth={value}"),
            ("a.yml", f"allowByPass: {value}"),
            ("a.ini", f"password{' ' * 41}={value}"),
            ("a.sh", f"DB_PASSWORD=abc;{value}"),
            ("a.sh", f"DB_PASSWORD=abc|{value}"),
            ("a.sh", f"DB_PASSWORD=abc&{value}"),
            ("a.sh", f"make x,DB_PASSWORD={value}"),
            ("a.yml", f"{{password: abc}}{value}"),
            ("a.yml", f"{{password: abc[{value}"),
            ("a.yml", f"{{password: abc #{value}"),
            ("a.yml", f"password: {value[:7]},;'"),
            ("a.ini", f"{'x' * 100}password={value}"),
        }
        self.assertEqual({c for c in found if not secrets.scan_text(c[0], [(1, c[1])])}, set())
        self.assertEqual({c for c in quiet if secrets.scan_text(c[0], [(1, c[1])])}, set())

    def test_a_url_is_judged_by_its_password_and_who_can_own_its_host(self):
        value = "Summer" + "2024!"
        hosts = {
            "example.com": False, "db.example.org)": False, "a.example.net,b.invalid": False,
            "db.example": False, "example.com,db.internal": True, "db.test": True,
            "myexample.com": True, "example.co.uk": True, "<host>": True,
        }  # fmt: skip
        for host, real in hosts.items():
            with self.subTest(host=host):
                found = secrets.scan_text("a.py", [(1, f"x://app:{value}@{host}/test_example")])
                self.assertEqual(bool(found), real)
        filler = [(1, "x://app:password@db.test/a"), (2, f"x://test:{value}@db.corp/a")]
        self.assertEqual([f.line for f in secrets.scan_text("a.py", filler)], [2])
        user = "apptwo"
        same = [(n, f"x://{user}:{user}@{h}/test") for n, h in enumerate(("db", "db.corp"), 1)]
        self.assertEqual([f.line for f in secrets.scan_text("a.py", same)], [2])

    def test_binary_data_keeps_the_formats_it_had(self):
        line = "\0\1\2\3x://app:" + "Summer" + "2024!@db.test/a"
        self.assertEqual(secrets.scan_raw("a.bin", [(1, line)]), [])

    def test_the_cluster_login_file_is_forbidden_by_name(self):
        self.assertTrue(files.is_forbidden("home/.kube/config", _cfg()))
        self.assertFalse(files.is_forbidden("app/config", _cfg()))

    def test_a_putty_key_counts_only_at_the_start_of_a_line(self):
        header = "PuTTY-User-Key-" + "File-2: ssh-rsa"
        lines = [(1, header), (2, f"see {header}"), (3, header.replace("2", "N"))]
        self.assertEqual([f.line for f in secrets.scan_text("a.txt", lines)], [1])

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
        cfg = _cfg()
        cfg.ref = "main"  # judged against a base: the branch these tests run on is not read
        [finding] = quality.test_weakening(changes, cfg)
        self.assertEqual(finding.rule, "test-weakening")

    def test_weakening_points_at_the_file_that_lost_most(self):
        changes = [
            FileChange(
                "tests/test_a.py",
                added=[(1, "    assert a == 1"), (2, "    assert b == 2")],
                removed=["    assert a", "    assert b"],
            ),
            FileChange("tests/test_b.py", removed=["    assert c"]),
        ]
        cfg = _cfg()
        cfg.ref = "main"  # judged against a base: no branch lookup
        [finding] = quality.test_weakening(changes, cfg)
        self.assertEqual(finding.path, "tests/test_b.py")

    def test_judged_against_a_base_the_branch_is_not_looked_up(self):
        changes = [FileChange("tests/test_a.py", removed=["    assert a"])]
        cfg = _cfg()
        cfg.ref = "main"
        with mock.patch.object(quality.team, "resolve_base") as resolve:
            quality.test_weakening(changes, cfg)
        resolve.assert_not_called()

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

    def _branch_with_test(self, repo, on_base, on_branch):
        """A test file committed on main, then changed in a branch commit."""
        repo.stage("tests/test_pay.py", on_base)
        repo.git("commit", "-q", "-m", "base")
        repo.git("checkout", "-q", "-b", "feature")
        repo.stage("tests/test_pay.py", on_branch)
        repo.git("commit", "-q", "-m", "add tests")

    def _weakening(self, repo):
        changes = git.collect(repo.root, "staged")
        return quality.test_weakening(changes, config.load(repo.root))

    def test_tightening_assertions_the_branch_added_is_not_weakening(self):
        loose = (
            "def test_report():\n"
            "    assert out.startswith('a')\n"
            "    assert 'b' in out\n"
            "    assert 'c' in out\n"
        )
        with TempRepo() as repo:
            old = "def test_old():\n    assert 1\n"
            self._branch_with_test(repo, old, old + loose)
            repo.stage(
                "tests/test_pay.py",
                "def test_old():\n    assert 1\ndef test_report():\n    assertEqual(out, 'abc')\n",
            )
            self.assertEqual(self._weakening(repo), [])

    _EMPTY = "    assert total([]) == 0\n"

    def test_removing_assertions_that_are_on_the_base_is_still_weakening(self):
        on_base = "def test_old():\n    assert total([1]) == 1\n    assert total([]) == 0\n"
        with TempRepo() as repo:
            self._branch_with_test(repo, on_base, "import pay\n" + on_base)
            repo.stage("tests/test_pay.py", "import pay\n" + on_base.replace(self._EMPTY, ""))
            [finding] = self._weakening(repo)
            self.assertEqual(finding.message, "1 assertion removed and not replaced")
            self.assertEqual(finding.path, "tests/test_pay.py")

    def test_assertions_the_branch_added_pay_for_one_removed_from_the_base(self):
        # A net count, as in CI: it cannot see which assertion went (#112 would).
        on_base = "def test_old():\n    assert total([1]) == 1\n    assert total([]) == 0\n"
        with TempRepo() as repo:
            self._branch_with_test(repo, on_base, on_base + "def test_new():\n    assert 2\n")
            repo.stage("tests/test_pay.py", "def test_old():\n    assert total([1]) == 1\n"
                       "def test_new():\n    assert 2\n")  # fmt: skip
            self.assertEqual(self._weakening(repo), [])

    def test_with_no_base_branch_the_last_commit_is_compared(self):
        with TempRepo() as repo:
            self._branch_with_test(repo, "x = 1\n", "def test_a():\n    assert 1\n    assert 2\n")
            repo.git("branch", "-q", "-D", "main")
            repo.stage("tests/test_pay.py", "def test_a():\n    assert 1\n")
            [finding] = self._weakening(repo)
            self.assertEqual(finding.message, "1 assertion removed and not replaced")

    _BASE_TEST = "def test_total():\n    assert total([1]) == 1\n    assert total([]) == 0\n"

    def _base_then_branch(self, repo, *branch_commands):
        repo.stage("tests/test_x.py", self._BASE_TEST)
        repo.git("commit", "-q", "-m", "base")
        repo.git("checkout", "-q", "-b", "feature")
        for command in branch_commands:
            command()
        repo.git("commit", "-q", "-m", "earlier on the branch")

    def test_deleting_a_base_assertion_after_renaming_the_file_is_weakening(self):
        with TempRepo() as repo:
            rename = lambda: repo.git("mv", "tests/test_x.py", "tests/test_y.py")  # noqa: E731
            self._base_then_branch(repo, rename)
            repo.stage("tests/test_y.py", "def test_total():\n    assert total([1]) == 1\n")
            [finding] = self._weakening(repo)
            self.assertEqual(
                (finding.message, finding.path),
                ("1 assertion removed and not replaced", "tests/test_y.py"),
            )

    def test_deleting_a_base_assertion_after_reformatting_it_is_weakening(self):
        reformatted = self._BASE_TEST.replace("== 0\n", "== 0  # empty\n")
        with TempRepo() as repo:
            self._base_then_branch(repo, lambda: repo.stage("tests/test_x.py", reformatted))
            repo.stage("tests/test_x.py", "def test_total():\n    assert total([1]) == 1\n")
            [finding] = self._weakening(repo)
            self.assertEqual(finding.message, "1 assertion removed and not replaced")

    _REPORT = "def test_report():\n    assert out.startswith('a')\n    assert 'b' in out\n"

    def _rewrite_one_and_add_report(self, repo):
        """A branch commit rewrites one assertion that is on main and adds a test file."""
        rewritten = self._BASE_TEST.replace("== 0\n", "== 0, 'empty'\n")
        self._base_then_branch(
            repo,
            lambda: repo.stage("tests/test_x.py", rewritten),
            lambda: repo.stage("tests/test_report.py", self._REPORT),
        )
        return rewritten

    def test_tightening_a_branch_test_is_not_weakening_after_a_base_assertion_changed(self):
        with TempRepo() as repo:
            self._rewrite_one_and_add_report(repo)
            repo.stage("tests/test_report.py", "def test_report():\n    assert out == 'ab'\n")
            self.assertEqual(self._weakening(repo), [])

    def test_deleting_a_test_file_the_branch_added_is_not_weakening(self):
        with TempRepo() as repo:
            self._rewrite_one_and_add_report(repo)
            repo.git("rm", "-q", "tests/test_report.py")
            self.assertEqual(self._weakening(repo), [])

    def test_deleting_a_base_test_file_the_branch_renamed_is_weakening(self):
        with TempRepo() as repo:
            rename = lambda: repo.git("mv", "tests/test_x.py", "tests/test_y.py")  # noqa: E731
            self._base_then_branch(repo, rename)
            repo.git("rm", "-q", "tests/test_y.py")
            [finding] = self._weakening(repo)
            self.assertEqual(
                (finding.message, finding.path),
                ("test file deleted with 3 assertions", "tests/test_y.py"),
            )

    def _in_ci(self, repo):
        """The same tree once committed, judged as `clerk check --base main` judges it."""
        repo.git("commit", "-q", "-m", "next")
        changes = git.collect(repo.root, "base", "main")
        found = quality.test_weakening(changes, config.load(repo.root, ref="main"))
        return [f.message for f in found]

    def test_a_test_file_the_branch_moved_out_of_the_tests_is_counted_as_ci_counts_it(self):
        # CI counts a file by the name it has now, so what was dropped while moving a
        # file out of the tests is not charged to a later rewrite.
        keep = "def test_keep():\n    assert keep() == 1\n"
        with TempRepo() as repo:
            repo.stage("tests/test_keep.py", keep)
            self._base_then_branch(
                repo,
                lambda: repo.git("mv", "tests/test_x.py", "lib_checks.py"),
                lambda: repo.stage("lib_checks.py", self._BASE_TEST.replace(self._EMPTY, "")),
            )
            repo.stage("tests/test_keep.py", keep.replace("== 1", "== 1, 'k'"))
            self.assertEqual(self._weakening(repo), [])
            self.assertEqual(self._in_ci(repo), [])

    def test_deleting_a_file_the_branch_moved_into_the_tests_is_counted_as_ci_counts_it(self):
        with TempRepo() as repo:
            repo.stage("lib_checks.py", self._BASE_TEST)
            repo.git("commit", "-q", "-m", "base")
            repo.git("checkout", "-q", "-b", "feature")
            repo.git("rm", "-q", "lib_checks.py")  # with the next line, a rename to git
            repo.stage("tests/test_checks.py", self._BASE_TEST)
            repo.git("commit", "-q", "-m", "earlier on the branch")
            repo.git("rm", "-q", "tests/test_checks.py")
            self.assertEqual(self._weakening(repo), [])
            self.assertEqual(self._in_ci(repo), [])

    def test_with_unrelated_history_the_last_commit_is_compared(self):
        with TempRepo() as repo:
            repo.stage("tests/test_x.py", self._BASE_TEST)
            repo.git("commit", "-q", "-m", "base")
            repo.git("checkout", "-q", "--orphan", "feature")
            repo.git("commit", "-q", "-m", "unrelated")
            repo.stage("tests/test_x.py", self._BASE_TEST.replace(self._EMPTY, ""))
            [finding] = self._weakening(repo)
            self.assertEqual(finding.message, "1 assertion removed and not replaced")

    def test_leaving_fewer_assertions_than_the_base_is_weakening_as_ci_counts_it(self):
        # The branch added three assertions. This commit takes them away again and one
        # from the base with them: one fewer than the base has.
        with TempRepo() as repo:
            rewritten = self._rewrite_one_and_add_report(repo)
            repo.stage("tests/test_report.py", "out = 'ab'\n")
            repo.stage("tests/test_x.py", rewritten.replace("    assert total([1]) == 1\n", ""))
            [finding] = self._weakening(repo)
            self.assertEqual(
                (finding.message, finding.path),
                ("1 assertion removed and not replaced", "tests/test_report.py"),
            )
            self.assertEqual(self._in_ci(repo), [finding.message])

    def test_a_commit_that_removes_no_assertion_is_not_reported_again(self):
        # The branch already left fewer assertions than the base. A later commit that
        # only adds one is not what weakened the tests.
        with TempRepo() as repo:
            self._base_then_branch(repo, lambda: repo.stage("tests/test_x.py", "x = 1\n"))
            repo.stage("tests/test_x.py", "x = 1\ndef test_total():\n    pass\n")
            self.assertEqual(self._weakening(repo), [])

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


if __name__ == "__main__":
    unittest.main()
