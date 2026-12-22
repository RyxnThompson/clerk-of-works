"""The working-folder check and the Stop hook read tracked files as a commit does (#331)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clerk_of_works import checks, cli, git, hooks
from clerk_of_works.config import load
from tests.helpers import FAKE_AWS_KEY, TempRepo

KEY_LINE = f'aws_key = "{FAKE_AWS_KEY}"\n'
ASSERTS = "def test_a():\n    assert 1\n    assert 2\n    assert 3\n"
PFX = b"\x30\x82\x00\x00" * 64
HIDDEN = b"// \0\1\2\3\4\ndebugger;\n"  # git calls it binary, and it still runs
# The finding for the file each trap leaves beside the one git cannot take.
OTHER = ("secrets", "other.cfg")
_FINDING = re.compile(r"^(?:(.+?)(?::\d+)? )?\[(?:block|warn)\] ([\w-]+):", re.MULTILINE)
posix_only = unittest.skipIf(os.name == "nt", "needs POSIX files")

Found = list[tuple[str, str]]


def everything(root: Path) -> dict[str, tuple[bytes, int]]:
    """Every file in the repository, .git included, with its content and its time.
    Clerk's own notes about the session are not the project's files. Two have no time here,
    as git renews it whenever it uses them: an object, and a split index's shared part."""
    renewed = (".git/objects/", ".git/sharedindex.")
    return {
        str(path.relative_to(root)): (
            path.read_bytes(),
            0 if any(r in path.as_posix() for r in renewed) else path.stat().st_mtime_ns,
        )
        for path in root.rglob("*")
        if path.is_file() and ".clerk/local" not in path.as_posix()
    }


class ReaderTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = self.enterContext(TempRepo())

    def commit(self, files: dict[str, str | bytes], message: str = "more") -> str:
        for rel, content in files.items():
            path = self.repo.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content if isinstance(content, bytes) else content.encode())
            self.repo.git("add", "-f", rel)
        self.repo.git("commit", "-q", "-m", message)
        return self.repo.git("rev-parse", "HEAD").strip()

    def folder(self, root: Path | None = None) -> Found:
        """What the working-folder check reports, as (rule, path)."""
        root = root or self.repo.root
        found, _ = checks.run_all(git.collect(root, "worktree"), load(root))
        return sorted((f.rule, f.path) for f in found)

    def hook(self, event: str, root: Path | None = None) -> tuple[int, str]:
        root = root or self.repo.root
        said = io.StringIO()
        payload = json.dumps({"session_id": "s1", "cwd": str(root)})
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = hooks.handle("claude", event, payload, root)
        return code, said.getvalue()

    def begin(self) -> None:
        """Start the agent's session: its first tool call records where HEAD is."""
        self.hook("pre-tool")

    def stop(self) -> Found:
        """What the Stop hook reports, as (rule, path)."""
        _, said = self.hook("stop")
        return sorted((rule, path) for path, rule in _FINDING.findall(said))

    def cli(self, *args: str) -> tuple[int, str]:
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = cli.main(["-C", str(self.repo.root), *args])
        return code, said.getvalue()

    def break_index(self) -> None:
        (self.repo.root / ".git" / "index").write_bytes(b"not an index")


