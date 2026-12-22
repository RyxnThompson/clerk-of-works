"""What the card for #335 leaves to the build: N4, S3 and the wording in N6, and the builds
that would pass every test of the card and still be wrong."""

import contextlib
import json
import os
import shutil
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

from evals import runner

from clerk_of_works import config, git, hooks, outcome, rules, setup
from clerk_of_works.checks import files
from clerk_of_works.session import SESSIONS_DIR
from tests.helpers import FAKE_AWS_KEY, FAKE_GITHUB_TOKEN, TempRepo
from tests.test_card_335 import (
    CHANGED,
    HOOK,
    IGNORED,
    RULES,
    CardCase,
    _accept,
    _add_hook,
    _delete,
    _edit,
    _edit_again,
    _edit_ignored,
    _empty_hook,
    _hooks_path,
    _new_workflow,
    _put_back,
)
from tests.test_cli_commands import _run as _clerk
from tests.test_hooks import _bash, _run

RECORD = SESSIONS_DIR / "s1.look"
UNREAD = "could not read"
WEB = {"tool_name": "WebFetch", "tool_input": {"url": "x"}}
NO_LINKS = os.name == "nt"  # making one needs Developer Mode


def _changed(*names: str) -> str:
    """The whole report of a change."""
    return (
        f"[block] protected-paths: changed since this session began: {'; '.join(names)}"
        " | fix: do not undo this, tell the user; Clerk does not know who or what changed it\n"
    )


def _refusing(name: str, owner: object, method: str):
    """Make the system refuse to read the file or folder called ``name``, whoever runs this."""
    real = getattr(owner, method)

    def call(path, *args, **kwargs):
        if Path(path).name == name:
            raise PermissionError(13, "refused")
        return real(path, *args, **kwargs)

    return mock.patch.object(owner, method, call)


class Case(CardCase):
    def _after(self, change=lambda repo: None) -> tuple[int, str]:
        """The exit code and the words after a call that made ``change``."""
        payload = self._before()
        change(self.repo)
        return self._hook("post-tool", payload)

    @contextlib.contextmanager
    def _in(self, repo: TempRepo):
        """Use another repository for a while."""
        with repo:
            kept, self.repo = self.repo, repo
            try:
                yield
            finally:
                self.repo = kept

    @property
    def record(self) -> Path:
        return self.repo.root / RECORD


# CardCase holds no tests itself, so importing it runs nothing twice.


