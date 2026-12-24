"""The card for issue #134 (work/134/card.md), as tests. A marked test fails today because Clerk
misses what it describes; the marks come off in the pull request that builds it. A test with no
mark passes today and has to go on passing.

Every fake secret is put together at run time, and a failure names the case and never its value.
The tests call `scan_text`, `scan_line` and `check` and no pattern by name, so they are right
whichever of #134 and #169 is built first."""

import time
import unittest
from pathlib import Path

from clerk_of_works import checks, config, git
from clerk_of_works.checks import files, secrets
from tests.helpers import TempRepo

until_built = unittest.expectedFailure

PASSWORD, TOKEN = "hard-coded password", "hard-coded token"
URL, KEY = "credentials in URL", "private key"

LIVE = "Zq8vL2mN" + "9xR4tY7w"
SEASON = "Summer" + "2024!"
# The usual shapes of a real secret. Today each is caught in quotes.
SHAPES = {
    "long random": LIVE,
    "hex": "9f86d081884c7d65" + "9a2feaa0c55ad015",
    "a UUID": "3f2b8c1e-7a4d-" + "4e9b-9c55-1d2e3f4a5b6c",
    "base64 with =": "cGFzc3dv" + "cmQxMjM0NQ==",
    "base64 that starts with /": "/9j4AAQ" + "SkZJRg7bX=",
    "40 characters with /": "wJalrXUtnFEMI/" + "K7MDENG/bPxRfiCY",
    "a # inside": "ab#Kd92" + "mXq!7z",
    "a $ first": "$ecr3t" + "Pa55wd",
    "a season and a year": SEASON,
    "a season, a dash and a year": "Summer" + "-2024",
    "a season, an @ and a year": "Winter" + "@2024",
    "a word and a number": "password" + "123",
    "random letters": "kQvLmXpR" + "tZaBcDeW",
    "random parts with dashes": "x7Kq-9mZp" + "-L2vR-8nTw",
    "only digits": "8471" + "920365",
    "88 characters": "kQ9vLm2X" * 11,
}
# Honest values: the name of a secret, or the place it is kept. The first eleven are the brief's.
HONEST = {
    "a name with dashes": "my-app-db-credentials",
    "a client's name": "keycloak-oidc-client",
    "a Vault path": "vault:secret/data/db#pw",
    "a mounted file": "/run/secrets/db_password",
    "a variable": "$DB_PASSWORD_FILE",
    "an ARN": "arn:aws:secretsmanager:eu-west-2:123456789012:secret:db-AbCdEf",
    "Jasypt": "ENC(" + "Zm9vYmFy" + "YmF6cXV4)",
    "a call": "getSecretFromVault()",
    "SOPS": "ENC[AES256_GCM,data:" + "Zm9vYmFy,iv:Yml6eg==,type:str]",
    "a YAML alias": "*db_password",
    "a form's rules": "required|string|min:8",
    "a label": "Contrase\u00f1a",
    "an escaped label": "L\\u00f6senord",
    "a file at home": "~/.ssh/id_rsa",
    "a newer key at home": "~/.ssh/id_ed25519",
    "a key in a home folder": "/home/ubuntu/.ssh/id_ed25519",
    "a certificate": "certs/rsa2048.pem",
    "a parameter": "ssm:/prod/orders2024/db/password",
    "a versioned variable": "$TOKEN_V1BETA1",
    "Azure": "@Microsoft.KeyVault(SecretUri=https://kv.internal/secrets/db1)",
    "a label with a number": "\u5bc6\u7801\u957f\u5ea6\u81f3\u5c118\u4e2a\u5b57\u7b26",
    "a file under a variable": "$dir/private/ca.key.pem",
    "a cloud resource": "projects/123456789012/secrets/db-password/versions/3",
    "a Maven filter": "@db.password@",
    "a Windows variable": "%DB_PASSWORD%",
    "a Symfony variable": "%env(DB_PASSWORD)%",
    "an Octopus variable": "#{DbPassword}",
    "a marker to replace": "__DbPassword__",
    "a name with a number": "oauth2-proxy-secret",
    "a name with a short part": "k8s-db-secret",
    "a name with a date": "debian_registry_creds_20250101",
    "a dotted name": "process.env.DB_PASSWORD",
    "Spring's cipher": "{cipher}" + "a1b2c3d4e5f6a7b8c9d0",
    "a sealed secret": "AgB" + "y3i4OJSWK5" * 70,
    "a sample": "change-me-please",
}
PGP = "-----BEGIN PGP " + "PRIVATE KEY BLOCK-----"
PUTTY = "PuTTY-User-Key-" + "File-3: ssh-ed25519"


