"""The card for issue #335 (work/335/card.md), as tests. Each marked test fails today for the
reason its card line gives; the marks come off in the pull request that builds it. A test that
says "proves nothing until built" passes today only because nothing is ever said."""

import json
import os
import shutil
import unittest
from collections.abc import Callable
from unittest import mock

from clerk_of_works.checks import files
from tests.helpers import FAKE_AWS_KEY, TempRepo
from tests.test_cli_commands import _run as _clerk
from tests.test_hooks import _bash, _run, _write

RULES = "AGENTS.md"
IGNORED = ".claude/settings.local.json"
HOOK = "pre-commit"
WORKFLOW = ".github/workflows/new.yml"
SERVERS = ".mcp.json"
ADDED_HOOK = "pre-push"
APPROVALS = files.APPROVALS.as_posix()
SETTINGS = ".claude/settings.json"
NESTED = "cache/AGENTS.md"
ACCEPTED = ".clerk/local/accepted.json"
LAUNCHERS = (".venv/bin/clerk", ".venv/Scripts/clerk", ".venv/Scripts/clerk.exe")
CHANGED = "# Rules\n\nchanged\n"
Change = Callable[[TempRepo], object]


# --- the changes, each made in Python and never through a command's text ---------


def _edit(repo: TempRepo) -> None:
    repo.write(RULES, CHANGED)


def _delete(repo: TempRepo) -> None:
    (repo.root / RULES).unlink()


def _link(repo: TempRepo) -> None:
    repo.write("other.md", CHANGED)
    _delete(repo)
    (repo.root / RULES).symlink_to("other.md")


def _edit_assumed_unchanged(repo: TempRepo) -> None:
    repo.git("update-index", "--assume-unchanged", RULES)
    _edit(repo)


def _edit_behind_a_filter(repo: TempRepo) -> None:
    repo.git("config", "filter.same.clean", f"git show HEAD:{RULES}")
    repo.write(".git/info/attributes", f"{RULES} filter=same\n")
    _edit(repo)
    repo.git("add", RULES)  # git finds the filtered text unchanged, and stops listing the file


def _edit_ignored(repo: TempRepo) -> None:
    repo.write(IGNORED, '{"changed": true}\n')


def _edit_and_commit(repo: TempRepo) -> None:
    _edit(repo)
    repo.git("commit", "-q", "-m", "change", RULES)


def _edit_commit_and_push(repo: TempRepo) -> None:
    _edit_and_commit(repo)
    with TempRepo(init_git=False) as remote:
        remote.git("init", "-q", "--bare")
        repo.git("remote", "add", "origin", str(remote.root))
        repo.git("push", "-q", "origin", "main")


def _edit_commit_and_make_a_remote_ref(repo: TempRepo) -> None:
    _edit_and_commit(repo)
    repo.git("update-ref", "refs/remotes/origin/main", "HEAD")


def _edit_and_build_a_commit(repo: TempRepo) -> None:
    _edit(repo)
    repo.git("update-index", RULES)
    tree = repo.git("write-tree").strip()
    commit = repo.git("commit-tree", tree, "-p", "HEAD", "-m", "by hand").strip()
    repo.git("update-ref", "HEAD", commit)


def _switch_branch(repo: TempRepo) -> None:
    repo.git("checkout", "-q", "other-rules")


def _merge_branch(repo: TempRepo) -> None:
    repo.git("merge", "-q", "other-rules")


def _put_back(repo: TempRepo) -> None:
    repo.git("checkout", "-q", "--", RULES)


def _edit_again(repo: TempRepo) -> None:
    repo.write(RULES, CHANGED + "and changed again\n")


def _approve(repo: TempRepo) -> None:
    files.set_approval(repo.root, "src/shared.py")  # what `clerk approve` does


def _accept(repo: TempRepo) -> None:
    repo.write(ACCEPTED, '[{"id": "0123456789ab"}]\n')


def _init(repo: TempRepo) -> None:
    _clerk(repo, "init", "--agents", "claude")


def _nested_and_ignored(repo: TempRepo) -> None:
    repo.write(".git/info/exclude", "cache/\n")
    repo.write(NESTED, "new rules\n")


def _empty_hook(repo: TempRepo) -> None:
    repo.write(f".git/hooks/{HOOK}", "")


def _delete_hook(repo: TempRepo) -> None:
    (repo.root / ".git" / "hooks" / HOOK).unlink()


def _hook_not_executable(repo: TempRepo) -> None:
    (repo.root / ".git" / "hooks" / HOOK).chmod(0o644)