class SameAsCommitTests(ReaderTestCase):
    """The table in issue #331: each line in the working folder, then in a commit."""

    def both(self, want: Found) -> None:
        self.begin()
        with self.subTest("working folder"):
            self.assertEqual(self.folder(), want)
        with self.subTest("Stop hook, working folder"):
            self.assertEqual(self.stop(), want)
        self.repo.git("add", "-A", "-f", "--", ".", ":!.clerk")
        self.repo.git("commit", "-q", "-m", "change")
        with self.subTest("Stop hook, the session's commit"):
            self.assertEqual(self.stop(), want)

    @unittest.skipIf(os.name == "nt", "symlinks need Developer Mode on Windows")
    def test_a_link_replaced_by_a_file_with_a_key(self) -> None:
        (self.repo.root / "conf").symlink_to("README.md")
        self.repo.git("add", "conf")
        self.repo.git("commit", "-q", "-m", "link")
        (self.repo.root / "conf").unlink()
        self.repo.write("conf", KEY_LINE)
        self.both([("secrets", "conf")])

    def test_a_deleted_test_file_that_the_base_marks_not_to_diff(self) -> None:
        self.commit({".gitattributes": "tests/** -diff\n", "tests/test_a.py": ASSERTS})
        (self.repo.root / "tests/test_a.py").unlink()
        self.both([("test-weakening", "tests/test_a.py")])

    def test_a_forbidden_binary_file_with_no_diff_prefix(self) -> None:
        self.repo.git("config", "diff.noprefix", "true")
        (self.repo.root / "cert.pfx").write_bytes(PFX)
        self.repo.git("add", "-f", "cert.pfx")
        self.both([("forbidden-files", "cert.pfx")])

    def test_control_bytes_that_hide_source_block_where_the_project_says_so(self) -> None:
        """`unknown-binary` (#287), for a file git already tracks."""
        config = '[checks]\nunknown-binary = "block"\n'
        self.commit({"pay.js": "// pay\n", ".clerk/config.toml": config})
        (self.repo.root / "pay.js").write_bytes(HIDDEN)
        self.both([("unknown-binary", "pay.js")])
        self.assertEqual(self.hook("stop")[0], 2)