def found(path: str, *lines: str) -> list[tuple[int, str]]:
    """The line and kind of each finding. All are blocks from the secret rule, with no value."""
    out = []
    for f in secrets.scan_text(path, list(enumerate(lines, start=1))):
        kind = f.message.removeprefix("possible ").removesuffix(" (value withheld)")
        out.append((f.line, kind if (f.rule, f.severity) == ("secrets", "block") else "other"))
    return out


def url(password: str, host: str = "db.internal", rest: str = "/app") -> str:
    return f"postgres://app:{password}@{host}{rest}"


class Caught(unittest.TestCase):
    @until_built
    def test_e1_a_value_without_quotes_in_each_kind_of_settings_file(self):
        cases = {
            "config/app.yml": f"  db_password: {LIVE}",
            "config/app.YAML": f"db_password: {LIVE}  # the live one",
            "values.yaml": f"db: {{user: app, password: {LIVE}}}",
            "keys.yaml": f'"password": {LIVE}',
            "docker-compose.yml": f"      - DB_PASSWORD={LIVE}",
            "application.properties": f"spring.datasource.password={LIVE}",
            "setup.ini": f"db_password = {LIVE}",
            "old.ini": f"; db_password = {LIVE}",
            "sample.ini": f"# db_password = {LIVE}",
            ".envrc.sample": f"export PORT=80 DB_PASSWORD={LIVE}",
            "app.cfg": f"password: {LIVE}",
            "server.conf": f"password={LIVE}",
            "my.cnf": f"password={LIVE}",
            "prod.env": f"DB_PASSWORD={LIVE}",
            ".env.example": f"DB_PASSWORD={LIVE}",
            ".envrc": f"export DB_PASSWORD={LIVE}",
            ".pypirc": f"password = {LIVE}",
            "Dockerfile": f"ENV DB_PASSWORD={LIVE}",
            "Dockerfile.prod": f"ARG DB_PASSWORD={LIVE}",
            "Containerfile": f"ENV PORT=80 DB_PASSWORD={LIVE}",
            "api.dockerfile": f"    DB_PASSWORD={LIVE} \\",
            "scripts/run.sh": f"export DB_PASSWORD={LIVE}",
            "scripts/seed.bash": f"DB_PASSWORD={LIVE} ./seed",
            "scripts/env.sh": f"  local DB_PASSWORD={LIVE}",
            **{
                f"app.yml.{end}": f"db_password: {LIVE}"
                for end in ("example", "sample", "template", "dist", "local", "tpl", "tmpl", "erb")
            },
            "templates/app.properties.j2": f"db.password={LIVE}",
        }
        missed = [path for path, line in cases.items() if found(path, line) != [(1, PASSWORD)]]
        self.assertEqual(missed, [], "E1: a password without quotes was missed in these files")

    @until_built
    def test_e1_the_usual_shapes_of_a_secret(self):
        missed = [
            f"{shape} in {path}"
            for shape, value in SHAPES.items()
            for path, line in (("a.yml", f"password: {value}"), ("prod.env", f"PASSWORD={value}"))
            if found(path, line) != [(1, PASSWORD)]
        ]
        self.assertEqual(missed, [], "E1: these shapes were missed")

    @until_built
    def test_e1_the_names_of_keys(self):
        cases = {
            "DB_PASS": ("prod.env", f"DB_PASS={LIVE}", PASSWORD),
            "smtp.pass": ("a.properties", f"smtp.pass={LIVE}", PASSWORD),
            "dbPass": ("a.yml", f"dbPass: {LIVE}", PASSWORD),
            "passphrase": ("a.yml", f"key_passphrase: {LIVE}", PASSWORD),
            "_authToken": (".npmrc", f"//npm.internal/:_authToken={LIVE}", TOKEN),
            "_auth": (".npmrc", f"//npm.internal/:_auth={LIVE}", TOKEN),
        }
        missed = [
            key for key, (path, line, kind) in cases.items() if found(path, line) != [(1, kind)]
        ]
        self.assertEqual(missed, [], "E1: a secret under these keys was missed")

    @until_built
    def test_e2_a_sample_word_beside_the_password_of_a_url_does_not_clear_it(self):
        cases = {
            "test in the path": url(LIVE, rest="/app_test"),
            "test in the host": url(LIVE, "db.test.internal"),
            "example in the host": url(LIVE, "db.prod.example.gov.uk"),
            "sample in the query": url(LIVE, rest="/app?name=sample"),
            "a variable as the host": url(LIVE, "${DB_HOST}"),
        }
        missed = [
            f"{case} in {path}"
            for case, line in cases.items()
            for path in ("a.yml", "app/db.py", "README.md")
            if found(path, f"url = '{line}'") != [(1, URL)]
        ]
        self.assertEqual(missed, [], "E2: a real password in these URLs was missed")

    @until_built
    def test_e3_a_pgp_or_putty_private_key_in_any_file(self):
        cases = {"PGP": PGP, "PuTTY": PUTTY}
        missed = [
            f"{case} in {path}"
            for case, line in cases.items()
            for path in ("release.asc", "notes.txt", "README.md")
            if found(path, line) != [(1, KEY)]
        ]
        marked = {"private key": PGP, "credentials in URL": url(LIVE, "db.test.internal")}
        for kind, line in marked.items():
            text = f"{line} {secrets.ALLOW_MARKER}"
            [marker] = secrets.added_markers([git.FileChange("notes.txt", added=[(1, text)])])
            missed += [] if marker.kinds == (kind,) else [f"{kind}, in the list of allow comments"]
        self.assertEqual(missed, [], "E3: these private keys were missed")

    @until_built
    def test_e4_files_that_only_hold_logins_are_forbidden_by_name(self):
        names = (".netrc", "_netrc", ".pypirc", ".pgpass", ".git-credentials", ".htpasswd")
        names += ("kubeconfig", "me.ppk", "team.kdbx", ".aws/credentials", ".docker/config.json")
        cfg = config.load(Path())
        paths = [place + name for name in names for place in ("", "deploy/")]
        missed = [path for path in paths if not files.is_forbidden(path, cfg)]
        self.assertEqual(missed, [], "E4: these files were not forbidden")

    @until_built
    def test_e5_a_commit_is_stopped_and_no_value_is_shown(self):
        with TempRepo() as repo:
            repo.stage("deploy/app.yml", f"db:\n  user: app\n  password: {SEASON}\n")
            repo.stage("prod.env", f"PORT=80\nDB_PASSWORD={LIVE}\n")
            changes = git.collect(repo.root, "staged")
            findings, _ = checks.run_all(changes, config.load(repo.root))
        blocks = sorted((f.path, f.line, f.rule) for f in findings if f.severity == "block")
        expected = [("deploy/app.yml", 3, "secrets"), ("prod.env", 2, "secrets")]
        self.assertEqual(blocks, expected, "E5: the commit was not stopped at these lines")
        shown = "\n".join(f.render(show_id=True) for f in findings)
        self.assertFalse(SEASON in shown or LIVE in shown, "N3: a value was shown")


