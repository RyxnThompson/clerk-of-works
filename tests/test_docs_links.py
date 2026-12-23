"""Links to the published documentation lead to a page that exists (#350).

It needs no network: the site is built from docs/, so each link is checked against
the files git tracks. `site_url` in zensical.toml is the one place that says where
the site is.
"""

from __future__ import annotations

import os
import re
import subprocess
import tomllib
import unittest
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINK = re.compile(r"https?://[\w.-]+\.github\.io/[^\s\"'<>()\[\]`\\]*", re.IGNORECASE)
FENCE = re.compile(r"\s*(`{3,}|~{3,})(.*)")
HEADING = re.compile(r" {0,3}#{1,6}\s+(.*?)(?:\s+#+)?\s*$")
# History, test data, and the two files that are settings for links, not links.
EXEMPT_FILES = frozenset({"CHANGELOG.md", "lychee.toml", "zensical.toml"})
EXEMPT_FOLDERS = ("changelog.d/", ".clerk/state/", "tests/")
# Each of these must link to the site, so that a search that finds nothing fails.
MUST_LINK = (
    "README.md",
    "pyproject.toml",
    "src/clerk_of_works/config.py",
    "src/clerk_of_works/templates/config.toml",
)


def tracked_files() -> dict[str, str]:
    """Every file git tracks, by its path with `/` on every system."""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE")}
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, env=env, check=True, capture_output=True
    ).stdout.decode("utf-8")
    return {
        name: (ROOT / name).read_bytes().decode("utf-8", errors="replace")
        for name in listed.split("\0")
        if name and (ROOT / name).is_file()
    }


def site_url() -> str:
    settings = tomllib.loads((ROOT / "zensical.toml").read_text(encoding="utf-8"))
    return settings["project"]["site_url"]


def links(files: dict[str, str]) -> Iterator[tuple[str, int, str]]:
    """Each github.io link outside the exempt files: file, line and link."""
    for path, text in files.items():
        if path in EXEMPT_FILES or path.startswith(EXEMPT_FOLDERS):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            for match in LINK.finditer(line):
                # Punctuation at the end belongs to the sentence, not the link.
                yield path, number, match.group().rstrip(".,;:!?*")


def anchors(page: str) -> set[str]:
    """The anchor of each heading of a page, leaving out front matter and fenced code."""
    lines = page.splitlines()
    if lines[:1] == ["---"] and "---" in lines[1:]:
        lines = lines[lines.index("---", 1) + 1 :]
    found: set[str] = set()
    fence = ""
    for line in lines:
        marker = FENCE.match(line)
        if fence:
            # Only a bare marker of the same kind, at least as long, closes a fence.
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
        elif marker:
            fence = marker[1]
        elif heading := HEADING.match(line):
            text = re.sub(r"[^\w\s-]", "", heading[1].lower()).strip()
            found.add(re.sub(r"[\s-]+", "-", text))
    return found


def wrong(link: str, site: str, files: dict[str, str]) -> str | None:
    """Why the link does not lead to a page of the site, or None if it does."""
    if not link.startswith(site):
        return f"does not start with site_url {site}"
    address, _, fragment = link.removeprefix(site).partition("#")
    address = address.partition("?")[0].removesuffix("/")
    # The site serves `how-to/index.md` as `how-to/`, never as `how-to/index/`.
    parts = address.split("/") if address else []
    if any(part in ("", ".", "..", "index") for part in parts):
        return "no such page"
    names = [f"docs/{address}.md", f"docs/{address}/index.md"] if address else ["docs/index.md"]
    # Looked up among tracked names, so capitals count even on Windows and macOS.
    page = next((name for name in names if name in files), None)
    if page is None:
        return f"no such page: {' or '.join(names)}"
    if fragment and fragment not in anchors(files[page]):
        return f"no heading for #{fragment} in {page}"
    return None


def problems(site: str, files: dict[str, str]) -> list[str]:
    return [
        f"{path}:{number}: {link}: {why}"
        for path, number, link in links(files)
        if (why := wrong(link, site, files))
    ]


