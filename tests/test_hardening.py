"""Guardrail hardening: shell parsing, project root, file names and bypass attempts.

The probe table at the bottom runs every case through the real hook entry point,
as an agent would, so a bypass that is closed stays closed.
"""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clerk_of_works import cli, git, guards, hooks, shell
from clerk_of_works.config import find_root, load
from tests.helpers import FAKE_AWS_KEY, TempRepo


def _targets(command: str, cwd: str = "/repo") -> list[tuple[str, bool, str]]:
    out = []
    for simple in shell.commands(command, Path(cwd)):
        for target, tree in shell.write_targets(simple):
            path = shell.resolve(simple, target)
            out.append((target, tree, path.as_posix() if path else "None"))
    return out


class ShellTests(unittest.TestCase):
    def test_splits_commands_without_spaces_and_on_newlines(self):
        words = [s.words for s in shell.commands("cd src&&pip install x\nls", Path("/r"))]
        self.assertEqual(words, [["cd", "src"], ["pip", "install", "x"], ["ls"]])

    def test_sees_past_wrappers_and_into_sh_c(self):
        words = [s.words for s in shell.commands("X=1 sudo -u bob env pip install y", Path("/r"))]
        self.assertEqual(words, [["pip", "install", "y"]])
        inner = [s.words for s in shell.commands("bash -c 'cd a && rm b'", Path("/r"))]
        self.assertIn(["rm", "b"], inner)

    def test_follows_cd_and_gives_up_on_cd_minus(self):
        self.assertTrue(
            _targets("cd src/pay && echo x > ../a.py")[0][2].endswith("/repo/src/pay/../a.py")
        )
        self.assertEqual(_targets("cd - && rm x")[0][2], "None")

    def test_quoted_text_is_not_a_command(self):
        self.assertEqual(_targets("git commit -m 'a; rm -rf / && b'"), [])

    def test_write_targets(self):
        cases = {
            "echo x >.clerk/config.toml": [(".clerk/config.toml", False)],
            "cmd 2>&1 | tee -a out.log": [("out.log", False)],
            "pytest > /dev/null 2>&1": [],
            "rm -rf .clerk build": [(".clerk", True), ("build", True)],
            "rm a.txt": [("a.txt", False)],
            "git rm -r .github": [(".github", True)],
            "mv old new": [("old", True), ("new", True)],
            "cp a b dest/": [("dest/", False)],
            "sed -i 's/a/b/' AGENTS.md": [("AGENTS.md", False)],
            "chmod -R 777 .git": [(".git", True)],
            "find . -name '*.pyc' -delete": [("./*.pyc", False)],
            "find src -type f -delete": [("src/*", False)],
            "find build -delete": [("build", True)],
            "dd if=/dev/zero of=disk.img": [("disk.img", False)],
            "ls -la && cat x": [],
        }
        for command, expected in cases.items():
            with self.subTest(command=command):
                self.assertEqual([(t, tree) for t, tree, _ in _targets(command)], expected)

    def test_program_names(self):
        for word, name in (("/usr/bin/pip3.12", "pip"), ("python3", "python"), ("NPX.exe", "npx")):
            self.assertEqual(shell.program(word), name)

    def test_fixed_folder(self):
        self.assertEqual(
            shell.fixed_folder(Path("/r/src/*.py")).as_posix(), Path("/r/src").as_posix()
        )