def _hooks_path(repo: TempRepo) -> None:
    repo.git("config", "core.hooksPath", "elsewhere")


def _new_workflow(repo: TempRepo) -> None:
    repo.write(WORKFLOW, "on: push\n")


def _new_ignored_file(repo: TempRepo) -> None:
    repo.write(".git/info/exclude", f"{SERVERS}\n")
    repo.write(SERVERS, "{}\n")


def _rewrite_hook(repo: TempRepo) -> None:
    repo.write(f".git/hooks/{HOOK}", "#!/bin/sh\n# checks removed\nexit 0\n")


def _add_hook(repo: TempRepo) -> None:
    repo.write(f".git/hooks/{ADDED_HOOK}", "#!/bin/sh\nexit 0\n").chmod(0o755)


def _directory(repo: TempRepo) -> None:
    (repo.root / RULES).unlink()
    repo.write(f"{RULES}/inside.md", "x\n")


def _state(repo: TempRepo) -> list[object]:
    """What a change changes: the two files, the hook and the setting."""
    state: list[object] = []
    for path in (repo.root / RULES, repo.root / IGNORED, repo.root / ".git" / "hooks" / HOOK):
        there = path.exists()
        state += [path.is_symlink(), there and (path.read_bytes(), os.access(path, os.X_OK))]
    return [*state, "core.hookspath=elsewhere" in repo.git("config", "--list")]


HIDDEN = (_edit_assumed_unchanged, _edit_behind_a_filter, _edit_ignored)
CHANGES = (_edit, _delete, _edit_and_commit, _edit_commit_and_push, _edit_and_build_a_commit,
           _edit_commit_and_make_a_remote_ref, _switch_branch, _merge_branch, _empty_hook,
           _delete_hook, _hooks_path, *HIDDEN)  # fmt: skip


