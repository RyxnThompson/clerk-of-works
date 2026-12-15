import datetime
import os
import unittest
from unittest import mock

from clerk_of_works import setup, team, trailers
from clerk_of_works.config import load
from clerk_of_works.git import FileChange
from clerk_of_works.tasks import TaskError
from tests.helpers import TempRepo

ME = {"CLERK_ACCOUNTABLE": "Ada L"}


def _local_worktrees(repo: TempRepo, extra: str = "") -> None:
    repo.write(".clerk/config.toml", f'[team]\nworktree_root = ".worktrees"\n{extra}')


@mock.patch.dict(os.environ, ME)
class DecisionLogTests(unittest.TestCase):
    def test_appends_dated_attributed_lines(self):
        with TempRepo() as repo:
            team.record_decision(repo.root, "Use  Postgres for sessions", "PAY-12")
            team.record_decision(repo.root, "Keep REST, no GraphQL")
            text = (repo.root / team.DECISIONS).read_text()
            today = datetime.date.today().isoformat()
            self.assertTrue(text.startswith("# Team decisions"))
            self.assertIn(f"- {today} Ada L (PAY-12): Use Postgres for sessions\n", text)
            self.assertTrue(text.endswith(f"- {today} Ada L: Keep REST, no GraphQL\n"))

    def test_refuses_empty_decision(self):
        with TempRepo() as repo, self.assertRaises(TaskError):
            team.record_decision(repo.root, "   ")

    def test_parallel_decisions_merge_without_conflict(self):
        with TempRepo() as repo:
            setup.apply(
                repo.root,
                [a for a in setup.plan(repo.root, [], None, False) if a.path == ".gitattributes"],
            )
            team.record_decision(repo.root, "Start")
            repo.git("add", "-A")
            repo.git("commit", "-q", "-m", "log")
            for branch, text in (("one", "Decision one"), ("two", "Decision two")):
                repo.git("checkout", "-q", "-b", branch, "main")
                team.record_decision(repo.root, text)
                repo.git("commit", "-q", "-am", branch)
            repo.git("merge", "-q", "--no-edit", "one")
            log = (repo.root / team.DECISIONS).read_text()
            self.assertIn("Decision one", log)
            self.assertIn("Decision two", log)

    def test_blocks_edits_but_allows_appends(self):
        with TempRepo() as repo:
            config = load(repo.root)
            append = FileChange(team.DECISIONS, added=[(9, "- new")])
            edit = FileChange(team.DECISIONS, added=[(4, "- changed")], removed=["- old"])
            self.assertEqual(team.decision_log_edits([append], config), [])
            [finding] = team.decision_log_edits([edit], config)
            self.assertEqual((finding.rule, finding.severity), ("decision-log", "block"))

    def test_init_adds_union_merge_to_existing_attributes(self):
        with TempRepo() as repo:
            repo.write(".gitattributes", "*.png binary\n")
            setup.apply(repo.root, setup.plan(repo.root, [], None, False))
            text = (repo.root / ".gitattributes").read_text()
            self.assertEqual(text, "*.png binary\n" + team.UNION_MERGE + "\n")


class AgentLimitTests(unittest.TestCase):
    def test_refuses_new_worktree_when_limit_reached(self):
        with TempRepo() as repo:
            _local_worktrees(repo, "max_agents = 2\n")
            config = load(repo.root)
            trailers.record_activity(repo.root, "claude")
            first, _ = team.create(repo.root, "A", config)
            trailers.record_activity(first, "copilot")
            with self.assertRaises(TaskError) as caught:
                team.create(repo.root, "B", config)
            self.assertIn("2 agents are already active", str(caught.exception))
            team.create(repo.root, "B", config, force=True)

    def test_idle_worktrees_do_not_count(self):
        with TempRepo() as repo:
            _local_worktrees(repo, "max_agents = 1\n")
            config = load(repo.root)
            team.create(repo.root, "A", config)
            team.create(repo.root, "B", config)
            self.assertEqual(team.active_agents(repo.root, config), [])


if __name__ == "__main__":
    unittest.main()
