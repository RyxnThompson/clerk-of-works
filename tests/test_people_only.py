"""Commands that are for people (#327): `clerk` refuses them in an agent's shell, and the
agent hook refuses them before they run, by what runs and not by what the text mentions."""

import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from clerk_of_works import accept, cli, guards, hooks, people, shell, trailers
from tests.helpers import TempRepo
from tests.test_cli_commands import _run

ID = "0123456789"
LINE = f"{accept.TRAILER}: {ID} change-size (ok)"
FORGED = (
    "[block] hook-bypass: agents cannot record that a finding was accepted"
    " | fix: fix the finding, or ask a person to run `clerk accept`\n"
)
ACCEPT = (
    "[block] hook-bypass: only a person can run `clerk accept`"
    " | fix: fix the finding, or ask the user\n"
)
UNINSTALL = ACCEPT.replace("clerk accept", "clerk uninstall")
APPROVE = (
    "[block] shared-core: agents cannot approve their own edits to shared files"
    " | fix: ask a person to run `clerk approve` if the change is needed\n"
)
SCOPE = (
    "[block] scope-fence: only a person can set what a task may change"
    " | fix: ask the user to start the task or change its scope\n"
)
FENCED = SCOPE.replace(
    "only a person can set what a task may change", "a person limited task T-1 to src/**"
)

# The arguments, and the command the refusal names.
REFUSED = [
    (["accept", ID], "accept"),
    (["accept", ID, "--reason", "x"], "accept"),
    (["accept", "--reason=x", ID], "accept"),
    (["approve", "db/schema.sql"], "approve"),
    (["approve", "--revoke", "db/schema.sql"], "approve"),
    (["approve", "db/schema.sql", "--revoke"], "approve"),
    (["uninstall"], "uninstall"),
    (["task", "scope", "T-1"], "task scope"),
    (["task", "scope", "T-1", "**"], "task scope"),
    (["task", "start", "T-1", "Try", "--scope", "**"], "task start --scope"),
    (["task", "start", "--scope=**", "T-1", "Try"], "task start --scope"),
    (["task", "start", "T-1", "Try", "--sco", "**"], "task start --scope"),
]
ALLOWED = [
    ["accept"],
    ["accept", "--reason", "x"],
    ["approve"],
    ["approve", "--revoke"],
    ["task", "status"],
    ["task", "start", "T-2", "Try"],
    ["task", "log", "T-1", "a person must run clerk accept"],
]


@contextlib.contextmanager
def _shell(**variables: str):
    """An environment with ``variables`` and no other marker."""
    kept = {k: v for k, v in os.environ.items() if k not in people.MARKERS}
    with mock.patch.dict(os.environ, kept | variables, clear=True):
        yield


def _files(root: Path) -> dict[str, bytes]:
    inside = (p for p in root.rglob("*") if p.is_file() and ".git" not in p.parts)
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in inside}


def _line(command: str, name: str) -> str:
    return (
        f"clerk: only a person can run `clerk {command}`, and {name} is set, so this is an"
        " agent's shell. A person runs it from a new terminal.\n"
    )


def _fence(repo: TempRepo) -> None:
    guards.set_scope(repo.root, "T-1", ["src/**"])


