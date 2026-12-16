import contextlib
import io
import unittest
import xml.etree.ElementTree as ET

from clerk_of_works import cli, hooks
from clerk_of_works.config import CONFIG_PATH, load
from clerk_of_works.findings import Finding, render_junit
from tests.helpers import TempRepo

PACK = 'packs = ["uk-public-sector"]\n'


def _check(repo: TempRepo, *extra: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = cli.main(["-C", str(repo.root), "check", "--staged", *extra])
    return code, out.getvalue()


class StrictModeTests(unittest.TestCase):
    def _stage_warning(self, repo: TempRepo) -> None:
        repo.stage(
            "app/orders.py", 'def place(order):\n    print("debug", order)\n    return order\n'
        )

    def test_warnings_pass_by_default(self):
        with TempRepo() as repo:
            self._stage_warning(repo)
            self.assertEqual(_check(repo)[0], 0)

    def test_strict_flag_makes_warnings_fail(self):
        with TempRepo() as repo:
            self._stage_warning(repo)
            code, out = _check(repo, "--strict")
            self.assertEqual(code, 1)
            self.assertIn("Strict mode", out)

    def test_fail_on_setting_applies_to_commits_and_the_stop_guard(self):
        with TempRepo() as repo:
            repo.write(str(CONFIG_PATH), '[checks]\nfail_on = "warn"\n')
            self._stage_warning(repo)
            self.assertEqual(_check(repo)[0], 1)
            state = hooks.SessionState(repo.root / "s.json")
            result = hooks.on_stop(hooks.normalise("claude", {}), load(repo.root), state)
            self.assertIn("debug-statements", result.block_reason)

    def test_bad_fail_on_value_falls_back_safely(self):
        with TempRepo() as repo:
            repo.write(str(CONFIG_PATH), '[checks]\nfail_on = "never"\n')
            config = load(repo.root)
            self.assertEqual(config.section("checks")["fail_on"], "block")
            self.assertTrue(any("fail_on" in w for w in config.warnings))


class JunitTests(unittest.TestCase):
    def test_failures_and_warnings(self):
        findings = [
            Finding("secrets", "block", "token & key", "app.py", 3, "move it"),
            Finding("debug-statements", "warn", "debug", "app.py", 9),
        ]
        suite = ET.fromstring(render_junit(findings, 12)).find("testsuite")
        self.assertEqual((suite.get("tests"), suite.get("failures")), ("2", "1"))
        failing, passing = suite.findall("testcase")
        self.assertIn("token & key", failing.find("failure").text)
        self.assertIsNone(passing.find("failure"))
        strict = ET.fromstring(render_junit(findings, 12, fail_on="warn")).find("testsuite")
        self.assertEqual(strict.get("failures"), "2")

    def test_xml_special_characters_are_escaped(self):
        findings = [
            Finding("secrets", "block", 'token "with" <angle> & amp', "app.py", 3, "fix it"),
        ]
        xml = render_junit(findings, 1)
        suite = ET.fromstring(xml).find("testsuite")
        [case] = suite.findall("testcase")
        self.assertIn("<angle>", case.find("failure").text)
        self.assertIn('"with"', case.find("failure").get("message"))

    def test_clean_run_is_one_passing_case(self):
        suite = ET.fromstring(render_junit([], 12)).find("testsuite")
        self.assertEqual(suite.find("testcase").get("name"), "12 checks passed")

    def test_cli_writes_junit(self):
        with TempRepo() as repo:
            repo.stage("app/a.py", "x = 1\n")
            code, out = _check(repo, "--format", "junit")
            self.assertEqual(code, 0)
            self.assertEqual(ET.fromstring(out).tag, "testsuites")


class PackRedLineTests(unittest.TestCase):
    def test_pack_red_lines_cannot_be_switched_off(self):
        with TempRepo() as repo:
            repo.write(
                str(CONFIG_PATH), PACK + '[checks]\na11y-img-alt = "off"\na11y-html-lang = "warn"\n'
            )
            config = load(repo.root)
            self.assertEqual(config.severity("a11y-img-alt"), "block")
            self.assertEqual(config.severity("a11y-html-lang"), "block")
            self.assertEqual(len([w for w in config.warnings if "red line" in w]), 2)

    def test_project_cannot_overwrite_the_pack_red_line_list(self):
        with TempRepo() as repo:
            repo.write(
                str(CONFIG_PATH),
                PACK + 'pack_red_lines = []\n[checks]\na11y-img-alt = "off"\n',
            )
            self.assertEqual(load(repo.root).severity("a11y-img-alt"), "block")

    def test_other_pack_checks_stay_adjustable(self):
        with TempRepo() as repo:
            repo.write(str(CONFIG_PATH), PACK + '[checks]\ntracking-consent = "off"\n')
            self.assertEqual(load(repo.root).severity("tracking-consent"), "off")

    def test_without_the_pack_they_are_ordinary(self):
        with TempRepo() as repo:
            repo.write(str(CONFIG_PATH), '[checks]\na11y-img-alt = "off"\n')
            self.assertEqual(load(repo.root).severity("a11y-img-alt"), "off")


if __name__ == "__main__":
    unittest.main()
