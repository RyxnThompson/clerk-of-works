"""A NUL byte must not hide a text file's lines from the checks (issue #206).

Git calls a file binary when a NUL byte is in its first 8000 bytes. A file that still
reads as text is diffed again as text and reported; real binary data stays binary.
"""

from __future__ import annotations

import contextlib
import io
import itertools
import os
import unittest
import zlib
from unittest import mock

from clerk_of_works import checks, cli, git
from clerk_of_works.config import load
from tests.helpers import FAKE_AWS_KEY, TempRepo

PAY = b"// \0\nfunction pay(amount) {\n  console.log(amount);\n  return amount;\n}\n"
SHELL = b"# \0\n" + b"".join(b"echo %d\n" % i for i in range(900))
PNG = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR\0\0\0\x01\0\0\0\x01\x08\x02\0\0\0\x90wS\xde"
ZIP = b"PK\x03\x04\x14\0\0\0\x08\0" + zlib.compress(b"console.log(1)\n" * 40) + b"PK\x05\x06\0\0"
MESSAGE = (
    "git treats this file as binary because of a NUL byte, so a review shows none of "
    "its lines; they were checked as text"
)
FIX = "remove the NUL byte, or save the file as UTF-8, so its changes show in review"
MODES = ("staged", "worktree", "base", "all")
# A test beside the source file, so `untested-change` has nothing to say.
TESTED = {"app/pay.test.js": b"test('pay', () => {});\n"}


def _put(repo: TempRepo, files: dict[str, bytes], mode: str) -> None:
    """Make ``files`` the change that ``mode`` looks at."""
    for rel, data in files.items():
        (repo.root / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo.root / rel).write_bytes(data)
    if mode != "worktree":
        repo.git("add", "-A", "-f")
    if mode in ("base", "all"):
        repo.git("checkout", "-q", "-b", "feature")
        repo.git("commit", "-q", "-m", "change")


def _found(repo: TempRepo, mode: str) -> list[tuple[str, str, int]]:
    changes = git.collect(repo.root, mode, "main" if mode == "base" else None)
    findings, _ = checks.run_all(changes, load(repo.root), audit=mode == "all")
    return [(f.rule, f.path, f.line) for f in findings]


