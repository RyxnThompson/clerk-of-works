import contextlib
import io
import json
import os
import sys
import time
import unittest
from unittest import mock

from clerk_of_works import cli, hooks, setup, trailers
from clerk_of_works.config import load
from tests.helpers import TempRepo

CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith(("CLERK_", "CLAUDECODE"))}


def _message(repo: TempRepo, text: str = "Add thing\n") -> str:
    return str(repo.write(".git/COMMIT_EDITMSG_TEST", text))


def _body(path: str) -> str:
    with open(path, encoding="utf-8") as handle:
        return handle.read()


ANTHROPIC = "noreply@anthropic.com"


def _hook(repo: TempRepo, session: str, model: object = None) -> None:
    """An agent hook event from one session, with the model it reports, if any."""
    payload: dict = {"session_id": session, "tool_name": "Read", "tool_input": {"path": "a"}}
    if model is not None:
        payload["model"] = model
    with contextlib.redirect_stdout(io.StringIO()):  # the hook's advice is not under test
        hooks.handle("claude", "post-tool", json.dumps(payload), repo.root)


@mock.patch.dict(os.environ, CLEAN_ENV, clear=True)
class TrailerTests(unittest.TestCase):
    def test_labels_commit_after_recent_agent_activity(self):
        with TempRepo() as repo:
            trailers.record_activity(repo.root, "claude")
            path = _message(repo)
            self.assertEqual(trailers.add(repo.root, load(repo.root), path), "Claude Code")
            body = _body(path)
            self.assertIn("AI-Assisted-By: Claude Code", body)
            self.assertIn("Accountable-Human: Test <test@example.com>", body)

    def test_human_only_commit_is_not_labelled(self):
        with TempRepo() as repo:
            path = _message(repo)
            self.assertEqual(trailers.add(repo.root, load(repo.root), path), "")
            self.assertEqual(_body(path), "Add thing\n")

    def test_old_activity_does_not_count(self):
        with TempRepo() as repo:
            stale = {"agent": "copilot", "time": time.time() - 31 * 60}
            repo.write(str(trailers.ACTIVITY), json.dumps(stale))
            self.assertEqual(trailers.add(repo.root, load(repo.root), _message(repo)), "")

    def test_includes_model_and_never_duplicates(self):
        with TempRepo() as repo, mock.patch.dict(os.environ, {"CLERK_MODEL": "m-1"}):
            trailers.record_activity(repo.root, "copilot")
            path = _message(repo)
            trailers.add(repo.root, load(repo.root), path)
            trailers.add(repo.root, load(repo.root), path)  # e.g. git commit --amend
            body = _body(path)
            self.assertIn("AI-Assisted-By: GitHub Copilot (m-1)", body)
            self.assertEqual(body.count("AI-Assisted-By"), 1)

    def test_model_named_in_message_beats_clerk_model_and_notes_it(self):
        env = {"CLERK_MODEL": "claude-opus-5-5"}
        with TempRepo() as repo, mock.patch.dict(os.environ, env):
            trailers.record_activity(repo.root, "claude")
            path = _message(repo, f"Add thing\n\nCo-Authored-By: Claude Fable 5.2 <{ANTHROPIC}>\n")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                cli.main(["-C", str(repo.root), "trailers", path])
            self.assertIn("AI-Assisted-By: Claude Code (Claude Fable 5.2)\n", _body(path))
            self.assertEqual(
                err.getvalue(),
                "clerk: CLERK_MODEL says claude-opus-5-5 but the commit message names "
                "Claude Fable 5.2, so AI-Assisted-By records the message's; CLERK_MODEL is set "
                "per environment, not session.\n",
            )

    def test_model_named_in_message_is_used_without_clerk_model(self):
        with TempRepo() as repo:
            trailers.record_activity(repo.root, "claude")
            # Windows line endings, a Latin-1 byte and a NUL must not hide the line.
            raw = f"Caf\xe9\r\n\r\nCo-Authored-By: Claude Fable 5.2 <{ANTHROPIC}>\r\n\0"
            path = repo.root / ".git" / "COMMIT_EDITMSG_TEST"
            path.write_bytes(raw.encode("latin-1"))
            trailers.add(repo.root, load(repo.root), str(path))
            self.assertIn(b"AI-Assisted-By: Claude Code (Claude Fable 5.2)\n", path.read_bytes())

    def test_amend_keeps_existing_label_and_prints_no_note(self):
        # Passes before the fix too: an amend keeps the label it has, so no note claims otherwise.
        coauthor = f"Co-Authored-By: Claude Fable 5.2 <{ANTHROPIC}>"
        text = f"Add thing\n\n{coauthor}\nAI-Assisted-By: Kiro\n"
        with TempRepo() as repo, mock.patch.dict(os.environ, {"CLERK_MODEL": "claude-opus-5-5"}):
            trailers.record_activity(repo.root, "claude")
            path = _message(repo, text)
            notes: list[str] = []
            trailers.add(repo.root, load(repo.root), path, "commit", notes)
            self.assertEqual(notes, [])
            self.assertEqual(_body(path).count("AI-Assisted-By"), 1)

    def test_clerk_model_that_agrees_with_message_keeps_its_exact_id(self):
        # Passes before the fix too: it guards the exact id against the new rule.
        with TempRepo() as repo, mock.patch.dict(os.environ, {"CLERK_MODEL": "claude-fable-5-2"}):
            trailers.record_activity(repo.root, "claude")
            path = _message(repo, f"Add thing\n\nCo-Authored-By: Claude Fable 5.2 <{ANTHROPIC}>\n")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                cli.main(["-C", str(repo.root), "trailers", path])
            self.assertIn("AI-Assisted-By: Claude Code (claude-fable-5-2)\n", _body(path))
            self.assertEqual(err.getvalue(), "")

    def test_message_model_with_context_window_is_read(self):
        line = f"Co-Authored-By: Claude Opus 5.5 (1M context) <{ANTHROPIC}>"
        with TempRepo() as repo, mock.patch.dict(os.environ, {"CLERK_MODEL": "claude-fable-5-2"}):
            trailers.record_activity(repo.root, "claude")
            path = _message(repo, f"Add thing\n\n{line}\n")
            trailers.add(repo.root, load(repo.root), path)
            expected = "AI-Assisted-By: Claude Code (Claude Opus 5.5 (1M context))\n"
            self.assertIn(expected, _body(path))

    def test_spellings_of_one_model_agree(self):
        cases = [
            ("claude-opus-5-5-20261101", "Claude Opus 5.5"),
            ("claude-opus-5-5[1m]", "Claude Opus 5.5 (1M context)"),
        ]
        for env, named in cases:
            with self.subTest(env=env):
                self.assertEqual(trailers.choose_model("", [named], env), (env, ""))
        model, note = trailers.choose_model("", ["Claude Opus 5"], "claude-opus-5-5")
        self.assertEqual(model, "Claude Opus 5")
        self.assertNotEqual(note, "")

    def test_no_note_without_clerk_model_or_when_it_names_one_of_several(self):
        named = ["Claude Fable 5.2", "Claude Opus 5.5"]
        self.assertEqual(trailers.choose_model("", named[:1], ""), ("Claude Fable 5.2", ""))
        both = "Claude Fable 5.2, Claude Opus 5.5"
        self.assertEqual(trailers.choose_model("", named, "claude-opus-5-5"), (both, ""))

    def test_activity_a_few_minutes_old_still_counts(self):
        with TempRepo() as repo:
            recent = {"agent": "claude", "time": time.time() - 5 * 60, "session": "s-1"}
            repo.write(str(trailers.ACTIVITY), json.dumps(recent))
            self.assertEqual(trailers.active_tool(repo.root, load(repo.root)), "Claude Code")

    def test_several_models_in_message_are_all_named_once(self):
        text = (
            f"Add thing\n\nCo-Authored-By: Claude Fable 5.2 <{ANTHROPIC}>\n"
            f"Co-Authored-By: claude fable 5.2 <{ANTHROPIC}>\n"
            f"Co-Authored-By: Claude Opus 5.5 <{ANTHROPIC}>\n"
        )
        self.assertEqual(trailers.message_models(text), ["Claude Fable 5.2", "Claude Opus 5.5"])

    def test_activity_from_an_older_clerk_without_session_still_labels(self):
        # Passes before the fix too: an activity file written before sessions were recorded.
        with TempRepo() as repo, mock.patch.dict(os.environ, {"CLERK_MODEL": "m-1"}):
            repo.write(str(trailers.ACTIVITY), json.dumps({"agent": "claude", "time": time.time()}))
            path = _message(repo)
            trailers.add(repo.root, load(repo.root), path)
            self.assertEqual(
                _body(path),
                "Add thing\n\nAI-Assisted-By: Claude Code (m-1)\n"
                "Accountable-Human: Test <test@example.com>\n",
            )

    def test_only_a_claude_line_with_anthropic_address_names_a_model(self):
        # Passes before the fix too: guards against reading people and comments as models.
        text = (
            "Add thing\n\n# Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n"
            "Co-Authored-By: Claude Monet <claude@example.com>\n"
            "Co-Authored-By: Claude <noreply@anthropic.com>\n"
        )
        with TempRepo() as repo:
            trailers.record_activity(repo.root, "claude")
            path = _message(repo, text)
            trailers.add(repo.root, load(repo.root), path)
            self.assertIn("AI-Assisted-By: Claude Code\n", _body(path))

    def test_no_model_anywhere_names_only_the_tool(self):
        # Passes before the fix too: the rule the issue keeps.
        with TempRepo() as repo:
            trailers.record_activity(repo.root, "claude")
            path = _message(repo)
            trailers.add(repo.root, load(repo.root), path)
            self.assertRegex(_body(path), r"(?m)^AI-Assisted-By: Claude Code$")

    def test_model_reported_by_this_session_beats_message_and_clerk_model(self):
        env = {"CLERK_MODEL": "claude-opus-5-5"}
        with TempRepo() as repo, mock.patch.dict(os.environ, env):
            _hook(repo, "s-1", {"id": "claude-fable-5-2", "display_name": "Fable"})
            _hook(repo, "s-1")  # later events in the session need not repeat it
            path = _message(repo, f"Add thing\n\nCo-Authored-By: Claude Opus 5.5 <{ANTHROPIC}>\n")
            trailers.add(repo.root, load(repo.root), path)
            self.assertIn("AI-Assisted-By: Claude Code (claude-fable-5-2)\n", _body(path))

    def test_model_from_another_session_is_not_used(self):
        with TempRepo() as repo:
            _hook(repo, "s-1", "claude-fable-5-2")
            _hook(repo, "s-2")
            path = _message(repo)
            trailers.add(repo.root, load(repo.root), path)
            self.assertIn("AI-Assisted-By: Claude Code\n", _body(path))
            _hook(repo, "s-1")  # the first session is active again: its model is back
            path = _message(repo)
            trailers.add(repo.root, load(repo.root), path)
            self.assertIn("AI-Assisted-By: Claude Code (claude-fable-5-2)\n", _body(path))

    def test_clerk_model_main_accepted_but_now_rejected_is_noted(self):
        for value in ("m\nX-Forged: 1", "   ", "-m", "x" * 101):
            with self.subTest(value=value), TempRepo() as repo:
                with mock.patch.dict(os.environ, {"CLERK_MODEL": value}):
                    trailers.record_activity(repo.root, "claude")
                    path = _message(repo)
                    err = io.StringIO()
                    with contextlib.redirect_stderr(err):
                        cli.main(["-C", str(repo.root), "trailers", path])
                self.assertEqual(err.getvalue(), trailers.IGNORED_CLERK_MODEL + "\n")
                self.assertIn("AI-Assisted-By: Claude Code\n", _body(path))

    def test_model_that_could_forge_a_trailer_is_ignored(self):
        with TempRepo() as repo, mock.patch.dict(os.environ, {"CLERK_MODEL": "m\nX-Forged: 1"}):
            _hook(repo, "s-1", "m-2\nAccountable-Human: Eve")
            path = _message(repo)
            trailers.add(repo.root, load(repo.root), path)
            body = _body(path)
            self.assertNotIn("Eve", body)
            self.assertNotIn("X-Forged", body)
            self.assertIn("AI-Assisted-By: Claude Code\n", body)

    def test_real_commit_records_model_from_message_through_git_hook(self):
        with TempRepo() as repo, mock.patch.dict(os.environ, {"CLERK_MODEL": "claude-opus-5-5"}):
            setup.apply(repo.root, setup.plan(repo.root, [], None, False))
            trailers.record_activity(repo.root, "claude")
            repo.write("app.py", "x = 1\n")
            repo.git("add", "app.py")
            message = f"Add app\n\nCo-Authored-By: Claude Fable 5.2 <{ANTHROPIC}>"
            repo.git("commit", "-q", "-m", message)
            body = repo.git("log", "-1", "--format=%B")
            self.assertIn("AI-Assisted-By: Claude Code (Claude Fable 5.2)", body)

    def test_accountable_person_can_be_overridden(self):
        with TempRepo() as repo, mock.patch.dict(os.environ, {"CLERK_ACCOUNTABLE": "Ada L"}):
            trailers.record_activity(repo.root, "claude")
            path = _message(repo)
            trailers.add(repo.root, load(repo.root), path)
            self.assertIn("Accountable-Human: Ada L", _body(path))

    def test_bot_identity_is_never_named_accountable(self):
        with TempRepo() as repo:
            repo.git("config", "user.name", "Claude")
            repo.git("config", "user.email", "noreply@anthropic.com")
            trailers.record_activity(repo.root, "claude")
            path = _message(repo)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                cli.main(["-C", str(repo.root), "trailers", path])
            self.assertIn("Accountable-Human: unknown", _body(path))
            self.assertIn("CLERK_ACCOUNTABLE", err.getvalue())

    def test_bot_detection(self):
        self.assertTrue(
            trailers.is_bot("dependabot[bot]", "49699333+dependabot[bot]@users.noreply.github.com")
        )
        self.assertTrue(trailers.is_bot("github-actions", "x@example.com"))
        self.assertFalse(trailers.is_bot("Ada L", "12345+ada@users.noreply.github.com"))

    def test_merge_commits_are_skipped(self):
        with TempRepo() as repo:
            trailers.record_activity(repo.root, "claude")
            self.assertEqual(trailers.add(repo.root, load(repo.root), _message(repo), "merge"), "")

    def test_agent_hooks_record_activity(self):
        with TempRepo() as repo:
            hooks.handle("kiro", "post-tool", "{}", repo.root)
            self.assertEqual(trailers.active_tool(repo.root, load(repo.root)), "Kiro")

    def test_real_commit_gets_trailers_through_git_hook(self):
        with TempRepo() as repo:
            setup.apply(repo.root, setup.plan(repo.root, [], None, False))
            trailers.record_activity(repo.root, "claude")
            repo.write("app.py", "x = 1\n")
            repo.git("add", "app.py")
            repo.git("commit", "-q", "-m", "Add app")
            self.assertIn("AI-Assisted-By: Claude Code", repo.git("log", "-1", "--format=%B"))


