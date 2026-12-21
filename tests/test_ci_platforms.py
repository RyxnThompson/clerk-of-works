import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from clerk_of_works import setup
from clerk_of_works.findings import Finding, render_codequality
from tests.helpers import FAKE_AWS_KEY, SH, TempRepo


class CodeQualityTests(unittest.TestCase):
    def test_maps_findings_to_gitlab_issues(self):
        findings = [
            Finding("secrets", "block", "looks like a token", "app.py", 7, "move it to env"),
            Finding("change-size", "warn", "900 changed lines"),
        ]
        issues = {i["check_name"]: i for i in json.loads(render_codequality(findings))}
        self.assertEqual(issues["secrets"]["severity"], "critical")
        self.assertEqual(issues["secrets"]["location"], {"path": "app.py", "lines": {"begin": 7}})
        self.assertIn("Fix: move it to env", issues["secrets"]["description"])
        self.assertEqual(issues["change-size"]["severity"], "minor")
        self.assertEqual(issues["change-size"]["location"]["lines"]["begin"], 1)

    def test_fingerprint_survives_line_shifts_but_not_new_issues(self):
        a = Finding("todo-without-ticket", "warn", "marker without ticket", "a.py", 3)
        moved = Finding("todo-without-ticket", "warn", "marker without ticket", "a.py", 9)
        other = Finding("todo-without-ticket", "warn", "marker without ticket", "b.py", 3)
        prints = [json.loads(render_codequality([f]))[0]["fingerprint"] for f in (a, moved, other)]
        self.assertEqual(prints[0], prints[1])
        self.assertNotEqual(prints[0], prints[2])

    def test_duplicate_findings_get_distinct_fingerprints(self):
        f1 = Finding("todo-without-ticket", "warn", "marker without ticket", "a.py", 3)
        f2 = Finding("todo-without-ticket", "warn", "marker without ticket", "a.py", 7)
        issues = json.loads(render_codequality([f1, f2]))
        self.assertNotEqual(issues[0]["fingerprint"], issues[1]["fingerprint"])

    def test_duplicate_fingerprints_stable_after_shift(self):
        before = [
            Finding("todo-without-ticket", "warn", "marker without ticket", "a.py", 3),
            Finding("todo-without-ticket", "warn", "marker without ticket", "a.py", 7),
        ]
        after = [
            Finding("todo-without-ticket", "warn", "marker without ticket", "a.py", 13),
            Finding("todo-without-ticket", "warn", "marker without ticket", "a.py", 17),
        ]
        prints_before = [i["fingerprint"] for i in json.loads(render_codequality(before))]
        prints_after = [i["fingerprint"] for i in json.loads(render_codequality(after))]
        self.assertEqual(prints_before, prints_after)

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
            self.assertTrue((repo.root / ".gitlab/clerk.gitlab-ci.yml").exists())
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
            self.assertTrue((repo.root / ".azure/clerk-pipeline.yml").exists())

    def test_templates_check_then_fail_on_blocking_findings(self):
        # The report step must not hide failures: the plain check runs after it.
        for name in ("gitlab-ci.yml", "azure-pipelines.yml"):
            text = setup.template(name)
            report = text.index("|| true")
            self.assertIn('clerk check --base "$BASE"\n', text[report:])


TEMPLATES = ("github-workflow.yml", "gitlab-ci.yml", "azure-pipelines.yml")