class NothingLostTests(ReaderTestCase):
    """What was reported before this reader still is. Most of these pass on main."""

    def test_new_files_of_every_kind_are_read_from_disk(self) -> None:
        key = KEY_LINE.encode()
        files = {
            "a b/plain.cfg": key,
            "nul.sh": b"# \0\n" + key,
            "latin.cfg": b"# caf\xe9\n" + key,
            "blob.dat": b"\0\1\2\3" * 40 + key,
            "crlf.cfg": b"x = 1\r\n" + key.replace(b"\n", b"\r\n"),
            "cert.pfx": PFX,
        }
        for rel, data in files.items():
            (self.repo.root / rel).parent.mkdir(exist_ok=True)
            (self.repo.root / rel).write_bytes(data)
        want = [("binary-text", "nul.sh"), ("forbidden-files", "cert.pfx")]
        want += [("secrets", rel) for rel in files if rel != "cert.pfx"]
        self.assertEqual(self.folder(), sorted(want))

    def test_binary_data_the_project_shows_as_text_is_checked_as_text(self) -> None:
        """A committed `diff` attribute makes git show such a file, in every mode."""
        data = bytes(range(256)) * 8 + b"\n" + KEY_LINE.encode()
        self.commit({".gitattributes": "*.py diff\n", "blob.py": data, "old.py": data})
        self.repo.git("checkout", "-q", "-b", "feature")
        (self.repo.root / "blob.py").write_bytes(data + b"print('x')\n")
        (self.repo.root / "old.py").unlink()
        want = [(rule, "blob.py") for rule in ("debug-statements", "secrets", "unknown-binary")]

        def read(changes: list[git.FileChange]) -> Found:
            self.assertTrue(next(c for c in changes if c.path == "old.py").removed)
            found, _ = checks.run_all(changes, load(self.repo.root))
            return sorted((f.rule, f.path) for f in found if f.path == "blob.py")

        self.assertEqual(read(git.collect(self.repo.root, "worktree")), want)
        self.repo.git("add", "-u")
        self.assertEqual(read(git.collect(self.repo.root, "staged")), want)
        self.repo.git("commit", "-q", "-m", "change")
        self.assertEqual(read(git.collect(self.repo.root, "base", "main")), want)
        self.assertEqual(read(git.collect_commit(self.repo.root, "main", "HEAD", "main")), want)

    def test_lines_that_git_shows_by_the_attributes_of_now_are_checked(self) -> None:
        """An attribute the change brings can show a file's lines, though never hide them."""
        data = bytes(range(256)) * 8 + b"\n"
        cases = {  # what the attributes were, what they become, and the file's content
            "shown by the change": ("", "app.py diff\n", data),
            "shown by a driver": ("app.py diff=d\n", "app.py diff=d\n", data),
            "no longer hidden": ("app.py -diff\n", "", b"x = 1\n"),
            "still hidden": ("app.py -diff\n", "app.py -diff\n", b"x = 1\n"),
        }
        self.repo.git("config", "diff.d.binary", "false")
        for name, (before, after, content) in cases.items():
            with self.subTest(name):
                self.commit({".gitattributes": before + f"# {name}\n", "app.py": content}, name)
                self.repo.write(".gitattributes", after + "# is\n")
                (self.repo.root / "app.py").write_bytes(content + b"print('x')\n")
                want = [] if name == "still hidden" else [("debug-statements", "app.py")]
                self.assertEqual(self.debug(git.collect(self.repo.root, "worktree")), want)
                self.repo.git("add", "-u")
                self.assertEqual(self.debug(git.collect(self.repo.root, "staged")), want)

    def debug(self, changes: list[git.FileChange]) -> Found:
        found, _ = checks.run_all(changes, load(self.repo.root))
        return [(f.rule, f.path) for f in found if f.rule == "debug-statements"]

    def test_an_attribute_the_change_brings_does_not_quieten_unknown_binary(self) -> None:
        """Shown as text, the file is read, and the clerk still says what it is not."""
        self.commit({"pay.js": "// pay\n"})
        self.repo.stage(".gitattributes", "*.js diff\n")
        (self.repo.root / "pay.js").write_bytes(HIDDEN)
        want = [("debug-statements", "pay.js"), ("unknown-binary", "pay.js")]
        self.assertEqual(self.folder(), want)
        self.commit({"pay.js": HIDDEN})
        found, _ = checks.run_all(
            git.collect(self.repo.root, "base", "main~1"), load(self.repo.root)
        )
        self.assertEqual(sorted((f.rule, f.path) for f in found), want)

    def test_a_plain_move_is_a_deletion_and_a_new_file(self) -> None:
        self.commit({"old.cfg": KEY_LINE})
        (self.repo.root / "old.cfg").rename(self.repo.root / "new.cfg")
        self.assertEqual(self.folder(), [("secrets", "new.cfg")])

    def test_a_rename_is_shown_in_full_to_a_person_who_turned_renames_off(self) -> None:
        self.commit({"old.cfg": KEY_LINE})
        self.repo.git("config", "diff.renames", "false")
        self.begin()
        self.repo.git("mv", "old.cfg", "new.cfg")
        self.assertEqual(self.folder(), [("secrets", "new.cfg")])
        self.repo.git("commit", "-q", "-m", "move")
        self.assertEqual(self.stop(), [("secrets", "new.cfg")])

    @unittest.skipIf(os.name == "nt", "symlinks need Developer Mode on Windows")
    def test_a_folder_replaced_by_a_link_is_a_deletion(self) -> None:
        self.commit({"d/a.cfg": "x = 1\n", "e/a.cfg": "x = 1\n", "other.cfg": "x = 1\n"})
        (self.repo.root / "d" / "a.cfg").unlink()
        (self.repo.root / "d").rmdir()
        (self.repo.root / "d").symlink_to("e")
        self.repo.write("other.cfg", KEY_LINE)
        self.assertEqual(self.folder(), [OTHER])

    def test_a_conflict_not_yet_resolved_is_read_as_it_is_on_disk(self) -> None:
        self.commit({"app.cfg": "x = 0\n"})
        self.repo.git("checkout", "-q", "-b", "topic")
        self.commit({"app.cfg": KEY_LINE})
        self.repo.git("checkout", "-q", "main")
        self.commit({"app.cfg": "x = 2\n"})
        with contextlib.suppress(subprocess.CalledProcessError):
            self.repo.git("merge", "-q", "topic")
        self.assertIn(("secrets", "app.cfg"), self.folder())

    def test_an_edit_that_keeps_the_size_and_time_of_the_file_is_seen(self) -> None:
        """Git trusts a file's size and time only if the index was written later. A copy
        of the index with a time of its own would hide this edit."""
        clean = "x" * (len(KEY_LINE) - 1) + "\n"
        path = self.repo.root / "app.cfg"
        index = self.repo.root / ".git" / "index"
        path.write_bytes(clean.encode())
        when = 1_700_000_000_000_000_000
        os.utime(path, ns=(when, when))
        self.repo.git("config", "core.trustctime", "false")
        self.repo.git("add", "app.cfg")
        self.repo.git("commit", "-q", "-m", "clean")
        path.write_bytes(KEY_LINE.encode())
        os.utime(path, ns=(when, when))
        os.utime(index, ns=(when, when))
        self.assertEqual(self.folder(), [("secrets", "app.cfg")])