class NulByteTests(unittest.TestCase):
    def test_a_source_file_with_a_nul_is_checked_and_reported_in_every_mode(self):
        expected = [("binary-text", "app/pay.js", 1), ("debug-statements", "app/pay.js", 3)]
        for mode in MODES:
            with self.subTest(mode), TempRepo() as repo:
                _put(repo, {"app/pay.js": PAY, **TESTED}, mode)
                self.assertEqual(_found(repo, mode), expected)

    def test_a_long_shell_script_with_a_nul_counts_towards_change_size(self):
        for mode in MODES[:3]:
            with self.subTest(mode), TempRepo() as repo:
                _put(repo, {"run.sh": SHELL}, mode)
                self.assertEqual(
                    _found(repo, mode), [("change-size", "", 0), ("binary-text", "run.sh", 1)]
                )

    def test_the_report_says_what_happened_and_how_to_fix_it(self):
        with TempRepo() as repo:
            _put(repo, {"notes/list.csv": b"id,name\n1,example\0\n"}, "staged")
            findings, _ = checks.run_all(git.collect(repo.root, "staged"), load(repo.root))
            self.assertEqual(
                [f.render() for f in findings],
                [f"notes/list.csv:2 [warn] binary-text: {MESSAGE} | fix: {FIX}"],
            )

    def test_ci_reads_and_reports_the_file_and_fails_when_warnings_fail(self):
        out = io.StringIO()
        with TempRepo() as repo:
            repo.stage(".clerk/config.toml", '[checks]\nci_fail_on = "warn"\n')
            repo.git("commit", "-q", "-m", "strict")
            _put(repo, {"app/pay.js": PAY, **TESTED}, "base")
            with mock.patch.dict(os.environ, {"CI": "true"}), contextlib.redirect_stdout(out):
                code = cli.main(["-C", str(repo.root), "check", "--base", "main"])
        self.assertEqual(code, 1)
        self.assertIn(f"app/pay.js:1 [warn] binary-text: {MESSAGE} | fix: {FIX}", out.getvalue())
        self.assertIn("app/pay.js:3 [warn] debug-statements:", out.getvalue())

    def test_real_binary_files_stay_binary_and_quiet(self):
        """Guard: an image and an archive are not text, and are in formats the clerk knows."""
        for mode in MODES:
            with self.subTest(mode), TempRepo() as repo:
                _put(repo, {"logo.png": PNG, "dist/bundle.zip": ZIP}, mode)
                self.assertEqual(_found(repo, mode), [])
                if mode != "all":
                    changes = git.collect(repo.root, mode, "main" if mode == "base" else None)
                    self.assertEqual([(c.binary, c.added) for c in changes], [(True, [])] * 2)

    def test_an_archive_named_like_source_stays_binary_and_is_reported(self):
        for mode in MODES:
            with self.subTest(mode), TempRepo() as repo:
                _put(repo, {"dist/bundle.js": ZIP}, mode)
                expected = [] if mode == "all" else [("unknown-binary", "dist/bundle.js", 0)]
                self.assertEqual(_found(repo, mode), expected)

    def test_binary_data_that_is_valid_utf8_is_reported_as_unknown_when_not_read(self):
        """A new file in the working folder is read as text, and --all is an audit."""
        for mode in MODES:
            with self.subTest(mode), TempRepo() as repo:
                _put(repo, {"disk.img": b"\0" * 4096 + b"\1\2\3" * 10}, mode)
                quiet = mode in ("worktree", "all")
                expected = [] if quiet else [("unknown-binary", "disk.img", 0)]
                self.assertEqual(_found(repo, mode), expected)

    def test_a_key_on_an_unchanged_line_of_a_file_with_a_nul_is_still_caught(self):
        key = f'KEY = "{FAKE_AWS_KEY}"\n'.encode()
        for mode in MODES[:3]:
            with self.subTest(mode), TempRepo() as repo:
                _put(repo, {"run.sh": b"# \0\n" + key + b"echo one\n"}, "staged")
                repo.git("commit", "-q", "-m", "base")
                _put(repo, {"run.sh": b"# \0\n" + key + b"echo two\n"}, mode)
                self.assertEqual(
                    _found(repo, mode), [("secrets", "run.sh", 2), ("binary-text", "run.sh", 3)]
                )

    def test_a_nul_inside_a_line_is_dropped_from_what_the_checks_read(self):
        with TempRepo() as repo:
            _put(repo, {"app/pay.js": b"let a = 1;\ncon\0sole.log(a);\n"}, "staged")
            (change,) = git.collect(repo.root, "staged")
            self.assertEqual(change.added, [(1, "let a = 1;"), (2, "console.log(a);")])
            self.assertEqual((change.binary, change.nul), (False, 2))

    def test_only_the_changed_lines_of_a_file_that_already_had_a_nul_are_read(self):
        with TempRepo() as repo:
            _put(repo, {"run.sh": b"# \0\necho one\n"}, "all")
            _put(repo, {"run.sh": b"# \0\necho one\necho two\n"}, "worktree")
            (change,) = git.collect(repo.root, "worktree")
            self.assertEqual((change.added, change.nul), ([(3, "echo two")], 3))

    def test_utf16_text_is_read_and_reported(self):
        plain = "function pay(a) {\n  console.log(a);\n}\n"
        texts = (plain.encode("utf-16-le"), plain.encode("utf-16"))  # without and with a mark
        for mode, text in itertools.product(MODES[:3], texts):
            with self.subTest(mode=mode, marked=len(text) % 4), TempRepo() as repo:
                _put(repo, {"app/pay.js": text, **TESTED}, mode)
                self.assertEqual(
                    _found(repo, mode),
                    [("binary-text", "app/pay.js", 1), ("debug-statements", "app/pay.js", 2)],
                )

    def test_a_nul_after_the_part_git_sniffs_is_not_reported(self):
        """Guard: git already shows such a file as text, so nothing was hidden."""
        late = (b"// " + b"x" * 90 + b"\n") * 90 + b"// \0\nconsole.log(1);\n"
        for mode in MODES:
            with self.subTest(mode), TempRepo() as repo:
                _put(repo, {"app/pay.js": late, **TESTED}, mode)
                self.assertEqual(_found(repo, mode), [("debug-statements", "app/pay.js", 92)])

    def test_a_deleted_file_with_a_nul_is_left_alone(self):
        """Guard: removed lines of such a file are issue #209."""
        with TempRepo() as repo:
            _put(repo, {"run.sh": SHELL}, "all")
            repo.git("rm", "-q", "run.sh")
            (change,) = git.collect(repo.root, "staged")
            self.assertEqual((change.deleted, change.binary, change.removed), (True, True, []))

    def test_a_base_attribute_still_keeps_a_file_with_a_nul_hidden(self):
        """Guard: attributes committed on the base are the project's policy (#204)."""
        with TempRepo() as repo:
            repo.stage(".gitattributes", "vendor/** binary\n")
            repo.git("commit", "-q", "-m", "policy")
            _put(repo, {"vendor/lib.js": PAY}, "base")
            self.assertEqual(_found(repo, "base"), [])


if __name__ == "__main__":
    unittest.main()