class StaysAsToday(unittest.TestCase):
    """No marks: each passes today."""

    def test_n1_what_is_caught_today_is_still_caught(self):
        cases = {
            "app/a.py": f'password = "{LIVE}"',
            "a.toml": f'password = "{LIVE}"',
            "a.yml": f'password: "{LIVE}"',
            "a.tfvars": f"db_password = '{LIVE}'",
            "a.json": f'"password": "{LIVE}"',
            "run.sh": f'DB_PASSWORD="{LIVE}"',
        }
        missed = [path for path, line in cases.items() if found(path, line) != [(1, PASSWORD)]]
        missed += [p for p in ("a.yml", "a.py", "a.md") if found(p, url(LIVE)) != [(1, URL)]]
        missed += [
            host for host in ("db.corp.invalid",) if found("a.yml", url(LIVE, host)) != [(1, URL)]
        ]
        quoted = {**SHAPES, "a pass phrase": "correct-horse-" + "battery-staple"}
        quoted |= {case: HONEST[case] for case in list(HONEST)[:11]}
        for shape, value in quoted.items():
            missed += [
                f"{shape}, quoted, in {path}"
                for path in ("a.yml", "a.properties", "a.py")
                if found(path, f'password: "{value}"') != [(1, PASSWORD)]
            ]
        self.assertEqual(missed, [], "N1: caught today, and now missed")

    def test_n2_the_name_or_place_of_a_secret_is_quiet(self):
        blocked = [
            f"{case} in {path}"
            for case, value in HONEST.items()
            for path, line in (
                ("a.yml", f"client_secret: {value}"),
                ("a.properties", f"db.password={value}"),
                ("prod.env", f"DB_PASSWORD={value}"),
            )
            if found(path, line)
        ]
        others = {
            "a phrase in YAML": ("a.yml", "password: Choose a password of 12 characters"),
            "a tag in YAML": ("a.yml", "password: !vault |"),
            "a key that names no secret": ("a.yml", f"secretName: {LIVE}"),
            "seven characters": ("a.yml", f"password: {LIVE[:7]}"),
            "a phrase after a random word": ("a.yml", f"password: {LIVE} rotate monthly"),
            "decision 1, small letters": ("prod.env", "DB_PASSWORD=" + "qhztwmpl" + "vbxkrdnf"),
            "decision 1, capitals": ("prod.env", "DB_PASSWORD=" + "QHZTWMPL" + "VBXKRDNF"),
            "decision 1, a pass phrase": ("a.yml", "password: correct-horse-battery-staple"),
            "bypass": ("a.yml", f"allow_bypass: {LIVE}"),
            "compass": ("a.properties", f"compass={LIVE}"),
            "a command in a script": ("run.sh", "TOKEN=$(vault read -field=token secret/ci)"),
            "npm settings with no token": (".npmrc", "//npm.internal/:always-auth=true"),
            "a hash": ("a.yml", "password: $6$" + "rounds5000$usesomesilly" + "$D4IrlDatxx"),
            "a sample password in a URL": ("a.yml", url("test-" + SEASON)),
            "a host nobody can own": ("a.py", url(SEASON, "db.example.com")),
            "a CI service": ("ci.yml", "url: postgres://postgres:postgres@db:5432/app_test"),
            "a word for the token": ("README.md", "https://user:TOKEN@git.example.co.uk/a"),
            "a local default": ("a.py", "postgres://postgres:postgres@localhost/app_test"),
        }
        blocked += [case for case, (path, line) in others.items() if found(path, line)]
        self.assertEqual(blocked, [], "N2: these honest lines were blocked")

    def test_n2_other_files_and_no_file_name_answer_as_today(self):
        line = f"password: {LIVE}"
        paths = ("app/a.py", "a.js", "README.md", "docs/a.rst", "notes.txt", "a.json", "a.xml")
        blocked = [path for path in paths if found(path, line)]
        new = (line, f"DB_PASS={LIVE}", url(LIVE, rest="/app_test"), PGP, PUTTY)
        blocked += [f"no name, {n}" for n, one in enumerate(new) if secrets.scan_line(one)]
        cfg = config.load(Path())
        honest = (".npmrc", "prod.env", "terraform.tfvars", "a.jks", "config.json")
        blocked += [path for path in honest if files.is_forbidden(path, cfg)]
        self.assertEqual(blocked, [], "N2: blocked, though nothing new is due here")

    def test_n2_the_three_ways_out(self):
        marked = f"password: {LIVE}  # {secrets.ALLOW_MARKER}"
        self.assertEqual(found("a.yml", marked), [], "N2: the comment on the line")
        cfg = config.load(Path())
        cfg.data["paths"]["secrets_allow"] = ["fixtures/**"]
        cfg.data["paths"]["forbidden_allow"] = ["fixtures/.netrc"]
        change = git.FileChange("fixtures/a.yml", added=[(1, f"password: {LIVE}")])
        self.assertEqual(secrets.check([change], cfg), [], "N2: secrets_allow")
        self.assertFalse(files.is_forbidden("fixtures/.netrc", cfg), "N2: forbidden_allow")

    def test_n4_the_kind_of_file_adds_no_time_on_a_long_line(self):
        """Today's own patterns are slow on some of these (#169), so that part is taken off."""

        def seconds(path: str, line: str) -> float:
            times = []
            for _ in range(2):
                start = time.process_time()
                secrets.scan_text(path, [(1, line)])
                times.append(time.process_time() - start)
            return min(times)

        cases = {
            "letters": "a" * 5_000,
            "dashes and capitals": "password: " + "aB-" * 1_000,
            "spaces after a key": "password" + " " * 20_000 + "x",
            "many keys": "password=a," * 2_000,
            "many keys in braces": "{" + "password: a b, " * 2_000,
            "open braces": "{password: " * 2_000,
            "a value of brackets": "password: a" + "(" * 20_000,
            "a value of marks": "password: " + "!#" * 10_000,
        }
        slow = [
            case
            for case, line in cases.items()
            if seconds("a.yml", line) > seconds("a.txt", line) * 1.5 + 0.05
        ]
        self.assertEqual(slow, [], "N4: a settings file took longer than its line should")


if __name__ == "__main__":
    unittest.main()
