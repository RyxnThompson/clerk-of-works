#!/usr/bin/env python3
"""Assemble changelog fragments into CHANGELOG.md for a release.

Usage:
    python scripts/changelog.py <version>        # preview to stdout
    python scripts/changelog.py <version> --apply # write and delete fragments

Fragments live in changelog.d/ as <name>.<type>.md where type is one of
added, changed, fixed, security (matching Keep a Changelog sections).
Each fragment is a single line of Markdown starting with "- ".
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FRAGMENTS_DIR = REPO / "changelog.d"
CHANGELOG = REPO / "CHANGELOG.md"
VALID_TYPES = ("added", "changed", "fixed", "security")
SECTION_TITLES = {
    "added": "Added",
    "changed": "Changed",
    "fixed": "Fixed",
    "security": "Security",
}


def load_fragments(directory: Path) -> dict[str, list[str]]:
    """Read fragments grouped by type. Raises on invalid fragments."""
    sections: dict[str, list[str]] = {}
    for path in sorted(directory.iterdir()):
        if path.name == ".gitkeep":
            continue
        suffix_parts = path.suffixes
        if len(suffix_parts) != 2 or suffix_parts[1] != ".md":
            raise SystemExit(f"bad fragment name: {path.name} (expected <name>.<type>.md)")
        ftype = suffix_parts[0].lstrip(".")
        if ftype not in VALID_TYPES:
            raise SystemExit(
                f"bad fragment type '{ftype}' in {path.name} "
                f"(expected one of {', '.join(VALID_TYPES)})"
            )
        text = path.read_text(encoding="utf-8").strip()
        if not text:
            raise SystemExit(f"empty fragment: {path.name}")
        if "\n" in text:
            raise SystemExit(f"fragment must be a single line: {path.name}")
        if not text.startswith("- "):
            text = f"- {text}"
        sections.setdefault(ftype, []).append(text)
    return sections


def render_sections(sections: dict[str, list[str]]) -> str:
    """Render grouped fragments as Keep a Changelog Markdown."""
    parts: list[str] = []
    for ftype in VALID_TYPES:
        entries = sections.get(ftype)
        if not entries:
            continue
        parts.append(f"### {SECTION_TITLES[ftype]}\n")
        parts.extend(entries)
        parts.append("")
    return "\n".join(parts)


def assemble(version: str, apply: bool) -> str:
    """Build the new changelog text. When apply is True, write it and delete fragments."""
    sections = load_fragments(FRAGMENTS_DIR)
    if not sections:
        raise SystemExit("no fragments in changelog.d/")
    new_block = render_sections(sections)
    today = date.today().isoformat()
    heading = f"## [{version}] - {today}"
    text = CHANGELOG.read_text(encoding="utf-8")
    marker = "## [Unreleased]"
    if marker not in text:
        raise SystemExit(f"cannot find '{marker}' in CHANGELOG.md")
    replacement = f"{marker}\n\n{heading}\n\n{new_block}"
    new_text = text.replace(marker, replacement, 1)
    if apply:
        CHANGELOG.write_text(new_text, encoding="utf-8")
        for path in FRAGMENTS_DIR.iterdir():
            if path.name != ".gitkeep":
                path.unlink()
        print(f"wrote CHANGELOG.md for {version}, deleted fragments")
    return new_text


def main() -> int:
    parser = argparse.ArgumentParser(description="Assemble changelog fragments")
    parser.add_argument("version", help="version number, e.g. 0.8.0")
    parser.add_argument(
        "--apply", action="store_true", help="write to CHANGELOG.md and delete fragments"
    )
    args = parser.parse_args()
    if not re.match(r"^\d+\.\d+\.\d+$", args.version):
        raise SystemExit(f"bad version format: {args.version} (expected X.Y.Z)")
    result = assemble(args.version, args.apply)
    if not args.apply:
        print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
