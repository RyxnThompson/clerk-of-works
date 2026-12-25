"""Which changed files `clerk scan` says were not read, judged without the scanner (#400)."""

import importlib.util
import json
import os
import unittest
from pathlib import Path

from clerk_of_works import unread
from clerk_of_works.git import Entry, FileChange
from tests.helpers import TempRepo

FLAW = b"x = eval(input())\n"
PYTHON = b"#!/usr/bin/env python3\n"
ORDINARY, LINK, SUBMODULE = "100644", "120000", "160000"


def _change(path: str, mode: str = ORDINARY, version: str = "a" * 40) -> FileChange:
    return FileChange(path, entry=Entry("A", path, "000000", mode, "0" * 40, version))


class TableTests(unittest.TestCase):
    def test_the_names_are_those_of_the_installed_scanner(self):
        spec = importlib.util.find_spec("semgrep")
        if spec is None:
            self.skipTest("Semgrep is not installed")
        table = Path(spec.origin).parent / "semgrep_interfaces" / "lang.json"
        endings, programs = set(), set()
        for language in json.loads(table.read_text(encoding="utf-8")):
            endings |= set(language["exts"])
            programs |= set(language.get("shebangs") or [])
        self.assertEqual(set(unread.ENDINGS), endings - {"", ".ipynb"})
        self.assertEqual(unread.PROGRAMS, programs)


class NatureTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(TempRepo(init_git=False)).root

    def _said(self, path: str, data: bytes | None, mode: str = ORDINARY, runs: bool = False):
        """The level and the words for a file with this content, or None."""
        if data is not None:
            (self.root / path).write_bytes(data)
            (self.root / path).chmod(0o755 if runs else 0o644)
        found = unread.by_nature(self.root, _change(path, mode), data)
        return found and (found.severity, found.message)

    def _assert_level(self, level: str | None, *cases: tuple) -> None:
        for path, data, *more in cases:
            with self.subTest(path=path, data=data):
                said = self._said(path, data, *more)
                self.assertEqual(said and said[0], level, said)

    def test_a_link_a_submodule_and_a_missing_file(self):
        self._assert_level("notice", ("a.py", None, LINK), ("sub", None, SUBMODULE))
        self._assert_level("warn", ("a.py", None), ("notes.md", None))

    def test_a_name_the_scanner_knows_in_another_form(self):
        cases = [("a.pyw", FLAW), ("A.PY", FLAW), ("b.Js", b"b\n"), ("DOCKERFILE", b"FROM a\n")]
        self._assert_level("warn", *cases)
        self._assert_level(None, ("a.py", FLAW), ("a.C", b"c\n"), ("x.Dockerfile", b"FROM a\n"))

    @unittest.skipIf(os.name == "nt", "Windows has no executable files of this kind")
    def test_a_script_goes_by_its_first_line_and_its_mode(self):
        for start in (
            PYTHON,
            b"#!/usr/bin/python\n",
            b"#! /usr/bin/env python3\n",
            b"#!/usr/bin/env -S python3 -u\n",
            b"#!/bin/sh -e\n",
            b"#!/bin/zsh\n",
            b"#!/usr/bin/env -S A=1 python3\n",
        ):
            for path in ("tool", "x.wsgi", "x.txt"):
                self._assert_level("warn", (path, start + FLAW))
                self._assert_level(None, (path, start + FLAW, ORDINARY, True))
        for start in (
            b"#!/usr/bin/env python3.12\n",
            b"#!/usr/bin/python3\t-u\n",
            b"#!/usr/bin/env\n",
            b"#!\n",
        ):
            self._assert_level("notice", ("tool", start + FLAW, ORDINARY, True))
        accent = b"# caf\xe9\n"
        self._assert_level("warn", ("tool", PYTHON + b"x = 1\n" * 2000 + accent, ORDINARY, True))
        self._assert_level(None, ("a.py", b"# coding: latin-1\n" + accent))

    def test_text_the_scanner_reads_as_other_text(self):
        for codec in ("utf-16", "utf-16-le", "utf-16-be", "utf-32", "utf-32-le", "utf-32-be"):
            self._assert_level("warn", ("a.js", "let a = 1;\n".encode(codec)))
        self._assert_level("warn", ("a.js", b"// c\reval(a)\n"), ("a.py", b"# c\r\r\nx = 1\n"))
        self._assert_level(None, ("a.js", b"a\r\nb\r\n"), ("a.py", b"x = '\0'\n"))

    def test_a_python_coding_line(self):
        for name in ("utf-7", "UTF_7", "unicode_escape", "utf-16", "no-such-codec", "rot13"):
            line = f"# coding: {name}\n".encode()
            text = line + b"x = '\\x41'  # +AGE-\n"
            for data in (text, b"# first\n" + text, b"\r\n" + text, PYTHON + text):
                self._assert_level("warn", ("a.py", data))
            self._assert_level(None, ("a.js", text), ("a.py", b"x = 1\n" + text))
        # Its last byte is a backslash to the scanner, and half a letter to Python.
        self._assert_level("warn", ("a.py", b"# coding: shift_jis\nx = '\x83\x5c'\n"))
        for name in ("utf-8", "utf8", "UTF-8-unix", "latin-1", "latin-1-dos", "cp1252", "ascii"):
            text = f"# -*- coding: {name} -*-\nx = 'caf\\xe9'\n".encode()
            self._assert_level(None, ("a.py", text), ("a.py", PYTHON + text))

    def test_a_kind_with_no_language_is_a_notice(self):
        cases = [("a.sql", b"a\n"), ("RUN", FLAW), ("n.ipynb", b"{}\n"), ("m.bin", b"\1\r\0\2" * 9)]
        self._assert_level("notice", *cases, ("Makefile", b"a:\n"), (".bashrc", b"a\n"))

    def test_what_holds_no_code_is_not_named(self):
        cases = [("CODEOWNERS", b"* a\n"), (".gitignore", b"a\n"), ("X.JSON", b"{}\n")]
        self._assert_level(None, *cases, ("empty.sql", b""), ("a.png", b"\x89PNG\r\n\x1a\n\0"))

    def test_each_warning_says_how_to_cure_it(self):
        accept = ", or a person accepts this version of the file with `clerk accept`"
        for path, data, cure in (
            ("a.pyw", FLAW, "rename it to .py"),
            ("A.PY", FLAW, "rename it"),
            ("tool", PYTHON, "make it executable, or give it its language's ending"),
            ("a.py", b"\xff\xfea\0", "save it as UTF-8 with ordinary line ends"),
            ("b.py", None, "scan a clean checkout, or rename it if its name is not UTF-8"),
        ):
            with self.subTest(path):
                self._said(path, data)
                found = unread.by_nature(self.root, _change(path), data)
                self.assertEqual(found.fix, cure + accept)

    def test_an_id_only_where_there_is_a_version_to_accept(self):
        first = unread.finding(_change("a.py"), "why", "cure").fingerprint
        self.assertRegex(first, "^[0-9a-f]{10}$")
        others = (_change("b.py"), _change("a.py", version="b" * 40))
        for other in others:
            self.assertNotEqual(unread.finding(other, "why", "cure").fingerprint, first)
        self.assertEqual(unread.finding(_change("a.py"), "why").fingerprint, "")
        for change in (_change("a.py", version=""), FileChange("a.py")):
            self.assertEqual(unread.finding(change, "why", "cure").fingerprint, "")


if __name__ == "__main__":
    unittest.main()
