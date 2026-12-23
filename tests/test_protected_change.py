"""``protected-change``, the ``notice`` level and claims, in process (issue #133). The card's
own tests, in ``test_card_133.py``, run Clerk as a separate program."""

import json
import os
import unittest

from clerk_of_works import accept, caught, checks, config, findings, git, hooks, rules
from clerk_of_works.checks import protected
from clerk_of_works.config import load
from clerk_of_works.findings import Finding
from tests.helpers import TempRepo
from tests.test_cli_commands import _run
from tests.test_own_acceptance import LOCAL, _env

CONFIG = ".clerk/config.toml"
RULES = "AGENTS.md"
WHY = ", which can change how work is checked or what agents are told"
REVIEW = "a person reviews this change before it is merged"
LINK, SUBMODULE = "120000", "160000"
no_links = unittest.skipIf(os.name == "nt", "making a link needs Developer Mode on Windows")


def _named(repo: TempRepo, mode: str = "staged", base: str | None = None) -> dict[str, str]:
    """{path: what happened to it} for each path the rule names."""
    changes = git.collect(repo.root, mode, base)
    found = protected.check(changes, load(repo.root, ref=base))
    for f in found:
        assert (f.severity, f.fix, f.line, f.message[-len(WHY) :]) == ("notice", REVIEW, 0, WHY), f
    assert len({f.path for f in found}) == len(found), found
    return {f.path: f.message.removesuffix(WHY) for f in found}


def _entry(repo: TempRepo, mode: str, path: str) -> None:
    """Put a link or a submodule in the index, which works where links cannot be made."""
    ident = "1" * 40 if mode == SUBMODULE else repo.git("rev-parse", "HEAD:README.md").strip()
    repo.git("update-index", "--add", "--cacheinfo", f"{mode},{ident},{path}")


def _commit(repo: TempRepo, message: str = "change") -> None:
    repo.git("commit", "-q", "--allow-empty", "-m", message)


