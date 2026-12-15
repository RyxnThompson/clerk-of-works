import contextlib
import io
import json
import unittest

from clerk_of_works import cli, rules
from clerk_of_works.findings import Finding, render_sarif
from tests.helpers import FAKE_GITHUB_TOKEN, TempRepo


class SarifTests(unittest.TestCase):
    def test_maps_findings_to_results_and_rules(self):
        findings = [
            Finding(
                "secrets", "block", "looks like a token", "app/config.py", 12, "move it to env"
            ),
            Finding("change-size", "warn", "900 changed lines", fix="split it"),
        ]
        doc = json.loads(render_sarif(findings, rules.RULES, "1.2.3"))
        self.assertEqual(doc["version"], "2.1.0")
        [run] = doc["runs"]
        self.assertEqual(run["tool"]["driver"]["version"], "1.2.3")
        self.assertEqual(
            [r["id"] for r in run["tool"]["driver"]["rules"]], ["change-size", "secrets"]
        )
        first, second = run["results"]
        self.assertEqual((first["ruleId"], first["level"]), ("secrets", "error"))
        location = first["locations"][0]["physicalLocation"]
        self.assertEqual(location["artifactLocation"]["uri"], "app/config.py")
        self.assertEqual(location["region"]["startLine"], 12)
        self.assertIn("Fix: move it to env", first["message"]["text"])
        self.assertEqual(second["level"], "warning")
        self.assertNotIn("region", second["locations"][0]["physicalLocation"])

    def test_no_findings_is_still_a_valid_run(self):
        doc = json.loads(render_sarif([], rules.RULES, "0"))
        self.assertEqual(doc["runs"][0]["results"], [])

    def test_check_command_writes_sarif_without_the_secret(self):
        with TempRepo() as repo:
            secret = FAKE_GITHUB_TOKEN
            repo.write("settings.py", f'API_TOKEN = "{secret}"\n')
            repo.git("add", "settings.py")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main(["-C", str(repo.root), "check", "--staged", "--format", "sarif"])
            self.assertEqual(code, 1)
            self.assertNotIn(secret, out.getvalue())
            results = json.loads(out.getvalue())["runs"][0]["results"]
            self.assertIn("secrets", {r["ruleId"] for r in results})


if __name__ == "__main__":
    unittest.main()
