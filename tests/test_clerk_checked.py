"""Every commit the hook sees is marked, and CI lists the ones without the mark (#214)."""

import contextlib
import io
import json
import os
import unittest
from unittest import mock

from clerk_of_works import __version__, cli, trailers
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

    def test_mark_is_read_in_any_case_with_space_before_the_colon(self):
        self.assertEqual(trailers.checked("Fix\n\nCLERK-CHECKED\t: 0.7.2\n"), "0.7.2")
        self.assertEqual(trailers.checked("Fix\n\nClerk-Checked:\n"), "")


def _branch_check(repo: TempRepo) -> list[dict]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        cli.main(["-C", str(repo.root), "check", "--base", "main", "--format", "json"])
    return [f for f in json.loads(out.getvalue())["findings"] if f["rule"] == "unchecked-commit"]


def _repo_requiring(repo: TempRepo, setting: str | None) -> None:
    if setting:
        repo.write(".clerk/config.toml", f'[provenance]\nrequire_checked = "{setting}"\n')
        repo.git("add", "-f", ".clerk/config.toml")
        repo.git("commit", "-q", "-m", "policy")
    repo.git("checkout", "-q", "-b", "feature")


def _commit(repo: TempRepo, message: str, *, author: str = "") -> str:
    name = f"docs/{message.split()[0].lower()}.md"  # one file each, so merges are clean
    repo.write(name, f"{message}\n")
    repo.git("add", "-f", name)
    extra = ["--author", author] if author else []
    repo.git("commit", "-q", "-m", message, *extra)
    return repo.git("rev-parse", "HEAD").strip()


@mock.patch.dict(os.environ, CLEAN_ENV, clear=True)
class UncheckedCommitTests(unittest.TestCase):
    def test_commit_without_mark_is_reported_with_id_rule_and_fix(self):
        with TempRepo() as repo:
            _repo_requiring(repo, "warn")
            sha = _commit(repo, "Add notes")
            _commit(repo, f"More notes\n\nclerk-checked : {__version__}")
            (finding,) = _branch_check(repo)
            self.assertEqual(finding["severity"], "warn")
            self.assertIn(sha[:10], finding["message"])
            self.assertIn("clerk init", finding["fix"])
            self.assertIn("mise run hooks", finding["fix"])

    def test_block_setting_blocks(self):
        with TempRepo() as repo:
            _repo_requiring(repo, "block")
            _commit(repo, "Add notes")
            self.assertEqual([f["severity"] for f in _branch_check(repo)], ["block"])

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
            self.assertEqual([agent[:10] in f["message"] for f in _branch_check(repo)], [True])
