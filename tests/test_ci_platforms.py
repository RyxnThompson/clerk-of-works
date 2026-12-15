import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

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


TEMPLATES = ("github-workflow.yml", "gitlab-ci.yml", "azure-pipelines.yml")


def _install_script(name: str) -> str:
    """The shell lines of a template's install step, without YAML indentation."""
    lines = setup.template(name).splitlines()
    start = next(
        i
        for i, ln in enumerate(lines)
        if "HARNESS_SSH_KEY" in ln and ("if [" in ln or "case" in ln)
    )
    end = next(i for i in range(start, len(lines)) if lines[i].strip() == "fi")
    indent = len(lines[start]) - len(lines[start].lstrip())
    return "\n".join(ln[indent:] for ln in lines[start : end + 1])


class InstallStepTests(unittest.TestCase):
    def _run(self, name: str, key: str) -> str:
        with tempfile.TemporaryDirectory() as home:
            fake = Path(home, "bin")
            fake.mkdir()
            (fake / "pip").write_text('#!/bin/sh\necho "$*" >> "$HOME/calls"\n')
            (fake / "pip").chmod(0o755)
            env = {
                **os.environ,
                "HOME": home,
                "PATH": f"{fake}{os.pathsep}{os.environ['PATH']}",
                "HARNESS_REPO": "github.com/example/harness",
                "HARNESS_PACKAGE": "engineering-harness @ git+https://github.com/example/harness",
                "HARNESS_SSH_KEY": key,
            }
            subprocess.run(["sh", "-ec", _install_script(name)], env=env, check=True)
            return Path(home, "calls").read_text()

    def test_installs_over_https_without_a_key(self):
        for name in TEMPLATES:
            self.assertIn("git+https://github.com/example/harness", self._run(name, ""), name)

    def test_azure_treats_an_undefined_secret_as_no_key(self):
        self.assertIn("git+https://", self._run("azure-pipelines.yml", "$(HARNESS_SSH_KEY)"))

    def test_ssh_route_never_trusts_unknown_host_keys(self):
        for name in TEMPLATES:
            script = _install_script(name)
            self.assertIn("api.github.com/meta", script, name)
            self.assertIn("chmod 600 ~/.ssh/harness_key", script, name)
            self.assertIn("git+ssh://git@${HARNESS_REPO}.git", script, name)
            self.assertNotIn("StrictHostKeyChecking", script, name)
            self.assertNotIn("ssh-keyscan", script, name)


if __name__ == "__main__":
    unittest.main()
