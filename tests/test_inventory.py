"""Staged and base modes inspect every path in git's own raw inventory (issue #272)."""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import unittest
from unittest import mock

from clerk_of_works import accept, checks, git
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
        for name in names:
            self.repo.stage(name, "x = 1\n")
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