def _install_script(name: str) -> str:
    """The shell lines of a template's install step, without YAML indentation."""
    lines = setup.template(name).splitlines()
    start = next(
        i for i, ln in enumerate(lines) if "CLERK_SSH_KEY" in ln and ("if [" in ln or "case" in ln)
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
                "CLERK_REPO": "github.com/example/clerk",
                "CLERK_PACKAGE": "clerk-of-works @ git+https://github.com/example/clerk",
                "CLERK_SSH_KEY": key,
            }
            subprocess.run(["sh", "-ec", _install_script(name)], env=env, check=True)
            return Path(home, "calls").read_text()

    def test_installs_over_https_without_a_key(self):
        for name in TEMPLATES:
            self.assertIn("git+https://github.com/example/clerk", self._run(name, ""), name)

    def test_azure_treats_an_undefined_secret_as_no_key(self):
        self.assertIn("git+https://", self._run("azure-pipelines.yml", "$(CLERK_SSH_KEY)"))

    def test_ssh_route_never_trusts_unknown_host_keys(self):
        for name in TEMPLATES:
            script = _install_script(name)
            self.assertIn("api.github.com/meta", script, name)
            self.assertIn("chmod 600 ~/.ssh/clerk_key", script, name)
            self.assertIn("git+ssh://git@${CLERK_REPO}.git", script, name)
            self.assertNotIn("StrictHostKeyChecking", script, name)
            self.assertNotIn("ssh-keyscan", script, name)


def _step_script(name: str, step: str) -> str:
    """The shell lines of one named step's `run: |` block, without YAML indentation."""
    lines = setup.template(name).splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.strip() == f"- name: {step}")
    body = next(i for i in range(start, len(lines)) if lines[i].strip() == "run: |") + 1
    indent = len(lines[body]) - len(lines[body].lstrip())
    script = []
    for ln in lines[body:]:
        if ln.strip() and len(ln) - len(ln.lstrip()) < indent:
            break
        script.append(ln[indent:])
    return "\n".join(script)