class CommandTests(unittest.TestCase):
    def test_each_form_is_refused_before_anything_is_done(self):
        for argv, name in REFUSED:
            with self.subTest(argv), TempRepo() as repo, _shell(GEMINI_CLI="1"):
                before = _files(repo.root)
                self.assertEqual(_run(repo, *argv), (2, "", _line(name, "GEMINI_CLI")))
                self.assertEqual(_files(repo.root), before)

    def test_listing_help_and_other_commands_still_work(self):
        for argv in ALLOWED:
            with self.subTest(argv), TempRepo() as repo:
                repo.write(".clerk/state/T-1/progress.md", "# T-1\n")
                with _shell():
                    person = _run(repo, *argv)
                with TempRepo() as again, _shell(GEMINI_CLI="1"):
                    again.write(".clerk/state/T-1/progress.md", "# T-1\n")
                    self.assertEqual(_run(again, *argv), person)
                self.assertEqual(person[0], 0, person)
        for argv, _ in REFUSED:
            with self.subTest([*argv, "--help"]), _shell(GEMINI_CLI="1"):
                out = io.StringIO()
                with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
                    cli.main([*argv, "--help"])
                self.assertEqual(stop.exception.code, 0)
                self.assertIn("usage: clerk", out.getvalue())

    def test_a_task_is_not_started_over_a_persons_scope(self):
        start = ("task", "start", "T-2", "Next")
        with TempRepo() as repo:
            _fence(repo)
            for more in ((), ("--worktree",)):
                with self.subTest(more), _shell(GEMINI_CLI="1"):
                    refused = (2, "", _line("task start", "GEMINI_CLI"))
                    self.assertEqual(_run(repo, *start, *more), refused)
            self.assertEqual(guards.active_scope(repo.root), ("T-1", ["src/**"]))
            with _shell():
                self.assertEqual(_run(repo, *start)[0], 0)
            self.assertEqual(guards.active_scope(repo.root), ("T-2", []))

    def test_every_marker_counts_and_an_empty_one_does_not(self):
        self.assertEqual(
            people.MARKERS,
            (
                "CLAUDE_CODE_CHILD_SESSION",
                "CURSOR_AGENT",
                "GEMINI_CLI",
                "CODEX_THREAD_ID",
                "CODEX_SANDBOX",
                "COPILOT_CLI",
                "COPILOT_AGENT_SESSION_ID",
                "VSCODE_AGENT",
                "AGENT_CONTEXT_OUT",
            ),
        )
        with TempRepo() as repo:
            for name in people.MARKERS:
                with self.subTest(name):
                    with _shell(**{name: "x"}):
                        refused = _run(repo, "approve", "a.sql")
                        self.assertEqual(refused, (2, "", _line("approve", name)))
                    with _shell(**{name: ""}):
                        self.assertEqual(_run(repo, "approve", "a.sql")[0], 0)

    def test_variables_a_persons_terminal_can_have_refuse_nothing(self):
        for name in ("CLAUDECODE", "CURSOR_TRACE_ID", "AI_AGENT"):
            with self.subTest(name), TempRepo() as repo, _shell(**{name: "1"}):
                self.assertEqual(_run(repo, "approve", "a.sql")[0], 0)

    def test_a_person_working_beside_an_agent_can_do_everything(self):
        with TempRepo() as repo, _shell():
            repo.write("app/pay.py", "def pay(amount):\n    print(amount)\n    return amount\n")
            repo.git("add", "-A")
            trailers.record_activity(repo.root, "claude", "s1")  # an agent, active here now
            found = json.loads(_run(repo, "check", "--format", "json")[1])["findings"]
            ident = next(f["fingerprint"] for f in found if f["rule"] == "debug-statements")
            for argv in (
                ["accept", ident, "--reason", "prints the receipt"],
                ["approve", "a.sql"],
                ["approve", "a.sql", "--revoke"],
                ["task", "start", "T-1", "Try", "--scope", "app/**"],
                ["task", "scope", "T-1", "app/**", "tests/**"],
                ["task", "start", "T-2", "Next"],
            ):
                code, out, err = _run(repo, *argv)
                self.assertEqual((code, err), (0, ""), (argv, out))
            self.assertEqual([e["id"] for e in accept.pending(repo.root)], [ident])
            self.assertEqual(_run(repo, "uninstall")[0], 0)

    @unittest.skipIf(os.name == "nt", "needs a POSIX shell")
    def test_indirect_ways_to_run_it_that_the_hook_does_not_see_are_refused(self):
        """These were probes of the hook, in test_hardening."""
        with TempRepo() as repo:
            env = os.environ | {"GEMINI_CLI": "1", "PY": sys.executable}
            env["PYTHONPATH"] = str(Path(cli.__file__).parents[1])
            for command in (
                f'echo {ID} | xargs "$PY" -m clerk_of_works accept --reason=ok',
                f'$(printf %s "$PY") -m clerk_of_works accept {ID} --reason x',
            ):
                done = subprocess.run(
                    ["sh", "-c", command], cwd=repo.root, env=env, capture_output=True, text=True
                )
                self.assertNotEqual(done.returncode, 0, command)
                self.assertEqual((done.stdout, done.stderr), ("", _line("accept", "GEMINI_CLI")))


def _hook(repo: TempRepo, command: str, tool_input: dict | None = None) -> str:
    """What the hook answers an agent about to run ``command``: "" when it lets it run."""
    payload = {
        "tool_name": "Write" if tool_input else "Bash",
        "tool_input": tool_input or {"command": command},
        "cwd": str(repo.root),
        "session_id": str(abs(hash(command))),
    }
    code, out, err = _run(repo, "hook", "pre-tool", "--agent", "claude", stdin=json.dumps(payload))
    assert (code, out) in ((hooks.BLOCK, ""), (0, "")), (code, out)
    assert bool(code) == bool(err), err
    return err


class HookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = cls.enterClassContext(TempRepo())

    def assert_answers(self, answer: str, *commands: str) -> None:
        for command in commands:
            with self.subTest(command):
                self.assertEqual(_hook(self.repo, command), answer)

    def test_each_refused_form_is_blocked(self):
        reasons = {"accept": ACCEPT, "approve": APPROVE, "uninstall": UNINSTALL}
        for argv, name in REFUSED:
            command = " ".join(["clerk", *(f"'{a}'" if "*" in a else a for a in argv)])
            self.assert_answers(reasons.get(name, SCOPE), command)

    def test_each_allowed_form_runs(self):
        for argv in ALLOWED:
            self.assert_answers("", " ".join(["clerk", *(f"'{a}'" for a in argv)]))
        for argv, _ in REFUSED:
            self.assert_answers("", " ".join(["clerk", *(f"'{a}'" for a in argv), "--help"]))

    def test_what_the_hook_sees_through(self):
        self.assert_answers(
            UNINSTALL,
            "uv run clerk uninstall",
            "uvx clerk uninstall",
            "poetry run clerk uninstall",
            "mise exec -- clerk uninstall",
            "mise x -- clerk uninstall",
            "uv run python -m clerk_of_works uninstall",
            "mise x -- uv run clerk uninstall",
            "if clerk uninstall; then echo done; fi",
            "clerk -C . uninstall",
            "clerk -C. uninstall",
            ".venv/bin/clerk uninstall",
            "clerk.exe uninstall",
            "python3.12 -I -m clerk_of_works uninstall",
            "py -m clerk_of_works uninstall",
            "bash -c 'clerk uninstall'",
            "cd src && clerk uninstall",
            "clerk uninstall # tidy up",
            "clerk uninstall 2>&1 | tail -3",
            "cl''erk uninst''all",
            "cat <<< notes\nclerk uninstall",
            "ls\n\nclerk uninstall",
            "ls &&\n  clerk uninstall",
            "(ls);\nclerk uninstall",
            "(ls); clerk uninstall",
            "while ! clerk uninstall; do sleep 1; done",
            "if ls; then ls; elif clerk uninstall; then ls; fi",
            "# Don't stop here\nclerk uninstall # it's fine",
            "echo ${HOME} && clerk uninstall",
            "echo a#b && clerk uninstall",
        )

    def test_a_command_is_read_as_the_shell_reads_it(self):
        self.assert_answers(
            ACCEPT, f"clerk ac''cept {ID}", f"clerk accept {ID} --reason '#1 is ok'"
        )
        self.assert_answers(ACCEPT, "clerk accept ${ID:-x} --reason 'not a secret' # it's fine")
        self.assert_answers(
            SCOPE,
            "clerk task start T-1 x --sco '**'",
            "clerk task start T-1 '#12 fix' --scope '**'",
            "clerk task start T-1 x \\\n  --scope '**'",
        )

    def test_python_counts_only_when_it_runs_the_clerk(self):
        self.assert_answers(
            "",
            "python -m unittest clerk_of_works uninstall",
            "python tool.py -m clerk_of_works uninstall",
            "python -m",
            "python clerk_of_works uninstall",
        )

    def test_starting_a_task_over_a_persons_scope_is_blocked(self):
        with TempRepo() as repo, TempRepo() as other:
            _fence(repo)
            start = "clerk task start T-2 Next"
            self.assertEqual(_hook(repo, start), FENCED)
            self.assertEqual(_hook(repo, f"{start} --worktree"), FENCED)
            # As the command does, by the project it is run in.
            elsewhere = other.root.as_posix()
            self.assertEqual(_hook(repo, f"cd '{elsewhere}' && {start}"), "")
            self.assertEqual(_hook(other, start), "")
            there = f"clerk -C '{repo.root.as_posix()}' task start T-2 Next"
            self.assertEqual(_hook(other, there), FENCED)

    def test_commands_that_only_mention_these_things_run(self):
        self.assert_answers(
            "",
            "cat src/clerk_of_works/accept.py",
            "sed -n 1,40p src/clerk_of_works/accept.py",
            f"cat > notes.md <<'EOF'\nA person can run:\nclerk accept {ID}\n{LINE}\nEOF",
            "clerk accept --help",
            f"echo '{LINE}'",
            f"cat > notes.md <<\\EOF\nclerk accept {ID}\nclerk uninstall\nEOF",
            "git commit -m 'Say when to run clerk accept <id>'",
            f"git commit -m 'Explain the label\n\nIt reads {LINE}'",
            f'git commit -m "$(cat <<\'EOF\'\nExplain "clerk"\n\nclerk accept {ID}\nEOF\n)"',
            f"git log --grep='{LINE}'",
            f"git commit -F - <<'EOF'\nFix\n\n{LINE}\nEOF",
            "git -c trailer.ca.key=Reviewed-By commit -m x --trailer 'ca: me'",
            f"git -c trailer.ca.key={accept.TRAILER} log",
            "git interpret-trailers --help",
            f"git commit -- -m '{LINE}'",
            "clerk accept # list them",
            "# It's for people\ngit commit -m 'Say (clerk uninstall) is for people'",
            "grep -rn 'clerk task start' docs --include '*.md' | grep -e --scope",
        )

    def test_an_acceptance_typed_in_a_commit_or_a_merge_is_blocked(self):
        for sub in ("commit", "merge topic"):
            self.assert_answers(
                FORGED,
                f"git {sub} -m 'Fix\n\n{LINE}'",
                f"git {sub} -m Fix -m '{LINE}'",
                f"git {sub} -m'{LINE}'",
                f"git {sub} --message '{LINE}'",
                f"git {sub} --message='{LINE}'",
                f"git {sub} --mess '{LINE}'",
                f"git {sub} -m x --trailer '{LINE}'",
                f"git {sub} -m x --trailer='{accept.TRAILER}={ID} x'",
                f"git {sub} -m x \\\n  --trailer '{LINE.lower()}'",
                f"git -C . -c trailer.ca.key={accept.TRAILER} {sub} -m x --trailer 'ca: {ID}'",
            )
        self.assert_answers(
            FORGED,
            f"git commit -am '{LINE}'",
            f"git add -A && uv run git commit -m '{LINE}'",
            f"if git commit -m '{LINE}'; then git push; fi",
        )

    def test_a_heredoc_inside_the_message_is_part_of_it(self):
        self.assert_answers(
            FORGED,
            f"git commit -m \"$(cat <<'EOF'\nFix\n\n{LINE}\nEOF\n)\"",
            f'git commit -m "$(cat <<EOF\nFix\n\n{LINE}\nEOF\n)"',
            f'git commit -m "$(cat <<-\\EOF\n\tFix\n\n\t{LINE}\n\tEOF\n)"',
            f'git commit --message="$(cat <<\'EOF\'\nDon\'t say "no way" \\o/\n\n{LINE}\nEOF\n)"',
            f"# Don't\ngit commit -m \"$(cat <<'EOF'\nFix\n\n{LINE}\nEOF\n)\" # it's done",
            f"git add a.py &&\ngit commit -m \"$(cat <<'EOF'\nFix\n{LINE}\nEOF\n)\" && git push",
        )

    def test_an_acceptance_written_to_a_file_is_not_searched_for(self):
        """Said in the docs: nothing stops this one before the commit."""
        path = str(self.repo.root / "msg.txt")
        text = {"file_path": path, "content": f"Fix\n\n{LINE}\n"}
        self.assertEqual(_hook(self.repo, "write", text), "")

    def test_the_local_list_is_still_protected(self):
        path = str(self.repo.root / accept.LOCAL)
        said = _hook(self.repo, "write list", {"file_path": path, "content": "[]"})
        self.assertIn("[block] protected-paths:", said)