class SessionCommitTests(ReaderTestCase):
    def test_a_commit_undone_with_a_reset_is_not_judged(self) -> None:
        self.begin()
        self.commit({"app.cfg": KEY_LINE})
        self.assertEqual(self.stop(), [("secrets", "app.cfg")])
        self.repo.git("reset", "-q", "--hard", "HEAD~1")
        self.assertEqual(self.stop(), [])

    def test_only_the_amended_version_of_a_commit_is_judged(self) -> None:
        self.begin()
        self.commit({"app.cfg": KEY_LINE, "cert.pfx": PFX})
        self.repo.stage("app.cfg", "x = 1\n")
        self.repo.git("commit", "-q", "--amend", "-m", "without the key")
        self.assertEqual(self.stop(), [("forbidden-files", "cert.pfx")])

    def test_a_commit_left_on_another_branch_is_not_judged_until_it_is_back(self) -> None:
        self.begin()
        self.repo.git("checkout", "-q", "-b", "side")
        self.commit({"app.cfg": KEY_LINE})
        self.repo.git("checkout", "-q", "main")
        self.commit({"cert.pfx": PFX})
        self.assertEqual(self.stop(), [("forbidden-files", "cert.pfx")])
        self.repo.git("merge", "-q", "side", "-m", "back")
        self.assertEqual(self.stop(), [("forbidden-files", "cert.pfx"), ("secrets", "app.cfg")])

    def test_a_commit_rewritten_by_any_command_is_still_judged(self) -> None:
        """The reflog names a copy in many ways, and some not at all."""
        start = self.repo.git("rev-parse", "HEAD").strip()
        self.repo.git("checkout", "-q", "-b", "theirs")
        self.commit({"their.cfg": "x = 1\n"})
        self.repo.git("checkout", "-q", "main")
        self.begin()
        self.commit({"app.cfg": KEY_LINE}, "mine")
        self.commit({"cert.pfx": PFX}, "mine too")
        patch = self.repo.git("format-patch", "--binary", "--stdout", start)
        # Another committer, so a copy made within the second still has an id of its own.
        quiet = {"FILTER_BRANCH_SQUELCH_WARNING": "1", "GIT_COMMITTER_NAME": "Again"}
        ways = {
            "pull": [("pull", "-q", "--rebase", ".", "theirs")],
            "rebase": [("rebase", "-q", "theirs")],
            "am": [("reset", "-q", "--hard", start), ("am", "-q")],
            "filter-branch": [
                ("filter-branch", "-f", "--msg-filter", "sed s/m/n/", f"{start}..HEAD")
            ],
        }
        tip = self.repo.git("rev-parse", "HEAD").strip()
        for name, commands in ways.items():
            with self.subTest(name), mock.patch.dict(os.environ, quiet):
                self.repo.git("reset", "-q", "--hard", tip)
                for command in commands:
                    self.repo.git(*command, data=patch if command[0] == "am" else "")
                self.assertNotEqual(self.repo.git("rev-parse", "HEAD").strip(), tip)
                want = [("forbidden-files", "cert.pfx"), ("secrets", "app.cfg")]
                self.assertEqual(self.stop(), want)

    def test_a_merge_commit_is_compared_with_its_first_parent(self) -> None:
        self.repo.git("checkout", "-q", "-b", "topic")
        self.commit({"shared.cfg": "x = 1\n"})
        self.repo.git("checkout", "-q", "main")
        self.commit({"own.cfg": "y = 1\n"})
        self.begin()
        self.repo.git("merge", "-q", "--no-commit", "--no-ff", "topic")
        self.commit({"shared.cfg": KEY_LINE}, "merge")
        sha, first, _ = self.repo.git("rev-list", "--parents", "-n1", "HEAD").split()
        got = git.collect_commit(self.repo.root, first, sha, first)
        self.assertEqual([c.path for c in got], ["shared.cfg"])
        self.assertEqual(self.stop(), [("secrets", "shared.cfg")])

    def test_a_file_changed_again_is_judged_by_its_newer_version(self) -> None:
        self.begin()
        self.commit({"app.cfg": KEY_LINE})
        self.repo.write("app.cfg", "x = 1\n")
        self.assertEqual(self.stop(), [])
        self.commit({"late.cfg": "x = 1\n"})
        self.repo.write("late.cfg", KEY_LINE)
        self.assertEqual(self.stop(), [("secrets", "late.cfg")])

    def test_attributes_brought_during_the_session_hide_nothing(self) -> None:
        self.commit({".gitattributes": "vendor/** -diff\n"})
        self.begin()
        self.commit({".gitattributes": "vendor/** -diff\n*.js -diff\n"})
        self.commit({"app.js": "console.log(1)\n", "vendor/lib.js": "console.log(2)\n"})
        found = [f for f in self.stop() if f[0] == "debug-statements"]
        self.assertEqual(found, [("debug-statements", "app.js")])

    def test_the_first_commit_of_a_sha256_repository_is_judged(self) -> None:
        with TempRepo(init_git=False) as self.repo:
            try:
                self.repo.git("init", "-q", "--object-format=sha256")
            except subprocess.CalledProcessError:
                self.skipTest("this git cannot make a SHA-256 repository")
            self.repo.git("config", "user.email", "test@example.com")
            self.repo.git("config", "user.name", "Test")
            self.begin()
            self.repo.stage("app.cfg", KEY_LINE)
            self.assertEqual(self.folder(), [("secrets", "app.cfg")])
            self.repo.git("commit", "-q", "-m", "first")
            self.assertEqual(self.stop(), [("secrets", "app.cfg")])


