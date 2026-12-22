"""Files git cannot show as text must still reach the secret scan."""

from __future__ import annotations

import unittest
from unittest import mock

from clerk_of_works import checks, git
from clerk_of_works.config import load
from tests.helpers import FAKE_AWS_KEY, TempRepo

KEY_LINE = f'KEY = "{FAKE_AWS_KEY}"\n'.encode()
BINARY = KEY_LINE + b"\0\n"
LATIN_1 = "# caf\xe9\n".encode("latin-1") + KEY_LINE
UTF_16 = KEY_LINE.decode().encode("utf-16")
# A guessed secret (a key name and a random value), which only the full scan finds.
PASSWORD_LINE = ("pass" + 'word = "' + "Zq8vL2mN" + '9xR4tY7w"\n').encode()
SOURCE_WITH_NUL = PASSWORD_LINE + b"# stray \0 byte\n"
PNG_HEADER = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"


def _rules(repo: TempRepo, mode: str, base: str | None = None) -> list[tuple[str, str, int]]:
    config = load(repo.root)
    findings, _ = checks.run_all(git.collect(repo.root, mode, base), config, audit=mode == "all")
    return [(f.rule, f.path, f.line) for f in findings if f.rule == "secrets"]


def _severities(repo: TempRepo, mode: str) -> list[tuple[str, str]]:
    config = load(repo.root)
    findings, _ = checks.run_all(git.collect(repo.root, mode), config, audit=mode == "all")
    return [(f.severity, f.path) for f in findings if f.rule == "secrets"]


