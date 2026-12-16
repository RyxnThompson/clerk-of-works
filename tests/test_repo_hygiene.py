"""Checks on this repository's own agent setup, so its copies cannot drift apart.

Claude Code reads skills from `.claude/skills/`, other agents from `.agents/skills/`.
A stale copy meant agents here followed old instructions without anyone noticing.
"""

import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
