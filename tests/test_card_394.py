"""The card for issues #394, #399 and #400 (work/394/card.md), as tests. A marked one fails
today; the marks come off in the pull request that builds it. The others pass today and stay.

Those that need the real scanner bring their own rules, use no network, and skip where Semgrep
is not installed, as on Windows in CI. `StandInTests` need no scanner and run there too."""

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from clerk_of_works import caught, cli, git, security
from clerk_of_works.config import CONFIG_PATH, load
from tests.helpers import TempRepo

until_built = unittest.expectedFailure
real = unittest.skipIf(shutil.which("semgrep") is None, "Semgrep is not installed")

# The fixed words on the card. A test reads no others.
CLEAN = "clerk: no security issues found in the changed code"
NOT_READ, NOT_FINISHED = "security-scan: not read: ", "security analysis failed"

RULES = """rules:
  - id: demo-eval
    languages: [python]
    severity: ERROR
    message: e
    patterns: [{pattern: eval(...)}, {pattern-not: 'eval("...")'}]
  - id: demo-run
    languages: [python]
    severity: ERROR
    message: r
    patterns: [{pattern: run($X)}, {pattern-not-inside: "check($X)\\n..."}]
"""
ANY_TEXT = "  - {id: any-text, languages: [generic], severity: ERROR, message: a, pattern: zq zq}\n"
WARNINGS_FAIL = '[checks]\nci_fail_on = "warn"\n'
# The whole list of names that hold no code unless they start with `#!`.
SETTINGS = (
    "toml ini cfg conf config env properties lock mod sum css scss sass less styl svg json json5 "
    "jsonc yml yaml plist service desktop inf reg xml props targets sln"
)
DOCUMENTS = "md markdown txt rst adoc csv tsv log po pot diff patch"
PAPERS = (
    "README LICENSE LICENCE COPYING NOTICE AUTHORS CONTRIBUTORS CONTRIBUTING MAINTAINERS "
    "CHANGELOG CHANGES HISTORY VERSION"
)
FLAW = "x = eval(input())\n"
# Python 3.13 runs it and the scanner cannot parse it. It has to hold a word that a rule looks
# for: the scanner does not even try to parse a file that holds none.
UNPARSED = 'class A[T = int]: x = eval("1")\n'


def _in_ci(on: bool = True):
    env = {k: v for k, v in os.environ.items() if k not in caught.CI_VARIABLES}
    return mock.patch.dict(os.environ, env | ({"CI": "true"} if on else {}), clear=True)


def _clerk(repo: TempRepo, *args: str, ci: bool = True) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), _in_ci(ci):
        code = cli.main(["-C", str(repo.root), *args])
    return code, out.getvalue()


def _stand_in(*reports: dict | None):
    """A scanner that prints each report in turn, then the last again. None is a failed run."""
    left = list(reports)

    def run(cmd, **_):
        report = left.pop(0) if len(left) > 1 else left[0]
        text = "" if report is None else json.dumps(report)
        return subprocess.CompletedProcess(cmd, 2 if report is None else 0, text, "")

    return run


def _result(path: str, line: int, severity: str = "ERROR") -> dict:
    extra = {"message": "m", "severity": severity}
    return {"check_id": "a.demo", "path": path, "start": {"line": line}, "extra": extra}


def _unparsed(path: str, line: int, last: int = 0) -> dict:
    """An error as Semgrep 1.189.0 writes it for lines that it cannot parse."""
    span = {
        "file": path,
        "start": {"line": line, "col": 1},
        "end": {"line": last or line, "col": 9},
    }
    kind = ["PartialParsing", [{"path": path, "start": span["start"], "end": span["end"]}]]
    message = f"Syntax error at line {path}:{line}:\n `T =` was unexpected"
    return {"type": kind, "level": "warn", "message": message, "path": path, "spans": [span]}