class NamedTests(unittest.TestCase):
    def test_each_way_of_changing_a_file_has_its_words(self):
        with TempRepo() as repo:
            for path in (RULES, "CLAUDE.md", "CODEOWNERS"):
                repo.stage(path, f"# {path}\none\ntwo\nthree\n")
            _commit(repo)
            repo.stage(RULES, "# other\n")
            repo.git("rm", "-q", "CLAUDE.md")
            repo.git("mv", "CODEOWNERS", "owners.txt")
            repo.stage("part/AGENTS.md", "x\n")
            repo.stage("notes.md", "x\n")
            self.assertEqual(
                _named(repo),
                {
                    RULES: "changes this file",
                    "CLAUDE.md": "deletes this file",
                    "CODEOWNERS": "moves this file to owners.txt",
                    "part/AGENTS.md": "adds this file",
                },
            )

    def test_a_move_between_two_protected_paths_names_both_with_two_ids(self):
        with TempRepo() as repo:
            repo.stage(RULES, "# Rules\none\ntwo\n")
            _commit(repo)
            repo.git("mv", RULES, "CLAUDE.md")
            both = {RULES: "moves this file to CLAUDE.md", "CLAUDE.md": "moves AGENTS.md here"}
            self.assertEqual(_named(repo), both)
            found = protected.check(git.collect(repo.root, "staged"), load(repo.root))
            self.assertEqual(len({f.fingerprint for f in found}), 2)

    def test_a_link_or_a_submodule_at_a_folder_written_out_in_a_pattern(self):
        put, gone = "puts a link or a submodule here", "takes away a link or a submodule here"
        for mode in (LINK, SUBMODULE):
            for path in (".claude", ".github", ".github/workflows", ".Clerk", ".clerk/local"):
                with self.subTest(mode, path=path), TempRepo() as repo:
                    _entry(repo, mode, path)
                    self.assertEqual(_named(repo), {path: put})
                    _commit(repo)
                    _entry(repo, SUBMODULE if mode == LINK else LINK, path)  # to another one
                    self.assertEqual(_named(repo), {path: "changes this file"})
                    repo.git("rm", "-q", "--cached", path)
                    self.assertEqual(_named(repo), {path: gone})

    def test_a_submodule_is_named_whatever_gitmodules_says_to_ignore(self):
        text = '[submodule "x"]\n\tpath = .claude\n\turl = ../x\n\tignore = all\n'
        named = {".claude": "puts a link or a submodule here"}
        with TempRepo() as repo:
            repo.stage(".gitmodules", text)
            _entry(repo, SUBMODULE, ".claude")
            self.assertEqual(_named(repo), named)
            (repo.root / ".claude").mkdir()  # as a clone leaves it, with nothing in it
            self.assertEqual(_named(repo, "worktree"), named)
            _commit(repo)
            self.assertEqual(_named(repo, "base", "HEAD~1"), named)
            (change,) = (c for c in git.collect_commit(repo.root, "HEAD~1", "HEAD", "HEAD~1")
                         if c.path == ".claude")  # fmt: skip
            self.assertTrue(change.entry.is_link)

    def test_a_submodule_moved_on_in_the_working_folder_is_named_too(self):
        with TempRepo() as repo:
            inner = repo.write(".claude/settings.json", "{}\n").parent
            who = ("-c", "user.name=T", "-c", "user.email=t@example.invalid")
            commit = ("-C", str(inner), *who, "commit", "-q", "--allow-empty", "-m", "x")
            repo.git("-C", str(inner), "init", "-q")
            repo.git(*commit)
            repo.stage(".gitmodules", '[submodule "x"]\n\tpath = .claude\n\tignore = all\n')
            _entry(repo, SUBMODULE, ".claude")
            ident = repo.git("-C", str(inner), "rev-parse", "HEAD").strip()
            repo.git("update-index", "--cacheinfo", f"{SUBMODULE},{ident},.claude")
            _commit(repo)
            self.assertEqual(_named(repo, "worktree"), {})
            repo.git(*commit)
            self.assertEqual(_named(repo, "worktree"), {".claude": "changes this file"})

    def test_a_line_break_in_a_name_does_not_hide_it(self):
        # Given to the rule itself: git on Windows takes no such name into its index.
        name = ".github/workflows/a\nb.yml"
        with TempRepo() as repo:
            found = protected.check([git.FileChange(name)], load(repo.root))
            self.assertEqual(
                [(f.path, f.message) for f in found], [(name, f"changes this file{WHY}")]
            )

    def test_a_folder_git_said_nothing_of_is_not_taken_for_a_link(self):
        with TempRepo() as repo:
            changes = [git.FileChange(".claude"), git.FileChange(".claude", deleted=True)]
            self.assertEqual(protected.check(changes, load(repo.root)), [])

    def test_a_link_moved_away_from_a_folder_is_named(self):
        with TempRepo() as repo:
            _entry(repo, LINK, ".claude")
            _commit(repo)
            repo.git("rm", "-q", "--cached", ".claude")
            _entry(repo, LINK, "elsewhere")
            self.assertEqual(_named(repo), {".claude": "moves this file to elsewhere"})

    def test_a_link_elsewhere_and_a_file_at_a_folder_are_not_named(self):
        with TempRepo() as repo:
            for path in ("claude", ".claude2", "docs/.claude", ".github/work", "part"):
                _entry(repo, LINK, path)
            repo.stage(".husky", "a file, which holds no hooks\n")
            self.assertEqual(_named(repo), {})

    def test_folders_stop_at_the_first_wildcard(self):
        patterns = ["a/b/c.md", "D/**", "x/y*/z", "*.md", "**/q/r", "top.md", "m/n?/o/p"]
        self.assertEqual(protected._folders(patterns), {"a", "a/b", "d", "x", "m"})

    def test_a_path_on_the_second_list_is_named_in_the_same_words(self):
        with TempRepo() as repo:
            listed = '[paths]\nreported = ["pyproject.toml", "tools/**"]\n'
            repo.stage(CONFIG, listed)
            _commit(repo)
            repo.stage("pyproject.toml", "[project]\n")
            _entry(repo, LINK, "tools")
            added = {
                "pyproject.toml": "adds this file",
                "tools": "puts a link or a submodule here",
            }
            self.assertEqual(_named(repo), added)
            settings = load(repo.root)
            self.assertFalse(checks.files.is_protected("pyproject.toml", settings))
            self.assertEqual(config.DEFAULTS["paths"]["reported"], [])

    def test_a_first_commit_is_named(self):
        with TempRepo(init_git=False) as repo:
            repo.git("init", "-q")
            repo.stage(RULES, "# Rules\n")
            self.assertEqual(_named(repo), {RULES: "adds this file"})


