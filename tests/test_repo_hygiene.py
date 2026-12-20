"""Checks on this repository's own agent setup, so its copies cannot drift apart.

Claude Code reads skills from `.claude/skills/`, other agents from `.agents/skills/`.
A stale copy meant agents here followed old instructions without anyone noticing.
"""

import os
import re
import unittest
from pathlib import Path

from clerk_of_works import git, setup

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_SKILLS = ROOT / "src" / "clerk_of_works" / "templates" / "skills"


class RepoSkillCopiesTests(unittest.TestCase):
    def test_every_skill_has_an_identical_claude_copy(self):
        skills = sorted(p.parent.name for p in (ROOT / ".agents/skills").glob("*/SKILL.md"))
        self.assertIn("engineering-workflow", skills)
        for name in skills:
            with self.subTest(skill=name):
                agents = (ROOT / ".agents/skills" / name / "SKILL.md").read_text(encoding="utf-8")
                claude = ROOT / ".claude/skills" / name / "SKILL.md"
                self.assertTrue(claude.exists(), f".claude/skills/{name}/SKILL.md is missing")
                self.assertEqual(claude.read_text(encoding="utf-8"), agents)

    def test_workflow_skill_matches_the_shipped_template(self):
        repo = (ROOT / ".agents/skills/engineering-workflow/SKILL.md").read_text(encoding="utf-8")
        shipped = (TEMPLATE_SKILLS / "engineering-workflow" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        self.assertEqual(repo, shipped)


class RepoGitignoreTests(unittest.TestCase):
    """Task state travels with the branch, but the default-deny rules still hold under it (#226)."""

    def _ignored(self, path: str) -> bool:
        code, _ = git.run_with_code(ROOT, "check-ignore", "-q", "--no-index", "--", path)
        return code == 0

    def test_task_state_files_are_tracked(self):
        for path in (".clerk/state/1/progress.md", ".clerk/state/1/scope.json"):
            with self.subTest(path=path):
                self.assertFalse(self._ignored(path))

    def test_local_files_and_secrets_under_task_state_stay_ignored(self):
        for path in (
            ".clerk/local/x",
            ".clerk/state/1/.env",
            ".clerk/state/1/x.key",
            ".clerk/state/1/.venv/bin/python",
            ".clerk/state/1/notes.txt",
        ):
            with self.subTest(path=path):
                self.assertTrue(self._ignored(path))


class RepoInitDriftTests(unittest.TestCase):
    """`mise run hooks` runs `clerk init` in every fresh clone to install the git hooks.

    It must leave the working tree as committed. When it rewrote the protected hook
    launcher, careful sessions stopped to ask and the rest committed without hooks (#137).
    """

    def test_init_changes_nothing_but_the_git_hooks(self):
        if not git.is_repo(ROOT):
            self.skipTest("not a git checkout")
        hooks = set()
        for name in setup.GIT_HOOKS:
            path = Path(git.run(ROOT, "rev-parse", "--git-path", f"hooks/{name}").strip())
            hooks.add(os.path.relpath(path if path.is_absolute() else ROOT / path, ROOT))
        # The agents `mise run hooks` passes to `clerk init`.
        actions = setup.plan(ROOT, ["claude", "kiro", "copilot"], ci=None, init_git=False)
        changed = [a.describe() for a in actions if a.kind != "skip" and a.path not in hooks]
        self.assertEqual(changed, [])


class HumanMergeGateTests(unittest.TestCase):
    """No doc or skill may tell an agent it can merge."""

    _AGENT_MERGE_RE = re.compile(
        r"agent.{0,30}merge[sd]?\b"
        r"|\"[Mm]erge\s+(PR|pr|it)\""
        r"|asks?\s+an\s+agent\s+to.{0,20}merge",
        re.IGNORECASE,
    )

    _DOCS = tuple(sorted((ROOT / "docs").glob("**/*.md")))
    _SKILLS = tuple(sorted(ROOT.glob(".agents/skills/*/SKILL.md")))
    _AGENT_FILES = (ROOT / "AGENTS.md",)

    def test_docs_do_not_say_agents_can_merge(self) -> None:
        for path in self._DOCS + self._SKILLS + self._AGENT_FILES:
            with self.subTest(file=str(path.relative_to(ROOT))):
                text = path.read_text(encoding="utf-8")
                for lineno, line in enumerate(text.splitlines(), 1):
                    if self._AGENT_MERGE_RE.search(line):
                        # Allow lines that explicitly deny merging.
                        if re.search(r"do not merge|don't merge|cannot merge", line, re.IGNORECASE):
                            continue
                        self.fail(
                            f"{path.relative_to(ROOT)}:{lineno}: "
                            f"tells an agent it can merge: {line.strip()!r}"
                        )


if __name__ == "__main__":
    unittest.main()
