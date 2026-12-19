"""Wildcards are expanded within a time budget, so the hook always answers."""

from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import time
import unittest
from pathlib import Path
from unittest import mock

from clerk_of_works import hooks, shell
from tests.helpers import TempRepo

TOO_WIDE = (
    "/**/zz [block] protected-paths: wildcard is too wide to check against protected files"
    " | fix: name the folder you mean instead of a wildcard across the whole tree,"
    " or ask the user to run it\n"
)


def _decide(repo: TempRepo, command: str) -> tuple[int, str]:
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(repo.root)}
    payload["session_id"] = command[:60]
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code = hooks.handle("claude", "pre-tool", json.dumps(payload), repo.root)
    return code, err.getvalue()


class ExpandTests(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo()
        self.addCleanup(self.repo.__exit__, None, None, None)
        for name in ("AGENTS.md", "src/a.py", "src/pkg/b.py", "src/pkg/deep/c.py", ".clerk/x.toml"):
            self.repo.write(name, "x\n")
        self.root = self.repo.root

    def _names(self, pattern: str) -> list[str]:
        return [p.relative_to(self.root).as_posix() for p in shell.expand(self.root, pattern)]

    def test_a_plain_name_is_itself_whether_or_not_it_exists(self):
        self.assertEqual(self._names("missing.txt"), ["missing.txt"])

    def test_single_level_wildcards(self):
        self.assertEqual(self._names("src/*.py"), ["src/a.py"])
        self.assertEqual(self._names("AGENT?.md"), ["AGENTS.md"])
        self.assertEqual(self._names("[A-B]GENTS.md"), ["AGENTS.md"])
        self.assertEqual(self._names("src/*/b.py"), ["src/pkg/b.py"])

    def test_recursive_wildcards(self):
        self.assertEqual(
            self._names("src/**/*.py"), ["src/a.py", "src/pkg/b.py", "src/pkg/deep/c.py"]
        )
        self.assertEqual(
            self._names("src/pkg/**"),
            ["src/pkg", "src/pkg/b.py", "src/pkg/deep", "src/pkg/deep/c.py"],
        )

    def test_hidden_names_need_a_pattern_that_starts_with_a_dot(self):
        self.assertEqual(self._names("*/x.toml"), [])
        self.assertEqual(self._names(".cler?/x.toml"), [".clerk/x.toml"])

    def test_nothing_matching_gives_nothing(self):
        self.assertEqual(self._names("src/*.rs"), [])
        self.assertEqual(self._names("nowhere/**/*.py"), [])

    def test_a_walk_past_the_budget_raises_instead_of_running_on(self):
        with self.assertRaises(shell.TooWide) as raised:
            list(shell.expand(self.root, "src/**/*.py", shell.Budget(seconds=-1.0)))
        self.assertEqual(str(raised.exception), "src/**/*.py")


class _Unreadable:
    """A folder entry whose target cannot be read, like /proc/1/cwd for another user."""

    name, path = "cwd", "/proc/1/cwd"

    def is_symlink(self):
        return True

    def is_dir(self, follow_symlinks=True):
        raise PermissionError(13, "Permission denied", self.path)


class WalkFailureTests(unittest.TestCase):
    def test_an_entry_that_cannot_be_read_is_skipped_not_raised(self):
        deadline = time.monotonic() + 5
        for head, parts in (("*", ("*", "zz")), ("cw*", ("cw*", "zz")), ("**", ("**", "zz"))):
            with self.subTest(head):
                found = shell._entry_matches(_Unreadable(), head, parts, deadline, False)
                self.assertEqual(list(found), [])

    def test_a_link_that_cannot_be_read_is_not_a_folder(self):
        self.assertIs(shell._is_dir(_Unreadable(), follow=True), False)
        self.assertIs(shell._is_dir(_Unreadable(), follow=False), False)

    def test_an_unexpected_error_in_the_walk_is_too_wide_not_a_crash(self):
        with (
            mock.patch.object(shell, "_matches", side_effect=PermissionError(13, "denied")),
            self.assertRaises(shell.TooWide) as raised,
        ):
            list(shell.expand(Path("/"), "proc/1/cw*/zz"))
        self.assertEqual(str(raised.exception), "proc/1/cw*/zz")


class SymlinkTests(unittest.TestCase):
    def setUp(self):
        self.repo = TempRepo()
        self.addCleanup(self.repo.__exit__, None, None, None)
        self.repo.write(".clerk/config.toml", "")
        self.repo.write("src/a.py", "x = 1\n")
        try:
            (self.repo.root / "y").symlink_to(".clerk", target_is_directory=True)
            (self.repo.root / "src/loop").symlink_to("..", target_is_directory=True)
        except OSError:
            self.skipTest("symbolic links are not available here")

    def _names(self, pattern: str) -> list[str]:
        found = shell.expand(self.repo.root, pattern)
        return [p.relative_to(self.repo.root).as_posix() for p in found]

    def test_a_recursive_wildcard_looks_one_level_into_a_symlinked_folder(self):
        self.assertEqual(self._names("**/config.toml"), ["y/config.toml"])

    def test_a_symlink_back_up_the_tree_does_not_loop(self):
        self.assertEqual(self._names("**/a.py"), ["src/a.py"])
        self.assertEqual(self._names("**/loop/**/loop/src/a.py"), ["src/loop/src/loop/src/a.py"])

    def test_what_a_link_leads_to_is_marked_so_it_gets_the_full_check(self):
        (self.repo.root / "AGENTS.md").write_text("# rules\n", encoding="utf-8")
        (self.repo.root / "src/alias.js").symlink_to("../AGENTS.md")
        root = self.repo.root
        found = {f.path: f.linked for f in shell.find(root, "**/config.toml")}
        self.assertEqual(found, {str(root / "y/config.toml"): True})
        found = {f.path: f.linked for f in shell.find(root, "src/*.??")}
        self.assertEqual(found, {str(root / "src/a.py"): False, str(root / "src/alias.js"): True})
        self.assertEqual(
            list(shell.find(root, "plain.txt")), [shell.Found(str(root / "plain.txt"), True)]
        )
        self.assertEqual(
            list(shell.find(root, "s*/../src/a.py")),
            [shell.Found(str(root / "src/../src/a.py"), True)],
        )

    def test_a_found_path_cannot_be_changed_after_the_walk(self):
        found = shell.Found("/repo/a.py", False)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            found.linked = True

    def test_a_harmless_name_that_links_to_a_protected_file_is_blocked(self):
        (self.repo.root / "AGENTS.md").write_text("# rules\n", encoding="utf-8")
        (self.repo.root / "src/alias.js").symlink_to("../AGENTS.md")
        code, reason = _decide(self.repo, "truncate -s 0 src/*.js")
        self.assertEqual(code, hooks.BLOCK)
        self.assertIn("AGENTS.md [block] protected-paths", reason)

    def test_a_write_through_a_symlinked_folder_is_blocked(self):
        for command in ("rm **/config.toml", "sed -i s/block/warn/ **/config.toml"):
            with self.subTest(command):
                code, reason = _decide(self.repo, command)
                self.assertEqual(code, hooks.BLOCK)
                self.assertIn(".clerk/config.toml [block] protected-paths", reason)


class WideProjectTests(unittest.TestCase):
    """A project with many dependency folders: only likely names are looked at closely."""

    @classmethod
    def setUpClass(cls):
        cls.repo = TempRepo()
        cls.addClassCleanup(cls.repo.__exit__, None, None, None)
        cls.repo.write("AGENTS.md", "# rules\n")
        cls.repo.write(".clerk/config.toml", "")
        cls.repo.write("src/app.js", "x\n")
        for i in range(40):
            for name in ("index.js", "util.js", "README.md"):
                cls.repo.write(f"node_modules/pkg{i}/lib/{name}", "x\n")
        cls.repo.write("node_modules/pkg7/AGENTS.md", "# theirs\n")

    def test_a_wide_wildcard_resolves_only_names_that_could_be_protected(self):
        for command in ('npx eslint --fix "**/*.js"', 'npx prettier --check "**/*.js"'):
            with (
                self.subTest(command),
                mock.patch.object(hooks, "_relative", wraps=hooks._relative) as resolve,
                mock.patch("clerk_of_works.deps.fetch_json", return_value={}),
            ):
                self.assertEqual(_decide(self.repo, command), (0, ""))
                looked_at = [call.args[0] for call in resolve.call_args_list]
                self.assertEqual([path for path in looked_at if path.endswith(".js")], [])

    def test_a_protected_name_among_many_files_is_still_found(self):
        code, reason = _decide(self.repo, 'npx prettier --write "**/*.md"')
        self.assertEqual(code, hooks.BLOCK)
        self.assertIn("AGENTS.md [block] protected-paths", reason)

    def test_a_protected_name_deep_in_the_tree_is_still_found(self):
        code, reason = _decide(self.repo, "rm node_modules/**/AGENTS.md")
        self.assertEqual(code, hooks.BLOCK)
        self.assertIn("node_modules/pkg7/AGENTS.md [block] protected-paths", reason)

    def test_protected_folders_and_whole_tree_targets_are_still_found(self):
        for command, path in (
            ("rm .clerk/*.toml", ".clerk/config.toml"),
            ("rm .cler?/**", ".clerk/config.toml"),
            ("rm -rf .cl*", ".clerk"),
            ("rm -rf ./*/../.clerk/*", ".clerk/config.toml"),
        ):
            with self.subTest(command):
                code, reason = _decide(self.repo, command)
                self.assertEqual(code, hooks.BLOCK)
                self.assertIn(f"{path} [block] protected-paths", reason)

    def test_the_shortlist_agrees_with_the_full_check_on_every_file(self):
        _assert_shortlist_agrees(self, self.repo.root)


def _assert_shortlist_agrees(test: unittest.TestCase, root: Path) -> int:
    """The shortlist says "might" for every path the full check protects, in both modes.
    Returns how many paths the full check protects, so a caller can see it found some."""
    config, protected_paths = hooks.config_mod.load(root), 0
    for tree in (False, True):
        shortlist = hooks._Shortlist(config, tree)
        for path in [root, *root.rglob("*")]:
            rel = hooks._relative(str(path), config.root)
            protected = hooks.files.is_protected(rel, config) or (
                tree and hooks.files.covers_protected(rel, config)
            )
            if protected:
                protected_paths += 1
                test.assertTrue(shortlist.might(str(path)), f"{rel} (tree={tree})")
    return protected_paths


class CustomPatternTests(unittest.TestCase):
    """Protected patterns a project adds, of shapes the default list does not have."""

    # Each with a path it protects: bare with `**`, which crosses folders, then bare with
    # a wildcard after a fixed part.
    PATTERNS = (
        ("secrets**", "secrets/a/b.txt"), ("**secret", "src/secret"), ("se**ts", "se/x/ts"),
        ("*.key**", "id.key/x"), ("x**/y?z", "x1/x2/yzz"),
        ("ab?cd", "abxcd"), ("ab*", "abq.txt"), ("abc[x]d", "abc[x]d"), ("a?/b*c", "a1/bxc"),
    )  # fmt: skip

    def setUp(self):
        self.repo = TempRepo()
        self.addCleanup(self.repo.__exit__, None, None, None)
        for rel in ("AGENTS.md", "secrets/a/b.txt", "ab/notes.txt", "apple.txt"):
            self.repo.write(rel, "x\n")

    def _protect(self, *patterns: str) -> None:
        self.repo.write(".clerk/config.toml", f"[paths]\nprotected = {json.dumps(patterns)}\n")

    def test_a_wildcard_match_a_custom_pattern_protects_is_blocked(self):
        # From review: `secrets**` reaches into folders, and in tree mode `ab?cd` counts `ab`.
        self._protect("secrets**", "ab?cd")
        for command, path in (("rm -f secrets/a/*", "secrets/a/b.txt"), ("rm -rf a*", "ab")):
            with self.subTest(command):
                code, reason = _decide(self.repo, command)
                self.assertEqual(code, hooks.BLOCK)
                self.assertIn(f"{path} [block] protected-paths", reason)
        self.assertEqual(_decide(self.repo, "rm -rf ap*"), (0, ""))

    def test_only_a_whole_tree_target_counts_the_folder_above_a_protected_file(self):
        self._protect("ab?cd")
        config, folder = hooks.config_mod.load(self.repo.root), str(self.repo.root / "ab")
        modes = [hooks._Shortlist(config, tree).might(folder) for tree in (False, True)]
        self.assertEqual(modes, [False, True])

    def test_the_shortlist_agrees_with_the_full_check_on_custom_patterns(self):
        for _, rel in self.PATTERNS:
            self.repo.write(rel, "x\n")
        for rel in ("secret", "sets", "deep/se/ts", "a/b", "x/yaz", "abc/z.txt", "other/file.txt"):
            self.repo.write(rel, "x\n")  # near misses
        for pattern, example in self.PATTERNS:
            with self.subTest(pattern):
                self._protect(pattern)
                config = hooks.config_mod.load(self.repo.root)
                self.assertTrue(hooks.files.is_protected(example, config))
                self.assertGreater(_assert_shortlist_agrees(self, self.repo.root), 0)


class HookBudgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = TempRepo()
        cls.addClassCleanup(cls.repo.__exit__, None, None, None)
        cls.repo.write("AGENTS.md", "# rules\n")
        cls.repo.write("src/a.py", "x = 1\n")

    def test_the_hook_answers_within_its_budget_on_a_walk_from_the_root(self):
        start = time.monotonic()
        with mock.patch.object(shell, "EXPAND_SECONDS", 0.2):
            code, reason = _decide(self.repo, "touch /**/zz && echo x > AGENTS.md")
        self.assertLess(time.monotonic() - start, 5.0)
        self.assertEqual(code, hooks.BLOCK)
        self.assertIn("[block] protected-paths", reason)

    def test_a_write_too_wide_to_check_is_blocked_and_says_why(self):
        with mock.patch.object(shell, "find", side_effect=shell.TooWide("/**/zz")):
            self.assertEqual(_decide(self.repo, "touch /**/zz"), (hooks.BLOCK, TOO_WIDE))

    def test_text_piped_to_a_shell_gets_the_same_answer(self):
        with mock.patch.object(shell, "find", side_effect=shell.TooWide("/**/zz")):
            self.assertEqual(
                _decide(self.repo, "echo 'touch /**/zz' | sh"), (hooks.BLOCK, TOO_WIDE)
            )

    def test_a_read_only_command_with_a_wide_wildcard_is_not_walked(self):
        with mock.patch.object(shell, "find", side_effect=AssertionError("walked")):
            self.assertEqual(_decide(self.repo, "ls /**/zz"), (0, ""))

    def test_wildcards_inside_the_project_still_work(self):
        self.assertEqual(_decide(self.repo, "rm -f src/*.pyc"), (0, ""))
        code, reason = _decide(self.repo, "rm -f AGENT*.md")
        self.assertEqual(code, hooks.BLOCK)
        self.assertIn("AGENTS.md [block] protected-paths", reason)

    def test_a_wildcard_matching_nothing_is_judged_by_its_text(self):
        code, reason = _decide(self.repo, "touch .husky/*")
        self.assertEqual(code, hooks.BLOCK)
        self.assertIn(".husky/* [block] protected-paths", reason)

    def test_a_path_that_exists_is_judged_by_where_it_is_not_by_its_text(self):
        # From src/, `.clerk/config.toml` is src/.clerk/config.toml: not the clerk's config.
        self.assertEqual(_decide(self.repo, "cd src && touch .clerk/config.toml"), (0, ""))

    def test_one_budget_covers_every_wildcard_in_the_command(self):
        budgets = []

        def record(base, target, budget=None):
            budgets.append(budget)
            return iter(())

        with mock.patch.object(shell, "find", side_effect=record):
            _decide(self.repo, "touch a/* b/* ; rm c/* > d/*")
        self.assertEqual(len(budgets), 8)  # each mention, redirect and write target
        self.assertEqual(len({id(b) for b in budgets}), 1)
        self.assertIsInstance(budgets[0], shell.Budget)

    def test_the_default_budget_is_well_under_the_shortest_agent_timeout(self):
        self.assertLessEqual(shell.EXPAND_SECONDS, 5.0)
        self.assertEqual(shell.fixed_folder(Path("/**/zz")), Path("/"))


if __name__ == "__main__":
    unittest.main()