class Card(unittest.TestCase):
    def _repo(self, before: dict[str, str | bytes], config: str = "", rules: str = RULES):
        """A repository with ``before`` on main, and a new branch checked out."""
        repo = self.enterContext(TempRepo())
        own = f'{config}[security]\nsemgrep_configs = ["rules/own.yml"]\n'
        self._write(repo, {str(CONFIG_PATH): own, "rules/own.yml": rules, **before})
        self._commit(repo)
        repo.git("checkout", "-q", "-b", "feature")
        return repo

    def _write(self, repo: TempRepo, files: dict[str, str | bytes | None]) -> None:
        for name, text in files.items():
            path = repo.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if text is None:
                path.unlink()
            else:
                path.write_bytes(text if isinstance(text, bytes) else text.encode())

    def _commit(self, repo: TempRepo, message: str = "change") -> None:
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", message)

    def _change(self, before: dict, after: dict, **kwargs) -> tuple[int, str]:
        """What `clerk scan` says in CI of a branch that turns ``before`` into ``after``."""
        repo = self._repo(before, **kwargs)
        self._write(repo, after)
        self._commit(repo)
        return _clerk(repo, "scan", "--base", "main")

    def _finds(self, line: str, said: tuple[int, str], *places: str) -> None:
        """Exactly these flaws, as "file:line", and exit 1."""
        code, out = said
        found = re.findall(r"^(\S+) \[block\] security-issue", out, re.MULTILINE)
        self.assertEqual((code, sorted(found)), (1, sorted(places)), f"{line}: {out}")

    def _names(self, line: str, said: tuple[int, str], path: str, level: str) -> None:
        """One finding at ``level`` says that ``path`` was not read, and nothing says clean."""
        found = re.findall(rf"^(\S+?)(?::\d+)? \[(\w+)\] {NOT_READ}", said[1], re.MULTILINE)
        self.assertEqual([f for f in found if f[0] == path], [(path, level)], f"{line}: {said[1]}")
        self.assertNotIn(CLEAN, said[1], line)


@real
class FlawsTests(Card):
    """N1 and N2: which flaw belongs to a change."""

    @until_built
    def test_n1_a_flaw_over_several_lines(self):
        old = 'r = eval(\n    "1"\n)\n'
        flawed = "r = eval(\n    a\n    + b\n)\n"  # a flaw before, and the change edits inside it
        before = {"middle.py": old, "end.py": "z = 1\n" + old}
        before |= {"inside.py": flawed, "cut.py": "y = 1\n" + flawed}
        after = {
            "middle.py": "r = eval(\n    input()\n)\n",
            "end.py": 'z = 1\nr = eval(\n    "1"\n    + input()\n)\n',
            "inside.py": flawed.replace("+ b", "+ c"),
            "cut.py": "y = 1\n" + flawed.replace("    + b\n", ""),
        }
        places = ("end.py:2", "middle.py:1", "inside.py:1", "cut.py:2")
        self._finds("N1", self._change(before, after), *places)

    @until_built
    def test_n1_a_flaw_made_elsewhere_in_the_file(self):
        before = {
            "deleted.py": "check(v)\nrun(v)\n",
            "edited.py": "check(v)\nz = 1\nrun(v)\n",
            "moved.py": "check(v)\nrun(v)\n",
            # The same words: a flaw in f before, and in g after.
            "swapped.py": "def f(v):\n    run(v)\n\n\ndef g(v):\n    check(v)\n    run(v)\n",
        }
        after = {
            "deleted.py": "run(v)\n",
            "edited.py": "check(w)\nz = 1\nrun(v)\n",
            "moved.py": "y = 2\n\nrun(v)\n",
            "swapped.py": "def f(v):\n    check(v)\n    run(v)\n\n\ndef g(v):\n    run(v)\n",
        }
        places = ("deleted.py:1", "edited.py:3", "moved.py:3", "swapped.py:7")
        self._finds("N1", self._change(before, after), *places)

    @until_built
    def test_n1_a_file_the_scanner_did_not_read_before(self):
        text = "#!/usr/bin/env python3\n" + FLAW
        old = "z = 1\n" * 9
        before = {
            "notes.txt": text,
            "tool": text + "z = 1\n",
            "old.py": old,
            ".gitattributes": "hidden.py binary\nold.py binary\n",
        }
        repo = self._repo(before)
        self._write(repo, {"notes.txt": None, "renamed.py": text})
        self._write(repo, {"hidden.py": FLAW, "old.py": old + FLAW})
        (repo.root / "tool").chmod(0o755)
        self._commit(repo)
        said = _clerk(repo, "scan", "--base", "main")
        self._finds("N1", said, "hidden.py:1", "old.py:10", "renamed.py:2", "tool:2")

    def test_n2_an_old_flaw_stays_quiet_and_a_new_one_blocks(self):
        olds = {f"{name}.py": f"{name} = eval(input())\n\n\nz = 1\n" for name in "abcdef"}
        after = {
            "a.py": olds["a.py"].replace("z = 1", "z = 2"),
            "b.py": "import os\n\n" + olds["b.py"],
            "c.py": olds["c.py"].replace("z = 1\n", ""),
            "d.py": None,
            "sub/d.py": olds["d.py"],
            "e.py": None,
            "g.py": olds["e.py"] + "y = 1\n",
        }
        self.assertEqual(self._change(olds, after), (0, f"{CLEAN}\n"), "N2")
        after["f.py"] = olds["f.py"] + FLAW
        self._finds("N1", self._change(olds, after), "f.py:5")