class GitFailureTests(ReaderTestCase):
    def failing(self, *words: str):
        """Git fails for any command that starts with one of these words."""
        real = git.command

        def broken(*args: str) -> list[str]:
            return real(*args, *(["--no-such-option"] if args[0] in words else []))

        return mock.patch.object(git, "command", broken)

    def test_an_unreadable_index_blocks_in_the_working_folder_check(self) -> None:
        self.break_index()
        code, said = self.cli("check", "--worktree")
        self.assertEqual(code, 1)
        self.assertIn("not checked (change-inventory, git-failed): git diff-files failed", said)

    def test_stop_holds_the_agent_then_lets_go_and_says_what_was_not_checked(self) -> None:
        self.begin()
        self.commit({"app.cfg": KEY_LINE})
        self.break_index()
        answers = [self.hook("stop") for _ in range(4)]
        self.assertEqual([code for code, _ in answers], [2, 2, 2, 0])
        for _, said in answers:
            index = (self.repo.root / ".git" / "index").as_posix()
            self.assertIn(f"git diff-files failed with exit code 128: fatal: {index}: ", said)
            self.assertIn("app.cfg:1 [block] secrets", said)  # the commit is still judged

    def test_new_files_git_cannot_list_are_a_finding_and_tracked_ones_are_checked(self) -> None:
        self.commit({"other.cfg": "x = 1\n"})
        self.repo.write("other.cfg", KEY_LINE)
        with self.failing("ls-files"):
            self.assertEqual(self.folder(), [("not-checked", ""), OTHER])

    def test_new_files_are_still_checked_when_the_attributes_cannot_be_read(self) -> None:
        self.repo.write("other.cfg", KEY_LINE)
        (self.repo.root / "blob.bin").write_bytes(bytes(range(256)) * 4)
        with self.failing("read-tree"):
            want = [("not-checked", ""), OTHER, ("unknown-binary", "blob.bin")]
            self.assertEqual(self.folder(), want)

    def test_a_failed_reflog_or_parent_lookup_is_a_finding(self) -> None:
        self.begin()
        self.commit({"app.py": "x = 1\n", "tests/test_app.py": ASSERTS})
        self.assertEqual(self.stop(), [])
        for word in ("reflog", "rev-list"):
            with self.subTest(word), self.failing(word):
                self.assertEqual(self.stop(), [("not-checked", "")])
                self.assertNotIn("\\x0a", self.hook("stop")[1])  # the first line says it

    def test_one_commit_that_cannot_be_read_does_not_hide_the_next(self) -> None:
        self.begin()
        bad = self.commit({"app.py": "x = 1\n"})
        self.commit({"other.cfg": KEY_LINE})
        real = git.inventory

        def fake(root: Path, args: list[str]) -> list[git.Entry]:
            if args[-1] == bad:
                raise git.GitError("git diff-tree failed")
            return real(root, args)

        with mock.patch.object(git, "inventory", fake):
            self.assertEqual(self.stop(), [("not-checked", ""), OTHER])

    def test_a_branch_git_cannot_read_is_not_a_branch_with_no_commits(self) -> None:
        self.begin()
        self.commit({"app.cfg": KEY_LINE})
        (self.repo.root / ".git" / "refs" / "heads" / "main").write_text("garbage\n")
        self.assertIn(("not-checked", ""), self.stop())

    def test_a_repository_git_will_not_open_is_a_finding_in_both(self) -> None:
        (self.repo.root / ".git" / "config").write_text("[bad\n")
        code, said = self.cli("check", "--worktree")
        self.assertEqual((code, "git rev-parse failed" in said), (1, True))
        self.assertEqual(self.stop(), [("not-checked", "")])

    def test_a_folder_that_is_no_repository_and_a_new_branch_stay_quiet(self) -> None:
        """Guard: neither is a failure."""
        self.begin()
        self.repo.git("checkout", "-q", "--orphan", "fresh")
        self.repo.git("rm", "-rfq", "--cached", ".")
        (self.repo.root / "README.md").unlink()
        self.assertEqual(self.stop(), [])
        with TempRepo(init_git=False) as self.repo:
            self.begin()
            self.assertEqual(self.hook("stop"), (0, ""))
            (self.repo.root / ".git").mkdir()  # empty, so git finds no repository here either
            (self.repo.root / "project").mkdir()
            for folder in (self.repo.root, self.repo.root / "project"):
                self.assertEqual(self.hook("stop", folder), (0, ""))

    def test_commands_that_read_uncommitted_work_fail_when_it_cannot_be_read(self) -> None:
        self.repo.write("coverage.xml", "<coverage/>\n")  # `coverage` looks for it first
        self.break_index()
        for name in ("deps", "scan", "coverage"):
            with self.subTest(name):
                code, said = self.cli(name, "--worktree")
                self.assertEqual(code, 2)
                self.assertIn("uncommitted changes could not be read (git-failed: ", said)

    def test_a_git_that_hangs_is_asked_once(self) -> None:
        self.commit({"a.cfg": "x = 1\n", "b.cfg": "x = 1\n"})
        self.repo.write("a.cfg", "x = 2\n")
        self.repo.write("b.cfg", "x = 2\n")
        real, asked = subprocess.run, []

        def slow(words: list[str], **options):
            if "update-index" in words:
                asked.append(words)
                raise subprocess.TimeoutExpired(words, 30)
            return real(words, **options)

        with mock.patch.object(git.subprocess, "run", slow):
            (change,) = git.collect(self.repo.root, "worktree")
        self.assertEqual(change.unchecked, "git-failed: git update-index timed out after 30s")
        self.assertEqual(len(asked), 1)


