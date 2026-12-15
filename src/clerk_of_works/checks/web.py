"""Checks for web accessibility, consent and transport security.

Off by default; standards packs turn them on (see src/clerk_of_works/packs/). They
read only added lines, so existing pages never block a change. Each check is
a narrow pattern that is right when it fires; full accessibility testing
still needs automated tools such as axe plus manual testing.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from clerk_of_works.checks.quality import CODE_SUFFIXES
from clerk_of_works.config import Config
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange

MARKUP_SUFFIXES = (
    ".html", ".htm", ".jsx", ".tsx", ".vue", ".svelte", ".njk", ".erb", ".hbs",
    ".liquid", ".cshtml", ".razor", ".php", ".twig", ".astro", ".jinja", ".j2",
)  # fmt: skip
_IMG = re.compile(r"<img\b[^>]*>", re.I)
_ALT = re.compile(r"(\s|^)(:|v-bind:|\[)?alt\]?\s*=|\salt[\s/>]", re.I)
_HTML = re.compile(r"<html\b[^>]*>", re.I)
_LANG = re.compile(r"\s(:|\[)?lang\]?\s*=", re.I)
_TABINDEX = re.compile(r"tab[iI]ndex\s*=\s*[\"'{]?\s*\{?\s*([1-9]\d*)")
_TRACKING = re.compile(
    r"(googletagmanager\.com|google-analytics\.com|\bgtag\s*\(|hotjar\.com|clarity\.ms"
    r"|connect\.facebook\.net|snap\.licdn\.com|analytics\.tiktok\.com)",
    re.I,
)
_HTTP = re.compile(r"http://([A-Za-z0-9.-]+)")
_HTTP_OK = re.compile(
    r"^(localhost|127\.|0\.0\.0\.0|\[::1\]|[\w.-]*\.(local|localhost|test|internal|example)$"
    r"|(www\.)?example\.(com|org|net)$|(www\.)?w3\.org$|schemas\.|purl\.org$|json-schema\.org$"
    r"|(www\.)?apache\.org$|opensource\.org$|xmlns)",
    re.I,
)
_COMMENT = re.compile(r"^\s*(#|//|/?\*|<!--|--)")
_TEXT_SUFFIXES = CODE_SUFFIXES + MARKUP_SUFFIXES + (".json", ".yaml", ".yml", ".toml", ".env")


def _lines(changes: list[FileChange], suffixes: tuple[str, ...]) -> Iterator[tuple[str, int, str]]:
    for change in changes:
        if change.deleted or not change.path.lower().endswith(suffixes):
            continue
        for number, text in change.added:
            yield change.path, number, text


def _finding(config: Config, rule: str, path: str, line: int, message: str, fix: str) -> Finding:
    return Finding(rule, config.severity(rule), message, path, line, fix)


def img_alt(changes: list[FileChange], config: Config) -> list[Finding]:
    return [
        _finding(
            config, "a11y-img-alt", path, number,
            "image without alt text (WCAG 2.2, 1.1.1)",
            'describe the image in alt="...", or use alt="" if it is decorative',
        )
        for path, number, text in _lines(changes, MARKUP_SUFFIXES)
        for tag in _IMG.findall(text)
        if not _ALT.search(tag)
    ]  # fmt: skip


def html_lang(changes: list[FileChange], config: Config) -> list[Finding]:
    return [
        _finding(
            config, "a11y-html-lang", path, number,
            "page without a language (WCAG 2.2, 3.1.1); screen readers mispronounce it",
            'add lang="en" (or "cy" for Welsh) to the <html> element',
        )
        for path, number, text in _lines(changes, MARKUP_SUFFIXES)
        for tag in _HTML.findall(text)
        if not _LANG.search(tag)
    ]  # fmt: skip


def positive_tabindex(changes: list[FileChange], config: Config) -> list[Finding]:
    return [
        _finding(
            config, "a11y-positive-tabindex", path, number,
            "positive tabindex changes the focus order (WCAG 2.2, 2.4.3)",
            "use the page order, with tabindex 0 or -1 only where needed",
        )
        for path, number, text in _lines(changes, MARKUP_SUFFIXES)
        if _TABINDEX.search(text)
    ]  # fmt: skip


def tracking_consent(changes: list[FileChange], config: Config) -> list[Finding]:
    return [
        _finding(
            config, "tracking-consent", path, number,
            "loads analytics or tracking, which needs the user's consent first (PECR, UK GDPR)",
            "load it only after the user accepts analytics cookies, as in the GOV.UK cookie banner",
        )
        for path, number, text in _lines(changes, CODE_SUFFIXES + MARKUP_SUFFIXES)
        if _TRACKING.search(text) and not _COMMENT.match(text)
    ]  # fmt: skip


def insecure_http(changes: list[FileChange], config: Config) -> list[Finding]:
    findings = []
    for path, number, text in _lines(changes, _TEXT_SUFFIXES):
        if _COMMENT.match(text):
            continue
        hosts = [h for h in _HTTP.findall(text) if not _HTTP_OK.match(h)]
        if hosts:
            findings.append(
                _finding(
                    config, "insecure-http", path, number,
                    f"unencrypted http:// link to {hosts[0]}",
                    "use https://; data in transit must be encrypted",
                )
            )  # fmt: skip
    return findings
