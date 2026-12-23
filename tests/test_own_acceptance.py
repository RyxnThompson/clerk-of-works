"""A branch cannot accept its own findings by committing the local list (issue #207)."""

import json
import unittest
import unittest.mock

from clerk_of_works import accept, git
from clerk_of_works.config import load
from tests.helpers import TempRepo
from tests.test_base_policy import PRINTS, _branch, _run

LOCAL = ".clerk/local/accepted.json"
ENTRY = {"id": "6f59723613", "rule": "debug-statements", "path": "app/pay.py", "reason": "self"}
SELF = json.dumps([ENTRY])
ACCEPTED = {"6f59723613": "debug-statements"}
FIX = "take it out of git with `git rm --cached`"


def _env(ci: bool):
    names = {"CI": "true" if ci else "", "TF_BUILD": "", "JENKINS_URL": "", "TEAMCITY_VERSION": ""}
    return unittest.mock.patch.dict("os.environ", names)


def _findings(repo: TempRepo, *args: str) -> list[dict]:
    _, out = _run(repo, "check", *args, "--format", "json")
    return [{k: v for k, v in f.items() if k != "fingerprint"} for f in json.loads(out)["findings"]]


LISTED = [
    ("debug-statements", "accepted", f'accepted by the local list {LOCAL} (reason given: "self")')
]


def _accepted(repo: TempRepo, *args: str) -> list[tuple[str, str, str]]:
    found = _findings(repo, *args)
    return [(f["rule"], f["severity"], f["message"].split(",")[0]) for f in found]


def _reported(path: str, line: int = 1) -> dict:
    return {
        "rule": "policy-change",
        "severity": "notice",
        "message": f"branch commits {path}, the local list of accepted findings;"
        " it is ignored here",
        "path": path,
        "line": line,
        "fix": FIX,
    }


def _named(path: str, what: str) -> dict:
    return {
        "rule": "protected-change",
        "severity": "notice",
        "message": f"{what}, which can change how work is checked or what agents are told",
        "path": path,
        "line": 0,
        "fix": "a person reviews this change before it is merged",
    }


