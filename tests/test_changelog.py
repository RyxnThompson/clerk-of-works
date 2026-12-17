"""Tests for the changelog fragment system (scripts/changelog.py)."""

import tempfile
import unittest
from pathlib import Path

from scripts.changelog import (
    FRAGMENTS_DIR,
    VALID_TYPES,
    _update_compare_links,
    assemble,
    load_fragments,
    render_sections,
)


class LoadFragmentsTests(unittest.TestCase):
    def _write(self, directory: Path, name: str, text: str) -> None:
        (directory / name).write_text(text, encoding="utf-8")

    def test_groups_by_type(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            self._write(d, "71.fixed.md", "- Fixed a bug (#71).")
            self._write(d, "42.added.md", "- New feature (#42).")
            sections = load_fragments(d)
            self.assertEqual(list(sections.keys()), ["added", "fixed"])
            self.assertEqual(sections["fixed"], ["- Fixed a bug (#71)."])
            self.assertEqual(sections["added"], ["- New feature (#42)."])

    def test_adds_dash_prefix_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            self._write(d, "1.fixed.md", "Fixed something.")
            sections = load_fragments(d)
            self.assertEqual(sections["fixed"], ["- Fixed something."])

    def test_rejects_empty_fragment(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            self._write(d, "1.fixed.md", "")
            with self.assertRaises(SystemExit) as ctx:
                load_fragments(d)
            self.assertIn("empty fragment", str(ctx.exception))

    def test_rejects_multiline_fragment(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            self._write(d, "1.fixed.md", "- Line one.\n- Line two.")
            with self.assertRaises(SystemExit) as ctx:
                load_fragments(d)
            self.assertIn("single line", str(ctx.exception))

    def test_rejects_invalid_type(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            self._write(d, "1.improved.md", "- Better now.")
            with self.assertRaises(SystemExit) as ctx:
                load_fragments(d)
            self.assertIn("bad fragment type", str(ctx.exception))

    def test_rejects_bad_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            self._write(d, "no-type.md", "- Something.")
            with self.assertRaises(SystemExit) as ctx:
                load_fragments(d)
            self.assertIn("bad fragment name", str(ctx.exception))

    def test_ignores_gitkeep(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            self._write(d, ".gitkeep", "")
            self._write(d, "1.fixed.md", "- A fix.")
            sections = load_fragments(d)
            self.assertEqual(sections, {"fixed": ["- A fix."]})


class RenderSectionsTests(unittest.TestCase):
    def test_renders_in_keepachangelog_order(self):
        sections = {
            "fixed": ["- Bug fix."],
            "added": ["- New thing."],
            "security": ["- Patched CVE."],
        }
        result = render_sections(sections)
        expected = (
            "### Added\n\n- New thing.\n\n"
            "### Fixed\n\n- Bug fix.\n\n"
            "### Security\n\n- Patched CVE.\n"
        )
        self.assertEqual(result, expected)

    def test_skips_empty_types(self):
        sections = {"fixed": ["- One fix."]}
        result = render_sections(sections)
        self.assertEqual(result, "### Fixed\n\n- One fix.\n")


class AssembleTests(unittest.TestCase):
    """Tests for assemble() and _update_compare_links()."""

    _changelog_template = (
        "# Changelog\n\n"
        "## [Unreleased]\n\n"
        "## [0.7.1] - 2026-12-16\n\n"
        "### Fixed\n\n"
        "- Old fix.\n\n"
        "[Unreleased]: https://example.com/compare/v0.7.1...HEAD\n"
        "[0.7.1]: https://example.com/compare/v0.7.0...v0.7.1\n"
    )

    def _setup(self, changelog_text: str | None = None, fragments: dict[str, str] | None = None):
        tmp = tempfile.mkdtemp()
        d = Path(tmp)
        frag_dir = d / "changelog.d"
        frag_dir.mkdir()
        for name, text in (fragments or {}).items():
            (frag_dir / name).write_text(text, encoding="utf-8")
        cl = d / "CHANGELOG.md"
        cl.write_text(changelog_text or self._changelog_template, encoding="utf-8")
        return frag_dir, cl

    def test_no_double_blank_lines(self):
        frag_dir, cl = self._setup(fragments={"1.fixed.md": "- A fix."})
        result = assemble("0.8.0", False, fragments_dir=frag_dir, changelog=cl)
        self.assertNotIn("\n\n\n", result)

    def test_stops_when_unreleased_has_entries(self):
        text = (
            "# Changelog\n\n"
            "## [Unreleased]\n\n"
            "### Fixed\n\n"
            "- Direct entry.\n\n"
            "## [0.7.1] - 2026-12-16\n"
        )
        frag_dir, cl = self._setup(changelog_text=text, fragments={"1.fixed.md": "- A fix."})
        with self.assertRaises(SystemExit) as ctx:
            assemble("0.8.0", False, fragments_dir=frag_dir, changelog=cl)
        self.assertIn("move them to changelog.d/", str(ctx.exception))

    def test_stops_when_version_exists(self):
        frag_dir, cl = self._setup(fragments={"1.fixed.md": "- A fix."})
        with self.assertRaises(SystemExit) as ctx:
            assemble("0.7.1", False, fragments_dir=frag_dir, changelog=cl)
        self.assertIn("already exists", str(ctx.exception))

    def test_updates_compare_links(self):
        frag_dir, cl = self._setup(fragments={"1.fixed.md": "- A fix."})
        result = assemble("0.8.0", False, fragments_dir=frag_dir, changelog=cl)
        self.assertIn("[Unreleased]: https://example.com/compare/v0.8.0...HEAD", result)
        self.assertIn("[0.8.0]: https://example.com/compare/v0.7.1...v0.8.0", result)

    def test_apply_writes_and_deletes_fragments(self):
        frag_dir, cl = self._setup(fragments={"1.fixed.md": "- A fix."})
        assemble("0.8.0", True, fragments_dir=frag_dir, changelog=cl)
        self.assertIn("## [0.8.0]", cl.read_text(encoding="utf-8"))
        remaining = [p.name for p in frag_dir.iterdir()]
        self.assertEqual(remaining, [])


class CompareLinksTests(unittest.TestCase):
    def test_updates_unreleased_and_inserts_version(self):
        text = (
            "[Unreleased]: https://example.com/compare/v0.7.1...HEAD\n"
            "[0.7.1]: https://example.com/compare/v0.7.0...v0.7.1\n"
        )
        result = _update_compare_links(text, "0.8.0")
        self.assertIn("[Unreleased]: https://example.com/compare/v0.8.0...HEAD", result)
        self.assertIn("[0.8.0]: https://example.com/compare/v0.7.1...v0.8.0", result)

    def test_no_links_returns_unchanged(self):
        text = "# Changelog\n\n## [Unreleased]\n"
        self.assertEqual(_update_compare_links(text, "1.0.0"), text)


class RepositoryFragmentsTests(unittest.TestCase):
    def test_repository_fragments_are_valid(self):
        load_fragments(FRAGMENTS_DIR)


class ValidTypesTests(unittest.TestCase):
    def test_valid_types_match_keepachangelog(self):
        self.assertEqual(VALID_TYPES, ("added", "changed", "fixed", "security"))


if __name__ == "__main__":
    unittest.main()