@real
class ReadingTests(Card):
    """N3, N4 and N7, with the real scanner."""

    @until_built
    def test_n3_a_file_that_was_not_read_is_named(self):
        warned = {
            "a.pyw": FLAW,
            "UP.PY": FLAW + "a = 1\n",
            "tool": "#!/usr/bin/env python3\n" + FLAW,
            "mac.py": b"# c\rx = eval(input())\r",
            "wide.py": FLAW.encode("utf-16"),
            "big.py": b"\xfe\xff" + FLAW.encode("utf-16-be"),
            "coded.py": "# coding: utf-7\n+AGUAdgBhAGw(input())\n",
        }
        noticed = {
            "a.sql": "select 1;\n",
            "plain": FLAW + "b = 1\n",
            "RUN": FLAW + "c = 1\n",
            "app.wsgi": FLAW + "d = 1\n",
            "n.ipynb": '{"cells": []}\n',
        }
        for rules in (RULES, RULES + ANY_TEXT):  # with the second, its list holds every file
            with self.subTest(any_text=ANY_TEXT in rules):
                files = warned | noticed
                said = self._change({}, files, rules=rules, config=WARNINGS_FAIL)
                for path in files:
                    self._names("N3", said, path, "warn" if path in warned else "notice")
                self.assertEqual(said[0], 1, "N3")
        with self.subTest("only notices"):
            said = self._change({}, noticed, config=WARNINGS_FAIL)
            self._names("N3", said, "a.sql", "notice")
            self.assertEqual(said[0], 0, "N3")

    @until_built
    def test_n4_a_person_can_accept_a_file_that_cannot_be_read(self):
        repo = self._repo({}, config=WARNINGS_FAIL)
        self._write(repo, {"a.py": UNPARSED})
        self._commit(repo)
        code, out = _clerk(repo, "scan", "--base", "main")
        self._names("N4", (code, out), "a.py", "warn")
        ident = re.search(r" \| id: ([0-9a-f]{10})$", out, re.MULTILINE)
        self.assertTrue(code == 1 and ident, f"N4: {out}")
        crlf = self.enterContext(TempRepo(init_git=False))  # git writes Windows line ends here
        options = ("-q", "-c", "core.autocrlf=true")
        repo.git("clone", *options, str(repo.root), str(crlf.root))
        crlf.git("branch", "main", "origin/main")
        self.assertIn(ident[0], _clerk(crlf, "scan", "--base", "main")[1], "N4")
        code, out = _clerk(repo, "accept", ident[1], "--reason", "valid Python", ci=False)
        self.assertEqual(code, 0, f"N4: {out}")
        trailer = f"Clerk-Accepted: {ident[1]} security-scan a.py (valid Python)"
        repo.git("commit", "-q", "--allow-empty", "-m", f"accept\n\n{trailer}")
        code, out = _clerk(repo, "scan", "--base", "main")
        self.assertEqual((code, "a.py:1 [accepted] security-scan" in out), (0, True), f"N4: {out}")
        self._write(repo, {"a.py": UNPARSED + FLAW})  # it holds for that version of the file only
        self._commit(repo)
        said = _clerk(repo, "scan", "--base", "main")
        self._names("N4", said, "a.py", "warn")
        self._finds("N4", said, "a.py:2")
        ident = re.search(r" \| id: ([0-9a-f]{10})$", said[1], re.MULTILINE)
        trailer = f"Clerk-Accepted: {ident[1]} security-scan a.py (valid Python)"
        repo.git("commit", "-q", "--allow-empty", "-m", f"accept\n\n{trailer}")
        said = _clerk(repo, "scan", "--base", "main")  # accepted as not read, and its flaw blocks
        self.assertIn("a.py:1 [accepted] security-scan", said[1], "N4")
        self._finds("N4", said, "a.py:2")

    @until_built
    def test_n4_old_lines_that_cannot_be_read_only_give_a_notice(self):
        after = {"a.py": UNPARSED + "z = 1\n"}
        said = self._change({"a.py": UNPARSED}, after, config=WARNINGS_FAIL)
        self._names("N4", said, "a.py", "notice")
        self.assertEqual(said[0], 0, f"N4: {said[1]}")
        # Semgrep 1.189.0 gives up on lines 1 to 9 here, and loses the flaw on line 1.
        rest = "z = 1\n" * 6 + "def (:\n    pass\n"
        said = self._change({"a.py": "z = 0\n" + rest}, {"a.py": FLAW + rest}, config=WARNINGS_FAIL)
        self._names("N3", said, "a.py", "warn")
        self.assertEqual(said[0], 1, f"N3: {said[1]}")

    @until_built
    def test_n7_a_link_or_a_submodule_does_not_stop_the_scan(self):
        repo = self._repo({})
        head = repo.git("rev-parse", "HEAD").strip()
        self._write(repo, {"a.py": FLAW})
        links = {"file": "a.py", "folder": "rules", "broken": "gone"}
        for name, target in links.items():
            (repo.root / name).symlink_to(target)
        repo.git("add", "-A")
        repo.git("update-index", "--add", "--cacheinfo", f"160000,{head},sub")
        repo.git("commit", "-q", "-m", "change")
        said = _clerk(repo, "scan", "--base", "main")
        self._finds("N7", said, "a.py:1")
        for name in (*links, "sub"):
            self._names("N7", said, name, "notice")


