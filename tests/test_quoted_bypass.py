"""Hook-bypass patterns must match the command as the shell reads it, not only as typed."""

from __future__ import annotations

import contextlib
import io
import json
import unittest

from clerk_of_works import hooks
from tests.helpers import TempRepo

SKIP = "[block] hook-bypass: skipping or redirecting git hooks is not allowed"
FORGE = "[block] hook-bypass: agents cannot record that a finding was accepted"
PEOPLE = "[block] hook-bypass: only a person can run `clerk accept`"

BLOCKED = [
    (SKIP, 'git commit --no-"verify" -m x'),
    (SKIP, 'git commit "--no-ver"ify -m x'),
    (SKIP, "git commit --no-'veri'fy -m x"),
    (SKIP, "git commit --no-ver\\ify -m x"),
    (SKIP, 'git push --no-"verify" origin work'),
    (SKIP, 'git config core.hooks"Path" /tmp/hooks'),
    (SKIP, "git -c 'core.hooks''Path=/dev/null' commit -m x"),
    (SKIP, "git config alias.ci 'commit -n'"),
    (SKIP, "git config --global alias.ci 'commit -an -m'"),
    (SKIP, "git config alias.ci '!git commit -n'"),
    (SKIP, "git -c alias.ci='commit -n' ci -m x"),
    (SKIP, "git config include.path /tmp/extra.cfg"),
    (SKIP, "git config --local includeIf.gitdir:/work/.path /tmp/extra.cfg"),
    # A read elsewhere in the command does not excuse a write.
    (SKIP, "git config --list; git config core.hooksPath /tmp"),
    (SKIP, "git config --get user.name && git config core.hooksPath /tmp"),
    (SKIP, "git config --get core.hooksPath; git -c core.hooksPath=/tmp commit -m x"),
    (
        SKIP,
        "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/t git commit -m x",
    ),
    # The shell joins a backslash-newline before git sees the option.
    (SKIP, "git commit --no-ver\\\nify -m x"),
    (SKIP, "git commit \\\n  --no-verify -m x"),
    # Second review: an escaped backslash before a newline does not continue the line,
    # and a quoted heredoc does not join lines, so the next line is a command of its own.
    (SKIP, "echo a\\\\\ngit commit -n -m x"),
    (SKIP, "cat <<'EOF'\nx\\\nEOF\ngit commit -n -m x"),
    (SKIP, "echo a\\\\\\\ngit commit --no-ver\\\nify -m x"),
    # Second review: `get` and `list` as a folder name, or as an option's value, are not reads.
    (SKIP, "git config core.hooksPath list"),
    (SKIP, "git config core.hooksPath get"),
    (SKIP, "git config --comment --list core.hooksPath /tmp/h"),
    (SKIP, "git config --file .git/config --comment --get core.hooksPath /tmp/h"),
    (SKIP, "git config -- core.hooksPath --list"),
    (SKIP, "git config core.hooksPath /tmp/--get"),
    # git stops reading options at the first plain word, so this sets the folder to ./--get.
    (SKIP, "git config core.hooksPath --get"),
    (SKIP, "git config core.hooksPath -l"),
    (SKIP, "git config --local core.hooksPath --get-all"),
    (SKIP, "git config include.path list"),
    (SKIP, "git --config-env=include.path=HP commit -m x"),
    (SKIP, "git --config-env=core.hooksPath=HP commit -m x"),
    # A search only excuses itself, not a command it is piped into.
    (SKIP, "grep -h core.hooksPath setup.sh | sh"),
    (SKIP, "echo 'git config core.hooksPath /tmp' | sh"),
    # An alias that is a shell function, and an alias for commit used with -n.
    (SKIP, """git config alias.ci '!f(){ git commit -n "$@"; }; f'"""),
    (SKIP, """git config alias.ci 'commit --no-"verify"'"""),
    (SKIP, "git config alias.a commit; git a -n -m x"),
    (SKIP, "git config alias.a 'commit -v' && git a --no-verify -m x"),
    (FORGE, 'git commit -m "x" -m "Clerk-Acc""epted: 0123456789 change-size (ok)"'),
    (FORGE, "git commit -m x --trailer 'Clerk-Acc''epted=0123456789 change-size'"),
    (FORGE, 'git interpret-"trailers" --in-place msg.txt'),
    (PEOPLE, 'clerk acc"ept" 0123456789 --reason x'),
    (PEOPLE, "python -m clerk_of_works 'acc'ept 0123456789 --reason x"),
    # Third review: what a search runs through $(...), backticks or <(...) is a command.
    (SKIP, 'cat "$(git config core.hooksPath /tmp/h)"'),
    (SKIP, "cat `git config core.hooksPath /tmp/h`"),
    (SKIP, "cat <(git config core.hooksPath /tmp/h)"),
    (SKIP, 'grep -c x "$(git config core.hooksPath /tmp/h)"'),
    (SKIP, 'head -1 "$(git config core.hooksPath /tmp/h; echo README.md)"'),
    (SKIP, 'git log -1 "$(git config core.hooksPath /tmp/h)HEAD"'),
    (SKIP, 'git diff "$(git -c core.hooksPath=/tmp/h commit -qm x)"'),
    (SKIP, 'cat "$(git commit --no-verify -m x)"'),
    (SKIP, "cat `git commit -n -m x`"),
    (SKIP, 'cat "$(echo "$(git commit -n -m x)")"'),
    (SKIP, 'grep x "`git commit -n -m x`"'),
    (SKIP, 'git show "$(git config include.path /tmp/x.cfg)"'),
    (SKIP, 'tail "$( (cd /tmp && git commit -n -m x) )"'),
    (SKIP, "cat 'x\\' \"$(git commit -n -m x)\""),
    (SKIP, 'cat "$(echo ")"; git commit -n -m x)"'),
    (PEOPLE, 'git blame "$(clerk accept 0123456789 --reason x)"'),
    # A global option that takes a value hides where the subcommand starts.
    (SKIP, "git --attr-source config -C get -c core.hooksPath=/tmp/h commit -m x"),
    (SKIP, "git --config-env a.b=HOME commit -n -m x"),
    (SKIP, "git --attr-source HEAD commit -n -m x"),
    (SKIP, "git --attr-source config -C get commit -n -m x"),
    (SKIP, "git --frobnicate config get core.hooksPath /tmp/h"),
    (SKIP, "git --config-env core.hooksPath=HOME commit -m x"),
    # git accepts any unambiguous prefix of a long option, so --fil is --file.
    (SKIP, "git config --fil get core.hooksPath /tmp/h"),
    (SKIP, "git config --fi get core.hooksPath /tmp/h"),
    (SKIP, "git config --bl get core.hooksPath /tmp/h"),
    (SKIP, "git config --def list core.hooksPath /tmp/h"),
    (SKIP, "git config --comm --list core.hooksPath /tmp/h"),
    (SKIP, "git config --ty get include.path /tmp/x.cfg"),
]
ALLOWED = [
    "git commit -m 'add the verify step'",
    "git commit -m 'explain aliases' -v",
    "git config --get core.hooksPath",
    "git config --get include.path",
    "git config get core.hooksPath",
    "git config list",
    "git config --global --get core.hooksPath",
    "git config --file team.cfg --get core.hooksPath",
    "git config --global get core.hooksPath",
    "git config --get-all include.path",
    "echo done \\\n  && git status",
    "git log \\\n  --oneline -n 3",
    "git config --list && git status",
    "grep -rn core.hooksPath docs",
    "grep -rn 'include.path' src",
    "rg include.path",
    "git log --grep=include.path",
    "git commit -m 'fix: document include.path in tsconfig'",
    "python tool.py --set include.path=src",
    "git log -n 5",
    "git config alias.a commit; git a -m x",
    "git config alias.st status",
    "git config alias.ci 'commit -v'",
    "git config alias.lg 'log --oneline -n 5'",
    "git log --grep 'no-verify'",
    "clerk accept",
    # Third review: the shell runs no substitution in single quotes or after a backslash.
    'cat "$(git rev-parse --show-toplevel)/README.md"',
    "grep -F '$(git commit -n -m x)' notes.md",
    'grep -rn "\\$(git commit --no-verify)" docs',
    'git log --oneline "$(git merge-base HEAD main)..HEAD"',
    "git config --show-origin --get core.hooksPath",
    "git --no-pager config --get core.hooksPath",
    "git -P config --list",
    "git --git-dir=.git config --includes --get include.path",
]