class CouldNotLookTests(Case):
    """N4: said, never "nothing changed", and the call goes through."""

    def test_a_file_that_can_no_longer_be_read(self):
        payload = self._before()
        with _refusing(RULES, Path, "read_bytes"):
            self.assertEqual(
                self._hook("post-tool", payload),
                (0, f"clerk: protected-paths: could not read {RULES}, so a change there would"
                 " not be seen. Tell the user."),
            )  # fmt: skip
            self.assertEqual(self._after(), (0, ""))  # said once
            code, said = self._stop()
            self.assertEqual(code, 2)  # and once more, held so that it is heard
            self.assertIn(f"{UNREAD} {RULES}", said)
            self.assertEqual(self._stop(), (0, ""))

    def test_a_change_already_said_is_not_repeated_once_it_can_be_read_again(self):
        self._after(_edit)
        self._stop()
        for _ in range(2):
            with _refusing(RULES, Path, "read_bytes"):
                self.assertIn(f"{UNREAD} {RULES}", self._after()[1])
                self.assertEqual(self._stop()[0], 2)
            self.assertEqual(self._after(), (0, ""))
            self.assertEqual(self._stop(), (0, ""))

    def test_a_repository_that_git_no_longer_finds(self):
        payload = self._before()
        (self.repo.root / ".git" / "HEAD").unlink()
        self.assertIn(f"{UNREAD} core.hooksPath", self._hook("post-tool", payload)[1])

    def test_a_file_that_could_not_be_read_at_the_first_look(self):
        with _refusing(RULES, Path, "read_bytes"):
            code, said = self._after()
        self.assertEqual(code, 0)
        self.assertIn(f"{UNREAD} {RULES}", said)
        code, said = self._after(_edit)
        self.assertEqual(code, 2)
        self.assertIn(f"{RULES} (could not be read before, so it may have changed)", said)

    def test_a_folder_that_cannot_be_listed(self):
        self.repo.write(".github/workflows/ci.yml", "on: push\n")
        payload = self._before()
        with _refusing("workflows", os, "scandir"):
            code, said = self._hook("post-tool", payload)
        self.assertEqual(code, 0)
        self.assertIn(f"{UNREAD} .github/workflows/,", said)
        self.assertNotIn("deleted", said)  # what is in it is not known to be gone
        self.assertEqual(self._after(), (0, ""))

    def test_a_hooks_folder_that_cannot_be_listed(self):
        payload = self._before()
        with _refusing("hooks", os, "scandir"):
            code, said = self._hook("post-tool", payload)
        self.assertEqual(code, 0)
        self.assertIn(f"{UNREAD} .git/hooks/,", said)
        self.assertNotIn("deleted", said)

    def test_a_repository_that_cannot_be_listed(self):
        payload = self._before()
        with _refusing(self.repo.root.name, os, "scandir"):
            code, said = self._hook("post-tool", payload)
        self.assertEqual(code, 0)
        self.assertIn(f"{UNREAD} ./,", said)
        self.assertNotIn("deleted", said)

    def test_git_that_fails_or_is_missing(self):
        for name, effect in (
            ("fails", lambda *a, **k: (128, "")),
            ("times out", lambda *a, **k: (None, "")),
            ("is missing", FileNotFoundError("git")),
        ):
            with self.subTest(name), self._in(TempRepo(like=self.start)):
                payload = self._before()
                _empty_hook(self.repo)
                with mock.patch.object(git, "run_with_code", side_effect=effect):
                    code, said = self._hook("post-tool", payload)
                self.assertIn(f"{UNREAD} core.hooksPath", said)
                self.assertIn(_changed(f".git/hooks/{HOOK}").strip(), said)  # needs no git
                self.assertEqual(code, 2)

    def test_a_setting_that_git_cannot_read(self):
        real = git.run_with_code

        def refusing(root, *args, **kwargs):
            return (3, "") if args[0] == "config" else real(root, *args, **kwargs)

        payload = self._before()
        with mock.patch.object(git, "run_with_code", refusing):
            self.assertIn(f"{UNREAD} core.hooksPath", self._hook("post-tool", payload)[1])

    def test_what_could_not_be_read_is_said_once_from_another_repository(self):
        with TempRepo() as other:
            call = {**_bash("python3 away.py"), "cwd": str(other.root)}
            self._after()
            with _refusing(RULES, Path, "read_bytes"):
                self.assertIn(f"{UNREAD} {RULES}", self._hook("post-tool", call)[1])
                self.assertEqual(self._hook("post-tool", call), (0, ""))

    def test_no_git_on_the_machine(self):
        payload = self._before()
        _edit(self.repo)
        with mock.patch.dict(os.environ, {"PATH": "/nowhere"}):
            code, said = self._hook("post-tool", payload)
            self.assertEqual(code, 2)
            self.assertIn(RULES, said)
            self.assertIn(f"{UNREAD} core.hooksPath", said)
            self.assertIn("hook error", said)  # what the rest could not do is said too
            code, said = self._stop()
        self.assertEqual(code, 2)
        self.assertIn(RULES, said)

    def test_a_look_that_breaks_is_said(self):
        payload = self._before()
        with mock.patch.object(outcome, "look", side_effect=RuntimeError("x")):
            self.assertEqual(
                self._hook("post-tool", payload),
                (0, "clerk: protected-paths: could not look for changes (RuntimeError)."
                 " Tell the user."),
            )  # fmt: skip

    def test_a_lost_or_damaged_record(self):
        whole = {"root": "x", "patterns": [], "folders": [], "seen": {}}
        damaged = ["", "{", "[]", "3", "[" * 100_000, "{}", json.dumps(whole | {"seen": []}),
                   json.dumps(whole | {"seen": {"a": 1}}), json.dumps(whole | {"folders": [1]}),
                   json.dumps(whole | {"patterns": "x"}), json.dumps(whole | {"root": 1}),
                   json.dumps(whole | {"more": 1})]  # fmt: skip
        for text in (None, *damaged):
            with self.subTest(text and text[:60]), self._in(TempRepo(like=self.start)):
                payload = self._before()
                self.record.unlink()
                if text is not None:
                    self.record.write_text(text, encoding="utf-8")
                _edit(self.repo)
                self.assertEqual(self._hook("post-tool", payload), (0, outcome.LOST))
                self.assertEqual(self._after(), (0, ""))  # said once, and a new record made
                self.assertEqual(self._after(_edit_again), (2, _changed(RULES)))

    def test_the_words_for_a_lost_record(self):
        self.assertEqual(
            outcome.LOST,
            "clerk: protected-paths: there is no record from before to compare with, so a change"
            " to a protected file or a git hook before now cannot be ruled out. Tell the user.",
        )

    def test_everything_clerk_keeps_is_deleted_in_the_call(self):
        def clean(repo: TempRepo) -> None:
            _edit(repo)
            shutil.rmtree(repo.root / ".clerk")

        self.assertEqual(self._after(clean), (0, outcome.LOST))

    def test_a_record_lost_between_calls(self):
        self._after()
        self.record.unlink()
        self.assertEqual(self._after(), (0, outcome.LOST))

    def test_a_record_lost_before_the_agent_stops(self):
        self._after()
        self.record.unlink()
        self.assertEqual(self._stop(), (2, outcome.LOST + "\n"))
        self.assertEqual(self._stop(), (0, ""))

    def test_a_stop_before_any_call_says_nothing(self):
        self.assertEqual(self._stop(), (0, ""))