class StandInTests(Card):
    """What needs no scanner at all."""

    def _scan(self, before: dict, after: dict, *reports: dict | None) -> list:
        repo = self._repo(before)
        self._write(repo, after)
        self._commit(repo)
        changes = git.collect(repo.root, "base", "main")
        return security.scan(load(repo.root), changes, run=_stand_in(*reports), required=True)

    @until_built
    def test_n1_an_old_version_that_cannot_be_scanned_is_not_a_pass(self):
        report = {"results": [_result("a.py", 2)], "errors": []}
        found = self._scan({"a.py": "a\nb\n"}, {"a.py": "c\nb\n"}, report, None)
        said = [(f.rule, f.severity) for f in found if NOT_FINISHED in f.message]
        self.assertEqual(said, [("security-scan", "block")], "N1")

    @until_built
    def test_n3_every_file_the_scanner_gave_up_on_is_named(self):
        whole = {"type": "Other syntax error", "message": "Other syntax error", "path": "b.py"}
        errors = [_unparsed("a.py", 2), whole, {"message": "a rule timed out"}]
        report = {"results": [], "errors": errors, "paths": {"scanned": ["a.py", "b.py"]}}
        found = self._scan({}, {"a.py": "a\nb\n", "b.py": "a\n"}, report)
        named = [f for f in found if f"{f.rule}: {f.message}".startswith(NOT_READ)]
        places = [(f.path, f.line, f.severity) for f in named]
        self.assertEqual(places, [("a.py", 2, "warn"), ("b.py", 0, "warn")], "N3")
        self.assertFalse([f.fix for f in named if "network" in f.fix], "N3")
        self.assertTrue(any("a rule timed out" in f.message for f in found), "N3")
        # A kind of file that no loaded rule is for: the scanner's list leaves it out.
        report = {"results": [], "errors": [], "paths": {"scanned": ["a.py"]}}
        found = self._scan({}, {"a.py": "a\n", "b.js": "b\n"}, report)
        said = [(f.path, f.severity, f"{f.rule}: {f.message}"[: len(NOT_READ)]) for f in found]
        self.assertEqual(said, [("b.js", "notice", NOT_READ)], "N3")

    @until_built
    def test_n3_lines_that_were_not_read_and_who_can_cure_them(self):
        kept = "a\n" * 9
        repo = self._repo({".gitattributes": "hidden.py binary\n", "hidden.py": kept})
        self._write(repo, {"hidden.py": kept + "b\n", "ci.yml": "a: 1\n", "gone.py": "a\n"})
        self._commit(repo)
        (repo.root / "gone.py").unlink()
        report = {"results": [], "errors": [_unparsed("hidden.py", 10), _unparsed("ci.yml", 1)]}
        changes = git.collect(repo.root, "base", "main")
        found = security.scan(load(repo.root), changes, run=_stand_in(report), required=True)
        said = {f.path: f.severity for f in found if f"{f.rule}: {f.message}".startswith(NOT_READ)}
        # Nobody can write `${{ }}` in a workflow another way, so a settings file never fails.
        self.assertEqual(said, {"hidden.py": "warn", "ci.yml": "notice", "gone.py": "warn"}, "N3")
        old = "".join(f"a{n}\n" for n in range(1, 10))
        for name, new, last, level in (
            ("a new line inside", old.replace("a5\n", "b\n"), 9, "warn"),
            ("a line taken out inside", old.replace("a5\n", ""), 8, "warn"),
            ("the first line taken out", old.replace("a1\n", ""), 8, "warn"),
            ("a new line after", old + "b\n", 9, "notice"),
        ):
            with self.subTest(name):
                report = {"results": [], "errors": [_unparsed("a.py", 1, last)]}
                found = self._scan({"a.py": old}, {"a.py": new}, report)
                said = [f.severity for f in found if f"{f.rule}: {f.message}".startswith(NOT_READ)]
                self.assertEqual(said, [level], "N3")
        with self.subTest("a report with no list, and a name the scanner does not know"):
            found = self._scan({}, {"a.pyw": "a\n", "a.py": "a\n"}, {"results": [], "errors": []})
            said = [(f.path, f.severity) for f in found]
            self.assertEqual(said, [("a.pyw", "warn")], "N3")

    def test_n6_what_holds_no_code_is_not_named(self):
        after = {"a.py": "a\n", "logo.png": b"\x89PNG\r\n\x1a\n\0\0", "py.typed": ""}
        names = [f"x.{ending}" for ending in f"{SETTINGS} {DOCUMENTS}".split()]
        after |= dict.fromkeys([*names, *PAPERS.split(), ".gitignore", "uv.lock", "go.sum"], "a\n")
        for name, more in (("a list", {"paths": {"scanned": ["a.py"]}}), ("no list", {})):
            with self.subTest(name):
                report = {"results": [], "errors": [], **more}
                self.assertEqual(self._scan({}, after, report), [], "N6")