class CommittedAcceptanceTests(unittest.TestCase):
    def test_a_committed_list_is_ignored_and_reported_on_a_branch(self):
        with TempRepo() as repo, _env(ci=False):
            _branch(repo, {LOCAL: SELF, "app/pay.py": PRINTS})
            self.assertEqual(accept.tracked(repo.root), LOCAL)
            self.assertEqual(accept.accepted_for(load(repo.root), "base", "main"), {})
            found = _findings(repo, "--base", "main")
            self.assertEqual(found[:2], [_named(LOCAL, "adds this file"), _reported(LOCAL)])
            self.assertEqual([f["rule"] for f in found[2:]], ["debug-statements"])
            code, out = _run(repo, "check", "--base", "main")
            self.assertEqual(code, 0, out)  # neither notice fails it, nor a warning here
            self.assertNotIn("accepted by a person", out)

    def test_an_untracked_list_still_works_on_a_branch_and_at_commit_time(self):
        with TempRepo() as repo, _env(ci=False):
            _branch(repo, {"app/pay.py": PRINTS})
            repo.write(LOCAL, SELF)
            self.assertEqual(accept.tracked(repo.root), "")
            self.assertEqual(accept.accepted_for(load(repo.root), "base", "main"), ACCEPTED)
            self.assertEqual(
                accept.accepted_for(load(repo.root), "staged", None, ci=True), ACCEPTED
            )
            self.assertEqual(_accepted(repo, "--base", "main"), LISTED)
            repo.git("reset", "-q", "--soft", "main")  # pay.py is staged, not committed
            self.assertEqual(_accepted(repo, "--staged"), LISTED)

    def test_a_committed_list_counts_in_the_worktree_but_not_in_ci(self):
        with TempRepo() as repo:
            _branch(repo, {LOCAL: SELF})
            repo.write("app/pay.py", PRINTS)
            with _env(ci=False):
                self.assertEqual(accept.accepted_for(load(repo.root), "worktree", None), ACCEPTED)
                self.assertEqual(_accepted(repo, "--worktree"), LISTED)
            with _env(ci=True):
                rules = [f["rule"] for f in _findings(repo, "--worktree")]
            self.assertEqual(rules, ["debug-statements"])

    def test_a_list_removed_again_on_the_branch_is_not_reported(self):
        with TempRepo() as repo, _env(ci=False):
            _branch(repo, {"app/ok.py": "X = 1\n"}, base={LOCAL: SELF})
            repo.git("rm", "-q", LOCAL)
            repo.git("commit", "-q", "-m", "remove")
            self.assertEqual(accept.tracked(repo.root), "")
            self.assertEqual(
                _findings(repo, "--base", "main"), [_named(LOCAL, "deletes this file")]
            )

    def test_a_list_already_on_the_base_is_ignored_and_a_change_to_it_reported(self):
        with TempRepo() as repo, _env(ci=False):
            _branch(repo, {"app/pay.py": PRINTS}, base={LOCAL: "[\n]\n"})
            repo.write(LOCAL, "[\n" + json.dumps(ENTRY) + "\n]\n")
            self.assertEqual(accept.accepted_for(load(repo.root), "base", "main"), {})
            repo.git("commit", "-q", "-a", "-m", "accept myself")
            found = _findings(repo, "--base", "main")
            named = _named(LOCAL, "changes this file")
            self.assertEqual(found[:2], [named, _reported(LOCAL, line=2)])
            self.assertEqual([f["rule"] for f in found[2:]], ["debug-statements"])

    def test_a_name_that_differs_only_in_case_counts(self):
        # Windows and macOS check `.Clerk/Local` out over `.clerk/local`.
        other = ".Clerk/Local/Accepted.JSON"
        with TempRepo() as repo, _env(ci=False):
            repo.git("checkout", "-q", "-b", "feature")
            blob = repo.git("rev-parse", "HEAD:README.md").strip()
            repo.git("update-index", "--add", "--cacheinfo", f"100644,{blob},{other}")
            repo.git("commit", "-q", "-m", "other case")
            self.assertEqual(accept.tracked(repo.root), other)
            both = [_named(other, "adds this file"), _reported(other)]
            self.assertEqual(_findings(repo, "--base", "main"), both)

    def test_a_committed_link_in_place_of_the_folder_counts(self):
        with TempRepo() as repo, _env(ci=False):
            repo.git("checkout", "-q", "-b", "feature")
            blob = repo.git("rev-parse", "HEAD:README.md").strip()
            repo.git("update-index", "--add", "--cacheinfo", f"120000,{blob},.clerk/local")
            repo.git("commit", "-q", "-m", "link")
            self.assertEqual(accept.tracked(repo.root), ".clerk/local")
            both = [
                _named(".clerk/local", "puts a link or a submodule here"),
                _reported(".clerk/local"),
            ]
            self.assertEqual(_findings(repo, "--base", "main"), both)

    def test_before_the_first_commit_nothing_is_tracked(self):
        with TempRepo(init_git=False) as repo:
            repo.git("init", "-q")
            repo.stage(LOCAL, SELF)
            self.assertEqual(accept.tracked(repo.root), "")
            self.assertEqual(accept.accepted_for(load(repo.root), "base", "main"), ACCEPTED)

    def test_when_git_does_not_answer_the_list_is_not_trusted(self):
        with TempRepo() as repo:
            repo.write(LOCAL, SELF)
            with unittest.mock.patch.object(git, "run_with_code", return_value=(None, "")):
                self.assertEqual(accept.tracked(repo.root), LOCAL)
                self.assertEqual(accept.accepted_for(load(repo.root), "base", None), {})


if __name__ == "__main__":
    unittest.main()
