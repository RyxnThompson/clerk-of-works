"""Every commit the hook sees is marked, and CI lists the ones without the mark (#214)."""

import contextlib
import io
import json
import os
import unittest
from unittest import mock
from xml.etree import ElementTree

from clerk_of_works import __version__, caught, cli, git, trailers
from clerk_of_works.checks import provenance
from clerk_of_works.config import load
from clerk_of_works.findings import Finding
from tests.helpers import TempRepo

CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith(("CLERK_", "CLAUDECODE"))}
MARK = f"Clerk-Checked: {__version__}"


def _commit_msg_hook(repo: TempRepo, text: str) -> str:
    """Run what `.git/hooks/commit-msg` runs, and return the message it leaves."""
    path = repo.write(".git/COMMIT_EDITMSG_TEST", text)
    cli.main(["-C", str(repo.root), "trailers", str(path), "commit-msg"])
    return path.read_text(encoding="utf-8")


@mock.patch.dict(os.environ, {**CLEAN_ENV, "GIT_EDITOR": ":"}, clear=True)
class MarkTests(unittest.TestCase):
    def test_human_commit_with_no_agent_is_marked(self):
        with TempRepo() as repo:
            self.assertEqual(_commit_msg_hook(repo, "Add thing\n"), f"Add thing\n\n{MARK}\n")

    def test_amend_or_retry_keeps_one_mark_at_this_version(self):
        with TempRepo() as repo:
            body = _commit_msg_hook(repo, "Add thing\n\nclerk-checked : 0.1.0\n")
            self.assertEqual(body, f"Add thing\n\n{MARK}\n")
            self.assertEqual(_commit_msg_hook(repo, body), body)

    def test_message_not_in_utf8_is_marked_and_kept_byte_for_byte(self):
        with TempRepo() as repo:
            path = repo.root / ".git" / "COMMIT_EDITMSG_TEST"
            path.write_bytes(b"Caf\xe9 menu\n")  # i18n.commitEncoding = latin1
            cli.main(["-C", str(repo.root), "trailers", str(path), "commit-msg"])
            self.assertEqual(path.read_bytes(), f"Caf\xe9 menu\n\n{MARK}\n".encode("latin-1"))

    def test_message_with_nothing_of_its_own_is_left_for_git_to_abort(self):
        with (
            TempRepo() as repo,
            mock.patch.dict(os.environ, {"GIT_EDITOR": "vi"}),
        ):
            self.assertEqual(_commit_msg_hook(repo, "\n# Please enter\n"), "\n# Please enter\n")

    def test_line_in_the_body_is_kept_and_does_not_count_as_the_mark(self):
        with TempRepo() as repo:
            text = "Explain\nClerk-Checked: lines come from the hook.\n\nMore text\n"
            self.assertEqual(_commit_msg_hook(repo, text), f"{text}\n{MARK}\n")
        self.assertEqual(trailers.checked(text), "")

    def test_mark_is_read_in_any_case_with_space_before_the_colon(self):
        self.assertEqual(trailers.checked("Fix\n\nCLERK-CHECKED\t: 0.7.2\n"), "0.7.2")
        self.assertEqual(trailers.checked("Fix\n\nClerk-Checked:\n"), "")

    def test_amend_retyped_without_the_mark_still_adds_to_the_caught_count(self):
        with TempRepo() as repo:
            caught.record(repo.root, [Finding("secrets", "block", "m", "a.py", 1)], "commit")
            repo.write("a.py", "x = 1\n")
            repo.git("add", "a.py")
            first = _commit_msg_hook(repo, "A\n")
            self.assertEqual(first, f"A\n\nClerk-Caught: 1 (secrets)\n{MARK}\n")
            repo.git("commit", "-q", "-m", first)
            caught.record(repo.root, [Finding("secrets", "block", "m", "b.py", 1)], "commit")
            body = _commit_msg_hook(repo, "A\n\nClerk-Caught: 1 (secrets)\n")
            self.assertEqual(body, f"A\n\nClerk-Caught: 2 (secrets)\n{MARK}\n")