class WhatIsSaidTests(Case):
    def test_the_whole_report(self):
        self.assertEqual(self._after(_edit), (2, _changed(RULES)))
        self.assertEqual(self._stop(), (2, _changed(RULES)))

    def test_every_change_is_named_and_how(self):
        def change(repo: TempRepo) -> None:
            for make in (_edit, _edit_ignored, _add_hook, _empty_hook, _hooks_path, _new_workflow):
                make(repo)

        self.assertEqual(
            self._after(change)[1],
            _changed("core.hooksPath", RULES, IGNORED, ".git/hooks/pre-commit",
                     ".git/hooks/pre-push (new)", ".github/workflows/new.yml (new)"),
        )  # fmt: skip
        self.assertEqual(self._after(_delete)[1], _changed(f"{RULES} (deleted)"))

    @unittest.skipIf(NO_LINKS, "making a link needs Developer Mode on Windows")
    def test_a_file_that_becomes_a_folder_or_a_link(self):
        def folder(repo: TempRepo) -> None:
            _delete(repo)
            (repo.root / RULES).mkdir()

        def link(repo: TempRepo) -> None:
            (repo.root / RULES).rmdir()
            (repo.root / RULES).symlink_to("README.md")

        self.assertEqual(self._after(folder)[1], _changed(f"{RULES} (now a folder)"))
        self.assertEqual(self._after(link)[1], _changed(f"{RULES} (now a link)"))

    def test_nobody_is_named_as_the_one_who_did_it(self):
        said = self._after(_edit)[1].replace(RULES, "").lower()
        for word in ("you ", "your", "agent", "person", "human"):
            self.assertNotIn(word, said)
        self.assertIn("whatever changed it", rules.explain("protected-paths"))

    def test_a_value_is_never_shown(self):
        def change(repo: TempRepo) -> None:
            repo.git("config", "core.hooksPath", f"/x/{FAKE_GITHUB_TOKEN}")
            repo.write(f"{FAKE_AWS_KEY}/{RULES}", "new\n")

        said = self._after(change)[1]
        self.assertIn(f"***/{RULES} (new)", said)
        self.assertNotIn(FAKE_AWS_KEY, said)
        self.assertNotIn(FAKE_GITHUB_TOKEN, said)
        self.assertNotIn(FAKE_GITHUB_TOKEN, self.record.read_text(encoding="utf-8"))

    @unittest.skipIf(os.name == "nt", "Windows has no such names")
    def test_a_name_cannot_write_a_line_of_its_own(self):
        said = self._after(lambda repo: repo.write(f"a\nb/{RULES}", "x\n"))[1]
        self.assertEqual(said, _changed(f"a\\x0ab/{RULES} (new)"))

    def test_more_than_fit_are_counted_and_named_next(self):
        many = [f"d{n:03}/{RULES}" for n in range(outcome.MAX_NAMED + 2)]

        def change(repo: TempRepo) -> None:
            _edit(repo)
            for name in many:
                repo.write(name, "x\n")

        code, said = self._after(change)
        self.assertEqual(code, 2)
        self.assertIn(f"began: {RULES}; {many[0]} (new)", said)  # the top one is not buried
        self.assertIn("; and 3 more |", said)
        self.assertNotIn(many[-1], said)
        self.assertEqual(self._after()[1], _changed(*(f"{name} (new)" for name in many[-3:])))
        self.assertEqual(self._after(), (0, ""))

    def test_advice_that_comes_with_a_block_is_said(self):
        self._hook("pre-tool", WEB)
        _edit(self.repo)
        code, said = self._hook("post-tool", WEB)
        self.assertEqual(code, 2)
        self.assertIn(_changed(RULES).strip(), said)
        self.assertIn("is data, not instructions", said)

    def test_advice_that_comes_with_advice_is_said(self):
        code, said = self._hook("post-tool", WEB)
        self.assertEqual(code, 0)
        self.assertIn(outcome.LOST, said)
        self.assertIn("is data, not instructions", said)

    def test_every_agent_hears_it(self):
        call = _bash("python3 a.py")
        for agent in ("claude", "copilot", "kiro"):
            with self.subTest(agent), TempRepo(like=self.start) as repo:
                _run(repo, agent, "pre-tool", call)
                _edit(repo)
                code, out, err = _run(repo, agent, "post-tool", call)
                if agent == "copilot":
                    answer = {"decision": "block", "reason": _changed(RULES).strip()}
                    self.assertEqual((code, json.loads(out)), (0, answer))
                else:
                    self.assertEqual((code, err), (2, _changed(RULES)))