class WorktreeTests(unittest.TestCase):
    def test_new_files_are_named_but_not_clerks_own_untracked_records(self):
        with TempRepo() as repo:
            repo.write(RULES, "# Rules\n")
            for name in ("caught.jsonl", "accepted.json", "approvals.json"):
                repo.write(f".clerk/local/{name}", "[]\n")
            self.assertEqual(_named(repo, "worktree"), {RULES: "adds this file"})
            repo.git("add", "-f", LOCAL)
            both = {RULES: "adds this file", LOCAL: "adds this file"}
            self.assertEqual(_named(repo, "worktree"), both)

    def test_a_file_untracked_but_still_there_is_named_once(self):
        with TempRepo() as repo:
            repo.stage(RULES, "# Rules\n")
            _commit(repo)
            repo.git("rm", "-q", "--cached", RULES)
            self.assertEqual(_named(repo, "worktree"), {RULES: "deletes this file"})

    @no_links
    def test_an_untracked_link_at_a_folder_is_named(self):
        with TempRepo() as repo:
            repo.write("other/settings.json", "{}\n")
            (repo.root / ".claude").symlink_to("other")
            (repo.root / "part").symlink_to("other")
            named = {".claude": "puts a link or a submodule here"}
            self.assertEqual(_named(repo, "worktree"), named)

    def test_a_repository_at_a_folder_is_named_before_it_is_added(self):
        with TempRepo() as repo:
            inner = repo.write(".claude/settings.json", "{}\n").parent
            repo.git("-C", str(inner), "init", "-q")
            for args in (("add", "."), ("commit", "-q", "-m", "x")):
                who = ("-c", "user.name=T", "-c", "user.email=t@example.invalid")
                repo.git("-C", str(inner), *who, *args)
            named = {".claude": "puts a link or a submodule here"}
            self.assertEqual(_named(repo, "worktree"), named)


class LongReportTests(unittest.TestCase):
    def test_many_notices_do_not_hide_where_the_other_findings_are(self):
        with TempRepo() as repo:
            for n in range(26):
                repo.stage(f".github/workflows/{n}.yml", "name: x\n")
            repo.stage(".env", "x\n")
            code, out, _ = _run(repo, "check", "--staged")
            self.assertEqual(code, 1, out)
            self.assertIn(".env [block] forbidden-files: ", out)
            self.assertIn("clerk: 1 blocking, 0 warnings, 26 to review (27 files,", out)


class IdTests(unittest.TestCase):
    def _ids(self, *edits: bytes) -> list[str]:
        """The id of the one finding after each edit of the same file on a branch."""
        ids = []
        with TempRepo() as repo:
            repo.stage(RULES, "one\nx\ntwo\nx\nthree\n")
            _commit(repo)
            for data in edits:
                (repo.root / RULES).write_bytes(data)
                repo.git("add", RULES)
                (found,) = protected.check(git.collect(repo.root, "staged"), load(repo.root))
                ids.append(found.fingerprint)
        return ids

    def test_a_later_edit_gets_a_new_id_and_the_same_edit_the_same(self):
        first, line, moved, again = self._ids(
            b"one\ntwo\nx\nthree\n",  # the first x taken out
            b"one\ntwo\nx\nthree\nfour\n",
            b"one\nx\ntwo\nthree\n",  # the second one: the same lines, another place
            b"one\ntwo\nx\nthree\n",
        )
        self.assertEqual(len({first, line, moved}), 3)
        self.assertEqual(first, again)

    def test_binary_content_and_the_mode_count(self):
        one, two = self._ids(b"\0\1\2\3" * 50, b"\0\1\2\4" * 50)
        self.assertNotEqual(one, two)
        with TempRepo() as repo:
            repo.stage(RULES, "x\n")
            _commit(repo)
            repo.stage(RULES, "y\n")
            ids = []
            for flag in ("-x", "+x"):
                repo.git("update-index", f"--chmod={flag}", RULES)
                (found,) = protected.check(git.collect(repo.root, "staged"), load(repo.root))
                ids.append(found.fingerprint)
            self.assertNotEqual(*ids)

    def test_two_rules_on_one_change_have_two_ids(self):
        change = git.FileChange(CONFIG, added=[(1, "[checks]")])
        self.assertNotEqual(*(protected.whole_change(rule, change) for rule in ("a", "b")))


