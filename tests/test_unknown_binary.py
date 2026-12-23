"""A changed file the clerk cannot read as text, in no format it knows, is reported (#287)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import unittest
from unittest import mock

from clerk_of_works import accept, checks, cli, git
from clerk_of_works.checks.quality import CODE_SUFFIXES
from clerk_of_works.checks.web import MARKUP_SUFFIXES
from clerk_of_works.config import load
from tests.helpers import FAKE_AWS_KEY, TempRepo

MODES = ("staged", "worktree", "base")
HIDDEN = b"// \0\1\2\3\4\ndebugger;\n"  # over 1% control characters, and it still runs
KEY = f'KEY = "{FAKE_AWS_KEY}"\n'.encode()
NOISE = bytes(range(256)) * 4  # not UTF-8, with a NUL byte: no reading of it is text
RULE = "unknown-binary"
MESSAGE = (
    "the clerk cannot read this file as text or match it to a known binary format that "
    "suits its name, so it was not checked, apart from the secret scan"
)
FIX = (
    "save it as UTF-8 text without the control bytes; or a person accepts this finding, or "
    "marks the path `binary` in .gitattributes on the main branch"
)
MIDDLE = b"\0" * 60
KNOWN = {
    "a.png": b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR",
    "a.jpg": b"\xff\xd8\xff\xe0\0\x10JFIF\0",
    "a.gif": b"GIF89a\1\0\1\0",
    "a.bmp": b"BM\x46\0\0\0\0\0\0\0\x36\0\0\0",
    "a.ico": b"\0\0\1\0\1\0\x10\x10\0\0\1\0",
    "a.icns": b"icns\0\0\1\0",
    "a.tiff": b"II*\0\x08\0\0\0",
    "a.webp": b"RIFF\x24\0\0\0WEBPVP8 ",
    "a.avif": b"\0\0\0\x20ftypavif",
    "a.ttf": b"\0\1\0\0\0\x0c\0\x80",
    "a.otf": b"OTTO\0\x0c\0\x80",
    "a.woff": b"wOFF\0\1\0\0",
    "a.woff2": b"wOF2\0\1\0\0",
    "a.eot": b"\x10\0\0\0\x08\0\0\0\2\0\2\0" + b"\0" * 22 + b"LP",
    "a.pdf": b"%PDF-1.7\n%\xe2\xe3\n",
    "a.zip": b"PK\x03\x04\x14\0\0\0",
    "a.gz": b"\x1f\x8b\x08\0",
    "a.bz2": b"BZh91AY&SY",
    "a.xz": b"\xfd7zXZ\0",
    "a.7z": b"7z\xbc\xaf\x27\x1c",
    "a.rar": b"Rar!\x1a\x07\1\0",
    "a.zst": b"\x28\xb5\x2f\xfd",
    "a.tar": b"dir/a.bin" + b"\0" * 248 + b"ustar\x0000",
    "tool": b"\x7fELF\2\1\1\0",
    "a.exe": b"MZ" + b"\x90\0" * 29 + b"\x80\0\0\0PE\0\0",
    "a.dylib": b"\xcf\xfa\xed\xfe\7\0\0\1",
    "a.class": b"\xca\xfe\xba\xbe\0\0\0\x41",
    "a.wasm": b"\0asm\1\0\0\0",
    "a.a": b"!<arch>\n",
    "a.sqlite": b"SQLite format 3\0",
    "a.mp3": b"ID3\4\0\0",
    "b.mp3": b"\xff\xfb\x90\x64",
    "a.ogg": b"OggS\0\2",
    "a.flac": b"fLaC\0\0\0\x22",
    "a.wav": b"RIFF\x24\0\0\0WAVEfmt ",
    "a.avi": b"RIFF\x24\0\0\0AVI LIST",
    "a.mp4": b"\0\0\0\x18ftypmp42",
    "a.webm": b"\x1aE\xdf\xa3\x9f",
}
KNOWN = {name: start + MIDDLE + NOISE for name, start in KNOWN.items()}
PNG, TAR = KNOWN["a.png"], KNOWN["a.tar"]


def _write(repo: TempRepo, files: dict[str, bytes]) -> None:
    for rel, data in files.items():
        (repo.root / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo.root / rel).write_bytes(data)


def _commit(repo: TempRepo, files: dict[str, bytes], message: str = "change") -> None:
    _write(repo, files)
    repo.git("add", "-A", "-f")
    repo.git("commit", "-q", "-m", message)


def _put(repo: TempRepo, files: dict[str, bytes], mode: str) -> None:
    """Make ``files`` the change that ``mode`` looks at."""
    if mode == "base":
        repo.git("checkout", "-q", "-b", "feature")
        _commit(repo, files)
        return
    _write(repo, files)
    if mode == "staged":
        repo.git("add", "-A", "-f")


def _run(repo: TempRepo, mode: str) -> list:
    changes = git.collect(repo.root, mode, "main" if mode == "base" else None)
    return checks.run_all(changes, load(repo.root), audit=mode == "all", branch=mode == "base")[0]


def _found(repo: TempRepo, mode: str) -> list[tuple[str, str]]:
    return [(f.rule, f.path) for f in _run(repo, mode)]


def _ci(repo: TempRepo) -> tuple[int, str]:
    out = io.StringIO()
    with mock.patch.dict(os.environ, {"CI": "true"}), contextlib.redirect_stdout(out):
        code = cli.main(["-C", str(repo.root), "check", "--base", "main"])
    return code, out.getvalue()


class ReportedTests(unittest.TestCase):
    def _each_mode(self, files: dict[str, bytes], expected: list, before: dict | None = None):
        for mode in MODES:
            with self.subTest(mode, files=list(files)), TempRepo() as repo:
                if before:
                    _commit(repo, before)
                _put(repo, files, mode)
                self.assertEqual(_found(repo, mode), expected)

    def test_a_new_source_file_hidden_by_control_bytes(self):
        for mode in MODES:
            with self.subTest(mode), TempRepo() as repo:
                _put(repo, {"web/pay.js": HIDDEN}, mode)
                # A new file in the working folder that is valid UTF-8 is read as text.
                rule = "debug-statements" if mode == "worktree" else RULE
                self.assertIn((rule, "web/pay.js"), _found(repo, mode))
                self.assertEqual(sum(f.rule == RULE for f in _run(repo, mode)), mode != "worktree")

    def test_a_changed_source_file_hidden_by_control_bytes(self):
        before = {"web/pay.js": b"// pay\n"}
        self._each_mode({"web/pay.js": HIDDEN}, [(RULE, "web/pay.js")], before)

    def test_a_long_script_with_one_line_of_control_bytes(self):
        odd = b"#!/bin/sh\n# \0" + b"\1" * 120 + b"\n"
        odd += b"".join(b"echo %d\n" % i for i in range(900))
        self._each_mode({"run.sh": odd}, [(RULE, "run.sh")], {"run.sh": b"#!/bin/sh\n"})

    def test_a_key_in_such_a_file_is_still_caught(self):
        expected = [("secrets", "web/pay.js"), (RULE, "web/pay.js")]
        self._each_mode({"web/pay.js": HIDDEN + KEY}, expected, {"web/pay.js": b"// pay\n"})

    def test_an_unknown_format(self):
        self._each_mode({"data/blob.bin": NOISE}, [(RULE, "data/blob.bin")])

    def test_a_signature_is_not_trusted_under_a_name_that_looks_like_code(self):
        names = ("a.js", "A.JS", "a.py", "a.rb", "a.php", "a.sh", "a.ps1", "a.pl", "a.lua",
                 "a.html", "a.svg", "Makefile", "Dockerfile.prod")  # fmt: skip
        files = {f"d{i}/{name}": PNG for i, name in enumerate(names)}
        files["gif.mjs"] = b"GIF89a=1;//\0\1\2\3\ndebugger;\xff\n"
        self._each_mode(files, [(RULE, name) for name in sorted(files)])

    def test_a_signature_is_not_trusted_when_the_first_line_is_a_script_line(self):
        self._each_mode({"tool": b"#!/bin/sh" + TAR[9:]}, [(RULE, "tool")])

    def test_utf16_text_that_does_not_read_as_text(self):
        text = "Привет, мир\n" * 40  # the high byte of each Cyrillic letter is a control byte
        self._each_mode({"notes.txt": text.encode("utf-16")}, [(RULE, "notes.txt")])

    def test_a_file_longer_than_the_scan_limit(self):
        with mock.patch.object(git, "RAW_LIMIT", 64):
            self._each_mode({"big.dat": NOISE}, [("secrets", "big.dat"), (RULE, "big.dat")])

    def test_a_first_commit(self):
        for mode in ("staged", "worktree"):
            with self.subTest(mode), TempRepo() as repo:
                repo.git("checkout", "-q", "--orphan", "fresh")
                repo.git("rm", "-r", "-q", "-f", ".")
                _put(repo, {"blob.bin": NOISE, "a.png": PNG}, mode)
                self.assertEqual(_found(repo, mode), [(RULE, "blob.bin")])

    def test_attributes_the_change_brings_itself_do_not_quieten_it(self):
        files = {".gitattributes": b"*.bin binary\n", "blob.bin": NOISE}
        for mode in MODES:
            with self.subTest(mode), TempRepo() as repo:
                _put(repo, files, mode)
                self.assertIn((RULE, "blob.bin"), _found(repo, mode))

    def test_the_report_says_what_was_not_checked_and_the_ways_out(self):
        with TempRepo() as repo:
            _put(repo, {"blob.bin": NOISE}, "staged")
            self.assertEqual(
                [f.render() for f in _run(repo, "staged")],
                [f"blob.bin [warn] {RULE}: {MESSAGE} | fix: {FIX}"],
            )


class QuietTests(unittest.TestCase):
    def _quiet(self, files: dict[str, bytes], before: dict | None = None, rules=()) -> None:
        for mode in MODES:
            with self.subTest(mode), TempRepo() as repo:
                if before:
                    _commit(repo, before)
                _put(repo, files, mode)
                self.assertEqual(_found(repo, mode), list(rules))

    def test_every_known_format(self):
        """Guard: an ordinary project's images, fonts, archives and programs."""
        self._quiet(KNOWN)

    def test_every_known_file_is_one_git_calls_binary(self):
        """Guard: so the test above would fail if a format were missing."""
        with TempRepo() as repo:
            _put(repo, KNOWN, "staged")
            changes = git.collect(repo.root, "staged")
            self.assertEqual({c.path for c in changes if c.binary}, set(KNOWN))

    def test_a_known_format_holding_a_key_is_caught_by_the_secret_scan(self):
        """Guard: known is not safe."""
        self._quiet({"a.png": PNG + b"\n" + KEY}, rules=[("secrets", "a.png")])

    def test_a_known_format_with_a_script_at_the_end(self):
        """The known limit: a real signature under a name that does not look like code."""
        self._quiet({"a.png": PNG + b"\n#!/bin/sh\necho hello\n"})

    def test_utf16_that_reads_as_text_is_reported_as_text_only(self):
        text = "id,name\n1,example\n".encode("utf-16")
        self._quiet({"list.csv": text}, rules=[("binary-text", "list.csv")])

    def test_an_empty_file(self):
        self._quiet({"empty.bin": b""})

    def test_a_deleted_file(self):
        for mode in MODES:
            with self.subTest(mode), TempRepo() as repo:
                _commit(repo, {"blob.bin": NOISE})
                if mode == "base":
                    repo.git("checkout", "-q", "-b", "feature")
                (repo.root / "blob.bin").unlink()
                if mode != "worktree":
                    repo.git("add", "-A")
                if mode == "base":
                    repo.git("commit", "-q", "-m", "gone")
                self.assertEqual(_found(repo, mode), [])

    def test_a_path_the_base_marks_binary_new_or_changed(self):
        before = {".gitattributes": b"*.bin binary\n", "old.bin": b"\0\1"}
        self._quiet({"old.bin": NOISE, "new.bin": NOISE}, before)

    def test_a_forbidden_file_is_reported_once(self):
        self._quiet({"store.p12": NOISE}, rules=[("forbidden-files", "store.p12")])

    @unittest.skipIf(os.name == "nt", "symlinks need Developer Mode on Windows")
    def test_a_new_link_to_such_a_file_is_not_the_file(self):
        for mode in MODES[:2]:
            with self.subTest(mode), TempRepo() as repo:
                _commit(repo, {"blob.bin": NOISE})
                (repo.root / "link").symlink_to("blob.bin")
                if mode == "staged":
                    repo.git("add", "-A")
                self.assertEqual(_found(repo, mode), [])

    def test_an_audit_of_files_nobody_changed(self):
        with TempRepo() as repo:
            _commit(repo, {"blob.bin": NOISE, "web/pay.js": HIDDEN})
            self.assertNotIn(RULE, [rule for rule, _ in _found(repo, "all")])
            _, skipped = checks.check_plan(load(repo.root), audit=True)
            self.assertEqual(skipped[RULE], "not applicable in audit mode")