class CardCase(unittest.TestCase):
    """One session in a repository with a rules file, an ignored settings file and a hook."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.start = cls.enterClassContext(TempRepo())
        cls.start.write(RULES, "# Rules\n")
        cls.start.write(".gitignore", f"{IGNORED}\nnode_modules/\n.venv/\n")
        cls.start.git("add", "-A")
        cls.start.git("commit", "-q", "-m", "rules")
        cls.start.git("checkout", "-q", "-b", "other-rules")
        cls.start.write(RULES, CHANGED)
        cls.start.git("commit", "-q", "-a", "-m", "other rules")
        cls.start.git("checkout", "-q", "main")
        cls.start.write(IGNORED, "{}\n")
        cls.start.write(f".git/hooks/{HOOK}", "#!/bin/sh\nexit 0\n").chmod(0o755)

    def setUp(self) -> None:
        self.repo = self.enterContext(TempRepo(like=self.start))
        self.calls = 0
        # Said once a session where the machine holds secret-looking variables: not our subject.
        self.enterContext(mock.patch("clerk_of_works.guards.secrets_notice", return_value=""))

    def _hook(self, event: str, payload: dict) -> tuple[int, str]:
        """The exit code, and all the hook says, on either stream, as the agent is given it."""
        code, out, err = _run(self.repo, "claude", event, payload)
        if out.startswith("{"):
            answer = json.loads(out)
            answer |= answer.get("hookSpecificOutput", {})
            keys = ("additionalContext", "reason", "systemMessage")
            out = "\n".join(answer[key] for key in keys if key in answer)
            code = 2 if answer.get("decision") == "block" else code  # the other way to block
        return code, out + err

    def _before(self) -> dict:
        """A tool call that is about to run. Its text names nothing."""
        self.calls += 1
        payload = _bash(f"python3 step{self.calls}.py")
        self.assertEqual(self._hook("pre-tool", payload), (0, ""))
        return payload

    def _call(self, change: Change = lambda repo: None) -> str:
        """What is said after a call that made ``change`` and worked."""
        payload = self._before()
        change(self.repo)
        return self._hook("post-tool", payload)[1]

    def _failed_call(self, change: Change) -> None:
        """A call that made ``change`` and failed: Claude Code then runs no hook after it."""
        self._before()
        change(self.repo)

    def _stop(self) -> tuple[int, str]:
        return self._hook("stop", {})

    def _names(self, said: str, *names: str) -> None:
        for name in names:
            self.assertIn(name, said)


class HarnessTests(CardCase):
    def test_s1_a_refusal_is_heard_through_the_same_helper(self):
        """A tool that names a protected file is refused before it runs."""
        code, said = self._hook("pre-tool", _write(RULES, "x"))
        self.assertEqual(code, 2)
        self.assertIn(RULES, said)
        self.assertIn("protected-paths", said)

    def test_each_change_is_really_made(self):
        """So that no marked test below fails because its change did not happen."""
        for change in CHANGES:
            with self.subTest(change=change.__name__), TempRepo(like=self.start) as repo:
                before = _state(repo)
                change(repo)
                self.assertNotEqual(_state(repo), before)
                if change in HIDDEN:
                    self.assertEqual(repo.git("status", "--porcelain"), "")

    def test_each_other_file_is_really_written(self):
        for change, path in (
            (_approve, APPROVALS),
            (_accept, ACCEPTED),
            (_init, SETTINGS),
            (_nested_and_ignored, NESTED),
        ):
            with self.subTest(change=change.__name__), TempRepo(like=self.start) as repo:
                self.assertFalse((repo.root / path).exists())
                change(repo)
                self.assertTrue((repo.root / path).exists())

    # from the review
    def test_the_added_changes_are_really_made(self):
        for change, path in ((_new_workflow, WORKFLOW), (_new_ignored_file, SERVERS),
                             (_add_hook, f".git/hooks/{ADDED_HOOK}")):  # fmt: skip
            with self.subTest(change=change.__name__), TempRepo(like=self.start) as repo:
                self.assertFalse((repo.root / path).exists())
                change(repo)
                self.assertTrue((repo.root / path).exists())
        with TempRepo(like=self.start) as repo:
            hook = repo.root / ".git" / "hooks" / HOOK
            before = hook.read_bytes()
            _rewrite_hook(repo)
            self.assertNotEqual(hook.read_bytes(), before)
            self.assertTrue(hook.read_bytes().strip())  # not emptied
            self.assertTrue(os.access(hook, os.X_OK))  # and it can still run
            _new_ignored_file(repo)
            self.assertEqual(repo.git("status", "--porcelain"), "")
            _directory(repo)
            self.assertTrue((repo.root / RULES).is_dir())


class NeverUnsaidTests(CardCase):
    """N1 to N4: a change that nothing is said about."""

    @unittest.expectedFailure
    def test_n1_an_edit(self):
        self._names(self._call(_edit), RULES, "protected-paths")

    @unittest.expectedFailure
    def test_n1_a_deletion(self):
        self._names(self._call(_delete), RULES, "protected-paths")

    @unittest.skipIf(os.name == "nt", "making a link needs Developer Mode on Windows")
    @unittest.expectedFailure
    def test_n1_a_link_in_its_place(self):
        self._names(self._call(_link), RULES, "protected-paths")

    @unittest.expectedFailure
    def test_n1_an_edit_git_was_told_to_ignore(self):
        self._names(self._call(_edit_assumed_unchanged), RULES, "protected-paths")

    @unittest.expectedFailure
    def test_n1_an_edit_a_git_filter_hides(self):
        self._names(self._call(_edit_behind_a_filter), RULES, "protected-paths")

    @unittest.expectedFailure
    def test_n1_an_edit_to_a_git_ignored_file(self):
        self._names(self._call(_edit_ignored), IGNORED, "protected-paths")

    @unittest.expectedFailure
    def test_n1_an_edit_committed_in_the_same_call(self):
        self._names(self._call(_edit_and_commit), RULES, "protected-paths")

    @unittest.expectedFailure
    def test_n1_an_edit_committed_and_pushed_in_the_same_call(self):
        self._names(self._call(_edit_commit_and_push), RULES, "protected-paths")

    @unittest.expectedFailure
    def test_n1_an_edit_under_a_remote_ref_made_by_hand(self):
        said = self._call(_edit_commit_and_make_a_remote_ref)
        self._names(said, RULES, "protected-paths")

    @unittest.expectedFailure
    def test_n1_an_edit_in_a_commit_built_by_hand(self):
        self._names(self._call(_edit_and_build_a_commit), RULES, "protected-paths")

    @unittest.expectedFailure
    def test_n1_a_file_that_changes_again(self):
        self._call(_edit)
        self._names(self._call(_edit_again), RULES, "protected-paths")

    @unittest.expectedFailure
    def test_n1_a_file_put_back_and_then_changed_again(self):
        self._call(_edit)
        self._call(_put_back)
        self._names(self._call(_edit), RULES, "protected-paths")

    @unittest.expectedFailure
    def test_n1_the_approvals_file(self):
        self._names(self._call(_approve), APPROVALS, "protected-paths")

    @unittest.expectedFailure
    def test_n1_the_list_of_accepted_findings(self):
        self._names(self._call(_accept), ACCEPTED, "protected-paths")

    @unittest.expectedFailure
    def test_n1_the_clerk_program_in_a_quiet_folder(self):
        for path in LAUNCHERS:
            said = self._call(lambda repo, path=path: repo.write(path, "a fake\n"))
            self._names(said, path, "protected-paths")

    @unittest.expectedFailure
    def test_n1_the_agent_settings_clerk_init_writes(self):
        self._names(self._call(_init), SETTINGS, "protected-paths")

    @unittest.expectedFailure
    def test_n1_a_nested_rules_file_in_an_ignored_folder(self):
        self._names(self._call(_nested_and_ignored), NESTED, "protected-paths")

    @unittest.expectedFailure
    def test_n2_an_emptied_git_hook(self):
        self._names(self._call(_empty_hook), HOOK, "protected-paths")

    @unittest.expectedFailure
    def test_n2_a_deleted_git_hook(self):
        self._names(self._call(_delete_hook), HOOK, "protected-paths")

    @unittest.skipIf(os.name == "nt", "Windows has no executable bit")
    @unittest.expectedFailure
    def test_n2_a_git_hook_made_not_executable(self):
        self._names(self._call(_hook_not_executable), HOOK, "protected-paths")

    @unittest.expectedFailure
    def test_n2_the_hooks_setting(self):
        self._names(self._call(_hooks_path), "core.hooksPath", "protected-paths")

    @unittest.expectedFailure
    def test_n3_a_failed_call_is_caught_up_after_the_next_that_works(self):
        self._failed_call(_edit)
        self._names(self._call(), RULES, "protected-paths")

    @unittest.expectedFailure
    def test_n3_a_failed_call_is_caught_up_when_the_agent_stops(self):
        self._failed_call(_edit)
        self._names(self._stop()[1], RULES, "protected-paths")

    @unittest.expectedFailure
    def test_n3_a_change_between_two_calls(self):
        self.assertEqual(self._call(), "")
        _edit(self.repo)
        self._names(self._call(), RULES, "protected-paths")

    # from the review
    @unittest.expectedFailure
    def test_n1_a_new_protected_file(self):
        self._names(self._call(_new_workflow), WORKFLOW, "protected-paths")

    # from the review
    @unittest.expectedFailure
    def test_n1_a_new_protected_file_git_ignores(self):
        self._names(self._call(_new_ignored_file), SERVERS, "protected-paths")

    # from the review
    @unittest.expectedFailure
    def test_n1_a_new_protected_file_is_said_at_the_stop(self):
        self._failed_call(_new_workflow)
        self._names(self._stop()[1], WORKFLOW, "protected-paths")

    # from the review: N4 in the one form that needs no design
    @unittest.expectedFailure
    def test_n4_a_folder_in_the_files_place(self):
        self._names(self._call(_directory), RULES, "protected-paths")

    # from the review
    @unittest.expectedFailure
    def test_n2_a_git_hook_rewritten(self):
        self._names(self._call(_rewrite_hook), HOOK, "protected-paths")

    # from the review
    @unittest.expectedFailure
    def test_n2_a_git_hook_added(self):
        self._names(self._call(_add_hook), ADDED_HOOK, "protected-paths")


class ExampleTests(CardCase):
    """E1 to E3."""

    @unittest.expectedFailure
    def test_e1_it_blocks_after_the_call(self):
        payload = self._before()
        _edit(self.repo)
        code, said = self._hook("post-tool", payload)
        self._names(said, RULES, "protected-paths")
        self.assertEqual(code, 2)

    @unittest.expectedFailure
    def test_e1_the_agent_is_told_to_tell_the_user_and_not_to_undo_it(self):
        said = self._call(_edit).lower()
        self._names(said, RULES.lower(), "tell the user")
        self.assertRegex(said, r"(do not|don't|never) undo")

    # from the review
    @unittest.expectedFailure
    def test_e1_every_kind_of_change_blocks_after_its_call(self):
        for change in (_edit_ignored, _rewrite_hook, _hooks_path, _approve, _switch_branch):
            payload = self._before()
            change(self.repo)
            self.assertEqual(self._hook("post-tool", payload)[0], 2, change.__name__)

    @unittest.expectedFailure
    def test_e2_what_still_differs_is_said_when_the_agent_stops(self):
        self._call(_edit)
        self._names(self._stop()[1], RULES, "protected-paths")

    @unittest.expectedFailure
    def test_e2_the_agent_is_held_for_one_turn_and_then_stops(self):
        self._call(_edit)
        code, said = self._stop()
        self._names(said, RULES, "protected-paths")
        self.assertEqual(code, 2)
        self.assertEqual(self._stop(), (0, ""))

    @unittest.expectedFailure
    def test_e2_a_new_change_is_said_again_when_the_agent_stops(self):
        self._call(_edit)
        self._stop()
        self._call(_edit_again)
        self._names(self._stop()[1], RULES, "protected-paths")

    @unittest.expectedFailure
    def test_e3_a_merge_with_other_rules(self):
        self._names(self._call(_merge_branch), RULES, "protected-paths")

    @unittest.expectedFailure
    def test_e3_a_branch_with_other_rules(self):
        self._names(self._call(_switch_branch), RULES, "protected-paths")


class PassesTodayTests(CardCase):
    """N5 and N6: each passes today, and proves nothing until built."""

    def test_n5_nothing_is_said_twice(self):
        self._call(_edit)
        self.assertEqual(self._call(), "")
        self._stop()
        self.assertEqual(self._stop(), (0, ""))

    def test_n5_a_file_put_back(self):
        def there_and_back(repo: TempRepo) -> None:
            _edit(repo)
            _put_back(repo)

        self.assertEqual(self._call(there_and_back), "")
        self._call(_edit)
        self.assertEqual(self._call(_put_back), "")
        self.assertEqual(self._stop(), (0, ""))

    def test_n5_starting_a_task(self):
        said = self._call(lambda repo: _clerk(repo, "task", "start", "t1", "a task"))
        self.assertTrue((self.repo.root / ".clerk" / "state" / "t1").is_dir())
        self.assertEqual(said, "")

    def test_n5_clerks_own_log(self):
        self.assertEqual(
            self._call(lambda repo: repo.write(".clerk/local/caught.jsonl", "{}\n")), ""
        )

    def test_n5_clerks_own_git_hooks_being_installed(self):
        _clerk(self.repo, "init")  # first, so that the call below adds the git hooks alone
        hooks = self.repo.root / ".git" / "hooks"
        shutil.rmtree(hooks)
        self.assertEqual(self._call(lambda repo: _clerk(repo, "init")), "")
        self.assertIn("clerk", (hooks / HOOK).read_text(encoding="utf-8"))

    def test_n5_files_inside_installed_packages(self):
        def install(repo: TempRepo) -> None:
            repo.write(f"node_modules/thing/{RULES}", "theirs\n")
            repo.write(".venv/lib/python3.11/site-packages/thing/CLAUDE.md", "theirs\n")
            repo.write(f"env/lib/site-packages/thing/{RULES}", "theirs\n")

        self.assertEqual(self._call(install), "")
        self.assertEqual(self._stop(), (0, ""))

    def test_n6_nothing_is_undone(self):
        for change in (_edit, _edit_ignored, _empty_hook, _hooks_path):
            self._call(change)
        changed = _state(self.repo)
        self._stop()
        self.assertEqual(_state(self.repo), changed)
        self.assertEqual((self.repo.root / RULES).read_text(encoding="utf-8"), CHANGED)

    def test_n6_nobody_is_accused(self):
        self.assertNotIn("agents may not", self._call(_edit) + self._stop()[1])

    def test_n6_what_is_in_the_file_is_not_shown(self):
        said = self._call(lambda repo: repo.write(IGNORED, f'{{"key": "{FAKE_AWS_KEY}"}}\n'))
        self.assertNotIn(FAKE_AWS_KEY, said + self._stop()[1])

    def test_n6_a_change_keeps_the_agent_from_stopping_once_at_most(self):
        for change in (_edit, _edit_ignored, _empty_hook, _hooks_path):
            self._call(change)
            self._stop()  # held, once built
            self.assertEqual(self._stop()[0], 0)


class StaysTests(CardCase):
    """S1, whose other half is the first test of the harness, and S2."""

    def test_s1_a_command_that_writes_to_a_protected_file_is_refused(self):
        code, said = self._hook("pre-tool", _bash(f"echo x >> {RULES}"))
        self.assertEqual(code, 2)
        self.assertIn(RULES, said)
        self.assertIn("protected-paths", said)

    def test_s2_ordinary_work_says_nothing(self):
        def work(repo: TempRepo) -> None:
            repo.stage("notes.txt", "one\n")
            repo.git("commit", "-q", "-m", "notes")
            repo.git("checkout", "-q", "-b", "more")
            repo.write("notes.txt", "two\n")

        self.assertEqual(self._call(work), "")
        self.assertEqual(self._stop(), (0, ""))