class GitHookSetupTests(unittest.TestCase):
    def test_init_installs_and_uninstall_removes_all_hooks(self):
        with TempRepo() as repo:
            setup.apply(repo.root, setup.plan(repo.root, [], None, False))
            for name in setup.GIT_HOOKS:
                self.assertTrue(setup._hook_path(repo.root, name).exists(), name)
            setup.uninstall(repo.root)
            for name in setup.GIT_HOOKS:
                self.assertFalse(setup._hook_path(repo.root, name).exists(), name)

    def test_pre_commit_framework_gets_one_hint_for_every_stage(self):
        with TempRepo() as repo:
            repo.write(".pre-commit-config.yaml", "repos: []\n")
            hints = [a for a in setup.plan(repo.root, [], None, False) if a.kind == "skip"]
            self.assertEqual(len(hints), 1)
            for name in setup.GIT_HOOKS:
                self.assertIn(name, hints[0].note)

    def test_pre_push_warns_but_does_not_block_on_conflict(self):
        with TempRepo() as repo:
            for branch in ("theirs", "mine"):
                repo.git("checkout", "-q", "-b", branch, "main")
                repo.write("README.md", f"# {branch}\n")
                repo.git("commit", "-q", "-am", branch)
            out = io.StringIO()
            empty = mock.patch.object(sys, "stdin", io.StringIO())  # pre-push reads it
            with empty, contextlib.redirect_stdout(out):
                code = cli.main(["-C", str(repo.root), "pre-push"])
            self.assertEqual(code, 0)
            self.assertIn("conflict", out.getvalue())