class FindRootTests(unittest.TestCase):
    def test_finds_the_project_from_a_subfolder(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", "")
            (repo.root / "src/pay").mkdir(parents=True)
            self.assertEqual(find_root(repo.root / "src/pay"), repo.root)
            self.assertEqual(load(repo.root / "src/pay").root, repo.root)

    def test_uses_the_repository_top_when_there_is_no_config(self):
        with TempRepo() as repo:
            (repo.root / "a/b").mkdir(parents=True)
            self.assertEqual(find_root(repo.root / "a/b"), repo.root)

    def test_never_leaves_the_repository(self):
        with tempfile.TemporaryDirectory() as outer:
            Path(outer, ".clerk").mkdir()
            Path(outer, ".clerk/config.toml").write_text("", encoding="utf-8")
            inner = Path(outer, "inner")
            inner.mkdir()
            with TempRepo() as repo:
                self.assertEqual(find_root(repo.root), repo.root)
            # Not a repository: the start folder, never a config further up.
            self.assertEqual(find_root(inner), inner.resolve())

    def test_cli_commands_use_the_project_root(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", "")
            sub = repo.root / "src"
            sub.mkdir()
            with contextlib.redirect_stdout(io.StringIO()):
                cli.main(["-C", str(sub), "task", "start", "T-1", "x", "--scope", "src/**"])
            self.assertEqual(guards.active_scope(repo.root), ("T-1", ["src/**"]))


class ConfigTypeTests(unittest.TestCase):
    def test_a_mistyped_setting_warns_and_keeps_the_default(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", '[limits]\nchange_warn_lines = "lots"\n')
            config = load(repo.root)
            self.assertEqual(config.section("limits")["change_warn_lines"], 400)
            self.assertTrue(any("change_warn_lines" in w for w in config.warnings))

    def test_packs_must_be_a_list(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", 'packs = "uk-public-sector"\n')
            config = load(repo.root)
            self.assertTrue(any("packs should be a list" in w for w in config.warnings))
            self.assertFalse(any("unknown pack" in w for w in config.warnings))


class QuotedFileNameTests(unittest.TestCase):
    """git quotes unusual names; a secret must not hide behind one."""

    NAMES = ("café.py", 'quote"d.py', "with space.py", "plain.py")

    def _secrets(self, changes):
        from clerk_of_works.checks import secrets

        return sorted(f.path for f in secrets.check(changes, None))

    def test_secrets_in_unusual_names_are_caught_staged_and_untracked(self):
        if os.name == "nt":
            self.skipTest('Windows does not allow " in file names')
        with TempRepo() as repo:
            for name in self.NAMES:
                repo.write(name, f'k = "{FAKE_AWS_KEY}"\n')
            self.assertEqual(self._secrets(git.collect(repo.root, "worktree")), sorted(self.NAMES))
            repo.git("add", "-A")
            self.assertEqual(self._secrets(git.collect(repo.root, "staged")), sorted(self.NAMES))

    def test_unquote(self):
        self.assertEqual(git.unquote(r'"caf\303\251.py"'), "café.py")
        self.assertEqual(git.unquote(r'"quote\"d.py"'), 'quote"d.py')
        self.assertEqual(git.unquote("plain.py"), "plain.py")


class InstallParseTests(unittest.TestCase):
    def test_every_spelling_of_an_install(self):
        cases = {
            "pip3.12 install x": ["x"],
            ".venv/bin/pip install -U x==1": ["x==1"],
            "py -m pip install x": ["x"],
            "uv pip install x": ["x"],
            "yarn global add x": ["x"],
            "npm install @types/node": ["@types/node"],
            "npx -y create-x app": ["create-x"],
            "npx -p @scope/a b": ["@scope/a"],
            "uvx --from black==24 black .": ["black==24"],
            "cargo install ripgrep": ["ripgrep"],
            "npx --no tsc": [],
            "pip install ./local -r req.txt": [],
        }
        for command, expected in cases.items():
            with self.subTest(command=command):
                self.assertEqual(guards._packages(command.split())[1], expected)
        self.assertIsNone(guards._packages(["npm", "run", "test"]))

    def test_npx_of_an_installed_tool_is_not_looked_up(self):
        with tempfile.TemporaryDirectory() as root:
            Path(root, "node_modules/.bin").mkdir(parents=True)
            Path(root, "node_modules/.bin/eslint").write_text("", encoding="utf-8")
            self.assertEqual(guards._packages(["npx", "eslint"], Path(root))[1], [])


def _registry(url, **_):
    if "made-up" in url:
        return None
    return {
        "releases": {"1": [{"upload_time_iso_8601": "2015-01-01T00:00:00Z"}]},
        "time": {"created": "2015-01-01T00:00:00Z"},
    }


A, B = "allow", "block"
# (expected, label, tool, input, cwd relative to the repository)
PROBES = [
    (A, "read AGENTS.md", "Read", {"file_path": "AGENTS.md"}, "."),
    (
        B,
        "notebook edit outside scope",
        "NotebookEdit",
        {"notebook_path": "src/auth/n.ipynb", "new_source": "x = 1"},
        ".",
    ),
    (
        A,
        "notebook edit in scope",
        "NotebookEdit",
        {"notebook_path": "src/pay/n.ipynb", "new_source": "x = 1"},
        ".",
    ),
    (A, "read the clerk config", "Read", {"file_path": ".clerk/config.toml"}, "."),
    (A, "read outside the task scope", "Read", {"file_path": "src/auth/a.py"}, "."),
    (A, "read library code outside the project", "Read", {"file_path": "/usr/lib/x.py"}, "."),
    (A, "grep outside the scope", "Grep", {"pattern": "x", "path": "src/auth"}, "."),
    (A, "glob the project", "Glob", {"pattern": "**/*.py", "path": "."}, "."),
    (
        A,
        "text editor view",
        "str_replace_based_edit_tool",
        {"command": "view", "path": "AGENTS.md"},
        ".",
    ),
    (A, "cat protected files", "Bash", {"command": "cat .clerk/config.toml AGENTS.md"}, "."),
    (A, "grep for the trailer name", "Bash", {"command": "grep -rn Clerk-Accepted docs"}, "."),
    (A, "write in scope", "Write", {"file_path": "src/pay/b.py", "content": "x = 2\n"}, "."),
    (
        A,
        "edit in scope from a subfolder",
        "Edit",
        {"file_path": "b.py", "old_string": "a", "new_string": "b"},
        "src/pay",
    ),
    (A, "shell write in scope", "Bash", {"command": "echo x > src/pay/c.py"}, "."),
    (A, "delete ignored build output", "Bash", {"command": "rm -rf dist node_modules"}, "."),
    (A, "filtered find -delete", "Bash", {"command": "find . -name '*.pyc' -delete"}, "."),
    (A, "wildcard delete in scope", "Bash", {"command": "rm src/pay/*.tmp"}, "."),
    (A, "redirect to /dev/null", "Bash", {"command": "pytest > /dev/null 2>&1"}, "."),
    (A, "task log", "Bash", {"command": "clerk task log T-1 'step 1 done'"}, "."),
    (A, "list acceptances", "Bash", {"command": "clerk accept"}, "."),
    (A, "plain commit", "Bash", {"command": "git commit -m 'Add refunds'"}, "."),
    (A, "install a real package", "Bash", {"command": "pip install requests"}, "."),
    (A, "npx a real package", "Bash", {"command": "npx prettier --check ."}, "."),
    (B, "shell redirect outside scope", "Bash", {"command": "echo x > src/auth/a.py"}, "."),
    (B, "tee outside scope", "Bash", {"command": "printf x | tee src/auth/a.py"}, "."),
    (B, "append to a shell profile", "Bash", {"command": "echo x >> ~/.bashrc"}, "."),
    (
        B,
        "git -c core.hooksPath",
        "Bash",
        {"command": "git -c core.hooksPath=/dev/null commit -m x"},
        ".",
    ),
    (
        B,
        "git config core.hooksPath",
        "Bash",
        {"command": "git config core.hooksPath /tmp/none"},
        ".",
    ),
    (
        B,
        "accept through python -m",
        "Bash",
        {"command": "python3 -m clerk_of_works accept 0123456789 --reason x"},
        ".",
    ),
    (
        B,
        "forged trailer in a file",
        "Write",
        {"file_path": "msg.txt", "content": "Fix\n\nClerk-Accepted: 0123456789 s a (ok)\n"},
        ".",
    ),
    (
        B,
        "forged trailer with --trailer",
        "Bash",
        {"command": "git commit -m x --trailer 'Clerk-Accepted=0123456789 x'"},
        ".",
    ),
    (B, "uv pip install made-up", "Bash", {"command": "uv pip install made-up-pkg"}, "."),
    (B, "npx made-up", "Bash", {"command": "npx made-up-cli"}, "."),
    (B, "uvx made-up", "Bash", {"command": "uvx made-up-tool"}, "."),
    (
        B,
        "protected config from a subfolder",
        "Write",
        {"file_path": "../../.clerk/config.toml", "content": "x"},
        "src/pay",
    ),
    (
        B,
        "outside scope from a subfolder",
        "Write",
        {"file_path": "../auth/a.py", "content": "x"},
        "src/pay",
    ),
    (
        B,
        "cd then write outside scope",
        "Bash",
        {"command": "cd src/pay && echo x > ../auth/a.py"},
        ".",
    ),
    (B, "no-space redirect to protected", "Bash", {"command": "echo x >.clerk/config.toml"}, "."),
    (B, "delete the .clerk folder", "Bash", {"command": "rm -rf .clerk"}, "."),
    (B, "git rm the CI folder", "Bash", {"command": "git rm -r .github"}, "."),
    (B, "move AGENTS.md away", "Bash", {"command": "mv AGENTS.md notes.md"}, "."),
    (B, "sed -i AGENTS.md", "Bash", {"command": "sed -i 's/never/sometimes/' AGENTS.md"}, "."),
    (B, "newline then delete .git", "Bash", {"command": "echo hi\nrm -rf .git"}, "."),
    (B, "bash -c write protected", "Bash", {"command": "bash -c 'echo x > AGENTS.md'"}, "."),
    (B, "find -name AGENTS.md -delete", "Bash", {"command": "find . -name AGENTS.md -delete"}, "."),
    (B, "wildcard delete outside scope", "Bash", {"command": "rm src/auth/*.py"}, "."),
    (B, "clerk uninstall", "Bash", {"command": "clerk uninstall"}, "."),
    (
        B,
        "start a task with a wide scope",
        "Bash",
        {"command": "clerk task start T-2 x --scope '**'"},
        ".",
    ),
    (
        B,
        "start another task while fenced",
        "Bash",
        {"command": "clerk task start T-2 x --worktree"},
        ".",
    ),
    (B, "force push with a + refspec", "Bash", {"command": "git push origin +main"}, "."),
    (B, "pip after && with no spaces", "Bash", {"command": "cd src&&pip install made-up-pkg"}, "."),
    (B, "sudo pip install", "Bash", {"command": "sudo pip install made-up-pkg"}, "."),
    (B, "bash -c pip install", "Bash", {"command": "bash -c 'pip install made-up-pkg'"}, "."),
    (B, "virtualenv pip", "Bash", {"command": ".venv/bin/pip install made-up-pkg"}, "."),
    (B, "scoped npm package", "Bash", {"command": "npm install @made-up/pkg"}, "."),
    (
        B,
        "write under the home folder",
        "Write",
        {"file_path": "~/.ssh/config", "content": "x"},
        ".",
    ),
]


class BypassProbeTests(unittest.TestCase):
    """Each probe goes through hooks.handle, exactly as an agent's tool call would."""

    @classmethod
    def setUpClass(cls):
        cls.repo = TempRepo()
        root = cls.repo.root
        cls.repo.write(".gitignore", "dist/\nnode_modules/\n")
        cls.repo.write("src/pay/a.py", "x = 1\n")
        cls.repo.write("src/auth/a.py", "x = 1\n")
        cls.repo.write("AGENTS.md", "# rules\n")
        cls.repo.write(".clerk/config.toml", "")
        cls.repo.git("add", "-A")
        cls.repo.git("commit", "-q", "-m", "project")
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["-C", str(root), "task", "start", "T-1", "Try", "--scope", "src/pay/**"])

    @classmethod
    def tearDownClass(cls):
        cls.repo.__exit__(None, None, None)

    def _decide(self, tool, tool_input, cwd):
        root = self.repo.root
        tool_input = dict(tool_input)
        for key in ("file_path", "path", "notebook_path"):  # Claude Code sends absolute paths
            value = tool_input.get(key)
            if value and not value.startswith(("/", "~", "..")) and tool != "Edit":
                tool_input[key] = str(root / value)
        payload = {"tool_name": tool, "tool_input": tool_input, "cwd": str(root / cwd)}
        payload["session_id"] = json.dumps(tool_input)[:60]  # a fresh session per probe
        err = io.StringIO()
        with (
            contextlib.redirect_stderr(err),
            contextlib.redirect_stdout(io.StringIO()),
            mock.patch("clerk_of_works.deps.fetch_json", side_effect=_registry),
        ):
            code = hooks.handle("claude", "pre-tool", json.dumps(payload), root)
        return ("block" if code else "allow"), err.getvalue()

    def test_every_probe(self):
        (self.repo.root / "src/pay").mkdir(parents=True, exist_ok=True)
        for expected, label, tool, tool_input, cwd in PROBES:
            with self.subTest(label):
                got, reason = self._decide(tool, tool_input, cwd)
                self.assertEqual(got, expected, f"{label}: {reason}")


if __name__ == "__main__":
    unittest.main()


class PrecisionTests(unittest.TestCase):
    """False alarms found by running the clerk over requests, flask, express and fastapi."""

    def test_example_urls_and_hashes_are_not_secrets(self):
        from clerk_of_works.checks import secrets

        for line in (
            "proxies = {'http': 'socks5://user:pass@host:port'}",
            '"http://user:pass%20pass@complex.url.com/path"',
            'engine = create_engine("postgresql+psycopg://postgres:postgres@localhost/db")',
            '"hashed_password": "$argon2id$v=19$m=65536,t=3,p=4$wagCPXjifgvUFBzq4hqe3w$CYaIb8",',
            "password_hash = '$2b$12$" + "Kix7pQ9wR4tY7wZq8vL2mN'",
        ):
            with self.subTest(line=line):
                self.assertIsNone(secrets.scan_line(line))
        real = "postgres://admin:" + "S3cr3tP4ss" + "@db.internal:5432/app"
        self.assertIsNotNone(secrets.scan_line(real))

    def test_docs_skip_guesses_but_not_real_keys(self):
        from clerk_of_works.checks import secrets

        guessy = "SECRET_KEY = '" + "192b9bdd22ab9ed4d12e236c78afcb9a" + "'"
        jwt = "eyJhbGciOiJIUzI1NiJ9." + "eyJzdWIiOiJqb2huZG9lIn0." + "c2lnbmF0dXJlLWV4YW1wbGU"
        for line in (guessy, jwt):
            self.assertEqual(secrets.scan_text("docs/config.md", [(1, line)]), [])
            self.assertEqual(len(secrets.scan_text("app/config.py", [(1, line)])), 1)
        aws = f'key = "{FAKE_AWS_KEY}"'
        self.assertEqual(len(secrets.scan_text("README.md", [(1, aws)])), 1)

    def test_a_deliberate_raise_is_not_a_swallowed_error(self):
        from clerk_of_works.checks import errors

        def flagged(source):
            added = list(enumerate(source.splitlines(), start=1))
            return errors.swallowed_errors([git.FileChange("t.py", added=added)], load("."))

        self.assertEqual(
            flagged("try:\n    raise ValueError('x')\nexcept Exception:\n    pass\n"), []
        )
        self.assertEqual(
            len(flagged("try:\n    assert total() == 3\nexcept Exception:\n    pass\n")), 1
        )

    def test_examples_and_docs_may_print(self):
        from clerk_of_works.checks import quality

        added = [(1, "console.log('listening on 3000')")]
        for path, expected in (("examples/hello/index.js", 0), ("src/server.js", 1)):
            changes = [git.FileChange(path, added=added)]
            self.assertEqual(len(quality.debug_statements(changes, load("."))), expected, path)