class UnreadableFileTests(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo()
        self.addCleanup(self.repo.__exit__, None, None, None)

    def _write(self, name: str, data: bytes) -> None:
        path = self.repo.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def test_a_key_in_a_binary_file_is_caught_when_staged(self):
        self._write("data/blob.dat", BINARY)
        self.repo.git("add", "-A")
        self.assertEqual(_rules(self.repo, "staged"), [("secrets", "data/blob.dat", 1)])

    def test_a_key_in_a_utf16_file_is_caught_when_staged(self):
        self._write("deploy.ps1", UTF_16)
        self.repo.git("add", "-A")
        self.assertEqual(_rules(self.repo, "staged"), [("secrets", "deploy.ps1", 1)])

    def test_the_staged_copy_is_read_not_the_worktree_copy(self):
        self._write("data/blob.dat", BINARY)
        self.repo.git("add", "-A")
        self._write("data/blob.dat", b"clean\0\n")
        self.assertEqual(_rules(self.repo, "staged"), [("secrets", "data/blob.dat", 1)])

    def test_a_key_in_a_binary_file_is_caught_on_a_branch(self):
        self.repo.git("checkout", "-q", "-b", "work")
        self._write("data/blob.dat", BINARY)
        self.repo.git("add", "-A")
        self.repo.git("commit", "-q", "-m", "add data")
        self.assertEqual(_rules(self.repo, "base", "main"), [("secrets", "data/blob.dat", 1)])

    def test_untracked_binary_and_latin_1_files_are_caught_in_the_worktree(self):
        self._write("data/blob.dat", BINARY)
        self._write("src/cafe.py", LATIN_1)
        self.assertEqual(
            _rules(self.repo, "worktree"),
            [("secrets", "data/blob.dat", 1), ("secrets", "src/cafe.py", 2)],
        )

    def test_committed_binary_and_latin_1_files_are_caught_by_an_audit(self):
        self._write("data/blob.dat", BINARY)
        self._write("src/cafe.py", LATIN_1)
        self.repo.git("add", "-A")
        self.repo.git("commit", "-q", "-m", "add")
        self.assertEqual(
            _rules(self.repo, "all"),
            [("secrets", "data/blob.dat", 1), ("secrets", "src/cafe.py", 2)],
        )

    def test_a_modified_tracked_binary_file_is_caught_in_the_worktree(self):
        self._write("data/blob.dat", b"clean\0\n")
        self.repo.git("add", "-A")
        self.repo.git("commit", "-q", "-m", "add")
        self._write("data/blob.dat", BINARY)
        self.assertEqual(_rules(self.repo, "worktree"), [("secrets", "data/blob.dat", 1)])

    def test_a_clean_binary_file_and_a_deleted_one_stay_quiet(self):
        self._write("img/logo.png", PNG_HEADER + bytes(range(256)) * 20)
        self._write("data/old.dat", BINARY)
        self.repo.git("add", "-A")
        self.repo.git("commit", "-q", "-m", "add")
        (self.repo.root / "data/old.dat").unlink()
        self._write("img/logo.png", PNG_HEADER + bytes(range(255, -1, -1)) * 20)
        self.repo.git("add", "-A")
        self.assertEqual(_rules(self.repo, "staged"), [])

    def test_a_password_in_a_source_file_with_a_stray_nul_is_caught_in_every_mode(self):
        self._write("src/c.py", SOURCE_WITH_NUL)
        self.assertEqual(_rules(self.repo, "worktree"), [("secrets", "src/c.py", 1)])
        self.repo.git("add", "-A")
        self.assertEqual(_rules(self.repo, "staged"), [("secrets", "src/c.py", 1)])
        self.repo.git("commit", "-q", "-m", "add")
        self.assertEqual(_rules(self.repo, "all"), [("secrets", "src/c.py", 1)])

    def test_a_password_in_a_utf16_file_is_caught(self):
        self._write("deploy.ps1", PASSWORD_LINE.decode().encode("utf-16"))
        self.repo.git("add", "-A")
        self.assertEqual(_rules(self.repo, "staged"), [("secrets", "deploy.ps1", 1)])

    def test_key_names_are_not_guessed_at_in_real_binary_data(self):
        noise = bytes(range(256)) * 40
        self._write("data/blob.bin", noise + b"\n" + PASSWORD_LINE + noise)
        self.repo.git("add", "-A")
        self.assertEqual(_rules(self.repo, "staged"), [])

    def test_a_file_past_the_scan_limit_is_reported_not_passed(self):
        with mock.patch.object(git, "RAW_LIMIT", 64):
            # Control bytes throughout: data that only has a NUL is read as text (#206).
            self._write("data/big.dat", b"\0" + b"\1x" * 100 + b"\n" + KEY_LINE)
            self._write("data/small.dat", b"\0" + b"\1x" * 10)
            self.repo.git("add", "-A")
            findings, _ = checks.run_all(
                git.collect(self.repo.root, "staged"), load(self.repo.root)
            )
        self.assertEqual(
            [f.render() for f in findings],
            [
                "data/big.dat [warn] secrets: only the first 64 bytes of this binary file were "
                "scanned for secrets | fix: check the rest by hand; if the file is safe, a person "
                "can list it in [paths] secrets_allow",
                *(
                    f"data/{name}.dat [warn] unknown-binary: the clerk cannot read this file as "
                    "text or match it to a known binary format that suits its name, so it was not "
                    "checked, apart from the secret scan | fix: save it as UTF-8 text without the "
                    "control bytes; or a person accepts this finding, or marks the path `binary` "
                    "in .gitattributes on the main branch"
                    for name in ("big", "small")
                ),
            ],
        )

    def test_a_large_file_is_also_reported_in_worktree_and_audit_modes(self):
        with mock.patch.object(git, "RAW_LIMIT", 64):
            self._write("data/big.dat", b"\0\xff" + b"x" * 200)
            self.assertEqual(_severities(self.repo, "worktree"), [("warn", "data/big.dat")])
            self.repo.git("add", "-A")
            self.repo.git("commit", "-q", "-m", "add")
            self.assertEqual(_severities(self.repo, "all"), [("warn", "data/big.dat")])

    def test_a_modified_tracked_file_past_the_limit_is_reported_in_the_worktree(self):
        self._write("data/big.dat", b"\0\xff")
        self.repo.git("add", "-A")
        self.repo.git("commit", "-q", "-m", "add")
        with mock.patch.object(git, "RAW_LIMIT", 64):
            self._write("data/big.dat", b"\0\xff" + b"x" * 63)  # one byte over
            self.assertEqual(_severities(self.repo, "worktree"), [("warn", "data/big.dat")])
            self._write("data/big.dat", b"\0\xff" + b"x" * 62)  # exactly at the limit
            self.assertEqual(_severities(self.repo, "worktree"), [])

    def test_a_web_token_in_real_binary_data_is_caught(self):
        token = ".".join(
            ("eyJ" + "hbGciOiJIUzI1NiJ9", "eyJ" + "zdWIiOiIxMjM0NTY3ODkwIn0", "c2lnbmF0dXJlMTIz")
        )
        self._write("data/blob.bin", bytes(range(256)) * 4 + b"\n" + token.encode() + b"\n")
        self.repo.git("add", "-A")
        # Line 6, because the noise itself holds four line feeds.
        self.assertEqual(_rules(self.repo, "staged"), [("secrets", "data/blob.bin", 6)])

    def test_a_utf16_marker_on_plain_text_does_not_hide_a_key(self):
        # Second review: the marker made every byte be read as UTF-16, so ASCII became noise.
        for marker in (b"\xff\xfe", b"\xfe\xff", b"\xff\xfe\x00\x00"):
            with self.subTest(marker):
                self._write("data/marked.bin", marker + b"\x00\x0a" + b"key=" + KEY_LINE[7:])
                self.assertEqual(_rules(self.repo, "worktree"), [("secrets", "data/marked.bin", 2)])
                self.repo.git("add", "-A")
                self.assertEqual(_rules(self.repo, "staged"), [("secrets", "data/marked.bin", 2)])
                self.repo.git("commit", "-q", "-m", "add")
                self.assertEqual(_rules(self.repo, "all"), [("secrets", "data/marked.bin", 2)])

    def test_real_utf16_text_is_reported_once_though_it_is_read_twice(self):
        text = "# naïve café\n" + KEY_LINE.decode() + PASSWORD_LINE.decode()
        self._write("deploy.ps1", text.encode("utf-16"))
        self.repo.git("add", "-A")
        self.assertEqual(
            _rules(self.repo, "staged"),
            [("secrets", "deploy.ps1", 2), ("secrets", "deploy.ps1", 3)],
        )

    def test_only_the_secret_scan_sees_a_binary_file(self):
        self._write("data/blob.dat", b"\1\2\3" + BINARY)  # not text but for a NUL (#206)
        self.repo.git("add", "-A")
        (change,) = git.collect(self.repo.root, "staged")
        self.assertTrue(change.binary)
        self.assertEqual(change.added, [])
        self.assertEqual([n for n, _ in change.raw], [1])

    def test_the_value_is_never_in_the_finding(self):
        self._write("data/blob.dat", BINARY)
        self.repo.git("add", "-A")
        findings, _ = checks.run_all(git.collect(self.repo.root, "staged"), load(self.repo.root))
        self.assertNotIn(FAKE_AWS_KEY, " ".join(f.render() for f in findings))


if __name__ == "__main__":
    unittest.main()