# How GitHub writes a squash commit. Git reads only the last paragraph as trailers,
# so the clerk's lines are missed by `%(trailers)` in both shapes (#185).
SQUASH_ONE_COMMIT = (
    "chore: release (#61)\n\nSet the version.\n\n"
    "AI-Assisted-By: Claude Code (m-1)\nAccountable-Human: Ada\n\n"
    "Co-authored-by: Claude <noreply@anthropic.com>\n"
)
SQUASH_SEVERAL = (
    "refactor: launcher (#119)\n\n* refactor: launcher\n\nCloses #86\n\n"
    "AI-Assisted-By: Claude Code\nAccountable-Human: Ada\n\n"
    "* chore: drop fragment\n\nAI-Assisted-By: Claude Code\n\n---------\n\n"
    "Co-authored-by: Ada <ada@example.gov.uk>\n"
)


class ProvenanceAfterSquashTests(unittest.TestCase):
    def test_reads_lines_git_does_not_treat_as_trailers(self):
        self.assertEqual(trailers.provenance(SQUASH_ONE_COMMIT), ("Claude Code (m-1)", "Ada"))
        self.assertEqual(trailers.provenance(SQUASH_SEVERAL), ("Claude Code", "Ada"))

    def test_ignores_the_words_inside_a_sentence_or_an_indented_quote(self):
        prose = "docs: explain labels\n\nWe add AI-Assisted-By: Claude Code to commits.\n"
        quoted = "docs: example\n\n    AI-Assisted-By: Claude Code\n"
        self.assertEqual(trailers.provenance(prose), ("", ""))
        self.assertEqual(trailers.provenance(quoted), ("", ""))
        self.assertEqual(trailers.provenance("fix: human only\n"), ("", ""))

    def test_task_summary_counts_squash_commits(self):
        from clerk_of_works import tasks

        with TempRepo() as repo:
            base = repo.git("rev-parse", "HEAD").strip()
            for index, message in enumerate([SQUASH_ONE_COMMIT, SQUASH_SEVERAL, "fix: by hand\n"]):
                repo.stage(f"f{index}.txt", "x\n")
                repo.git("commit", "-q", "-m", message)
            stats = tasks._commit_stats(repo.root, base)
            self.assertEqual((stats["total_commits"], stats["ai_assisted"]), (3, 2))

    def test_reads_the_key_as_git_does_in_any_case_and_with_space_before_the_colon(self):
        for line in (
            "ai-assisted-by: Claude Code",
            "AI-ASSISTED-BY: Claude Code",
            "AI-Assisted-By : Claude Code",
        ):
            with self.subTest(line=line):
                self.assertEqual(trailers.provenance(f"fix: thing\n\n{line}\n")[0], "Claude Code")

    def test_task_summary_with_a_base_that_does_not_exist_counts_nothing(self):
        from clerk_of_works import tasks

        with TempRepo() as repo:
            stats = tasks._commit_stats(repo.root, "no-such-base")
            self.assertEqual((stats["total_commits"], stats["ai_assisted"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