class PublishedLinksTests(unittest.TestCase):
    def test_every_link_leads_to_a_page(self):
        self.assertEqual(problems(site_url(), tracked_files()), [])

    def test_the_files_that_send_people_to_the_site_have_a_link(self):
        linking = {path for path, _, _ in links(tracked_files())}
        self.assertEqual([path for path in MUST_LINK if path not in linking], [])


SITE = "https://org.github.io/project/"
GUIDE = """---
# front matter, not a heading
title: Guide
---
# Talk to your agent, not the `terminal` - ever
## Closed ##

````md
```
## Inside a fence
````

    ~~~
    ## Inside a tilde fence
    ~~~
"""
DOCS = {"docs/index.md": "# Home\n", "docs/how-to/index.md": "", "docs/how-to/Guide.md": GUIDE}


class LinkRuleTests(unittest.TestCase):
    def found(self, path: str, text: str, site: str = SITE) -> list[str]:
        return problems(site, DOCS | {path: text})

    def test_links_to_pages_and_headings_pass(self):
        text = (
            f"[home]({SITE}) {SITE}how-to/ **{SITE}how-to/Guide/**\n"
            f"See {SITE}how-to/Guide/#talk-to-your-agent-not-the-terminal-ever.\n"
            f"<{SITE}how-to/Guide?x=1#closed>, `{SITE}#home`\n"
        )
        self.assertEqual(self.found("README.md", text), [])

    def test_a_page_that_does_not_exist_is_reported_with_its_line(self):
        self.assertEqual(
            self.found("src/cli.py", f'x = 1\ny = "{SITE}how-to/guide/"\n'),
            [
                f"src/cli.py:2: {SITE}how-to/guide/: no such page: "
                "docs/how-to/guide.md or docs/how-to/guide/index.md"
            ],
        )

    def test_addresses_the_site_does_not_serve_are_reported(self):
        for address in ("how-to/index/", "how-to/../", "how-to//Guide/", "index"):
            with self.subTest(address):
                self.assertEqual(
                    self.found("a.md", SITE + address),
                    [f"a.md:1: {SITE}{address}: no such page"],
                )

    def test_a_heading_that_does_not_exist_is_reported(self):
        for anchor in ("nothing", "front-matter-not-a-heading", "inside-a-fence",
                       "inside-a-tilde-fence", "Closed"):  # fmt: skip
            with self.subTest(anchor):
                link = f"{SITE}how-to/Guide/#{anchor}"
                self.assertEqual(
                    self.found("a.md", link),
                    [f"a.md:1: {link}: no heading for #{anchor} in docs/how-to/Guide.md"],
                )

    def test_another_address_is_reported_in_any_file(self):
        old = "https://someone.GitHub.io/project/how-to/"
        for path in ("README.md", "CONTRIBUTING.md", "src/clerk_of_works/cli.py"):
            with self.subTest(path):
                self.assertEqual(
                    self.found(path, old),
                    [f"{path}:1: {old}: does not start with site_url {SITE}"],
                )

    def test_the_old_address_without_tls_is_reported_too(self):
        old = "http://someone.github.io/project/"
        self.assertEqual(
            self.found("a.md", old), [f"a.md:1: {old}: does not start with site_url {SITE}"]
        )

    def test_a_moved_site_url_is_reported(self):
        moved = "https://new.github.io/project/"
        self.assertEqual(
            self.found("a.md", SITE, moved),
            [f"a.md:1: {SITE}: does not start with site_url {moved}"],
        )

    def test_history_tests_and_link_settings_are_left_alone(self):
        old = "https://someone.github.io/project/"
        for path in ("CHANGELOG.md", "changelog.d/1.fixed.md", ".clerk/state/1/notes.md",
                     "tests/test_x.py", "lychee.toml", "zensical.toml"):  # fmt: skip
            with self.subTest(path):
                self.assertEqual(self.found(path, old), [])


if __name__ == "__main__":
    unittest.main()