class NoticeTests(unittest.TestCase):
    NOTICE = Finding("protected-change", "notice", "m", RULES, fix="f", fingerprint="0" * 10)
    WARNING = Finding("debug-statements", "warn", "m", "a.py", 1)

    def test_it_fails_nothing_and_is_counted_apart(self):
        self.assertFalse(findings.fails(self.NOTICE, "warn"))
        text = findings.render_text([self.NOTICE, self.WARNING], 1, show_ids=True)
        self.assertEqual(
            text,
            "AGENTS.md [notice] protected-change: m | fix: f\n"
            "a.py:1 [warn] debug-statements: m\n"
            "clerk: 0 blocking, 1 warnings, 1 to review",
        )

    def test_a_long_report_lists_notices_and_claims_in_full(self):
        claim = Finding("unchecked-commit", "warn", f"{findings.CLAIMED}x; m")
        many = [self.WARNING] * 30
        out = findings.render_summary([self.NOTICE, claim, *many], 1).splitlines()
        self.assertEqual(
            out,
            [
                "[warn] debug-statements: 30 findings, most in a.py (30)",
                self.NOTICE.render(),
                claim.render(),
                "clerk: 0 blocking, 31 warnings, 1 to review (summary view)",
            ],
        )

    def test_no_setting_changes_the_two_rules_and_each_is_told_once(self):
        for value in ("off", "warn", "block"):
            with self.subTest(value), TempRepo() as repo:
                both = f'protected-change = "{value}"\npolicy-change = "{value}"\n'
                repo.write(CONFIG, f"[checks]\n{both}")
                loaded = load(repo.root)
                told = [
                    f"{rule} is always reported, so {value!r} has no effect"
                    for rule in ("protected-change", "policy-change")
                ]
                self.assertEqual((loaded.warnings, loaded.problems), (told, []))
                for rule in config.ALWAYS_NOTICE:
                    self.assertEqual(loaded.severity(rule), "notice")

    def test_only_those_two_can_be_a_notice(self):
        with TempRepo() as repo:
            repo.write(CONFIG, '[checks]\npolicy-change = "notice"\ndebug-statements = "notice"\n')
            loaded = load(repo.root)
            message = "checks.debug-statements must be 'block', 'warn' or 'off'; using 'warn'"
            self.assertEqual(loaded.warnings, [message])
            self.assertEqual(loaded.severity("debug-statements"), "warn")

    def test_it_is_not_logged_as_caught_at_commit_or_push(self):
        with TempRepo() as repo, _env(ci=False):
            repo.write(CONFIG, '[team]\npre_push = ["ci"]\n')
            repo.git("add", "-A")
            _commit(repo)
            repo.git("checkout", "-q", "-b", "feature")
            repo.stage(RULES, "# Rules\n")
            repo.stage("app/a.py", "print(1)\n")
            self.assertEqual(_run(repo, "check", "--staged")[0], 0)
            _commit(repo)
            code, out, _ = _run(repo, "pre-push")
            self.assertEqual(code, 0, out)
            self.assertIn("AGENTS.md [notice] protected-change: adds this file", out)
            logged = {(e["layer"], e["rule"]) for e in caught.entries(repo.root)}
            expected = {(layer, "debug-statements") for layer in ("commit", "push")}
            self.assertEqual(logged, expected)

    def test_the_end_of_turn_check_leaves_it_out(self):
        with TempRepo() as repo:
            repo.stage(RULES, "# Rules\n")
            state = hooks.SessionState(repo.root / "s.json")
            event = hooks.normalise("claude", {})
            result = hooks.on_stop(event, load(repo.root), state)
            self.assertEqual((result.block_reason, result.advice), ("", ""))