class WorkflowSecurityStepTests(unittest.TestCase):
    """zizmor runs only on the workflow files a change touches."""

    def _run(self, changes: dict[str, str]) -> tuple[str, str]:
        if SH is None:
            self.skipTest("no POSIX shell available")
        with TempRepo() as repo, tempfile.TemporaryDirectory() as tools:
            repo.write(".github/workflows/old.yml", "name: old\n")
            repo.git("add", ".")
            repo.git("commit", "-q", "-m", "existing workflow")
            for path, text in changes.items():
                repo.stage(path, text)
            repo.git("commit", "-q", "-m", "change")
            log = Path(tools, "zizmor.log")
            for tool, body in (("pip", "exit 0"), ("zizmor", f'echo "$@" >> "{log}"')):
                fake = Path(tools, tool)
                fake.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
                fake.chmod(0o755)
            env = {**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"}
            env["EVENT_NAME"] = "push"
            proc = subprocess.run(
                [SH, "-c", _step_script("github-workflow.yml", "Workflow security")],
                cwd=repo.root,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return proc.stdout, log.read_text(encoding="utf-8") if log.exists() else ""

    def test_existing_workflows_are_not_checked(self):
        out, calls = self._run({"src/app.py": "print('hi')\n"})
        self.assertIn("No workflow changes", out)
        self.assertEqual(calls, "")

    def test_only_changed_workflows_are_checked(self):
        _, calls = self._run({".github/workflows/new deploy.yml": "name: new\n"})
        self.assertEqual(calls.strip(), ".github/workflows/new deploy.yml")


def _azure_check_script() -> str:
    """The Azure "Check changes" script, with Azure's own macro substituted as Azure does."""
    lines = setup.template("azure-pipelines.yml").splitlines()
    end = next(i for i, ln in enumerate(lines) if ln.strip() == "displayName: Check changes")
    start = max(i for i in range(end) if lines[i].strip() == "- script: |") + 1
    indent = len(lines[start]) - len(lines[start].lstrip())
    return "\n".join(ln[indent:] for ln in lines[start:end])


def _gitlab_check_script() -> str:
    """The GitLab job's `script:` block, without YAML indentation."""
    lines = setup.template("gitlab-ci.yml").splitlines()
    start = lines.index("  script:") + 2  # skip the "- |" line
    indent = len(lines[start]) - len(lines[start].lstrip())
    script = []
    for ln in lines[start:]:
        if ln.strip() and len(ln) - len(ln.lstrip()) < indent:
            break
        script.append(ln[indent:])
    return "\n".join(script)


class CheckStepExitTests(unittest.TestCase):
    """Each template's check step, run as its platform runs it, fails on a blocking finding.

    The real clerk runs `clerk check`. `pip` and `clerk scan` are stand-ins that pass,
    as they would on a change Semgrep finds nothing in, so a later passing command
    cannot be what decides the step's result.
    """

    def _run(
        self, shell: list[str], script: str, env: dict[str, str]
    ) -> subprocess.CompletedProcess[str]:
        with TempRepo() as repo, tempfile.TemporaryDirectory() as tools:
            repo.git("remote", "add", "origin", str(repo.root))
            repo.git("fetch", "-q", "origin", "main")
            repo.git("checkout", "-q", "-b", "feature")
            repo.stage("app.py", f'KEY = "{FAKE_AWS_KEY}"\n')
            repo.git("commit", "-q", "-m", "add a key")
            stubs = {
                "pip": "exit 0",
                "clerk": (
                    'if [ "$1" = scan ]; then exit 0; fi\n'
                    f'exec "{sys.executable}" -m clerk_of_works "$@"'
                ),
            }
            for tool, body in stubs.items():
                fake = Path(tools, tool)
                fake.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
                fake.chmod(0o755)
            script = script.replace("$(Build.ArtifactStagingDirectory)", tools)
            full_env = {**os.environ, **env, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"}
            for name in ("SYSTEM_PULLREQUEST_TARGETBRANCH", "CI_MERGE_REQUEST_TARGET_BRANCH_NAME"):
                full_env.setdefault(name, "")
            return subprocess.run(
                [*shell, script],
                cwd=repo.root,
                env=full_env,
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
            )

    def _assert_blocked(self, proc: subprocess.CompletedProcess[str]) -> None:
        self.assertIn("[block] secrets", proc.stdout + proc.stderr)
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn(FAKE_AWS_KEY, proc.stdout + proc.stderr)

    def _bash(self) -> str:
        bash = shutil.which("bash")
        if bash is None:
            self.skipTest("no bash available")
        return bash

    def test_azure_step_fails_on_a_blocking_finding(self):
        # Azure runs a script step as `bash --noprofile --norc <file>`: no -e.
        for target in ("refs/heads/main", ""):  # pull request, then push
            with self.subTest(target=target or "push"):
                proc = self._run(
                    [self._bash(), "--noprofile", "--norc", "-c"],
                    _azure_check_script(),
                    {"SYSTEM_PULLREQUEST_TARGETBRANCH": target},
                )
                self._assert_blocked(proc)

    def test_gitlab_step_fails_on_a_blocking_finding(self):
        # GitLab's runner starts every job script with errexit set.
        if SH is None:
            self.skipTest("no POSIX shell available")
        for target in ("main", ""):
            with self.subTest(target=target or "push"):
                proc = self._run(
                    [SH, "-ec"],
                    _gitlab_check_script(),
                    {"CI_MERGE_REQUEST_TARGET_BRANCH_NAME": target},
                )
                self._assert_blocked(proc)

    def test_github_step_fails_on_a_blocking_finding(self):
        # GitHub Actions runs `run:` steps with `bash -e -o pipefail`.
        for event in ("pull_request", "push"):
            with self.subTest(event=event):
                proc = self._run(
                    [self._bash(), "--noprofile", "--norc", "-eo", "pipefail", "-c"],
                    _step_script("github-workflow.yml", "Check changes"),
                    {"EVENT_NAME": event, "BASE_REF": "main"},
                )
                self._assert_blocked(proc)

    def test_azure_sarif_report_never_fails_the_step_by_itself(self):
        script = _azure_check_script()
        self.assertTrue(script.startswith("set -e\n"), script)
        self.assertNotIn("set -u", script)
        report = [ln for ln in script.splitlines() if "|| true" in ln]
        self.assertEqual(len(report), 1, report)
        self.assertIn("--format sarif", report[0])


if __name__ == "__main__":
    unittest.main()