class OrdinaryRuleTests(unittest.TestCase):
    def test_a_project_sets_its_severity(self):
        for severity, expected in (("block", [(RULE, "block")]), ("off", [])):
            for mode in MODES:
                with self.subTest(severity, mode=mode), TempRepo() as repo:
                    config = f'[checks]\n{RULE} = "{severity}"\n'.encode()
                    _commit(repo, {".clerk/config.toml": config})
                    _put(repo, {"blob.bin": NOISE}, mode)
                    got = [(f.rule, f.severity) for f in _run(repo, mode)]
                    self.assertEqual(got, expected)

    def test_a_branch_that_turns_it_off_is_reported_and_still_judged(self):
        with TempRepo() as repo:
            config = f'[checks]\n{RULE} = "off"\n'.encode()
            _put(repo, {".clerk/config.toml": config, "blob.bin": NOISE}, "base")
            code, out = _ci(repo)
            self.assertEqual(code, 0)  # only the policy change failed it
            self.assertRegex(out, rf"\[notice\] policy-change: .*{RULE}")
            self.assertIn(f"blob.bin [warn] {RULE}: ", out)

    def test_an_accepted_finding_passes_a_strict_ci_until_the_file_changes(self):
        with TempRepo() as repo:
            _commit(repo, {".clerk/config.toml": b'[checks]\nci_fail_on = "warn"\n'})
            repo.git("checkout", "-q", "-b", "feature")
            _commit(repo, {"blob.bin": NOISE})
            self.assertEqual(_ci(repo)[0], 1)
            (found,) = _run(repo, "base")
            line = f"{accept.TRAILER}: {found.fingerprint} {RULE} blob.bin (a rare format)"
            repo.git("commit", "-q", "--allow-empty", "-m", f"accept\n\n{line}")
            code, out = _ci(repo)
            self.assertEqual(code, 0, out)
            _commit(repo, {"blob.bin": NOISE + b"more"})
            self.assertEqual(_ci(repo)[0], 1)

    def test_one_file_has_one_id_in_every_mode_and_it_covers_the_whole_file(self):
        seen = {}
        for limit, tail in ((64, b"one"), (64, b"two"), (git.RAW_LIMIT, b"one")):
            for mode in MODES:
                with TempRepo() as repo, mock.patch.object(git, "RAW_LIMIT", limit):
                    _commit(repo, {"blob.bin": b"old\0\1\2"})  # changed, not new
                    _put(repo, {"blob.bin": NOISE + tail, "new.bin": NOISE + tail}, mode)
                    for f in _run(repo, mode):
                        if f.rule == RULE:
                            seen.setdefault((f.path, tail), set()).add(f.fingerprint)
        self.assertEqual([len(ids) for ids in seen.values()], [1] * 4)
        self.assertEqual(len(set().union(*seen.values())), 4)
        self.assertTrue(all(re.fullmatch("[0-9a-f]{10}", *ids) for ids in seen.values()))

    def test_the_rule_is_in_the_json_report(self):
        with TempRepo() as repo:
            _put(repo, {"blob.bin": NOISE}, "staged")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main(["-C", str(repo.root), "check", "--staged", "--format", "json"])
            (found,) = json.loads(out.getvalue())["findings"]
            self.assertEqual((code, found["rule"], found["path"]), (0, RULE, "blob.bin"))

    def test_every_suffix_the_checks_read_looks_like_code(self):
        from clerk_of_works import formats

        for suffix in (*CODE_SUFFIXES, *MARKUP_SUFFIXES):
            with self.subTest(suffix):
                self.assertFalse(formats.known(f"src/a{suffix}", PNG))
        self.assertTrue(formats.known("src/a.png", PNG))

    def test_names_that_are_code_scripts_or_build_files(self):
        """From the review of #334: a list wider than the suffixes the checks read."""
        from clerk_of_works import formats

        suffixes = """
            php3 php4 php5 php7 php8 pht phps inc module asp aspx ascx ashx asmx asax jsp jspx
            jspf cfm cfc rhtml vbhtml tpl tmpl haml slim pug cgi fcgi tcsh es6 es jsm gs pyz pyzw
            vbe jse wsh el lisp scm rkt rmd pp cr raku gd ahk au3 nsi f90 bats nu sbt mdx styl
            csproj vbproj props targets sln xaml plist service desktop reg inf json5 jsonc
            htaccess config
        """
        names = """
            gradlew mvnw configure BUILD WORKSPACE BUCK CMakeLists.txt meson.build SConstruct
            SConscript PKGBUILD Snakefile Earthfile pre-commit pre-push commit-msg post-checkout
            .npmrc .bash_login .zshenv
        """
        code = [f"up.{suffix}" for suffix in re.findall(r"\S+", suffixes)]
        for name in (*code, *re.findall(r"\S+", names)):
            with self.subTest(name):
                self.assertFalse(formats.known(f"bin/{name}", PNG))
        for name in ("build", "model.pth", "app.jar", "lib.so.1", "up.js.png", "post-processor"):
            with self.subTest(name):  # a program, a ZIP and an image keep their formats
                self.assertTrue(formats.known(f"bin/{name}", PNG))

    def test_a_script_under_such_a_name_is_reported_on_a_branch(self):
        with TempRepo() as repo:
            gif = b"GIF89a=1;//\0\1\2\3\nconsole.log(1);\n"
            files = {"web/up.es6": gif, "cgi-bin/up.cgi": b"\x1f\x8b\x08\0\1\2\xff\necho hello\n"}
            _put(repo, files, "base")
            self.assertEqual(_found(repo, "base"), [(RULE, "cgi-bin/up.cgi"), (RULE, "web/up.es6")])


if __name__ == "__main__":
    unittest.main()