class ClaimTests(unittest.TestCase):
    def test_a_claim_keeps_the_level_and_gives_the_reason(self):
        found = Finding("unchecked-commit", "block", "m", fingerprint="0" * 10)
        by = {"0" * 10: ("unchecked-commit", "commit trailer in abc")}
        named = {"0" * 10: "unchecked-commit"}
        with TempRepo() as repo:
            settings = load(repo.root)
            (claimed,), dropped = accept.apply([found], named, settings, by)
            self.assertEqual(dropped, [])
            self.assertEqual(claimed.severity, "block")
            message = "claimed as accepted by commit trailer in abc, which changes no result; m"
            self.assertEqual(claimed.message, message)
            # Asked without the sources, or for another rule: the finding as it was.
            self.assertEqual(accept.apply([found], named, settings), ([found], []))
            other = {"0" * 10: "policy-change"}
            self.assertEqual(accept.apply([found], other, settings, by), ([found], []))

    def test_the_three_rules_are_claimable_and_never_acceptable(self):
        with TempRepo() as repo:
            settings = load(repo.root)
            for rule in ("protected-change", "policy-change", "unchecked-commit"):
                self.assertTrue(accept.claimable(rule, settings))
                self.assertFalse(accept.acceptable(rule, settings))
            for rule in ("debug-statements", "change-size"):
                self.assertFalse(accept.claimable(rule, settings))
                self.assertTrue(accept.acceptable(rule, settings))

    def test_a_line_that_names_a_red_line_is_not_shown(self):
        # A pack can make one of the three a red line: then it is not even a claim.
        with TempRepo() as repo:
            settings = load(repo.root)
            settings.data["pack_red_lines"] = ["unchecked-commit"]
            self.assertFalse(accept.claimable("unchecked-commit", settings))
            repo.git("checkout", "-q", "-b", "feature")
            lines = [f"{accept.TRAILER}: {'0' * 10} {r}" for r in ("unchecked-commit", "secrets")]
            lines.append(f"{accept.TRAILER}: {'1' * 10} policy-change")
            _commit(repo, "x\n\n" + "\n".join(lines))
            by = accept.accepted_by(settings, "base", "main")
            self.assertEqual({k: rule for k, (rule, _) in by.items()}, {"1" * 10: "policy-change"})

    def test_a_claim_in_the_local_list_is_shown_at_commit(self):
        with TempRepo() as repo, _env(ci=False):
            repo.stage(RULES, "# Rules\n")
            (found,) = json.loads(_run(repo, "check", "--staged", "--format", "json")[1])[
                "findings"
            ]
            entry = {"id": found["fingerprint"], "rule": found["rule"], "reason": "me"}
            repo.write(LOCAL, json.dumps([entry]))
            code, out, _ = _run(repo, "check", "--staged", "--strict")
            self.assertEqual(code, 0, out)
            self.assertEqual(
                out.splitlines()[0],
                f"{RULES} [notice] protected-change: claimed as accepted by the local list {LOCAL}"
                f' (reason given: "me"), which changes no result; adds this file{WHY}'
                f" | fix: {REVIEW}",
            )


class ExplanationTests(unittest.TestCase):
    def test_no_rule_text_of_the_two_offers_an_acceptance(self):
        for rule in config.ALWAYS_NOTICE:
            said = rules.explain(rule)
            self.assertNotIn("clerk accept", said)
            self.assertIn("fails no check and refuses no push", said)


if __name__ == "__main__":
    unittest.main()
