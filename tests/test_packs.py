import tomllib
import unittest

from clerk_of_works import checks, setup
from clerk_of_works.checks import web
from clerk_of_works.config import CONFIG_PATH, load
from clerk_of_works.git import FileChange
from tests.helpers import TempRepo

PACK = '[ "uk-public-sector" ]'


def _lines(path: str, *lines: str) -> list[FileChange]:
    return [FileChange(path, added=list(enumerate(lines, start=1)))]


class PackConfigTests(unittest.TestCase):
    def test_pack_turns_checks_on_and_project_config_wins(self):
        with TempRepo() as repo:
            self.assertEqual(load(repo.root).severity("a11y-img-alt"), "off")
            repo.write(str(CONFIG_PATH), f'packs = {PACK}\n\n[checks]\ninsecure-http = "block"\n')
            config = load(repo.root)
            self.assertEqual(config.severity("a11y-img-alt"), "block")
            self.assertEqual(config.severity("tracking-consent"), "warn")
            self.assertEqual(config.severity("insecure-http"), "block")

    def test_unknown_pack_warns_and_lists_choices(self):
        with TempRepo() as repo:
            repo.write(str(CONFIG_PATH), 'packs = ["uk-gov"]\n')
            [warning] = load(repo.root).warnings
            self.assertIn("unknown pack 'uk-gov'", warning)
            self.assertIn("uk-public-sector", warning)

    def test_checks_stay_quiet_without_a_pack(self):
        with TempRepo() as repo:
            findings, _ = checks.run_all(_lines("index.html", "<img src=a.png>"), load(repo.root))
            self.assertEqual(findings, [])


class WebCheckTests(unittest.TestCase):
    def setUp(self):
        self._repo = TempRepo()
        root = self._repo.__enter__().root
        (root / ".clerk").mkdir(exist_ok=True)
        (root / str(CONFIG_PATH)).write_text(f"packs = {PACK}\n")
        self.config = load(root)

    def tearDown(self):
        self._repo.__exit__(None, None, None)

    def lines_flagged(self, check, path: str, *lines: str) -> list[int]:
        return [f.line for f in check(_lines(path, *lines), self.config)]

    def test_img_alt(self):
        flagged = self.lines_flagged(
            web.img_alt,
            "page.html",
            '<img src="a.png">',
            '<img src="b.png" alt="">',
            '<img :alt="caption" src="c.png" />',
            '<img [alt]="caption" src="d.png">',
            '<img src="e.png"',  # tag continues on the next line: not judged
            "<p>an image tag: &lt;img&gt;</p>",
        )
        self.assertEqual(flagged, [1])
        self.assertEqual(self.lines_flagged(web.img_alt, "app.py", '"<img src=x>"'), [])

    def test_html_lang_and_tabindex(self):
        self.assertEqual(
            self.lines_flagged(web.html_lang, "a.njk", "<html>", '<html lang="cy">'), [1]
        )
        self.assertEqual(
            self.lines_flagged(
                web.positive_tabindex,
                "a.tsx",
                "<a tabIndex={2}>",
                '<div tabindex="0">',
                '<p tabindex="-1">',
            ),
            [1],
        )

    def test_tracking_needs_consent(self):
        flagged = self.lines_flagged(
            web.tracking_consent,
            "layout.html",
            '<script src="https://www.googletagmanager.com/gtag/js?id=G-1"></script>',
            "<!-- googletagmanager.com is loaded by consent.js -->",
            "<script>window.plausible = 1</script>",
        )
        self.assertEqual(flagged, [1])

    def test_insecure_http_ignores_local_examples_and_namespaces(self):
        flagged = self.lines_flagged(
            web.insecure_http,
            "client.py",
            'API = "http://api.service.gov.uk/v1"',
            'LOCAL = "http://localhost:8000"',
            'SVG = "http://www.w3.org/2000/svg"',
            'DOC = "http://example.com/x"',
            "# see http://old.site.gov.uk",
        )
        self.assertEqual(flagged, [1])


class PackSetupTests(unittest.TestCase):
    def test_new_project_gets_config_skill_and_pointer(self):
        with TempRepo() as repo:
            setup.apply(
                repo.root, setup.plan(repo.root, ["claude"], None, False, ["uk-public-sector"])
            )
            config = tomllib.loads((repo.root / CONFIG_PATH).read_text())
            self.assertEqual(config["packs"], ["uk-public-sector"])
            for base in (".agents", ".claude"):
                self.assertTrue((repo.root / base / "skills/uk-public-sector/SKILL.md").exists())
            self.assertIn(
                ".agents/skills/uk-public-sector/SKILL.md", (repo.root / "AGENTS.md").read_text()
            )

    def test_existing_project_keeps_its_config(self):
        with TempRepo() as repo:
            setup.apply(repo.root, setup.plan(repo.root, [], None, False))
            before = (repo.root / CONFIG_PATH).read_text()
            actions = setup.plan(repo.root, [], None, False, ["uk-public-sector"])
            setup.apply(repo.root, actions)
            self.assertEqual((repo.root / CONFIG_PATH).read_text(), before)
            hints = [a.note for a in actions if a.path == str(CONFIG_PATH) and a.kind == "skip"]
            self.assertTrue(any("packs = [" in h for h in hints))
            agents_md = (repo.root / "AGENTS.md").read_text()
            self.assertEqual(agents_md.count("uk-public-sector"), 1)
            self.assertLess(agents_md.index("uk-public-sector"), agents_md.index(setup.END))

    def test_uninstall_removes_pack_skills(self):
        with TempRepo() as repo:
            setup.apply(
                repo.root, setup.plan(repo.root, ["claude"], None, False, ["uk-public-sector"])
            )
            setup.uninstall(repo.root)
            self.assertFalse((repo.root / ".agents/skills/uk-public-sector").exists())
            self.assertFalse((repo.root / ".claude/skills/uk-public-sector").exists())


if __name__ == "__main__":
    unittest.main()