def _output(repo: TempRepo, style: str) -> tuple[str, str]:
    """What `clerk check --base main` prints in a format: (stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        cli.main(["-C", str(repo.root), "check", "--base", "main", "--format", style])
    return out.getvalue(), err.getvalue()


def _branch_check(repo: TempRepo) -> list[dict]:
    """The unchecked-commit findings, without the fingerprint (a hash of the commit id)."""
    findings = json.loads(_output(repo, "json")[0])["findings"]
    return [
        {k: v for k, v in f.items() if k != "fingerprint"}
        for f in findings
        if f["rule"] == "unchecked-commit"
    ]


def _finding(sha: str, severity: str = "warn") -> dict:
    return {
        "rule": "unchecked-commit",
        "severity": severity,
        "message": f"commit {sha[:10]} has no Clerk-Checked line, so the clerk's commit hook "
        "did not check it",
        "path": "",
        "line": 0,
        "fix": "install the clerk's git hooks: `clerk init` or `mise run hooks`",
    }


def _repo_requiring(repo: TempRepo, setting: str | None, more: str = "") -> None:
    if setting:
        repo.write(".clerk/config.toml", f'[provenance]\nrequire_checked = "{setting}"\n{more}\n')
        repo.git("add", "-f", ".clerk/config.toml")
        repo.git("commit", "-q", "-m", "policy")
    repo.git("checkout", "-q", "-b", "feature")


def _commit(repo: TempRepo, message: str, *, author: str = "", committer: str = "") -> str:
    name = f"docs/{message.split()[0].lower()}.md"  # one file each, so merges are clean
    repo.write(name, f"{message}\n")
    repo.git("add", "-f", name)
    extra = ["--author", author] if author else []
    with mock.patch.dict(os.environ, {"GIT_COMMITTER_EMAIL": committer} if committer else {}):
        repo.git("commit", "-q", "-m", message, *extra)
    return repo.git("rev-parse", "HEAD").strip()


def _empty_commit(repo: TempRepo, message: str = "Accept", *, committer: str = "") -> str:
    with mock.patch.dict(os.environ, {"GIT_COMMITTER_EMAIL": committer} if committer else {}):
        repo.git("commit", "-q", "--allow-empty", "-m", message)
    return repo.git("rev-parse", "HEAD").strip()


@mock.patch.dict(os.environ, CLEAN_ENV, clear=True)
class UncheckedCommitTests(unittest.TestCase):
    def test_commit_without_mark_is_reported_with_id_rule_and_fix(self):
        with TempRepo() as repo:
            _repo_requiring(repo, "warn")
            sha = _commit(repo, "Add notes")
            _commit(repo, f"More notes\n\nclerk-checked : {__version__}")
            self.assertEqual(_branch_check(repo), [_finding(sha)])

    def test_block_setting_blocks(self):
        with TempRepo() as repo:
            _repo_requiring(repo, "block")
            sha = _commit(repo, "Add notes")
            self.assertEqual(_branch_check(repo), [_finding(sha, "block")])

    def test_off_by_default_for_adopters(self):
        with TempRepo() as repo:
            _repo_requiring(repo, None)
            _commit(repo, "Add notes")
            self.assertEqual(_branch_check(repo), [])

    def test_merge_commits_and_bot_accounts_are_skipped_but_agents_are_not(self):
        with TempRepo() as repo:
            _repo_requiring(repo, "warn")
            _commit(repo, "Bump", author="dependabot[bot] <49699333+dependabot[bot]@users.x>")
            agent = _commit(repo, "Agent work", author="Claude <noreply@anthropic.com>")
            repo.git("checkout", "-q", "-b", "side", "main")
            _commit(repo, f"Side\n\n{MARK}")
            repo.git("checkout", "-q", "feature")
            repo.git("merge", "-q", "--no-ff", "-m", "Merge side", "side")
            self.assertEqual(_branch_check(repo), [_finding(agent)])


EMPTY = "changes no files"
WEB = "platform committer noreply@github.com, not checked locally"
GITHUB = "noreply@github.com"


def _note(*skipped: tuple[str, str]) -> str:
    noun = "commit" if len(skipped) == 1 else "commits"
    listed = ", ".join(f"{sha[:10]} ({why})" for sha, why in skipped)
    return f"clerk: {len(skipped)} {noun} without a Clerk-Checked line not reported: {listed}\n"


@mock.patch.dict(os.environ, CLEAN_ENV, clear=True)
class SkippedCommitTests(unittest.TestCase):
    """Empty and web-editor commits are named in a note, never as a finding (#305)."""

    def assert_check(self, repo: TempRepo, findings: list[dict], note: str) -> None:
        self.assertEqual(_branch_check(repo), findings)
        self.assertEqual(_output(repo, "json")[1], note)

    def test_empty_commit_is_noted_and_the_ordinary_one_beside_it_reported(self):
        with TempRepo() as repo:
            _repo_requiring(repo, "block")
            empty = _empty_commit(repo)
            ordinary = _commit(repo, "Add notes")
            self.assert_check(repo, [_finding(ordinary, "block")], _note((empty, EMPTY)))

    def test_web_editor_commit_is_noted_and_the_ordinary_one_beside_it_reported(self):
        with TempRepo() as repo:
            _repo_requiring(repo, "block")
            web = _commit(repo, "Edit page", committer=GITHUB)
            ordinary = _commit(repo, "Add notes")
            self.assert_check(repo, [_finding(ordinary, "block")], _note((web, WEB)))

    def test_address_matches_whole_and_in_any_case(self):
        with TempRepo() as repo:
            _repo_requiring(repo, "warn")
            upper = _commit(repo, "Upper", committer="NoReply@GitHub.COM")
            near = [
                _commit(repo, "Personal", committer="1+ada@users.noreply.github.com"),
                _commit(repo, "Longer", committer="noreply@github.com.example"),
                _commit(repo, "Prefixed", committer="xnoreply@github.com"),
            ]
            self.assert_check(repo, [_finding(s) for s in reversed(near)], _note((upper, WEB)))

    def test_author_address_alone_is_reported(self):
        with TempRepo() as repo:
            _repo_requiring(repo, "warn")
            sha = _commit(repo, "Add notes", author=f"GitHub <{GITHUB}>")
            self.assert_check(repo, [_finding(sha)], "")

    def test_empty_commit_with_a_platform_address_is_noted_as_empty(self):
        with TempRepo() as repo:
            _repo_requiring(repo, "warn")
            sha = _empty_commit(repo, committer=GITHUB)
            self.assert_check(repo, [], _note((sha, EMPTY)))

    def test_list_replaces_the_default_and_an_empty_list_switches_the_skip_off(self):
        for listed, noted in (("[]", ""), ('["web@git.example"]', "web@git.example")):
            with self.subTest(listed), TempRepo() as repo:
                _repo_requiring(repo, "warn", f"platform_committers = {listed}")
                github = _commit(repo, "Edit page", committer=GITHUB)
                own = _commit(repo, "Own host", committer="web@git.example")
                if noted:
                    why = f"platform committer {noted}, not checked locally"
                    self.assert_check(repo, [_finding(github)], _note((own, why)))
                else:
                    self.assert_check(repo, [_finding(own), _finding(github)], "")

    def test_branch_cannot_add_its_own_address(self):
        with TempRepo() as repo:
            _repo_requiring(repo, "warn")
            repo.stage(
                ".clerk/config.toml",
                '[provenance]\nrequire_checked = "warn"\n'
                'platform_committers = ["mine@example.com"]\n',
            )
            sha = _commit(repo, "Add notes", committer="mine@example.com")
            self.assert_check(repo, [_finding(sha)], "")

    def test_every_format_names_the_skipped_commits_and_stays_well_formed(self):
        with TempRepo() as repo:
            _repo_requiring(repo, "block")
            empty = _empty_commit(repo)
            web = _commit(repo, "Edit page", committer=GITHUB)
            note = _note((web, WEB), (empty, EMPTY))
            parsers = {
                "json": json.loads,
                "sarif": json.loads,
                "codequality": json.loads,
                "junit": ElementTree.fromstring,
            }
            for style, parse in parsers.items():
                with self.subTest(style):
                    out, err = _output(repo, style)
                    parse(out)
                    self.assertEqual(err, note)
            out, err = _output(repo, "text")
            self.assertEqual((out.splitlines(keepends=True)[-1], err), (note, ""))

    def test_no_note_with_the_rule_off_or_for_marked_merge_and_bot_commits(self):
        for setting in (None, "warn"):
            with self.subTest(setting), TempRepo() as repo:
                _repo_requiring(repo, setting)
                _commit(repo, f"Edit page\n\n{MARK}", committer=GITHUB)
                _empty_commit(repo, f"Accept\n\n{MARK}")
                bot = "dependabot[bot] <49699333+dependabot[bot]@users.x>"
                _commit(repo, "Bump", author=bot, committer=GITHUB)
                repo.git("checkout", "-q", "-b", "side", "main")
                _commit(repo, f"Side\n\n{MARK}")
                repo.git("checkout", "-q", "feature")
                repo.git("merge", "-q", "--no-ff", "-m", "Merge side", "side")
                if setting is None:
                    _empty_commit(repo)
                self.assert_check(repo, [], "")

    def test_mode_rename_and_submodule_changes_are_not_empty(self):
        with TempRepo() as repo:
            repo.stage("a.md", "a\n")  # committed on main with the policy
            _repo_requiring(repo, "warn")
            # A branch can commit this file, and git then hides changes to the submodule.
            ignore = '[submodule "sub"]\n\tpath = sub\n\turl = x\n\tignore = all\n'
            repo.write(".gitmodules", ignore)
            changes = (
                ("update-index", "--chmod=+x", "a.md"),
                ("mv", "a.md", "b.md"),
                ("update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},sub"),
            )
            shas = []
            for change in changes:
                repo.git(*change)
                tree = repo.git("write-tree").strip()
                sha = repo.git("commit-tree", tree, "-p", "HEAD", "-m", "Change").strip()
                repo.git("update-ref", "HEAD", sha)
                shas.append(sha)
            self.assert_check(repo, [_finding(s) for s in reversed(shas)], "")

    def test_first_commit_is_judged_by_its_own_files(self):
        with TempRepo() as repo:
            _repo_requiring(repo, "warn")
            repo.git("config", "log.showRoot", "false")
            tree = repo.git("rev-parse", "HEAD^{tree}").strip()
            nothing = repo.git("mktree", data="").strip()
            full = repo.git("commit-tree", tree, "-m", "First").strip()
            empty = repo.git("commit-tree", nothing, "-m", "First, empty").strip()
            merge = ("commit-tree", tree, "-p", "HEAD", "-p", full, "-p", empty, "-m", "Join")
            repo.git("update-ref", "HEAD", repo.git(*merge).strip())
            self.assert_check(repo, [_finding(full)], _note((empty, EMPTY)))

    def test_commit_git_cannot_compare_is_reported(self):
        with TempRepo() as repo:
            _repo_requiring(repo, "warn")
            sha = _empty_commit(repo)
            for code in (None, 128):
                failed = mock.patch.object(git, "run_with_code", return_value=(code, ""))
                with self.subTest(code), failed:
                    config = load(repo.root, ref="main")
                    messages = [f.message for f in provenance.check([], config)]
                    self.assertEqual(messages, [_finding(sha)["message"]])
                    self.assertEqual(provenance.skipped_note(config), "")

    def test_separator_in_a_message_does_not_start_another_commit(self):
        with TempRepo() as repo:
            _repo_requiring(repo, "warn")
            sha = _commit(repo, "Add notes\n\n\x1e--output=stolen\x1e")
            self.assert_check(repo, [_finding(sha)], "")

    def test_mailmap_cannot_give_a_commit_the_platform_address(self):
        with TempRepo() as repo:
            _repo_requiring(repo, "warn")
            repo.git("config", "log.mailmap", "true")
            repo.stage(".mailmap", f"GitHub <{GITHUB}> <mine@example.com>\n")
            sha = _commit(repo, "Add notes", committer="mine@example.com")
            self.assert_check(repo, [_finding(sha)], "")

    def test_signed_commit_is_read_when_git_shows_signatures(self):
        with TempRepo() as repo:
            _repo_requiring(repo, "warn")
            repo.git("config", "log.showSignature", "true")
            web = _commit(repo, "Edit page", committer=GITHUB)
            raw = repo.git("cat-file", "commit", web)
            seal = "gpgsig -----BEGIN PGP SIGNATURE-----\n \n bad\n -----END PGP SIGNATURE-----"
            signed = raw.replace("\n\n", f"\n{seal}\n\n", 1)
            sha = repo.git("hash-object", "-t", "commit", "-w", "--stdin", data=signed).strip()
            repo.git("update-ref", "HEAD", sha)
            self.assert_check(repo, [], _note((sha, WEB)))
