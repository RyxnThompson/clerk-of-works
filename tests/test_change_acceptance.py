"""An acceptance of a finding with no file covers one change only (issue #205)."""

import json
import unittest

from clerk_of_works import accept
from clerk_of_works.checks import quality
from clerk_of_works.config import load
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange
from tests.helpers import TempRepo
from tests.test_accept import _commit_with_trailers
from tests.test_base_policy import _run
from tests.test_own_acceptance import _env


class _Repo(TempRepo):
    """As in a set-up project, `.clerk/local/` is ignored: `clerk check` logs there."""

    def __enter__(self) -> "_Repo":
        with (self.root / ".git" / "info" / "exclude").open("a", encoding="utf-8") as exclude:
            exclude.write(".clerk/local/\n")
        return self


EVERY_CHANGE = "83bf01b69e"  # the id every change-size finding had before #205


def _lines(count: int, start: int = 0) -> str:
    return "".join(f"value_{i} = {i}\n" for i in range(start, start + count))


def _change(path: str, count: int) -> FileChange:
    return FileChange(path, added=[(i + 1, f"v{i} = {i}") for i in range(count)])


def _size(repo: TempRepo) -> list[dict]:
    _, out = _run(repo, "check", "--base", "main", "--format", "json")
    return [f for f in json.loads(out)["findings"] if f["rule"] == "change-size"]


def _severities(repo: TempRepo) -> list[str]:
    return [f["severity"] for f in _size(repo)]


def _commit(repo: TempRepo, files: dict[str, str], message: str = "change") -> None:
    for rel, text in files.items():
        repo.write(rel, text)
    repo.git("add", "-A")
    repo.git("commit", "-q", "-m", message)


def _accepts(ident: str, why: str = "Ryan: reviewed in full") -> str:
    return f"Fix a typo\n\n{accept.TRAILER}: {ident} change-size ({why})"


def _oversized(repo: TempRepo, branch: str = "feature") -> str:
    """A branch 900 lines over main, and the id of its blocking change-size finding."""
    repo.git("checkout", "-q", "-b", branch)
    _commit(repo, {f"src/{branch}.py": _lines(900), "docs/notes.md": "One line.\n"})
    [found] = _size(repo)
    return found["fingerprint"]


class ChangeSizeIdTests(unittest.TestCase):
    def test_the_id_names_the_files_and_the_size_of_the_change(self):
        with _Repo() as repo:
            config = load(repo.root)

            def ident(*changes: FileChange) -> str:
                return quality.change_size(list(changes), config)[0].fingerprint

            first = ident(_change("src/a.py", 900))
            self.assertRegex(first, "^[0-9a-f]{10}$")
            self.assertNotEqual(first, EVERY_CHANGE)
            self.assertEqual(first, ident(_change("src/a.py", 901)))  # a line more: same change
            self.assertNotEqual(first, ident(_change("src/b.py", 900)))  # other files
            self.assertNotEqual(first, ident(_change("src/a.py", 900), _change("b.py", 1)))
            self.assertNotEqual(first, ident(_change("src/a.py", 1300)))  # grown by a step
            # A warning accepted does not clear the block the change grows into.
            self.assertNotEqual(ident(_change("src/a.py", 790)), ident(_change("src/a.py", 810)))

    def test_any_other_finding_with_no_file_is_tied_to_the_files_changed(self):
        finding = Finding("a-rule-about-the-whole-change", "block", "x")
        one = accept.fingerprint(finding, [_change("src/a.py", 1)])
        self.assertEqual(one, accept.fingerprint(finding, [_change("src/a.py", 5)]))
        self.assertNotEqual(one, accept.fingerprint(finding, [_change("src/b.py", 1)]))

    def test_an_id_with_a_file_and_line_is_what_it_was(self):
        finding = Finding("debug-statements", "warn", "x", "app/pay.py", 2)
        change = FileChange("app/pay.py", added=[(2, "    print(amount)")])
        self.assertEqual(accept.fingerprint(finding, [change]), "6f59723613")


class ChangeSizeAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """An oversized branch and its finding's id, which the tests accept in a copy."""
        cls.big = cls.enterClassContext(_Repo())
        cls.ident = _oversized(cls.big)

    def test_a_trailer_typed_in_a_commit_that_edits_a_line_accepts_the_change(self):
        ident = self.ident
        with _Repo(like=self.big) as repo:
            self.assertEqual(_run(repo, "check", "--base", "main")[0], 1)
            # As in GitHub's web editor: a commit must change a file to carry the line.
            _commit(repo, {"docs/notes.md": "One line, corrected.\n"}, _accepts(ident))
            code, out = _run(repo, "check", "--base", "main")
            self.assertEqual(code, 0, out)
            commit = repo.git("rev-parse", "--short", "HEAD").strip()
            said = f"[accepted] change-size: accepted by commit trailer in {commit} (reason given: "
            said += '"Ryan: reviewed in full"), and the clerk cannot tell who wrote it; 901 '
            said += "source lines and 0 test lines across 2 files (warn above 400, block above 800"
            said += "; tests not counted) | fix: "
            said += "a reviewer checks this change before merging"
            self.assertEqual(out.splitlines()[0], said)

    def test_it_stays_accepted_when_the_same_change_is_amended_or_rebased(self):
        ident = self.ident
        with _Repo(like=self.big) as repo:
            _commit(repo, {"docs/notes.md": "One line, corrected.\n"}, _accepts(ident))
            repo.git("commit", "-q", "--amend", "-m", _accepts(ident, "Ryan: reworded"))
            self.assertEqual(_severities(repo), ["accepted"])
            repo.git("checkout", "-q", "main")
            _commit(repo, {"README.md": "# moved on\n"}, "main moves on")
            repo.git("checkout", "-q", "feature")
            repo.git("rebase", "-q", "main")
            self.assertEqual(_severities(repo), ["accepted"])

    def test_a_grown_change_is_reported_again(self):
        for name, more in (
            ("another file", {"src/more.py": _lines(5)}),
            ("the same file, 500 lines longer", {"src/feature.py": _lines(1400)}),
        ):
            with self.subTest(name), _Repo(like=self.big) as repo:
                _commit(repo, {"docs/notes.md": "One line, corrected.\n"}, _accepts(self.ident))
                _commit(repo, more, "grow")
                [found] = _size(repo)
                self.assertEqual(found["severity"], "block")
                self.assertNotEqual(found["fingerprint"], self.ident)
                self.assertEqual(_run(repo, "check", "--base", "main")[0], 1)

    def test_a_one_line_edit_over_a_step_edge_ends_the_acceptance(self):
        with _Repo() as repo:
            repo.git("checkout", "-q", "-b", "feature")
            _commit(repo, {"src/feature.py": _lines(1200)})
            [at_edge] = _size(repo)
            # The commit that carries the trailer adds the line that crosses the edge.
            _commit(repo, {"src/feature.py": _lines(1201)}, _accepts(at_edge["fingerprint"]))
            [over] = _size(repo)
            self.assertEqual(
                over["message"],
                "1201 source lines and 0 test lines across 1 files (warn above 400, block above "
                "800; tests not counted)",
            )
            self.assertEqual(over["severity"], "block")
            self.assertNotEqual(over["fingerprint"], at_edge["fingerprint"])
            self.assertEqual(_run(repo, "check", "--base", "main")[0], 1)
            # A person accepts again, with the id now printed.
            repo.git("commit", "-q", "--amend", "-m", _accepts(over["fingerprint"]))
            self.assertEqual(_severities(repo), ["accepted"])

    def test_an_acceptance_from_an_older_branch_does_not_clear_another_change(self):
        with _Repo() as repo:
            ident = _oversized(repo, "older")
            _commit(repo, {"docs/notes.md": "One line, corrected.\n"}, _accepts(ident))
            self.assertEqual(_severities(repo), ["accepted"])
            # Squash-merged: main has the older branch's files, not its commits.
            repo.git("checkout", "-q", "main")
            repo.git("merge", "-q", "--squash", "older")
            repo.git("commit", "-q", "-m", "older (#1)")
            # A branch stacked on the older one still holds the commit with the trailer.
            repo.git("checkout", "-q", "older")
            newer = _oversized(repo, "newer")
            self.assertNotEqual(newer, ident)
            self.assertIn(ident, repo.git("log", "--format=%B", "main..HEAD"))
            self.assertEqual(_run(repo, "check", "--base", "main")[0], 1)

    def test_clerk_accept_takes_the_id_ci_computes_on_a_branch_of_several_commits(self):
        with _Repo() as repo, _env(ci=True):
            repo.git("checkout", "-q", "-b", "feature")
            _commit(repo, {"docs/notes.md": "One line.\n"}, "notes")
            _commit(repo, {"src/feature.py": _lines(900)}, "table")
            [found] = _size(repo)
            code, out = _run(repo, "accept", found["fingerprint"], "--reason", "generated table")
            self.assertEqual(
                (code, out),
                (0, "clerk: accepted change-size for your next commit only. "
                 f"The commit will say so in a {accept.TRAILER} trailer.\n"),
            )  # fmt: skip
            repo.stage("docs/notes.md", "One line, corrected.\n")
            body = _commit_with_trailers(repo, "Fix a typo")
            self.assertIn(f"{found['fingerprint']} change-size (generated table)", body)
            self.assertEqual(_severities(repo), ["accepted"])
            self.assertEqual(_run(repo, "check", "--base", "main")[0], 0)
            # An id no check reports is still refused.
            self.assertEqual(_run(repo, "accept", "0123456789", "--reason", "x")[0], 2)

    def test_the_id_every_change_had_before_accepts_nothing(self):
        with _Repo(like=self.big) as repo:
            _commit(repo, {"docs/notes.md": "One line, corrected.\n"}, _accepts(EVERY_CHANGE))
            self.assertEqual(_run(repo, "check", "--base", "main")[0], 1)


if __name__ == "__main__":
    unittest.main()
