"""`clerk init` and its removal never touch anything outside the repository, and a
person's own git hook keeps working with the clerk's block in front of it (#276)."""

import io
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from clerk_of_works import adapters, cli, setup
from tests.helpers import FAKE_AWS_KEY, TempRepo

LAUNCHER = adapters.LAUNCHER_PATH
SKILL = "skills/engineering-workflow"


def _snapshot(folder: Path) -> dict:
    """Every path under ``folder`` with its mode and its bytes or link target."""
    found = {}
    for path in folder.rglob("*"):
        rel = path.relative_to(folder).as_posix()
        if path.is_symlink():
            found[rel] = ("link", os.readlink(path))
        elif path.is_file():
            found[rel] = (path.stat().st_mode, path.read_bytes())
        else:
            found[rel] = ("folder",)
    return found


def _cli(root: Path, *args: str) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(out):
        code = cli.main(["-C", str(root), *args])
    return code, out.getvalue()


def _hook(root: Path, name: str, text: str, mode: int = 0o755, folder: str = ".git/hooks") -> Path:
    path = root / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())
    path.chmod(mode)
    return path


class _Case(unittest.TestCase):
    """A repository, a folder outside it, and git settings no machine can change."""

    def setUp(self):
        repo = TempRepo()
        self.addCleanup(repo._tmp.cleanup)
        self.repo, self.root = repo, repo.root
        self.outside = self.folder()
        self.settings = self.folder() / "gitconfig"
        self.settings.write_text("", encoding="utf-8")
        path = os.pathsep.join((os.path.dirname(sys.executable), os.environ["PATH"]))
        env = {"GIT_CONFIG_GLOBAL": str(self.settings), "GIT_CONFIG_NOSYSTEM": "1", "PATH": path}
        patched = patch.dict(os.environ, env)
        patched.start()
        self.addCleanup(patched.stop)

    def folder(self) -> Path:
        made = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, made, ignore_errors=True)
        return made

    def link(self, rel: str, target: Path | str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            # As a Path: Windows cannot follow a link whose target has forward slashes.
            path.symlink_to(Path(target), target_is_directory=Path(path.parent, target).is_dir())
        except FileExistsError:
            raise
        except OSError:
            self.skipTest("this machine cannot create symlinks")

    def init(self, root: Path | None = None, *args: str) -> str:
        code, out = _cli(root or self.root, "init", "--agents", "claude", *args)
        self.assertEqual(code, 0, out)
        return out

    def assert_refused(self, root: Path, *args: str) -> str:
        """`init` exits 2 and changes nothing, inside or outside, with and without --dry-run."""
        before = _snapshot(root), _snapshot(self.outside)
        for extra in (["--dry-run"], []):
            code, out = _cli(root, "init", "--agents", "claude", *args, *extra)
            self.assertEqual(code, 2, out)
            self.assertEqual((_snapshot(root), _snapshot(self.outside)), before)
        return out

    def commit_secret(self, root: Path | None = None) -> int:
        root = root or self.root
        (root / "app.py").write_text(f'KEY = "{FAKE_AWS_KEY}"\n', encoding="utf-8")
        subprocess.run(["git", "add", "-f", "app.py"], cwd=root, check=True)
        done = subprocess.run(["git", "commit", "-qm", "x"], cwd=root, capture_output=True)
        return done.returncode

    def doctor_line(self, label: str = "checks run before each commit") -> str:
        [line] = [ln for ln in setup.doctor(self.root) if label in ln]
        return line.split()[0]


class HooksFolderTests(_Case):
    def command_in(self, message: str) -> str:
        [line] = [ln for ln in message.splitlines() if ln.strip().startswith("git config ")]
        return line.strip()

    def run_printed(self, command: str, folder: Path) -> None:
        """Run the command `init` printed, split into words as a shell splits it."""
        subprocess.run(shlex.split(command), cwd=folder, check=True)

    def test_machine_wide_folder_is_refused_and_the_command_given_works(self):
        for where in ("global", "local"):
            with self.subTest(where):
                target = ["--file", str(self.settings)] if where == "global" else ["--local"]
                self.repo.git("config", *target, "core.hooksPath", str(self.outside))
                self.assertEqual(self.doctor_line(), "fix")
                message = self.assert_refused(self.root)
                self.assertIn("machine-wide", message)
                command = self.command_in(message)
                self.run_printed(command, self.root)
                self.init()
                self.assertEqual(self.doctor_line(), "ok")
                self.assertNotEqual(self.commit_secret(), 0)
                self.assertEqual(_snapshot(self.outside), {})

    def test_command_given_overrides_a_setting_for_one_worktree(self):
        self.repo.git("config", "extensions.worktreeConfig", "true")
        self.repo.git("config", "--worktree", "core.hooksPath", str(self.outside))
        command = self.command_in(self.assert_refused(self.root))
        self.run_printed(command, self.root)
        self.init()
        self.assertNotEqual(self.commit_secret(), 0)

    def test_command_given_in_a_linked_worktree_works_there(self):
        tree = self.folder() / "tree"
        self.repo.git("worktree", "add", "-q", str(tree))
        self.repo.git("config", "--file", str(self.settings), "core.hooksPath", str(self.outside))
        command = self.command_in(self.assert_refused(tree))
        self.run_printed(command, tree)
        self.init(tree)
        self.assertNotEqual(self.commit_secret(tree), 0)

    def test_refused_before_a_repository_is_created(self):
        self.repo.git("config", "--file", str(self.settings), "core.hooksPath", str(self.outside))
        new = self.folder()
        self.assert_refused(new, "--init-git")
        self.assertEqual(_snapshot(new), {})

    def test_setting_that_applies_only_once_the_repository_exists(self):
        new = self.folder()
        extra = self.settings.with_name("extra")
        self.repo.git("config", "--file", str(extra), "core.hooksPath", str(self.outside))
        key = f"includeIf.gitdir:{new.as_posix()}/.path"
        self.repo.git("config", "--file", str(self.settings), key, str(extra))
        self.assertEqual(_cli(new, "init", "--init-git")[0], 2)
        self.assertEqual(_snapshot(self.outside), {})
        self.assertEqual([p.name for p in new.iterdir()], [".git"])

    def test_hook_from_a_git_template_is_kept(self):
        template = self.folder()
        _hook(template, "pre-commit", "#!/bin/sh\necho mine\n", folder="hooks")
        self.repo.git("config", "--file", str(self.settings), "init.templateDir", str(template))
        new = self.folder()
        self.init(new, "--init-git")
        self.assertIn(b"echo mine", (new / ".git/hooks/pre-commit").read_bytes())

    def test_hooks_folder_linked_outside_is_refused(self):
        shutil.rmtree(self.root / ".git/hooks", ignore_errors=True)
        self.link(".git/hooks", self.outside)
        command = self.command_in(self.assert_refused(self.root))
        self.run_printed(command, self.root)
        self.init()
        self.assertEqual(_snapshot(self.outside), {})

    def test_folder_inside_the_repository_works(self):
        for value in (".githooks", str(self.root / "own hooks")):
            with self.subTest(value):
                self.repo.git("config", "core.hooksPath", value)
                self.init()
                self.assertTrue((self.root / value / "pre-commit").is_file())
                self.assertNotEqual(self.commit_secret(), 0)

    def test_linked_worktree_and_submodule_still_work(self):
        tree = self.folder() / "tree"
        self.repo.git("worktree", "add", "-q", str(tree))
        self.repo.git(
            "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(self.root), "sub"
        )
        for root in (tree, self.root / "sub"):
            with self.subTest(root.name):
                self.init(root)
                self.assertNotEqual(self.commit_secret(root), 0)

    def test_uninstall_leaves_a_machine_wide_hook_alone(self):
        _hook(self.outside, "pre-commit", setup.hook_script("pre-commit"), folder=".")
        self.repo.git("config", "core.hooksPath", str(self.outside))
        before = _snapshot(self.outside)
        report = "\n".join(setup.uninstall(self.root))
        self.assertEqual(_snapshot(self.outside), before)
        self.assertIn(str(self.outside / "pre-commit"), report)


class SymlinkTests(_Case):
    def test_any_file_that_resolves_outside_is_refused(self):
        (self.outside / "there").write_text("mine\n", encoding="utf-8")
        (self.outside / "dir").mkdir()
        for rel, target in (
            ("AGENTS.md", "there"),
            ("AGENTS.md", "missing"),
            (".claude", "dir"),
            (".claude/settings.json", "missing"),
            (".clerk", "dir"),
            (".git/hooks/pre-commit", "missing"),
        ):
            with self.subTest(rel=rel, target=target):
                self.link(rel, self.outside / target)
                self.assertIn(str(Path(rel)), self.assert_refused(self.root).replace("/", os.sep))
                (self.root / rel).unlink()

    def test_chain_and_loop_of_links_are_refused(self):
        self.link("step", self.outside / "missing")
        self.link("AGENTS.md", "step")
        self.assertIn("AGENTS.md", self.assert_refused(self.root))
        (self.root / "step").unlink()
        self.link("step", "AGENTS.md")
        self.assertIn("AGENTS.md", self.assert_refused(self.root))

    def test_repository_reached_through_a_link_is_not_an_escape(self):
        self.link("../" + self.root.name + "-link", self.root)
        link = self.root.with_name(self.root.name + "-link")
        self.addCleanup(link.unlink)
        self.init(link)
        self.assertTrue((self.root / LAUNCHER).is_file())

    def test_agents_and_claude_as_one_file(self):
        for link, real in (("AGENTS.md", "CLAUDE.md"), ("CLAUDE.md", "AGENTS.md")):
            for text in ("# Mine\n", None):
                with self.subTest(link=link, text=text):
                    if text:
                        self.repo.write(real, text)
                    self.link(link, real)
                    self.init()
                    self.init()
                    now = (self.root / real).read_text(encoding="utf-8")
                    self.assertTrue((self.root / link).is_symlink())
                    self.assertNotIn("@AGENTS.md", now)
                    if text:
                        self.assertEqual(now, text + setup.AGENTS_SECTION)
                    else:
                        self.assertIn("clerk check --worktree", now)
                    (self.root / link).unlink()
                    (self.root / real).unlink()

    def test_link_to_a_missing_folder_inside_is_followed(self):
        self.link("AGENTS.md", "docs/agents.md")
        self.init()
        self.assertTrue((self.root / "docs/agents.md").is_file())

    def test_shared_skills_folder_is_set_up_and_removed(self):
        (self.root / ".agents/skills").mkdir(parents=True)
        self.link(".claude/skills", "../.agents/skills")
        self.init()
        self.assertTrue((self.root / ".agents" / SKILL / "SKILL.md").is_file())
        setup.uninstall(self.root)
        self.assertFalse((self.root / ".agents" / SKILL).exists())

    def test_two_different_files_as_one_are_refused(self):
        self.repo.write(".gitignore", "x\n")
        self.link(".gitattributes", ".gitignore")
        self.assert_refused(self.root)

    def test_uninstall_leaves_what_resolves_outside_and_says_so(self):
        self.init()
        for rel in (LAUNCHER, ".claude/settings.json", f".claude/{SKILL}"):
            target = self.outside / Path(rel).name
            shutil.move(self.root / rel, target)
            self.link(rel, target)
        before = _snapshot(self.outside)
        report = "\n".join(setup.uninstall(self.root))
        self.assertEqual(_snapshot(self.outside), before)
        for rel in (LAUNCHER, ".claude/settings.json", f".claude/{SKILL}"):
            self.assertIn(f"left {rel}: ", report)
            self.assertTrue((self.root / rel).is_symlink())

    def test_uninstall_removes_a_skill_that_is_a_link_inside(self):
        self.init()
        shutil.rmtree(self.root / ".claude" / SKILL)
        self.link(f".claude/{SKILL}", f"../../.agents/{SKILL}")
        setup.uninstall(self.root)
        self.assertFalse(os.path.lexists(self.root / ".claude" / SKILL))
        self.assertFalse((self.root / ".agents" / SKILL).exists())


class SubfolderTests(_Case):
    def test_init_in_a_subfolder_sets_up_the_top(self):
        sub = self.root / "a/b"
        sub.mkdir(parents=True)
        out = self.init(sub)
        self.assertIn(str(self.root), out)
        self.assertEqual(list(sub.iterdir()), [])
        self.assertTrue((self.root / LAUNCHER).is_file())
        (self.root / "ok.py").write_text("x = 1\n", encoding="utf-8")
        self.repo.git("add", "ok.py")
        self.repo.git("commit", "-qm", "ok")
        self.assertNotEqual(self.commit_secret(), 0)


class ExistingHookTests(_Case):
    def test_secret_is_refused_whatever_the_old_hook_does_next(self):
        for first in ("#!/bin/sh\n", "#!/usr/bin/env bash\n", "#!/bin/sh -e\n", ""):
            for rest in (
                "exit 0\n",
                "exec true",
                "cat <<X\nexit\nX\nexit 0\n",
                "set -eu\nexit 0\n",
            ):
                with self.subTest(first=first, rest=rest):
                    _hook(self.root, "pre-commit", first + rest)
                    self.init()
                    self.assertEqual(self.doctor_line(), "ok")
                    self.assertNotEqual(self.commit_secret(), 0)

    def test_line_an_older_version_added_is_moved_first(self):
        line = f"{setup.PRE_COMMIT_LINE} || exit 1\n"
        _hook(self.root, "pre-commit", "#!/bin/sh\nexit 0\n" + line)
        self.assertEqual(self.doctor_line(), "fix")
        self.init()
        hook = self.root / ".git/hooks/pre-commit"
        text = hook.read_bytes()
        self.assertEqual(text.count(line.encode()), 1)
        self.assertTrue(text.endswith(b"exit 0\n"))
        self.assertNotEqual(self.commit_secret(), 0)
        self.init()
        self.assertEqual(hook.read_bytes(), text)
        setup.uninstall(self.root)
        self.assertEqual(hook.read_bytes(), b"#!/bin/sh\nexit 0\n")

    def test_commands_added_to_a_hook_an_older_version_made_are_kept(self):
        note = "# clerk-of-works: deterministic checks on staged changes"
        old = f"#!/bin/sh\n{note}\n{setup.PRE_COMMIT_LINE}\n"
        _hook(self.root, "pre-commit", old)
        self.assertEqual(self.doctor_line(), "ok")
        _hook(self.root, "pre-commit", old + "echo mine\n")
        self.assertEqual(self.doctor_line(), "fix")  # its result would be ignored
        self.init()
        self.assertNotEqual(self.commit_secret(), 0)
        setup.uninstall(self.root)
        hook = self.root / ".git/hooks/pre-commit"
        self.assertEqual(hook.read_bytes(), b"#!/bin/sh\necho mine\n")

    def test_hook_that_only_mentions_the_clerk_is_kept(self):
        text = "#!/bin/sh\n# see clerk-of-works\necho mine\nexit 0\n"
        hook = _hook(self.root, "pre-commit", text)
        self.assertEqual(self.doctor_line(), "fix")
        self.init()
        self.assertTrue(hook.read_bytes().endswith(b"# see clerk-of-works\necho mine\nexit 0\n"))
        self.assertNotEqual(self.commit_secret(), 0)
        setup.uninstall(self.root)
        self.assertEqual(hook.read_bytes(), text.encode())

    def test_uninstall_restores_the_hook_byte_for_byte(self):
        texts = ("#!/bin/sh\necho a\n", "#!/bin/sh\necho a", "#!/bin/sh\n\n\necho a\n\n\n",
                 "echo a\n", "#!/bin/sh", "#!/bin/sh\n", "",
                 "#!/bin/sh\necho \udce9\r\n\n")  # fmt: skip
        for text in texts:
            for name in setup.GIT_HOOKS:
                with self.subTest(text=text, name=name):
                    hook = self.root / ".git/hooks" / name
                    hook.parent.mkdir(exist_ok=True)
                    hook.write_bytes(text.encode("utf-8", "surrogateescape"))
                    hook.chmod(0o744)
                    before = _snapshot(hook.parent)
                    self.init()
                    self.assertNotEqual(_snapshot(hook.parent), before)
                    self.init()
                    setup.uninstall(self.root)
                    self.assertEqual(_snapshot(hook.parent), before)

    def test_hook_sh_cannot_run_is_left_unchanged(self):
        for text in (
            "#!/usr/bin/env python3\nprint(1)\n",
            "#!/usr/bin/fish\ntrue\n",
            "\x7fELF\0\n",
        ):
            with self.subTest(text):
                hook = _hook(self.root, "pre-commit", text)
                self.assertIn("Clerk is not installed there", self.init())
                self.assertEqual(hook.read_bytes(), text.encode())
                self.assertEqual(self.doctor_line(), "fix")

    @unittest.skipIf(os.name == "nt", "Windows has no executable bit")
    def test_hook_git_ignores_is_left_unchanged(self):
        hook = _hook(self.root, "pre-commit", "#!/bin/sh\necho mine\n", 0o644)
        before = _snapshot(hook.parent)["pre-commit"]
        self.assertIn("Clerk is not installed there", self.init())
        self.assertEqual(_snapshot(hook.parent)["pre-commit"], before)
        self.assertEqual(self.doctor_line(), "fix")
        hook.chmod(0o755)
        self.init()
        self.assertEqual(self.doctor_line(), "ok")
        hook.chmod(0o644)
        self.assertEqual(self.doctor_line(), "fix")

    @unittest.skipIf(os.name == "nt", "Git for Windows accepts a Windows line ending there")
    def test_first_line_with_a_windows_ending_is_not_runnable(self):
        for text in ("#!/bin/sh\r\necho a\r\n", "#!/bin/sh -e\r\necho a\r\n"):
            with self.subTest(text):
                hook = _hook(self.root, "pre-commit", text)
                self.assertIn("Clerk is not installed there", self.init())
                self.assertEqual(hook.read_bytes(), text.encode())

    def test_one_file_serving_two_hooks_is_left_unchanged(self):
        hook = _hook(self.root, "pre-commit", "#!/bin/sh\necho mine\n")
        self.link(".git/hooks/pre-push", "pre-commit")
        self.init()
        self.assertEqual(hook.read_bytes(), b"#!/bin/sh\necho mine\n")

    def test_doctor_is_not_fooled_by_text_that_never_runs(self):
        line = f"{setup.PRE_COMMIT_LINE} || exit 1\n"
        for text in (
            f"# {line}exit 0\n",
            f": <<X\n{line}X\n",
            f"exit 0\n{line}",
            f"if false; then\n{line}fi\n",
        ):
            with self.subTest(text):
                _hook(self.root, "pre-commit", "#!/bin/sh\n" + text)
                self.assertEqual(self.doctor_line(), "fix")

    def test_husky_file_gets_the_block_first_and_is_restored(self):
        text = "npm test\nexit 0\n"
        hook = _hook(self.root, "pre-commit", text, 0o644, ".husky")
        before = _snapshot(hook.parent)["pre-commit"]
        self.assertEqual(self.doctor_line(), "fix")
        self.init()
        self.assertEqual(self.doctor_line(), "ok")
        self.assertLess(hook.read_text().index(setup.PRE_COMMIT_LINE), hook.read_text().index(text))
        setup.uninstall(self.root)
        self.assertEqual(_snapshot(hook.parent), {"pre-commit": before})


class PushHookTests(_Case):
    """The refs git sends on standard input reach the clerk and the person's own hook."""

    MINE = '#!/bin/sh\nprintf "%s|" "$@" >args\ncat >mine\nexit 3\n'

    def setUp(self):
        super().setUp()
        self.origin = self.folder()
        subprocess.run(["git", "init", "-q", "--bare", str(self.origin)], check=True)
        self.repo.git("remote", "add", "origin", str(self.origin))

    def push(self, code: int = 0) -> int:
        """Push with a stand-in for the clerk that records its input and exits ``code``."""
        stand_in = f"cat >clerk-saw\nexit {code}\n"
        (self.root / LAUNCHER).write_bytes(stand_in.encode())
        command = ["git", "push", "-q", "origin", "HEAD:refs/heads/x", "HEAD:refs/heads/y"]
        return subprocess.run(command, cwd=self.root, capture_output=True).returncode

    def read(self, name: str) -> str:
        return (self.root / name).read_bytes().decode()

    def test_both_see_every_ref_and_arguments_and_exit_code_count(self):
        hook = _hook(self.root, "pre-push", self.MINE)
        self.init()
        self.assertNotEqual(self.push(), 0)
        sha = self.repo.git("rev-parse", "HEAD").strip()
        refs = "".join(f"HEAD {sha} refs/heads/{n} {'0' * 40}\n" for n in "xy")
        self.assertEqual([self.read("clerk-saw"), self.read("mine")], [refs, refs])
        self.assertEqual(self.read("args"), f"origin|{self.origin}|")
        hook.write_bytes(hook.read_bytes().replace(b"exit 3", b"exit 0"))
        self.assertEqual(self.push(), 0)
        self.assertEqual(self.push(), 0)  # nothing left to push: git sends no refs
        self.assertEqual([self.read("clerk-saw"), self.read("mine")], ["", ""])

    def test_clerk_refusing_stops_the_push_before_the_persons_hook(self):
        _hook(self.root, "pre-push", self.MINE.replace("exit 3", "exit 0"))
        self.init()
        self.assertNotEqual(self.push(code=1), 0)
        self.assertFalse((self.root / "mine").exists())

    def test_commands_added_later_to_the_clerks_own_hook_get_the_refs(self):
        self.init()
        hook = self.root / ".git/hooks/pre-push"
        hook.write_bytes(hook.read_bytes() + b"cat >mine\n")
        self.assertEqual(self.push(), 0)
        self.assertIn("refs/heads/x", self.read("mine"))
        self.init()
        self.assertTrue(hook.read_bytes().endswith(b"cat >mine\n"))


if __name__ == "__main__":
    unittest.main()