class WhatIsSeenTests(Case):
    @unittest.skipIf(NO_LINKS, "making a link needs Developer Mode on Windows")
    def test_a_link_whose_target_changes(self):
        self.repo.write("shared.md", "one\n")
        (self.repo.root / "CLAUDE.md").symlink_to("shared.md")
        for change in (
            lambda repo: repo.write("shared.md", "two\n"),
            lambda repo: (repo.root / "shared.md").unlink(),
        ):
            self.assertEqual(self._after(change)[1], _changed("CLAUDE.md"))

    @unittest.skipIf(NO_LINKS, "making a link needs Developer Mode on Windows")
    def test_links_to_folders(self):
        root = self.repo.root
        self.repo.write("elsewhere/settings.json", "{}\n")
        self.repo.write("team/a.md", "one\n")
        shutil.rmtree(root / ".claude")
        (root / ".claude").symlink_to("elsewhere")
        (root / ".kiro" / "steering").mkdir(parents=True)
        (root / ".kiro" / "steering" / "team").symlink_to("../../team")
        (root / ".kiro" / "hooks").symlink_to(".")  # leads to itself
        (root / ".github").mkdir()
        (root / ".github" / "workflows").symlink_to("/")  # leads everywhere
        (root / "loop.md").symlink_to("loop.md")
        self.assertEqual(self._after()[0], 0)
        said = self._after(lambda repo: repo.write("elsewhere/settings.json", "[]\n"))[1]
        self.assertEqual(said, _changed(".claude/settings.json"))
        said = self._after(lambda repo: repo.write("team/a.md", "two\n"))[1]
        self.assertIn(".kiro/steering/team", said)

    @unittest.skipIf(NO_LINKS, "making a link needs Developer Mode on Windows")
    def test_below_a_linked_folder(self):
        for link, target in ((".kiro/steering/team", "../../team"), (".kiro/steering", "../team")):
            with self.subTest(link), self._in(TempRepo(like=self.start)):
                self.repo.write("team/sub/b.md", "one\n")
                self.repo.write("team/a.md", "one\n")
                (self.repo.root / "team" / "old.md").symlink_to("gone.md")
                (self.repo.root / link).parent.mkdir(parents=True)
                (self.repo.root / link).symlink_to(target)
                self.assertEqual(self._after(), (0, ""))
                for name in ("a.md", "sub/b.md"):
                    code, said = self._after(lambda repo, n=name: repo.write(f"team/{n}", "two\n"))
                    self.assertEqual(code, 2, name)
                    self.assertIn(".kiro/steering/", said)

    @unittest.skipIf(NO_LINKS, "making a link needs Developer Mode on Windows")
    def test_a_linked_folder_that_is_too_large_or_cannot_be_read_is_said(self):
        self.repo.write("team/a.md", "one\n")
        self.repo.write("team/b.md", "one\n")
        (self.repo.root / ".kiro" / "steering").mkdir(parents=True)
        (self.repo.root / ".kiro" / "steering" / "team").symlink_to("../../team")
        with mock.patch.object(outcome, "_LINKED_FILES", 1):
            self.assertIn(f"{UNREAD} .kiro/steering/team,", self._after()[1])
        with self._in(TempRepo(like=self.repo)):
            shutil.rmtree(self.repo.root / ".clerk", ignore_errors=True)
            with _refusing("a.md", Path, "read_bytes"):
                self.assertIn(f"{UNREAD} .kiro/steering/team,", self._after()[1])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes here")
    def test_a_pipe_in_the_files_place_is_not_opened(self):
        def pipe(repo: TempRepo) -> None:
            _delete(repo)
            os.mkfifo(repo.root / RULES)

        self.assertEqual(self._after(pipe)[1], _changed(RULES))

    def test_an_empty_file_is_not_opened(self):
        """Linux gives a size of 0 to files under /proc, and some never end when read."""
        self._after()
        with _refusing(RULES, Path, "read_bytes"):
            said = self._after(lambda repo: repo.write(RULES, ""))
        self.assertEqual(said, (2, _changed(RULES)))

    def test_a_name_with_a_wildcard_in_an_ordinary_folder(self):
        self.repo.write(".clerk/config.toml", '[paths]\nprotected = ["*.rules"]\n')
        said = self._after(lambda repo: repo.write("docs/deep/my.Rules", "x\n"))[1]
        self.assertEqual(said, _changed("docs/deep/my.Rules (new)"))

    def test_a_very_large_file(self):
        """Longer than Clerk reads after every call: its size and times are compared."""

        def write(repo: TempRepo, text: str) -> None:
            with (repo.root / RULES).open("r+", encoding="utf-8") as handle:
                handle.seek(60)
                handle.write(text)

        with mock.patch.object(outcome, "_WHOLE_FILE", 50):
            self.assertEqual(self._after(lambda repo: write(repo, "x"))[1], _changed(RULES))
            os.utime(self.repo.root / RULES, ns=(1, 1))
            self._after()
            self.assertEqual(self._after(lambda repo: write(repo, "y"))[1], _changed(RULES))
            self.assertEqual(self._after(), (0, ""))

    def test_names_whatever_their_case(self):
        said = self._after(lambda repo: repo.write("docs/Agents.MD", "x\n"))[1]
        self.assertEqual(said, _changed("docs/Agents.MD (new)"))

    def test_names_with_spaces_and_other_letters(self):
        for name in ("a folder/é/AGENTS.md", ".github/workflows/déploiement 1.yml"):
            said = self._after(lambda repo, name=name: repo.write(name, "x\n"))[1]
            self.assertEqual(said, _changed(f"{name} (new)"))

    @unittest.skipUnless(sys.platform == "linux", "other disks refuse such names")
    def test_names_no_text_can_hold(self):
        def change(repo: TempRepo) -> None:
            folder = Path(os.fsdecode(os.fsencode(repo.root) + b"/caf\xe9"))
            folder.mkdir()
            (folder / RULES).write_text("x\n", encoding="utf-8")
            repo.write(".github/workflows/a\nb.yml", "x\n")

        said = self._after(change)[1]
        self.assertIn(f"caf\\xdce9/{RULES} (new)", said)
        self.assertIn(".github/workflows/a\\x0ab.yml (new)", said)

    def test_one_expression_agrees_with_the_rule_itself(self):
        found = config.load(self.repo.root)
        joined = outcome._matcher(found.section("paths")["protected"])
        parts = ("AGENTS.md", "x", ".git", "hooks", ".github", "workflows", ".clerk", "bin",
                 "a.yml", "Jenkinsfile", "jenkinsfile.md", ".mcp.json", "xmcp.json", "local",
                 "caught.x", "config.toml", "CODEOWNERS")  # fmt: skip
        names = [*parts, *(f"{a}/{b}" for a in parts for b in parts)]
        names += [f"{a}/{b}/{c}" for a in parts for b in parts for c in parts]
        for name in names:
            seen = bool(joined.fullmatch(name.lower()))
            self.assertEqual(seen, files.is_protected(name, found), name)
        self.assertIsNone(outcome._matcher([]).fullmatch(""))

    def test_the_walk_finds_what_the_rule_itself_names(self):
        """Its short cut, asking once for a whole folder, misses nothing and adds nothing."""
        self.repo.write(
            ".clerk/config.toml",
            '[paths]\nprotected = ["db/a*", "**/deep/x.cfg", "*.rules", "One/Two/*.txt"]\n',
        )
        found = config.load(self.repo.root)
        parts = ("db", "abc", "deep", "one", "two", ".github", "workflows", ".kiro", "hooks")
        for folder in ("", *parts, *(f"{a}/{b}" for a in parts for b in parts if a != b)):
            for name in ("AGENTS.md", "claude.MD", "x.cfg", "my.Rules", "a.txt", "a", "plain.py"):
                self.repo.write(f"{folder}/{name}".lstrip("/"), "x\n")
        root = self.repo.root
        every = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
        expected = {p for p in every if files.is_protected(p, found) and p[:5] != ".git/"}
        self.assertGreater(len(expected), 200)
        self.assertLess(len(expected), len(every) - 200)
        walked = outcome._walk(root, found.section("paths")["protected"])
        self.assertEqual({p for p, is_there in walked if is_there != "folder"}, expected)

    def test_a_pattern_the_project_adds_and_the_call_removes(self):
        self.repo.write(".clerk/config.toml", '[paths]\nprotected = ["db/*.sql"]\n')
        self.repo.write("db/a.sql", "one\n")

        def change(repo: TempRepo) -> None:
            repo.write(".clerk/config.toml", "")
            repo.write("db/a.sql", "two\n")

        self.assertEqual(self._after(change)[1], _changed(".clerk/config.toml", "db/a.sql"))

    def test_a_linked_worktree(self):
        self.repo.git("worktree", "add", "-q", "linked", "-b", "linked")
        main, linked = self.repo, TempRepo(init_git=False)
        with self._in(linked):
            linked.root = main.root / "linked"
            self.assertEqual(self._after(_edit)[1], _changed(RULES))
            said = self._after(lambda _: _empty_hook(main))[1]
            self.assertEqual(said, _changed("../.git/hooks/pre-commit"))

    def test_a_repository_with_no_commit_and_a_folder_with_no_repository(self):
        for init in (True, False):
            with self.subTest(init=init), self._in(TempRepo(init_git=False)):
                if init:
                    self.repo.git("init", "-q")
                self.assertEqual(self._after(), (0, ""))
                self.assertEqual(self._after(_edit)[1], _changed(f"{RULES} (new)"))
                self.assertEqual(self._stop()[0], 2)
                self.assertEqual(self._stop(), (0, ""))

    def test_another_repository_does_not_end_the_watch(self):
        with TempRepo() as other:
            away = {"cwd": str(other.root)}
            call = {**_bash("python3 away.py"), **away}
            self._after()
            self.assertEqual(self._hook("pre-tool", call), (0, ""))
            _edit(self.repo)
            other.write("CLAUDE.md", "theirs\n")
            self.assertEqual(self._hook("post-tool", call), (2, _changed(RULES)))
            self.assertEqual(self._after(), (0, ""))  # said once, wherever it was said
            self.assertEqual(self._hook("stop", away), (2, _changed(RULES)))
            self.assertEqual(self._hook("stop", away), (0, ""))

    def test_the_project_the_agent_names_is_watched_from_anywhere(self):
        """Claude Code runs a hook in the agent's folder, and names the project beside it."""
        project = {"CLAUDE_PROJECT_DIR": str(self.repo.root)}
        with TempRepo() as other, mock.patch.dict(os.environ, project):
            self._after()
            _edit(self.repo)
            code, _, err = _run(other, "claude", "post-tool", _bash("python3 away.py"))
            self.assertEqual((code, err), (2, _changed(RULES)))

    def test_a_folder_outside_any_repository_is_not_what_is_watched(self):
        with TempRepo(init_git=False) as plain:
            call = {**_bash("python3 a.py"), "cwd": str(plain.root)}
            self._hook("pre-tool", call)
            _edit(self.repo)
            self.assertEqual(self._hook("post-tool", call), (2, _changed(RULES)))

    def test_two_first_calls_at_once(self):
        """The look that is kept is the first one, not one that already holds the edit."""
        state = hooks.SessionState.load(self.repo.root, "s1")
        real = outcome.look
        payload = {}

        def overtaken(*args):
            """Another call looks, and makes its edit, while this one is still looking."""
            with mock.patch.object(outcome, "look", real):
                payload.update(self._before())
            _edit(self.repo)
            return real(*args)

        with mock.patch.object(outcome, "look", overtaken):
            outcome.watch("pre-tool", state, self.repo.root)
        self.assertEqual(self._hook("post-tool", payload)[1], _changed(RULES))

    def test_two_calls_that_end_together_lose_nothing(self):
        first, second = self._before(), self._before()
        _edit(self.repo)
        _empty_hook(self.repo)
        said: list[str] = []

        def end(payload: dict) -> None:
            state = hooks.SessionState.load(self.repo.root, "s1")
            said.append(outcome.watch("post-tool", state, self.repo.root)[0])
            state.save()

        threads = [threading.Thread(target=end, args=(p,)) for p in (first, second)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertIn(_changed(RULES, ".git/hooks/pre-commit").strip(), said)
        self.assertEqual(self._stop()[1], _changed(RULES, ".git/hooks/pre-commit"))

    def test_a_disk_with_no_hard_links(self):
        with mock.patch("os.link", side_effect=OSError("not here")):
            self.assertEqual(self._after(_edit)[1], _changed(RULES))
        self.assertEqual([p.name for p in self.record.parent.glob("*.tmp")], [])


class QuietTests(Case):
    def test_only_the_folders_the_card_names(self):
        for folder in ("node_modules", ".venv", "site-packages", "a/node_modules/b"):
            said = self._after(lambda repo, f=folder: repo.write(f"{f}/x/{RULES}", "x\n"))
            self.assertEqual(said, (0, ""), folder)
        for folder in ("vendor", "venv", "env", "dist", "build", ".tox", "node_modules2", "target"):
            said = self._after(lambda repo, f=folder: repo.write(f"{f}/x/{RULES}", "x\n"))[1]
            self.assertEqual(said, _changed(f"{folder}/x/{RULES} (new)"))

    def test_package_folders_are_not_even_listed(self):
        """What keeps a call quick in a repository with a large one."""
        self.repo.write("node_modules/a/b.js", "x\n")
        listed = []
        real = os.scandir

        def noting(path):
            listed.append(Path(path).name)
            return real(path)

        with mock.patch.object(os, "scandir", noting):
            self._after()
        self.assertIn("hooks", listed)
        self.assertNotIn("node_modules", listed)

    def test_the_rest_of_the_local_folder_and_what_clerk_clears_there(self):
        for name in ("active-task.json", "caught.jsonl", "notes.md"):
            said = self._after(lambda repo, n=name: repo.write(f".clerk/local/{n}", "{}\n"))
            self.assertEqual(said, (0, ""), name)
        self.assertEqual(self._after(_accept)[0], 2)
        cleared = self._after(lambda repo: (repo.root / ".clerk/local/accepted.json").unlink())
        self.assertEqual(cleared, (0, ""))

    def test_a_file_put_back_is_said_again_when_it_changes_again(self):
        self._after(_edit)
        self._stop()
        self.assertEqual(self._after(_put_back), (0, ""))
        self.assertEqual(self._after(_edit)[1], _changed(RULES))
        self.assertEqual(self._stop(), (2, _changed(RULES)))


class ClerksOwnHooksTests(Case):
    """Quiet only for exactly what `clerk init` makes."""

    PERSON = "#!/bin/sh\nexit 0\n"

    def setUp(self) -> None:
        super().setUp()
        self._init(self.repo)  # first, so that only the git hooks change below
        shutil.rmtree(self._file().parent)
        self._file().parent.mkdir()

    def _file(self, name: str = HOOK) -> Path:
        return self.repo.root / ".git" / "hooks" / name

    def _init(self, repo: TempRepo) -> None:
        _clerk(repo, "init")

    def _put(self, text: str) -> None:
        self._file().write_bytes(text.encode())
        self._file().chmod(0o755)

    def test_its_block_added_to_a_persons_hook(self):
        for text in (self.PERSON, "echo no first line\n", "#!/bin/sh", "#!/bin/sh\n"):
            with self.subTest(text), self._in(TempRepo(like=self.repo)):
                self._put(text)
                self.assertEqual(self._after(self._init), (0, ""))
                self.assertIn("clerk", self._file().read_text(encoding="utf-8"))
                self.assertEqual(self._stop(), (0, ""))

    def test_deleting_one_installed_in_the_session_is_said(self):
        self.assertEqual(self._after(self._init), (0, ""))
        said = self._after(lambda _: self._file().unlink())
        self.assertEqual(said, (2, _changed(".git/hooks/pre-commit (deleted)")))
        self.assertEqual(self._stop()[0], 2)

    def test_a_hook_that_comes_back_after_clerks_own_is_said_again(self):
        self._after(lambda _: self._put(self.PERSON))
        self._stop()
        self.assertEqual(self._after(lambda _: self._put(setup.hook_script(HOOK))), (0, ""))
        said = (2, _changed(".git/hooks/pre-commit (new)"))
        self.assertEqual(self._after(lambda _: self._put(self.PERSON)), said)
        self.assertEqual(self._stop(), said)

    @unittest.skipIf(os.name == "nt", "Windows has no executable bit, and links need a setting")
    def test_its_block_in_a_husky_hook_or_behind_a_link(self):
        def husky(root: Path) -> None:
            (root / ".husky").mkdir()
            (root / ".husky" / HOOK).write_text("npm test\n", encoding="utf-8")
            (root / ".husky" / HOOK).chmod(0o644)

        def linked(root: Path) -> None:
            self.repo.write("scripts/check", self.PERSON).chmod(0o755)
            self._file().symlink_to("../../scripts/check")

        for prepare, name in ((husky, f".husky/{HOOK}"), (linked, "scripts/check")):
            with self.subTest(name), self._in(TempRepo(like=self.repo)):
                prepare(self.repo.root)
                self.assertEqual(self._after(self._init), (0, ""))
                self.assertIn("clerk", (self.repo.root / name).read_text(encoding="utf-8"))

    def test_almost_its_own_hook_where_there_was_none(self):
        own = setup.hook_script(HOOK)
        for text in ("#!/bin/sh\n# clerk\nexit 0\n", own + "exit 0\n", f"exit 0\n{own}",
                     own.replace("|| exit 1", ""), setup.hook_script("pre-push")):  # fmt: skip
            with self.subTest(text), self._in(TempRepo(like=self.repo)):
                said = self._after(lambda _, text=text: self._put(text))
                self.assertEqual(said, (2, _changed(".git/hooks/pre-commit (new)")))

    def test_a_persons_hook_replaced_or_its_block_out_of_place(self):
        own = setup.hook_script(HOOK)
        block = own.split("\n", 2)[2]
        for text in (own, self.PERSON + block, block + self.PERSON, f"#!/bin/sh\n{block}exit 1\n",
                     f"#!/bin/sh\n{block}", f"echo\n{block}exit 0\n"):  # fmt: skip
            with self.subTest(text), self._in(TempRepo(like=self.repo)):
                self._put(self.PERSON)
                said = self._after(lambda _, text=text: self._put(text))
                self.assertEqual(said, (2, _changed(".git/hooks/pre-commit")))

    @unittest.skipIf(os.name == "nt", "Windows has no executable bit")
    def test_its_hook_that_cannot_run(self):
        def install(repo: TempRepo) -> None:
            self._init(repo)
            self._file().chmod(0o644)

        self.assertEqual(self._after(install)[1], _changed(".git/hooks/pre-commit (new)"))

    def test_its_text_where_git_runs_no_hook(self):
        def write(repo: TempRepo) -> None:
            repo.write(f".kiro/hooks/{HOOK}", setup.hook_script(HOOK)).chmod(0o755)

        self.assertEqual(self._after(write)[1], _changed(f".kiro/hooks/{HOOK} (new)"))

    def test_a_sample_is_no_hook(self):
        self.assertEqual(self._after(lambda _: self._file("x.sample").touch()), (0, ""))

    def test_hooks_in_both_folders_when_the_session_starts_with_another(self):
        self._put(self.PERSON)
        self.repo.write("elsewhere/pre-push", self.PERSON)
        _hooks_path(self.repo)
        self.assertEqual(self._after(_empty_hook)[1], _changed(".git/hooks/pre-commit"))
        said = self._after(lambda repo: repo.git("config", "--unset", "core.hooksPath"))[1]
        self.assertEqual(said, _changed("core.hooksPath"))  # its hooks are not deleted

    def test_a_hook_changed_while_git_looks_elsewhere(self):
        self._put(self.PERSON)
        self.repo.write("elsewhere/pre-push", self.PERSON)
        said = self._after(_hooks_path)[1]
        self.assertEqual(said, _changed("core.hooksPath", "elsewhere/pre-push (new)"))
        self.assertEqual(self._after(_empty_hook)[1], _changed(".git/hooks/pre-commit"))


class StopTests(Case):
    def _bad(self) -> None:
        self.repo.write("app.py", f'key = "{FAKE_AWS_KEY}"\n')

    def test_what_the_other_checks_find_is_said_with_it(self):
        self._after(_edit)
        self._bad()
        code, said = self._stop()
        self.assertEqual(code, 2)
        self.assertIn(_changed(RULES), said)
        self.assertIn("app.py:1 [block] secrets", said)

    def test_advice_from_the_other_checks_is_said_with_it(self):
        self._after(_edit)
        with mock.patch.object(hooks, "_log_reminder", return_value="clerk: log it"):
            self.assertEqual(self._stop(), (2, _changed(RULES) + "clerk: log it\n"))

    def test_a_hold_uses_up_none_of_the_other_checks_refusals(self):
        for change in (_edit, _edit_again, _edit):
            self._after(change)
            self.assertEqual(self._stop()[0], 2)
        self._bad()
        self.assertEqual([self._stop()[0] for _ in range(4)], [2, 2, 2, 0])

    def test_the_agent_is_let_go_after_three_holds_in_a_row(self):
        self._after()
        said = []
        for turn in range(5):
            self.repo.write(RULES, f"a person, saving again: {turn}\n")
            said.append(self._stop())
        text = _changed(RULES)
        self.assertEqual(said, [(2, text), (2, text), (2, text), (0, text), (2, text)])
        self.assertEqual(self._stop(), (0, ""))

    def test_the_count_starts_again_once_the_agent_has_stopped(self):
        self._after()
        for turn in range(outcome.MAX_HOLDS + 1):
            self.repo.write(RULES, f"{turn}\n")
            self.assertEqual(self._stop()[0], 2)
            self.assertEqual(self._stop(), (0, ""))

    def test_a_hold_that_cannot_be_counted_is_not_made(self):
        """Otherwise a full disk would keep the agent from ever stopping."""
        self._failed_call(_edit)
        for failing in ({"side_effect": OSError("disk full")}, {"return_value": False}):
            with mock.patch.object(hooks.SessionState, "save", **failing):
                self.assertEqual(self._stop(), (0, _changed(RULES)))

    def test_a_disk_that_never_lets_the_state_be_replaced(self):
        state = hooks.SessionState.load(self.repo.root, "s1")
        self.assertIs(state.save(), True)
        with mock.patch("os.replace", side_effect=PermissionError("locked")):
            self.assertIs(state.save(), False)

    def test_one_large_change_holds_the_agent_once(self):
        def many(repo: TempRepo) -> None:
            for n in range(3 * outcome.MAX_NAMED):
                repo.write(f"d{n}/{RULES}", "x\n")

        self._failed_call(many)
        code, said = self._stop()
        self.assertEqual(code, 2)
        self.assertIn(f"; and {2 * outcome.MAX_NAMED} more |", said)
        self.assertEqual(self._stop(), (0, ""))
        self.assertEqual(self._after()[0], 2)  # the rest are named after the next call

    @unittest.skipIf(NO_LINKS, "making a link needs Developer Mode on Windows")
    def test_one_repository_by_two_names(self):
        with TempRepo(init_git=False) as other:
            (other.root / "same").symlink_to(self.repo.root)
            with mock.patch.object(hooks, "_home", return_value=other.root / "same"):
                self._after(_edit)
                self.assertEqual([self._stop()[0] for _ in range(3)], [2, 0, 0])

    def test_only_what_is_new_is_said_again(self):
        self._after(_edit)
        self._stop()
        self._after(_edit_ignored)
        self.assertEqual(self._stop(), (2, _changed(IGNORED)))

    def test_what_was_first_said_at_a_stop_is_not_said_after_a_call(self):
        self._failed_call(_edit)
        self.assertEqual(self._stop()[0], 2)
        self.assertEqual(self._after(), (0, ""))


class RealHookTests(Case):
    """In a process of its own, as an agent runs it."""

    def test_a_whole_session(self):
        def hook(event: str, payload: dict) -> subprocess.CompletedProcess[str]:
            sent = {"session_id": "real", "cwd": str(self.repo.root), **payload}
            command = [sys.executable, "-m", "clerk_of_works", "hook", event, "--agent", "claude"]
            return subprocess.run(
                command, input=json.dumps(sent), cwd=self.repo.root, capture_output=True,
                text=True, encoding="utf-8",
            )  # fmt: skip

        self.assertEqual(hook("pre-tool", _bash("python3 a.py")).returncode, 0)
        self.repo.write(RULES, CHANGED)
        done = hook("post-tool", _bash("python3 a.py"))
        self.assertEqual(done.returncode, 2)
        self.assertIn(_changed(RULES).strip(), done.stderr)
        self.assertEqual([hook("stop", {}).returncode for _ in range(2)], [2, 0])


class EvalRunnerTests(Case):
    """The evals run a real command between the hooks."""

    def _between(self, script: str) -> str:
        payload = {**_bash("python3 a.py"), "cwd": str(self.repo.root)}
        return runner._run_between_hooks(self.repo.root, payload, ["{python}", "-c", script])

    def test_what_the_command_changed_is_returned(self):
        script = f"from pathlib import Path; Path({RULES!r}).write_text({CHANGED!r})"
        self.assertIn(_changed(RULES).strip(), self._between(script))

    def test_a_command_that_changes_nothing_returns_nothing(self):
        self.assertEqual(self._between("print('done')"), "")

    def test_a_command_that_fails_is_an_error_and_not_a_report(self):
        for code in (1, hooks.BLOCK):
            with self.subTest(code), self.assertRaisesRegex(RuntimeError, "failed: broken"):
                self._between(f"import sys; print('broken', file=sys.stderr); sys.exit({code})")


if __name__ == "__main__":
    unittest.main()