@unittest.skipIf(os.name == "nt", "Windows cannot start a script as the scanner")
class SettingTests(Card):
    """N5 and N8: whether a warning fails, with a script in the scanner's place."""

    def _warned(self, config: str) -> TempRepo:
        repo = self._repo({}, config=config)
        self._write(repo, {"a.py": "a\n"})
        self._commit(repo)
        tools = repo.root / ".git" / "tools"
        tools.mkdir()
        report = json.dumps({"results": [_result("a.py", 1, "WARNING")], "errors": []})
        (tools / "semgrep").write_text(f"#!/bin/sh\necho '{report}'\n", encoding="utf-8")
        (tools / "semgrep").chmod(0o755)
        path = os.pathsep.join([str(tools), os.environ["PATH"]])
        self.enterContext(mock.patch.dict(os.environ, {"PATH": path}))
        return repo

    @until_built
    def test_n5_a_warning_fails_ci_where_the_project_says_so(self):
        code, out = _clerk(self._warned(WARNINGS_FAIL), "scan", "--base", "main")
        self.assertEqual((code, "a.py:1 [warn] security-issue" in out), (1, True), f"N5: {out}")
        page = Path(__file__).parents[1] / "docs" / "reference" / "configuration.md"
        lines = page.read_text(encoding="utf-8").splitlines()
        [row] = [line for line in lines if line.startswith("| `[checks] ci_fail_on`")]
        self.assertIn("`clerk scan`", row, "N5")

    def test_n4_a_trailer_never_clears_a_flaw(self):
        repo = self._warned('[checks]\nfail_on = "warn"\n')
        [change] = git.collect(repo.root, "base", "main")
        idents = set(
            re.findall(r"\| id: (\w{10})$", _clerk(repo, "scan", "--base", "main")[1], re.M)
        )
        for version in (change.entry.new_id, "a"):  # the file's version, or the line's text
            key = "\0".join(("security-issue", "a.py", version)).encode()
            idents.add(hashlib.sha256(key).hexdigest()[:10])
        lines = "\n".join(f"Clerk-Accepted: {i} security-issue a.py (no)" for i in sorted(idents))
        repo.git("commit", "-q", "--allow-empty", "-m", f"accept\n\n{lines}")
        code, out = _clerk(repo, "scan", "--base", "main")
        self.assertEqual((code, "[warn] security-issue" in out), (1, True), f"N4: {out}")

    def test_n8_a_warning_fails_nothing_anywhere_else(self):
        repo = self._warned(WARNINGS_FAIL + '[team]\npre_push = ["scan"]\n')
        base = ("scan", "--base", "main")
        for args, ci in ((base, False), (("scan", "--all"), True), (("pre-push",), True)):
            with self.subTest(args, ci=ci), mock.patch("sys.stdin", io.StringIO("")):
                code, out = _clerk(repo, *args, ci=ci)
                self.assertEqual((code, "[warn] security-issue" in out), (0, True), f"N8: {out}")
        self._write(repo, {"a.py": "b\n"})
        code, out = _clerk(repo, "scan", "--worktree")
        self.assertEqual((code, "[warn] security-issue" in out), (0, True), f"N8: {out}")
        code, out = _clerk(self._warned(""), *base)
        self.assertEqual((code, "[warn] security-issue" in out), (0, True), f"N8: {out}")


if __name__ == "__main__":
    unittest.main()
