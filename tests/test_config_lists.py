import unittest

from clerk_of_works.checks import files
from clerk_of_works.config import CONFIG_PATH, DEFAULTS, load
from tests.helpers import TempRepo


def _load(repo: TempRepo, text: str):
    repo.write(str(CONFIG_PATH), text)
    return load(repo.root)


class ListMergeTests(unittest.TestCase):
    def test_project_paths_add_to_the_defaults(self):
        with TempRepo() as repo:
            config = _load(repo, '[paths]\ndebug_allow = ["tools/report.py"]\n')
            allowed = config.section("paths")["debug_allow"]
            self.assertEqual(
                allowed[: len(DEFAULTS["paths"]["debug_allow"])], DEFAULTS["paths"]["debug_allow"]
            )
            self.assertIn("tools/report.py", allowed)

    def test_bang_removes_a_default(self):
        with TempRepo() as repo:
            config = _load(repo, '[paths]\ndebug_allow = ["!scripts/**"]\n')
            self.assertNotIn("scripts/**", config.section("paths")["debug_allow"])
            self.assertNotIn("!scripts/**", config.section("paths")["debug_allow"])

    def test_red_line_lists_can_only_grow(self):
        with TempRepo() as repo:
            config = _load(repo, '[paths]\nprotected = ["!.clerk/config.toml", "infra/**"]\n')
            self.assertTrue(files.is_protected(".clerk/config.toml", config))
            self.assertTrue(files.is_protected("infra/main.tf", config))
            [warning] = config.warnings
            self.assertIn("red line", warning)

    def test_setting_a_red_line_list_no_longer_drops_its_defaults(self):
        # Before this change, any project `protected` list replaced the defaults.
        with TempRepo() as repo:
            config = _load(repo, '[paths]\nprotected = ["infra/**"]\n')
            self.assertTrue(files.is_protected("AGENTS.md", config))
            self.assertTrue(files.is_forbidden(".env", config))

    def test_pack_lists_extend_too(self):
        with TempRepo() as repo:
            config = _load(
                repo, 'packs = ["uk-public-sector"]\n[paths]\nshared_core = ["api/schema.json"]\n'
            )
            core = config.section("paths")["shared_core"]
            self.assertIn("**/migrations/**", core)
            self.assertIn("api/schema.json", core)

    def test_choice_lists_still_replace(self):
        with TempRepo() as repo:
            config = _load(repo, '[team]\npre_push = ["merge-check"]\n')
            self.assertEqual(config.section("team")["pre_push"], ["merge-check"])


if __name__ == "__main__":
    unittest.main()


class OldNameTests(unittest.TestCase):
    def test_a_project_still_on_the_old_folder_is_told_how_to_move(self):
        with TempRepo() as repo:
            repo.write(".harness/config.toml", "")
            warnings = load(repo.root).warnings
            self.assertTrue(any("git mv .harness .clerk" in w for w in warnings))
            repo.write(".clerk/config.toml", "")
            self.assertFalse(any(".harness" in w for w in load(repo.root).warnings))