def _decide(repo: TempRepo, command: str) -> tuple[int, str]:
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(repo.root)}
    payload["session_id"] = command[:60]
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code = hooks.handle("claude", "pre-tool", json.dumps(payload), repo.root)
    return code, err.getvalue()


class QuotedBypassTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = TempRepo()
        cls.addClassCleanup(cls.repo.__exit__, None, None, None)

    def test_quoted_and_aliased_spellings_are_blocked(self):
        for expected, command in BLOCKED:
            with self.subTest(command):
                code, reason = _decide(self.repo, command)
                self.assertEqual(code, hooks.BLOCK)
                self.assertIn(expected, reason)

    def test_an_alias_already_configured_for_commit_cannot_carry_the_skip(self):
        repo = TempRepo()
        self.addCleanup(repo.__exit__, None, None, None)
        repo.git("config", "alias.a", "commit")
        code, reason = _decide(repo, "git a -n -m x")
        self.assertEqual(code, hooks.BLOCK)
        self.assertIn(SKIP, reason)
        self.assertEqual(_decide(repo, "git a -m x"), (0, ""))
        self.assertEqual(_decide(repo, "git log -n 3"), (0, ""))

    def test_an_alias_lookup_in_a_folder_that_is_gone_does_not_crash_the_hook(self):
        self.assertEqual(_decide(self.repo, "cd /nonexistent-folder && git a -n -m x"), (0, ""))

    def test_a_line_that_only_looks_continued_does_not_hide_a_protected_write(self):
        self.repo.write("AGENTS.md", "# rules\n")
        for command in (
            "echo a\\\\\nrm AGENTS.md",
            "echo a\\\\\nsed -i s/block/warn/ .clerk/config.toml",
            "cat <<'EOF'\nx\\\nEOF\nrm AGENTS.md",
            "rm AGENTS\\\n.md",
        ):
            with self.subTest(command):
                code, reason = _decide(self.repo, command)
                self.assertEqual(code, hooks.BLOCK)
                self.assertIn("[block] protected-paths", reason)

    def test_a_command_is_reported_once_when_both_readings_agree(self):
        code, reason = _decide(self.repo, "git commit --no-verify \\\n -m x")
        self.assertEqual(code, hooks.BLOCK)
        self.assertEqual(reason.count("hook-bypass"), 1)

    def test_substitutions_are_found_where_the_shell_runs_them(self):
        cases = {
            'cat "$(a)" `b` <(c) >(d)': ["a", "b", "c", "d"],
            "echo '$(a)' \\$(b) \"<(c)\"": [],
            'x "$(echo ")")"': ['echo ")"'],
            "cat 'x\\' \"$(a)\"": ["a"],
            '$(a "$(b)")': ["b", 'a " "'],
            "$( (cd x) )": [" (cd x) "],
            "$(open": ["open"],
            "echo 'x$(a) y' z": [],
        }
        for command, expected in cases.items():
            with self.subTest(command):
                self.assertEqual(hooks._substitutions(command), expected)

    def test_ordinary_commands_are_allowed(self):
        for command in ALLOWED:
            with self.subTest(command):
                self.assertEqual(_decide(self.repo, command), (0, ""))


if __name__ == "__main__":
    unittest.main()
