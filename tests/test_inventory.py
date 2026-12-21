"""Staged and base modes inspect every path in git's own raw inventory (issue #272)."""

from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import os
import stat
import subprocess
import unittest
from unittest import mock

from clerk_of_works import accept, checks, cli, git
from clerk_of_works.config import load
from clerk_of_works.findings import Finding, render_json
from tests.helpers import FAKE_AWS_KEY, TempRepo

KEY_LINE = f'aws_key = "{FAKE_AWS_KEY}"\n'
RULES = ("secrets", "forbidden-files", "not-checked")
# diff.dstPrefix needs git 2.45; an older git ignores it, so that row passes anywhere.
PREFIXES = ("diff.noprefix=true", "diff.mnemonicPrefix=true", "diff.dstPrefix=x/")


def injected(*settings: str, **more: str):
    """The environment of a person whose git settings come from outside the repository."""
    env = {"GIT_CONFIG_COUNT": str(len(settings)), **more}
    for at, setting in enumerate(settings):
        env[f"GIT_CONFIG_KEY_{at}"], env[f"GIT_CONFIG_VALUE_{at}"] = setting.split("=")
    return mock.patch.dict(os.environ, env)


class InventoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = self.enterContext(TempRepo())

    def judged(self, mode: str = "staged") -> list[tuple[str, str, str]]:
        """Clerk's blocking findings, once its paths match git's raw inventory: the
        oracle is git's plumbing, read here, never Clerk's own parser."""
        base = "main" if mode == "base" else None
        scope = (
            ["diff-tree", "-r", "main", "HEAD"]
            if base
            else ["diff-index", "--cached", "--ita-invisible-in-index", "HEAD"]
        )
        raw = subprocess.run(
            ["git", *scope, "--raw", "-z"], cwd=self.repo.root, capture_output=True, check=True
        ).stdout.decode()
        changes = git.collect(self.repo.root, mode, base)
        self.assertEqual(sorted(c.path for c in changes), sorted(raw.split("\0")[1::2]))
        found, _ = checks.run_all(changes, load(self.repo.root), branch=bool(base))
        return [(f.rule, f.severity, f.path) for f in found if f.rule in RULES]

    @unittest.skipIf(os.name == "nt", "symlinks need Developer Mode on Windows")
    def test_symlink_replaced_by_file_with_key_blocks_staged_and_on_a_branch(self) -> None:
        (self.repo.root / "conf").symlink_to("README.md")
        self.repo.git("add", "conf")
        self.repo.git("commit", "-q", "-m", "link")
        (self.repo.root / "conf").unlink()
        self.repo.stage("conf", KEY_LINE)
        self.assertEqual(self.judged(), [("secrets", "block", "conf")])
        self.repo.git("checkout", "-q", "-b", "feature")
        self.repo.git("commit", "-q", "-m", "file")
        self.assertEqual(self.judged("base"), [("secrets", "block", "conf")])

    def test_binary_forbidden_file_blocks_under_each_prefix_setting(self) -> None:
        (self.repo.root / "cert.pfx").write_bytes(b"\x30\x82\x00\x00" * 64)
        self.repo.git("add", "-f", "cert.pfx")
        for setting in PREFIXES:
            with self.subTest(setting), injected(setting):
                self.assertEqual(self.judged(), [("forbidden-files", "block", "cert.pfx")])

    def test_root_anchored_pattern_blocks_under_mnemonic_prefix(self) -> None:
        self.repo.write(".clerk/config.toml", '[paths]\nforbidden = ["config/secrets.yml"]\n')
        self.repo.stage("config/secrets.yml", "region: eu\n")
        with injected("diff.mnemonicPrefix=true"):
            self.assertEqual(self.judged(), [("forbidden-files", "block", "config/secrets.yml")])

    @unittest.skipIf(os.name == "nt", "the external diff is a shell script")
    def test_external_diff_and_injected_settings_cannot_hide_a_key(self) -> None:
        tool = self.repo.write("../quiet.sh", "#!/bin/sh\necho 'nothing changed'\n")
        tool.chmod(0o755)
        self.addCleanup(tool.unlink)
        self.repo.stage("app.py", KEY_LINE)
        outside = {"GIT_EXTERNAL_DIFF": str(tool), "GIT_DIFF_OPTS": "--unified=9"}
        with injected(f"diff.external={tool}", "diff.noprefix=true", **outside):
            self.assertEqual(self.judged(), [("secrets", "block", "app.py")])

    def test_safe_directory_from_the_environment_still_reaches_git(self) -> None:
        self.repo.stage("app.cfg", KEY_LINE)
        # git 2.35.2 and later. The machine's own git config may already trust every folder.
        other_owner = {"GIT_TEST_ASSUME_DIFFERENT_OWNER": "1", "GIT_CONFIG_NOSYSTEM": "1"}
        other_owner["GIT_CONFIG_GLOBAL"] = os.devnull
        with injected(f"safe.directory={self.repo.root.as_posix()}", **other_owner):
            alone = {**os.environ, "GIT_CONFIG_COUNT": "0"}
            refused = subprocess.run(
                ["git", "status"], cwd=self.repo.root, capture_output=True, env=alone
            )
            if b"dubious ownership" not in refused.stderr:
                self.skipTest("this git does not refuse the repository without the setting")
            self.assertEqual(self.judged(), [("secrets", "block", "app.cfg")])

    def test_failed_read_tree_is_a_blocking_finding_not_empty_attributes(self) -> None:
        self.repo.stage("app.py", "x = 1\n")
        real = git.command

        def broken(*args: str) -> list[str]:
            return real(*args, *(["--no-such-option"] if args[0] == "read-tree" else []))

        with mock.patch.object(git, "command", broken):
            changes = git.collect(self.repo.root, "staged")
        found, _ = checks.run_all(changes, load(self.repo.root))
        got = [(f.rule, f.severity, f.path, f.reason) for f in found]
        self.assertEqual(got, [("not-checked", "block", "", "git-failed")])

    def test_unusual_file_names_are_each_inspected_under_their_own_name(self) -> None:
        names = ["a b.py", "new\nline.py", "q\"uote's.py", "caf\u00e9/\u65e5\u672c.py"]
        blob = self.repo.git("hash-object", "-w", "--stdin", data="x = 1\n").strip()
        listed = "".join(f"100644 {blob}\t{name}\0" for name in names)
        # No file is written, so any OS can hold them; git on Windows needs telling so.
        anywhere = ("-c", "core.protectNTFS=false")
        self.repo.git(*anywhere, "update-index", "-z", "--index-info", data=listed)
        held = self.repo.git("ls-files", "-z", data="").split("\0")  # data: read as UTF-8
        self.assertEqual(set(names) - set(held), set())
        self.assertEqual(self.judged(), [])
        changes = git.collect(self.repo.root, "staged")
        self.assertEqual(
            {c.path: c.added for c in changes}, {name: [(1, "x = 1")] for name in names}
        )

    def test_content_the_commit_does_not_change_or_hold_is_not_read(self) -> None:
        (self.repo.root / "cfg.dat").write_bytes(b"\0\1\2\3" * 9 + KEY_LINE.encode())
        self.repo.git("add", "-f", "cfg.dat")
        self.repo.git("commit", "-q", "-m", "data")
        self.repo.git("update-index", "--chmod=+x", "cfg.dat")
        self.repo.write(".env", "A=1\n")
        self.repo.git("add", "-f", "-N", ".env")
        self.assertEqual(self.judged(), [])

    def test_text_after_a_lone_carriage_return_is_still_read(self) -> None:
        (self.repo.root / "app.py").write_bytes(b"x = 1\r" + KEY_LINE.encode())
        self.repo.git("add", "app.py")
        self.assertEqual(self.judged(), [("secrets", "block", "app.py")])

    def test_not_checked_blocks_whatever_the_config_or_a_trailer_says(self) -> None:
        self.repo.write(".clerk/config.toml", '[checks]\nnot-checked = "off"\n')
        config = load(self.repo.root)
        unread = git.FileChange("lib", added=[(1, KEY_LINE)], unchecked="unknown-git-status: X")
        found, _ = checks.run_all([unread], config)
        message = "not checked (change-inventory, unknown-git-status): X"
        fix = "make the change readable to git, then check again"
        want = Finding("not-checked", "block", message, "lib", 0, fix, found[0].fingerprint,
                       "change-inventory", "unknown-git-status", "none")  # fmt: skip
        self.assertEqual(found, [want])  # and no other check read the path
        self.assertFalse(accept.acceptable("not-checked", config))
        other = dataclasses.replace(want, rule="todo", check="", reason="", completeness="")
        docs = json.loads(render_json([want, other], 1))["findings"]
        self.assertEqual(docs[0], dataclasses.asdict(want))
        self.assertEqual(set(docs[0]) - set(docs[1]), {"check", "reason", "completeness"})

    def test_replace_refs_cannot_swap_what_is_read_staged_or_on_a_branch(self) -> None:
        self.repo.stage("app.cfg", KEY_LINE)
        real = self.repo.git("rev-parse", ":app.cfg").strip()
        clean = self.repo.git("hash-object", "-w", "--stdin", data='k = "nothing"\n').strip()
        self.repo.git("replace", real, clean)
        self.assertEqual(self.judged(), [("secrets", "block", "app.cfg")])
        self.repo.git("checkout", "-q", "-b", "feature")
        self.repo.git("commit", "-q", "-m", "key")
        self.assertEqual(self.judged("base"), [("secrets", "block", "app.cfg")])

    def test_replaced_attributes_cannot_mark_a_file_not_to_diff(self) -> None:
        self.repo.stage(".gitattributes", "# none\n")
        self.repo.git("commit", "-q", "-m", "attributes")
        hide = self.repo.git("hash-object", "-w", "--stdin", data="* -diff\n").strip()
        self.repo.git("replace", self.repo.git("rev-parse", "HEAD:.gitattributes").strip(), hide)
        self.repo.stage("app.py", "x = 1\n")
        got = [(c.path, c.binary, c.added) for c in git.collect(self.repo.root, "staged")]
        self.assertEqual(got, [("app.py", False, [(1, "x = 1")])])

    def test_commands_that_read_a_branch_fail_when_it_cannot_be_read(self) -> None:
        self.repo.git("checkout", "-q", "--orphan", "feature")
        self.repo.stage("app.py", KEY_LINE)
        self.repo.git("commit", "-q", "-m", "no merge base")
        self.repo.write("coverage.xml", "<coverage/>\n")  # `coverage` looks for it first
        for name in ("deps", "scan", "coverage", "mutate"):
            said = io.StringIO()
            with self.subTest(name):
                with contextlib.redirect_stderr(said), contextlib.redirect_stdout(said):
                    code = cli.main(["-C", str(self.repo.root), name, "--base", "main"])
                self.assertEqual(code, 2)
                self.assertIn(
                    "(git-failed: git merge-base failed with exit code 1)\n", said.getvalue()
                )

    def test_unreadable_object_blocks_under_its_own_path(self) -> None:
        self.repo.stage("ok.py", "x = 1\n")
        self.repo.stage("gone.py", "y = 2\n")
        blob = self.repo.git("rev-parse", ":gone.py").strip()
        loose = self.repo.root / ".git" / "objects" / blob[:2] / blob[2:]
        loose.chmod(stat.S_IWRITE)  # git writes it read-only, which Windows will not unlink
        loose.unlink()
        changes = git.collect(self.repo.root, "staged")
        got = [(c.path, c.unchecked.split(":")[0], c.added) for c in changes]
        self.assertEqual(got, [("gone.py", "unreadable-object", []), ("ok.py", "", [(1, "x = 1")])])
        self.assertEqual(self.judged(), [("not-checked", "block", "gone.py")])

    def test_malformed_inventory_or_failed_git_is_never_read_as_no_changes(self) -> None:
        self.repo.stage("app.py", KEY_LINE)
        real = git._plumb
        no_path = b":000000 100644 " + b"0" * 40 + b" " + b"1" * 40 + b" A\0"
        for raw in (b":100644 bad\0app.py\0", no_path):

            def fake(root, *args, raw=raw):
                return raw if "--raw" in args else real(root, *args)

            with self.subTest(raw), mock.patch.object(git, "_plumb", fake):
                changes = git.collect(self.repo.root, "staged")
            want = "git-failed: git diff-index printed an entry that cannot be read"
            self.assertEqual([(c.path, c.unchecked) for c in changes], [("", want)])
        with self.assertRaisesRegex(git.GitError, "^git cat-file failed with exit code 128: fatal"):
            git._plumb(self.repo.root, "cat-file", "blob", "0" * 40)

    def test_modified_file_keeps_line_numbers_and_endings_under_outside_settings(self) -> None:
        lines = [f"v{n} = {n}" for n in range(1, 31)]
        (self.repo.root / "app.py").write_bytes("\r\n".join(lines).encode() + b"\r\n")
        self.repo.git("add", "app.py")
        self.repo.git("commit", "-q", "-m", "crlf")
        lines[9], lines[20] = "ten = 10", KEY_LINE.strip()
        (self.repo.root / "app.py").write_bytes("\r\n".join(lines).encode() + b"\r\n")
        self.repo.git("add", "app.py")
        outside = {"GIT_DIFF_OPTS": "--unified=9", "GIT_EXTERNAL_DIFF": "false"}
        with injected("diff.noprefix=true", "diff.interHunkContext=9", "diff.context=9", **outside):
            (change,) = git.collect(self.repo.root, "staged")
            self.assertEqual(change.added, [(10, "ten = 10"), (21, KEY_LINE.strip())])
            self.assertEqual(change.removed, ["v10 = 10", "v21 = 21"])
            self.assertEqual(self.judged(), [("secrets", "block", "app.py")])

    def test_submodule_pointer_reads_as_git_prints_it(self) -> None:
        commit = self.repo.git("rev-parse", "HEAD").strip()
        self.repo.git("update-index", "--add", "--cacheinfo", f"160000,{commit},sub")
        (change,) = git.collect(self.repo.root, "staged")
        self.assertEqual((change.path, change.added), ("sub", [(1, f"Subproject commit {commit}")]))