class HeredocTests(unittest.TestCase):
    def test_only_a_body_inside_double_quotes_is_kept_and_only_when_asked(self):
        quoted = 'a "$(cat <<EOF\nsay "hi" \\n\nEOF\n)" b'
        plain = "a <<'EOF'\nbody\nEOF\nb"
        single = "a 'x <<EOF\nbody\nEOF\n' b"
        self.assertEqual(shell.strip_heredocs(quoted), 'a "$(cat <<EOF\n)" b')
        kept = shell.commands(quoted, Path(), closely=True)
        self.assertEqual([s.words for s in kept], [["a", '$(cat <<EOF\nsay "hi" \\n\n)', "b"]])
        self.assertEqual(shell.strip_heredocs(plain, closely=True), "a <<'EOF' \nb ")
        self.assertEqual(shell.strip_heredocs(single, closely=True), "a 'x <<EOF\n' b ")

    def test_the_other_guards_read_a_quoted_run_of_separators_as_before(self):
        """Read as separators, these hid the protected file that follows from its guard."""
        with TempRepo() as repo:
            for command in ("sed -i -e '}}' AGENTS.md", "git checkout -- '))' AGENTS.md"):
                self.assertIn("[block] protected-paths:", _hook(repo, command))
            for command in ("grep -n '})' a.js AGENTS.md", "ls\n\n# See AGENTS.md\ngit diff"):
                self.assertEqual(_hook(repo, command), "")

    def test_a_here_string_starts_no_heredoc(self):
        self.assertEqual(shell.strip_heredocs("cat <<< x\nls"), "cat <<< x\nls")


if __name__ == "__main__":
    unittest.main()
