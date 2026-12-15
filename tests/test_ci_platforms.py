import json
import unittest

from harness import setup
from harness.findings import Finding, render_codequality
from tests.helpers import TempRepo


class CodeQualityTests(unittest.TestCase):
    def test_maps_findings_to_gitlab_issues(self):
        findings = [
            Finding("secrets", "block", "looks like a token", "app.py", 7, "move it to env"),
            Finding("change-size", "warn", "900 changed lines"),
        ]
        first, second = json.loads(render_codequality(findings))
        self.assertEqual(first["check_name"], "secrets")
        self.assertEqual(first["severity"], "critical")
        self.assertEqual(first["location"], {"path": "app.py", "lines": {"begin": 7}})
        self.assertIn("Fix: move it to env", first["description"])
        self.assertEqual(second["severity"], "minor")
        self.assertEqual(second["location"]["lines"]["begin"], 1)

    def test_fingerprint_survives_line_shifts_but_not_new_issues(self):
        a = Finding("todo-without-ticket", "warn", "marker without ticket", "a.py", 3)
        moved = Finding("todo-without-ticket", "warn", "marker without ticket", "a.py", 9)
        other = Finding("todo-without-ticket", "warn", "marker without ticket", "b.py", 3)
        prints = [json.loads(render_codequality([f]))[0]["fingerprint"] for f in (a, moved, other)]
        self.assertEqual(prints[0], prints[1])
        self.assertNotEqual(prints[0], prints[2])

    def test_empty_report_is_an_empty_array(self):
        self.assertEqual(json.loads(render_codequality([])), [])


class PipelineTemplateTests(unittest.TestCase):
    def _init(self, repo: TempRepo, ci: str) -> list[setup.Action]:
        actions = setup.plan(repo.root, [], ci, False)
        setup.apply(repo.root, actions)
        return actions

    def test_new_gitlab_project_gets_a_pipeline(self):
        with TempRepo() as repo:
            self._init(repo, "gitlab")
            text = (repo.root / ".gitlab-ci.yml").read_text()
            self.assertIn("codequality: gl-code-quality-report.json", text)
            self.assertIn("CI_MERGE_REQUEST_TARGET_BRANCH_NAME", text)

    def test_existing_gitlab_pipeline_is_never_edited(self):
        with TempRepo() as repo:
            repo.write(".gitlab-ci.yml", "build:\n  script: make\n")
            actions = self._init(repo, "gitlab")
            self.assertEqual((repo.root / ".gitlab-ci.yml").read_text(), "build:\n  script: make\n")
            self.assertTrue((repo.root / ".gitlab/harness.gitlab-ci.yml").exists())
            [hint] = [a for a in actions if a.path == ".gitlab-ci.yml"]
            self.assertIn("include", hint.note)

    def test_azure_pipeline_publishes_sarif(self):
        with TempRepo() as repo:
            self._init(repo, "azure")
            text = (repo.root / "azure-pipelines.yml").read_text()
            self.assertIn("--format sarif", text)
            self.assertIn("ArtifactName: CodeAnalysisLogs", text)

    def test_existing_azure_pipeline_gets_separate_file(self):
        with TempRepo() as repo:
            repo.write("azure-pipelines.yml", "steps: []\n")
            self._init(repo, "azure")
            self.assertEqual((repo.root / "azure-pipelines.yml").read_text(), "steps: []\n")
            self.assertTrue((repo.root / ".azure/harness-pipeline.yml").exists())

    def test_templates_check_then_fail_on_blocking_findings(self):
        # The report step must not hide failures: the plain check runs after it.
        for name in ("gitlab-ci.yml", "azure-pipelines.yml"):
            text = setup.template(name)
            report = text.index("|| true")
            self.assertIn('harness check --base "$BASE"\n', text[report:])


if __name__ == "__main__":
    unittest.main()
