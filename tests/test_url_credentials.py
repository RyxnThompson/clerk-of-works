"""A credential in a URL never reaches any output format (issue #273)."""

import unittest

from clerk_of_works import checks, deps, rules
from clerk_of_works.checks import web
from clerk_of_works.config import CONFIG_PATH, load
from clerk_of_works.findings import (
    Finding,
    render_codequality,
    render_json,
    render_junit,
    render_sarif,
    render_summary,
    render_text,
)
from clerk_of_works.git import FileChange
from tests.helpers import FAKE_GITHUB_TOKEN, TempRepo

TOKEN = FAKE_GITHUB_TOKEN
# Not a known token format: only the URL's user part gives it away.
PLAIN = "Qz7" + "vB2nL9xR4"


def _outputs(findings: list[Finding]) -> dict[str, str]:
    return {
        "text": render_text(findings, 1, show_ids=True),
        "summary": render_summary(findings, 1),
        "json": render_json(findings, 1),
        "sarif": render_sarif(findings, rules.RULES, "0"),
        "codequality": render_codequality(findings),
        "junit": render_junit(findings, 1, fail_on="warn"),
    }


class UrlCredentialTests(unittest.TestCase):
    def test_no_check_prints_a_url_credential_in_any_format(self):
        files = {
            "requirements.txt": f"https://x-access-token:{TOKEN}@git.example.com/pkg.whl\n"
            f"git+https://{PLAIN}@git.example.com/repo.git\n",
            "infra/main.tf": 'module "dns" {\n'
            f'  source = "git::https://oauth2:{TOKEN}@git.example.com/dns.git"\n}}\n',
            "app/client.py": f'URL = "http://{TOKEN}@api.service.gov.uk/v1"\n'
            f'OTHER = "http://{PLAIN}:x@api.service.gov.uk/v1"\n'
            # Hosts that are not hostname characters: the user part must not stand in.
            f'C = f"http://{PLAIN}@{{host}}/v1"\n'
            f'D = "http://{PLAIN}:x@%s" % host\n'
            f'E = "http://{PLAIN}@[2001:db8::1]/v1"\n'
            f'F = "http://{PLAIN}<x@api.service.gov.uk/v1"\n',
        }
        with TempRepo() as repo:
            repo.write(str(CONFIG_PATH), 'packs = ["uk-public-sector"]\n')
            changes = []
            for path, text in files.items():
                repo.write(path, text)
                changes.append(FileChange(path, added=list(enumerate(text.splitlines(), 1))))
            findings, _ = checks.run_all(changes, load(repo.root))
        fired = {f.rule for f in findings}
        for rule in ("dependency-source", "dependency-unpinned", "insecure-http", "secrets"):
            self.assertIn(rule, fired)
        for name, out in _outputs(findings).items():
            self.assertFalse(TOKEN in out, name)  # never print it
            self.assertFalse(PLAIN in out, name)  # never print it

    def test_renderers_mask_a_secret_any_rule_puts_in_a_message(self):
        finding = Finding(
            "future-rule", "block", f"saw {TOKEN} and ftp://{PLAIN}@files.example.com/x",
            "a.py", 3, f"remove https://u:{PLAIN}@example.com",
        )  # fmt: skip
        for name, out in _outputs([finding]).items():
            self.assertFalse(TOKEN in out, name)  # never print it
            self.assertFalse(PLAIN in out, name)  # never print it
            if name != "summary":  # the summary view counts findings, without messages
                self.assertIn("files.example.com/x", out, name)

    def test_insecure_http_judges_the_host_not_the_user_part(self):
        with TempRepo() as repo:
            repo.write(str(CONFIG_PATH), 'packs = ["uk-public-sector"]\n')
            config = load(repo.root)
        lines = [
            f'A = "http://{PLAIN}@localhost:8000"', f'B = "http://{PLAIN}@api.gov.uk"',
            f'C = f"http://{PLAIN}@{{host}}/v1"', 'D = url.startswith("http://")',
        ]  # fmt: skip
        found = web.insecure_http([FileChange("a.py", added=list(enumerate(lines, 1)))], config)
        self.assertEqual([(f.line, f.message) for f in found],
                         [(2, "unencrypted http:// link to api.gov.uk"),
                          (3, "unencrypted http:// link")])  # fmt: skip

    def test_a_long_run_of_letters_parses(self):
        line = "a" * 80_000
        [dep] = deps.added_dependencies([FileChange("requirements.txt", added=[(1, line)])])
        self.assertEqual(dep.name, line)
        # A URL is never looked for from inside a word, which made such a line quadratic.
        self.assertIsNone(deps._URL.match("xhttps://u@h/", 1))

    def test_junit_escapes_control_characters(self):
        finding = Finding("secrets", "block", "found \x1b[2Jhere", "a\x1bb.py", 1, "fix\x07")
        out = render_junit([finding], 1)
        self.assertFalse(any(ord(c) < 32 and c != "\n" for c in out))
        self.assertIn("a\\x1bb.py", out)


if __name__ == "__main__":
    unittest.main()
