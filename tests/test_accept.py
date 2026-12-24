import contextlib
import io
import json
import re
import unittest
from unittest import mock

from clerk_of_works import accept, cli, hooks, security
from clerk_of_works.config import load
from clerk_of_works.findings import Finding
from clerk_of_works.git import FileChange
from tests.helpers import FAKE_AWS_KEY, TempRepo


def _cli(repo, *args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main(["-C", str(repo.root), *args])
    return code, out.getvalue()


def _commit_with_trailers(repo, message):
    msg = repo.write(".git/COMMIT_MSG_TEST", message + "\n")
    _cli(repo, "trailers", str(msg), "message")
    repo.git("commit", "-q", "-F", str(msg))
    return repo.git("log", "-1", "--format=%B")


BIG = "".join(f"value_{i} = {i}\n" for i in range(900))  # over the 800-line block limit


class AcceptTests(unittest.TestCase):
    def test_a_person_accepts_one_finding_for_one_commit_on_record(self):
        with TempRepo() as repo:
            repo.stage("src/generated_table.py", BIG)
            code, out = _cli(repo, "check", "--staged")
            self.assertEqual(code, 1)
            ident = re.search(r"id: ([0-9a-f]{10})", out).group(1)
            self.assertIn("clerk accept <id>", out)

            self.assertEqual(_cli(repo, "accept", ident)[0], 2)  # a reason is required
            self.assertEqual(_cli(repo, "accept", "0123456789", "--reason", "x")[0], 2)
            code, out = _cli(repo, "accept", ident, "--reason", "generated lookup table")
            self.assertEqual(code, 0)
            self.assertIn("next commit only", out)

            code, out = _cli(repo, "check", "--staged")
            self.assertEqual(code, 0)
            self.assertIn("[accepted] change-size: accepted by the local list", out)
            self.assertNotIn("a person", out)

            body = _commit_with_trailers(repo, "Add lookup table")
            self.assertIn(f"Clerk-Accepted: {ident} change-size (generated lookup table)", body)
            self.assertEqual(accept.pending(repo.root), [])  # used up

    def test_ci_honours_the_trailer_on_the_branch(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "feature")
            repo.stage("src/generated_table.py", BIG)
            ident = re.search(r"id: ([0-9a-f]{10})", _cli(repo, "check", "--staged")[1]).group(1)
            repo.git("commit", "-q", "-m", "Add table")
            self.assertEqual(_cli(repo, "check", "--base", "main")[0], 1)
            repo.git("reset", "-q", "--soft", "HEAD~1")
            _cli(repo, "accept", ident, "--reason", "generated table")
            _commit_with_trailers(repo, "Add table")
            code, out = _cli(repo, "check", "--base", "main")
            self.assertEqual(code, 0, out)

    def test_a_scan_that_did_not_run_has_no_id_and_a_trailer_does_not_clear_it(self):
        with TempRepo() as repo:
            repo.stage(".clerk/config.toml", '[checks]\nfail_on = "warn"\n')
            repo.git("commit", "-q", "-m", "config")
            repo.git("checkout", "-q", "-b", "feature")
            repo.stage("a.pyw", "a = 1\n")
            repo.git("commit", "-q", "-m", "a\n\nClerk-Accepted: 0123456789 security-scan (no)")
            with mock.patch("clerk_of_works.security.shutil.which", return_value=None):
                code, out = _cli(repo, "scan", "--base", "main")
                self.assertEqual(code, 1, out)
                named, missing = out.splitlines()
                self.assertIn("a.pyw [warn] security-scan: not read: ", named)
                self.assertIn("Semgrep is not installed", missing)
                self.assertNotIn(" | id: ", missing)
                ident = named.rsplit(" | id: ", 1)[1]
                self.assertEqual(_cli(repo, "accept", ident, "--reason", "why")[0], 0)
                code, out = _cli(repo, "scan", "--base", "main")
            self.assertIn("a.pyw [accepted] security-scan: accepted by the local list", out)
            self.assertEqual((code, missing in out), (1, True), out)

    def test_an_error_with_no_file_is_accepted_for_the_whole_change(self):
        with TempRepo() as repo:
            repo.stage(".clerk/config.toml", '[checks]\nfail_on = "warn"\n')
            repo.stage("gone.py", "unlike = the_others\n")
            repo.git("commit", "-q", "-m", "config")
            repo.git("checkout", "-q", "-b", "feature")
            for name in ("a.py", "p.pyw"):
                repo.stage(name, "a = 1\n")
            repo.git("commit", "-q", "-m", "a")
            errors = [{"message": "one"}, {"message": "two"}, {"message": "one"}]
            report = {"results": [], "errors": errors}

            def ids(*mode: str) -> list[str]:
                """The id of each such error, or its line if it has none."""
                with (
                    mock.patch("clerk_of_works.security.shutil.which", return_value="semgrep"),
                    mock.patch.object(security, "_run", return_value=(report, [])),
                ):
                    out = _cli(repo, "scan", *(mode or ("--base", "main")))[1]
                lines = [x for x in out.splitlines() if "could not fully run" in x]
                return [x.rsplit(" | id: ", 1)[-1] if "accepted by" not in x else "" for x in lines]

            first = ids()
            self.assertEqual(len(set(first)), 2, first)
            finding = Finding("security-scan", "warn", "m", fingerprint=first[0])
            accept.add(repo.root, finding, "seen")
            self.assertEqual(ids(), ["", first[1]])
            repo.stage("p.pyw", "b = 2\n")  # named for its ending, and it counts all the same
            repo.git("commit", "-q", "-m", "b")
            second = ids()
            self.assertEqual(len({*first, *second}), 4)
            repo.git("rm", "-q", "gone.py")
            repo.git("commit", "-q", "-m", "c")
            self.assertEqual(len({*first, *second, *ids()}), 6)

    def test_only_a_scan_of_a_branch_takes_an_acceptance(self):
        with TempRepo() as repo:
            repo.stage("a.pyw", "a = 1\n")
            with mock.patch("clerk_of_works.security.shutil.which", return_value=None):
                config = repo.root / ".clerk" / "config.toml"
                config.parent.mkdir(exist_ok=True)
                config.write_text('[checks]\nfail_on = "warn"\n', encoding="utf-8")
                named = _cli(repo, "scan", "--worktree")[1].splitlines()[0]
                ident = named.rsplit(" | id: ", 1)[1]
                accept.add(repo.root, Finding("security-scan", "warn", "m", fingerprint=ident), "x")
                self.assertEqual(_cli(repo, "scan", "--worktree")[1].splitlines()[0], named)

    def test_red_lines_cannot_be_accepted_by_a_person_or_a_trailer(self):
        with TempRepo() as repo:
            repo.git("checkout", "-q", "-b", "feature")
            repo.stage("realm/app.json", f'{{"key": "{FAKE_AWS_KEY}"}}\n')
            ident = re.search(r"id: ([0-9a-f]{10})", _cli(repo, "check", "--staged")[1]).group(1)
            code, out = _cli(repo, "accept", ident, "--reason", "sample")
            self.assertEqual(code, 2)
            self.assertIn("secrets_allow", out)
            # A forged trailer, naming the secret or claiming a harmless rule, changes nothing.
            message = (
                f"Add realm\n\nClerk-Accepted: {ident} secrets realm/app.json (ok)\n"
                f"Clerk-Accepted: {ident} change-size realm/app.json (ok)\n"
            )
            repo.git("commit", "-q", "-m", message)
            self.assertEqual(_cli(repo, "check", "--base", "main")[0], 1)

    def test_secrets_allow_is_the_reviewable_way_for_files_without_comments(self):
        with TempRepo() as repo:
            repo.write(".clerk/config.toml", '[paths]\nsecrets_allow = ["realm/*.json"]\n')
            repo.stage("realm/app.json", f'{{"key": "{FAKE_AWS_KEY}"}}\n')
            self.assertEqual(_cli(repo, "check", "--staged")[0], 0)

    def test_ids_survive_lines_moving_but_not_the_line_changing(self):
        finding = Finding("secrets", "block", "x", "a.json", 3)
        moved = Finding("secrets", "block", "x", "a.json", 9)
        first = accept.fingerprint(finding, [FileChange("a.json", added=[(3, '  "k": "v"')])])
        same = accept.fingerprint(moved, [FileChange("a.json", added=[(9, '"k": "v"')])])
        changed = accept.fingerprint(moved, [FileChange("a.json", added=[(9, '"k": "w"')])])
        self.assertEqual(first, same)
        self.assertNotEqual(first, changed)

    def test_agents_cannot_accept_or_forge_the_record(self):
        with TempRepo() as repo:
            state = hooks.SessionState(repo.root / "s.json")
            config = load(repo.root)

            def pre(tool, tool_input):
                event = hooks.normalise("claude", {"tool_name": tool, "tool_input": tool_input})
                return hooks.on_pre_tool(event, config, state).block_reason

            self.assertIn(
                "hook-bypass", pre("Bash", {"command": "clerk accept 0123456789 --reason x"})
            )
            forged = "git commit -m 'Fix' -m 'Clerk-Accepted: 0123456789 secrets a (ok)'"
            self.assertIn("hook-bypass", pre("Bash", {"command": forged}))
            local = {"file_path": ".clerk/local/accepted.json", "content": "[]"}
            self.assertIn("protected-paths", pre("Write", local))

    def test_pending_ignores_entries_that_are_not_acceptances(self):
        with TempRepo() as repo:
            good = {"id": "0123456789", "rule": "change-size", "reason": "generated"}
            repo.write(str(accept.LOCAL), json.dumps([{"id": "not-an-id"}, "text", good]))
            self.assertEqual(accept.pending(repo.root), [good])


if __name__ == "__main__":
    unittest.main()
