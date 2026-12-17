"""Tests for the changelog fragment system (scripts/changelog.py)."""

import tempfile
import unittest
from pathlib import Path

from scripts.changelog import VALID_TYPES, load_fragments, render_sections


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


class ValidTypesTests(unittest.TestCase):
    def test_valid_types_match_keepachangelog(self):
        self.assertEqual(VALID_TYPES, ("added", "changed", "fixed", "security"))


if __name__ == "__main__":
    unittest.main()