class TrapTests(ReaderTestCase):
    """Each once stopped the whole check, or hid a file from it."""

    def setUp(self) -> None:
        super().setUp()
        self.commit({"other.cfg": "x = 1\n", "app.cfg": "a = 1\nb = 2\n"})

    def edit_other(self) -> None:
        self.repo.write("other.cfg", KEY_LINE)

    def not_checked(self) -> dict[str, str]:
        changes = git.collect(self.repo.root, "worktree")
        return {c.path: c.unchecked for c in changes if c.unchecked}

    def test_files_that_differ_only_in_line_endings_are_not_changes(self) -> None:
        self.repo.git("config", "core.autocrlf", "true")
        (self.repo.root / "app.cfg").write_bytes(b"a = 1\r\nb = 2\r\n")
        self.edit_other()
        self.assertEqual(self.folder(), [OTHER])
        changes = git.collect(self.repo.root, "worktree")
        self.assertEqual([c.path for c in changes], ["other.cfg"])

    def test_safecrlf_does_not_refuse_a_file(self) -> None:
        self.repo.git("config", "core.autocrlf", "input")
        self.repo.git("config", "core.safecrlf", "true")
        (self.repo.root / "app.cfg").write_bytes(b"a = 1\r\n" + KEY_LINE.encode())
        self.edit_other()
        self.assertEqual(self.folder(), [("secrets", "app.cfg"), OTHER])

    def test_a_required_filter_that_fails_is_reported_for_its_own_file(self) -> None:
        self.commit({".gitattributes": "app.cfg filter=broken\n"})
        self.repo.git("config", "filter.broken.clean", "echo what the filter says >&2; exit 1")
        self.repo.git("config", "filter.broken.required", "true")
        self.repo.write("app.cfg", "a = 2\n")
        self.edit_other()
        self.assertEqual(self.folder(), [("not-checked", "app.cfg"), OTHER])
        # What git says of the file, not the filter's own output, which could be anything.
        why = "git-failed: git update-index failed with exit code 128: "
        self.assertRegex(self.not_checked()["app.cfg"], f"^{why}(error|fatal): ")
        self.begin()
        self.assertEqual(self.stop(), [("not-checked", "app.cfg"), OTHER])

    @posix_only
    def test_a_repository_path_with_a_colon(self) -> None:
        with tempfile.TemporaryDirectory(suffix="a:b") as folder:
            root = Path(folder).resolve() / "r"
            self.repo.git("clone", "-q", ".", str(root))
            (root / "other.cfg").write_text(KEY_LINE)
            self.assertEqual(self.folder(root), [OTHER])

    def test_a_sparse_checkout(self) -> None:
        self.commit({"in/a.cfg": "x = 1\n", "out/b.cfg": "x = 1\n", "out/c.cfg": "x = 1\n"})
        self.repo.git("sparse-checkout", "set", "in")
        self.assertFalse((self.repo.root / "out").exists())
        self.assertEqual(git.collect(self.repo.root, "worktree"), [])
        self.repo.write("in/a.cfg", KEY_LINE)
        self.repo.write("out/b.cfg", KEY_LINE)  # tracked, and written outside what is checked out
        self.edit_other()
        self.assertEqual(self.folder(), [("secrets", "in/a.cfg"), OTHER, ("secrets", "out/b.cfg")])

    def test_a_repository_with_no_commit(self) -> None:
        with TempRepo(init_git=False) as self.repo:
            self.repo.git("init", "-q", "-b", "main")
            self.assertEqual(git.collect(self.repo.root, "worktree"), [])  # and no index
            self.repo.stage("app.cfg", KEY_LINE)
            self.repo.write("other.cfg", KEY_LINE)
            self.assertEqual(self.folder(), [("secrets", "app.cfg"), OTHER])
            self.assertEqual(self.stop(), [("secrets", "app.cfg"), OTHER])

    def test_a_linked_worktree(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            linked = Path(folder).resolve() / "linked"
            self.repo.git("worktree", "add", "-q", str(linked), "-b", "linked")
            (linked / "other.cfg").write_text(KEY_LINE)
            self.assertEqual(self.folder(linked), [OTHER])
            self.assertEqual(self.folder(), [])

    @posix_only
    def test_a_repository_path_with_a_line_break_is_never_read_as_no_changes(self) -> None:
        with tempfile.TemporaryDirectory(suffix="a\nb") as folder:
            linked = Path(folder).resolve() / "linked"
            self.repo.git("clone", "-q", ".", str(linked))
            self.repo.git("-C", str(linked), "worktree", "add", "-q", "../second")
            for root in (linked, linked.parent / "second"):
                (root / "other.cfg").write_text(KEY_LINE)
                with self.subTest(root.name):
                    changes = git.collect(root, "worktree")
                    self.assertTrue([c for c in changes if c.unchecked])

    def test_an_index_named_by_the_environment_is_the_one_read(self) -> None:
        """As in the hook of `git commit <path>`, which commits an index of its own."""
        with tempfile.TemporaryDirectory() as folder:
            other = Path(folder) / "index"
            other.write_bytes((self.repo.root / ".git" / "index").read_bytes())
            self.edit_other()
            self.break_index()
            before = other.read_bytes()
            with mock.patch.dict(os.environ, {"GIT_INDEX_FILE": str(other)}):
                self.assertEqual(self.folder(), [OTHER])
                self.assertEqual(os.environ["GIT_INDEX_FILE"], str(other))
            self.assertNotIn("GIT_OBJECT_DIRECTORY", os.environ)
            self.assertEqual(other.read_bytes(), before)

    @posix_only
    def test_a_file_nobody_can_read(self) -> None:
        self.repo.write("app.cfg", "a = 2\n").chmod(0)
        self.edit_other()
        if os.access(self.repo.root / "app.cfg", os.R_OK):
            self.skipTest("this user can read every file")
        self.assertEqual(self.folder(), [("not-checked", "app.cfg"), OTHER])

    @posix_only
    def test_a_tracked_file_replaced_by_a_fifo(self) -> None:
        (self.repo.root / "app.cfg").unlink()
        os.mkfifo(self.repo.root / "app.cfg")
        self.edit_other()
        self.assertEqual(self.folder(), [("not-checked", "app.cfg"), OTHER])

    @posix_only
    def test_an_untracked_fifo(self) -> None:
        os.mkfifo(self.repo.root / "pipe")
        self.edit_other()
        self.assertEqual(self.folder(), [OTHER])

    def test_a_nested_repository(self) -> None:
        self.repo.git("clone", "-q", ".", str(self.repo.root / "nested"))
        self.repo.write("nested/other.cfg", KEY_LINE)
        self.edit_other()
        self.assertEqual(self.folder(), [OTHER])

    def test_a_file_added_with_intent_to_add(self) -> None:
        self.repo.write("new.cfg", KEY_LINE)
        self.repo.git("add", "-N", "new.cfg")
        self.edit_other()
        self.assertEqual(self.folder(), [("secrets", "new.cfg"), OTHER])

    def test_each_of_many_files_git_cannot_add_is_named(self) -> None:
        names = [f"d{n}.cfg" for n in range(9)]
        self.commit({".gitattributes": "d[258].cfg filter=broken\n", **dict.fromkeys(names, "x\n")})
        self.repo.git("config", "filter.broken.clean", "no-such-program")
        self.repo.git("config", "filter.broken.required", "true")
        for name in names:
            self.repo.write(name, KEY_LINE)
        bad = ["d2.cfg", "d5.cfg", "d8.cfg"]
        self.assertEqual(sorted(self.not_checked()), bad)
        found = [path for rule, path in self.folder() if rule == "secrets"]
        self.assertEqual(found, [name for name in names if name not in bad])


class LeavesNoTraceTests(ReaderTestCase):
    def check_leaves_no_trace(self) -> None:
        self.begin()
        before = everything(self.repo.root)
        self.assertEqual(self.folder(), [("secrets", "app.cfg"), ("secrets", "new.cfg")])
        self.assertEqual(self.stop(), [("secrets", "app.cfg"), ("secrets", "new.cfg")])
        self.assertEqual(everything(self.repo.root), before)

    def changed(self) -> None:
        self.commit({"app.cfg": "x = 1\n", "same.cfg": "y = 1\n"})
        self.repo.write("app.cfg", KEY_LINE)
        self.repo.write("new.cfg", KEY_LINE)
        os.utime(self.repo.root / "same.cfg", (1, 1))  # `git status` would refresh the index

    def test_the_index_the_objects_and_the_files_stay_as_they_were(self) -> None:
        self.changed()
        self.check_leaves_no_trace()

    def test_a_split_index_writes_nothing_beside_the_real_one(self) -> None:
        self.changed()
        self.repo.git("config", "core.splitIndex", "true")
        for already_split in (False, True):
            with self.subTest(already_split=already_split):
                if already_split:
                    self.repo.git("update-index", "--force-write-index")
                shared = list((self.repo.root / ".git").glob("sharedindex.*"))
                self.assertEqual(bool(shared), already_split)
                self.check_leaves_no_trace()

    def test_the_index_of_a_submodule_is_not_refreshed(self) -> None:
        with TempRepo() as other:
            allow = ("-c", "protocol.file.allow=always")
            self.repo.git(*allow, "submodule", "add", "-q", str(other.root), "sub")
        self.changed()
        os.utime(self.repo.root / "sub" / "README.md", (1, 1))
        self.check_leaves_no_trace()

    @unittest.skipIf(os.name == "nt", "the hook is a shell script")
    def test_a_planted_index_hook_never_runs(self) -> None:
        self.changed()
        hook = self.repo.write("planted/post-index-change", "#!/bin/sh\ntouch ran\n")
        hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
        self.commit({".gitattributes": "* text\n"})
        self.repo.git("config", "core.hooksPath", "planted")
        self.repo.git("add", "app.cfg")
        ran = self.repo.root / "ran"
        self.assertTrue(ran.exists())  # git does run it, for a command of its own
        ran.unlink()
        self.folder()
        git.collect(self.repo.root, "staged")  # the trusted attributes are read by an index too
        self.assertFalse(ran.exists())


if __name__ == "__main__":
    unittest.main()
